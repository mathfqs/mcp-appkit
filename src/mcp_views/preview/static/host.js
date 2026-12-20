/*
 * mcp-views preview host page.
 *
 * Plays the Host role of the MCP Apps protocol (Apps protocol 2026-01-26) for
 * one View at a time, rendered in a cross-origin sandboxed iframe:
 *
 *   1. render the iframe (sandbox origin serves the ui:// resource with its CSP);
 *   2. wait for ui/initialize and answer it;
 *   3. wait for ui/notifications/initialized (nothing else is sent before it);
 *   4. send ui/notifications/tool-input, then ui/notifications/tool-result
 *      (or ui/notifications/tool-cancelled).
 *
 * Security rules:
 *
 * - Incoming messages are accepted only if event.origin is the sandbox origin
 *   AND event.source is the current iframe's contentWindow.
 * - Outgoing messages always target the sandbox origin, never "*".
 * - tools/call from the View goes to /api/app/tools/call, where the server side
 *   rejects tools whose visibility excludes "app".
 * - ui/open-link only opens http: and https: URLs without credentials, with noopener.
 * - All untrusted data is rendered with textContent, never innerHTML.
 *
 * v0.2 tools for developers:
 *
 * - Inspector: every postMessage (View <-> Host) and every host call to the
 *   server (Host -> Server) is logged with direction, method, time and the full
 *   JSON payload, with a text filter, a direction filter and Clear.
 * - Text fallback mode: shows exactly the text content a text-only client (and
 *   the model) receives from the tool result, instead of the iframe.
 * - Reload view / --watch: the server connection restarts, the ui:// resource is
 *   read again and the View is remounted with the same tool call.
 */
(function () {
  "use strict";

  var APPS_PROTOCOL_VERSION = "2026-01-26";
  var HOST_INFO = { name: "mcp-views-preview", version: "0.0.0" };
  var RELOAD_POLL_MS = 1000;
  var MAX_LOG_ENTRIES = 500;
  var TEARDOWN_TIMEOUT_MS = 3000;
  var LOG_LEVELS = ["debug", "info", "notice", "warning", "error", "critical", "alert", "emergency"];

  var THEMES = {
    light: {
      "--color-background-primary": "#ffffff",
      "--color-background-secondary": "#f8fafc",
      "--color-background-tertiary": "#f1f5f9",
      "--color-background-info": "#eff4ff",
      "--color-background-success": "#ecfdf3",
      "--color-background-danger": "#fef3f2",
      "--color-background-warning": "#fffaeb",
      "--color-text-primary": "#0b1220",
      "--color-text-secondary": "#475569",
      "--color-text-danger": "#b42318",
      "--color-text-warning": "#b54708",
      "--color-text-success": "#067647",
      "--color-border-primary": "#e2e8f0",
      "--color-ring-primary": "#2563eb",
      "--font-sans": 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
      "--font-mono": 'ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace',
      "--border-radius-sm": "8px",
      "--border-radius-md": "10px",
    },
    dark: {
      "--color-background-primary": "#071324",
      "--color-background-secondary": "#0d1b2f",
      "--color-background-tertiary": "#13243d",
      "--color-background-info": "#12284a",
      "--color-background-success": "#0f2a26",
      "--color-background-danger": "#2a1a28",
      "--color-background-warning": "#2a2619",
      "--color-text-primary": "#f8fafc",
      "--color-text-secondary": "#94a3b8",
      "--color-text-danger": "#f09090",
      "--color-text-warning": "#e3b65f",
      "--color-text-success": "#5cc38f",
      "--color-border-primary": "#1e3352",
      "--color-ring-primary": "#3b82f6",
      "--font-sans": 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
      "--font-mono": 'ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace',
      "--border-radius-sm": "8px",
      "--border-radius-md": "10px",
    },
  };

  var $ = function (id) {
    return document.getElementById(id);
  };

  var state = {
    info: null,
    sandboxOrigin: null,
    tools: [],
    theme: "light",
    mode: "view",
    view: null,
    viewCounter: 0,
    lastCall: null,
    lastResult: null,
    generation: 0,
    reloading: false,
  };

  // ------------------------------------------------------------------ DOM helpers

  function el(tag, attrs, text) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (name) {
        if (attrs[name] !== undefined && attrs[name] !== null) {
          node.setAttribute(name, String(attrs[name]));
        }
      });
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function clear(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function pretty(value) {
    try {
      return JSON.stringify(value, null, 2);
    } catch (error) {
      return String(value);
    }
  }

  function setMeta(dl, pairs) {
    clear(dl);
    pairs.forEach(function (pair) {
      dl.appendChild(el("dt", null, pair[0]));
      var dd = el("dd");
      if (Array.isArray(pair[1])) {
        pair[1].forEach(function (badge) {
          dd.appendChild(el("span", { class: "badge" }, badge));
        });
      } else {
        dd.textContent = pair[1] === undefined || pair[1] === null ? "-" : String(pair[1]);
      }
      dl.appendChild(dd);
    });
  }

  function timestamp() {
    var now = new Date();
    return now.toISOString().slice(11, 23);
  }

  function appendEntry(list, text, data, attrs) {
    var item = el("li", attrs);
    item.appendChild(el("span", { class: "muted" }, timestamp() + " "));
    item.appendChild(document.createTextNode(text));
    if (data !== undefined) {
      item.appendChild(el("pre", null, pretty(data)));
    }
    list.appendChild(item);
    while (list.children.length > MAX_LOG_ENTRIES) {
      list.removeChild(list.firstChild);
    }
    list.scrollTop = list.scrollHeight;
  }

  // ------------------------------------------------------------------ inspector

  var ARROWS = { in: "View -> Host", out: "Host -> View", rpc: "Host -> Server" };
  var DIR_LABELS = { in: "IN", out: "OUT", rpc: "RPC" };

  function describe(message, view, direction) {
    if (typeof message.method === "string") {
      return {
        method: message.method,
        kind: message.id !== undefined ? "request" : "notification",
      };
    }
    var requests = direction === "in" ? view.outgoingRequests : view.incomingRequests;
    var method = requests.get(message.id) || "unknown";
    return { method: method, kind: message.error ? "error" : "response" };
  }

  function matchesFilter(item) {
    var direction = $("inspector-direction").value;
    if (direction !== "all" && item.getAttribute("data-direction") !== direction) {
      return false;
    }
    var needle = $("inspector-filter").value.trim().toLowerCase();
    return !needle || item.textContent.toLowerCase().indexOf(needle) >= 0;
  }

  function updateInspectorCount() {
    var log = $("message-log");
    var total = log.children.length;
    var visible = 0;
    Array.prototype.forEach.call(log.children, function (item) {
      if (!item.hidden) {
        visible += 1;
      }
    });
    $("inspector-count").textContent =
      visible === total ? total + (total === 1 ? " event" : " events") : visible + " of " + total + " events";
  }

  function applyInspectorFilter() {
    Array.prototype.forEach.call($("message-log").children, function (item) {
      item.hidden = !matchesFilter(item);
    });
    updateInspectorCount();
  }

  function inspect(direction, method, kind, payload, extra) {
    var label = kind === "response" || kind === "error" ? kind + " (" + method + ")" : method;
    if (extra && extra.id !== undefined) {
      label += " #" + extra.id;
    }
    var item = el("li", {
      "data-direction": direction,
      "data-method": method,
      "data-kind": kind,
      "data-view": extra && extra.view !== undefined ? String(extra.view) : undefined,
      "data-testid": "inspector-entry",
    });
    var details = el("details");
    var summary = el("summary");
    summary.appendChild(el("span", { class: "muted" }, timestamp() + " "));
    summary.appendChild(el("span", { class: "dir dir-" + direction, title: ARROWS[direction] }, DIR_LABELS[direction]));
    summary.appendChild(el("span", { class: "muted" }, ARROWS[direction] + " "));
    summary.appendChild(document.createTextNode(label));
    details.appendChild(summary);
    details.appendChild(el("pre", { "data-testid": "inspector-payload" }, pretty(payload)));
    item.appendChild(details);
    item.hidden = !matchesFilter(item);
    var log = $("message-log");
    var stick = log.scrollTop + log.clientHeight >= log.scrollHeight - 24;
    log.appendChild(item);
    while (log.children.length > MAX_LOG_ENTRIES) {
      log.removeChild(log.firstChild);
    }
    if (stick) {
      log.scrollTop = log.scrollHeight;
    }
    updateInspectorCount();
  }

  function logMessage(direction, message, view) {
    var info = describe(message, view, direction);
    inspect(direction, info.method, info.kind, message, { id: message.id, view: view.id });
  }

  function rpc(path, body) {
    var method = body && typeof body.name === "string" ? "tools/call" : path;
    inspect("rpc", method, "request", { path: path, params: body });
    return api(path, body).then(
      function (payload) {
        inspect("rpc", method, "response", payload);
        return payload;
      },
      function (error) {
        inspect("rpc", method, "error", { code: error.code, status: error.status, message: error.message });
        throw error;
      }
    );
  }

  // ------------------------------------------------------------------ API

  function api(path, body) {
    var options = body === undefined ? {} : {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    };
    return fetch(path, options).then(function (response) {
      return response.json().then(
        function (payload) {
          if (!response.ok || payload.error) {
            var error = new Error((payload.error && payload.error.message) || "HTTP " + response.status);
            error.code = payload.error && payload.error.code;
            error.status = response.status;
            throw error;
          }
          return payload;
        },
        function () {
          throw new Error("HTTP " + response.status + " (invalid JSON response)");
        }
      );
    });
  }

  // ------------------------------------------------------------------ host context

  function containerDimensions() {
    var container = $("view-container");
    return { width: Math.round(container.clientWidth), maxHeight: 4000 };
  }

  function hostContextFor(view) {
    return {
      theme: state.theme,
      styles: { variables: Object.assign({}, THEMES[state.theme]) },
      displayMode: "inline",
      availableDisplayModes: ["inline"],
      containerDimensions: containerDimensions(),
      locale: navigator.language || "en-US",
      timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone,
      platform: "web",
      userAgent: HOST_INFO.name + "/" + HOST_INFO.version,
      toolInfo: { tool: view.toolDefinition },
    };
  }

  function hostCapabilitiesFor(view) {
    return {
      openLinks: {},
      serverTools: {},
      logging: {},
      message: { text: {} },
      updateModelContext: { text: {}, structuredContent: {} },
      sandbox: {
        // The sanitized domains actually enforced by the sandbox CSP header, not the raw metadata.
        csp: view.resource.csp.source === "default" ? undefined : view.resource.csp.domains,
        permissions: view.resource.ui && view.resource.ui.permissions ? view.resource.ui.permissions : undefined,
      },
    };
  }

  // ------------------------------------------------------------------ sending to the View

  function postToView(view, message) {
    if (!view.iframe.contentWindow) {
      return;
    }
    view.iframe.contentWindow.postMessage(message, state.sandboxOrigin);
    logMessage("out", message, view);
  }

  function sendNotification(view, method, params) {
    if (!view.initialized) {
      throw new Error("Refusing to send " + method + " before ui/notifications/initialized");
    }
    postToView(view, { jsonrpc: "2.0", method: method, params: params || {} });
  }

  function sendRequest(view, method, params, timeoutMs) {
    if (!view.initialized) {
      return Promise.reject(new Error("View is not initialized"));
    }
    return new Promise(function (resolve, reject) {
      var id = "host-" + view.nextRequestId++;
      var timer = setTimeout(function () {
        view.pendingRequests.delete(id);
        reject(new Error(method + " timed out"));
      }, timeoutMs);
      view.pendingRequests.set(id, { resolve: resolve, reject: reject, timer: timer });
      view.outgoingRequests.set(id, method);
      postToView(view, { jsonrpc: "2.0", id: id, method: method, params: params || {} });
    });
  }

  function respond(view, id, result) {
    postToView(view, { jsonrpc: "2.0", id: id, result: result || {} });
  }

  function respondError(view, id, code, message) {
    postToView(view, { jsonrpc: "2.0", id: id, error: { code: code, message: message } });
  }

  // ------------------------------------------------------------------ lifecycle

  function setViewState(text) {
    $("view-state").textContent = text;
  }

  function updateButtons() {
    var view = state.view;
    var pending = !!view && !view.resultDelivered && !view.cancelled;
    $("deliver").disabled = !(pending && view.initialized && view.result && view.hold);
    $("cancel").disabled = !pending;
    $("teardown").disabled = !view;
  }

  function maybeDeliver(view) {
    if (view !== state.view || !view.initialized || !view.inputSent) {
      return;
    }
    if (view.cancelled) {
      if (!view.cancelSent) {
        view.cancelSent = true;
        sendNotification(view, "ui/notifications/tool-cancelled", { reason: view.cancelReason });
        setViewState("Cancelled");
      }
      updateButtons();
      return;
    }
    if (!view.result || view.resultDelivered || view.hold) {
      updateButtons();
      return;
    }
    view.resultDelivered = true;
    sendNotification(view, "ui/notifications/tool-result", view.result);
    setViewState("Ready");
    updateButtons();
  }

  function onInitialized(view) {
    if (view.initialized) {
      return;
    }
    view.initialized = true;
    setViewState("Initialized");
    view.inputSent = true;
    sendNotification(view, "ui/notifications/tool-input", { arguments: view.args });
    maybeDeliver(view);
  }

  function removeView(view) {
    if (view.iframe.parentNode) {
      view.iframe.parentNode.removeChild(view.iframe);
    }
    view.pendingRequests.forEach(function (entry) {
      clearTimeout(entry.timer);
      entry.reject(new Error("View removed"));
    });
    view.pendingRequests.clear();
    if (state.view === view) {
      state.view = null;
      $("view-placeholder").hidden = false;
      setViewState("No view mounted");
    }
    updateButtons();
  }

  function teardown(view, reason) {
    if (!view.initialized) {
      removeView(view);
      return Promise.resolve();
    }
    setViewState("Tearing down...");
    return sendRequest(view, "ui/resource-teardown", { reason: reason }, TEARDOWN_TIMEOUT_MS)
      .catch(function (error) {
        appendEntry($("panel-logs"), "[host] teardown: " + error.message);
      })
      .then(function () {
        removeView(view);
      });
  }

  function mountView(tool, args, resource) {
    var view = {
      id: ++state.viewCounter,
      tool: tool,
      toolDefinition: {
        name: tool.name,
        title: tool.title || undefined,
        description: tool.description || undefined,
        inputSchema: tool.inputSchema,
      },
      args: args,
      resource: resource,
      iframe: document.createElement("iframe"),
      initialized: false,
      inputSent: false,
      result: null,
      resultDelivered: false,
      hold: $("hold-result").checked,
      cancelled: false,
      cancelSent: false,
      cancelReason: "",
      nextRequestId: 1,
      pendingRequests: new Map(),
      outgoingRequests: new Map(),
      incomingRequests: new Map(),
    };
    var iframe = view.iframe;
    iframe.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms");
    iframe.setAttribute("title", "MCP App view: " + tool.name);
    iframe.setAttribute("referrerpolicy", "no-referrer");
    iframe.setAttribute("data-testid", "view-frame");
    iframe.id = "view-frame";
    if (resource.allow) {
      iframe.setAttribute("allow", resource.allow);
    }
    iframe.src = state.sandboxOrigin + "/view?uri=" + encodeURIComponent(resource.uri);
    $("view-container").classList.toggle("bordered", !!resource.prefersBorder);
    $("view-placeholder").hidden = true;
    $("view-container").appendChild(iframe);
    state.view = view;
    setViewState("Loading " + resource.uri);
    updateButtons();
    return view;
  }

  // ------------------------------------------------------------------ View -> Host messages

  function handleViewRequest(view, message) {
    var id = message.id;
    var params = message.params && typeof message.params === "object" ? message.params : {};
    view.incomingRequests.set(id, message.method);

    if (message.method === "ui/initialize") {
      view.appInfo = params.appInfo || null;
      setViewState("Initializing");
      respond(view, id, {
        protocolVersion: APPS_PROTOCOL_VERSION,
        hostInfo: HOST_INFO,
        hostCapabilities: hostCapabilitiesFor(view),
        hostContext: hostContextFor(view),
      });
      return;
    }
    if (message.method === "ping") {
      respond(view, id, {});
      return;
    }
    if (!view.initialized) {
      respondError(view, id, -32002, "View is not initialized: send ui/notifications/initialized first");
      return;
    }
    switch (message.method) {
      case "tools/call": {
        var name = params.name;
        var args = params.arguments && typeof params.arguments === "object" ? params.arguments : {};
        api("/api/app/tools/call", { name: name, arguments: args }).then(
          function (payload) {
            if (state.view === view) {
              respond(view, id, payload.result);
            }
          },
          function (error) {
            if (state.view === view) {
              respondError(view, id, typeof error.code === "number" ? error.code : -32603, error.message);
            }
          }
        );
        return;
      }
      case "ui/message": {
        appendEntry($("panel-messages"), "role=" + String(params.role || "user"), params.content, {
          "data-testid": "message-entry",
        });
        respond(view, id, {});
        return;
      }
      case "ui/update-model-context": {
        var list = $("panel-model-context");
        clear(list);
        appendEntry(list, "ui/update-model-context (replaces previous)", params, {
          "data-testid": "model-context-entry",
        });
        respond(view, id, {});
        return;
      }
      case "ui/open-link": {
        var url;
        try {
          url = new URL(String(params.url));
        } catch (error) {
          respondError(view, id, -32602, "Invalid URL");
          return;
        }
        if (url.protocol !== "http:" && url.protocol !== "https:") {
          respondError(view, id, -32602, "Only http: and https: URLs can be opened");
          return;
        }
        if (url.username || url.password) {
          respondError(view, id, -32602, "URLs with embedded credentials cannot be opened");
          return;
        }
        window.open(url.href, "_blank", "noopener,noreferrer");
        respond(view, id, {});
        return;
      }
      case "ui/request-display-mode":
        respond(view, id, { mode: "inline" });
        return;
      default:
        respondError(view, id, -32601, "Method not supported by the preview host: " + message.method);
    }
  }

  function handleViewNotification(view, message) {
    var params = message.params && typeof message.params === "object" ? message.params : {};
    switch (message.method) {
      case "ui/notifications/initialized":
        onInitialized(view);
        return;
      case "ui/notifications/size-changed": {
        var height = Number(params.height);
        if (isFinite(height) && height > 0) {
          var clamped = Math.max(40, Math.min(5000, Math.ceil(height)));
          view.iframe.style.height = clamped + "px";
          view.iframe.setAttribute("data-reported-height", String(clamped));
        }
        return;
      }
      case "notifications/message": {
        var level = LOG_LEVELS.indexOf(params.level) >= 0 ? params.level : "info";
        appendEntry($("panel-logs"), "[" + level + "] " + String(params.logger || "view"), params.data, {
          "data-testid": "log-entry",
          "data-level": level,
        });
        return;
      }
      default:
        return;
    }
  }

  function handleViewResponse(view, message) {
    var entry = view.pendingRequests.get(message.id);
    if (!entry) {
      return;
    }
    view.pendingRequests.delete(message.id);
    clearTimeout(entry.timer);
    if (message.error) {
      entry.reject(new Error(String(message.error.message || "View returned an error")));
    } else {
      entry.resolve(message.result);
    }
  }

  window.addEventListener("message", function (event) {
    var view = state.view;
    if (!view || !view.iframe.contentWindow) {
      return;
    }
    if (event.origin !== state.sandboxOrigin || event.source !== view.iframe.contentWindow) {
      return;
    }
    var message = event.data;
    if (!message || typeof message !== "object" || Array.isArray(message) || message.jsonrpc !== "2.0") {
      return;
    }
    var hasId = typeof message.id === "number" || typeof message.id === "string";
    if (typeof message.method !== "string" && !hasId) {
      return;
    }
    logMessage("in", message, view);
    if (typeof message.method === "string") {
      if (hasId) {
        handleViewRequest(view, message);
      } else {
        handleViewNotification(view, message);
      }
    } else {
      handleViewResponse(view, message);
    }
  });

  // ------------------------------------------------------------------ tool picker

  function selectedTool() {
    var name = $("tool-select").value;
    return (
      state.tools.find(function (tool) {
        return tool.name === name;
      }) || null
    );
  }

  function defaultArgs(tool) {
    var args = {};
    var schema = tool.inputSchema || {};
    var props = schema.properties || {};
    Object.keys(props).forEach(function (key) {
      if (props[key] && props[key].default !== undefined && props[key].default !== null) {
        args[key] = props[key].default;
      }
    });
    return args;
  }

  function showTool() {
    var tool = selectedTool();
    if (!tool) {
      $("tool-description").textContent = "";
      clear($("tool-meta"));
      $("tool-args").disabled = true;
      $("call-tool").disabled = true;
      return;
    }
    $("tool-description").textContent = tool.description || "";
    setMeta($("tool-meta"), [
      ["resourceUri", tool.resourceUri],
      ["read from", tool.resourceUriSource === "ui/resourceUri" ? "_meta[\"ui/resourceUri\"] (deprecated)" : "_meta.ui.resourceUri"],
      ["visibility", tool.visibility],
    ]);
    // Fill the defaults only when the tool changes, so edited arguments survive a call or a reload.
    if (state.argsTool !== tool.name) {
      $("tool-args").value = JSON.stringify(defaultArgs(tool), null, 2);
      state.argsTool = tool.name;
    }
    // The textarea stays disabled until a tool is selected, so nothing typed before the tool list
    // arrives can be overwritten by that tool's defaults.
    $("tool-args").disabled = false;
    var callable = tool.visibility.indexOf("model") >= 0;
    $("call-tool").disabled = !callable;
    $("call-tool").title = callable ? "" : "App-only tool: hidden from the model, so the host does not call it";
  }

  function loadTools(preferred) {
    return api("/api/tools").then(function (payload) {
      state.tools = payload.tools.filter(function (tool) {
        return !!tool.resourceUri;
      });
      var select = $("tool-select");
      clear(select);
      state.tools.forEach(function (tool) {
        var label = tool.name + (tool.visibility.indexOf("model") < 0 ? " (app-only)" : "");
        select.appendChild(el("option", { value: tool.name }, label));
      });
      var first = state.tools.find(function (tool) {
        return preferred ? tool.name === preferred : tool.visibility.indexOf("model") >= 0;
      });
      if (first) {
        select.value = first.name;
      }
      showTool();
    });
  }

  function parseArgs() {
    var errorNode = $("args-error");
    errorNode.hidden = true;
    var text = $("tool-args").value.trim();
    var args;
    try {
      args = text ? JSON.parse(text) : {};
    } catch (error) {
      errorNode.textContent = "Invalid JSON: " + error.message;
      errorNode.hidden = false;
      return null;
    }
    if (!args || typeof args !== "object" || Array.isArray(args)) {
      errorNode.textContent = "Arguments must be a JSON object.";
      errorNode.hidden = false;
      return null;
    }
    return args;
  }

  function renderTextFallback() {
    var result = state.lastResult;
    var node = $("text-fallback");
    var note = $("text-fallback-note");
    if (!result) {
      node.textContent = "Call a tool to see its text fallback.";
      return;
    }
    var content = Array.isArray(result.content) ? result.content : [];
    var parts = content.map(function (item) {
      if (item && item.type === "text") {
        return String(item.text);
      }
      return "[" + String((item && item.type) || "unknown") + " content]";
    });
    node.textContent = parts.length ? parts.join("\n\n") : "(no content: a text-only client would see nothing)";
    var keys = result.structuredContent && typeof result.structuredContent === "object"
      ? Object.keys(result.structuredContent).length
      : 0;
    note.textContent =
      "What a text-only MCP client (and the model) receives: " +
      content.length +
      " content item(s)" +
      (result.isError ? ", marked isError" : "") +
      ". structuredContent (" +
      keys +
      " top-level key(s)) is for the View and is not shown here.";
  }

  function setMode(mode) {
    state.mode = mode === "text" ? "text" : "view";
    var text = state.mode === "text";
    $("mode-view").setAttribute("aria-pressed", text ? "false" : "true");
    $("mode-text").setAttribute("aria-pressed", text ? "true" : "false");
    $("view-container").hidden = text;
    $("text-fallback-panel").hidden = !text;
    $("view-heading").textContent = text ? "Text fallback" : "View";
    renderTextFallback();
  }

  function setGeneration(generation) {
    state.generation = generation;
    $("view-container").setAttribute("data-generation", String(generation));
    $("view-generation").textContent = generation > 0 ? "reload #" + generation : "";
  }

  function runTool(tool, args) {
    state.lastCall = { name: tool.name, args: args };
    $("call-tool").disabled = true;
    $("reload-view").disabled = false;
    $("panel-tool-input").textContent = pretty(args);
    $("panel-tool-result").textContent = "Waiting for result...";
    var previous = state.view ? teardown(state.view, "replaced") : Promise.resolve();
    return previous
      .then(function () {
        return api("/api/resource?uri=" + encodeURIComponent(tool.resourceUri));
      })
      .then(function (resource) {
        setMeta($("resource-meta"), [
          ["uri", resource.uri],
          ["mimeType", resource.mimeType],
          ["CSP from", resource.csp.source],
          ["CSP", resource.csp.header],
          ["rejected", resource.csp.rejected.length ? resource.csp.rejected.join("; ") : "none"],
          ["prefersBorder", String(resource.prefersBorder)],
          ["size", resource.bytes + " bytes"],
        ]);
        var view = mountView(tool, args, resource);
        rpc("/api/tools/call", { name: tool.name, arguments: args })
          .then(
            function (payload) {
              return payload.result;
            },
            function (error) {
              return { content: [{ type: "text", text: "Host error: " + error.message }], isError: true };
            }
          )
          .then(function (result) {
            if (view.cancelled) {
              return;
            }
            view.result = result;
            state.lastResult = result;
            $("panel-tool-result").textContent = pretty(result);
            renderTextFallback();
            maybeDeliver(view);
          });
      })
      .catch(function (error) {
        $("panel-tool-result").textContent = "Error: " + error.message;
      })
      .then(function () {
        showTool();
      });
  }

  function callTool() {
    var tool = selectedTool();
    var args = parseArgs();
    if (!tool || !args) {
      return;
    }
    runTool(tool, args);
  }

  function showReloadError(message) {
    var node = $("reload-error");
    node.textContent = message ? "Reload failed: " + message : "";
    node.hidden = !message;
  }

  function remount(reloadState) {
    setGeneration(reloadState.generation);
    showReloadError(reloadState.error);
    if (reloadState.error) {
      $("connection").textContent = "Server restart failed";
      return Promise.resolve();
    }
    var call = state.lastCall;
    return loadTools(call ? call.name : null).then(function () {
      if (!call) {
        return undefined;
      }
      var tool = state.tools.find(function (candidate) {
        return candidate.name === call.name;
      });
      if (!tool) {
        showReloadError("the tool " + call.name + " is gone after the reload");
        return undefined;
      }
      $("tool-args").value = JSON.stringify(call.args, null, 2);
      return runTool(tool, call.args);
    });
  }

  function reloadView() {
    if (state.reloading) {
      return;
    }
    state.reloading = true;
    $("reload-view").disabled = true;
    setViewState("Reloading...");
    rpc("/api/reload", {})
      .then(remount, function (error) {
        showReloadError(error.message);
      })
      .then(function () {
        state.reloading = false;
        $("reload-view").disabled = false;
      });
  }

  function pollReload() {
    if (state.reloading) {
      return;
    }
    api("/api/reload-state").then(
      function (reloadState) {
        if (reloadState.generation > state.generation && !state.reloading) {
          var files = reloadState.changed && reloadState.changed.length ? reloadState.changed.length + " file(s)" : "";
          inspect("rpc", "reload (" + (reloadState.reason || "watch") + ")", "notification", reloadState);
          $("watch-state").textContent = "Reloaded " + files;
          $("watch-state").setAttribute("data-state", reloadState.error ? "error" : "ok");
          remount(reloadState);
        }
      },
      function () {
        /* the host server may be restarting; try again on the next tick */
      }
    );
  }

  // ------------------------------------------------------------------ controls

  function applyHostTheme() {
    document.documentElement.setAttribute("data-theme", state.theme);
    var toggle = $("theme-toggle");
    toggle.textContent = state.theme === "dark" ? "Light theme" : "Dark theme";
    toggle.setAttribute("aria-pressed", state.theme === "dark" ? "true" : "false");
  }

  function sendContextChange(partial) {
    var view = state.view;
    if (view && view.initialized) {
      sendNotification(view, "ui/notifications/host-context-changed", partial);
    }
  }

  $("theme-toggle").addEventListener("click", function () {
    state.theme = state.theme === "dark" ? "light" : "dark";
    applyHostTheme();
    sendContextChange({ theme: state.theme, styles: { variables: Object.assign({}, THEMES[state.theme]) } });
  });

  $("tool-select").addEventListener("change", showTool);
  $("call-tool").addEventListener("click", callTool);

  $("hold-result").addEventListener("change", function () {
    if (state.view && !state.view.resultDelivered) {
      state.view.hold = $("hold-result").checked;
      maybeDeliver(state.view);
    }
  });

  $("deliver").addEventListener("click", function () {
    var view = state.view;
    if (view) {
      view.hold = false;
      maybeDeliver(view);
    }
  });

  $("cancel").addEventListener("click", function () {
    var view = state.view;
    if (!view || view.resultDelivered || view.cancelled) {
      return;
    }
    view.cancelled = true;
    view.cancelReason = "Cancelled from the preview host";
    $("panel-tool-result").textContent = "Cancelled (ui/notifications/tool-cancelled)";
    maybeDeliver(view);
  });

  $("teardown").addEventListener("click", function () {
    if (state.view) {
      teardown(state.view, "user");
    }
  });

  $("clear-log").addEventListener("click", function () {
    clear($("message-log"));
    updateInspectorCount();
  });

  $("inspector-filter").addEventListener("input", applyInspectorFilter);
  $("inspector-direction").addEventListener("change", applyInspectorFilter);
  $("mode-view").addEventListener("click", function () {
    setMode("view");
  });
  $("mode-text").addEventListener("click", function () {
    setMode("text");
  });
  $("reload-view").addEventListener("click", reloadView);

  var resizeTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      sendContextChange({ containerDimensions: containerDimensions() });
    }, 150);
  });

  // ------------------------------------------------------------------ boot

  applyHostTheme();
  setMode("view");
  updateInspectorCount();
  api("/api/info")
    .then(function (info) {
      state.info = info;
      state.sandboxOrigin = info.sandboxOrigin;
      HOST_INFO.version = String(info.hostVersion || HOST_INFO.version);
      var reload = info.reload || { generation: 0, watching: [] };
      setGeneration(reload.generation || 0);
      if (reload.watching && reload.watching.length) {
        var pill = $("watch-state");
        pill.hidden = false;
        pill.textContent = "Watching " + reload.watching.length + " path(s)";
        pill.title = reload.watching.join("\n");
        setInterval(pollReload, RELOAD_POLL_MS);
      }
      setMeta($("server-meta"), [
        ["target", info.target],
        ["MCP version", info.protocolVersion],
        ["negotiation", info.era],
        ["server ui ext", info.serverSupportsApps ? "advertised" : "not advertised"],
        ["client ui ext", pretty(info.clientExtensions)],
        ["sandbox", info.sandboxOrigin],
        ["host", HOST_INFO.name + " " + HOST_INFO.version],
      ]);
      // "Connected" means ready: announce it only after the tool list (and its default arguments) is in place.
      return loadTools().then(function () {
        var serverName = info.server ? info.server.name + (info.server.version ? " " + info.server.version : "") : "server";
        $("connection").textContent = "Connected to " + serverName + " via " + info.transport;
      });
    })
    .catch(function (error) {
      $("connection").textContent = "Error: " + error.message;
    });
})();
