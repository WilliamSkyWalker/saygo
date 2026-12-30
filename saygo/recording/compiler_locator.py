"""Compile a unified RecordingBundle into a Saygo v2 element-locator workflow JSON."""

from __future__ import annotations

import copy
import re
import shutil
from pathlib import Path

from .bundle import COORDINATE_ACTIONS

_PLACEHOLDER_RE = re.compile(r"\$\{([A-Z0-9_]+)\}")
_COORD_FIELDS = ("x", "y", "x_pct", "y_pct", "x1", "y1", "x2", "y2", "x1_pct", "y1_pct", "x2_pct", "y2_pct", "coordinate_space")

_ROLE_LABELS = {
    "Button": "按钮",
    "Edit": "输入框",
    "Document": "编辑区域",
    "CheckBox": "复选框",
    "RadioButton": "单选框",
    "ComboBox": "下拉框",
    "ListItem": "列表项",
    "DataItem": "数据行",
    "MenuItem": "菜单项",
    "TabItem": "标签页",
    "Hyperlink": "链接",
    "Text": "文本",
    "SplitButton": "组合按钮",
    "TreeItem": "树节点",
    "Pane": "自绘面板",
    "Custom": "自定义控件",
    # Web ARIA roles and HTML tags
    "button": "按钮",
    "textbox": "输入框",
    "input": "输入框",
    "textarea": "输入框",
    "link": "链接",
    "a": "链接",
    "checkbox": "复选框",
    "radio": "单选框",
    "switch": "开关",
    "combobox": "下拉框",
    "select": "下拉框",
    "heading": "标题",
    "tab": "标签页",
    "menuitem": "菜单项",
    "listitem": "列表项",
    "row": "行",
    "canvas": "自绘画布",
}


def spatial_zone_zh(x_pct: float | None, y_pct: float | None) -> str:
    """Map percentage coordinates to a coarse 3x3 Chinese layout region."""
    if x_pct is None or y_pct is None:
        return "页面内"
    col = 0 if x_pct < 33.3 else (2 if x_pct > 66.7 else 1)
    row = 0 if y_pct < 33.3 else (2 if y_pct > 66.7 else 1)
    grid = (
        ("窗口左上区域", "窗口顶部区域", "窗口右上区域"),
        ("窗口左侧区域", "窗口中部区域", "窗口右侧区域"),
        ("窗口左下区域", "窗口底部区域", "窗口右下区域"),
    )
    return grid[row][col]


def build_visual_description(step: dict) -> str:
    """Build a coordinate-free, ID-free human-visible element description."""
    hint = (step.get("semantic_hint") or "").strip()
    action = step.get("action") or {}
    et = step.get("element_target") or {}
    scope = et.get("scope") or {}
    target = et.get("target") or {}

    zone = spatial_zone_zh(action.get("x_pct"), action.get("y_pct"))
    ct = target.get("control_type") or target.get("role") or target.get("tag") or ""
    role_zh = "密码输入框" if et.get("is_password") else _ROLE_LABELS.get(ct, "控件")
    visible_name = (
        target.get("name")
        or target.get("labeled_by")
        or et.get("visible_label")
        or ""
    ).strip()
    scope_text = (scope.get("has_text") or "").strip()

    if scope_text and visible_name:
        return f"“{scope_text}”所在区域的“{visible_name}”{role_zh}"
    if visible_name:
        return f"{zone}的“{visible_name}”{role_zh}"
    if hint and not re.search(r"\b\d+\s*,\s*\d+\b", hint):
        return hint
    if scope_text:
        return f"“{scope_text}”所在区域的{role_zh}"
    return f"{zone}的{role_zh}"


def _resource_spec_from_bundle(bundle: dict) -> dict:
    platform = bundle.get("platform") or "windows"
    meta = bundle.get("target_meta") or {}
    session = bundle.get("session")
    if platform in {"mac", "windows"}:
        spec: dict = {"kind": platform}
        if session:
            spec["session"] = session
        elif meta.get("app"):
            spec["app"] = meta["app"]
        return spec
    if platform == "browser":
        spec = {
            "kind": "browser",
            "session": session or "default",
            "backend": meta.get("browser_backend") or "extension",
        }
        if meta.get("page_id"):
            spec["page_id"] = meta["page_id"]
        return spec
    if platform in {"android", "ios"}:
        return {"kind": platform, "session": session or "default"}
    return {"kind": "windows", "session": session or "default"}


def _collect_placeholders(value, out: set[str]) -> None:
    if isinstance(value, str):
        for match in _PLACEHOLDER_RE.finditer(value):
            out.add(match.group(1))
    elif isinstance(value, dict):
        for v in value.values():
            _collect_placeholders(v, out)
    elif isinstance(value, list):
        for v in value:
            _collect_placeholders(v, out)


def compile_to_locator(
    bundle: dict,
    *,
    out_path: Path | str | None = None,
    checks: list[dict] | None = None,
) -> dict:
    """Compile a RecordingBundle into a Saygo v2 element-locator JSON workflow."""
    pending = bundle.get("pending_requests") or {}
    if pending:
        raise ValueError(
            "Recording has unresolved uncertain actions; resolve them before converting: "
            + ", ".join(sorted(pending.keys()))
        )
    steps_raw = bundle.get("steps") or []
    if not steps_raw:
        raise ValueError("Recording contains no committed steps to convert")

    bundle_dir = Path(bundle.get("_bundle_dir") or ".")
    out_dir = Path(out_path).resolve().parent if out_path else None
    refs_dir = (out_dir / "refs") if out_dir else None

    placeholders: set[str] = set()
    compiled_steps: list[dict] = []

    for idx, step in enumerate(steps_raw, start=1):
        raw_action = copy.deepcopy(step.get("action") or {})
        kind = str(raw_action.get("type") or "")
        if not kind:
            continue

        clean_action = {k: v for k, v in raw_action.items() if k not in _COORD_FIELDS and k not in ("placeholders", "sensitive")}
        _collect_placeholders(clean_action, placeholders)

        step_id = f"step_{idx:03d}_{kind}"
        et = step.get("element_target") or {}
        vc = step.get("visual_context") or {}

        crop_ref = None
        crop_rel = vc.get("target_crop")
        if crop_rel and (bundle_dir / crop_rel).is_file():
            if refs_dir is not None:
                refs_dir.mkdir(parents=True, exist_ok=True)
                dest_name = f"{bundle['id']}_step_{idx:03d}_crop.png"
                shutil.copy2(bundle_dir / crop_rel, refs_dir / dest_name)
                crop_ref = f"refs/{dest_name}"
            else:
                crop_ref = str((bundle_dir / crop_rel).resolve())

        if kind in COORDINATE_ACTIONS:
            tree_locator = None
            unsupported_reason = et.get("fallback_reason")
            if et.get("tree_verified") and isinstance(et.get("target"), dict):
                tree_locator = {
                    "scope": copy.deepcopy(et.get("scope")),
                    "target": copy.deepcopy(et.get("target")),
                }
                unsupported_reason = None
            elif not unsupported_reason:
                unsupported_reason = "missing_tree_locator"

            locator = {
                "tree": tree_locator,
                "tree_unsupported_reason": unsupported_reason,
                "image": {
                    "description": build_visual_description(step),
                    **({"crop_ref": crop_ref} if crop_ref else {}),
                },
            }
            compiled_steps.append({
                "id": step_id,
                "kind": "locate_action",
                "resource": "main",
                "locator": locator,
                "action": clean_action,
            })
        elif kind == "swipe":
            # Freehand drag is explicitly marked unsupported in strict tree mode.
            compiled_steps.append({
                "id": step_id,
                "kind": "locate_action",
                "resource": "main",
                "locator": {
                    "tree": None,
                    "tree_unsupported_reason": "freehand_swipe_requires_visual_mode",
                    "image": {"description": build_visual_description(step)},
                },
                "action": clean_action,
            })
        else:
            compiled_steps.append({
                "id": step_id,
                "kind": "locate_action",
                "resource": "main",
                "locator": None,
                "action": clean_action,
            })

    for c_idx, check in enumerate(checks or [], start=1):
        check_step = copy.deepcopy(check)
        check_step.setdefault("id", f"check_{c_idx:03d}")
        check_step["kind"] = "element_check"
        check_step.setdefault("resource", "main")
        compiled_steps.append(check_step)

    workflow = {
        "version": 2,
        "meta": {
            "source_recording_id": bundle.get("id"),
            "name": bundle.get("name"),
            "platform": bundle.get("platform"),
        },
        "inputs": {name: f"${{{name}}}" for name in sorted(placeholders)},
        "resources": {"main": _resource_spec_from_bundle(bundle)},
        "steps": compiled_steps,
    }
    return workflow
