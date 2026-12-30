// CDP provides visual input/screenshots and passive network observation.
// Only explicit background-link opening reads a URL at an observed coordinate,
// inside an isolated world. No DOM/text is exposed and no arbitrary script is accepted.
import {NetworkJournal} from './network.js';
const network = new NetworkJournal((...args) => cdp(...args));
const networkPaused = new Set();
const networkStarting = new Map();
async function startNetwork(tabId, explicit = false) {
  if (explicit) networkPaused.delete(tabId);
  if (!port || !negotiated || networkPaused.has(tabId)) return;
  if (network.tabs.get(tabId)?.active) return;
  if (networkStarting.has(tabId)) return networkStarting.get(tabId);
  const ticket = generation;
  const job = (async () => {
    await permissions;
    const data = await state();
    if (!port || !negotiated || ticket !== generation || networkPaused.has(tabId) || data.blocked.includes(tabId)) return;
    await attach(tabId);
    if (!port || ticket !== generation || networkPaused.has(tabId)) return;
    network.begin(tabId);
    try {
      // Use Chrome's response cache defaults as a fallback; NetworkJournal
      // also saves arriving bytes. Zero removes the CDP post-data size cap.
      await cdp(tabId, 'Network.enable', {maxPostDataSize:0});
      if (!port || ticket !== generation) network.end(tabId, 'disconnected');
    } catch (error) { network.end(tabId, String(error.message || error)); throw error; }
  })();
  networkStarting.set(tabId,job);
  try { await job; } finally { if (networkStarting.get(tabId) === job) networkStarting.delete(tabId); }
}
async function autoNetwork(tabId) {
  try { await startNetwork(tabId); }
  catch (error) { network.begin(tabId); network.end(tabId, String(error.message || error)); }
}
let port = null;
const PROTOCOL = 1;
let negotiated = false;
let connectionError = "Disconnected";
let inputPending = false;
// A timeout does not cancel Chrome's screenshot or its temporary viewport state.
// Keep ownership until Chrome actually completes the outstanding operation.
const viewportPending = new Map();
const captureHistory = new Map();
const captureDocuments = new Map();
// Short-lived screencasts keep the compositor producing frames for hidden tabs.
// Images still come exclusively from Page.captureScreenshot.
const captureStreams = new Map();
const debugStarted = Date.now();
const commandStats = new Map();
const READ_OPERATIONS = new Set(["pages", "metadata", "diagnose", "size", "screenshot", "network_read", "inspect_point"]);
const attached = new Set();
const attaching = new Map();
let generation = 0;
let connectionAttempt = null;
let disconnecting = Promise.resolve();
let reconnectOnStartup = false;
let preferenceKnown = false;
let preferenceError = "";
let preferenceRevision = 0;
let preferenceWrites = Promise.resolve();
let permissions = Promise.resolve();
function updateBlocked(change) {
  permissions = permissions.then(async () => {
    const s = await state();
    await chrome.storage.session.set({blocked:change(s.blocked)});
  });
  return permissions;
}

async function state() {
  const data = await chrome.storage.session.get(["epoch", "blocked"]);
  if (!data.epoch) {
    data.epoch = crypto.randomUUID();
    data.blocked = [];
    await chrome.storage.session.set(data);
  }
  data.blocked ||= [];
  return data;
}
function saveStartupPreference(enabled) {
  const revision = ++preferenceRevision;
  reconnectOnStartup = enabled;
  preferenceKnown = false;
  preferenceError = "";
  const write = preferenceWrites.catch(() => {}).then(() =>
    chrome.storage.local.set({reconnectOnStartup:enabled})).then(() => {
    if (revision === preferenceRevision) preferenceKnown = true;
  });
  preferenceWrites = write;
  return write.catch(error => {
    const message = `Could not save startup connection preference: ${error.message || error}`;
    if (revision === preferenceRevision) preferenceError = message;
    throw new Error(message);
  });
}
// Never infer permission from a legacy installation or sync it to another browser.
const preferenceReady = chrome.storage.local.get(["reconnectOnStartup"]).then(data => {
  if (preferenceRevision === 0) {
    reconnectOnStartup = data.reconnectOnStartup === true;
    preferenceKnown = true;
  }
}).catch(error => {
  if (preferenceRevision === 0)
    preferenceError = `Could not read startup connection preference: ${error.message || error}`;
});
// Initialize before either UI or bridge requests touch shared state.
const ready = Promise.all([state(), preferenceReady]);
function webURL(url) { return /^https?:\/\//i.test(url || ""); }
async function pages() {
  const ticket = generation;
  await permissions;
  const data = await state();
  if (!port || !negotiated) return [];
  const tabs = await chrome.tabs.query({});
  if (ticket !== generation || !port || !negotiated) return [];
  return tabs.filter(t => !data.blocked.includes(t.id) && webURL(t.pendingUrl || t.url)).map(t => ({
    page_id: `${data.epoch}:${t.id}`, url: t.pendingUrl || t.url, title: t.title || "",
    opener_id: t.openerTabId ? `${data.epoch}:${t.openerTabId}` : null
  }));
}
async function target(pageId) {
  const match = (await pages()).find(p => p.page_id === pageId);
  if (!match) throw new Error("Page closed, control released or browser restarted; reconnect/select a live tab");
  return Number(pageId.split(":").at(-1));
}
async function attach(tabId) {
  if (attached.has(tabId)) return;
  if (attaching.has(tabId)) return attaching.get(tabId);
  const ticket = generation;
  const job = (async () => {
    await chrome.debugger.attach({tabId}, "1.3");
    if (ticket !== generation) {
      await chrome.debugger.detach({tabId}).catch(() => {});
      throw new Error("Control was released");
    }
    attached.add(tabId);
  })();
  attaching.set(tabId,job);
  try { await job; } finally { if (attaching.get(tabId) === job) attaching.delete(tabId); }
}
async function cdp(tabId, method, params = {}) {
  // Aggregate only: never retain command parameters, images or network bodies.
  let stat = commandStats.get(method);
  if (!stat) { stat = {started:0, completed:0, failed:0, pending:0}; commandStats.set(method, stat); }
  const started = Date.now();
  stat.started++;
  if (stat.pending++ === 0) stat.busy_since_ms = started;
  try {
    const result = await chrome.debugger.sendCommand({tabId}, method, params);
    stat.completed++;
    return result;
  } catch (error) { stat.failed++; throw error; }
  finally {
    stat.pending--;
    if (!stat.pending) stat.busy_since_ms = null;
    stat.last_elapsed_ms = Date.now() - started;
    stat.max_elapsed_ms = Math.max(stat.max_elapsed_ms || 0, stat.last_elapsed_ms);
  }
}
async function captureState(tabId) {
  const tab = await chrome.tabs.get(tabId);
  const window = await chrome.windows.get(tab.windowId);
  return {tab_active:tab.active, tab_discarded:tab.discarded, tab_status:tab.status,
    window_id:tab.windowId, window_state:window.state, window_focused:window.focused};
}
function captureStatus(trace) {
  if (!trace) return null;
  return {request_id:trace.requestId || null, started_at_ms:trace.started, finished_at_ms:trace.finished || null,
    timeline:trace.timeline || [], operation:trace.operation, stage:trace.stage, timed_out:trace.expired, pending:!trace.finished,
    elapsed_ms:(trace.finished || Date.now())-trace.started,
    stage_elapsed_ms:(trace.finished || Date.now())-trace.stageStarted,
    before:trace.before || null, error:trace.error || null};
}
function captureNotice(trace) {
  if (!trace?.expired || trace.stage !== "Page.captureScreenshot") return null;
  return "Chrome 的截图接口未及时响应，Saygo 连接仍保留。" +
    (!trace.finished ? "上一次截图仍在等待 Chrome 返回，请稍候再重试截图。" : "上一次请求已结束，请重试截图。") +
    "请勿重复点击或发送消息；取得新截图后先核对上一次操作结果。无需重连插件。";
}
async function detachAll() {
  // Pending attaches observe the revoked generation and detach before we reconnect.
  await Promise.allSettled([...attaching.values()]);
  network.reset(); networkPaused.clear(); networkStarting.clear();
  await Promise.all([...attached].map(id => chrome.debugger.detach({tabId:id}).catch(() => {})));
  attached.clear();
  captureStreams.clear();
}
function clearConnection(error = new Error("Control was released")) {
  generation++;
  connectionAttempt?.cancel(error);
  const old = port;
  port = null;
  negotiated = false;
  // A new connection must not race old debugger detachment and global cleanup.
  disconnecting = disconnecting.catch(() => {}).then(() => detachAll());
  return old;
}
function connect(automatic = false) {
  if (connectionAttempt?.generation === generation) return connectionAttempt.promise;
  if (port) return !automatic && negotiated ? saveStartupPreference(true) : Promise.resolve();
  const ticket = generation, preferenceTicket = preferenceRevision;
  const attempt = {generation:ticket};
  const canceled = new Promise((_, reject) => {
    attempt.cancel = reject;
  });
  const wait = work => Promise.race([work, canceled]);
  const check = () => {
    if (ticket !== generation) throw new Error("Control was released");
  };
  connectionAttempt = attempt;
  attempt.promise = (async () => {
    await wait(ready);
    await wait(disconnecting);
    check();
    await wait(updateBlocked(() => []));
    check();
    const current = chrome.runtime.connectNative("com.saygo.browser");
    port = current;
    negotiated = false;
    connectionError = "";
    let accept, reject;
    const handshake = new Promise((resolve, fail) => { accept = resolve; reject = fail; });
    const timer = setTimeout(() => reject(new Error('Bridge handshake timed out. Update the local host and reload this extension.')), 10000);
    current.onDisconnect.addListener(() => {
      if (port !== current) return;
      connectionError = chrome.runtime.lastError?.message || "Disconnected";
      // Native failure and browser shutdown do not revoke the user's saved choice.
      const error = new Error(connectionError);
      clearConnection(error);
      reject(error);
    });
    current.onMessage.addListener(request => {
      if (port !== current || ticket !== generation) return;
      if (request.type === 'hello') {
        if (request.protocol !== PROTOCOL) {
          reject(new Error('Bridge protocol mismatch. Update the local host and extension together.'));
          return;
        }
        current.postMessage({type:'hello', protocol:PROTOCOL, version:chrome.runtime.getManifest().version});
        negotiated = true;
        accept();
        return;
      }
      if (!negotiated) { reject(new Error('Local host needs an update: no compatible handshake.')); return; }
      void (async () => {
        let response;
        try {
          await ready;
          if (port !== current || ticket !== generation) throw new Error("Control was released");
          if (Date.now() / 1000 >= request.deadline) throw new Error("Request expired before dispatch");
          response = {result: await runRequest(request.operation, request.arguments, request.id)};
        } catch (error) { response = {error: String(error.message || error)}; }
        const text = JSON.stringify(response);
        // Native host receives <= 1 MiB per frame, including Unicode JSON overhead.
        for (let i = 0; i < text.length;) {
          if (port !== current) return;
          let end = Math.min(i + 100000, text.length);
          // Python joins decoded frames as Unicode code points, so a UTF-16
          // surrogate pair must travel in the same native message.
          const last = text.charCodeAt(end - 1);
          if (end < text.length && last >= 0xD800 && last <= 0xDBFF) end--;
          current.postMessage({id: request.id, chunk: text.slice(i, end), last: end >= text.length});
          i = end;
        }
      })().catch(error => { connectionError = String(error); });
    });
    try { await wait(handshake); }
    finally { clearTimeout(timer); }
    check();
    // Cancel only revokes future startup access; it does not release other tabs.
    if (!automatic && preferenceTicket === preferenceRevision)
      await wait(saveStartupPreference(true));
    check();
    const available = await wait(pages());
    check();
    // Default capture covers every controllable existing tab, without a second prompt.
    await wait(Promise.all(available.map(p => autoNetwork(Number(p.page_id.split(':').at(-1))))));
  })().catch(error => {
    // Handshake failure reports an error but does not close the user-owned port.
    if (ticket === generation) connectionError = String(error.message || error);
    throw error;
  }).finally(() => {
    if (connectionAttempt === attempt) connectionAttempt = null;
  });
  return attempt.promise;
}
async function release() {
  // Revoke access before any asynchronous preference read or write can finish.
  const old = clearConnection();
  connectionError = "Control released";
  const saved = saveStartupPreference(false);
  old?.disconnect();
  const results = await Promise.allSettled([
    saved, disconnecting, ready.then(() => updateBlocked(() => []))
  ]);
  const failure = results.find(result => result.status === "rejected");
  if (failure) throw failure.reason;
}
let startupHandled = false;
chrome.runtime.onStartup.addListener(() => {
  if (startupHandled) return;
  startupHandled = true;
  const ticket = generation, revision = preferenceRevision;
  void ready.then(() => {
    if (ticket === generation && revision === preferenceRevision && preferenceKnown && reconnectOnStartup)
      return connect(true);
  }).catch(error => {
    if (ticket === generation) connectionError = String(error.message || error);
  });
});
// Input stays serialized while an underlying browser call is unresolved. Reads
// remain available, including after a timed-out input. Never replay old input.
async function runRequest(operation, args = {}, requestId = null) {
  const input = !READ_OPERATIONS.has(operation);
  const viewport = operation === "screenshot" || operation === "size";
  const pending = viewportPending.get(args.page_id);
  if (viewport && pending) {
    throw new Error(`${captureNotice(pending) || ""} Previous browser capture is still pending: ${JSON.stringify(captureStatus(pending))}; connection retained`);
  }
  if (input && inputPending) throw new Error("Previous browser input is still pending; observe before continuing");
  if (input) inputPending = true;
  const trace = {requestId, timeline:[], operation, stage: "target", expired:false, started:Date.now(), stageStarted:Date.now()};
  if (viewport) {
    viewportPending.set(args.page_id, trace);
    // Observation also asks for size; that must not erase screenshot evidence.
    if (operation === "screenshot") captureHistory.set(args.page_id, trace);
  }
  const work = execute(operation, args, trace).catch(error => {
    trace.error = String(error.message || error);
    throw error;
  }).finally(() => {
    trace.finished = Date.now();
    if (input) inputPending = false;
    if (viewportPending.get(args.page_id) === trace) viewportPending.delete(args.page_id);
  });
  const duration = operation === "long_press" && Number.isFinite(args.duration) && args.duration > 0 && args.duration <= 30 ? args.duration : 0;
  let timer;
  try {
    return await Promise.race([work, new Promise((_, reject) => {
      timer = setTimeout(() => {
        trace.expired = true;
        trace.onTimeout?.();
        const detail = viewport ? `; capture=${JSON.stringify(captureStatus(trace))}` : "";
        reject(new Error(`${captureNotice(trace) || ""} Browser request timed out at ${trace.stage}; outcome unknown; connection retained${detail}`));
      }, (20 + duration) * 1000);
    })]);
  } finally { clearTimeout(timer); }
}
async function execute(operation, args = {}, trace = {}) {
  const ticket = generation;
  const command = async (tabId, method, params) => {
    trace.stage = method;
    trace.stageStarted = Date.now();
    const entry = {method, started_ms:Date.now() - trace.started, status:"pending"};
    trace.timeline ||= [];
    trace.timeline.push(entry);
    if (trace.timeline.length > 48) trace.timeline.shift();
    try {
      const result = await cdp(tabId, method, params);
      entry.status = "completed";
      return result;
    } catch (error) { entry.status = "failed"; throw error; }
    finally { entry.elapsed_ms = Date.now() - trace.started - entry.started_ms; }
  };
  const wheel = async (tabId, x, y, deltaY) => {
    if (trace.expired) throw new Error("Scroll expired; input not dispatched");
    const ticket = generation;
    if (!captureDocuments.has(tabId)) captureDocuments.set(tabId, {});
    const document = captureDocuments.get(tabId);
    let cleanup;
    const resetFocus = () => cleanup ||= (async () => {
      // Manual release already removes debugger emulation. Never reattach here.
      if (ticket === generation && attached.has(tabId))
        await cdp(tabId,"Emulation.setFocusEmulationEnabled",{enabled:false});
    })();
    // Cleanup on timeout must not unlock/replay the unresolved input command.
    trace.onTimeout = () => { void resetFocus().catch(() => {}); };
    try {
      // Logical page focus only: never activate the tab or focus its window.
      await command(tabId,"Emulation.setFocusEmulationEnabled",{enabled:true});
      await target(args.page_id);
      if (trace.expired || ticket !== generation || captureDocuments.get(tabId) !== document)
        throw new Error("Scroll expired or page/control changed; input not dispatched");
      await command(tabId,"Input.dispatchMouseEvent",{type:"mouseWheel",x,y,deltaX:0,deltaY});
    } finally {
      try { await resetFocus(); } finally { delete trace.onTimeout; }
    }
  };
  if (operation === "pages") return pages();
  if (operation === "new_page") {
    if (!port) throw new Error("Browser is disconnected");
    if (!webURL(args.url)) throw new Error("Only HTTP(S) navigation is allowed");
    const tab = await chrome.tabs.create({url:args.url, active:false});
    const data = await state();
    return {page_id:`${data.epoch}:${tab.id}`};
  }
  const tabId = await target(args.page_id);
  if (ticket !== generation) throw new Error("Control was released");
  if (operation === "diagnose") {
    return {capture_mode:"cdp_surface", sampled_at_ms:Date.now(), page_id:args.page_id, ...await captureState(tabId),
      debug:{worker_started_at_ms:debugStarted, worker_uptime_ms:Date.now()-debugStarted,
        pending_captures:viewportPending.size, active_capture_streams:captureStreams.size, input_pending:inputPending,
        attached_tabs:attached.size, commands:Object.fromEntries(commandStats)},
      last_capture:captureStatus(captureHistory.get(args.page_id)),
      user_notice:captureNotice(captureHistory.get(args.page_id)),
      connection_retained:!!port && negotiated, debugger_attached:attached.has(tabId)};
  }
  if (operation.startsWith('network_')) {
    if (operation === 'network_start') await startNetwork(tabId, true);
    else if (operation === 'network_stop') {
      networkPaused.add(tabId);
      await networkStarting.get(tabId);
      network.end(tabId);
      if (attached.has(tabId)) await command(tabId,'Network.disable');
    } else if (operation === 'network_clear') network.clear(tabId);
    else if (operation !== 'network_read') throw new Error('Unsupported network operation');
    return network.read(tabId, operation === 'network_read' ? args : {limit:1});
  }
  if (operation === "select") {
    // target() validates identity; the client persists the logical selection.
    // Activating a tab can raise its browser on macOS even without windows.update.
    // Keep the user's visible tab and desktop focus unchanged.
    return {};
  }
  if (operation === "close") {
    if ((await chrome.tabs.query({})).length <= 1) throw new Error("Close the last browser tab manually");
    await chrome.tabs.remove(tabId); return {};
  }
  if (operation === "metadata") {
    return (await pages()).find(p => p.page_id === args.page_id);
  }
  const allowed = ["screenshot", "size", "tap", "open_link_background", "inspect_point", "locate_element", "hover", "double_click", "right_click", "long_press", "input", "key", "swipe", "scroll", "scroll_at", "navigate", "back", "forward"];
  if (!allowed.includes(operation)) throw new Error("Unsupported operation");
  trace.stage = "attach";
  await attach(tabId);
  // Control can be released while attach is pending.
  await target(args.page_id);
  if (ticket !== generation) throw new Error("Control was released");
  if (operation === "size" || operation === "screenshot") {
    const ticket = generation;
    if (!captureDocuments.has(tabId)) captureDocuments.set(tabId, {});
    const document = captureDocuments.get(tabId);
    const checkCapture = () => {
      if (trace.expired) throw new Error("Capture request expired; late result discarded; connection retained");
      if (ticket !== generation || !port || !negotiated) throw new Error("Control was released during capture; image discarded");
      if (captureDocuments.get(tabId) !== document) throw new Error("Page changed or closed during capture; image discarded");
    };
    checkCapture();
    trace.stage = "capture state";
    trace.stageStarted = Date.now();
    trace.before = await captureState(tabId);
    checkCapture();
    // Showing Chrome's debugger banner can resize its viewport. Observation must
    // not activate tabs, focus windows or restore a minimized window.
    await new Promise(resolve => setTimeout(resolve, 200));
    if (operation === "size") {
      const {cssVisualViewport:v} = await command(tabId, "Page.getLayoutMetrics");
      checkCapture();
      return [Math.round(v.clientWidth), Math.round(v.clientHeight)];
    }
    const stream = {ticket};
    let started = false, cleanup;
    const stopStream = () => {
      // If start is still pending, its eventual completion performs cleanup.
      if (!started) return Promise.resolve();
      return cleanup ||= (async () => {
        try {
          if (ticket === generation && attached.has(tabId) && captureStreams.get(tabId) === stream)
            await cdp(tabId, "Page.stopScreencast");
        } finally {
          if (captureStreams.get(tabId) === stream) captureStreams.delete(tabId);
        }
      })();
    };
    trace.onTimeout = () => { void stopStream().catch(() => {}); };
    try {
      checkCapture();
      captureStreams.set(tabId, stream);
      // A hidden page can answer layout queries while screenshot waits forever
      // for a compositor frame. A scoped screencast wakes rendering without
      // activating a tab/window or changing the screenshot's viewport mapping.
      await command(tabId, "Page.startScreencast", {format:"png"});
      started = true;
      checkCapture();
      for (let attempt = 0; attempt < 3; attempt++) {
        checkCapture();
        const metrics = await command(tabId, "Page.getLayoutMetrics");
        checkCapture();
        const view = metrics.cssVisualViewport;
        const size = [Math.round(view.clientWidth), Math.round(view.clientHeight)];
        const shot = await command(tabId, "Page.captureScreenshot", {
          format:"png", captureBeyondViewport:false,
          clip:{x:view.pageX, y:view.pageY, width:view.clientWidth, height:view.clientHeight, scale:1}
        });
        checkCapture();
        const after = (await command(tabId, "Page.getLayoutMetrics")).cssVisualViewport;
        checkCapture();
        if (after.clientWidth === view.clientWidth && after.clientHeight === view.clientHeight &&
            after.pageX === view.pageX && after.pageY === view.pageY) return {data:shot.data, size};
      }
      throw new Error("Viewport changed during screenshot; observe again");
    } finally {
      // A rejected start may still have partially initialized Chrome's stream.
      started = true;
      try { await stopStream(); } finally { delete trace.onTimeout; }
    }
  }

  const point = (x,y) => {
    if (![x,y].every(Number.isFinite) || x < 0 || y < 0) throw new Error("Invalid coordinates");
    return {x,y};
  };
  const inputPoint = async (x,y) => {
    const p = point(x,y);
    const {cssVisualViewport:v} = await command(tabId,"Page.getLayoutMetrics");
    if (p.x >= v.clientWidth || p.y >= v.clientHeight) throw new Error("Input coordinates outside viewport");
    return p;
  };
  if (operation === "inspect_point" || operation === "locate_element") {
    // Narrow driver-only DOM helper for recording hit-test and tree locator replay.
    // Runs strictly in an isolated world with fixed functions; never accepts arbitrary JS.
    if (!captureDocuments.has(tabId)) captureDocuments.set(tabId, {});
    const document = captureDocuments.get(tabId);
    const before = await chrome.tabs.get(tabId);
    const checkPage = async () => {
      await target(args.page_id);
      const current = await chrome.tabs.get(tabId);
      if (trace.expired || ticket !== generation || captureDocuments.get(tabId) !== document ||
          current.url !== before.url || current.pendingUrl !== before.pendingUrl || current.windowId !== before.windowId)
        throw new Error("DOM locator request expired or page/control changed");
    };
    let arg;
    let body;
    if (operation === "inspect_point") {
      arg = await inputPoint(args.x, args.y);
      body = `({x, y}) => { ${DOM_LOCATOR_CORE_JS}
        const raw = hitElementAt(x, y);
        if (!raw) return {tree_verified:false, fallback_reason:'no_dom_element_at_point', is_password:false, scope:null, target:null, bounds:null, visible_label:''};
        const el = normalizeTarget(raw);
        const r = el.getBoundingClientRect();
        const bounds = [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)];
        const isPwd = isPasswordEl(el);
        const visLabel = getAccessibleName(el);
        const opaque = isOpaqueCanvas(el);
        if (opaque) return {tree_verified:false, fallback_reason:opaque, is_password:isPwd, scope:null, target:{tag:(el.localName||'').toLowerCase()}, bounds, visible_label:visLabel};
        const targetSpec = buildTargetSpec(el);
        const direct = findScopedMatches(null, targetSpec);
        if (direct.length === 1 && direct[0] === el) return {tree_verified:true, fallback_reason:null, is_password:isPwd, scope:null, target:targetSpec, bounds, visible_label:visLabel};
        let resolvedScope = null;
        let anc = el.parentElement;
        for (let depth = 0; anc && anc !== document.body && anc !== document.documentElement && depth < 8 && !resolvedScope; depth++, anc = anc.parentElement) {
          const ancTag = (anc.localName || '').toLowerCase();
          const ancRole = implicitRole(anc);
          const ancTestId = getTestId(anc);
          const ancDomId = getStableDomId(anc);
          const baseScope = {tag: ancTag};
          if (ancRole) baseScope.role = ancRole;
          if (ancTestId) { const s = {...baseScope, test_id: ancTestId}; const m = findScopedMatches(s, targetSpec); if (m.length === 1 && m[0] === el) { resolvedScope = s; break; } }
          if (ancDomId) { const s = {...baseScope, dom_id: ancDomId}; const m = findScopedMatches(s, targetSpec); if (m.length === 1 && m[0] === el) { resolvedScope = s; break; } }
          for (const txt of collectScopeTexts(anc, targetSpec.name || '')) {
            const s = {...baseScope, has_text: txt};
            const m = findScopedMatches(s, targetSpec);
            if (m.length === 1 && m[0] === el) { resolvedScope = s; break; }
          }
        }
        if (resolvedScope) return {tree_verified:true, fallback_reason:null, is_password:isPwd, scope:resolvedScope, target:targetSpec, bounds, visible_label:visLabel};
        return {tree_verified:false, fallback_reason:direct.length > 1 ? 'ambiguous_siblings' : 'unverifiable_selector', is_password:isPwd, scope:null, target:targetSpec, bounds, visible_label:visLabel};
      }`;
    } else {
      if (!args.locator || typeof args.locator !== "object" || !args.locator.target)
        throw new Error("locate_element requires locator.target");
      arg = args.locator;
      body = `(locator) => { ${DOM_LOCATOR_CORE_JS}
        if (!locator || !locator.target) return {count:0, matches:[]};
        const found = findScopedMatches(locator.scope || null, locator.target);
        if (found.length === 1) {
          const el = found[0];
          const r = el.getBoundingClientRect();
          if ((r.bottom <= 0 || r.top >= window.innerHeight || r.right <= 0 || r.left >= window.innerWidth) && typeof el.scrollIntoView === 'function') {
            el.scrollIntoView({block:'center', inline:'nearest'});
          }
        }
        const matches = found.map(el => {
          const r = el.getBoundingClientRect();
          const isPwd = isPasswordEl(el);
          const tag = (el.localName || '').toLowerCase();
          let val = '';
          if (!isPwd) val = (tag === 'input' || tag === 'textarea' || tag === 'select') ? String(el.value || '') : normText(el.innerText || el.textContent);
          return {x:Math.round(r.left + r.width / 2), y:Math.round(r.top + r.height / 2),
            bounds:[Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
            tag, role:implicitRole(el), name:getAccessibleName(el), value:val, is_enabled:!el.disabled, is_password:isPwd};
        });
        return {count:matches.length, matches};
      }`;
    }
    await checkPage();
    const tree = await command(tabId, "Page.getFrameTree");
    await checkPage();
    const frameId = tree?.frameTree?.frame?.id;
    if (!frameId) throw new Error("Main frame unavailable for DOM locator");
    const world = await command(tabId, "Page.createIsolatedWorld", {frameId, worldName:"saygo-dom-locator"});
    await checkPage();
    const evaluated = await command(tabId, "Runtime.evaluate", {
      contextId: world.executionContextId,
      expression: `(${body})(${JSON.stringify(arg)})`,
      returnByValue: true,
      userGesture: false
    });
    if (evaluated.exceptionDetails) throw new Error("DOM locator evaluation failed");
    return evaluated.result?.value || {};
  }
  if (operation === "open_link_background") {
    // Narrow driver-only DOM exception: resolve the observed point to an anchor
    // URL. Never return node data/text, run click handlers or infer other targets.
    if (!captureDocuments.has(tabId)) captureDocuments.set(tabId, {});
    const document = captureDocuments.get(tabId);
    const before = await chrome.tabs.get(tabId);
    const checkLink = async () => {
      await target(args.page_id);
      const current = await chrome.tabs.get(tabId);
      if (trace.expired || ticket !== generation || captureDocuments.get(tabId) !== document ||
          current.url !== before.url || current.pendingUrl !== before.pendingUrl || current.windowId !== before.windowId)
        throw new Error("Link lookup expired or page/control changed; no tab created");
    };
    const p = await inputPoint(args.x, args.y);
    await checkLink();
    const group = `saygo-link-${ticket}-${trace.started}`;
    let link;
    try {
      const hit = await command(tabId, "DOM.getNodeForLocation", {...p, includeUserAgentShadowDOM:false});
      await checkLink();
      const world = await command(tabId, "Page.createIsolatedWorld", {frameId:hit.frameId, worldName:"saygo-link-reader"});
      await checkLink();
      const node = await command(tabId, "DOM.resolveNode", {backendNodeId:hit.backendNodeId,
        executionContextId:world.executionContextId, objectGroup:group});
      await checkLink();
      const result = await command(tabId, "Runtime.callFunctionOn", {objectId:node.object.objectId,
        functionDeclaration:`function() {
          if (!this.isConnected) return {error:'Hyperlink target changed; observe again'};
          let node = this.nodeType === 1 ? this : this.parentElement;
          for (let depth = 0; node && depth < 8; depth++, node = node.parentElement) {
            if (node.localName === 'a' && node.namespaceURI === 'http://www.w3.org/1999/xhtml' && node.hasAttribute('href')) {
              if (node.hasAttribute('download')) return {error:'Download links are not supported'};
              return {url:node.href};
            }
          }
          return {error:'No ordinary hyperlink at the selected coordinates'};
        }`, returnByValue:true, userGesture:false});
      if (result.exceptionDetails) throw new Error("Could not read hyperlink URL; no tab created");
      link = result.result?.value;
    } finally {
      // Do not reattach after manual release merely to clean up remote handles.
      if (ticket === generation && attached.has(tabId))
        await cdp(tabId, "Runtime.releaseObjectGroup", {objectGroup:group}).catch(() => {});
    }
    if (link?.error) throw new Error(link.error);
    let url;
    try { url = new URL(link?.url); } catch { throw new Error("Link requires an absolute HTTP(S) URL"); }
    if (!['http:', 'https:'].includes(url.protocol) || !url.hostname)
      throw new Error("Only HTTP(S) hyperlink URLs are supported");
    await checkLink();
    const tab = await chrome.tabs.create({url:url.href, active:false, windowId:before.windowId});
    return {page_id:`${args.page_id.slice(0, args.page_id.lastIndexOf(':'))}:${tab.id}`};
  }
  if (operation === "tap") {
    const p = await inputPoint(args.x,args.y);
    await command(tabId,"Input.dispatchMouseEvent",{type:"mousePressed",button:"left",clickCount:1,...p});
    await command(tabId,"Input.dispatchMouseEvent",{type:"mouseReleased",button:"left",clickCount:1,...p});
  } else if (operation === "hover") {
    const p = await inputPoint(args.x,args.y);
    await command(tabId,"Input.dispatchMouseEvent",{type:"mouseMoved",...p});
  } else if (operation === "double_click" || operation === "right_click") {
    const p = await inputPoint(args.x,args.y);
    const button = operation === "right_click" ? "right" : "left";
    const clickCount = operation === "double_click" ? 2 : 1;
    await command(tabId,"Input.dispatchMouseEvent",{type:"mousePressed",button,clickCount,...p});
    await command(tabId,"Input.dispatchMouseEvent",{type:"mouseReleased",button,clickCount,...p});
  } else if (operation === "long_press") {
    const p = await inputPoint(args.x,args.y);
    if (!Number.isFinite(args.duration) || args.duration < .1 || args.duration > 30) throw new Error("Invalid long-press duration");
    await command(tabId,"Input.dispatchMouseEvent",{type:"mousePressed",button:"left",clickCount:1,...p});
    try {
      await new Promise(resolve => setTimeout(resolve,args.duration*1000));
    } finally {
      await command(tabId,"Input.dispatchMouseEvent",{type:"mouseReleased",button:"left",clickCount:1,...p});
    }
  } else if (operation === "input") {
    if (typeof args.text !== "string") throw new Error("Invalid text");
    await command(tabId,"Input.insertText",{text:args.text});
  } else if (operation === "key") {
    const keys = {enter:["Enter",13],tab:["Tab",9],escape:["Escape",27],space:[" ",32],
      delete:["Backspace",8],backspace:["Backspace",8],arrow_up:["ArrowUp",38],arrow_down:["ArrowDown",40]};
    const select = args.key === "select_all";
    const key = select ? ["a",65] : keys[args.key.toLowerCase()];
    if (!key) throw new Error("Unsupported key");
    const modifiers = select ? (/Mac/.test(navigator.platform) ? 4 : 2) : 0;
    await command(tabId,"Input.dispatchKeyEvent",{type:"rawKeyDown",key:key[0],windowsVirtualKeyCode:key[1],modifiers});
    await command(tabId,"Input.dispatchKeyEvent",{type:"keyUp",key:key[0],windowsVirtualKeyCode:key[1],modifiers});
  } else if (operation === "scroll") {
    const metrics = await command(tabId,"Page.getLayoutMetrics");
    const v = metrics.cssVisualViewport;
    await wheel(tabId,v.clientWidth/2,v.clientHeight/2,args.direction === "up" ? -300 : 300);
  } else if (operation === "scroll_at") {
    const p = point(args.x,args.y);
    if (!Number.isFinite(args.amount) || Math.abs(args.amount) > 100) throw new Error("Invalid scroll amount");
    const {cssVisualViewport:v} = await command(tabId,"Page.getLayoutMetrics");
    if (p.x >= v.clientWidth || p.y >= v.clientHeight) throw new Error("Scroll coordinates outside viewport");
    // Hidden tabs can stall synthesized gestures. Focus emulation lets wheel
    // input complete without foregrounding; the following screenshot verifies it.
    await wheel(tabId,p.x,p.y,-args.amount*100);
  } else if (operation === "swipe") {
    const a = point(args.x1,args.y1), b = point(args.x2,args.y2);
    await command(tabId,"Input.dispatchMouseEvent",{type:"mousePressed",button:"left",clickCount:1,...a});
    try {
      for(let i=1;i<=10;i++) await command(tabId,"Input.dispatchMouseEvent",{type:"mouseMoved",button:"left",buttons:1,
        x:a.x+(b.x-a.x)*i/10,y:a.y+(b.y-a.y)*i/10});
    } finally { await command(tabId,"Input.dispatchMouseEvent",{type:"mouseReleased",button:"left",clickCount:1,...b}); }
  } else if (operation === "navigate") {
    if (!webURL(args.url)) throw new Error("Only HTTP(S) navigation is allowed");
    await chrome.tabs.update(tabId,{url:args.url});
  } else if (operation === "back") await chrome.tabs.goBack(tabId);
  else if (operation === "forward") await chrome.tabs.goForward(tabId);
  return {};
}
const DOM_LOCATOR_CORE_JS = `
  const TEST_ID_ATTRS = ['data-testid', 'data-test-id', 'data-cy', 'data-qa', 'data-test'];
  const INTERACTIVE_TAGS = new Set(['button', 'input', 'textarea', 'select', 'summary']);
  const INTERACTIVE_ROLES = new Set(['button', 'link', 'menuitem', 'tab', 'checkbox', 'radio', 'switch', 'option', 'combobox', 'textbox']);
  const OPAQUE_TAGS = new Set(['canvas', 'video', 'embed', 'object', 'html', 'body']);
  const UNSTABLE_ID_RE = /^(?:\\d+|:r[0-9a-z]+:|mui-\\d+|el-id-\\d+|rc_select_\\d+|react-select-\\d+|headlessui-[a-z-]+-\\d+|radix-[a-z0-9:-]+)$/i;
  function normText(s) { return String(s || '').replace(/\\s+/g, ' ').trim(); }
  function isVisible(el) {
    if (!el || !el.isConnected) return false;
    const style = window.getComputedStyle(el);
    if (!style || style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) return false;
    const rects = el.getClientRects();
    if (!rects || rects.length === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }
  function implicitRole(el) {
    const explicit = normText(el.getAttribute && el.getAttribute('role')).toLowerCase();
    if (explicit) return explicit;
    const tag = (el.localName || '').toLowerCase();
    if (tag === 'button') return 'button';
    if (tag === 'a' && el.hasAttribute('href')) return 'link';
    if (tag === 'textarea') return 'textbox';
    if (tag === 'select') return 'combobox';
    if (tag === 'tr') return 'row';
    if (tag === 'li') return 'listitem';
    if (/^h[1-6]$/.test(tag)) return 'heading';
    if (tag === 'input') {
      const t = (el.type || 'text').toLowerCase();
      if (t === 'checkbox') return 'checkbox';
      if (t === 'radio') return 'radio';
      if (t === 'button' || t === 'submit' || t === 'reset') return 'button';
      return 'textbox';
    }
    return '';
  }
  function isPasswordEl(el) { return (el.localName || '').toLowerCase() === 'input' && (el.type || '').toLowerCase() === 'password'; }
  function getTestId(el) {
    if (!el || !el.getAttribute) return '';
    for (const attr of TEST_ID_ATTRS) { const v = normText(el.getAttribute(attr)); if (v) return v; }
    return '';
  }
  function getStableDomId(el) {
    const id = normText(el && el.id);
    if (!id || UNSTABLE_ID_RE.test(id)) return '';
    return id;
  }
  function getAccessibleName(el) {
    if (!el || !el.getAttribute) return '';
    const aria = normText(el.getAttribute('aria-label'));
    if (aria) return aria.slice(0, 80);
    const labelledBy = normText(el.getAttribute('aria-labelledby'));
    if (labelledBy) {
      const parts = labelledBy.split(/\\s+/).map(id => { const ref = document.getElementById(id); return ref ? normText(ref.innerText || ref.textContent) : ''; }).filter(Boolean);
      if (parts.length) return parts.join(' ').slice(0, 80);
    }
    const tag = (el.localName || '').toLowerCase();
    if (el.labels && el.labels.length > 0) {
      const lbl = normText(Array.from(el.labels).map(l => l.innerText || l.textContent).join(' '));
      if (lbl) return lbl.slice(0, 80);
    }
    const closestLabel = el.closest && el.closest('label');
    if (closestLabel && closestLabel !== el) {
      const clone = closestLabel.cloneNode(true);
      clone.querySelectorAll('input,textarea,select').forEach(n => n.remove());
      const lbl = normText(clone.textContent);
      if (lbl) return lbl.slice(0, 80);
    }
    if (tag === 'input' || tag === 'textarea') {
      const t = (el.type || 'text').toLowerCase();
      if (t === 'submit' || t === 'button' || t === 'reset') return normText(el.value).slice(0, 80);
      const ph = normText(el.getAttribute('placeholder'));
      return ph ? ph.slice(0, 80) : '';
    }
    const title = normText(el.getAttribute('title'));
    const txt = normText(el.innerText || el.textContent);
    if (txt && txt.length <= 80) return txt;
    return title ? title.slice(0, 80) : '';
  }
  function hitElementAt(x, y) {
    let el = document.elementFromPoint(x, y);
    let guard = 0;
    while (el && el.shadowRoot && guard++ < 8) {
      const inner = el.shadowRoot.elementFromPoint(x, y);
      if (!inner || inner === el) break;
      el = inner;
    }
    return el;
  }
  function normalizeTarget(el) {
    let cur = el;
    for (let depth = 0; cur && depth < 6; depth++, cur = cur.parentElement) {
      const tag = (cur.localName || '').toLowerCase();
      if (OPAQUE_TAGS.has(tag)) return depth === 0 ? cur : el;
      const role = implicitRole(cur);
      if (INTERACTIVE_TAGS.has(tag) || (tag === 'a' && cur.hasAttribute('href')) || INTERACTIVE_ROLES.has(role)) return cur;
    }
    return el;
  }
  function isOpaqueCanvas(el) {
    if (!el) return 'no_dom_element_at_point';
    const tag = (el.localName || '').toLowerCase();
    if (OPAQUE_TAGS.has(tag)) return 'opaque_canvas_or_media';
    if (tag === 'svg' && !INTERACTIVE_ROLES.has(implicitRole(el)) && !getTestId(el) && !getAccessibleName(el)) return 'opaque_canvas_or_media';
    return null;
  }
  function buildTargetSpec(el) {
    const tag = (el.localName || '').toLowerCase();
    const role = implicitRole(el);
    const testId = getTestId(el);
    const domId = getStableDomId(el);
    const name = getAccessibleName(el);
    const nameAttr = normText(el.getAttribute && el.getAttribute('name'));
    const spec = {tag};
    if (role) spec.role = role;
    if (testId) spec.test_id = testId;
    if (domId) spec.dom_id = domId;
    if (name) spec.name = name;
    if (nameAttr && (tag === 'input' || tag === 'textarea' || tag === 'select')) spec.name_attr = nameAttr;
    if (tag === 'input') spec.input_type = (el.type || 'text').toLowerCase();
    return spec;
  }
  function targetMatches(el, target) {
    if (!isVisible(el) || !target) return false;
    const tag = (el.localName || '').toLowerCase();
    if (target.tag && tag !== String(target.tag).toLowerCase()) return false;
    if (target.role && implicitRole(el) !== String(target.role).toLowerCase()) return false;
    if (target.test_id && getTestId(el) !== String(target.test_id)) return false;
    if (target.dom_id && getStableDomId(el) !== String(target.dom_id)) return false;
    if (target.name_attr && normText(el.getAttribute && el.getAttribute('name')) !== String(target.name_attr)) return false;
    if (target.input_type && tag === 'input' && (el.type || 'text').toLowerCase() !== String(target.input_type).toLowerCase()) return false;
    if (target.name && getAccessibleName(el) !== normText(target.name)) return false;
    if (target.name_contains) {
      const actual = getAccessibleName(el) || normText(el.innerText || el.textContent);
      if (actual.toLowerCase().indexOf(normText(target.name_contains).toLowerCase()) < 0) return false;
    }
    return true;
  }
  function collectScopeTexts(container, excludeName) {
    const semantic = []; const numeric = []; const seen = new Set();
    const NUMERIC_OR_PRICE_RE = /^[\\s$¥€£₹+\\-.,:%0-9/]+$/;
    let visited = 0;
    function walk(node, depth) {
      if (!node || node.nodeType !== 1 || visited >= 60 || !isVisible(node) || isPasswordEl(node)) return;
      visited++;
      if (depth > 0) {
        const tag = (node.localName || '').toLowerCase();
        if (tag !== 'button' && tag !== 'input' && tag !== 'textarea' && tag !== 'select') {
          let direct = '';
          for (const child of node.childNodes) { if (child.nodeType === 3) direct += ' ' + child.textContent; }
          direct = normText(direct);
          if (direct && direct.length <= 80 && direct !== excludeName && !seen.has(direct)) {
            seen.add(direct);
            if (NUMERIC_OR_PRICE_RE.test(direct)) numeric.push(direct);
            else semantic.push(direct);
          }
        }
      }
      if (depth < 4) {
        for (const ch of node.children) { if (visited >= 60) break; walk(ch, depth + 1); }
      }
    }
    walk(container, 0);
    return semantic.concat(numeric);
  }
  function scopeMatches(el, scope) {
    if (!isVisible(el) || !scope) return false;
    if (scope.tag && (el.localName || '').toLowerCase() !== String(scope.tag).toLowerCase()) return false;
    if (scope.role && implicitRole(el) !== String(scope.role).toLowerCase()) return false;
    if (scope.test_id && getTestId(el) !== String(scope.test_id)) return false;
    if (scope.dom_id && getStableDomId(el) !== String(scope.dom_id)) return false;
    if (scope.has_text) {
      const needle = normText(scope.has_text).toLowerCase();
      if (normText(el.innerText || el.textContent).toLowerCase().indexOf(needle) < 0) return false;
    }
    return true;
  }
  function findScopedMatches(scope, target) {
    const all = Array.from(document.querySelectorAll('*'));
    if (!scope) return all.filter(el => targetMatches(el, target));
    const candidates = all.filter(el => scopeMatches(el, scope));
    const innermost = candidates.filter(sc => !candidates.some(other => other !== sc && sc.contains(other)));
    const seen = new Set(); const matched = [];
    for (const sc of innermost) {
      for (const el of sc.querySelectorAll('*')) {
        if (!seen.has(el) && targetMatches(el, target)) { seen.add(el); matched.push(el); }
      }
    }
    return matched;
  }
`;

chrome.debugger.onDetach.addListener(({tabId}, reason) => {
  captureDocuments.delete(tabId);
  captureStreams.delete(tabId);
  attached.delete(tabId);
  network.end(tabId, reason);
  // Chrome's "Cancel" control must not be undone by automatic reattachment.
  if (reason === "canceled_by_user") {
    void saveStartupPreference(false).catch(() => {});
    void updateBlocked(blocked => [...new Set([...blocked, tabId])]);
  }
});
chrome.debugger.onEvent.addListener((source, method, params) => {
  if (method === "Page.screencastFrame") {
    // Acknowledge only our top-level stream; discard the frame payload.
    // Otherwise Chrome stops producing frames when its queue fills.
    if (!source.sessionId && captureStreams.has(source.tabId) && attached.has(source.tabId))
      void cdp(source.tabId, "Page.screencastFrameAck", {sessionId:params.sessionId}).catch(() => {});
    return;
  }
  if (!source.sessionId) void network.event(source.tabId, method, params).catch(error => {
    network.end(source.tabId, String(error.message || error));
  });
});
chrome.tabs.onCreated.addListener(tab => {
  if (port && webURL(tab.pendingUrl || tab.url)) void autoNetwork(tab.id);
});
chrome.tabs.onUpdated.addListener((tabId, change, tab) => {
  if (captureDocuments.has(tabId) && (change.url || change.status === "loading")) {
    captureDocuments.set(tabId, {});
  }
  if (port && webURL(tab.pendingUrl || tab.url) && (change.url || change.status)) void autoNetwork(tabId);
});
chrome.tabs.onRemoved.addListener(tabId => {
  captureDocuments.delete(tabId);
  captureStreams.delete(tabId);
  for (const key of captureHistory.keys()) {
    if (Number(key.split(':').at(-1)) === tabId) captureHistory.delete(key);
  }
  network.tabs.delete(tabId); networkPaused.delete(tabId);
  attached.delete(tabId);
  void updateBlocked(blocked => blocked.filter(id => id !== tabId));
});
function connectionStatus() {
  return {connected:!!port && negotiated,error:preferenceError || connectionError,
    reconnect_on_startup:preferenceKnown ? reconnectOnStartup : null,
    protocol:PROTOCOL,version:chrome.runtime.getManifest().version};
}
chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (sender.id !== chrome.runtime.id) return false;
  (async () => {
    if (message.type === "connect") await connect();
    else if (message.type === "release") await release();
    else await ready;
    return {...connectionStatus(),pages:await pages()};
  })().then(reply, error => reply({...connectionStatus(),error:String(error.message || error)}));
  return true;
});
