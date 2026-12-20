/*
 * mcp-views View bridge.
 *
 * A small, dependency-free implementation of the View side of the MCP Apps
 * protocol (extension "io.modelcontextprotocol/ui", Apps protocol 2026-01-26):
 * JSON-RPC 2.0 over window.postMessage between the View (this iframe) and the
 * Host (the parent window).
 *
 * Usage:
 *
 *   const bridge = window.McpAppBridge;
 *   bridge.ontoolinput = (params) => { ... };      // params.arguments
 *   bridge.ontoolresult = (result) => { ... };     // CallToolResult
 *   bridge.ontoolcancelled = (params) => { ... };  // params.reason
 *   bridge.onhostcontextchanged = (partial, full) => { ... };
 *   bridge.onteardown = async () => { ... };
 *   const { hostContext } = await bridge.connect({ name: "my-app", version: "1.0.0" });
 *   const result = await bridge.callServerTool("my_tool", { a: 1 });
 *
 * Security:
 *
 * - Messages are accepted only when event.source is window.parent.
 * - When the ui/initialize response arrives, its event.origin is pinned (unless
 *   the parent is opaque, "null"). Later messages from another origin are
 *   ignored and outgoing messages target that origin instead of "*".
 * - Before the handshake completes only the initialize response is processed.
 * - openLink() accepts only http: and https: URLs without embedded credentials.
 */
(function () {
  "use strict";

  if (window.McpAppBridge) {
    return;
  }

  var PROTOCOL_VERSION = "2026-01-26";
  var BRIDGE_VERSION = "__MCP_VIEWS_VERSION__";
  var DEFAULT_TIMEOUT_MS = 30000;
  var RESIZE_DEBOUNCE_MS = 50;
  var LOG_LEVELS = ["debug", "info", "notice", "warning", "error", "critical", "alert", "emergency"];
  var CSS_VARIABLE_NAME = /^--[A-Za-z0-9_-]{1,100}$/;
  var SIMPLE_TOKEN = /^[A-Za-z0-9_-]{1,40}$/;

  var nextId = 1;
  var pending = new Map();
  var parentOrigin = null;
  var connected = false;
  var connectPromise = null;
  var appName = "mcp-app";
  var hostContext = {};
  var hostCapabilities = {};
  var hostInfo = null;
  var resizeObserver = null;
  var resizeTimer = null;
  var lastWidth = -1;
  var lastHeight = -1;
  var fontStyleElement = null;

  function BridgeError(message, code, data) {
    var error = new Error(message);
    error.name = "McpAppBridgeError";
    error.code = code;
    error.data = data;
    return error;
  }

  function isObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }

  function isEmbedded() {
    return window.parent !== window;
  }

  function post(message) {
    if (!isEmbedded()) {
      throw BridgeError("Not running inside an MCP Apps host (no parent window).", -32000);
    }
    window.parent.postMessage(message, parentOrigin || "*");
  }

  function request(method, params, timeoutMs) {
    return new Promise(function (resolve, reject) {
      var id = nextId++;
      var timeout = typeof timeoutMs === "number" ? timeoutMs : DEFAULT_TIMEOUT_MS;
      var timer = setTimeout(function () {
        pending.delete(id);
        reject(BridgeError("Request timed out: " + method, -32001));
      }, timeout);
      pending.set(id, { method: method, resolve: resolve, reject: reject, timer: timer });
      try {
        post({ jsonrpc: "2.0", id: id, method: method, params: params || {} });
      } catch (error) {
        clearTimeout(timer);
        pending.delete(id);
        reject(error);
      }
    });
  }

  function notify(method, params) {
    post({ jsonrpc: "2.0", method: method, params: params || {} });
  }

  function respond(id, result) {
    post({ jsonrpc: "2.0", id: id, result: result || {} });
  }

  function respondError(id, code, message) {
    post({ jsonrpc: "2.0", id: id, error: { code: code, message: message } });
  }

  function reportHandlerError(where, error) {
    var message = error && error.message ? error.message : String(error);
    try {
      notify("notifications/message", {
        level: "error",
        logger: appName,
        data: { where: where, message: message },
      });
    } catch (ignored) {
      /* not embedded: nothing to report to */
    }
    if (window.console && console.error) {
      console.error("[McpAppBridge] " + where + " handler failed:", error);
    }
  }

  function callHandler(name, args) {
    var handler = bridge[name];
    if (typeof handler !== "function") {
      return undefined;
    }
    try {
      return handler.apply(bridge, args);
    } catch (error) {
      reportHandlerError(name, error);
      return undefined;
    }
  }

  // ------------------------------------------------------------------ theming

  function applyHostContext(context) {
    if (!isObject(context)) {
      return;
    }
    var root = document.documentElement;
    if (context.theme === "light" || context.theme === "dark") {
      root.setAttribute("data-theme", context.theme);
      root.style.colorScheme = context.theme;
    }
    if (typeof context.displayMode === "string" && SIMPLE_TOKEN.test(context.displayMode)) {
      root.setAttribute("data-display-mode", context.displayMode);
    }
    var styles = context.styles;
    if (isObject(styles) && isObject(styles.variables)) {
      Object.keys(styles.variables).forEach(function (name) {
        if (!CSS_VARIABLE_NAME.test(name)) {
          return;
        }
        var value = styles.variables[name];
        if (typeof value === "string" && value.length <= 500) {
          root.style.setProperty(name, value);
        } else if (value === null || value === undefined) {
          root.style.removeProperty(name);
        }
      });
    }
    if (isObject(styles) && isObject(styles.css) && typeof styles.css.fonts === "string") {
      if (!fontStyleElement) {
        fontStyleElement = document.createElement("style");
        fontStyleElement.setAttribute("data-mcp-host-fonts", "");
        document.head.appendChild(fontStyleElement);
      }
      // textContent: the CSS is never parsed as HTML.
      fontStyleElement.textContent = styles.css.fonts;
    }
  }

  function mergeHostContext(partial) {
    var merged = Object.assign({}, hostContext, partial);
    if (isObject(hostContext.styles) && isObject(partial.styles)) {
      merged.styles = Object.assign({}, hostContext.styles, partial.styles);
      if (isObject(hostContext.styles.variables) && isObject(partial.styles.variables)) {
        merged.styles.variables = Object.assign({}, hostContext.styles.variables, partial.styles.variables);
      }
    }
    hostContext = merged;
  }

  // ------------------------------------------------------------------ auto-resize

  function measure() {
    var root = document.documentElement;
    var rect = root.getBoundingClientRect();
    return { width: Math.ceil(Math.max(rect.width, root.scrollWidth)), height: Math.ceil(rect.height) };
  }

  function sendSize() {
    resizeTimer = null;
    if (!connected) {
      return;
    }
    var size = measure();
    if (size.width === lastWidth && size.height === lastHeight) {
      return;
    }
    lastWidth = size.width;
    lastHeight = size.height;
    notify("ui/notifications/size-changed", { width: size.width, height: size.height });
  }

  function scheduleSize() {
    if (resizeTimer === null) {
      resizeTimer = setTimeout(sendSize, RESIZE_DEBOUNCE_MS);
    }
  }

  function startAutoResize() {
    if (typeof ResizeObserver !== "function" || resizeObserver) {
      return;
    }
    resizeObserver = new ResizeObserver(scheduleSize);
    resizeObserver.observe(document.documentElement);
    if (document.body) {
      resizeObserver.observe(document.body);
    }
    sendSize();
  }

  // ------------------------------------------------------------------ incoming messages

  function handleResponse(message, event) {
    var entry = pending.get(message.id);
    if (!entry) {
      return;
    }
    if (!connected && entry.method !== "ui/initialize") {
      return;
    }
    pending.delete(message.id);
    clearTimeout(entry.timer);
    if (isObject(message.error)) {
      entry.reject(
        BridgeError(String(message.error.message || "Request failed"), message.error.code, message.error.data)
      );
      return;
    }
    if (entry.method === "ui/initialize" && parentOrigin === null && event.origin && event.origin !== "null") {
      parentOrigin = event.origin;
    }
    entry.resolve(message.result);
  }

  function handleRequest(message) {
    var id = message.id;
    var params = isObject(message.params) ? message.params : {};
    if (message.method === "ui/resource-teardown") {
      var outcome;
      try {
        outcome = typeof bridge.onteardown === "function" ? bridge.onteardown(params) : undefined;
      } catch (error) {
        outcome = Promise.reject(error);
      }
      Promise.resolve(outcome).then(
        function () {
          if (resizeObserver) {
            resizeObserver.disconnect();
            resizeObserver = null;
          }
          respond(id, {});
        },
        function (error) {
          reportHandlerError("onteardown", error);
          respondError(id, -32603, "Teardown failed");
        }
      );
      return;
    }
    if (message.method === "ping") {
      respond(id, {});
      return;
    }
    respondError(id, -32601, "Method not found: " + message.method);
  }

  function handleNotification(message) {
    var params = isObject(message.params) ? message.params : {};
    switch (message.method) {
      case "ui/notifications/tool-input":
        callHandler("ontoolinput", [params]);
        break;
      case "ui/notifications/tool-input-partial":
        callHandler("ontoolinputpartial", [params]);
        break;
      case "ui/notifications/tool-result":
        callHandler("ontoolresult", [params]);
        break;
      case "ui/notifications/tool-cancelled":
        callHandler("ontoolcancelled", [params]);
        break;
      case "ui/notifications/host-context-changed":
        mergeHostContext(params);
        applyHostContext(params);
        callHandler("onhostcontextchanged", [params, hostContext]);
        break;
      default:
        break;
    }
  }

  function onMessage(event) {
    if (event.source !== window.parent || !isEmbedded()) {
      return;
    }
    if (parentOrigin !== null && event.origin !== parentOrigin) {
      return;
    }
    var message = event.data;
    if (!isObject(message) || message.jsonrpc !== "2.0") {
      return;
    }
    var hasId = typeof message.id === "number" || typeof message.id === "string";
    if (hasId && typeof message.method !== "string") {
      handleResponse(message, event);
      return;
    }
    if (!connected || typeof message.method !== "string") {
      return;
    }
    if (hasId) {
      handleRequest(message);
    } else {
      handleNotification(message);
    }
  }

  window.addEventListener("message", onMessage);

  // ------------------------------------------------------------------ public API

  function connect(options) {
    if (connectPromise) {
      return connectPromise;
    }
    var opts = isObject(options) ? options : {};
    appName = typeof opts.name === "string" && opts.name ? opts.name : appName;
    var appCapabilities = Object.assign({ availableDisplayModes: ["inline"] }, opts.appCapabilities || {});
    var params = {
      appInfo: { name: appName, version: typeof opts.version === "string" ? opts.version : "0.0.0" },
      appCapabilities: appCapabilities,
      protocolVersion: PROTOCOL_VERSION,
    };
    connectPromise = request("ui/initialize", params, opts.timeoutMs).then(function (result) {
      var init = isObject(result) ? result : {};
      hostContext = isObject(init.hostContext) ? init.hostContext : {};
      hostCapabilities = isObject(init.hostCapabilities) ? init.hostCapabilities : {};
      hostInfo = isObject(init.hostInfo) ? init.hostInfo : null;
      applyHostContext(hostContext);
      connected = true;
      notify("ui/notifications/initialized", {});
      startAutoResize();
      return {
        protocolVersion: init.protocolVersion,
        hostInfo: hostInfo,
        hostCapabilities: hostCapabilities,
        hostContext: hostContext,
      };
    });
    connectPromise.catch(function () {
      connectPromise = null;
    });
    return connectPromise;
  }

  function requireConnected() {
    if (!connected) {
      throw BridgeError("Call connect() first.", -32002);
    }
  }

  function toContent(content) {
    if (typeof content === "string") {
      return [{ type: "text", text: content }];
    }
    return content;
  }

  var bridge = {
    protocolVersion: PROTOCOL_VERSION,
    version: BRIDGE_VERSION,

    ontoolinput: null,
    ontoolinputpartial: null,
    ontoolresult: null,
    ontoolcancelled: null,
    onhostcontextchanged: null,
    onteardown: null,

    connect: connect,

    callServerTool: function (name, args, options) {
      return Promise.resolve().then(function () {
        requireConnected();
        if (typeof name !== "string" || !name) {
          throw BridgeError("Tool name must be a non-empty string.", -32602);
        }
        var timeout = isObject(options) ? options.timeoutMs : undefined;
        return request("tools/call", { name: name, arguments: isObject(args) ? args : {} }, timeout);
      });
    },

    sendMessage: function (message) {
      return Promise.resolve().then(function () {
        requireConnected();
        var params = typeof message === "string" ? { role: "user", content: toContent(message) } : message;
        if (!isObject(params) || !Array.isArray(toContent(params.content))) {
          throw BridgeError("sendMessage expects { role: 'user', content: [...] } or a string.", -32602);
        }
        return request("ui/message", { role: params.role || "user", content: toContent(params.content) });
      });
    },

    updateModelContext: function (params) {
      return Promise.resolve().then(function () {
        requireConnected();
        var payload = {};
        if (isObject(params) && params.content !== undefined) {
          payload.content = toContent(params.content);
        }
        if (isObject(params) && isObject(params.structuredContent)) {
          payload.structuredContent = params.structuredContent;
        }
        return request("ui/update-model-context", payload);
      });
    },

    openLink: function (url) {
      return Promise.resolve().then(function () {
        requireConnected();
        var parsed;
        try {
          parsed = new URL(String(url));
        } catch (error) {
          throw BridgeError("Invalid URL.", -32602);
        }
        if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
          throw BridgeError("Only http: and https: links can be opened.", -32602);
        }
        if (parsed.username || parsed.password) {
          throw BridgeError("Links with embedded credentials cannot be opened.", -32602);
        }
        return request("ui/open-link", { url: parsed.href });
      });
    },

    requestDisplayMode: function (mode) {
      return Promise.resolve().then(function () {
        requireConnected();
        return request("ui/request-display-mode", { mode: mode });
      });
    },

    log: function (level, data) {
      if (!connected) {
        return;
      }
      var safeLevel = LOG_LEVELS.indexOf(level) >= 0 ? level : "info";
      notify("notifications/message", { level: safeLevel, logger: appName, data: data });
    },

    get connected() {
      return connected;
    },
    get hostContext() {
      return hostContext;
    },
    get hostCapabilities() {
      return hostCapabilities;
    },
    get hostInfo() {
      return hostInfo;
    },
    get parentOrigin() {
      return parentOrigin;
    },
  };

  Object.defineProperty(window, "McpAppBridge", {
    value: bridge,
    writable: false,
    enumerable: true,
    configurable: false,
  });
})();
