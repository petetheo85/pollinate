"""Tests for services module: profile management, inline drafting orchestration, and DM drafting."""

from datetime import datetime, timezone

import pytest
from sqlmodel import SQLModel, Session, select

import config
from db import get_engine, get_or_create_author
import llm
from models import Author, DMDraftResult, Draft, DraftAngle, InlineAnalysisResult, Post, PostStatus, SingleDraft
from services import (
    format_local_datetime,
    generate_author_dm_draft,
    generate_inline_drafts,
    load_profile,
    save_profile,
)


@pytest.fixture
def test_db_session(tmp_path):
    db_file = tmp_path / "test_services.db"
    engine = get_engine(db_path=str(db_file))
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def test_profile_load_and_save(tmp_path, monkeypatch):
    test_profile = tmp_path / "profile.md"
    monkeypatch.setattr(config, "PROFILE_PATH", test_profile)
    monkeypatch.setattr("services.PROFILE_PATH", test_profile)

    assert load_profile() == ""

    save_profile("# Engineer Profile\nExpertise in distributed systems.")
    assert test_profile.exists()
    assert load_profile() == "# Engineer Profile\nExpertise in distributed systems."


def test_generate_author_dm_draft_success(test_db_session, monkeypatch):
    author = get_or_create_author(test_db_session, "Ada Lovelace", "Computing Pioneer")
    author.notes = "Discussed analytical engines in comments."
    test_db_session.add(author)
    test_db_session.commit()

    # Create a prior posted comment for context
    post = Post(
        url="https://linkedin.com/ada/post-1",
        raw_text="Analytical engine architectures",
        status=PostStatus.POSTED.value,
        final_comment="Great point regarding conditional branching in mechanical computing.",
        author_id=author.id,
    )
    test_db_session.add(post)
    test_db_session.commit()

    def fake_generate_structured(prompt: str, schema):
        assert "Ada Lovelace" in prompt
        assert "Computing Pioneer" in prompt
        assert "conditional branching" in prompt
        return DMDraftResult(
            dm_text="Hi Ada, enjoyed our exchange on branching architectures. Would love to stay connected here."
        )

    monkeypatch.setattr("services.generate_structured", fake_generate_structured)

    dm_text = generate_author_dm_draft(author.id, test_db_session)
    assert "Hi Ada" in dm_text

    test_db_session.refresh(author)
    assert author.last_dm_draft == dm_text


def test_generate_author_dm_draft_nonexistent_author_raises(test_db_session):
    with pytest.raises(ValueError, match="Author 9999 not found"):
        generate_author_dm_draft(9999, test_db_session)


def test_format_local_datetime_none_returns_na():
    assert format_local_datetime(None) == "N/A"


def test_format_local_datetime_converts_utc_to_local():
    utc_dt = datetime(2026, 10, 12, 23, 36, 0, tzinfo=timezone.utc)
    expected_local = utc_dt.astimezone().strftime("%b %d, %Y %H:%M")
    assert format_local_datetime(utc_dt) == expected_local


def test_format_local_datetime_handles_naive_utc():
    naive_dt = datetime(2026, 10, 12, 23, 36, 0)
    expected_local = naive_dt.replace(tzinfo=timezone.utc).astimezone().strftime("%b %d, %Y %H:%M")
    assert format_local_datetime(naive_dt) == expected_local


def _make_inline_result(prefix: str, author_name: str = "Repeat Author") -> InlineAnalysisResult:
    return InlineAnalysisResult(
        author_name=author_name,
        author_headline_or_company="Staff Engineer",
        post_body="System design post body.",
        existing_comment_points=["Good point"],
        relevance_score=8,
        opportunity_score=9,
        topic_tags=["Systems"],
        one_line_reason="Strong technical fit",
        drafts=[
            SingleDraft(angle=DraftAngle.EXPERIENCE, text=f"{prefix} experience", adds_beyond_existing="a"),
            SingleDraft(angle=DraftAngle.QUESTION, text=f"{prefix} question", adds_beyond_existing="b"),
            SingleDraft(angle=DraftAngle.COUNTERPOINT, text=f"{prefix} counterpoint", adds_beyond_existing="c"),
        ],
    )


def test_generate_inline_drafts_passes_remaining_budget_to_pass_2(test_db_session, monkeypatch):
    author = get_or_create_author(test_db_session, "Budget Author", "CTO")
    author.comments_posted = 1
    test_db_session.add(author)
    test_db_session.commit()

    prior_post = Post(
        url="https://example.com/prior_budget",
        raw_text="prior",
        status=PostStatus.POSTED.value,
        final_comment="Earlier thoughtful comment",
        posted_at=datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc),
        author_id=author.id,
    )
    post = Post(url="https://example.com/budget_post", raw_text="New post text for drafting")
    test_db_session.add(prior_post)
    test_db_session.add(post)
    test_db_session.commit()

    now = [100.0]
    recorded_deadlines = []

    def fake_clock() -> float:
        return now[0]

    def fake_analyze(prompt: str, deadline_seconds=None):
        recorded_deadlines.append(deadline_seconds)
        if len(recorded_deadlines) == 1:
            now[0] += 22.5
            return _make_inline_result("Pass1", author_name="Budget Author")
        return _make_inline_result("Pass2", author_name="Budget Author")

    monkeypatch.setattr("services.analyze_and_draft_post", fake_analyze)

    response = generate_inline_drafts(post.id, test_db_session, clock=fake_clock)
    assert recorded_deadlines == [config.TOTAL_DEADLINE_SECONDS, config.TOTAL_DEADLINE_SECONDS - 22.5]
    assert response.drafts[0].text.startswith("Pass2")


def test_generate_inline_drafts_pass_2_llm_error_falls_back_to_pass_1(test_db_session, monkeypatch, caplog):
    author = get_or_create_author(test_db_session, "Fallback Author", "VP")
    author.comments_posted = 2
    test_db_session.add(author)
    test_db_session.commit()

    prior_post = Post(
        url="https://example.com/prior_fallback",
        raw_text="prior",
        status=PostStatus.POSTED.value,
        final_comment="Prior fallback comment",
        posted_at=datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc),
        author_id=author.id,
    )
    post = Post(url="https://example.com/fallback_post", raw_text="Post text for fallback test")
    test_db_session.add(prior_post)
    test_db_session.add(post)
    test_db_session.commit()

    now = [0.0]
    call_count = [0]

    def fake_analyze(prompt: str, deadline_seconds=None):
        call_count[0] += 1
        if call_count[0] == 1:
            now[0] = 55.0
            return _make_inline_result("Pass1", author_name="Fallback Author")
        raise llm.LLMError("LLM request exceeded deadline after 1 attempt(s)")

    monkeypatch.setattr("services.analyze_and_draft_post", fake_analyze)

    with caplog.at_level("WARNING"):
        response = generate_inline_drafts(post.id, test_db_session, clock=lambda: now[0])

    test_db_session.refresh(post)
    assert call_count[0] == 2
    assert post.status == PostStatus.DRAFTED.value
    assert post.error_message is None
    assert response.drafts[0].text.startswith("Pass1")
    saved_drafts = test_db_session.exec(select(Draft).where(Draft.post_id == post.id)).all()
    assert len(saved_drafts) == 3
    assert all(d.text.startswith("Pass1") for d in saved_drafts)
    assert "falling back to initial drafts" in caplog.text

