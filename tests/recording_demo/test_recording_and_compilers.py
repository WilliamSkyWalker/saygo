"""Offline unit and contract tests for recording, dual compilers, and v2 locator replay."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from saygo.devices import service
from saygo.platforms import device_session as ds
from saygo.qa.gherkin import parse_feature
from saygo.recording import (
    compile_to_locator,
    compile_to_visual_case,
    list_recordings,
    load_recording,
    recording_status,
    start_recording,
    stop_recording,
)
from saygo.runtime.engine import Runtime
from saygo.runtime.resources import PreconditionError
from saygo.runtime.schema import validate
from saygo.runtime.store import Store


def _png_bytes(width: int, height: int, color: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=color).save(buf, format="PNG")
    return buf.getvalue()


class _FakeWindowsPlatform:
    """In-memory platform double for offline contract tests (not an E2E test)."""

    platform_name = "windows"

    def __init__(self, *, screen_size=(2560, 1600), image_size=(1280, 800)):
        self._screen_size = screen_size
        self._image_size = image_size
        self._color = (220, 235, 245)
        self.actions: list[tuple] = []
        self.fail_next_tap = False
        self.fail_dispatched = True
        self.elements = {
            "email": {
                "bounds": [100, 100, 400, 50],
                "target": {"control_type": "Edit", "automation_id": "txtEmail", "name": "账号"},
                "scope": None,
                "is_password": False,
                "visible_label": "账号",
            },
            "password": {
                "bounds": [100, 200, 400, 50],
                "target": {"control_type": "Edit", "automation_id": "txtPassword", "name": "密码"},
                "scope": None,
                "is_password": True,
                "visible_label": "密码",
            },
            "order_a_detail": {
                "bounds": [600, 400, 180, 60],
                "target": {"control_type": "Button", "name": "详情"},
                "scope": {"control_type": "Pane", "has_text": "订单 A"},
                "is_password": False,
                "visible_label": "详情",
            },
            "order_b_detail": {
                "bounds": [600, 520, 180, 60],
                "target": {"control_type": "Button", "name": "详情"},
                "scope": {"control_type": "Pane", "has_text": "订单 B"},
                "is_password": False,
                "visible_label": "详情",
            },
            "canvas": {
                "bounds": [100, 900, 400, 200],
                "opaque": True,
            },
        }
        self.detail_header = ""
        self.ambiguous_order_a = False
        self.hide_order_a = False

    @property
    def screen_size(self):
        return self._screen_size

    @property
    def scale(self):
        return self._image_size[0] / self._screen_size[0]

    def screenshot_raw(self):
        return _png_bytes(self._image_size[0], self._image_size[1], self._color)

    def observation_metadata(self):
        return {
            "window_id": "1001",
            "process_id": 4242,
            "window_bounds": [10, 10, self._screen_size[0], self._screen_size[1]],
        }

    def expect_window(self, observation):
        return None

    def teardown(self):
        return None

    def inspect_point(self, x: int, y: int) -> dict:
        for key, item in self.elements.items():
            bx, by, bw, bh = item["bounds"]
            if bx <= x <= bx + bw and by <= y <= by + bh:
                if item.get("opaque"):
                    return {
                        "platform": "windows",
                        "tree_verified": False,
                        "fallback_reason": "opaque_container_or_canvas",
                        "is_password": False,
                        "scope": None,
                        "target": {"control_type": "Pane"},
                        "bounds": list(item["bounds"]),
                        "visible_label": "",
                    }
                return {
                    "platform": "windows",
                    "tree_verified": True,
                    "fallback_reason": None,
                    "is_password": bool(item.get("is_password")),
                    "scope": item.get("scope"),
                    "target": item.get("target"),
                    "bounds": list(item["bounds"]),
                    "visible_label": item.get("visible_label", ""),
                }
        return {
            "platform": "windows",
            "tree_verified": False,
            "fallback_reason": "no_uia_element_at_point",
            "is_password": False,
            "scope": None,
            "target": None,
            "bounds": None,
            "visible_label": "",
        }

    def locate_element(self, tree_locator: dict, *, timeout_s: float = 3.0, allow_zero: bool = False) -> dict:
        target = tree_locator.get("target") or {}
        scope = tree_locator.get("scope")
        if target.get("automation_id") == "lblDetailHeader":
            match = {
                "x": 300,
                "y": 750,
                "bounds": [100, 720, 400, 40],
                "control_type": "Text",
                "automation_id": "lblDetailHeader",
                "name": self.detail_header,
                "value": self.detail_header,
                "is_enabled": True,
                "is_password": False,
            }
            if not self.detail_header and allow_zero:
                return {"count": 0, "matches": [], "match": None}
            return {"count": 1, "matches": [match], "match": match}

        matches = []
        for key, item in self.elements.items():
            if item.get("opaque"):
                continue
            if key == "order_a_detail" and self.hide_order_a:
                continue
            t = item["target"]
            if target.get("control_type") and t.get("control_type") != target["control_type"]:
                continue
            if target.get("automation_id") and t.get("automation_id") != target["automation_id"]:
                continue
            if target.get("name") and t.get("name") != target["name"]:
                continue
            if scope:
                sc = item.get("scope") or {}
                if scope.get("has_text") and sc.get("has_text") != scope["has_text"]:
                    continue
            bx, by, bw, bh = item["bounds"]
            row = {
                "x": bx + bw // 2,
                "y": by + bh // 2,
                "bounds": list(item["bounds"]),
                "control_type": t.get("control_type"),
                "automation_id": t.get("automation_id", ""),
                "name": t.get("name", ""),
                "value": "",
                "is_enabled": True,
                "is_password": bool(item.get("is_password")),
            }
            matches.append(row)
            if key == "order_a_detail" and self.ambiguous_order_a:
                matches.append(dict(row, y=row["y"] + 80))

        if allow_zero:
            return {"count": len(matches), "matches": matches, "match": matches[0] if len(matches) == 1 else None}
        if len(matches) == 0:
            err = LookupError(f"Element not found for tree locator: {tree_locator}")
            err.dispatched = False
            raise err
        if len(matches) > 1:
            err = LookupError(f"Ambiguous tree locator matched {len(matches)} elements")
            err.dispatched = False
            raise err
        return {"count": 1, "matches": matches, "match": matches[0]}

    def tap(self, x: int, y: int):
        if self.fail_next_tap:
            self.fail_next_tap = False
            exc = RuntimeError("simulated transport drop")
            exc.dispatched = self.fail_dispatched
            raise exc
        self.actions.append(("tap", x, y))
        self._color = ((self._color[0] + 13) % 250, self._color[1], self._color[2])
        bx, by, bw, bh = self.elements["order_a_detail"]["bounds"]
        if bx <= x <= bx + bw and by <= y <= by + bh:
            self.detail_header = "当前查看：订单 A 详情"

    def input_text(self, text: str):
        self.actions.append(("input", text))

    def press_key(self, key: str):
        self.actions.append(("key", key))

    def execute_action(self, action: dict):
        kind = action["type"]
        if kind == "tap":
            self.tap(action["x"], action["y"])
        elif kind == "input":
            self.input_text(action["text"])
        elif kind == "press_key":
            self.press_key(action["key"])
        else:
            self.actions.append((kind, action))


class _FakeVisualResource:
    def __init__(self, platform: _FakeWindowsPlatform, spec: dict):
        self.platform = platform
        self.spec = spec

    def observe(self):
        from saygo.devices.observations import metadata
        png = self.platform.screenshot_raw()
        meta = metadata(self.platform, png, self.spec.get("session"))
        return png, meta

    def prepare(self, action, observation):
        from saygo.devices.actions import prepare
        return prepare(self.platform, action, observation)

    def execute(self, action):
        from saygo.devices.actions import dispatch
        return dispatch(self.platform, action)

    def locate_tree(self, tree_locator, *, timeout_s=3.0, allow_zero=False):
        try:
            return self.platform.locate_element(tree_locator, timeout_s=timeout_s, allow_zero=allow_zero)
        except Exception as exc:
            err = PreconditionError(str(exc))
            err.dispatched = False
            raise err from exc

    def close(self):
        return None


class _FakeImageLocator:
    enabled = True

    def __init__(self, coords=(250, 1000)):
        self.coords = coords
        self.calls: list[str] = []

    def locate(self, png: bytes, desc: str, screen_size):
        self.calls.append(desc)
        return self.coords


class RecordingAndCompilerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="saygo-rec-test-")
        self.root = Path(self._tmp.name)
        self.old_state_dir = ds.STATE_DIR
        self.old_home = os.environ.get("SAYGO_HOME_DIR")
        os.environ["SAYGO_HOME_DIR"] = str(self.root)
        ds.STATE_DIR = self.root / "device-sessions"
        ds.save_state("win-demo", {"kind": "desktop", "os": "windows", "app": "Example Orders", "background": True})
        self.platform = _FakeWindowsPlatform()

    def tearDown(self):
        ds.STATE_DIR = self.old_state_dir
        if self.old_home is None:
            os.environ.pop("SAYGO_HOME_DIR", None)
        else:
            os.environ["SAYGO_HOME_DIR"] = self.old_home
        self._tmp.cleanup()

    def _exec(self, command: str, **options):
        with mock.patch.object(ds, "attach_desktop", return_value=self.platform):
            return service.execute(command, "win-demo", **options)

    def test_record_redact_scale_and_dual_compile_and_replay(self):
        started = start_recording("win-demo", name="order_a_flow")
        rec_id = started["recording_id"]
        self.assertTrue(recording_status(session="win-demo")["active"])

        # Step 1 & 2: tap email + input email
        obs = self._exec("screenshot")
        r1 = self._exec("act", action={"type": "tap", "x": 300, "y": 125}, observation_id=obs["id"])
        self.assertTrue(r1["ok"])
        obs = self._exec("screenshot")
        r2 = self._exec("act", action={"type": "input", "text": "qa.user@example.com"}, observation_id=obs["id"])
        self.assertTrue(r2["ok"])

        # Step 3 & 4: tap password box (is_password=True) + input raw secret
        obs = self._exec("screenshot")
        r3 = self._exec("act", action={"type": "tap", "x": 300, "y": 225}, observation_id=obs["id"])
        self.assertTrue(r3["ok"])
        obs = self._exec("screenshot")
        r4 = self._exec("act", action={"type": "input", "text": "PlaintextSecret99!"}, observation_id=obs["id"])
        self.assertTrue(r4["ok"])

        # Step 5: tap Order A detail button (scoped)
        obs = self._exec("screenshot")
        r5 = self._exec("act", action={"type": "tap", "x": 690, "y": 430}, observation_id=obs["id"])
        self.assertTrue(r5["ok"])

        summary = stop_recording("win-demo")
        self.assertEqual(summary["step_count"], 5)
        self.assertEqual(summary["tree_verified_steps"], 3)
        self.assertEqual(summary["tree_unsupported_steps"], 0)
        self.assertFalse(recording_status(session="win-demo")["active"])
        self.assertEqual(len(list_recordings()), 1)

        # Verify raw password & email never written to recording.json
        bundle = load_recording(rec_id)
        raw_disk = (Path(bundle["_bundle_dir"]) / "recording.json").read_text(encoding="utf-8")
        self.assertNotIn("PlaintextSecret99!", raw_disk)
        self.assertNotIn("qa.user@example.com", raw_disk)
        self.assertIn("${PASSWORD}", raw_disk)
        self.assertIn("${EMAIL}", raw_disk)

        # Verify high-DPI scaling: screen (2560x1600) -> image (1280x800), x=300 -> ix=150
        step1_vc = bundle["steps"][0]["visual_context"]
        self.assertEqual(step1_vc["image_point"], [150, 62])
        self.assertTrue((Path(bundle["_bundle_dir"]) / step1_vc["marked_image"]).is_file())
        self.assertTrue((Path(bundle["_bundle_dir"]) / step1_vc["target_crop"]).is_file())
        self.assertTrue((Path(bundle["_bundle_dir"]) / step1_vc["after_image"]).is_file())

        # Target 1: compile to locator JSON (v2) with no raw coordinates
        out_loc = self.root / "out" / "order_a.locator.json"
        out_loc.parent.mkdir(parents=True, exist_ok=True)
        wf = compile_to_locator(
            bundle,
            out_path=out_loc,
            checks=[{
                "locator": {"tree": {"scope": None, "target": {"control_type": "Text", "automation_id": "lblDetailHeader"}}},
                "expect": "text_contains",
                "text": "订单 A",
            }],
        )
        validate(wf, allow_v2=True)
        self.assertEqual(wf["version"], 2)
        self.assertEqual(set(wf["inputs"].keys()), {"EMAIL", "PASSWORD"})
        for st in wf["steps"]:
            if st["kind"] == "locate_action":
                for forbidden in ("x", "y", "x_pct", "y_pct"):
                    self.assertNotIn(forbidden, st["action"])

        # Swap Order A and Order B bounds + reset state, then replay in --mode tree!
        self.platform.elements["order_a_detail"]["bounds"] = [600, 520, 180, 60]
        self.platform.elements["order_b_detail"]["bounds"] = [600, 400, 180, 60]
        self.platform.detail_header = ""
        self.platform.actions.clear()

        wf["inputs"]["EMAIL"] = "replay@example.com"
        wf["inputs"]["PASSWORD"] = "ReplaySecret!"
        store = Store(self.root / "runtime")
        rt = Runtime(store, factory=lambda spec: _FakeVisualResource(self.platform, spec), locator_mode="tree")
        state = rt.create(wf, locator_mode="tree")
        done = rt.run(state["id"])
        self.assertEqual(done["status"], "succeeded", done)
        self.assertEqual(self.platform.detail_header, "当前查看：订单 A 详情")
        # Confirm Order A tap hit the NEW moved position (690, 550), NOT old (690, 430)!
        self.assertIn(("tap", 690, 550), self.platform.actions)
        self.assertNotIn(("tap", 690, 430), self.platform.actions)
        self.assertIn(("input", "replay@example.com"), self.platform.actions)
        self.assertIn(("input", "ReplaySecret!"), self.platform.actions)

        # Target 2: compile to visual CASE (.feature & .md)
        out_feat = self.root / "out" / "order_a.feature"
        vc_res = compile_to_visual_case(
            bundle,
            target_name="example-orders",
            fmt="feature",
            tc_id="TC-ORD-001",
            use_llm="never",
            with_ref=True,
            out_path=out_feat,
            assertions=["页面顶部详情栏显示“当前查看：订单 A 详情”"],
        )
        content = vc_res["content"]
        # 5 raw steps -> 3 coalesced steps (email input, password input, order A detail tap)
        self.assertEqual(vc_res["coalesced_step_count"], 3)
        self.assertIn("# language: zh-CN", content)
        self.assertIn("${EMAIL}", content)
        self.assertIn("${PASSWORD}", content)
        self.assertIn("@ref:refs/tc-ord-001_final.png", content)
        self.assertTrue((out_feat.parent / "refs" / "tc-ord-001_final.png").is_file())
        # Must NOT leak internal IDs or raw coordinates into visual case
        self.assertNotIn("txtEmail", content)
        self.assertNotIn("txtPassword", content)
        self.assertNotIn("690", content)
        self.assertNotIn("x_pct", content)
        parsed = parse_feature(content)
        self.assertEqual(len(parsed.scenarios), 1)
        self.assertEqual(parsed.scenarios[0].tc_id, "TC-ORD-001")

        md_res = compile_to_visual_case(bundle, fmt="md", tc_id="TC-ORD-002", use_llm="never")
        self.assertIn("### TC-ORD-002", md_res["content"])

    def test_dirty_actions_filtered_and_needs_review_blocks_conversion(self):
        started = start_recording("win-demo", name="dirty_test")
        rec_id = started["recording_id"]

        # 1. Pre-dispatch rejection (missing observation_id) must NOT enter steps
        bad = self._exec("act", action={"type": "tap", "x": 300, "y": 125})
        self.assertFalse(bad["ok"])
        self.assertEqual(load_recording(rec_id)["steps"], [])

        # 2. Dispatch failure with dispatched=False is discarded
        obs = self._exec("screenshot")
        self.platform.fail_next_tap = True
        self.platform.fail_dispatched = False
        r_fail = self._exec("act", action={"type": "tap", "x": 300, "y": 125}, observation_id=obs["id"])
        self.assertEqual(r_fail["outcome"], "not_dispatched")
        b = load_recording(rec_id)
        self.assertEqual(len(b["steps"]), 0)
        self.assertEqual(b["discarded_count"], 1)

        # 3. Uncertain failure (dispatched=True) quarantines step and blocks convert until resolved
        obs = self._exec("screenshot")
        self.platform.fail_next_tap = True
        self.platform.fail_dispatched = True
        r_unc = self._exec(
            "act",
            action={"type": "tap", "x": 690, "y": 430},
            observation_id=obs["id"],
            request_id="req-uncertain-1",
        )
        self.assertEqual(r_unc["outcome"], "uncertain")
        b = load_recording(rec_id)
        self.assertEqual(len(b["steps"]), 0)
        self.assertIn("req-uncertain-1", b["pending_requests"])

        with self.assertRaisesRegex(ValueError, "unresolved uncertain actions"):
            compile_to_locator(b)
        with self.assertRaisesRegex(ValueError, "unresolved uncertain actions"):
            compile_to_visual_case(b, use_llm="never")

        # 4. Resolve as applied -> step promoted and convertible
        res = self._exec("resolve", request_id="req-uncertain-1", resolution="applied", note="verified visible")
        self.assertTrue(res["resolved"])
        b = load_recording(rec_id)
        self.assertEqual(len(b["pending_requests"]), 0)
        self.assertEqual(len(b["steps"]), 1)
        stop_recording("win-demo")
        wf = compile_to_locator(load_recording(rec_id))
        self.assertEqual(len(wf["steps"]), 1)

    def test_strict_tree_mode_preflight_canvas_and_ambiguity_and_hybrid(self):
        started = start_recording("win-demo", name="canvas_test")
        rec_id = started["recording_id"]

        obs = self._exec("screenshot")
        self.assertTrue(self._exec("act", action={"type": "tap", "x": 690, "y": 430}, observation_id=obs["id"])["ok"])
        obs = self._exec("screenshot")
        self.assertTrue(self._exec("act", action={"type": "tap", "x": 200, "y": 950}, observation_id=obs["id"])["ok"])
        summary = stop_recording("win-demo")
        self.assertEqual(summary["tree_verified_steps"], 1)
        self.assertEqual(summary["tree_unsupported_steps"], 1)

        wf = compile_to_locator(load_recording(rec_id))
        self.assertIsNone(wf["steps"][1]["locator"]["tree"])
        self.assertEqual(wf["steps"][1]["locator"]["tree_unsupported_reason"], "opaque_container_or_canvas")

        # Strict tree mode MUST reject in preflight BEFORE dispatching step 1!
        self.platform.actions.clear()
        store = Store(self.root / "rt-strict")
        rt = Runtime(store, factory=lambda spec: _FakeVisualResource(self.platform, spec), locator_mode="tree")
        st = rt.create(wf, locator_mode="tree")
        res = rt.run(st["id"])
        self.assertEqual(res["status"], "failed")
        self.assertIn("opaque_container_or_canvas", res["error"])
        self.assertEqual(self.platform.actions, [])

        # Hybrid mode uses tree for step 1 and image locator for canvas step 2
        img_loc = _FakeImageLocator(coords=(220, 960))
        rt_hyb = Runtime(
            Store(self.root / "rt-hybrid"),
            factory=lambda spec: _FakeVisualResource(self.platform, spec),
            locator_mode="hybrid",
            image_locator=img_loc,
        )
        st2 = rt_hyb.create(wf, locator_mode="hybrid")
        res2 = rt_hyb.run(st2["id"])
        self.assertEqual(res2["status"], "succeeded", res2)
        self.assertEqual(len(img_loc.calls), 1)
        self.assertIn(("tap", 220, 960), self.platform.actions)

        # Ambiguity and missing target in tree mode must fail without clicking
        wf_tree_only = dict(wf, steps=[wf["steps"][0]])
        self.platform.actions.clear()
        self.platform.ambiguous_order_a = True
        rt_amb = Runtime(Store(self.root / "rt-amb"), factory=lambda spec: _FakeVisualResource(self.platform, spec), locator_mode="tree")
        r_amb = rt_amb.run(rt_amb.create(wf_tree_only, locator_mode="tree")["id"])
        self.assertEqual(r_amb["status"], "failed")
        self.assertIn("Ambiguous", r_amb["error"])
        self.assertEqual(self.platform.actions, [])

        self.platform.ambiguous_order_a = False
        self.platform.hide_order_a = True
        rt_miss = Runtime(Store(self.root / "rt-miss"), factory=lambda spec: _FakeVisualResource(self.platform, spec), locator_mode="tree")
        r_miss = rt_miss.run(rt_miss.create(wf_tree_only, locator_mode="tree")["id"])
        self.assertEqual(r_miss["status"], "failed")
        self.assertIn("not found", r_miss["error"])
        self.assertEqual(self.platform.actions, [])

    def test_cli_record_and_replay_help(self):
        env = dict(os.environ, SAYGO_HOME_DIR=str(self.root))
        for argv in (
            [sys.executable, "-m", "saygo.cli", "record", "--help"],
            [sys.executable, "-m", "saygo.cli", "replay", "--help"],
            [sys.executable, "-m", "saygo.cli", "record", "list"],
        ):
            proc = subprocess.run(argv, capture_output=True, text=True, env=env, check=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_browser_dom_locator_compile_and_visual_case_labels(self):
        from saygo.platforms.browser_dom_locator import normalize_inspect_result, poll_locate

        inspected = normalize_inspect_result({
            "tree_verified": True,
            "fallback_reason": None,
            "is_password": False,
            "scope": {"tag": "tr", "role": "row", "has_text": "订单 A"},
            "target": {"tag": "button", "role": "button", "name": "详情"},
            "bounds": [420, 200, 80, 32],
            "visible_label": "详情",
        })
        self.assertEqual(inspected["platform"], "browser")
        self.assertTrue(inspected["tree_verified"])

        located = poll_locate(
            lambda payload: {"count": 1, "matches": [{"x": 460, "y": 216, "tag": "button", "role": "button", "name": "详情", "value": "详情"}]},
            {"scope": inspected["scope"], "target": inspected["target"]},
            timeout_s=0.1,
        )
        self.assertEqual(located["match"]["x"], 460)

        with self.assertRaisesRegex(LookupError, "Ambiguous"):
            poll_locate(
                lambda payload: {"count": 2, "matches": [{"x": 1, "y": 1}, {"x": 2, "y": 2}]},
                {"scope": None, "target": {"role": "button", "name": "详情"}},
                timeout_s=0.05,
            )

        bundle = {
            "id": "rec_web_001",
            "name": "web_order_detail",
            "platform": "browser",
            "session": "web-ext",
            "target_meta": {"browser_backend": "extension", "page_id": "epoch:1"},
            "_bundle_dir": str(self.root),
            "pending_requests": {},
            "steps": [
                {
                    "seq": 1,
                    "action": {"type": "tap", "x_pct": 80.0, "y_pct": 35.0},
                    "element_target": inspected,
                    "visual_context": {},
                }
            ],
        }
        wf = compile_to_locator(bundle)
        validate(wf, allow_v2=True)
        self.assertEqual(wf["resources"]["main"]["kind"], "browser")
        self.assertEqual(wf["resources"]["main"]["backend"], "extension")
        self.assertEqual(wf["steps"][0]["locator"]["tree"]["scope"]["has_text"], "订单 A")

        vc = compile_to_visual_case(bundle, target_name="web-orders", fmt="feature", tc_id="TC-WEB-099", use_llm="never")
        self.assertIn("@browser", vc["content"])
        self.assertIn("“订单 A”所在区域的“详情”按钮", vc["content"])
        parsed = parse_feature(vc["content"])
        self.assertEqual(len(parsed.scenarios), 1)


if __name__ == "__main__":
    unittest.main()
