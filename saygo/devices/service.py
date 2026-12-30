"""Shared CLI/MCP operation service. Never caches a controller across calls."""
import time
from pathlib import Path
from argparse import Namespace

INPUT_COMMANDS = {'act', 'tap', 'swipe', 'input', 'key', 'open', 'scroll',
                  'navigate', 'launch', 'type-send'}
MUTATING_COMMANDS = INPUT_COMMANDS | {'start', 'stop', 'new-page', 'select-page', 'close-page'}

REQUEST_DEFAULTS = dict(out=None, foreground=False, wait_s=0, backend=None, os="android",
                        prepare_only=False, replace=False, send_x=None, send_y=None,
                        force_stop=False, duration_ms=300, crop=None, observation_id=None,
                        coordinate_space="screen", observe_after=False, timeout=5,
                        mode="stable", window_id=None)


def _request(command, session=None, **options):
    defaults = REQUEST_DEFAULTS.copy()
    defaults.update(options)
    result = _execute(Namespace(device_command=command, serial=session, **defaults))
    if result is None:
        return {"ok": False, "error": f"Unsupported command: {command}", "error_type": "ValueError"}
    result.setdefault("ok", True)
    result.setdefault("session", session or "default")
    if result["ok"] and command in {"tap", "swipe", "input", "key", "open", "scroll", "navigate", "launch", "type-send", "new-page", "select-page", "close-page"}:
        result.update(dispatched=True, business_success=None, requires_observation=True)
    return result


def _execute(args):
    """Execute against the persisted binding and release the temporary controller."""
    from saygo.platforms import device_session as ds

    cmd = args.device_command
    serial = getattr(args, "serial", None)

    def _shot(plat, out_path, wait_result=None):
        from .observations import capture
        if wait_result is not None:
            from .observations import capture_after_wait
            return capture_after_wait(plat, wait_result, serial, out_path, crop=args.crop)
        return capture(plat, serial, out_path, crop=args.crop)

    plat = None
    submission_attempted = False
    dispatched = False
    after_observation = None
    action_error = None
    recorded_op_id = None
    rec_op_id = getattr(args, "_operation_id", None) or f"op_{int(time.time() * 1000)}"
    rec_req_id = getattr(args, "_request_id", None)
    supported = {"start", "stop", "pages", "select-page", "close-page", "new-page", "open", "scroll",
                 "navigate", "screenshot", "focus", "tap", "swipe", "input", "type-send", "key", "launch",
                 "capabilities", "diagnose", "wait", "act"}
    try:
        import math
        if not math.isfinite(args.wait_s) or not 0 <= args.wait_s <= 60:
            raise ValueError("wait_s must be finite and in [0,60]")
        if not math.isfinite(args.timeout) or not 0 < args.timeout <= 60:
            raise ValueError("timeout must be finite and in (0,60]")
        if cmd not in supported:
            raise ValueError(f"Unsupported command: {cmd}")
        state = ds.load_state(serial)
        if state and state.get("handoff"):
            raise RuntimeError("Session waiting_for_human; resume before operating")
        if cmd == "start":
            os_name = getattr(args, "os", "android")
            if state and (state.get("os") or state.get("kind")) != os_name:
                raise ValueError("Session belongs to another platform; choose another session")
            plat = ds.start(serial, os_name, browser_backend=getattr(args, "backend", None))
            sw, sh = plat.screen_size
            return ({"ok": True, "serial": serial or "default",
                  "os": getattr(plat, "_os", os_name),
                  "session_id": getattr(getattr(plat, "_driver", None), "session_id", None),
                  "page_id": getattr(plat, "page_id", None), "screen_size": [sw, sh]})
        if cmd == "stop":
            ds.stop(serial)
            return ({"ok": True, "stopped": serial or "default"})

        state = ds.load_state(serial)
        if state and state.get("handoff"):
            raise RuntimeError("Session waiting_for_human; resume before operating")
        if cmd in ("pages", "select-page", "close-page", "new-page"):
            state = ds.load_state(serial) or {}
            backend = state.get("browser_backend", "selenium")
            if backend == "selenium":
                raise ValueError("Page management requires Playwright or extension")
            plat = ds.attach_browser(serial, backend=backend, manage_pages=True)
            if cmd != "pages":
                before = _page_evidence(plat, serial, args.record, "before")
                _record(args.record, "dispatching", {"before": before})
            if cmd == "new-page":
                dispatched = True
                page_id = plat.new_page(args.url)
                return ({"created_page_id": page_id, "selected_page_id": plat.page_id, "pages": plat.list_pages()})
            if cmd == "select-page":
                dispatched = True
                plat.select_page(args.page_id)
                state = ds.load_state(serial)
                state["browser_backend"] = backend
                ds.save_state(serial, state)
            elif cmd == "close-page":
                dispatched = True
                plat.close_page(args.page_id)
            return ({"pages": plat.list_pages(), "selected_page_id": plat.page_id})

        # A saved browser must reconnect as-is; never replace it after a selection error.
        state = ds.load_state(serial)
        if state and state.get("disconnected"):
            raise RuntimeError("Session disconnected; use device connect to reconnect")
        if state and state.get("handoff"):
            raise RuntimeError("Session waiting_for_human; resume before operating")
        foreground = getattr(args, "foreground", False)
        if args.window_id is not None and (not state or state.get('os') != 'windows'):
            raise ValueError('--window-id requires a connected Windows desktop session')
        if foreground and (not state or state.get("kind") != "desktop" or state.get("os") != "windows"):
            raise ValueError("--foreground requires a connected Windows desktop session")
        if cmd == "type-send" and not args.prepare_only and (args.send_x is None or args.send_y is None):
            raise ValueError("type-send requires --send-x and --send-y unless --prepare-only is set")
        if state and state.get("kind") == "desktop":
            extra = {"window_id": args.window_id} if args.window_id is not None else {}
            plat = ds.attach_desktop(state, serial=serial, foreground=foreground, **extra)
        elif state and state.get("kind") == "browser":
            plat = ds.attach_browser(serial)
        else:
            plat = ds.attach(serial)
            if plat is None:
                raise RuntimeError("Session missing or expired; explicitly connect/start it before operating")

        from . import observations, actions
        if cmd == "diagnose":
            from .diagnostics import collect
            return collect(plat)
        if cmd == "capabilities":
            return actions.capabilities(plat)
        if cmd == "wait":
            result = observations.wait(plat, args.mode, args.timeout, session=serial)
            result["observation"] = _shot(plat, args.out, wait_result=result)
            return result
        observation = None
        if cmd in INPUT_COMMANDS:
            if not args.observation_id:
                raise ValueError('Input requires observation_id; observe the selected target first')
            observation = observations.load(args.observation_id, serial)
            from .requests import validate_observation
            from saygo.runtime.locking import session_keys
            validate_observation(observation, session_keys(serial))
        if cmd == "act":
            prepared = actions.prepare(plat, args.action, observation)
            before = _shot(plat, None)
            if not observation and before.get("window_id") is not None and callable(getattr(type(plat), "expect_window", None)):
                plat.expect_window(before)
            _record(args.record, "dispatching", {"action": prepared, "before": before})
            from saygo.recording import capture_before_dispatch
            if capture_before_dispatch(serial, plat, prepared, before, operation_id=rec_op_id,
                                       request_id=rec_req_id, semantic_hint=prepared.get("target")) is not None:
                recorded_op_id = rec_op_id
            dispatched = True
            result = actions.dispatch(plat, prepared)
            _record(args.record, "dispatched", result)
            if args.observe_after:
                result["wait"] = observations.wait(plat, "stable", args.timeout, session=serial)
                after_observation = _shot(plat, args.out, wait_result=result["wait"])
                result["observation"] = after_observation
            return result
        if cmd not in {"screenshot", "focus"}:
            action = _legacy_action(cmd, args, plat)
            prepared = actions.prepare(plat, action, observation)
            before = _shot(plat, None)
            if before.get("window_id") is not None and callable(getattr(type(plat), "expect_window", None)):
                plat.expect_window(before)
            _record(args.record, "dispatching", {"before": before, "action": prepared})
            if cmd != "type-send":
                from saygo.recording import capture_before_dispatch
                if capture_before_dispatch(serial, plat, prepared, before, operation_id=rec_op_id,
                                           request_id=rec_req_id, semantic_hint=prepared.get("target")) is not None:
                    recorded_op_id = rec_op_id

        if cmd == "open":
            dispatched = True
            actions.dispatch(plat, prepared)
            return ({"ok": True, "target": args.target})
        elif cmd == "scroll":
            dispatched = True
            actions.dispatch(plat, prepared)
            return ({"ok": True, "direction": args.direction})
        elif cmd == "navigate":
            dispatched = True
            actions.dispatch(plat, prepared)
            time.sleep(max(0.0, args.wait_s))
            return (_shot(plat, args.out))
        elif cmd in ("screenshot", "focus"):
            return (_shot(plat, args.out))
        elif cmd == "tap":
            dispatched = True
            plat.tap(prepared['x'], prepared['y'])
            result = {"ok": True, "tapped": [args.x, args.y]}
            if args.out or args.observe_after:
                waited = observations.wait(plat, "stable", args.timeout, session=serial)
                after_observation = _shot(plat, args.out, wait_result=waited)
                result.update(after_observation)
                result["requires_observation"] = True
            return (result)
        elif cmd == "swipe":
            if not 1 <= args.duration_ms <= 30000:
                raise ValueError("duration_ms must be in [1,30000]")
            if callable(getattr(type(plat), "_w3c_swipe", None)):
                dispatched = True
                plat._w3c_swipe(*(prepared[k] for k in ('x1', 'y1', 'x2', 'y2')), duration_ms=args.duration_ms)
            elif args.duration_ms != 300:
                raise ValueError("Custom swipe duration is unsupported by this backend")
            else:
                dispatched = True
                actions.dispatch(plat, prepared)
            return ({"ok": True, "from": [args.x1, args.y1], "to": [args.x2, args.y2]})
        elif cmd == "input":
            dispatched = True
            actions.dispatch(plat, prepared)
            return ({"ok": True, "len": len(args.text)})
        elif cmd == "type-send":
            actions.prepare(plat, {'type': 'input', 'text': args.text})
            if not args.prepare_only:
                actions.prepare(plat, {'type': 'tap', 'x': args.send_x, 'y': args.send_y})
            dispatched = True
            plat.tap(prepared['x'], prepared['y']); time.sleep(0.7)
            if args.replace:
                plat.press_key("ctrl+a")
            plat.input_text(args.text); time.sleep(0.4)
            if not args.prepare_only:
                # Typed text may change the layout; never submit at an unchecked old coordinate.
                current = _shot(plat, None)
                original = Path(observation.get('source_path', observation['path'])).read_bytes()
                latest = Path(current['source_path']).read_bytes()
                sx, sy = current['width'] / plat.screen_size[0], current['height'] / plat.screen_size[1]
                region = (max(0, int(args.send_x * sx - 24)), max(0, int(args.send_y * sy - 24)),
                          min(current['width'], int(args.send_x * sx + 25)), min(current['height'], int(args.send_y * sy + 25)))
                if any(current.get(k) != observation.get(k) for k in
                       ('screen_size', 'target', 'window_id', 'process_id', 'window_bounds', 'page_id')) \
                        or observations.change_fraction(original, latest, region) > .002:
                    raise RuntimeError('Submission target changed; inspect the draft before submitting')
                send = actions.prepare(plat, {'type': 'tap', 'x': args.send_x, 'y': args.send_y}, current)
                submission_attempted = True
                plat.tap(send['x'], send['y'])
                time.sleep(max(0.0, args.wait_s))
            res = _shot(plat, args.out)
            res.update({"text": args.text, "submitted": not args.prepare_only, "requires_observation": True})
            return (res)
        elif cmd == "key":
            dispatched = True
            actions.dispatch(plat, prepared)
            return ({"ok": True, "key": args.key})
        elif cmd == "launch":
            dispatched = True
            plat.reset_app(args.package, "relaunch" if args.force_stop else "none")
            return ({"ok": True, "package": args.package, "force_stop": args.force_stop})
    except Exception as exc:
        # A platform can prove that input preparation failed before dispatch.
        # type-send may already have focused the field or selected existing text.
        if cmd != "type-send" and getattr(exc, "dispatched", None) is False:
            dispatched = False
        action_error = str(exc)
        error = {"ok": False, "error": str(exc), "error_type": type(exc).__name__,
                 "outcome": "uncertain" if dispatched else "not_dispatched",
                 "requires_observation": dispatched}
        error.update(_observation_recovery(exc))
        if isinstance(getattr(exc, 'setup', None), dict):
            error['setup'] = exc.setup
        from .diagnostics import collect
        error["diagnostics"] = collect(plat, exc)
        if cmd == "type-send":
            error["submission_attempted"] = submission_attempted
        return error
    finally:
        try:
            final_after = after_observation
            if dispatched and plat is not None:
                try:
                    if cmd in {"new-page", "select-page", "close-page"}:
                        _page_evidence(plat, serial, args.record, "after")
                    else:
                        # Reuse act's completed after-capture so journaling does not age it.
                        final_after = after_observation if after_observation is not None else _shot(plat, None)
                        _record(args.record, "after", final_after)
                except Exception as exc:
                    _record(args.record, "observation_failed", {"error": str(exc)})
            if recorded_op_id is not None:
                try:
                    from saygo.recording import finalize_after_dispatch
                    finalize_after_dispatch(
                        serial,
                        recorded_op_id,
                        dispatched=dispatched,
                        uncertain=bool(dispatched and action_error is not None),
                        after_obs=final_after,
                        request_id=rec_req_id,
                        error=action_error,
                    )
                except Exception:
                    pass
        finally:
            ds.release_controller(plat)


def _observation_recovery(error):
    """Preserve a rejected action's existing evidence without another capture."""
    if getattr(error, 'requires_observation', False) is not True:
        return {}
    result = {'requires_observation': True}
    for field in ('observation', 'visual_change'):
        value = getattr(error, field, None)
        if isinstance(value, dict):
            result[field] = value
    return result


def _page_evidence(platform, session, record, phase):
    """Never select another page merely to obtain evidence for a closed target."""
    from .observations import capture
    result = {"phase": phase, "selected_page_id": getattr(platform, "page_id", None)}
    try:
        result["pages"] = platform.list_pages()
        result["observation"] = capture(platform, session)
    except Exception as exc:
        result["observation_error"] = f"{type(exc).__name__}: {exc}"
    _record(record, "page_evidence", result)
    return result


def _legacy_action(command, args, platform):
    if command in {'tap', 'type-send'}:
        return {'type': 'tap', 'x': args.x if command == 'tap' else args.input_x,
                'y': args.y if command == 'tap' else args.input_y, 'coordinate_space': args.coordinate_space}
    if command == 'swipe':
        return {'type': 'swipe', **{k: getattr(args, k) for k in ('x1', 'y1', 'x2', 'y2')},
                'coordinate_space': args.coordinate_space}
    if command == 'input': return {'type': 'input', 'text': args.text}
    if command == 'key': return {'type': 'press_key', 'key': args.key}
    if command == 'scroll':
        if args.direction not in {'up', 'down'}: raise ValueError('direction must be up/down')
        return {'type': 'scroll_' + args.direction}
    if command == 'navigate': return {'type': 'open_url', 'url': args.url}
    if command == 'launch': return {'type': 'open_app', 'target': args.package}
    if command == 'open':
        return ({'type': 'open_url', 'url': args.target} if platform.platform_name == 'browser'
                else {'type': 'open_app', 'target': args.target})
    raise ValueError(f'Unsupported input command: {command}')


def _record(path, kind, data):
    import json
    if path:
        with Path(path).open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"at": time.time(), "kind": kind, "data": data}, ensure_ascii=False) + "\n")
            stream.flush()
            import os
            os.fsync(stream.fileno())


def execute(command, session=None, *, preflight=None, **options):
    import uuid
    from saygo.platforms import device_session as ds
    from saygo.runtime.locking import resource_guard, session_keys
    from . import requests
    record = None
    requested = False
    try:
        keys = session_keys(session)
        if command == 'start' and options.get('os', 'android') != 'browser':
            device_id = (ds.load_state(session) or {}).get('device_id') or session
            if not device_id:
                raise ValueError('Mobile start requires an explicit device ID; use device connect for discovery')
            keys = sorted(set(keys + ['mobile:' + device_id]))
        if command == 'resolve':
            res = requests.resolve(session, options.get('request_id'), options.get('resolution'), options.get('note'))
            if res.get('resolved'):
                from saygo.recording import resolve_recorded_action
                resolve_recorded_action(
                    session,
                    options.get('request_id'),
                    applied=(options.get('resolution') == 'applied'),
                    note=options.get('note'),
                )
            return res
        if command == 'operations':
            return requests.list_operations(session)

        request_id_for_record = options.get('request_id')

        def perform(operation_id):
            nonlocal record, requested
            if not set(session_keys(session)) <= set(keys):
                return {'ok': False, 'outcome': 'not_dispatched', 'error': 'Session binding changed; inspect sessions'}
            root = ds.STATE_DIR.parent / "operations"
            root.mkdir(parents=True, exist_ok=True)
            record = root / (operation_id + ".jsonl")
            _record(record, "requested", {"command": command, "session": session or "default", "options": options})
            requested = True
            result = _request(command, session, **{**options, 'record': record,
                                                   '_operation_id': operation_id,
                                                   '_request_id': request_id_for_record})
            result.update(operation_id=operation_id, record=str(record))
            _record(record, "result", result)
            return result
        if command in MUTATING_COMMANDS:
            request_id = options.pop('request_id', None)
            request_id_for_record = request_id
            return requests.run(session, request_id, {'command': command, 'options': {**REQUEST_DEFAULTS, **options}},
                                keys, perform, before_dispatch=preflight)
        with resource_guard(keys, owner=requests.review_owner(keys)):
            return perform(uuid.uuid4().hex)
    except Exception as exc:
        result = {"ok": False, "error": str(exc), "error_type": type(exc).__name__,
                  "outcome": "uncertain" if requested else "not_dispatched", "requires_observation": requested}
        if record:
            result["record"] = str(record)
            try:
                _record(record, "error", result)
            except OSError as journal_error:
                result["journal_error"] = str(journal_error)
        return result


def execute_observed(platform, session, action, observation, keys, *, request_id=None, dispatch=None):
    """QA and other in-process callers use the same validation, journal and deduplication."""
    from . import actions, observations, requests
    from saygo.platforms import device_session as ds

    def perform(operation_id):
        root = ds.STATE_DIR.parent / 'operations'
        root.mkdir(parents=True, exist_ok=True)
        record = root / (operation_id + '.jsonl')
        dispatched = False
        try:
            if not observation:
                raise ValueError('Input requires an observation')
            requests.validate_observation(observation, keys)
            prepared = actions.prepare(platform, action, observation)
            _record(record, 'dispatching', {'action': prepared, 'before': observation})
            dispatched = True
            result = dispatch(prepared) if dispatch else actions.dispatch(platform, prepared)
            result = result if isinstance(result, dict) else {'dispatched': True}
            result.update(ok=True, dispatched=True, business_success=None, requires_observation=True)
        except Exception as exc:
            if getattr(exc, 'dispatched', None) is False:
                dispatched = False
            result = {'ok': False, 'error': str(exc), 'error_type': type(exc).__name__,
                      'outcome': 'uncertain' if dispatched else 'not_dispatched',
                      'requires_observation': dispatched}
            result.update(_observation_recovery(exc))
        if dispatched:
            try:
                result['observation'] = observations.capture(platform, session)
                _record(record, 'after', result['observation'])
            except Exception as exc:
                result['observation_error'] = str(exc)
        result['record'] = str(record)
        _record(record, 'result', result)
        return result

    return requests.run(session, request_id, {'action': action, 'observation_id': (observation or {}).get('id')}, keys, perform)
