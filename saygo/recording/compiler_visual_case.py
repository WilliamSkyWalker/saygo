"""Compile a unified RecordingBundle into a Saygo visual BDD case (.feature / .md)."""

from __future__ import annotations

import base64
import json
import re
import shutil
from pathlib import Path

from saygo.config import load_config
from saygo.logger import get_logger
from saygo.qa.gherkin import parse_feature
from .compiler_locator import build_visual_description

log = get_logger("recording.compiler_visual_case")

_FORBIDDEN_LEAK_RE = re.compile(
    r"(?:x_pct|y_pct|AutomationId|resource-id|xpath|//\*|WindowsForms\d+|\(\s*\d{2,4}\s*,\s*\d{2,4}\s*\))",
    re.I,
)


def _coalesce_steps(raw_steps: list[dict]) -> list[dict]:
    """Fold low-level atomic events into higher-level semantic user intents."""
    folded: list[dict] = []
    i = 0
    n = len(raw_steps)
    while i < n:
        cur = raw_steps[i]
        act = cur.get("action") or {}
        kind = act.get("type")

        # Pattern 1: tap(input) + [ctrl+a / backspace / delete] + 1..N input(text) + [enter]
        if kind == "tap":
            j = i + 1
            texts: list[str] = []
            sensitive = False
            submitted_enter = False
            last_step = cur
            while j < n:
                nxt = raw_steps[j]
                nact = nxt.get("action") or {}
                nkind = nact.get("type")
                if nkind == "press_key" and str(nact.get("key") or "").lower() in {
                    "ctrl+a",
                    "backspace",
                    "delete",
                }:
                    if str(nact.get("key") or "").lower() == "ctrl+a":
                        texts.clear()
                    last_step = nxt
                    j += 1
                    continue
                if nkind == "input":
                    texts.append(str(nact.get("text") or ""))
                    if nact.get("sensitive"):
                        sensitive = True
                    last_step = nxt
                    j += 1
                    continue
                if nkind == "press_key" and str(nact.get("key") or "").lower() in {"enter", "return"} and texts:
                    submitted_enter = True
                    last_step = nxt
                    j += 1
                    break
                break

            if texts:
                combined_text = "".join(texts)
                if sensitive and "${PASSWORD}" in combined_text:
                    combined_text = "${PASSWORD}"
                folded.append({
                    "kind": "focus_and_input",
                    "target_step": cur,
                    "final_step": last_step,
                    "text": combined_text,
                    "sensitive": sensitive or bool((cur.get("element_target") or {}).get("is_password")),
                    "submitted_enter": submitted_enter,
                })
                i = j
                continue

        # Pattern 2: consecutive scroll steps in the same direction (optionally followed by tap)
        if kind in {"scroll_up", "scroll_down", "scroll_at"}:
            direction = "up" if (kind == "scroll_up" or (kind == "scroll_at" and float(act.get("amount") or 0) > 0)) else "down"
            j = i + 1
            scroll_count = 1
            last_step = cur
            while j < n:
                nxt = raw_steps[j]
                nact = nxt.get("action") or {}
                nkind = nact.get("type")
                if nkind in {"scroll_up", "scroll_down", "scroll_at"}:
                    ndir = "up" if (nkind == "scroll_up" or (nkind == "scroll_at" and float(nact.get("amount") or 0) > 0)) else "down"
                    if ndir == direction:
                        scroll_count += 1
                        last_step = nxt
                        j += 1
                        continue
                break
            if j < n and (raw_steps[j].get("action") or {}).get("type") == "tap":
                tap_step = raw_steps[j]
                folded.append({
                    "kind": "scroll_and_tap",
                    "direction": direction,
                    "scroll_count": scroll_count,
                    "target_step": tap_step,
                    "final_step": tap_step,
                })
                i = j + 1
                continue
            folded.append({
                "kind": "scroll",
                "direction": direction,
                "scroll_count": scroll_count,
                "target_step": cur,
                "final_step": last_step,
            })
            i = j
            continue

        # Pattern 3: drop redundant no-op hover with zero visual change
        if kind == "hover":
            change = ((cur.get("visual_context") or {}).get("visual_change") or {}).get("change_fraction", 1.0)
            if change < 0.002:
                i += 1
                continue

        folded.append({
            "kind": "atomic",
            "target_step": cur,
            "final_step": cur,
        })
        i += 1
    return folded


def _deterministic_when_lines(folded: list[dict]) -> list[str]:
    lines: list[str] = []
    for item in folded:
        kind = item["kind"]
        target_step = item["target_step"]
        act = target_step.get("action") or {}
        if kind == "focus_and_input":
            desc = build_visual_description(target_step)
            text = item["text"]
            suffix = "并按下回车键提交" if item.get("submitted_enter") else ""
            lines.append(f'当 用户在{desc}中输入 "{text}"{suffix}')
        elif kind == "scroll_and_tap":
            dir_zh = "向上" if item["direction"] == "up" else "向下"
            desc = build_visual_description(target_step)
            lines.append(f"当 用户{dir_zh}滚动界面找到并点击{desc}")
        elif kind == "scroll":
            dir_zh = "向上" if item["direction"] == "up" else "向下"
            lines.append(f"当 用户{dir_zh}滚动当前界面")
        else:
            atype = act.get("type")
            if atype == "tap":
                lines.append(f"当 用户点击{build_visual_description(target_step)}")
            elif atype == "double_click":
                lines.append(f"当 用户双击{build_visual_description(target_step)}")
            elif atype == "right_click":
                lines.append(f"当 用户右键点击{build_visual_description(target_step)}")
            elif atype == "long_press":
                lines.append(f"当 用户长按{build_visual_description(target_step)}")
            elif atype == "hover":
                lines.append(f"当 用户将鼠标悬停在{build_visual_description(target_step)}上")
            elif atype == "input":
                lines.append(f'当 用户在当前聚焦输入框中输入 "{act.get("text", "")}"')
            elif atype == "press_key":
                lines.append(f'当 用户按下 "{act.get("key", "")}" 键')
            elif atype == "hotkey":
                keys = "+".join(act.get("keys") or [])
                lines.append(f'当 用户按下快捷键 "{keys}"')
            elif atype == "open_url":
                lines.append(f'当 用户打开网页 "{act.get("url", "")}"')
            elif atype == "open_app":
                lines.append(f'当 用户打开应用 "{act.get("target", "")}"')
            elif atype == "swipe":
                lines.append("当 用户在界面上执行拖拽滑动操作")
            else:
                lines.append(f"当 用户执行操作 {atype}")
    return lines


def _deterministic_then_lines(folded: list[dict], explicit_assertions: list[str] | None = None) -> list[str]:
    if explicit_assertions:
        out: list[str] = []
        for idx, text in enumerate(explicit_assertions):
            cleaned = text.strip()
            if not cleaned:
                continue
            prefix = "那么 " if idx == 0 else "而且 "
            if cleaned.startswith(("那么 ", "而且 ", "并且 ", "Then ", "And ")):
                out.append(cleaned)
            else:
                out.append(prefix + cleaned)
        if out:
            return out

    assertions: list[str] = []
    for item in folded:
        if item["kind"] == "focus_and_input":
            if item.get("sensitive"):
                assertions.append("密码输入框中显示已输入掩码内容")
            else:
                desc = build_visual_description(item["target_step"])
                assertions.append(f"{desc}中显示已输入的内容")
    last = folded[-1]
    last_target = last["target_step"]
    et = last_target.get("element_target") or {}
    scope_text = ((et.get("scope") or {}).get("has_text") or "").strip()
    visible_name = ((et.get("target") or {}).get("name") or et.get("visible_label") or "").strip()
    vc = (last["final_step"].get("visual_context") or {})
    changed = float((vc.get("visual_change") or {}).get("change_fraction") or 0.0)
    if scope_text and visible_name:
        assertions.append(f"界面清晰展示与“{scope_text}”对应的结果内容")
    elif changed >= 0.005:
        assertions.append("界面内容已按操作预期更新并可见")
    elif not assertions:
        assertions.append("界面保持正常显示且操作结果可见")

    # Deduplicate while preserving order
    unique = list(dict.fromkeys(assertions))
    return [
        (f"那么 {line}" if idx == 0 else f"而且 {line}")
        for idx, line in enumerate(unique)
    ]


def _maybe_refine_with_vlm(
    bundle: dict,
    folded: list[dict],
    fallback_when: list[str],
    fallback_then: list[str],
    use_llm: str,
) -> tuple[str, str, list[str], list[str], list[str]] | None:
    """Optionally refine steps & visual assertions with the configured VLM."""
    if use_llm == "never":
        return None
    cfg = load_config()
    llm_cfg = cfg.get("llm") or {}
    api_key = (llm_cfg.get("api_key") or "").strip()
    if not api_key:
        if use_llm == "always":
            raise RuntimeError("LLM_API_KEY is not configured; cannot run visual case synthesis with --llm always")
        return None

    try:
        from openai import OpenAI
    except ImportError:
        if use_llm == "always":
            raise
        return None

    bundle_dir = Path(bundle.get("_bundle_dir") or ".")
    images: list[tuple[str, bytes]] = []
    for idx, item in enumerate(folded[:6], start=1):
        vc_before = (item["target_step"].get("visual_context") or {})
        vc_after = (item["final_step"].get("visual_context") or {})
        for label, rel in (
            (f"step_{idx}_marked", vc_before.get("marked_image") or vc_before.get("before_image")),
            (f"step_{idx}_after", vc_after.get("after_image")),
        ):
            if rel and (bundle_dir / rel).is_file():
                images.append((label, (bundle_dir / rel).read_bytes()))

    system = (
        "你是 Saygo 视觉 QA 用例编写专家。请根据操作步骤草稿与截图，整理出高质量中文 Gherkin 用例。\n"
        "严格规则：\n"
        "1. 只能描述人眼在屏幕上可见的外观、方位与业务文字，禁止出现任何像素/百分比坐标、AutomationId、resource-id、CSS 或 XPath。\n"
        "2. 保留 ${EMAIL}、${PASSWORD} 等占位符，禁止编造真实账号或密码。\n"
        "3. Then 断言必须逐条纯视觉可验证，禁止编造后台落库、埋点上报等不可视断言。\n"
        "4. 只返回 JSON：{\"feature_name\": \"...\", \"scenario_name\": \"...\", "
        "\"background\": [\"假如 ...\"], \"when\": [\"当 ...\"], \"then\": [\"那么 ...\", \"而且 ...\"]}"
    )
    user_content: list[dict] = [
        {
            "type": "text",
            "text": json.dumps(
                {
                    "recording_name": bundle.get("name"),
                    "platform": bundle.get("platform"),
                    "draft_when": fallback_when,
                    "draft_then": fallback_then,
                },
                ensure_ascii=False,
            ),
        }
    ]
    for label, png in images:
        user_content.append({"type": "text", "text": f"[{label}]"})
        user_content.append({
            "type": "image_url",
            "image_url": {
                "url": "data:image/png;base64," + base64.standard_b64encode(png).decode("ascii"),
                "detail": "low",
            },
        })

    try:
        client = OpenAI(
            api_key=api_key,
            base_url=llm_cfg.get("base_url") or None,
            default_headers=llm_cfg.get("extra_headers") or None,
            timeout=30,
        )
        resp = client.chat.completions.create(
            model=llm_cfg.get("planner_model") or llm_cfg.get("model"),
            max_tokens=1500,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user_content},
            ],
        )
        raw = (resp.choices[0].message.content or "").strip()
        s, e = raw.find("{"), raw.rfind("}")
        if s == -1 or e <= s:
            return None
        parsed = json.loads(raw[s : e + 1])
        when_list = [str(x).strip() for x in (parsed.get("when") or []) if str(x).strip()]
        then_list = [str(x).strip() for x in (parsed.get("then") or []) if str(x).strip()]
        bg_list = [str(x).strip() for x in (parsed.get("background") or []) if str(x).strip()]
        if not when_list or not then_list:
            return None
        joined = "\n".join(bg_list + when_list + then_list)
        if _FORBIDDEN_LEAK_RE.search(joined):
            log.warning("VLM visual case output leaked coordinates or internal IDs; falling back to deterministic compiler")
            return None
        return (
            str(parsed.get("feature_name") or bundle.get("name") or "录制业务流程").strip(),
            str(parsed.get("scenario_name") or bundle.get("name") or "执行录制操作并核验界面结果").strip(),
            bg_list,
            when_list,
            then_list,
        )
    except Exception as exc:
        log.warning("VLM visual case synthesis failed, using deterministic fallback: %s", exc)
        if use_llm == "always":
            raise
        return None


def _ensure_step_prefix(line: str, default_prefix: str) -> str:
    stripped = line.strip()
    valid = (
        "Given ", "When ", "Then ", "And ", "But ",
        "假如 ", "当 ", "那么 ", "而且 ", "并且 ", "但是 ", "前提 ", "如果 ", "同时 ",
    )
    if any(stripped.startswith(p) for p in valid):
        return stripped
    return f"{default_prefix}{stripped}"


def compile_to_visual_case(
    bundle: dict,
    *,
    target_name: str = "recorded-app",
    fmt: str = "feature",
    tc_id: str = "TC-REC-001",
    priority: str = "P1",
    use_llm: str = "auto",
    with_ref: bool = False,
    out_path: Path | str | None = None,
    assertions: list[str] | None = None,
) -> dict:
    """Compile a RecordingBundle into a Saygo Gherkin .feature or TDD .md visual case."""
    if fmt not in {"feature", "md"}:
        raise ValueError("fmt must be 'feature' or 'md'")
    if use_llm not in {"auto", "always", "never"}:
        raise ValueError("use_llm must be 'auto', 'always', or 'never'")

    pending = bundle.get("pending_requests") or {}
    if pending:
        raise ValueError(
            "Recording has unresolved uncertain actions; resolve them before converting: "
            + ", ".join(sorted(pending.keys()))
        )
    raw_steps = bundle.get("steps") or []
    if not raw_steps:
        raise ValueError("Recording contains no committed steps to convert")

    folded = _coalesce_steps(raw_steps)
    platform = bundle.get("platform") or "windows"
    reset_default = "none" if platform in {"windows", "mac", "desktop"} else "relaunch"
    meta = bundle.get("target_meta") or {}
    app_label = meta.get("app") or target_name

    fallback_when = _deterministic_when_lines(folded)
    fallback_then = _deterministic_then_lines(folded, explicit_assertions=assertions)
    fallback_bg = [f"假如 目标应用“{app_label}”已打开并处于初始可见界面"]

    refined = _maybe_refine_with_vlm(bundle, folded, fallback_when, fallback_then, use_llm)
    if refined is not None:
        feature_name, scenario_name, bg_lines, when_lines, then_lines = refined
        synthesis_mode = "vlm"
    else:
        feature_name = str(bundle.get("name") or "录制业务流程").strip()
        scenario_name = f"执行“{feature_name}”并核验界面结果"
        bg_lines = fallback_bg
        when_lines = fallback_when
        then_lines = fallback_then
        synthesis_mode = "deterministic"

    bg_lines = [_ensure_step_prefix(line, "假如 ") for line in (bg_lines or fallback_bg)]
    when_lines = [
        _ensure_step_prefix(line, "当 " if idx == 0 else "而且 ")
        for idx, line in enumerate(when_lines)
    ]
    then_lines = [
        _ensure_step_prefix(line, "那么 " if idx == 0 else "而且 ")
        for idx, line in enumerate(then_lines)
    ]

    ref_tag = None
    ref_file_written = None
    if with_ref:
        bundle_dir = Path(bundle.get("_bundle_dir") or ".")
        final_after = (folded[-1]["final_step"].get("visual_context") or {}).get("after_image")
        if final_after and (bundle_dir / final_after).is_file():
            if out_path is not None:
                out_dir = Path(out_path).resolve().parent
                refs_dir = out_dir / "refs"
                refs_dir.mkdir(parents=True, exist_ok=True)
                ref_name = f"{tc_id.lower()}_final.png"
                shutil.copy2(bundle_dir / final_after, refs_dir / ref_name)
                ref_tag = f"refs/{ref_name}"
                ref_file_written = str(refs_dir / ref_name)
            else:
                ref_tag = str((bundle_dir / final_after).resolve())

    if fmt == "feature":
        tags = [f"@{priority}", "@auto", f"@{platform}", f"@{tc_id}"]
        if ref_tag:
            tags.append(f"@ref:{ref_tag}")
        out_lines = [
            "# language: zh-CN",
            f"# saygo-target: {target_name}",
            f"# saygo-platform: {platform}",
            f"# saygo-reset-default: {reset_default}",
            f"功能: {feature_name}",
            "",
            "  背景:",
        ]
        for line in bg_lines:
            out_lines.append(f"    {line}")
        out_lines.append("")
        out_lines.append("  " + " ".join(tags))
        out_lines.append(f"  场景: {scenario_name}")
        for line in when_lines:
            out_lines.append(f"    {line}")
        for line in then_lines:
            out_lines.append(f"    {line}")
        content = "\n".join(out_lines) + "\n"

        # Self-validate with Saygo's Gherkin parser so malformed cases are impossible.
        parsed = parse_feature(content, source_file=str(out_path or "<generated>.feature"))
        if len(parsed.scenarios) != 1 or not parsed.scenarios[0].steps:
            raise RuntimeError("Generated .feature failed Gherkin parser self-validation")
    else:
        out_lines = [
            f"### {tc_id}  {scenario_name}",
            f"- **Priority**: {priority}",
            "- **Automation**: auto",
            f"- **Platform**: {platform}",
            f"- **Reset before**: {reset_default}",
            f"- **Feature**: {feature_name}",
            "- **Background**:",
        ]
        for line in bg_lines:
            out_lines.append(f"  {line}")
        if ref_tag:
            out_lines.append(f"- **Ref**: {ref_tag}")
        out_lines.append("- **Steps**:")
        for line in when_lines:
            out_lines.append(f"  {line}")
        for line in then_lines:
            out_lines.append(f"  {line}")
        content = "\n".join(out_lines) + "\n"

    return {
        "format": fmt,
        "tc_id": tc_id,
        "platform": platform,
        "synthesis_mode": synthesis_mode,
        "coalesced_step_count": len(folded),
        "raw_step_count": len(raw_steps),
        "ref_path": ref_file_written or ref_tag,
        "content": content,
    }
