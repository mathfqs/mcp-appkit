"""Browser tests of the preview host + Metrics Explorer (AC11, AC13 to AC19).

AC19 (no console errors) is enforced for every test by the `host` fixture.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import Any

import pytest
from playwright.sync_api import FrameLocator, Page, expect

pytestmark = pytest.mark.e2e

TIMEOUT_MS = 15_000


def log_entries(page: Page) -> list[dict[str, Any]]:
    return page.locator("#message-log > li").evaluate_all(
        """items => items.map(li => ({
            direction: li.dataset.direction,
            method: li.dataset.method,
            kind: li.dataset.kind,
            text: li.textContent,
        }))"""
    )


def find(entries: list[dict[str, Any]], direction: str, method: str, kind: str) -> int:
    for index, entry in enumerate(entries):
        if (entry["direction"], entry["method"], entry["kind"]) == (direction, method, kind):
            return index
    raise AssertionError(f"no {direction} {method} {kind} in log: {[(e['direction'], e['method']) for e in entries]}")


def wait_for_log(page: Page, direction: str, method: str, kind: str, contains: str = "") -> None:
    selector = f'#message-log > li[data-direction="{direction}"][data-method="{method}"][data-kind="{kind}"]'
    locator = page.locator(selector)
    if contains:
        page.wait_for_function(
            """([selector, text]) => Array.from(document.querySelectorAll(selector))
                .some(li => li.textContent.includes(text))""",
            arg=[selector, contains],
            timeout=TIMEOUT_MS,
        )
    else:
        expect(locator.first).to_be_attached(timeout=TIMEOUT_MS)


def open_explorer(page: Page, arguments: str | None = None) -> FrameLocator:
    expect(page.get_by_test_id("connection")).to_contain_text("Connected to metrics-explorer", timeout=TIMEOUT_MS)
    expect(page.get_by_test_id("tool-select")).to_have_value("open_metrics_explorer")
    if arguments is not None:
        page.get_by_test_id("tool-args").fill(arguments)
    call = page.get_by_test_id("call-tool")
    expect(call).to_be_enabled()
    call.click()
    frame = page.frame_locator("#view-frame")
    expect(frame.get_by_test_id("status")).to_have_text("Live", timeout=TIMEOUT_MS)
    return frame


def test_ac13_renders_kpis_chart_and_table(host: Page) -> None:
    frame = open_explorer(host)
    expect(frame.get_by_test_id("kpi-total")).to_have_text("$12.43M")
    expect(frame.get_by_test_id("kpi-records")).to_have_text("4,380")
    expect(frame.get_by_test_id("kpi-top")).to_have_text("North")
    expect(frame.locator('[data-testid="bar-chart-svg"] rect.bar')).to_have_count(4)
    expect(frame.get_by_test_id("row")).to_have_count(4)
    expect(frame.get_by_test_id("row").first).to_contain_text("North")
    # Host panels show the tool input and the CallToolResult.
    expect(host.get_by_test_id("panel-tool-input")).to_contain_text('"dataset": "sales"')
    expect(host.get_by_test_id("panel-tool-result")).to_contain_text('"kind": "explorer_state"')


def test_ac11_lifecycle_message_order(host: Page) -> None:
    open_explorer(host)
    wait_for_log(host, "out", "ui/notifications/tool-result", "notification")
    entries = log_entries(host)
    init_request = find(entries, "in", "ui/initialize", "request")
    init_response = find(entries, "out", "ui/initialize", "response")
    initialized = find(entries, "in", "ui/notifications/initialized", "notification")
    tool_input = find(entries, "out", "ui/notifications/tool-input", "notification")
    tool_result = find(entries, "out", "ui/notifications/tool-result", "notification")
    assert init_request < init_response < initialized < tool_input < tool_result
    # Nothing but the initialize response goes to the View before `initialized`.
    before = [e for e in entries[:initialized] if e["direction"] == "out"]
    assert [(e["method"], e["kind"]) for e in before] == [("ui/initialize", "response")]
    assert '"protocolVersion": "2026-01-26"' in entries[init_request]["text"]


def test_ac14_filter_change_calls_query_metrics(host: Page) -> None:
    frame = open_explorer(host)
    total = frame.get_by_test_id("kpi-total")
    expect(total).to_have_text("$12.43M")
    frame.locator('[data-testid="filter-regions"] .chip[data-value="North"]').click()
    wait_for_log(host, "in", "tools/call", "request", contains='"query_metrics"')
    wait_for_log(host, "out", "tools/call", "response")
    expect(total).not_to_have_text("$12.43M", timeout=TIMEOUT_MS)
    expect(frame.get_by_test_id("row")).to_have_count(3)
    expect(frame.get_by_test_id("kpi-records")).to_have_text("3,285")

    frame.get_by_test_id("filter-group-by").select_option("month")
    expect(frame.get_by_test_id("row")).to_have_count(12, timeout=TIMEOUT_MS)
    frame.get_by_test_id("filter-dataset").select_option("support")
    expect(frame.get_by_test_id("subtitle")).to_contain_text("Support - Tickets by month", timeout=TIMEOUT_MS)
    expect(frame.locator('[data-testid="filter-channels"] .chip[data-value="Chat"]')).to_be_visible()


def test_ac15_row_click_shows_detail_chart(host: Page) -> None:
    frame = open_explorer(host)
    frame.get_by_test_id("row").first.click()
    wait_for_log(host, "in", "tools/call", "request", contains='"get_metric_detail"')
    expect(frame.get_by_test_id("detail")).to_be_visible(timeout=TIMEOUT_MS)
    line = frame.get_by_test_id("detail-line")
    expect(line).to_be_attached(timeout=TIMEOUT_MS)
    points = line.get_attribute("points") or ""
    assert len(points.split(" ")) == 365
    expect(frame.locator("#detail-title")).to_contain_text("North - daily revenue")


def test_ac16_send_selection_to_model(host: Page) -> None:
    frame = open_explorer(host)
    frame.get_by_test_id("send-context").click()
    entry = host.get_by_test_id("model-context-entry")
    expect(entry).to_have_count(1, timeout=TIMEOUT_MS)
    expect(entry).to_contain_text("Metrics Explorer selection: Sales revenue by region")
    expect(entry).to_contain_text('"structuredContent"')
    expect(frame.get_by_test_id("action-status")).to_have_text("Selection sent to the model context.")
    wait_for_log(host, "in", "ui/update-model-context", "request")

    frame.get_by_test_id("ask").click()
    expect(host.get_by_test_id("message-entry")).to_contain_text("what stands out about North", timeout=TIMEOUT_MS)


def test_ac17_theme_toggle_updates_data_theme(host: Page) -> None:
    frame = open_explorer(host)
    html = frame.locator("html")
    expect(html).to_have_attribute("data-theme", "light")
    host.get_by_test_id("theme-toggle").click()
    expect(html).to_have_attribute("data-theme", "dark", timeout=TIMEOUT_MS)
    wait_for_log(host, "out", "ui/notifications/host-context-changed", "notification")
    background = html.evaluate("el => el.style.getPropertyValue('--color-background-primary')")
    assert background == "#071324"
    host.get_by_test_id("theme-toggle").click()
    expect(html).to_have_attribute("data-theme", "light", timeout=TIMEOUT_MS)


def iframe_height(page: Page) -> float:
    box = page.locator("#view-frame").bounding_box()
    assert box is not None
    return box["height"]


def wait_until(condition: Callable[[], bool], timeout_s: float = TIMEOUT_MS / 1000) -> None:
    deadline = time.monotonic() + timeout_s
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("condition not met in time")
        time.sleep(0.05)


def test_ac18_iframe_height_follows_content(host: Page) -> None:
    frame = open_explorer(host)
    expect(host.locator("#view-frame")).to_have_attribute(
        "data-reported-height", re.compile(r"^\d+$"), timeout=TIMEOUT_MS
    )
    wait_for_log(host, "in", "ui/notifications/size-changed", "notification")

    def content_height() -> float:
        return frame.locator("html").evaluate("el => el.getBoundingClientRect().height")

    def iframe_fits_content() -> bool:
        return abs(iframe_height(host) - content_height()) <= 2

    wait_until(iframe_fits_content)
    before = iframe_height(host)
    assert before > 300

    frame.get_by_test_id("row").first.click()
    expect(frame.get_by_test_id("detail-line")).to_be_attached(timeout=TIMEOUT_MS)
    wait_until(lambda: iframe_height(host) > before + 100 and iframe_fits_content())
    sizes = [e for e in log_entries(host) if e["method"] == "ui/notifications/size-changed"]
    assert len(sizes) >= 2


def test_invalid_filter_shows_inline_error(host: Page) -> None:
    frame = open_explorer(host)
    frame.get_by_test_id("filter-date-from").fill("2025-12-01")
    frame.get_by_test_id("filter-date-to").fill("2025-01-15")
    banner = frame.get_by_test_id("banner")
    expect(banner).to_be_visible(timeout=TIMEOUT_MS)
    expect(banner).to_have_attribute("data-kind", "error")
    expect(banner).to_contain_text("must not be after 'date_to'")
    expect(frame.get_by_test_id("status")).to_have_text("Error")
    # The previous data stays on screen.
    expect(frame.get_by_test_id("row")).to_have_count(4)


def test_cancel_sends_tool_cancelled(host: Page) -> None:
    expect(host.get_by_test_id("connection")).to_contain_text("Connected", timeout=TIMEOUT_MS)
    host.get_by_test_id("hold-result").check()
    expect(host.get_by_test_id("call-tool")).to_be_enabled()
    host.get_by_test_id("call-tool").click()
    frame = host.frame_locator("#view-frame")
    expect(frame.get_by_test_id("status")).to_have_text("Loading", timeout=TIMEOUT_MS)
    expect(host.get_by_test_id("deliver")).to_be_enabled(timeout=TIMEOUT_MS)
    host.get_by_test_id("cancel").click()
    expect(frame.get_by_test_id("status")).to_have_text("Cancelled", timeout=TIMEOUT_MS)
    expect(frame.get_by_test_id("banner")).to_have_attribute("data-kind", "cancelled")
    entries = log_entries(host)
    find(entries, "out", "ui/notifications/tool-cancelled", "notification")
    assert all(e["method"] != "ui/notifications/tool-result" for e in entries)


def test_hold_then_deliver(host: Page) -> None:
    expect(host.get_by_test_id("connection")).to_contain_text("Connected", timeout=TIMEOUT_MS)
    host.get_by_test_id("hold-result").check()
    expect(host.get_by_test_id("call-tool")).to_be_enabled()
    host.get_by_test_id("call-tool").click()
    frame = host.frame_locator("#view-frame")
    expect(frame.get_by_test_id("subtitle")).to_contain_text("Loading", timeout=TIMEOUT_MS)
    host.get_by_test_id("deliver").click()
    expect(frame.get_by_test_id("status")).to_have_text("Live", timeout=TIMEOUT_MS)


def test_teardown_removes_view(host: Page) -> None:
    open_explorer(host)
    host.get_by_test_id("teardown").click()
    wait_for_log(host, "out", "ui/resource-teardown", "request")
    wait_for_log(host, "in", "ui/resource-teardown", "response")
    expect(host.locator("#view-frame")).to_have_count(0, timeout=TIMEOUT_MS)
    expect(host.get_by_test_id("view-state")).to_have_text("No view mounted")


def test_open_link_rejects_non_http_urls(host: Page) -> None:
    frame = open_explorer(host)
    html = frame.locator("html")
    message = html.evaluate(
        "() => window.McpAppBridge.openLink('javascript:alert(1)').then(() => 'opened', e => e.message)"
    )
    assert message == "Only http: and https: links can be opened."
    # A View that bypasses the bridge check is still refused by the host.
    html.evaluate(
        """() => window.parent.postMessage({jsonrpc: '2.0', id: 'raw-1', method: 'ui/open-link',
            params: {url: 'javascript:alert(1)'}}, '*')"""
    )
    wait_for_log(host, "out", "ui/open-link", "error")


def test_host_ignores_messages_not_from_the_view(host: Page) -> None:
    open_explorer(host)
    host.evaluate(
        """() => window.postMessage({jsonrpc: '2.0', id: 1, method: 'ui/message',
            params: {role: 'user', content: [{type: 'text', text: 'spoofed'}]}}, '*')"""
    )
    host.wait_for_timeout(300)
    assert all(e["method"] != "ui/message" for e in log_entries(host))
    expect(host.get_by_test_id("message-entry")).to_have_count(0)


def test_bridge_pins_parent_origin(host: Page, preview_url: str) -> None:
    frame = open_explorer(host)
    origin = frame.locator("html").evaluate("() => window.McpAppBridge.parentOrigin")
    assert origin == preview_url.rstrip("/")
    sandbox = frame.locator("html").evaluate("() => window.location.origin")
    assert sandbox.startswith("http://localhost:")
    assert sandbox != origin
