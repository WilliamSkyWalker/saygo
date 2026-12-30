"""Opt-in real Chrome E2E tests for recording, dual compilation, and DOM locator replay.

Zero mocks: launches real Chrome (`SAYGO_TEST_CHROME`) against a local HTTP fixture page
and exercises BOTH Saygo Chrome backends:
  1. PlaywrightBrowserPlatform (CDP connection to live Chrome)
  2. ExtensionBrowserPlatform (real `extensions/saygo-browser` + real `browser_bridge.py` host)

Verifies for both backends:
  - Recording email + `<input type="password">` (automatic ${PASSWORD} redaction on disk)
    + identically named `<button>详情</button>` inside Order A row (scoped disambiguation)
  - Compiling to `.locator.json` (Target 1) and Chinese `.feature` visual CASE (Target 2)
  - Resizing viewport & swapping Order A / Order B rows, then replaying `--mode tree`
    so Order A (NOT Order B!) is opened
  - Strict tree preflight rejection for `<canvas>` and runtime ambiguity rejection for
    duplicate Order A rows (zero misclicks)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from saygo.devices import service
from saygo.integrations.browser_bridge import install
from saygo.platforms import device_session as ds
from saygo.platforms.browser_extension import ExtensionBrowserPlatform
from saygo.platforms.browser_playwright import PlaywrightBrowserPlatform
from saygo.qa.gherkin import parse_feature
from saygo.recording import (
    compile_to_locator,
    compile_to_visual_case,
    load_recording,
    start_recording,
    stop_recording,
)
from saygo.runtime.engine import Runtime
from saygo.runtime.store import Store

ORDER_PAGE_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <title>Saygo Order Web Demo</title>
  <style>
    body { font-family: sans-serif; margin: 16px; background: #f8fafc; }
    .form-row { margin-bottom: 10px; }
    label { display: inline-block; width: 60px; }
    input { width: 240px; height: 28px; padding: 2px 6px; }
    #detail-banner { background: #fef9c3; padding: 8px 12px; margin: 12px 0; min-height: 24px; }
    table { border-collapse: collapse; width: 520px; background: #fff; }
    td { border: 1px solid #cbd5e1; padding: 10px; }
    tr.order-row button { padding: 6px 14px; cursor: pointer; }
    #canvas-wrap { margin-top: 16px; }
    canvas { border: 1px solid #16a34a; background: #dcfce7; display: block; }
  </style>
</head>
<body>
  <div class="form-row">
    <label for="f-email">账号</label>
    <input id="f-email" name="email" type="email" aria-label="账号" placeholder="请输入账号" />
  </div>
  <div class="form-row">
    <label for="f-pwd">密码</label>
    <input id="f-pwd" name="password" type="password" aria-label="密码" placeholder="请输入密码" />
  </div>

  <h2 id="detail-banner">Ready</h2>

  <table>
    <tbody id="order-body">
      <tr class="order-row" data-order="A">
        <td><span>订单 A</span></td>
        <td>$199.00</td>
        <td><button type="button" onclick="openOrder('订单 A')">详情</button></td>
      </tr>
      <tr class="order-row" data-order="B">
        <td><span>订单 B</span></td>
        <td>$399.00</td>
        <td><button type="button" onclick="openOrder('订单 B')">详情</button></td>
      </tr>
    </tbody>
  </table>

  <div id="canvas-wrap">
    <canvas id="chart-canvas" width="260" height="80"></canvas>
  </div>

  <script>
    window.__state = { openedOrder: '', detailClicks: 0, canvasClicks: 0, canvasPt: '', swapped: false };
    function openOrder(name) {
      window.__state.detailClicks += 1;
      window.__state.openedOrder = name;
      document.getElementById('detail-banner').textContent = '当前查看：' + name + ' 详情';
    }
    const cv = document.getElementById('chart-canvas');
    const ctx = cv.getContext('2d');
    ctx.fillStyle = '#15803d';
    ctx.fillRect(20, 20, 100, 40);
    ctx.fillStyle = '#ffffff';
    ctx.fillText('Canvas Action', 32, 44);
    cv.addEventListener('mousedown', (e) => {
      const r = cv.getBoundingClientRect();
      window.__state.canvasClicks += 1;
      window.__state.canvasPt = Math.round(e.clientX - r.left) + ',' + Math.round(e.clientY - r.top);
    });
    window.swapAndClear = function() {
      const tbody = document.getElementById('order-body');
      const rows = Array.from(tbody.querySelectorAll('tr'));
      tbody.appendChild(rows[0]); // Move Order A below Order B
      document.body.style.paddingLeft = '160px';
      document.body.style.paddingTop = '70px';
      document.querySelector('table').style.width = '680px';
      document.getElementById('f-email').value = '';
      document.getElementById('f-pwd').value = '';
      document.getElementById('detail-banner').textContent = 'Ready';
      window.__state.openedOrder = '';
      window.__state.detailClicks = 0;
      window.__state.swapped = true;
    };
    window.addDuplicateOrderA = function() {
      const tbody = document.getElementById('order-body');
      const tr = document.createElement('tr');
      tr.className = 'order-row dup-a';
      tr.innerHTML = '<td><span>订单 A</span></td><td>$299.00</td><td><button type="button" onclick="openOrder(\\'订单 A\\')">详情</button></td>';
      tbody.appendChild(tr);
    };
    window.removeDuplicateOrderA = function() {
      document.querySelectorAll('tr.dup-a').forEach(el => el.remove());
    };
    window.getPoints = function() {
      function center(el) {
        const r = el.getBoundingClientRect();
        return [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)];
      }
      const btnA = document.querySelector('tr[data-order="A"] button');
      const btnB = document.querySelector('tr[data-order="B"] button');
      return {
        email: center(document.getElementById('f-email')),
        password: center(document.getElementById('f-pwd')),
        orderA: center(btnA),
        orderB: center(btnB),
        canvas: center(document.getElementById('chart-canvas'))
      };
    };
    window.getSnapshot = function() {
      return {
        email: document.getElementById('f-email').value,
        passwordLen: document.getElementById('f-pwd').value.length,
        detailBanner: document.getElementById('detail-banner').textContent,
        ...window.__state,
        points: window.getPoints()
      };
    };
  </script>
</body>
</html>
"""


class _OrderPageHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = ORDER_PAGE_HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        return None


def _run_chrome_scenario(test_case: unittest.TestCase, session_name: str, eval_js, root: Path):
    """Run the full record -> convert -> mutate -> replay -> strict-guard scenario."""
    pts = eval_js("window.getPoints()")
    started = start_recording(session_name, name="chrome_order_a_flow")
    rec_id = started["recording_id"]

    # 1) Email tap + input
    obs = service.execute("screenshot", session_name)
    test_case.assertTrue(obs["ok"], obs)
    r = service.execute("act", session_name, action={"type": "tap", "x": pts["email"][0], "y": pts["email"][1]}, observation_id=obs["id"])
    test_case.assertTrue(r["ok"], r)
    obs = service.execute("screenshot", session_name)
    r = service.execute("act", session_name, action={"type": "input", "text": "web.user@example.com"}, observation_id=obs["id"])
    test_case.assertTrue(r["ok"], r)

    # 2) Password tap + input (must auto-redact via DOM input[type=password])
    obs = service.execute("screenshot", session_name)
    r = service.execute("act", session_name, action={"type": "tap", "x": pts["password"][0], "y": pts["password"][1]}, observation_id=obs["id"])
    test_case.assertTrue(r["ok"], r)
    obs = service.execute("screenshot", session_name)
    r = service.execute("act", session_name, action={"type": "input", "text": "ChromeSecretPwd99!"}, observation_id=obs["id"])
    test_case.assertTrue(r["ok"], r)

    # 3) Order A Detail button (no ID, identical button text to Order B!)
    obs = service.execute("screenshot", session_name)
    r = service.execute("act", session_name, action={"type": "tap", "x": pts["orderA"][0], "y": pts["orderA"][1]}, observation_id=obs["id"])
    test_case.assertTrue(r["ok"], r)

    snap = eval_js("window.getSnapshot()")
    test_case.assertEqual(snap["openedOrder"], "订单 A", snap)
    test_case.assertEqual(snap["email"], "web.user@example.com", snap)
    test_case.assertEqual(snap["passwordLen"], len("ChromeSecretPwd99!"), snap)

    summary = stop_recording(session_name)
    test_case.assertEqual(summary["step_count"], 5, summary)
    test_case.assertEqual(summary["tree_verified_steps"], 3, summary)
    test_case.assertEqual(summary["tree_unsupported_steps"], 0, summary)

    bundle = load_recording(rec_id)
    rec_text = (Path(bundle["_bundle_dir"]) / "recording.json").read_text(encoding="utf-8")
    test_case.assertNotIn("ChromeSecretPwd99!", rec_text)
    test_case.assertNotIn("web.user@example.com", rec_text)
    test_case.assertIn("${PASSWORD}", rec_text)
    test_case.assertIn("${EMAIL}", rec_text)

    et_order = bundle["steps"][4]["element_target"]
    test_case.assertTrue(et_order["tree_verified"], et_order)
    test_case.assertEqual(et_order["target"].get("role"), "button", et_order)
    test_case.assertEqual(et_order["target"].get("name"), "详情", et_order)
    test_case.assertIsNotNone(et_order.get("scope"), et_order)
    test_case.assertIn("订单 A", et_order["scope"].get("has_text", ""), et_order)

    # Convert to BOTH targets
    out_dir = root / f"exports-{session_name}"
    out_dir.mkdir(parents=True, exist_ok=True)
    loc_path = out_dir / "order_a.locator.json"
    wf = compile_to_locator(
        bundle,
        out_path=loc_path,
        checks=[{
            "locator": {"tree": {"scope": None, "target": {"dom_id": "detail-banner"}}},
            "expect": "text_contains",
            "text": "订单 A",
        }],
    )
    loc_path.write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding="utf-8")

    feat_path = out_dir / "order_a.feature"
    vc = compile_to_visual_case(
        bundle,
        target_name="order-web",
        fmt="feature",
        tc_id="TC-WEB-001",
        use_llm="never",
        with_ref=True,
        out_path=feat_path,
        assertions=["页面标题横幅显示“当前查看：订单 A 详情”"],
    )
    feat_path.write_text(vc["content"], encoding="utf-8")

    # Mutate layout (shift padding/width) & swap Order A / Order B rows on the live page!
    eval_js("window.swapAndClear()")
    mutated = eval_js("window.getSnapshot()")
    test_case.assertTrue(mutated["swapped"])
    test_case.assertGreater(mutated["points"]["orderA"][1], mutated["points"]["orderB"][1])
    test_case.assertNotEqual(mutated["points"]["orderA"], pts["orderA"])

    # Replay Target 1 in strict --mode tree
    wf_replay = json.loads(loc_path.read_text(encoding="utf-8"))
    wf_replay["inputs"]["EMAIL"] = "replay.web@example.com"
    wf_replay["inputs"]["PASSWORD"] = "ReplayedWebPwd88!"
    rt = Runtime(Store(root / f"rt-{session_name}"), locator_mode="tree")
    done = rt.run(rt.create(wf_replay, base_dir=out_dir, locator_mode="tree")["id"])
    test_case.assertEqual(done["status"], "succeeded", done)

    after_replay = eval_js("window.getSnapshot()")
    test_case.assertEqual(after_replay["email"], "replay.web@example.com", after_replay)
    test_case.assertEqual(after_replay["passwordLen"], len("ReplayedWebPwd88!"), after_replay)
    test_case.assertEqual(after_replay["openedOrder"], "订单 A", after_replay)
    test_case.assertIn("订单 A", after_replay["detailBanner"])

    # Strict tree preflight rejects <canvas> click before dispatching anything
    c_start = start_recording(session_name, name="chrome_canvas_test")
    c_rec_id = c_start["recording_id"]
    c_pts = eval_js("window.getPoints()")
    obs = service.execute("screenshot", session_name)
    r_c = service.execute("act", session_name, action={"type": "tap", "x": c_pts["canvas"][0], "y": c_pts["canvas"][1]}, observation_id=obs["id"])
    test_case.assertTrue(r_c["ok"], r_c)
    test_case.assertEqual(eval_js("window.getSnapshot()")["canvasClicks"], 1)
    c_sum = stop_recording(session_name)
    test_case.assertEqual(c_sum["tree_verified_steps"], 0, c_sum)
    test_case.assertEqual(c_sum["tree_unsupported_steps"], 1, c_sum)

    canvas_wf = compile_to_locator(load_recording(c_rec_id))
    test_case.assertEqual(canvas_wf["steps"][0]["locator"]["tree_unsupported_reason"], "opaque_canvas_or_media")
    rt_c = Runtime(Store(root / f"rt-canvas-{session_name}"), locator_mode="tree")
    c_done = rt_c.run(rt_c.create(canvas_wf, locator_mode="tree")["id"])
    test_case.assertEqual(c_done["status"], "failed")
    test_case.assertIn("opaque_canvas_or_media", c_done["error"])
    test_case.assertEqual(eval_js("window.getSnapshot()")["canvasClicks"], 1)

    # Ambiguity rejection when duplicate Order A row appears
    eval_js("window.addDuplicateOrderA()")
    clicks_before = eval_js("window.getSnapshot()")["detailClicks"]
    only_order_wf = dict(wf_replay, steps=[wf_replay["steps"][4]])
    rt_amb = Runtime(Store(root / f"rt-amb-{session_name}"), locator_mode="tree")
    amb_done = rt_amb.run(rt_amb.create(only_order_wf, locator_mode="tree")["id"])
    test_case.assertEqual(amb_done["status"], "failed", amb_done)
    test_case.assertIn("Ambiguous", amb_done["error"])
    test_case.assertEqual(eval_js("window.getSnapshot()")["detailClicks"], clicks_before)
    eval_js("window.removeDuplicateOrderA()")

    # Target 2 Visual CASE assertions
    parsed = parse_feature(feat_path.read_text(encoding="utf-8"), source_file=str(feat_path))
    test_case.assertEqual(len(parsed.scenarios), 1)
    test_case.assertEqual(parsed.scenarios[0].tc_id, "TC-WEB-001")
    test_case.assertEqual(vc["coalesced_step_count"], 3)
    test_case.assertIn("@browser", vc["content"])
    test_case.assertNotIn("f-email", vc["content"])
    test_case.assertNotIn("f-pwd", vc["content"])
    test_case.assertNotIn("ChromeSecretPwd99!", vc["content"])
    test_case.assertTrue((out_dir / "refs" / "tc-web-001_final.png").is_file())


@unittest.skipUnless(
    os.environ.get("SAYGO_TEST_CHROME"),
    "set SAYGO_TEST_CHROME=/path/to/chrome to run real Chrome recording E2E",
)
class ChromeRecordingLiveE2ETests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="saygo-chrome-rec-e2e-")
        self.root = Path(self._tmp.name)
        self.old_state_dir = ds.STATE_DIR
        self.old_home = os.environ.get("SAYGO_HOME_DIR")
        os.environ["SAYGO_HOME_DIR"] = str(self.root / "home")
        ds.STATE_DIR = self.root / "home" / "device-sessions"

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _OrderPageHandler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        ds.STATE_DIR = self.old_state_dir
        if self.old_home is None:
            os.environ.pop("SAYGO_HOME_DIR", None)
        else:
            os.environ["SAYGO_HOME_DIR"] = self.old_home
        self._tmp.cleanup()

    def test_playwright_cdp_real_chrome_record_convert_and_replay(self):
        from concurrent.futures import ThreadPoolExecutor
        from playwright.sync_api import sync_playwright

        chrome = os.environ.get("SAYGO_TEST_BRANDED_CHROME") or os.environ["SAYGO_TEST_CHROME"]
        port = 19337
        profile_dir = self.root / "pw-profile"
        proc = subprocess.Popen(
            [
                chrome,
                f"--remote-debugging-port={port}",
                f"--user-data-dir={profile_dir}",
                "--headless=new",
                "--window-size=1280,800",
                "--no-first-run",
                "--no-default-browser-check",
                self.url,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        # Keep helper Playwright calls on a separate thread so they never collide with
        # PlaywrightBrowserPlatform's thread-local sync_playwright() loop on the main thread.
        helper_pool = ThreadPoolExecutor(max_workers=1)
        try:
            self.assertTrue(ds._devtools_ready(port, timeout=20), "Chrome CDP did not become ready")

            def init_page():
                with sync_playwright() as pw:
                    browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=15000)
                    try:
                        page = browser.contexts[0].pages[0]
                        page.goto(self.url, wait_until="domcontentloaded")
                        cdp = page.context.new_cdp_session(page)
                        tid = cdp.send("Target.getTargetInfo")["targetInfo"]["targetId"]
                        cdp.detach()
                        return tid
                    finally:
                        browser.close()

            target_id = helper_pool.submit(init_page).result(timeout=30)

            def eval_js(expr: str):
                def _run():
                    with sync_playwright() as pw:
                        browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=15000)
                        try:
                            page = browser.contexts[0].pages[0]
                            return page.evaluate(expr)
                        finally:
                            browser.close()
                return helper_pool.submit(_run).result(timeout=30)

            ds.save_state(
                "chrome-pw",
                {
                    "kind": "browser",
                    "browser_backend": "playwright",
                    "debugger_address": f"127.0.0.1:{port}",
                    "port": port,
                    "page_id": target_id,
                },
            )
            _run_chrome_scenario(self, "chrome-pw", eval_js, self.root)
        finally:
            helper_pool.shutdown(wait=True)
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)

    def test_chrome_extension_real_bridge_record_convert_and_replay(self):
        from playwright.sync_api import sync_playwright

        extension = Path(os.environ.get("SAYGO_TEST_EXTENSION", "extensions/saygo-browser")).resolve()
        chrome = os.environ["SAYGO_TEST_CHROME"]
        bridge_dir = self.root / "bridge"
        with sync_playwright() as pw:
            context = pw.chromium.launch_persistent_context(
                str(self.root / "ext-profile"),
                executable_path=chrome,
                headless=os.environ.get("SAYGO_TEST_HEADED") != "1",
                no_viewport=True,
                ignore_default_args=[
                    "--disable-background-timer-throttling",
                    "--disable-backgrounding-occluded-windows",
                    "--disable-renderer-backgrounding",
                ],
                args=[
                    "--no-sandbox",
                    "--window-size=1280,800",
                    f"--disable-extensions-except={extension}",
                    f"--load-extension={extension}",
                ],
            )
            try:
                worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker", timeout=15000)
                eid = worker.url.split("/")[2]
                win_reg_paths = [
                    r"Software\Google\Chrome\NativeMessagingHosts\com.saygo.browser",
                    r"Software\Chromium\NativeMessagingHosts\com.saygo.browser",
                    r"Software\Google\Chrome for Testing\NativeMessagingHosts\com.saygo.browser",
                ]
                win_reg_backups: dict[str, str | None] = {}
                if os.name == "nt":
                    import winreg
                    for reg_path in win_reg_paths:
                        try:
                            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path) as k:
                                win_reg_backups[reg_path] = winreg.QueryValueEx(k, "")[0]
                        except FileNotFoundError:
                            win_reg_backups[reg_path] = None
                    installed = install(bridge_dir, eid, "chrome")
                    manifest_str = installed["manifest"]
                    for reg_path in win_reg_paths[1:]:
                        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, reg_path) as k:
                            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, manifest_str)
                else:
                    with patch("pathlib.Path.home", return_value=self.root):
                        install(bridge_dir, eid, "chrome")
                    manifest = self.root / ".config/google-chrome/NativeMessagingHosts/com.saygo.browser.json"
                    if manifest.is_file():
                        for name in ("chromium", "google-chrome-for-testing"):
                            dest = self.root / ".config" / name / "NativeMessagingHosts/com.saygo.browser.json"
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            dest.write_bytes(manifest.read_bytes())
                        dest = self.root / "ext-profile/NativeMessagingHosts/com.saygo.browser.json"
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        dest.write_bytes(manifest.read_bytes())

                try:
                    page = context.pages[0]
                    page.goto(self.url, wait_until="domcontentloaded")
                    ui = context.new_page()
                    ui.goto(f"chrome-extension://{eid}/popup.html")
                    page.bring_to_front()
                    ui.evaluate("() => chrome.runtime.sendMessage({type: 'connect'})")

                    deadline = time.monotonic() + 12.0
                    while time.monotonic() < deadline:
                        st_file = bridge_dir / "status.json"
                        if st_file.is_file():
                            st = json.loads(st_file.read_text(encoding="utf-8"))
                            if st.get("connected"):
                                break
                        page.wait_for_timeout(150)
                    status = ui.evaluate("() => chrome.runtime.sendMessage({type: 'status'})")
                    self.assertTrue(status.get("connected"), status)
                    pages = [p for p in status.get("pages", []) if self.url.rstrip("/") in p.get("url", "")]
                    self.assertEqual(len(pages), 1, status)
                    page_id = pages[0]["page_id"]

                    ds.save_state(
                        "chrome-ext",
                        {
                            "kind": "browser",
                            "browser_backend": "extension",
                            "bridge_directory": str(bridge_dir),
                            "page_id": page_id,
                        },
                    )
                    try:
                        _run_chrome_scenario(self, "chrome-ext", page.evaluate, self.root)
                    finally:
                        try:
                            ui.evaluate("() => chrome.runtime.sendMessage({type: 'release'})")
                        except Exception:
                            pass
                finally:
                    if os.name == "nt":
                        import winreg
                        for reg_path, prev in win_reg_backups.items():
                            if prev is not None:
                                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, reg_path) as k:
                                    winreg.SetValueEx(k, "", 0, winreg.REG_SZ, prev)
                            else:
                                try:
                                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, reg_path)
                                except OSError:
                                    pass
            finally:
                context.close()


if __name__ == "__main__":
    unittest.main()
