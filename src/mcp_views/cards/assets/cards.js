/*
 * mcp-views card renderer.
 *
 * Renders the `structuredContent` of a card result ({kind: "mcp-views/cards",
 * version: 1, view: {...}}) with DOM APIs only: createElement, textContent and
 * fixed attribute names. No innerHTML, no HTML strings, no eval.
 *
 * Security:
 *
 * - Every enum that becomes a class name is checked against an allow-list.
 * - Media (Avatar.src, Image.src) is rendered only if it is an http(s) URL whose
 *   origin matches the view's CSP resourceDomains (the same rules as the server,
 *   in mcp_views/cards/media.py); otherwise an explicit placeholder is shown.
 * - Link actions accept http: and https: only (no embedded credentials), and go through ui/open-link
 *   (the host opens them with noopener,noreferrer).
 * - Tool actions go through tools/call; the host enforces tool visibility.
 * - Theme tokens are re-validated here with the same anchored patterns as the
 *   server (mcp_views/cards/models.py) and applied with style.setProperty on
 *   fixed custom property names; nothing is ever written as CSS text.
 */
(function () {
  "use strict";

  var bridge = window.McpAppBridge;
  var ENVELOPE_KIND = "mcp-views/cards";
  var MAX_DEPTH = 8;
  var TONES = ["neutral", "info", "success", "warning", "danger"];
  var STATES = ["ok", "info", "warning", "error", "pending"];
  var TRENDS = ["up", "down", "flat"];
  var VARIANTS = ["native", "status", "hero"];
  var STYLES = ["primary", "secondary", "danger"];
  var SIZES = ["sm", "md", "lg"];
  var STATE_TO_TONE = { ok: "success", info: "info", warning: "warning", error: "danger", pending: "neutral" };
  var TREND_ARROWS = { up: "▲", down: "▼", flat: "▬" };
  var SOURCE_RE = /^(https?):\/\/((?:\*\.)?[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*)(?::([0-9]{1,5}|\*))?(\/[A-Za-z0-9._~%\/-]*)?$/;
  var DEFAULT_PORTS = { "http:": "80", "https:": "443" };

  // Theme tokens -> the custom properties they set (theme.css / cards.css read them).
  var THEME_PROPERTIES = {
    accent: ["--app-accent", "--app-primary"],
    accent_text: ["--app-accent-contrast", "--app-primary-text"],
    surface: ["--app-bg"],
    surface_muted: ["--app-surface", "--app-surface-2"],
    text: ["--app-text"],
    border: ["--app-border"],
    radius: ["--app-radius"],
    font_family: ["--app-font"],
  };
  var THEME_DERIVED = ["--app-accent-soft", "--app-radius-sm"];
  var COLOR_TOKENS = ["accent", "accent_text", "surface", "surface_muted", "text", "border"];
  var HEX_COLOR_RE = /^#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$/;
  var RGB_COLOR_RE =
    /^rgba?\( {0,2}([0-9]{1,3}(?:\.[0-9]{1,4})?)(%?) {0,2}, {0,2}([0-9]{1,3}(?:\.[0-9]{1,4})?)(%?) {0,2}, {0,2}([0-9]{1,3}(?:\.[0-9]{1,4})?)(%?)(?: {0,2}, {0,2}([0-9]{1,3}(?:\.[0-9]{1,4})?)(%?))? {0,2}\)$/;
  var HSL_COLOR_RE =
    /^hsla?\( {0,2}([0-9]{1,3}(?:\.[0-9]{1,4})?)(deg)? {0,2}, {0,2}([0-9]{1,3}(?:\.[0-9]{1,4})?)(%?) {0,2}, {0,2}([0-9]{1,3}(?:\.[0-9]{1,4})?)(%?)(?: {0,2}, {0,2}([0-9]{1,3}(?:\.[0-9]{1,4})?)(%?))? {0,2}\)$/;
  var RADIUS_RE = /^[0-9]{1,3}(?:\.[0-9]{1,3})?(?:px|rem)$/;
  var FONT_NAME = "(?:[A-Za-z][A-Za-z0-9 \\-]{0,63}|\"[A-Za-z0-9][A-Za-z0-9 \\-]{0,63}\"|'[A-Za-z0-9][A-Za-z0-9 \\-]{0,63}')";
  var FONT_FAMILY_RE = new RegExp("^" + FONT_NAME + "(?: {0,2}, {0,2}" + FONT_NAME + "){0,7}$");

  var config = readConfig();
  var root = document.getElementById("mcp-views-root");
  var statusNode = document.getElementById("mcp-views-status");

  // ------------------------------------------------------------------ helpers

  function isObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }

  function readConfig() {
    var node = document.getElementById("mcp-views-config");
    try {
      var data = JSON.parse((node && node.textContent) || "{}");
      return isObject(data) ? data : {};
    } catch (error) {
      return {};
    }
  }

  function pick(value, allowed, fallback) {
    return allowed.indexOf(value) >= 0 ? value : fallback;
  }

  function str(value) {
    if (value === null || value === undefined) {
      return "";
    }
    return typeof value === "string" ? value : String(value);
  }

  function list(value) {
    return Array.isArray(value) ? value : [];
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined && text !== null && text !== "") {
      node.textContent = str(text);
    }
    return node;
  }

  function testId(node, id) {
    node.setAttribute("data-testid", id);
    return node;
  }

  function clear(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function setStatus(text, kind) {
    statusNode.textContent = str(text);
    statusNode.setAttribute("data-kind", kind || "info");
    statusNode.hidden = !text;
  }

  // ------------------------------------------------------------------ media policy

  function resourceDomains() {
    return list(config.resourceDomains).filter(function (item) {
      return typeof item === "string";
    });
  }

  function hostMatches(pattern, host) {
    if (pattern.indexOf("*.") === 0) {
      var suffix = pattern.slice(1);
      return host.length > suffix.length && host.slice(-suffix.length) === suffix;
    }
    return host === pattern;
  }

  function sourceAllows(source, url) {
    var match = SOURCE_RE.exec(source);
    if (!match) {
      return false;
    }
    if (match[1] + ":" !== url.protocol || !hostMatches(match[2].toLowerCase(), url.hostname.toLowerCase())) {
      return false;
    }
    var port = url.port || DEFAULT_PORTS[url.protocol];
    if (match[3] === undefined) {
      if (port !== DEFAULT_PORTS[url.protocol]) {
        return false;
      }
    } else if (match[3] !== "*" && String(parseInt(match[3], 10)) !== port) {
      return false;
    }
    var path = match[4];
    if (path) {
      return path.charAt(path.length - 1) === "/" ? url.pathname.indexOf(path) === 0 : url.pathname === path;
    }
    return true;
  }

  function allowedMediaUrl(src) {
    if (typeof src !== "string" || !src || src.length > 2048) {
      return null;
    }
    var url;
    try {
      url = new URL(src);
    } catch (error) {
      return null;
    }
    if ((url.protocol !== "http:" && url.protocol !== "https:") || url.username || url.password) {
      return null;
    }
    var allowed = resourceDomains().some(function (source) {
      return sourceAllows(source, url);
    });
    return allowed ? url.href : null;
  }

  // ------------------------------------------------------------------ theme tokens

  function alphaOk(value, percent) {
    return value === undefined || parseFloat(value) <= (percent ? 100 : 1);
  }

  function isThemeColor(value) {
    if (HEX_COLOR_RE.test(value)) {
      return true;
    }
    var m = RGB_COLOR_RE.exec(value);
    if (m) {
      return [1, 3, 5].every(function (i) {
        return parseFloat(m[i]) <= (m[i + 1] ? 100 : 255);
      }) && alphaOk(m[7], m[8]);
    }
    m = HSL_COLOR_RE.exec(value);
    if (m) {
      return (
        parseFloat(m[1]) <= 360 &&
        m[4] === "%" &&
        m[6] === "%" &&
        parseFloat(m[3]) <= 100 &&
        parseFloat(m[5]) <= 100 &&
        alphaOk(m[7], m[8])
      );
    }
    return false;
  }

  function themeTokenValid(name, value) {
    if (typeof value !== "string" || !value || value.length > 256) {
      return false;
    }
    if (COLOR_TOKENS.indexOf(name) >= 0) {
      return isThemeColor(value);
    }
    if (name === "radius") {
      return RADIUS_RE.test(value);
    }
    if (name === "font_family") {
      return FONT_FAMILY_RE.test(value);
    }
    return false;
  }

  function themeMode() {
    var attr = document.documentElement.getAttribute("data-theme");
    if (attr === "light" || attr === "dark") {
      return attr;
    }
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  // The tokens of `theme` for `mode`: the light/dark variant first, then the base. Invalid ones are dropped.
  function themeTokens(theme, mode) {
    var tokens = {};
    if (!isObject(theme)) {
      return tokens;
    }
    var variant = isObject(theme[mode]) ? theme[mode] : {};
    Object.keys(THEME_PROPERTIES).forEach(function (name) {
      if (themeTokenValid(name, variant[name])) {
        tokens[name] = variant[name];
      } else if (themeTokenValid(name, theme[name])) {
        tokens[name] = theme[name];
      }
    });
    return tokens;
  }

  var themedNodes = [];

  function paintTheme(node, theme) {
    var style = node.style;
    Object.keys(THEME_PROPERTIES).forEach(function (name) {
      THEME_PROPERTIES[name].forEach(function (property) {
        style.removeProperty(property);
      });
    });
    THEME_DERIVED.forEach(function (property) {
      style.removeProperty(property);
    });
    var mode = themeMode();
    var tokens = themeTokens(theme, mode);
    Object.keys(tokens).forEach(function (name) {
      THEME_PROPERTIES[name].forEach(function (property) {
        style.setProperty(property, tokens[name]);
      });
    });
    if (tokens.accent) {
      style.setProperty("--app-accent-soft", "color-mix(in srgb, " + tokens.accent + " 16%, transparent)");
    }
    if (tokens.radius) {
      style.setProperty("--app-radius-sm", "calc(" + tokens.radius + " * 0.6)");
    }
    var themed = Object.keys(tokens).length > 0;
    node.classList.toggle("mv-themed", themed);
    if (themed) {
      node.setAttribute("data-theme-mode", mode);
    } else {
      node.removeAttribute("data-theme-mode");
    }
  }

  // Apply `theme` to `node` now and again whenever the host switches between light and dark.
  function applyTheme(node, theme) {
    themedNodes = themedNodes.filter(function (entry) {
      return entry.node !== node;
    });
    if (isObject(theme)) {
      themedNodes.push({ node: node, theme: theme });
    }
    paintTheme(node, isObject(theme) ? theme : null);
    return node;
  }

  function repaintThemes() {
    themedNodes.forEach(function (entry) {
      paintTheme(entry.node, entry.theme);
    });
  }

  function watchThemeMode() {
    if (typeof MutationObserver === "function") {
      new MutationObserver(repaintThemes).observe(document.documentElement, {
        attributes: true,
        attributeFilter: ["data-theme"],
      });
    }
    if (window.matchMedia) {
      var query = window.matchMedia("(prefers-color-scheme: dark)");
      if (typeof query.addEventListener === "function") {
        query.addEventListener("change", repaintThemes);
      }
    }
  }

  // ------------------------------------------------------------------ primitives

  function renderBadge(badge) {
    var tone = pick(badge.tone, TONES, "neutral");
    return testId(el("span", "mv-badge mv-tone-" + tone, badge.label), "badge");
  }

  function renderStatus(status) {
    var state = pick(status.state, STATES, "info");
    var node = testId(el("span", "mv-status mv-tone-" + STATE_TO_TONE[state]), "status");
    node.setAttribute("data-state", state);
    node.appendChild(el("span", "mv-status-dot"));
    node.appendChild(el("span", "mv-status-label", status.label));
    if (status.detail) {
      node.appendChild(el("span", "mv-status-detail", status.detail));
    }
    return node;
  }

  function initialsOf(avatar) {
    var initials = str(avatar.initials).trim();
    if (initials) {
      return initials.slice(0, 3).toUpperCase();
    }
    var alt = str(avatar.alt).trim();
    return alt ? alt.charAt(0).toUpperCase() : "?";
  }

  function renderAvatar(avatar) {
    var size = pick(avatar.size, SIZES, "md");
    var node = testId(el("span", "mv-avatar mv-size-" + size), "avatar");
    var src = allowedMediaUrl(avatar.src);
    var showInitials = function () {
      clear(node);
      node.classList.add("mv-avatar-initials");
      node.setAttribute("role", "img");
      node.setAttribute("aria-label", str(avatar.alt) || "Avatar");
      node.appendChild(el("span", null, initialsOf(avatar)));
    };
    if (!src) {
      showInitials();
      return node;
    }
    var img = el("img");
    img.alt = str(avatar.alt);
    img.loading = "lazy";
    img.decoding = "async";
    img.referrerPolicy = "no-referrer";
    img.addEventListener("error", showInitials);
    img.src = src;
    node.appendChild(img);
    return node;
  }

  function ratioOf(image) {
    var match = /^([1-9][0-9]{0,2})[:\/]([1-9][0-9]{0,2})$/.exec(str(image.aspect_ratio));
    return match ? match[1] + " / " + match[2] : null;
  }

  function imagePlaceholder(image) {
    var empty = testId(el("div", "mv-image-empty"), "image-empty");
    empty.setAttribute("role", "img");
    empty.setAttribute("aria-label", str(image.alt) || str(image.empty_label) || "No image");
    empty.appendChild(el("span", "mv-image-empty-icon"));
    empty.appendChild(el("span", "mv-image-empty-label", image.empty_label || "No image"));
    return empty;
  }

  function renderImage(image, extraClass) {
    var figure = testId(el("figure", "mv-image" + (extraClass ? " " + extraClass : "")), "image");
    var frame = el("div", "mv-image-frame");
    var ratio = ratioOf(image);
    if (ratio) {
      frame.style.aspectRatio = ratio;
    }
    var src = allowedMediaUrl(image.src);
    if (src) {
      var img = el("img");
      img.alt = str(image.alt);
      img.loading = "lazy";
      img.decoding = "async";
      img.referrerPolicy = "no-referrer";
      img.addEventListener("error", function () {
        clear(frame);
        frame.appendChild(imagePlaceholder(image));
      });
      img.src = src;
      frame.appendChild(img);
    } else {
      frame.appendChild(imagePlaceholder(image));
    }
    figure.appendChild(frame);
    if (image.caption) {
      figure.appendChild(el("figcaption", null, image.caption));
    }
    return figure;
  }

  function copyButton(value) {
    var button = el("button", "mv-copy", "Copy");
    button.type = "button";
    button.setAttribute("aria-label", "Copy value");
    button.addEventListener("click", function () {
      var clipboard = navigator.clipboard;
      if (!clipboard || typeof clipboard.writeText !== "function") {
        setStatus("Copy is not available in this host.", "error");
        return;
      }
      clipboard.writeText(str(value)).then(
        function () {
          setStatus("Copied.", "success");
        },
        function () {
          setStatus("Copy is not available in this host.", "error");
        }
      );
    });
    return button;
  }

  function renderField(field) {
    var node = testId(el("div", "mv-field"), "field");
    if (field.emphasis) {
      node.classList.add("mv-emphasis");
    }
    if (field.muted) {
      node.classList.add("mv-muted");
    }
    node.appendChild(el("span", "mv-field-label", field.label));
    var value = el("span", "mv-field-value", field.value);
    node.appendChild(value);
    if (field.copyable) {
      node.appendChild(copyButton(field.value));
    }
    return node;
  }

  function renderMetric(metric) {
    var node = testId(el("div", "mv-metric"), "metric");
    node.appendChild(el("span", "mv-metric-label", metric.label));
    var value = el("span", "mv-metric-value", metric.value);
    if (metric.unit) {
      value.appendChild(el("span", "mv-metric-unit", " " + str(metric.unit)));
    }
    node.appendChild(value);
    if (metric.delta || metric.trend) {
      var trend = pick(metric.trend, TRENDS, "flat");
      var delta = el("span", "mv-metric-delta mv-trend-" + trend);
      delta.setAttribute("data-trend", trend);
      delta.appendChild(el("span", "mv-trend-arrow", TREND_ARROWS[trend]));
      if (metric.delta) {
        delta.appendChild(document.createTextNode(" " + str(metric.delta)));
      }
      node.appendChild(delta);
    }
    return node;
  }

  function renderText(block) {
    return testId(el("p", "mv-text" + (block.muted ? " mv-muted" : ""), block.text), "text");
  }

  function renderTable(table) {
    var wrap = testId(el("div", "mv-table-wrap"), "table");
    var rows = list(table.rows);
    var columns = list(table.columns);
    var node = el("table", "mv-table");
    if (table.caption) {
      node.appendChild(el("caption", null, table.caption));
    }
    var head = el("thead");
    var headRow = el("tr");
    columns.forEach(function (column) {
      var th = el("th", null, column);
      th.scope = "col";
      headRow.appendChild(th);
    });
    head.appendChild(headRow);
    node.appendChild(head);
    var body = el("tbody");
    rows.forEach(function (row) {
      var tr = el("tr");
      list(row).forEach(function (cell) {
        tr.appendChild(el("td", null, cell));
      });
      body.appendChild(tr);
    });
    node.appendChild(body);
    wrap.appendChild(node);
    if (!rows.length) {
      wrap.appendChild(el("p", "mv-empty", table.empty_label || "No rows"));
    }
    return wrap;
  }

  function renderList(block) {
    var wrap = testId(el("div", "mv-list-wrap"), "list");
    if (block.title) {
      wrap.appendChild(el("h4", "mv-block-title", block.title));
    }
    var items = list(block.items);
    if (!items.length) {
      wrap.appendChild(el("p", "mv-empty", block.empty_label || "Nothing to show"));
      return wrap;
    }
    var node = el(block.ordered ? "ol" : "ul", "mv-list");
    items.forEach(function (item) {
      if (!isObject(item)) {
        return;
      }
      var li = el("li", "mv-list-item");
      var head = el("div", "mv-list-head");
      head.appendChild(el("span", "mv-list-title", item.title));
      if (isObject(item.badge)) {
        head.appendChild(renderBadge(item.badge));
      }
      li.appendChild(head);
      if (item.description) {
        li.appendChild(el("span", "mv-list-description", item.description));
      }
      if (item.meta) {
        li.appendChild(el("span", "mv-list-meta", item.meta));
      }
      node.appendChild(li);
    });
    wrap.appendChild(node);
    return wrap;
  }

  function renderTimeline(timeline) {
    var wrap = testId(el("div", "mv-timeline-wrap"), "timeline");
    if (timeline.title) {
      wrap.appendChild(el("h4", "mv-block-title", timeline.title));
    }
    var items = list(timeline.items);
    if (!items.length) {
      wrap.appendChild(el("p", "mv-empty", timeline.empty_label || "No events yet"));
      return wrap;
    }
    var node = el("ol", "mv-timeline");
    items.forEach(function (item) {
      if (!isObject(item)) {
        return;
      }
      var li = el("li", "mv-timeline-item mv-tone-" + pick(item.tone, TONES, "neutral"));
      li.appendChild(el("span", "mv-timeline-dot"));
      var content = el("div", "mv-timeline-content");
      if (item.timestamp) {
        content.appendChild(el("time", "mv-timeline-time", item.timestamp));
      }
      content.appendChild(el("span", "mv-timeline-title", item.title));
      if (item.description) {
        content.appendChild(el("span", "mv-timeline-description", item.description));
      }
      li.appendChild(content);
      node.appendChild(li);
    });
    wrap.appendChild(node);
    return wrap;
  }

  // ------------------------------------------------------------------ actions

  function textOf(result) {
    return list(result && result.content)
      .filter(function (item) {
        return isObject(item) && item.type === "text";
      })
      .map(function (item) {
        return str(item.text);
      })
      .join("\n");
  }

  function isHttpUrl(value) {
    try {
      var url = new URL(str(value));
      return (url.protocol === "http:" || url.protocol === "https:") && !url.username && !url.password;
    } catch (error) {
      return false;
    }
  }

  function runAction(action, button) {
    var kind = action.kind;
    var job;
    if (kind === "prompt") {
      job = bridge
        .sendMessage({ role: "user", content: [{ type: "text", text: str(action.message) }] })
        .then(function () {
          setStatus("Suggested to the conversation: " + str(action.message), "success");
        });
    } else if (kind === "tool") {
      job = bridge
        .callServerTool(str(action.tool_name), isObject(action.arguments) ? action.arguments : {})
        .then(function (result) {
          if (result && result.isError) {
            setStatus(textOf(result) || "The tool reported an error.", "error");
            return;
          }
          var envelope = result && result.structuredContent;
          if (isEnvelope(envelope)) {
            renderEnvelope(envelope);
          }
          setStatus(textOf(result) ? firstLine(textOf(result)) : "Done.", "success");
        });
    } else if (kind === "link") {
      if (!isHttpUrl(action.href)) {
        setStatus("Only http and https links without credentials can be opened.", "error");
        return;
      }
      job = bridge.openLink(str(action.href)).then(function () {
        setStatus("Opened " + str(action.href), "success");
      });
    } else {
      return;
    }
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    job
      .catch(function (error) {
        setStatus((error && error.message) || "The action failed.", "error");
      })
      .then(function () {
        button.disabled = false;
        button.removeAttribute("aria-busy");
      });
  }

  function firstLine(text) {
    var line = str(text).split("\n").filter(function (part) {
      return part.trim();
    })[0];
    return line ? line.replace(/^#+\s*/, "") : "Done.";
  }

  function renderAction(action) {
    if (!isObject(action)) {
      return null;
    }
    var style = pick(action.style, STYLES, "secondary");
    var button = testId(el("button", "mv-action mv-action-" + style, action.label), "action");
    button.type = "button";
    button.setAttribute("data-kind", pick(action.kind, ["prompt", "tool", "link"], "unknown"));
    if (action.kind === "link") {
      button.appendChild(el("span", "mv-action-external", " ↗"));
      button.title = str(action.href);
    }
    button.addEventListener("click", function () {
      runAction(action, button);
    });
    return button;
  }

  function renderActions(actions) {
    var row = el("div", "mv-actions");
    list(actions).forEach(function (action) {
      var button = renderAction(action);
      if (button) {
        row.appendChild(button);
      }
    });
    return row.children.length ? row : null;
  }

  // ------------------------------------------------------------------ card and compositions

  function renderBlock(block) {
    if (!isObject(block)) {
      return null;
    }
    switch (block.type) {
      case "field":
        return renderField(block);
      case "metric":
        return renderMetric(block);
      case "text":
        return renderText(block);
      case "table":
        return renderTable(block);
      case "list":
        return renderList(block);
      case "timeline":
        return renderTimeline(block);
      case "image":
        return renderImage(block);
      case "badge":
        return renderBadge(block);
      case "status":
        return renderStatus(block);
      default:
        return null;
    }
  }

  function renderCard(card, depth) {
    var variant = pick(card.variant, VARIANTS, "native");
    var node = applyTheme(testId(el("article", "mv-card mv-variant-" + variant), "card"), card.theme);
    node.setAttribute("data-variant", variant);
    if (card.id) {
      node.setAttribute("data-card-id", str(card.id));
    }
    if (isObject(card.status)) {
      node.setAttribute("data-state", pick(card.status.state, STATES, "info"));
    }
    if (variant === "hero" && isObject(card.image)) {
      node.appendChild(renderImage(card.image, "mv-hero-image"));
    }
    var header = el("header", "mv-card-header");
    if (isObject(card.avatar)) {
      header.appendChild(renderAvatar(card.avatar));
    }
    var heading = el("div", "mv-card-heading");
    if (card.header) {
      heading.appendChild(el("span", "mv-card-eyebrow", card.header));
    }
    heading.appendChild(testId(el("h3", "mv-card-title", card.title), "card-title"));
    if (card.subtitle) {
      heading.appendChild(el("p", "mv-card-subtitle", card.subtitle));
    }
    header.appendChild(heading);
    var tags = el("div", "mv-card-tags");
    if (isObject(card.badge)) {
      tags.appendChild(renderBadge(card.badge));
    }
    if (isObject(card.status)) {
      tags.appendChild(renderStatus(card.status));
    }
    if (tags.children.length) {
      header.appendChild(tags);
    }
    node.appendChild(header);
    if (variant !== "hero" && isObject(card.image)) {
      node.appendChild(renderImage(card.image));
    }
    var blocks = list(card.body);
    if (blocks.length) {
      var body = el("div", "mv-card-body");
      var fields = null;
      blocks.forEach(function (block) {
        var rendered = renderNode(block, depth + 1);
        if (!rendered) {
          return;
        }
        // Consecutive fields share one definition grid.
        if (block.type === "field") {
          if (!fields) {
            fields = el("div", "mv-fields");
            body.appendChild(fields);
          }
          fields.appendChild(rendered);
          return;
        }
        fields = null;
        body.appendChild(rendered);
      });
      node.appendChild(body);
    }
    var actions = renderActions(card.actions);
    if (actions) {
      node.appendChild(actions);
    }
    if (card.footer) {
      node.appendChild(el("footer", "mv-card-footer", card.footer));
    }
    return node;
  }

  function sectionTitle(text) {
    return el("h2", "mv-section-title", text);
  }

  function renderCarousel(carousel, depth) {
    var node = applyTheme(testId(el("section", "mv-carousel"), "carousel"), carousel.theme);
    var head = el("div", "mv-carousel-head");
    head.appendChild(sectionTitle(carousel.title || ""));
    var cards = list(carousel.cards);
    var track = el("div", "mv-carousel-track");
    track.setAttribute("tabindex", "0");
    track.setAttribute("aria-label", str(carousel.title) || "Cards");
    if (cards.length > 1) {
      var nav = el("div", "mv-carousel-nav");
      [
        ["Previous", "‹", -1],
        ["Next", "›", 1],
      ].forEach(function (spec) {
        var button = el("button", "mv-carousel-button", spec[1]);
        button.type = "button";
        button.setAttribute("aria-label", spec[0]);
        testId(button, spec[2] < 0 ? "carousel-prev" : "carousel-next");
        button.addEventListener("click", function () {
          track.scrollBy({ left: spec[2] * Math.max(track.clientWidth * 0.8, 200), behavior: "smooth" });
        });
        nav.appendChild(button);
      });
      head.appendChild(nav);
    }
    node.appendChild(head);
    if (!cards.length) {
      node.appendChild(el("p", "mv-empty", carousel.empty_label || "Nothing to show"));
      return node;
    }
    cards.forEach(function (card) {
      if (isObject(card)) {
        var slide = el("div", "mv-carousel-slide");
        slide.appendChild(renderCard(card, depth + 1));
        track.appendChild(slide);
      }
    });
    node.appendChild(track);
    return node;
  }

  function renderDiff(diff) {
    var node = applyTheme(testId(el("section", "mv-diff mv-card"), "diff"), diff.theme);
    var header = el("header", "mv-card-header");
    var heading = el("div", "mv-card-heading");
    heading.appendChild(el("span", "mv-card-eyebrow", "Review changes"));
    heading.appendChild(testId(el("h3", "mv-card-title", diff.title), "card-title"));
    if (diff.summary) {
      heading.appendChild(el("p", "mv-card-subtitle", diff.summary));
    }
    header.appendChild(heading);
    node.appendChild(header);
    var fields = list(diff.fields);
    if (fields.length) {
      var table = el("table", "mv-table mv-diff-fields");
      var head = el("thead");
      var headRow = el("tr");
      ["Field", "Before", "After"].forEach(function (label) {
        var th = el("th", null, label);
        th.scope = "col";
        headRow.appendChild(th);
      });
      head.appendChild(headRow);
      table.appendChild(head);
      var body = el("tbody");
      fields.forEach(function (field) {
        if (!isObject(field)) {
          return;
        }
        var changed = str(field.before) !== str(field.after) || (field.before === undefined) !== (field.after === undefined);
        var tr = testId(el("tr", changed ? "mv-diff-changed" : "mv-diff-same"), "diff-field");
        tr.setAttribute("data-changed", changed ? "true" : "false");
        tr.appendChild(el("th", null, field.label));
        tr.appendChild(el("td", "mv-diff-before", field.before === undefined ? "\u2014" : field.before));
        tr.appendChild(el("td", "mv-diff-after", field.after === undefined ? "\u2014" : field.after));
        body.appendChild(tr);
      });
      table.appendChild(body);
      var wrap = el("div", "mv-table-wrap");
      wrap.appendChild(table);
      node.appendChild(wrap);
    }
    var lines = list(diff.lines);
    if (lines.length) {
      var code = el("div", "mv-diff-lines");
      code.setAttribute("role", "list");
      lines.forEach(function (line) {
        if (!isObject(line)) {
          return;
        }
        var op = pick(line.op, ["add", "remove", "same"], "same");
        var row = testId(el("div", "mv-diff-line mv-diff-" + op), "diff-line");
        row.setAttribute("role", "listitem");
        row.setAttribute("data-op", op);
        row.appendChild(el("span", "mv-diff-sign", op === "add" ? "+" : op === "remove" ? "-" : " "));
        row.appendChild(el("span", "mv-diff-text", line.text));
        code.appendChild(row);
      });
      node.appendChild(code);
    }
    var actions = renderActions([diff.confirm_action, diff.cancel_action].filter(isObject));
    if (actions) {
      node.appendChild(actions);
    }
    return node;
  }

  function renderContainer(container, kind, depth) {
    var node = applyTheme(testId(el("section", "mv-" + kind), kind), container.theme);
    if (container.title) {
      node.appendChild(sectionTitle(container.title));
    }
    var items = el("div", "mv-" + kind + "-items mv-gap-" + pick(container.gap, SIZES, "md"));
    if (kind === "stack") {
      items.classList.add(container.direction === "horizontal" ? "mv-horizontal" : "mv-vertical");
    } else {
      var columns = Math.max(1, Math.min(6, parseInt(container.columns, 10) || 2));
      items.style.setProperty("--mv-columns", String(columns));
    }
    list(container.items).forEach(function (item) {
      var rendered = renderNode(item, depth + 1);
      if (rendered) {
        items.appendChild(rendered);
      }
    });
    node.appendChild(items);
    return node;
  }

  function renderNode(node, depth) {
    if (!isObject(node) || depth > MAX_DEPTH) {
      return null;
    }
    switch (node.type) {
      case "card":
        return renderCard(node, depth);
      case "carousel":
        return renderCarousel(node, depth);
      case "diff":
        return renderDiff(node);
      case "stack":
        return renderContainer(node, "stack", depth);
      case "grid":
        return renderContainer(node, "grid", depth);
      default:
        return renderBlock(node);
    }
  }

  // ------------------------------------------------------------------ view states

  function isEnvelope(value) {
    return isObject(value) && value.kind === ENVELOPE_KIND && isObject(value.view);
  }

  function showMessage(state, title, detail) {
    clear(root);
    root.setAttribute("data-state", state);
    var box = testId(el("div", "mv-placeholder mv-placeholder-" + state), "placeholder");
    box.appendChild(el("p", "mv-placeholder-title", title));
    if (detail) {
      box.appendChild(el("p", "mv-placeholder-detail", detail));
    }
    root.appendChild(box);
  }

  function renderEnvelope(envelope) {
    themedNodes = themedNodes.filter(function (entry) {
      return entry.node === document.body || entry.node === root;
    });
    var rendered = renderNode(envelope.view, 0);
    if (!rendered) {
      showMessage("empty", "This view has nothing to show.");
      return;
    }
    clear(root);
    applyTheme(root, envelope.theme);
    root.setAttribute("data-state", "ready");
    root.appendChild(rendered);
  }

  function onResult(result) {
    setStatus("");
    if (!isObject(result)) {
      showMessage("error", "The host sent an invalid result.");
      return;
    }
    if (result.isError) {
      showMessage("error", "The tool reported an error.", textOf(result));
      return;
    }
    if (isEnvelope(result.structuredContent)) {
      renderEnvelope(result.structuredContent);
      return;
    }
    showMessage("empty", "This result has no card view.", textOf(result));
  }

  bridge.ontoolinput = function () {
    if (root.getAttribute("data-state") !== "ready") {
      showMessage("loading", "Loading…");
    }
  };
  bridge.ontoolresult = onResult;
  bridge.ontoolcancelled = function (params) {
    showMessage("cancelled", "The tool call was cancelled.", isObject(params) ? params.reason : "");
  };

  // The View-wide default theme (render_card_app_html(theme=...)) sits on <body>; a result's
  // theme sits on the root and a view's own theme on its element, so the closest one wins.
  applyTheme(document.body, config.theme);
  watchThemeMode();

  showMessage("loading", "Waiting for the host…");
  bridge
    .connect({ name: str(config.appName) || "mcp-views-cards", version: str(config.version) || "0.0.0" })
    .catch(function (error) {
      showMessage("error", "Could not connect to the host.", error && error.message);
    });
})();
