"""Browser tests of `mcp-views gallery`: card rendering, actions, inspector, text fallback and hot reload.

No console errors are allowed in any test (enforced by the `gallery` fixture).
"""

from __future__ import annotations

import re
import time
from pathlib import Path

import pytest
from playwright.sync_api import FrameLocator, Page, Route, expect

pytestmark = pytest.mark.e2e

TIMEOUT_MS = 20_000


def open_gallery(page: Page) -> FrameLocator:
    expect(page.get_by_test_id("connection")).to_contain_text("Connected to mcp-views-gallery", timeout=TIMEOUT_MS)
    expect(page.get_by_test_id("tool-select")).to_have_value("show_gallery")
    call = page.get_by_test_id("call-tool")
    expect(call).to_be_enabled()
    call.click()
    frame = page.frame_locator("#view-frame")
    expect(frame.get_by_test_id("cards-root")).to_have_attribute("data-state", "ready", timeout=TIMEOUT_MS)
    return frame


def inspector_entry(page: Page, direction: str, method: str, kind: str, contains: str = "") -> None:
    selector = f'#message-log > li[data-direction="{direction}"][data-method="{method}"][data-kind="{kind}"]'
    locator = page.locator(selector)
    if contains:
        locator = locator.filter(has_text=contains)
    expect(locator.first).to_be_attached(timeout=TIMEOUT_MS)


# Read in a single JS task, so the list and the label are seen at the same instant.
INSPECTOR_STATE = """() => {
  const items = Array.from(document.getElementById('message-log').children);
  return {
    total: items.length,
    visible: items.filter(li => !li.hidden).length,
    label: document.querySelector('[data-testid="inspector-count"]').textContent,
  };
}"""

# Well above the View's resize debounce (50 ms) and the host's (150 ms).
INSPECTOR_QUIET_MS = 750


def settled_inspector_total(page: Page) -> int:
    """Wait until the inspector log stops growing and its label agrees with it, then return the total.

    Late events (a debounced `ui/notifications/size-changed`, for example) can arrive after the
    tool result, so a single `count()` snapshot races with the "N events" label.
    """
    deadline = time.monotonic() + TIMEOUT_MS / 1000
    last: dict[str, object] | None = None
    since = time.monotonic()
    while True:
        state = page.evaluate(INSPECTOR_STATE)
        now = time.monotonic()
        if state != last:
            last, since = state, now
        elif state["label"] == f"{state['total']} events" and now - since >= INSPECTOR_QUIET_MS / 1000:
            return int(state["total"])
        if now > deadline:
            raise AssertionError(f"inspector log did not settle: {state}")
        page.wait_for_timeout(100)


def test_gallery_renders_every_primitive_and_variant(gallery: Page) -> None:
    frame = open_gallery(gallery)
    for variant in ("native", "status", "hero"):
        expect(frame.locator(f'[data-testid="card"][data-variant="{variant}"]').first).to_be_visible()
    for testid in ("carousel", "diff", "grid", "stack", "metric", "table", "list", "timeline", "badge", "status"):
        expect(frame.get_by_test_id(testid).first).to_be_attached()
    expect(frame.locator('[data-testid="card"][data-state="error"]')).to_have_count(1)
    # Carousel cards are sorted by priority (highest first).
    titles = frame.locator('[data-testid="carousel"] [data-testid="card-title"]').all_text_contents()
    assert titles == ["Blue Notebook", "Morning Pages", "Pocket Planner", "Night Shift"]
    # Diff rows: changed and unchanged fields, added and removed lines.
    expect(frame.locator('[data-testid="diff-field"][data-changed="true"]')).to_have_count(2)
    expect(frame.locator('[data-testid="diff-line"][data-op="add"]')).to_have_count(2)
    # No resourceDomains are declared: no <img> at all, explicit placeholders instead.
    expect(frame.locator("img")).to_have_count(0)
    expect(frame.get_by_test_id("image-empty").filter(has_text="Image unavailable")).to_be_visible()
    expect(frame.locator('[data-testid="avatar"]').filter(has_text="BA")).to_be_visible()


def test_gallery_theme_follows_host(gallery: Page) -> None:
    frame = open_gallery(gallery)
    html = frame.locator("html")
    card = frame.locator('[data-testid="card"][data-variant="native"]').first
    light = card.evaluate("el => getComputedStyle(el).backgroundColor")
    gallery.get_by_test_id("theme-toggle").click()
    expect(html).to_have_attribute("data-theme", "dark", timeout=TIMEOUT_MS)
    dark = card.evaluate("el => getComputedStyle(el).backgroundColor")
    assert light != dark
    gallery.get_by_test_id("theme-toggle").click()
    expect(html).to_have_attribute("data-theme", "light", timeout=TIMEOUT_MS)


def test_prompt_action_sends_ui_message(gallery: Page) -> None:
    frame = open_gallery(gallery)
    frame.get_by_role("button", name="Ask about cards").click()
    inspector_entry(gallery, "in", "ui/message", "request")
    expect(gallery.get_by_test_id("message-entry")).to_contain_text("Explain how mcp-views cards work")
    expect(frame.get_by_test_id("action-status")).to_contain_text("Suggested to the conversation")


def test_tool_action_calls_app_only_tool_and_replaces_the_view(gallery: Page) -> None:
    frame = open_gallery(gallery)
    frame.get_by_role("button", name="Refresh stock").click()
    inspector_entry(gallery, "in", "tools/call", "request", contains="gallery_refresh")
    inspector_entry(gallery, "out", "tools/call", "response")
    expect(frame.get_by_test_id("carousel")).to_have_count(0, timeout=TIMEOUT_MS)
    expect(frame.get_by_test_id("card-title")).to_have_text("Field Notes")
    expect(frame.get_by_test_id("badge")).to_contain_text("refreshed x")
    expect(frame.get_by_test_id("action-status")).to_contain_text("Field Notes")


def test_diff_confirm_action(gallery: Page) -> None:
    frame = open_gallery(gallery)
    frame.get_by_role("button", name="Apply changes").click()
    inspector_entry(gallery, "in", "tools/call", "request", contains="gallery_apply")
    expect(frame.get_by_test_id("card-title")).to_have_text("Price update applied", timeout=TIMEOUT_MS)


def test_link_action_opens_http_url_with_noopener(gallery: Page) -> None:
    frame = open_gallery(gallery)
    frame.get_by_role("button", name="Project page").click()
    inspector_entry(gallery, "out", "ui/open-link", "response")
    opened = gallery.evaluate("() => window.__opened")
    assert opened == [["https://github.com/mathfqs/mcp-views", "_blank", "noopener,noreferrer"]]
    # A View cannot get a javascript: URL opened, even by bypassing cards.js.
    frame.locator("html").evaluate(
        """() => window.parent.postMessage({jsonrpc: '2.0', id: 'raw-link', method: 'ui/open-link',
            params: {url: 'javascript:alert(1)'}}, '*')"""
    )
    inspector_entry(gallery, "out", "ui/open-link", "error")
    assert gallery.evaluate("() => window.__opened.length") == 1


CREDENTIALED_URL = "https://user:pass@example.com/"

# A crafted card result the Python models would refuse (credentialed link), delivered by the host page
# straight to the View, so the client-side checks in cards.js, bridge.js and host.js are exercised on their own.
DELIVER_LINKS = """(credentialed) => {
  const frame = document.getElementById('view-frame');
  const action = (label, href) => ({type: 'action', kind: 'link', label, style: 'secondary', arguments: {}, href});
  const view = {type: 'card', title: 'Links', variant: 'native', body: [], priority: 0,
    actions: [action('Safe link', 'https://example.com/'), action('Credentialed link', credentialed)]};
  frame.contentWindow.postMessage({jsonrpc: '2.0', method: 'ui/notifications/tool-result',
    params: {content: [], structuredContent: {kind: 'mcp-views/cards', version: 1, view}}},
    new URL(frame.src).origin);
}"""


def test_link_actions_reject_credentialed_urls(gallery: Page) -> None:
    frame = open_gallery(gallery)
    gallery.evaluate(DELIVER_LINKS, CREDENTIALED_URL)
    expect(frame.get_by_test_id("card-title")).to_have_text("Links", timeout=TIMEOUT_MS)

    # cards.js refuses the credentialed link before it reaches the bridge or the host.
    frame.get_by_role("button", name="Credentialed link").click()
    expect(frame.get_by_test_id("action-status")).to_have_text(
        "Only http and https links without credentials can be opened."
    )
    expect(gallery.locator('#message-log > li[data-method="ui/open-link"]')).to_have_count(0)

    # A normal https link still opens.
    frame.get_by_role("button", name="Safe link").click()
    inspector_entry(gallery, "out", "ui/open-link", "response")
    assert gallery.evaluate("() => window.__opened") == [["https://example.com/", "_blank", "noopener,noreferrer"]]

    html = frame.locator("html")
    message = html.evaluate(
        "(_html, url) => window.McpAppBridge.openLink(url).then(() => 'opened', e => e.message)", CREDENTIALED_URL
    )
    assert message == "Links with embedded credentials cannot be opened."

    # A View that bypasses cards.js and the bridge is still refused by the host.
    html.evaluate(
        """(_html, url) => window.parent.postMessage({jsonrpc: '2.0', id: 'raw-credentials', method: 'ui/open-link',
            params: {url}}, '*')""",
        CREDENTIALED_URL,
    )
    inspector_entry(gallery, "out", "ui/open-link", "error", contains="embedded credentials")
    assert gallery.evaluate("() => window.__opened.length") == 1


def test_inspector_filters_expands_and_clears(gallery: Page) -> None:
    open_gallery(gallery)
    inspector_entry(gallery, "out", "ui/notifications/tool-result", "notification")
    inspector_entry(gallery, "rpc", "tools/call", "response")
    entries = gallery.locator("#message-log > li")
    total = settled_inspector_total(gallery)
    assert total >= 8
    expect(entries).to_have_count(total)
    expect(gallery.get_by_test_id("inspector-count")).to_have_text(f"{total} events")

    gallery.get_by_test_id("inspector-filter").fill("tool-result")
    visible = gallery.locator("#message-log > li:not([hidden])")
    expect(visible).to_have_count(1)
    expect(visible.first).to_have_attribute("data-method", "ui/notifications/tool-result")
    expect(gallery.get_by_test_id("inspector-count")).to_have_text(re.compile(r"^1 of \d+ events$"))
    # Label, list and filter read atomically: an event arriving after the settle point keeps them consistent.
    state = gallery.evaluate(INSPECTOR_STATE)
    assert state["visible"] == 1
    assert state["total"] >= total
    assert state["label"] == f"1 of {state['total']} events"

    gallery.get_by_test_id("inspector-filter").fill("")
    gallery.get_by_test_id("inspector-direction").select_option("rpc")
    directions = set(visible.evaluate_all("items => items.map(li => li.dataset.direction)"))
    assert directions == {"rpc"}

    first = visible.first
    first.locator("summary").click()
    payload = first.get_by_test_id("inspector-payload")
    expect(payload).to_be_visible()
    expect(payload).to_contain_text('"show_gallery"')
    expect(first).to_contain_text("Host -> Server")

    gallery.get_by_test_id("inspector-direction").select_option("all")
    gallery.get_by_test_id("clear-log").click()
    expect(entries).to_have_count(0)
    expect(gallery.get_by_test_id("inspector-count")).to_have_text("0 events")


def test_text_fallback_simulator(gallery: Page) -> None:
    open_gallery(gallery)
    expect(gallery.get_by_test_id("text-fallback-panel")).to_be_hidden()
    gallery.get_by_test_id("mode-text").click()
    expect(gallery.get_by_test_id("mode-text")).to_have_attribute("aria-pressed", "true")
    expect(gallery.get_by_test_id("view-container")).to_be_hidden()
    text = gallery.get_by_test_id("text-fallback")
    expect(text).to_be_visible()
    expect(text).to_contain_text("# Declarative views for MCP Apps")
    expect(text).to_contain_text("- SKU: FN-048")
    expect(text).to_contain_text("Actions in the view:")
    content = text.text_content() or ""
    assert "images.example.com" not in content
    assert "signature" not in content
    expect(gallery.get_by_test_id("text-fallback-note")).to_contain_text("1 content item(s)")
    gallery.get_by_test_id("mode-view").click()
    expect(gallery.get_by_test_id("view-container")).to_be_visible()
    expect(gallery.locator("#view-frame")).to_be_visible()


def generation(page: Page) -> int:
    return int(page.get_by_test_id("view-container").get_attribute("data-generation") or "0")


def test_reload_view_button_remounts_the_view(gallery: Page) -> None:
    frame = open_gallery(gallery)
    before = generation(gallery)
    frame.get_by_role("button", name="Refresh stock").click()
    expect(frame.get_by_test_id("carousel")).to_have_count(0, timeout=TIMEOUT_MS)
    gallery.get_by_test_id("reload-view").click()
    expect(gallery.get_by_test_id("view-container")).to_have_attribute(
        "data-generation", str(before + 1), timeout=TIMEOUT_MS
    )
    inspector_entry(gallery, "rpc", "/api/reload", "response")
    expect(gallery.get_by_test_id("view-generation")).to_have_text(f"reload #{before + 1}")
    # A fresh View with the original tool call (the refreshed card is gone).
    frame = gallery.frame_locator("#view-frame")
    expect(frame.get_by_test_id("cards-root")).to_have_attribute("data-state", "ready", timeout=TIMEOUT_MS)
    expect(frame.get_by_test_id("carousel")).to_be_visible()
    expect(gallery.get_by_test_id("reload-error")).to_be_hidden()


def test_watch_hot_reload(gallery: Page, gallery_watch_dir: Path) -> None:
    open_gallery(gallery)
    pill = gallery.get_by_test_id("watch-state")
    expect(pill).to_have_text("Watching 1 path(s)")
    before = generation(gallery)
    (gallery_watch_dir / "view.txt").write_text(f"changed {before}", encoding="utf-8")
    expect(gallery.get_by_test_id("view-container")).to_have_attribute(
        "data-generation", str(before + 1), timeout=30_000
    )
    expect(pill).to_contain_text("Reloaded 1 file(s)")
    inspector_entry(gallery, "rpc", "reload (watch)", "notification")
    frame = gallery.frame_locator("#view-frame")
    expect(frame.get_by_test_id("cards-root")).to_have_attribute("data-state", "ready", timeout=TIMEOUT_MS)


def open_tool(page: Page, tool: str) -> FrameLocator:
    expect(page.get_by_test_id("connection")).to_contain_text("Connected to mcp-views-gallery", timeout=TIMEOUT_MS)
    page.get_by_test_id("tool-select").select_option(tool)
    call = page.get_by_test_id("call-tool")
    expect(call).to_be_enabled()
    call.click()
    frame = page.frame_locator("#view-frame")
    expect(frame.get_by_test_id("cards-root")).to_have_attribute("data-state", "ready", timeout=TIMEOUT_MS)
    return frame


def test_brand_theme_tokens_apply_in_light_and_dark(gallery: Page) -> None:
    frame = open_tool(gallery, "show_brand_theme")
    html = frame.locator("html")
    root = frame.get_by_test_id("cards-root")
    regular = frame.locator('[data-card-id="issue-1038"]')
    urgent = frame.locator('[data-card-id="issue-1042"]')
    regular_button = regular.get_by_role("button", name="Mark as fixed")
    urgent_button = urgent.get_by_role("button", name="Mark as fixed")
    regular_reply = regular.get_by_role("button", name="Draft a reply")
    urgent_reply = urgent.get_by_role("button", name="Draft a reply")

    if html.get_attribute("data-theme") == "dark":
        gallery.get_by_test_id("theme-toggle").click()
    expect(html).to_have_attribute("data-theme", "light", timeout=TIMEOUT_MS)
    # Light: the tool-level brand Theme (base + light variant), applied as custom properties.
    expect(root).to_have_class(re.compile(r"\bmv-themed\b"))
    expect(root).to_have_attribute("data-theme-mode", "light")
    expect(regular_button).to_have_css("background-color", "rgb(37, 99, 235)")
    expect(regular).to_have_css("background-color", "rgb(255, 255, 255)")
    expect(regular).to_have_css("border-top-color", "rgb(217, 225, 236)")
    expect(regular).to_have_css("border-top-left-radius", "8px")
    expect(regular).to_have_css("font-family", re.compile("Inter"))
    expect(regular_button).to_have_css("color", "rgb(255, 255, 255)")
    # The per-view Theme on the urgent card overrides only its border: its actions match the sibling cards.
    expect(urgent).to_have_css("border-top-color", "rgb(37, 99, 235)")
    expect(urgent).to_have_css("background-color", "rgb(255, 255, 255)")
    expect(urgent_button).to_have_css("background-color", "rgb(37, 99, 235)")
    expect(urgent_button).to_have_css("color", "rgb(255, 255, 255)")
    for reply in (regular_reply, urgent_reply):
        expect(reply).to_have_css("border-top-color", "rgb(226, 232, 240)")
        expect(reply).to_have_css("background-color", "rgba(0, 0, 0, 0)")

    gallery.get_by_test_id("theme-toggle").click()
    expect(html).to_have_attribute("data-theme", "dark", timeout=TIMEOUT_MS)
    # Dark: the dark variant switches live, without a new tool call.
    expect(root).to_have_attribute("data-theme-mode", "dark")
    # One dark primary on every card: #2563EB with white text (5.17:1), never a white or mid-blue button.
    expect(regular).to_have_css("background-color", "rgb(11, 22, 40)")
    expect(regular).to_have_css("color", "rgb(248, 250, 252)")
    expect(regular).to_have_css("border-top-color", "rgb(30, 51, 82)")
    expect(urgent).to_have_css("background-color", "rgb(11, 22, 40)")
    expect(urgent).to_have_css("border-top-color", "rgb(37, 99, 235)")
    for button in (regular_button, urgent_button):
        expect(button).to_have_css("background-color", "rgb(37, 99, 235)")
        expect(button).to_have_css("color", "rgb(255, 255, 255)")
    for reply in (regular_reply, urgent_reply):
        expect(reply).to_have_css("border-top-color", "rgb(42, 67, 101)")
        expect(reply).to_have_css("background-color", "rgba(0, 0, 0, 0)")
        expect(reply).to_have_css("color", "rgb(248, 250, 252)")

    # A tool action keeps the brand theme on the replaced view.
    regular_button.click()
    expect(frame.get_by_test_id("card")).to_have_count(1, timeout=TIMEOUT_MS)
    expect(frame.get_by_test_id("card-title")).to_have_text("Search ignores accents")
    expect(frame.get_by_test_id("status")).to_contain_text("Fixed")
    expect(root).to_have_attribute("data-theme-mode", "dark")
    expect(frame.get_by_test_id("card")).to_have_css("background-color", "rgb(11, 22, 40)")
    gallery.get_by_test_id("theme-toggle").click()
    expect(html).to_have_attribute("data-theme", "light", timeout=TIMEOUT_MS)


def _srgb(css_color: str) -> tuple[float, float, float]:
    """Channels (0 to 1) of a computed `rgb()`/`rgba()` or `color(srgb ...)` value."""
    numbers = [float(n) for n in re.findall(r"[\d.]+", css_color)]
    if css_color.startswith("color(srgb"):
        return numbers[0], numbers[1], numbers[2]
    return numbers[0] / 255, numbers[1] / 255, numbers[2] / 255


def _contrast(first: str, second: str) -> float:
    def luminance(css_color: str) -> float:
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in _srgb(css_color)]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_dark_mode_primary_and_avatar_contrast(gallery: Page) -> None:
    frame = open_gallery(gallery)
    html = frame.locator("html")
    if html.get_attribute("data-theme") != "dark":
        gallery.get_by_test_id("theme-toggle").click()
    expect(html).to_have_attribute("data-theme", "dark", timeout=TIMEOUT_MS)
    # The default dark theme and the host chrome share the brand dark primary: #2563EB, white text.
    primary = frame.locator('[data-card-id="hero"]').get_by_role("button", name="Ask about cards")
    expect(primary).to_have_css("background-color", "rgb(37, 99, 235)")
    expect(primary).to_have_css("color", "rgb(255, 255, 255)")
    call = gallery.get_by_test_id("call-tool")
    expect(call).to_have_css("background-color", "rgb(37, 99, 235)")
    expect(call).to_have_css("color", "rgb(255, 255, 255)")
    secondary = frame.locator('[data-card-id="hero"]').get_by_role("button", name="Review a diff")
    expect(secondary).to_have_css("border-top-color", "rgb(42, 67, 101)")
    expect(secondary).to_have_css("color", "rgb(248, 250, 252)")
    # Avatar initials (accent text on the accent-soft background) meet WCAG AA in dark mode.
    avatar = frame.locator('[data-testid="avatar"]').filter(has_text="PG")
    colors = avatar.evaluate("el => [getComputedStyle(el).color, getComputedStyle(el).backgroundColor]")
    assert _contrast(colors[0], colors[1]) >= 4.5, colors
    gallery.get_by_test_id("theme-toggle").click()
    expect(html).to_have_attribute("data-theme", "light", timeout=TIMEOUT_MS)


def test_gallery_without_theme_keeps_host_tokens(gallery: Page) -> None:
    frame = open_gallery(gallery)
    expect(frame.get_by_test_id("cards-root")).not_to_have_class(re.compile(r"\bmv-themed\b"))
    assert frame.locator(".mv-themed").count() == 0


def test_cards_js_revalidates_tampered_theme_tokens(gallery: Page) -> None:
    """A theme that skipped server validation (tampered in flight) is dropped token by token in the View."""

    def tamper(route: Route) -> None:
        response = route.fetch()
        payload = response.json()
        content = payload["result"]["structuredContent"]
        content["theme"] = {
            "accent": "red;}body{display:none",
            "surface": "url(https://evil.test/x)",
            "text": "#2563EB\n",
            "radius": "expression(alert(1))",
            "font_family": "x;}@import 'https://evil.test/x.css",
            "border": "#123456",
            "dark": {"accent": "<script>", "surface_muted": "rgb(1, 2, 3)"},
        }
        route.fulfill(response=response, json=payload)

    gallery.route("**/api/tools/call", tamper)
    frame = open_gallery(gallery)
    root = frame.get_by_test_id("cards-root")
    expect(root).to_have_class(re.compile(r"\bmv-themed\b"))
    inline = root.evaluate("el => el.getAttribute('style') || ''")
    assert "--app-border: #123456" in inline  # the one valid base token
    for marker in ("evil.test", "expression", "display", "@import", "<script>", "#2563EB"):
        assert marker not in inline, marker
    for prop in ("--app-accent", "--app-bg", "--app-text", "--app-radius", "--app-font"):
        assert root.evaluate(f"el => el.style.getPropertyValue('{prop}')") == "", prop
    expect(frame.locator("body")).to_be_visible()
    # The dark variant's valid token applies only in dark mode.
    gallery.get_by_test_id("theme-toggle").click()
    expect(frame.locator("html")).to_have_attribute("data-theme", "dark", timeout=TIMEOUT_MS)
    expect(root).to_have_attribute("data-theme-mode", "dark")
    assert root.evaluate("el => el.style.getPropertyValue('--app-surface-2')") == "rgb(1, 2, 3)"
    assert root.evaluate("el => el.style.getPropertyValue('--app-accent')") == ""
    gallery.get_by_test_id("theme-toggle").click()


def test_arguments_are_locked_until_the_tool_list_arrives(
    page: Page, gallery_url: str, console_errors: list[str]
) -> None:
    # Regression: "Connected" used to appear before /api/tools resolved, so an edit made right after it
    # was overwritten by the tool's defaults. Hold the tool list back to make that window deterministic.
    held: list[Route] = []
    page.route("**/api/tools", held.append)
    page.goto(gallery_url)
    args = page.get_by_test_id("tool-args")
    page.wait_for_function("() => document.getElementById('server-meta').children.length > 0", timeout=TIMEOUT_MS)
    assert len(held) == 1
    expect(args).to_be_disabled()
    expect(page.get_by_test_id("connection")).not_to_contain_text("Connected")
    held[0].continue_()
    expect(page.get_by_test_id("connection")).to_contain_text("Connected to mcp-views-gallery", timeout=TIMEOUT_MS)
    expect(args).to_be_enabled()
    expect(args).to_have_value(re.compile(r'"section": "all"'))
    assert console_errors == [], "browser console errors:\n" + "\n".join(console_errors)


def test_edited_arguments_survive_a_call(gallery: Page) -> None:
    expect(gallery.get_by_test_id("connection")).to_contain_text("Connected to mcp-views-gallery", timeout=TIMEOUT_MS)
    expect(gallery.get_by_test_id("tool-select")).to_have_value("show_gallery")
    args = gallery.get_by_test_id("tool-args")
    # Edit only after the host has filled the tool's defaults, or the edit could be overwritten.
    expect(args).to_be_enabled()
    expect(args).to_have_value(re.compile(r'"section": "all"'))
    args.fill('{"section": "diff"}')
    gallery.get_by_test_id("call-tool").click()
    frame = gallery.frame_locator("#view-frame")
    expect(frame.get_by_test_id("diff")).to_be_visible(timeout=TIMEOUT_MS)
    expect(gallery.get_by_test_id("call-tool")).to_be_enabled()
    expect(args).to_have_value('{"section": "diff"}')
    # Switching tools fills that tool's defaults.
    gallery.get_by_test_id("tool-select").select_option("show_brand_theme")
    expect(args).to_have_value("{}")
