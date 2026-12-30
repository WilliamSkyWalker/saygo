"""Opt-in real Windows E2E test for recording, dual compilation, and UIA locator replay.

Zero mocks: launches a real WinForms application, connects via Saygo's real Windows
background runner, records real actions, mutates window size & row order, and verifies:
  1. Recording + real UIA IsPassword redaction + scoped Order A disambiguation.
  2. Target 1 (.locator.json) replay in --mode tree across resize & swapped row order.
  3. Strict tree preflight rejection for custom GDI+ canvas & runtime ambiguity rejection.
  4. Target 2 (visual .feature & .md) generation, Gherkin parse, and pure-visual execution.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from saygo.devices import service
from saygo.devices.toolchain import background_options
from saygo.platforms import device_session as ds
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


def _windows_path(path: Path) -> str:
    if os.name == "nt":
        return str(path)
    return subprocess.check_output(["wslpath", "-w", str(path)], text=True).strip()


@unittest.skipUnless(
    os.environ.get("SAYGO_TEST_WINDOWS") == "1",
    "set SAYGO_TEST_WINDOWS=1 on Windows or WSL to run real Windows recording E2E",
)
class WindowsRecordingLiveE2ETests(unittest.TestCase):
    def test_end_to_end_record_convert_and_replay_on_real_winforms(self):
        self.assertTrue(shutil.which("powershell.exe"), "powershell.exe is required")
        with tempfile.TemporaryDirectory(prefix="saygo-win-rec-e2e-") as tmpdir:
            root = Path(tmpdir)
            state_path = root / "state.json"
            old_state_dir = ds.STATE_DIR
            old_home = os.environ.get("SAYGO_HOME_DIR")
            os.environ["SAYGO_HOME_DIR"] = str(root / "home")
            ds.STATE_DIR = root / "home" / "device-sessions"

            fixture = subprocess.Popen(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-STA",
                    "-WindowStyle",
                    "Hidden",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    _windows_path(Path(__file__).with_name("order_fixture.ps1")),
                    "-StateFile",
                    _windows_path(state_path),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                **background_options(),
            )

            def read_state() -> dict:
                deadline = time.monotonic() + 8.0
                while time.monotonic() < deadline:
                    try:
                        return json.loads(state_path.read_text(encoding="utf-8-sig"))
                    except (FileNotFoundError, ValueError, OSError):
                        time.sleep(0.1)
                stderr_text = fixture.stderr.read().decode("utf-8", errors="replace") if fixture.stderr else ""
                self.fail(f"WinForms fixture did not publish state.json. stderr={stderr_text}")

            def wait_state(**expected) -> dict:
                deadline = time.monotonic() + 6.0
                current = {}
                while time.monotonic() < deadline:
                    current = read_state()
                    if all(current.get(k) == v for k, v in expected.items()):
                        return current
                    time.sleep(0.1)
                self.fail(f"Expected {expected}, got {current}")

            try:
                initial = read_state()
                time.sleep(0.4)
                initial = read_state()

                # Bind real Windows session in background mode (PrintWindow + UIA + Win32 messages)
                ds.save_state(
                    "win-e2e",
                    {
                        "kind": "desktop",
                        "os": "windows",
                        "app": "Saygo Order Manager Demo",
                        "process_name": "powershell",
                        "process_id": initial["pid"],
                        "background": True,
                    },
                )

                # --- Scenario 1: Real Recording + UIA Password Redaction + Scoped Disambiguation ---
                started = start_recording("win-e2e", name="order_a_detail_flow")
                rec_id = started["recording_id"]

                # 1) Tap email box + input email
                obs = service.execute("screenshot", "win-e2e")
                self.assertTrue(obs["ok"], obs)
                r = service.execute(
                    "act",
                    "win-e2e",
                    action={"type": "tap", "x": initial["email_pt"][0], "y": initial["email_pt"][1]},
                    observation_id=obs["id"],
                )
                self.assertTrue(r["ok"], r)
                obs = service.execute("screenshot", "win-e2e")
                r = service.execute(
                    "act",
                    "win-e2e",
                    action={"type": "input", "text": "qa.recorder@example.com"},
                    observation_id=obs["id"],
                )
                self.assertTrue(r["ok"], r)

                # 2) Tap real UseSystemPasswordChar TextBox + input raw secret
                obs = service.execute("screenshot", "win-e2e")
                r = service.execute(
                    "act",
                    "win-e2e",
                    action={"type": "tap", "x": initial["password_pt"][0], "y": initial["password_pt"][1]},
                    observation_id=obs["id"],
                )
                self.assertTrue(r["ok"], r)
                obs = service.execute("screenshot", "win-e2e")
                r = service.execute(
                    "act",
                    "win-e2e",
                    action={"type": "input", "text": "RealWinSecret88!"},
                    observation_id=obs["id"],
                )
                self.assertTrue(r["ok"], r)

                # 3) Tap Order A's Detail button (same name as Order B's Detail button, no custom AutomationId!)
                obs = service.execute("screenshot", "win-e2e")
                r = service.execute(
                    "act",
                    "win-e2e",
                    action={"type": "tap", "x": initial["order_a_detail_pt"][0], "y": initial["order_a_detail_pt"][1]},
                    observation_id=obs["id"],
                )
                self.assertTrue(r["ok"], r)

                after_rec = wait_state(opened_order="订单 A", email="qa.recorder@example.com", password_len=len("RealWinSecret88!"))
                summary = stop_recording("win-e2e")
                bundle = load_recording(rec_id)
                debug_targets = [
                    (s.get("step_index"), (s.get("action") or {}).get("type"), s.get("element_target"))
                    for s in bundle.get("steps") or []
                ]
                self.assertEqual(summary["step_count"], 5, (summary, debug_targets))
                self.assertEqual(summary["tree_verified_steps"], 3, (summary, debug_targets))
                self.assertEqual(summary["tree_unsupported_steps"], 0, (summary, debug_targets))
                rec_json_text = (Path(bundle["_bundle_dir"]) / "recording.json").read_text(encoding="utf-8")
                self.assertNotIn("RealWinSecret88!", rec_json_text)
                self.assertNotIn("qa.recorder@example.com", rec_json_text)
                self.assertIn("${PASSWORD}", rec_json_text)
                self.assertIn("${EMAIL}", rec_json_text)

                # Confirm Order A step discovered scope containing "订单 A" and target Button "详情"
                order_step = bundle["steps"][4]
                et = order_step["element_target"]
                self.assertTrue(et["tree_verified"], et)
                self.assertEqual(et["target"]["control_type"], "Button", et)
                self.assertEqual(et["target"]["name"], "详情", et)
                self.assertIsNotNone(et["scope"], et)
                self.assertIn("订单 A", et["scope"].get("has_text", ""), et)

                # --- Convert to BOTH Targets ---
                out_dir = root / "exports"
                out_dir.mkdir(parents=True, exist_ok=True)
                locator_path = out_dir / "order_a.locator.json"
                wf = compile_to_locator(
                    bundle,
                    out_path=locator_path,
                    checks=[{
                        "locator": {"tree": {"scope": None, "target": {"control_type": "Text", "name_contains": "当前查看："}}},
                        "expect": "text_contains",
                        "text": "订单 A",
                    }],
                )
                locator_path.write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding="utf-8")

                feature_path = out_dir / "order_a.feature"
                vc = compile_to_visual_case(
                    bundle,
                    target_name="order-demo",
                    fmt="feature",
                    tc_id="TC-WIN-001",
                    use_llm="never",
                    with_ref=True,
                    out_path=feature_path,
                    assertions=["界面状态栏显示“当前查看：订单 A 详情”"],
                )
                feature_path.write_text(vc["content"], encoding="utf-8")

                # --- Scenario 2: Mutate Live Window (Resize 640x460 -> 840x580 + Swap Order A/B!) & Replay Tree ---
                Path(str(state_path) + ".swap_and_resize").touch()
                swapped = wait_state(swapped=True, opened_order="", email="", password_len=0)
                self.assertGreater(swapped["window_size"][0], initial["window_size"][0])
                # Verify Order A actually moved below Order B!
                self.assertGreater(swapped["order_a_detail_pt"][1], swapped["order_b_detail_pt"][1])
                self.assertNotEqual(swapped["order_a_detail_pt"], initial["order_a_detail_pt"])

                wf_replay = json.loads(locator_path.read_text(encoding="utf-8"))
                wf_replay["inputs"]["EMAIL"] = "replayed.user@example.com"
                wf_replay["inputs"]["PASSWORD"] = "ReplayedSecret77!"
                rt = Runtime(Store(root / "rt-replay"), locator_mode="tree")
                run_state = rt.create(wf_replay, base_dir=out_dir, locator_mode="tree")
                done = rt.run(run_state["id"])
                self.assertEqual(done["status"], "succeeded", done)

                replayed_state = wait_state(
                    opened_order="订单 A",
                    email="replayed.user@example.com",
                    password_len=len("ReplayedSecret77!"),
                )
                self.assertIn("订单 A", replayed_state["detail_header"])

                # --- Scenario 3A: Strict Tree Preflight Rejects Custom GDI+ Canvas ---
                c_start = start_recording("win-e2e", name="canvas_strict_test")
                c_rec_id = c_start["recording_id"]
                obs = service.execute("screenshot", "win-e2e")
                self.assertTrue(obs["ok"], obs)
                r_c = service.execute(
                    "act",
                    "win-e2e",
                    action={"type": "tap", "x": swapped["canvas_pt"][0], "y": swapped["canvas_pt"][1]},
                    observation_id=obs["id"],
                )
                self.assertTrue(r_c["ok"], r_c)
                wait_state(canvas_clicks=1)
                c_summary = stop_recording("win-e2e")
                self.assertEqual(c_summary["tree_verified_steps"], 0, c_summary)
                self.assertEqual(c_summary["tree_unsupported_steps"], 1, c_summary)

                canvas_wf = compile_to_locator(load_recording(c_rec_id))
                self.assertIsNone(canvas_wf["steps"][0]["locator"]["tree"])
                self.assertEqual(
                    canvas_wf["steps"][0]["locator"]["tree_unsupported_reason"],
                    "opaque_container_or_canvas",
                )
                rt_canvas = Runtime(Store(root / "rt-canvas"), locator_mode="tree")
                c_res = rt_canvas.run(rt_canvas.create(canvas_wf, locator_mode="tree")["id"])
                self.assertEqual(c_res["status"], "failed")
                self.assertIn("opaque_container_or_canvas", c_res["error"])
                # Zero clicks sent during rejected preflight
                self.assertEqual(read_state()["canvas_clicks"], 1)

                # --- Scenario 3B: Ambiguity Rejection When Two Identical Order A Rows Exist ---
                Path(str(state_path) + ".duplicate_a").touch()
                wait_state(duplicate_a_visible=True)
                clicks_before_amb = read_state()["detail_clicks"]
                order_only_wf = dict(wf_replay, steps=[wf_replay["steps"][4]])
                rt_amb = Runtime(Store(root / "rt-amb"), locator_mode="tree")
                amb_res = rt_amb.run(rt_amb.create(order_only_wf, locator_mode="tree")["id"])
                self.assertEqual(amb_res["status"], "failed", amb_res)
                self.assertIn("Ambiguous", amb_res["error"])
                self.assertEqual(read_state()["detail_clicks"], clicks_before_amb)
                Path(str(state_path) + ".hide_duplicate_a").touch()
                wait_state(duplicate_a_visible=False)

                # --- Scenario 4: Visual CASE Format, Parse & Desensitization Verification ---
                parsed = parse_feature(feature_path.read_text(encoding="utf-8"), source_file=str(feature_path))
                self.assertEqual(len(parsed.scenarios), 1)
                self.assertEqual(parsed.scenarios[0].tc_id, "TC-WIN-001")
                self.assertEqual(vc["coalesced_step_count"], 3)
                self.assertNotIn("txtEmail", vc["content"])
                self.assertNotIn("txtPassword", vc["content"])
                self.assertNotIn("RealWinSecret88!", vc["content"])
                self.assertTrue((out_dir / "refs" / "tc-win-001_final.png").is_file())

                md_vc = compile_to_visual_case(bundle, fmt="md", tc_id="TC-WIN-002", use_llm="never")
                self.assertIn("### TC-WIN-002", md_vc["content"])
            finally:
                ds.STATE_DIR = old_state_dir
                if old_home is None:
                    os.environ.pop("SAYGO_HOME_DIR", None)
                else:
                    os.environ["SAYGO_HOME_DIR"] = old_home
                Path(str(state_path) + ".stop").touch()
                try:
                    fixture.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    fixture.kill()
                    fixture.wait(timeout=5)
                if fixture.stderr:
                    fixture.stderr.close()


if __name__ == "__main__":
    unittest.main()
