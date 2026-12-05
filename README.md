# Pollinate

Pollinate is a local Chrome Side Panel extension, FastAPI backend, and Streamlit dashboard for drafting LinkedIn comment replies grounded in `context/profile.md` and tracking author interactions via Google Gemini.

[<video src="assets/pollinate_demo.mp4" controls="controls" width="100%"></video>](https://private-user-images.githubusercontent.com/57020619/672555555-f2477553-af30-4b53-90c6-8c3c645e995d.mp4?jwt=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJnaXRodWIuY29tIiwiYXVkIjoicmF3LmdpdGh1YnVzZXJjb250ZW50LmNvbSIsImtleSI6ImtleTUiLCJleHAiOjE3OTE5MTQ1MzksIm5iZiI6MTc5MTkxNDIzOSwicGF0aCI6Ii81NzAyMDYxOS82NzI1NTU1NTUtZjI0Nzc1NTMtYWYzMC00YjUzLTkwYzYtOGMzYzY0NWU5OTVkLm1wND9YLUFtei1BbGdvcml0aG09QVdTNC1ITUFDLVNIQTI1NiZYLUFtei1DcmVkZW50aWFsPUFLSUFWQ09EWUxTQTUzUFFLNFpBJTJGMjAyNjEwMTMlMkZ1cy1lYXN0LTElMkZzMyUyRmF3czRfcmVxdWVzdCZYLUFtei1EYXRlPTIwMjYxMDEzVDE3NTcxOVomWC1BbXotRXhwaXJlcz0zMDAmWC1BbXotU2lnbmF0dXJlPTliN2QyMzA0YjJmYTBjZmQ1ODk5MDEyZTIwZjA2N2UxYmE3ZTZmYjVhOTY3YzgzMzY0YWQxMmVlNzUyYjBmNWUmWC1BbXotU2lnbmVkSGVhZGVycz1ob3N0JnJlc3BvbnNlLWNvbnRlbnQtdHlwZT12aWRlbyUyRm1wNCJ9.qm1qhSpyb3-inR2kCHz1uWu77Yb-mOVZQ9ftfFePe04)

## Demo Walkthrough

1. Highlight a LinkedIn post (and any visible comments you want in context), right-click, and click **Pollinate**.
2. Review the Side Panel output: editable author name, headline, Relevance and Opportunity scores (`1–10`), rationale, repeat-author / duplicate-post warnings, and three draft angles (**Experience**, **Question**, **Counterpoint**).
3. Edit any draft directly, click **Simplify**, or add steering guidance (up to 500 chars) and click **Regenerate**.
4. Click **Copy to Clipboard**, post manually on LinkedIn, and click **Mark as Posted**. Open the Streamlit dashboard at `http://127.0.0.1:8501` (or click the chart icon in the panel) to browse posted history, merge duplicate authors, and draft outreach DMs.

![Pollinate Author CRM](assets/pollinate_crm.png)

## Architecture

```mermaid
flowchart LR
    Ext["Chrome Extension (MV3 Side Panel)"] -->|"HTTP + X-Capture-Token"| API["FastAPI Server (127.0.0.1:8765)"]
    API -->|"30s call / 60s budget"| LLM["Google Gemini API (llm.py)"]
    API <--> DB["SQLite (pollinate.db)"]
    API <--> Profile["User Profile (context/profile.md)"]
    UI["Streamlit CRM (127.0.0.1:8501)"] <--> DB
    UI <--> Profile
    UI -->|"DM draft"| LLM
```

- **No DOM Scraping or Injection**: The extension declares no content scripts and never injects into or reads `linkedin.com`. Captures run only when you highlight text, right-click, and select **Pollinate** (`Alt+Shift+P` only opens the side panel).
- **Local-Only Boundary**: Extension host permissions are restricted to `http://127.0.0.1/*`. Both servers bind strictly to `127.0.0.1`, and `capture_server.py` validates `CAPTURE_TOKEN` with `hmac.compare_digest`.
- **Bounded Inference**: Single Gemini calls time out after `30s`, cumulative retries and repeat-author refinement share a `60s` request deadline with bounded exponential backoff, and Pass 2 failures fall back to Pass 1 drafts.
- **Manual Posting**: Copying and posting replies to LinkedIn remains a manual action; **Mark as Posted** persists the final comment and author history atomically.

## Setup

1. Create a virtual environment and install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -c constraints.txt
```

2. Create `.env` from `.env.example` and generate a bearer token (minimum 24 characters):

```bash
cp .env.example .env
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

3. Edit `context/profile.md` with your background, voice preferences, and length constraints (also editable from Extension Options).

4. Start both the FastAPI capture server (`127.0.0.1:8765`) and Streamlit dashboard (`127.0.0.1:8501`):

```bash
.venv/bin/python run.py
```

   To run only the capture server: `.venv/bin/python capture_server.py`.

5. Load the Chrome extension: open `chrome://extensions`, enable **Developer mode**, click **Load unpacked**, select `extension/`, open **Options**, and save your port and `CAPTURE_TOKEN` (click **Test Connection** to verify). Reload the extension in `chrome://extensions` after editing files in `extension/`.

### Configuration

`config.py` is the only module that reads environment variables (`env > .env > defaults`) and validates required settings at startup via `validate_settings()`.

| Variable | Required | Default | Notes |
|---|---|---|---|
| `LLM_API_KEY` | Yes | — | Google AI API key for Gemini |
| `MODEL_NAME` | Yes | — | Gemini model ID (startup fails if unset) |
| `CAPTURE_TOKEN` | Yes | — | Bearer token for extension requests (min 24 chars) |
| `CAPTURE_PORT` | No | `8765` | Port for `capture_server.py` |
| `DB_PATH` | No | `pollinate.db` | SQLite path, resolved relative to project root |

## Tests

Run the test suite (unit, FastAPI endpoint, SQLite state machine, static checks, and Node-backed `sidepanel.js` DOM tests; `pytest.ini` excludes `integration` by default):

```bash
.venv/bin/python -m pytest
```

`node` must be on `PATH` to run the `sidepanel.js` DOM test (otherwise pytest skips it). To run the live Gemini API smoke test using your `.env` credentials:

```bash
.venv/bin/python -m pytest -m integration
```

## Limitations

- **Manual selection only**: Captures require highlighting post text and triggering the context menu; nothing auto-reads your LinkedIn feed.
- **Gemini only**: `llm.py` isolates provider calls behind `DefaultLLMProvider`, but only the `google-genai` SDK is implemented today.
- **Single-user local state**: Uses a single local SQLite file (`pollinate.db`) and runs `/draft` and `/regenerate` synchronously per request under the `30s` call / `60s` total budget.
- **Unpacked extension**: Distributed via Chrome Developer mode (`Load unpacked`); extension code edits require a manual reload in `chrome://extensions`.
- **Feed duplicate matching**: Posts captured directly from `linkedin.com/feed` have no activity ID in the URL, so duplicate warnings rely on normalized post-body hashing alone.

## Planned

- **Multi-provider LLM support**: Add adapters behind `llm.py` so users can supply API keys for Anthropic, OpenAI, or OpenAI-compatible endpoints in addition to Gemini.
- **Hosted backend & packaged extension**: Offer a hosted FastAPI service and multi-user storage alongside a packaged Chrome Web Store release, while retaining the `127.0.0.1` setup for local-only operation.
