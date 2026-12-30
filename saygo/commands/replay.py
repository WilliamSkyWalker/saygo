"""CLI command to replay a v2 element-locator workflow in tree, image, or hybrid mode."""

from __future__ import annotations

import json
import os
from pathlib import Path

from saygo.runtime.engine import Runtime
from saygo.runtime.store import Store


def register(subparsers) -> None:
    parser = subparsers.add_parser(
        "replay",
        help="Replay a compiled v2 element-locator JSON workflow",
    )
    parser.add_argument("file", help="Path to .locator.json workflow file")
    parser.add_argument(
        "--mode",
        choices=["tree", "image", "hybrid"],
        default="tree",
        help="Element location mode (default: tree)",
    )
    parser.add_argument(
        "--session",
        action="append",
        default=[],
        help="Override resource session binding, e.g. main=win-new or win-new",
    )
    parser.add_argument(
        "--input",
        action="append",
        default=[],
        help="Override workflow input placeholder, e.g. EMAIL=user@example.com",
    )
    parser.add_argument(
        "--state-dir",
        default=os.environ.get("SAYGO_RUNTIME_DIR", ".saygo_runs/runtime"),
        help="Runtime state directory",
    )
    parser.set_defaults(handler=dispatch)


def _apply_overrides(workflow: dict, sessions: list[str], inputs: list[str]) -> dict:
    resources = workflow.get("resources") or {}
    for item in sessions:
        if "=" in item:
            res_name, sess_name = item.split("=", 1)
            res_name, sess_name = res_name.strip(), sess_name.strip()
        else:
            if len(resources) != 1:
                raise ValueError(f"Ambiguous --session '{item}'; use RESOURCE=SESSION")
            res_name = next(iter(resources))
            sess_name = item.strip()
        if res_name not in resources:
            raise ValueError(f"Unknown workflow resource '{res_name}'")
        resources[res_name]["session"] = sess_name

    wf_inputs = workflow.setdefault("inputs", {})
    for item in inputs:
        if "=" not in item:
            raise ValueError(f"Invalid --input '{item}'; expected KEY=VALUE")
        key, val = item.split("=", 1)
        wf_inputs[key.strip()] = val
    return workflow


def dispatch(args) -> None:
    try:
        path = Path(args.file).expanduser().resolve()
        workflow = json.loads(path.read_text(encoding="utf-8"))
        workflow = _apply_overrides(workflow, args.session or [], args.input or [])
        store = Store(args.state_dir)
        runtime = Runtime(store, locator_mode=args.mode)
        state = runtime.create(workflow, base_dir=path.parent, locator_mode=args.mode)
        print(json.dumps({"created_run_id": state["id"], "mode": args.mode}, ensure_ascii=False), flush=True)
        state = runtime.run(state["id"])
        print(json.dumps(state, ensure_ascii=False, indent=2))
        if state["status"] in {"failed", "needs_review"}:
            raise SystemExit(1)
    except (ValueError, OSError, RuntimeError, FileNotFoundError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        raise SystemExit(2) from exc
