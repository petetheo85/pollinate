"""Tests for Chrome extension manifest, permissions, and zero-automation constraints."""

import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

import config


@pytest.fixture
def manifest_data():
    manifest_path = config.PROJECT_ROOT / "extension" / "manifest.json"
    assert manifest_path.exists(), "extension/manifest.json does not exist"
    with open(manifest_path, "r", encoding="utf-8") as f:
        return json.load(f)


def test_manifest_version_and_metadata(manifest_data):
    assert manifest_data.get("manifest_version") == 3
    assert manifest_data.get("name") == "Pollinate"
    assert "version" in manifest_data


def test_manifest_permissions_are_minimal(manifest_data):
    permissions = manifest_data.get("permissions", [])
    allowed_permissions = {"contextMenus", "storage", "sidePanel"}
    assert set(permissions).issubset(allowed_permissions), (
        f"Unexpected permissions in manifest: {set(permissions) - allowed_permissions}"
    )

    # Disallowed permissions that would enable passive surveillance or notification abuse
    banned_permissions = [
        "notifications",
        "tabs",
        "activeTab",
        "scripting",
        "webRequest",
        "cookies",
        "<all_urls>",
    ]
    for banned in banned_permissions:
        assert banned not in permissions, f"Manifest must not declare '{banned}' permission"


def test_manifest_host_permissions_strictly_local(manifest_data):
    host_permissions = manifest_data.get("host_permissions", [])
    assert host_permissions == ["http://127.0.0.1/*"], (
        f"Host permissions must strictly be ['http://127.0.0.1/*'], got {host_permissions}"
    )


def test_manifest_contains_no_content_scripts(manifest_data):
    assert "content_scripts" not in manifest_data, (
        "Extension must not declare content_scripts; all captures are user-triggered via context menu"
    )


def test_extension_scripts_contain_no_dom_injection_or_automation():
    extension_dir = config.PROJECT_ROOT / "extension"
    banned_patterns = [
        re.compile(r"chrome\.scripting", re.IGNORECASE),
        re.compile(r"chrome\.tabs\.executeScript", re.IGNORECASE),
        re.compile(r"feed-shared-update", re.IGNORECASE),
        re.compile(r"urn:li:activity", re.IGNORECASE),
    ]

    for js_file in extension_dir.glob("*.js"):
        content = js_file.read_text(encoding="utf-8")
        for pattern in banned_patterns:
            assert not pattern.search(content), (
                f"{js_file.name} contains banned pattern '{pattern.pattern}'"
            )


def test_sidepanel_contains_clear_button():
    html_path = config.PROJECT_ROOT / "extension" / "sidepanel.html"
    content = html_path.read_text(encoding="utf-8")
    assert 'id="btn-clear"' in content, "sidepanel.html must contain #btn-clear button"


def test_extension_scripts_forbid_unsafe_html_sinks():
    extension_dir = config.PROJECT_ROOT / "extension"
    unsafe_patterns = [
        re.compile(r"\.innerHTML\b"),
        re.compile(r"\.outerHTML\b"),
        re.compile(r"\.insertAdjacentHTML\b"),
        re.compile(r"\bdocument\.write\b"),
    ]

    for js_file in extension_dir.glob("*.js"):
        content = js_file.read_text(encoding="utf-8")
        for pattern in unsafe_patterns:
            assert not pattern.search(content), (
                f"{js_file.name} uses unsafe HTML sink '{pattern.pattern}'"
            )


def test_sidepanel_renders_html_like_text_literally():
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("node binary is required to run sidepanel.js DOM rendering test")

    sidepanel_path = config.PROJECT_ROOT / "extension" / "sidepanel.js"
    harness = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

class FakeTextNode {
  constructor(text) {
    this.nodeType = 3;
    this.textContent = String(text);
  }
}

class FakeElement {
  constructor(tagName, id = null) {
    this.tagName = tagName.toUpperCase();
    this.id = id;
    this.childNodes = [];
    this.style = {};
    this.className = "";
    this.value = "";
    this._textContent = "";
    this.classList = {
      add() {},
      remove() {},
      toggle() {},
    };
  }

  get textContent() {
    if (this.childNodes.length > 0) {
      return this.childNodes.map((n) => n.textContent).join("");
    }
    return this._textContent;
  }

  set textContent(val) {
    this.childNodes = [];
    this._textContent = val == null ? "" : String(val);
  }

  set innerHTML(_) {
    throw new Error("innerHTML assignment is forbidden");
  }

  appendChild(node) {
    this.childNodes.push(node);
    return node;
  }

  replaceChildren(...nodes) {
    this.childNodes = [];
    this._textContent = "";
    for (const node of nodes) {
      this.appendChild(node);
    }
  }

  addEventListener() {}
}

const elements = new Map();
for (const id of [
  "post-author-input",
  "post-headline",
  "pill-relevance",
  "pill-opportunity",
  "post-reason",
  "pill-interaction",
  "duplicate-banner",
  "tabs-container",
  "draft-insight",
  "draft-text",
  "btn-copy",
  "btn-mark-posted",
  "btn-regenerate",
  "btn-simplify",
  "btn-retry",
  "btn-clear",
  "open-dashboard",
  "open-settings",
  "view-content",
  "view-idle",
  "view-loading",
  "view-error",
  "error-message",
]) {
  elements.set(id, new FakeElement("div", id));
}

const documentStub = {
  getElementById(id) {
    return elements.get(id) || null;
  },
  createElement(tag) {
    return new FakeElement(tag);
  },
  createTextNode(text) {
    return new FakeTextNode(text);
  },
  querySelectorAll() {
    return [];
  },
  addEventListener() {},
};

const context = vm.createContext({
  document: documentStub,
  chrome: {
    storage: {
      sync: { get: (_d, cb) => cb({ port: 8765, token: "x".repeat(24) }) },
      local: { get: async () => ({}), set: async () => {} },
      onChanged: { addListener() {} },
    },
    runtime: {},
    tabs: { create() {} },
  },
  navigator: { clipboard: { writeText: async () => {} } },
  setInterval,
  clearInterval,
  setTimeout,
  Date,
  String,
  Promise,
});

vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), context);

const htmlPayload = "<img src=x onerror=alert(1)><b>bold</b>";
context.renderPost({
  post_id: 1,
  author_name: "Alice",
  author_headline: "Staff Engineer",
  relevance_score: 9,
  opportunity_score: 8,
  one_line_reason: "Reason",
  duplicate_warning: {
    posted_at: "2026-12-04T18:00:00Z",
    final_comment: htmlPayload,
  },
  drafts: [
    {
      angle: "experience",
      text: "Draft text",
      adds_beyond_existing: htmlPayload,
    },
  ],
});

const dupBanner = elements.get("duplicate-banner");
assert.equal(dupBanner.style.display, "block");
assert.equal(dupBanner.childNodes.length, 4);
assert.ok(dupBanner.childNodes[0] instanceof FakeTextNode);
assert.equal(dupBanner.childNodes[0].textContent, "⚠️ ");
assert.equal(dupBanner.childNodes[1].tagName, "STRONG");
assert.equal(dupBanner.childNodes[2].tagName, "BR");
assert.equal(dupBanner.childNodes[3].tagName, "EM");
assert.equal(dupBanner.childNodes[3].childNodes.length, 0);
assert.equal(dupBanner.childNodes[3].textContent, `"${htmlPayload}"`);

const insightEl = elements.get("draft-insight");
assert.equal(insightEl.childNodes.length, 2);
assert.equal(insightEl.childNodes[0].tagName, "STRONG");
assert.equal(insightEl.childNodes[0].textContent, "Adds beyond existing:");
assert.equal(insightEl.childNodes[1].tagName, "SPAN");
assert.equal(insightEl.childNodes[1].childNodes.length, 0);
assert.equal(insightEl.childNodes[1].textContent, htmlPayload);
"""
    proc = subprocess.run(
        [node_bin, "-e", harness, str(sidepanel_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Node DOM test failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"

