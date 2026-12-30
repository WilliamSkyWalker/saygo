"""Unified recording bundle storage and dispatch-boundary capture hooks."""

from __future__ import annotations

import copy
import io
import json
import os
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path

from PIL import Image, ImageDraw

from saygo.devices import observations
from saygo.logger import get_logger
from saygo.platforms import device_session as ds
from .sanitizer import Sanitizer

log = get_logger("recording.bundle")

COORDINATE_ACTIONS = frozenset({
    "tap",
    "double_click",
    "right_click",
    "hover",
    "long_press",
    "scroll_at",
    "open_link_background",
})

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def recordings_root() -> Path:
    """Return the recordings root directory under SAYGO_HOME_DIR."""
    return ds.STATE_DIR.parent / "recordings"


def _active_dir() -> Path:
    return recordings_root() / "active"


def _session_key(session: str | None) -> str:
    return ds._key(session)


def _active_path(session: str | None) -> Path:
    return _active_dir() / f"{_session_key(session)}.json"


def _recording_dir(recording_id: str) -> Path:
    return recordings_root() / recording_id


def _recording_file(recording_id: str) -> Path:
    return _recording_dir(recording_id) / "recording.json"


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".rec-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _sanitize_slug(name: str | None) -> str:
    raw = (name or "").strip()
    cleaned = _SAFE_NAME_RE.sub("_", raw).strip("_.-")
    return cleaned[:48] if cleaned else "recording"


def active_recording_id(session: str | None) -> str | None:
    """Return the active recording_id for a session, or None."""
    data = _read_json(_active_path(session))
    if not isinstance(data, dict):
        return None
    rec_id = data.get("recording_id")
    if isinstance(rec_id, str) and _recording_file(rec_id).is_file():
        return rec_id
    return None


def _bundle_summary(bundle: dict) -> dict:
    steps = bundle.get("steps") or []
    coord_steps = [s for s in steps if (s.get("action") or {}).get("type") in COORDINATE_ACTIONS]
    tree_verified = sum(
        1 for s in coord_steps if (s.get("element_target") or {}).get("tree_verified") is True
    )
    tree_unsupported = len(coord_steps) - tree_verified
    pending = bundle.get("pending_requests") or {}
    return {
        "recording_id": bundle["id"],
        "name": bundle.get("name"),
        "status": bundle.get("status"),
        "session": bundle.get("session"),
        "platform": bundle.get("platform"),
        "step_count": len(steps),
        "coordinate_step_count": len(coord_steps),
        "tree_verified_steps": tree_verified,
        "tree_unsupported_steps": tree_unsupported,
        "discarded_count": int(bundle.get("discarded_count") or 0),
        "pending_review_count": len(pending),
        "pending_request_ids": sorted(pending.keys()),
        "bundle_dir": str(_recording_dir(bundle["id"])),
        "created_at": bundle.get("created_at"),
        "stopped_at": bundle.get("stopped_at"),
    }


def start_recording(session: str, name: str | None = None) -> dict:
    """Start recording dispatched actions for a connected session."""
    key = _session_key(session)
    state = ds.load_state(key)
    if not state or state.get("disconnected"):
        raise RuntimeError(f"Session '{key}' is missing or disconnected; connect it before recording")
    existing = active_recording_id(key)
    if existing:
        raise RuntimeError(
            f"Session '{key}' already has an active recording ({existing}); stop it first"
        )

    slug = _sanitize_slug(name)
    ts = time.strftime("%Y%m%d_%H%M%S", time.localtime())
    rec_id = f"rec_{ts}_{uuid.uuid4().hex[:6]}"
    kind = state.get("os") or state.get("kind") or "unknown"
    platform = "browser" if state.get("kind") == "browser" else kind

    target_meta = {
        k: state[k]
        for k in (
            "os",
            "kind",
            "app",
            "process_name",
            "process_id",
            "background",
            "browser_backend",
            "page_id",
            "device_id",
            "desktop_scope",
        )
        if k in state
    }

    bundle = {
        "version": 1,
        "id": rec_id,
        "name": name or slug,
        "status": "recording",
        "session": key,
        "platform": platform,
        "target_meta": target_meta,
        "created_at": time.time(),
        "stopped_at": None,
        "next_seq": 1,
        "focus_is_password": False,
        "steps": [],
        "in_flight": {},
        "pending_requests": {},
        "discarded_count": 0,
    }
    rec_dir = _recording_dir(rec_id)
    (rec_dir / "artifacts").mkdir(parents=True, exist_ok=True)
    _atomic_write_json(_recording_file(rec_id), bundle)
    _atomic_write_json(
        _active_path(key),
        {"recording_id": rec_id, "session": key, "started_at": bundle["created_at"]},
    )
    return _bundle_summary(bundle)


def stop_recording(session: str) -> dict:
    """Stop the active recording on a session and return its summary."""
    key = _session_key(session)
    rec_id = active_recording_id(key)
    if not rec_id:
        raise RuntimeError(f"No active recording for session '{key}'")
    bundle = load_recording(rec_id)
    bundle["status"] = "stopped"
    bundle["stopped_at"] = time.time()
    bundle.pop("in_flight", None)
    bundle["in_flight"] = {}
    _atomic_write_json(_recording_file(rec_id), bundle)
    _active_path(key).unlink(missing_ok=True)
    return _bundle_summary(bundle)


def load_recording(ref: str | Path) -> dict:
    """Load a recording bundle by ID, bundle directory, or recording.json path."""
    path = Path(ref)
    if path.is_file():
        data = _read_json(path)
        if not isinstance(data, dict):
            raise ValueError(f"Invalid recording file: {path}")
        data["_bundle_dir"] = str(path.parent.resolve())
        return data
    if path.is_dir() and (path / "recording.json").is_file():
        data = _read_json(path / "recording.json")
        if not isinstance(data, dict):
            raise ValueError(f"Invalid recording directory: {path}")
        data["_bundle_dir"] = str(path.resolve())
        return data
    rec_file = _recording_file(str(ref))
    data = _read_json(rec_file)
    if not isinstance(data, dict):
        raise FileNotFoundError(f"Recording not found: {ref}")
    data["_bundle_dir"] = str(rec_file.parent.resolve())
    return data


def save_recording(bundle: dict) -> None:
    """Persist a recording bundle atomically."""
    rec_dir = Path(bundle.get("_bundle_dir") or _recording_dir(bundle["id"]))
    payload = {k: v for k, v in bundle.items() if k != "_bundle_dir"}
    _atomic_write_json(rec_dir / "recording.json", payload)


def recording_status(session: str | None = None, recording_id: str | None = None) -> dict:
    """Return status summary for a recording or session."""
    if recording_id:
        return _bundle_summary(load_recording(recording_id))
    if session:
        rec_id = active_recording_id(session)
        if not rec_id:
            return {"session": _session_key(session), "active": False, "recording_id": None}
        summary = _bundle_summary(load_recording(rec_id))
        summary["active"] = True
        return summary
    active = []
    if _active_dir().is_dir():
        for entry in sorted(_active_dir().glob("*.json")):
            data = _read_json(entry)
            if isinstance(data, dict) and data.get("recording_id"):
                try:
                    summary = _bundle_summary(load_recording(data["recording_id"]))
                    summary["active"] = True
                    active.append(summary)
                except FileNotFoundError:
                    continue
    return {"active_recordings": active}


def list_recordings() -> list[dict]:
    """List all saved recordings sorted newest first."""
    root = recordings_root()
    if not root.is_dir():
        return []
    rows = []
    for entry in sorted(root.iterdir(), reverse=True):
        if not entry.is_dir() or entry.name == "active":
            continue
        data = _read_json(entry / "recording.json")
        if isinstance(data, dict) and data.get("id"):
            rows.append(_bundle_summary(data))
    rows.sort(key=lambda r: float(r.get("created_at") or 0), reverse=True)
    return rows


def _obs_png_bytes(obs: dict | None) -> bytes | None:
    if not isinstance(obs, dict):
        return None
    for key in ("source_path", "path"):
        p = obs.get(key)
        if p and Path(p).is_file():
            try:
                return Path(p).read_bytes()
            except OSError:
                continue
    return None


def _save_before_artifacts(
    rec_dir: Path,
    seq: int,
    before_png: bytes | None,
    screen_size: tuple[int, int] | None,
    point: tuple[int, int] | None,
) -> dict:
    artifacts_dir = rec_dir / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    meta: dict = {}
    if not before_png:
        return meta

    before_rel = f"artifacts/step_{seq:03d}_before.png"
    (rec_dir / before_rel).write_bytes(before_png)
    meta["before_image"] = before_rel

    if point is not None and screen_size and screen_size[0] > 0 and screen_size[1] > 0:
        sw, sh = screen_size
        with Image.open(io.BytesIO(before_png)) as raw_im:
            im = raw_im.convert("RGB")
            iw, ih = im.size
            ix = max(0, min(iw - 1, int(round(point[0] * iw / sw))))
            iy = max(0, min(ih - 1, int(round(point[1] * ih / sh))))
            meta["image_point"] = [ix, iy]
            meta["image_size"] = [iw, ih]

            marked = im.copy()
            draw = ImageDraw.Draw(marked)
            r = max(10, min(22, int(round(min(iw, ih) * 0.025))))
            draw.ellipse((ix - r, iy - r, ix + r, iy + r), outline=(230, 30, 30), width=3)
            draw.line((ix - r - 6, iy, ix + r + 6, iy), fill=(230, 30, 30), width=2)
            draw.line((ix, iy - r - 6, ix, iy + r + 6), fill=(230, 30, 30), width=2)
            marked_rel = f"artifacts/step_{seq:03d}_marked.png"
            marked.save(rec_dir / marked_rel, format="PNG")
            meta["marked_image"] = marked_rel

            half_w, half_h = 80, 50
            left = max(0, ix - half_w)
            top = max(0, iy - half_h)
            right = min(iw, ix + half_w)
            bottom = min(ih, iy + half_h)
            if right > left and bottom > top:
                crop_im = im.crop((left, top, right, bottom))
                crop_rel = f"artifacts/step_{seq:03d}_crop.png"
                crop_im.save(rec_dir / crop_rel, format="PNG")
                meta["target_crop"] = crop_rel
                meta["crop_rect"] = [left, top, right, bottom]
    return meta


def capture_before_dispatch(
    session: str | None,
    platform,
    prepared_action: dict,
    before_obs: dict | None,
    *,
    operation_id: str,
    request_id: str | None = None,
    semantic_hint: str | None = None,
) -> dict | None:
    """Inspect target element & capture pre-dispatch artifacts for an active recording."""
    rec_id = active_recording_id(session)
    if not rec_id:
        return None
    bundle = load_recording(rec_id)
    if bundle.get("status") != "recording":
        return None

    rec_dir = Path(bundle["_bundle_dir"])
    seq = int(bundle.get("next_seq") or (len(bundle.get("steps") or []) + 1))
    bundle["next_seq"] = seq + 1

    action_type = str(prepared_action.get("type") or "")
    screen_size = None
    if before_obs and isinstance(before_obs.get("screen_size"), (list, tuple)) and len(before_obs["screen_size"]) == 2:
        screen_size = (int(before_obs["screen_size"][0]), int(before_obs["screen_size"][1]))
    elif platform is not None:
        try:
            sw, sh = platform.screen_size
            screen_size = (int(sw), int(sh))
        except Exception:
            screen_size = None

    if screen_size and not bundle["target_meta"].get("initial_screen_size"):
        bundle["target_meta"]["initial_screen_size"] = list(screen_size)

    point: tuple[int, int] | None = None
    if action_type in COORDINATE_ACTIONS and "x" in prepared_action and "y" in prepared_action:
        point = (int(prepared_action["x"]), int(prepared_action["y"]))

    element_target: dict | None = None
    if point is not None:
        inspector = getattr(platform, "inspect_point", None)
        if callable(inspector):
            try:
                element_target = inspector(point[0], point[1])
            except Exception as exc:
                log.warning("inspect_point failed during recording: %s", exc)
                element_target = {
                    "platform": bundle.get("platform"),
                    "tree_verified": False,
                    "fallback_reason": f"inspect_error: {type(exc).__name__}: {exc}",
                    "is_password": False,
                    "scope": None,
                    "target": None,
                }
        else:
            element_target = {
                "platform": bundle.get("platform"),
                "tree_verified": False,
                "fallback_reason": "platform_inspector_unavailable",
                "is_password": False,
                "scope": None,
                "target": None,
            }
        # Track password focus for subsequent input actions.
        if action_type in {"tap", "double_click", "right_click", "long_press"}:
            bundle["focus_is_password"] = bool((element_target or {}).get("is_password"))

    sanitizer = Sanitizer()
    is_pwd_input = action_type == "input" and bool(bundle.get("focus_is_password"))
    sanitized_action = sanitizer.sanitize_action(prepared_action, is_password=is_pwd_input)
    sanitized_action.pop("visual_validation", None)

    if point is not None and screen_size and screen_size[0] > 0 and screen_size[1] > 0:
        sanitized_action["x_pct"] = round(point[0] * 100.0 / screen_size[0], 2)
        sanitized_action["y_pct"] = round(point[1] * 100.0 / screen_size[1], 2)
    elif action_type == "swipe" and screen_size and screen_size[0] > 0 and screen_size[1] > 0:
        for k, dim in (("x1", screen_size[0]), ("y1", screen_size[1]), ("x2", screen_size[0]), ("y2", screen_size[1])):
            if k in sanitized_action:
                sanitized_action[f"{k}_pct"] = round(float(sanitized_action[k]) * 100.0 / dim, 2)

    before_png = _obs_png_bytes(before_obs)
    visual_context = _save_before_artifacts(rec_dir, seq, before_png, screen_size, point)
    if screen_size:
        visual_context["screen_size"] = list(screen_size)
    if isinstance(before_obs, dict):
        page_meta = {
            k: before_obs[k]
            for k in ("url", "title", "page_id", "window_id", "process_id", "window_bounds")
            if k in before_obs
        }
        if page_meta:
            visual_context["page_meta"] = page_meta

    candidate = {
        "seq": seq,
        "operation_id": operation_id,
        "request_id": request_id or operation_id,
        "at": time.time(),
        "resource": "main",
        "session": bundle["session"],
        "platform": bundle["platform"],
        "action": sanitized_action,
        "semantic_hint": (semantic_hint or "").strip() or None,
        "element_target": element_target,
        "visual_context": visual_context,
    }
    bundle.setdefault("in_flight", {})[operation_id] = candidate
    save_recording(bundle)
    return candidate


def finalize_after_dispatch(
    session: str | None,
    operation_id: str,
    *,
    dispatched: bool,
    uncertain: bool,
    after_obs: dict | None = None,
    request_id: str | None = None,
    error: str | None = None,
) -> None:
    """Commit, quarantine (needs_review), or discard an in-flight recorded step."""
    rec_id = active_recording_id(session)
    if not rec_id:
        return
    bundle = load_recording(rec_id)
    in_flight = bundle.setdefault("in_flight", {})
    candidate = in_flight.pop(operation_id, None)
    if candidate is None:
        return

    rec_dir = Path(bundle["_bundle_dir"])
    if not dispatched:
        bundle["discarded_count"] = int(bundle.get("discarded_count") or 0) + 1
        _cleanup_step_artifacts(rec_dir, candidate.get("visual_context") or {})
        save_recording(bundle)
        return

    after_png = _obs_png_bytes(after_obs)
    if after_png:
        after_rel = f"artifacts/step_{candidate['seq']:03d}_after.png"
        (rec_dir / after_rel).write_bytes(after_png)
        candidate.setdefault("visual_context", {})["after_image"] = after_rel
        before_rel = candidate["visual_context"].get("before_image")
        if before_rel and (rec_dir / before_rel).is_file():
            try:
                before_bytes = (rec_dir / before_rel).read_bytes()
                candidate["visual_context"]["visual_change"] = observations.describe_change(
                    before_bytes, after_png
                )
            except Exception:
                pass
    if isinstance(after_obs, dict):
        after_meta = {
            k: after_obs[k]
            for k in ("url", "title", "page_id", "window_id", "process_id", "window_bounds")
            if k in after_obs
        }
        if after_meta:
            candidate.setdefault("visual_context", {})["after_page_meta"] = after_meta

    if uncertain:
        key = request_id or candidate.get("request_id") or operation_id
        candidate["status"] = "needs_review"
        candidate["error"] = error
        bundle.setdefault("pending_requests", {})[key] = candidate
        save_recording(bundle)
        return

    candidate["status"] = "committed"
    candidate["step_index"] = len(bundle.setdefault("steps", [])) + 1
    bundle["steps"].append(candidate)
    save_recording(bundle)


def _cleanup_step_artifacts(rec_dir: Path, visual_context: dict) -> None:
    for key in ("before_image", "marked_image", "target_crop", "after_image"):
        rel = visual_context.get(key)
        if rel:
            (rec_dir / rel).unlink(missing_ok=True)


def resolve_recorded_action(
    session: str | None,
    request_key: str,
    *,
    applied: bool,
    note: str | None = None,
) -> bool:
    """Promote or discard a quarantined needs_review step once reconciled."""
    candidates: list[str] = []
    active = active_recording_id(session)
    if active:
        candidates.append(active)
    key = _session_key(session)
    for row in list_recordings():
        if row.get("session") == key and row["recording_id"] not in candidates:
            candidates.append(row["recording_id"])

    for rec_id in candidates:
        bundle = load_recording(rec_id)
        pending = bundle.setdefault("pending_requests", {})
        match_key = None
        if request_key in pending:
            match_key = request_key
        else:
            for k, item in pending.items():
                if item.get("operation_id") == request_key or item.get("request_id") == request_key:
                    match_key = k
                    break
        if match_key is None:
            continue
        item = pending.pop(match_key)
        rec_dir = Path(bundle["_bundle_dir"])
        if applied:
            item["status"] = "committed"
            item["resolved_note"] = note
            item["step_index"] = len(bundle.setdefault("steps", [])) + 1
            bundle["steps"].append(item)
        else:
            bundle["discarded_count"] = int(bundle.get("discarded_count") or 0) + 1
            _cleanup_step_artifacts(rec_dir, item.get("visual_context") or {})
        save_recording(bundle)
        return True
    return False


def create_from_task(task_id: str, name: str | None = None) -> dict:
    """Create a RecordingBundle retrospectively from an InteractiveRuntime task."""
    from saygo.runtime.interactive import InteractiveRuntime, default_store

    runtime = InteractiveRuntime(default_store())
    state = runtime.store.get(task_id)
    if state.get("mode") != "interactive":
        raise ValueError(f"Task '{task_id}' is not an interactive task")
    if state.get("status") == "needs_review" or state.get("pending"):
        raise ValueError(f"Task '{task_id}' has unresolved uncertain input; resolve it first")

    events = runtime.store.events(task_id)
    resources = state.get("workflow", {}).get("resources", {})
    first_res_name = next(iter(resources))
    first_spec = resources[first_res_name]

    ts = time.strftime("%Y%m%d_%H%M%S", time.localtime())
    rec_id = f"rec_{ts}_{uuid.uuid4().hex[:6]}"
    rec_dir = _recording_dir(rec_id)
    (rec_dir / "artifacts").mkdir(parents=True, exist_ok=True)

    annotations: dict[str, str] = {}
    after_by_step: dict[str, dict] = {}
    for ev in events:
        if ev["kind"] == "agent_annotation" and ev["data"].get("step"):
            annotations[ev["data"]["step"]] = ev["data"].get("note") or ""
        elif ev["kind"] == "action_evidence" and ev["data"].get("step") and not ev["data"].get("uncertain"):
            after_by_step[ev["data"]["step"]] = ev["data"].get("after") or {}

    sanitizer = Sanitizer()
    steps = []
    seq = 0
    for ev in events:
        if ev["kind"] != "action_dispatching":
            continue
        data = ev["data"]
        step_id = data.get("step")
        if step_id not in state.get("outputs", {}):
            continue
        seq += 1
        action = sanitizer.sanitize_action(copy.deepcopy(data.get("action") or {}))
        before = data.get("before") or {}
        after = after_by_step.get(step_id) or {}
        screen_size = None
        if isinstance(before.get("screen_size"), (list, tuple)) and len(before["screen_size"]) == 2:
            screen_size = (int(before["screen_size"][0]), int(before["screen_size"][1]))
        point = None
        if action.get("type") in COORDINATE_ACTIONS and "x" in action and "y" in action:
            point = (int(action["x"]), int(action["y"]))
            if screen_size and screen_size[0] > 0 and screen_size[1] > 0:
                action["x_pct"] = round(point[0] * 100.0 / screen_size[0], 2)
                action["y_pct"] = round(point[1] * 100.0 / screen_size[1], 2)

        before_png = _obs_png_bytes(before)
        visual_context = _save_before_artifacts(rec_dir, seq, before_png, screen_size, point)
        if screen_size:
            visual_context["screen_size"] = list(screen_size)
        after_png = _obs_png_bytes(after)
        if after_png:
            after_rel = f"artifacts/step_{seq:03d}_after.png"
            (rec_dir / after_rel).write_bytes(after_png)
            visual_context["after_image"] = after_rel

        element_target = None
        if point is not None:
            element_target = {
                "platform": first_spec.get("kind"),
                "tree_verified": False,
                "fallback_reason": "offline_task_export",
                "is_password": False,
                "scope": None,
                "target": None,
            }
        steps.append({
            "seq": seq,
            "step_index": len(steps) + 1,
            "operation_id": data.get("id") or step_id,
            "request_id": step_id,
            "at": ev.get("at"),
            "resource": data.get("resource") or first_res_name,
            "session": resources.get(data.get("resource") or first_res_name, first_spec).get("session"),
            "platform": resources.get(data.get("resource") or first_res_name, first_spec).get("kind"),
            "action": action,
            "semantic_hint": annotations.get(step_id) or None,
            "element_target": element_target,
            "visual_context": visual_context,
            "status": "committed",
        })

    bundle = {
        "version": 1,
        "id": rec_id,
        "name": name or _sanitize_slug(state.get("desktop_goal") or task_id),
        "status": "stopped",
        "session": first_spec.get("session") or first_res_name,
        "platform": first_spec.get("kind") or "unknown",
        "target_meta": {"from_task_id": task_id, "resources": resources},
        "created_at": state.get("created_at") or time.time(),
        "stopped_at": time.time(),
        "next_seq": seq + 1,
        "focus_is_password": False,
        "steps": steps,
        "in_flight": {},
        "pending_requests": {},
        "discarded_count": 0,
    }
    _atomic_write_json(_recording_file(rec_id), bundle)
    return _bundle_summary(bundle)
