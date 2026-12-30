"""CLI commands for action recording and dual compilation (locator / visual case)."""

from __future__ import annotations

import json
from pathlib import Path

from saygo.recording import (
    compile_to_locator,
    compile_to_visual_case,
    create_from_task,
    list_recordings,
    load_recording,
    recording_status,
    start_recording,
    stop_recording,
)


def register(subparsers) -> None:
    parser = subparsers.add_parser(
        "record",
        help="Record Saygo dispatched actions and convert to element-locator or visual BDD cases",
    )
    sub = parser.add_subparsers(dest="record_command", required=True)

    p_start = sub.add_parser("start", help="Start recording dispatched actions on a connected session")
    p_start.add_argument("--session", "--serial", dest="session", required=True)
    p_start.add_argument("--name", default=None, help="Human-readable recording name")

    p_stop = sub.add_parser("stop", help="Stop active recording on a session")
    p_stop.add_argument("--session", "--serial", dest="session", required=True)

    p_status = sub.add_parser("status", help="Show active recording status or summary of a recording ID")
    p_status.add_argument("--session", "--serial", dest="session", default=None)
    p_status.add_argument("--id", dest="recording_id", default=None)

    sub.add_parser("list", help="List saved recordings")

    p_task = sub.add_parser("from-task", help="Export an existing interactive task as a recording bundle")
    p_task.add_argument("task_id")
    p_task.add_argument("--name", default=None)

    p_conv = sub.add_parser("convert", help="Convert a recording bundle into locator JSON and/or visual BDD case")
    p_conv.add_argument("recording", help="Recording ID, directory, or recording.json path")
    p_conv.add_argument("--to", choices=["locator", "visual-case", "both"], required=True)
    p_conv.add_argument("--out", default=None, help="Output file path (or directory when --to both)")
    p_conv.add_argument("--target", default="recorded-app", help="Target name for visual case header")
    p_conv.add_argument("--format", dest="fmt", choices=["feature", "md"], default="feature",
                        help="Visual case output format (default: feature)")
    p_conv.add_argument("--tc-id", default="TC-REC-001", help="Case ID tag for visual case")
    p_conv.add_argument("--priority", choices=["P0", "P1", "P2"], default="P1")
    p_conv.add_argument("--llm", choices=["auto", "always", "never"], default="auto",
                        help="Use configured VLM to refine visual case text (default: auto)")
    p_conv.add_argument("--with-ref", action="store_true",
                        help="Copy final screenshot to refs/ and attach @ref tag")
    p_conv.add_argument("--assertion", action="append", default=[],
                        help="Explicit visual Then assertion(s) for visual-case output (repeatable)")
    p_conv.add_argument("--check-text", action="append", default=[],
                        help="Append element_check(text_contains) using 'CONTROL_TYPE:AUTOMATION_ID=TEXT' or 'NAME=TEXT'")

    parser.set_defaults(handler=dispatch)


def _parse_check_spec(raw: str) -> dict:
    if "=" not in raw:
        raise ValueError(f"Invalid --check-text '{raw}'; expected 'CONTROL_TYPE:AUTOMATION_ID=TEXT' or 'NAME=TEXT'")
    lhs, expected_text = raw.split("=", 1)
    lhs = lhs.strip()
    expected_text = expected_text.strip()
    if not expected_text:
        raise ValueError(f"Empty expected text in --check-text '{raw}'")
    target: dict = {}
    if ":" in lhs:
        ct, aid = lhs.split(":", 1)
        if ct.strip():
            target["control_type"] = ct.strip()
        if aid.strip():
            target["automation_id"] = aid.strip()
    elif lhs:
        target["name"] = lhs
    if not target:
        raise ValueError(f"Invalid locator selector in --check-text '{raw}'")
    return {
        "locator": {"tree": {"scope": None, "target": target}},
        "expect": "text_contains",
        "text": expected_text,
    }


def dispatch(args) -> None:
    cmd = args.record_command
    try:
        if cmd == "start":
            result = start_recording(args.session, name=args.name)
        elif cmd == "stop":
            result = stop_recording(args.session)
        elif cmd == "status":
            result = recording_status(session=args.session, recording_id=args.recording_id)
        elif cmd == "list":
            result = {"recordings": list_recordings()}
        elif cmd == "from-task":
            result = create_from_task(args.task_id, name=args.name)
        elif cmd == "convert":
            bundle = load_recording(args.recording)
            rec_id = bundle["id"]
            slug = str(bundle.get("name") or rec_id).replace(" ", "_")
            outputs: dict = {"recording_id": rec_id, "outputs": {}}

            if args.to in {"locator", "both"}:
                if args.to == "locator" and args.out:
                    loc_path = Path(args.out).expanduser().resolve()
                elif args.to == "both" and args.out:
                    loc_path = Path(args.out).expanduser().resolve() / f"{slug}.locator.json"
                else:
                    loc_path = Path(bundle["_bundle_dir"]) / f"{slug}.locator.json"
                loc_path.parent.mkdir(parents=True, exist_ok=True)
                checks = [_parse_check_spec(item) for item in (args.check_text or [])]
                workflow = compile_to_locator(bundle, out_path=loc_path, checks=checks)
                loc_path.write_text(json.dumps(workflow, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                outputs["outputs"]["locator"] = {
                    "path": str(loc_path),
                    "step_count": len(workflow["steps"]),
                    "inputs": list((workflow.get("inputs") or {}).keys()),
                }

            if args.to in {"visual-case", "both"}:
                ext = ".feature" if args.fmt == "feature" else ".md"
                if args.to == "visual-case" and args.out:
                    case_path = Path(args.out).expanduser().resolve()
                elif args.to == "both" and args.out:
                    case_path = Path(args.out).expanduser().resolve() / f"{slug}{ext}"
                else:
                    case_path = Path(bundle["_bundle_dir"]) / f"{slug}{ext}"
                case_path.parent.mkdir(parents=True, exist_ok=True)
                compiled = compile_to_visual_case(
                    bundle,
                    target_name=args.target,
                    fmt=args.fmt,
                    tc_id=args.tc_id,
                    priority=args.priority,
                    use_llm=args.llm,
                    with_ref=args.with_ref,
                    out_path=case_path,
                    assertions=args.assertion or None,
                )
                case_path.write_text(compiled["content"], encoding="utf-8")
                outputs["outputs"]["visual_case"] = {
                    "path": str(case_path),
                    "format": compiled["format"],
                    "synthesis_mode": compiled["synthesis_mode"],
                    "coalesced_step_count": compiled["coalesced_step_count"],
                    "ref_path": compiled["ref_path"],
                }
            result = outputs
        else:
            raise ValueError(f"Unknown record command: {cmd}")
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, RuntimeError, FileNotFoundError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        raise SystemExit(2) from exc
