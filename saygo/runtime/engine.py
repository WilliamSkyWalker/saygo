"""Sequential durable workflow runtime. All mutations cross one dispatch boundary."""

from pathlib import Path
import re
import time
import json
import copy
import uuid

from saygo.devices.observations import MAX_AGE_SECONDS

from .resources import PreconditionError, make_resource, resource_key
from .schema import COORDINATE_ACTIONS, resolve, validate

TERMINAL = {"succeeded", "failed", "cancelled"}
LOCATOR_MODES = {"tree", "image", "hybrid"}
_INPUT_PLACEHOLDER_RE = re.compile(r"\$\{([A-Z0-9_]+)\}")


def _substitute_inputs(value, inputs):
    if isinstance(value, str) and inputs:
        def repl(match):
            key = match.group(1)
            return str(inputs[key]) if key in inputs and inputs[key] is not None else match.group(0)
        return _INPUT_PLACEHOLDER_RE.sub(repl, value)
    if isinstance(value, dict):
        return {k: _substitute_inputs(v, inputs) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute_inputs(v, inputs) for v in value]
    return value


def validate_locator_mode(workflow, mode, *, image_locator=None):
    """Static preflight validation before dispatching step 0 in a v2 locator workflow."""
    if mode not in LOCATOR_MODES:
        raise ValueError(f"Unsupported locator mode: {mode}; expected tree, image, or hybrid")
    errors = []
    needs_image = False
    for idx, step in enumerate(workflow.get("steps") or [], start=1):
        kind = step.get("kind")
        if kind not in {"locate_action", "element_check"}:
            continue
        if kind == "locate_action" and (step.get("action") or {}).get("type") not in COORDINATE_ACTIONS:
            continue
        loc = step.get("locator") or {}
        has_tree = isinstance(loc.get("tree"), dict) and isinstance(loc["tree"].get("target"), dict)
        has_image = isinstance(loc.get("image"), dict) and bool((loc["image"].get("description") or "").strip())
        reason = loc.get("tree_unsupported_reason") or "missing_tree_locator"
        if mode == "tree":
            if not has_tree:
                errors.append(f"step {idx} ({step['id']}): lacks tree locator ({reason})")
        elif mode == "image":
            if kind == "element_check":
                errors.append(f"step {idx} ({step['id']}): element_check requires tree mode")
            elif not has_image:
                errors.append(f"step {idx} ({step['id']}): lacks image locator description")
            else:
                needs_image = True
        elif mode == "hybrid":
            if not has_tree:
                if kind == "element_check":
                    errors.append(f"step {idx} ({step['id']}): element_check requires tree locator")
                elif not has_image:
                    errors.append(f"step {idx} ({step['id']}): lacks both tree and image locators ({reason})")
                else:
                    needs_image = True
    if needs_image and (image_locator is None or not getattr(image_locator, "enabled", False)):
        errors.append(f"mode '{mode}' requires a configured visual locator model (LLM_MODEL_LOCATOR)")
    if errors:
        raise PreconditionError(
            f"Locator preflight failed for mode '{mode}' before dispatching any input: "
            + "; ".join(errors)
        )


class Runtime:
    def __init__(self, store, factory=make_resource, *, locator_mode="tree", image_locator=None):
        self.store = store
        self.factory = factory
        self.resources = {}
        self.locator_mode = locator_mode
        self._image_locator = image_locator

    def _get_image_locator(self):
        if self._image_locator is not None:
            return self._image_locator
        from saygo.config import load_config
        from saygo.vision.locator import ElementLocator
        self._image_locator = ElementLocator(load_config()["llm"]["locator"])
        return self._image_locator

    def create(self, workflow, base_dir=None, *, locator_mode=None):
        workflow = validate(workflow, allow_v2=(locator_mode is not None or workflow.get("version") == 2 and any(
            isinstance(s, dict) and s.get("kind") in {"locate_action", "element_check"}
            for s in (workflow.get("steps") or [])
        )))
        for spec in workflow["resources"].values():
            if spec["kind"] == "sqlite":
                path = Path(spec["path"]).expanduser()
                spec["path"] = str((Path(base_dir or ".") / path).resolve())
        state = self.store.create(workflow)
        if locator_mode is not None:
            if locator_mode not in LOCATOR_MODES:
                raise ValueError(f"Unsupported locator mode: {locator_mode}")
            state["locator_mode"] = locator_mode
            self.store.save(state, "locator_mode_configured", {"locator_mode": locator_mode})
        return state

    def _resource(self, state, name):
        if name not in self.resources:
            spec = copy.deepcopy(state["workflow"]["resources"][name])
            spec.update(state.get("resource_overrides", {}).get(name, {}))
            binding = state.get("bindings", {}).get(name)
            if binding:
                spec["page_id"] = binding["page_id"]
            self.resources[name] = self.factory(spec)
        return self.resources[name]

    def _close(self):
        for resource in self.resources.values():
            try:
                resource.close()
            except Exception:
                pass
        self.resources = {}

    def _observe(self, state, name):
        png, metadata = self._resource(state, name).observe()
        oid = uuid.uuid4().hex
        artifact_dir = self.store.root / "artifacts" / state["id"]
        artifact_dir.mkdir(parents=True, exist_ok=True)
        path = artifact_dir / f"{oid}.png"
        path.write_bytes(png)
        observation = dict(metadata, id=oid, observation_id=oid, resource=name, at=time.time(), path=str(path))
        state["observations"][name] = observation
        if metadata.get("page_id"):
            state.setdefault("bindings", {})[name] = {"page_id": metadata["page_id"]}
        self.store.save(state, "observed", observation)
        return observation

    def _complete(self, state, step, output):
        json.dumps(output, allow_nan=False)
        # Keep the dispatch intent in memory as well as on disk until commit succeeds.
        completed = copy.deepcopy(state)
        completed["outputs"][step["id"]] = output
        if step.get("resource") and output.get("page_id"):
            completed.setdefault("bindings", {})[step["resource"]] = {"page_id": output["page_id"]}
        completed["cursor"] += 1
        completed["pending"] = None
        completed["error"] = None
        self.store.save(completed, "step_completed", {"step": step["id"], "output": output})
        state.clear()
        state.update(completed)

    def run(self, run_id):
        with self.store.guard(run_id):
            state = self.store.get(run_id)
            if state["status"] != "queued":
                raise ValueError(f"run is {state['status']}; use resume or recover, not run")
            try:
                return self._drive(state)
            finally:
                self._close()

    def _resource_keys(self, state):
        from .locking import session_keys
        keys = []
        for spec in state["workflow"]["resources"].values():
            keys.append(resource_key(spec))
            if spec.get("session"):
                keys.extend(session_keys(spec["session"]))
        return keys

    def _drive(self, state):
        from .locking import resource_guard, reserve, release
        keys = self._resource_keys(state)
        with resource_guard(keys, owner=state["id"]):
            reserve(state["id"], keys)
            try:
                return self._drive_locked(state)
            finally:
                if state["status"] in TERMINAL or state["status"] == "queued":
                    release(state["id"])

    def _drive_locked(self, state):
        self.store.reserve(state["id"], [resource_key(s) for s in state["workflow"]["resources"].values()])
        state["status"] = "running"
        self.store.save(state, "running")
        steps = state["workflow"]["steps"]
        if state["workflow"].get("version") == 2 and state["cursor"] == 0:
            mode = state.get("locator_mode") or self.locator_mode
            try:
                img_loc = self._get_image_locator() if mode in {"image", "hybrid"} else None
                validate_locator_mode(state["workflow"], mode, image_locator=img_loc)
            except Exception as exc:
                state["error"] = f"{type(exc).__name__}: {exc}"
                state["status"] = "failed"
                self.store.save(state, "failed", {"step": steps[0]["id"] if steps else None, "error": state["error"]}, release=True)
                return state
        while True:
            if self._control(state):
                return state
            if state["cursor"] >= len(steps):
                state["status"] = "succeeded"
                self.store.save(state, "succeeded", release=True)
                return state
            step = steps[state["cursor"]]
            context = {"inputs": state["workflow"].get("inputs", {}), "steps": state["outputs"]}
            try:
                if step["kind"] == "observe":
                    self._complete(state, step, self._observe(state, step["resource"]))
                elif step["kind"] == "pages":
                    self._complete(state, step, self._resource(state, step["resource"]).pages())
                elif step["kind"] == "tool":
                    arguments = resolve(step.get("arguments", {}), context)
                    output = self._resource(state, step["resource"]).call(step["operation"], arguments)
                    self._complete(state, step, output)
                elif step["kind"] == "check":
                    actual, expected = resolve(step["actual"], context), resolve(step["equals"], context)
                    if type(actual) is not type(expected) or actual != expected:
                        raise PreconditionError(f"check {step['id']} did not match expected value")
                    self._complete(state, step, {"verified": True, "actual": actual})
                elif step["kind"] == "human":
                    # No resource input after this checkpoint until an explicit resume.
                    self._begin_handoff(state, dict(step))
                    return state
                elif step["kind"] == "action":
                    self._action(state, step, context)
                    if state["status"] != "running":
                        return state
                elif step["kind"] == "locate_action":
                    self._locate_action(state, step, context)
                    if state["status"] != "running":
                        return state
                elif step["kind"] == "element_check":
                    self._element_check(state, step, context)
            except Exception as exc:
                state["error"] = f"{type(exc).__name__}: {exc}"
                # Once dispatch intent exists, we cannot prove an exception means no effect.
                state["status"] = "needs_review" if state["pending"] else "failed"
                self.store.save(state, state["status"], {"step": step["id"], "error": state["error"]},
                                release=state["status"] == "failed")
                return state

    def _begin_handoff(self, state, human, *, clear_control=None):
        state.update(status="waiting_for_human", human=human, observations={}, error=None)
        options = {"clear_control": clear_control} if clear_control else {}
        self.store.save(state, "human_requested", human, **options)
        errors = []
        if human.get("kind") == "human":
            try:
                # Capture before session markers block normal attachment. A failed
                # capture must still allow every device to restore manual input.
                human["observation"] = self._observe(state, human["resource"])
            except Exception as exc:
                errors.append(f"observation: {type(exc).__name__}: {exc}")
        for name, spec in state["workflow"]["resources"].items():
            if spec["kind"] == "sqlite":
                continue
            try:
                handoff = getattr(self._resource(state, name), "handoff", None)
                if callable(handoff):
                    handoff(human["instructions"], state["id"])
            except Exception as exc:
                errors.append(f"{name}: {type(exc).__name__}: {exc}")
        if errors:
            state["error"] = "; ".join(errors)
            self.store.save(state, "human_handoff_failed", {"error": state["error"]})
        else:
            self.store.save(state, "human_ready", human)

    def _clear_session_handoffs(self, state):
        from saygo.platforms import device_session
        for spec in state["workflow"]["resources"].values():
            session = spec.get("session")
            if session:
                binding = device_session.load_state(session) or {}
                if binding.get("handoff", {}).get("task") == state["id"]:
                    binding.pop("handoff")
                    device_session.save_state(session, binding)

    def _control(self, state):
        command = self.store.control(state["id"])
        if command == "cancel":
            self._clear_session_handoffs(state)
            state["status"] = "cancelled"
            self.store.save(state, "cancelled", release=True, clear_control="cancel")
            return True
        if command == "pause":
            self._begin_handoff(state, {
                "kind": "pause", "instructions": "Return control with resume after completing manual work."
            }, clear_control="pause")
            return True
        return False

    def _action(self, state, step, context):
        name = step["resource"]
        observation = resolve(step["observation"], context)
        if state.get("revalidate_step") == step["id"]:
            fresh = self._observe(state, name)
            if not isinstance(observation, dict) or observation.get("resource") != name:
                raise PreconditionError("screen changed during interruption; old action cannot be replayed")
            resource = self._resource(state, name)
            # The adapter validates page identity, dimensions, frame changes and target region.
            resource.prepare(resolve(step["action"], context), observation)
            observation = fresh
            state.pop("revalidate_step", None)
        latest = state["observations"].get(name)
        if (not isinstance(observation, dict) or not latest or observation != latest
                or observation.get("resource") != name
                or time.time() - observation["at"] > MAX_AGE_SECONDS):
            raise PreconditionError(
                f"action needs the latest observation of its resource (maximum age {MAX_AGE_SECONDS}s)")
        action = resolve(step["action"], context)
        resource = self._resource(state, name)
        prepared = resource.prepare(action, observation)
        if self._control(state):
            return
        action_id = uuid.uuid4().hex
        rec_session = step.get("_recording_session")
        recorded_op = None
        if rec_session:
            from saygo.recording import capture_before_dispatch
            if capture_before_dispatch(
                rec_session,
                getattr(resource, "platform", None),
                prepared,
                observation,
                operation_id=action_id,
                request_id=step.get("_recording_request_id") or action_id,
                semantic_hint=step.get("_semantic_hint") or prepared.get("target"),
            ) is not None:
                recorded_op = action_id
        state["pending"] = {"id": action_id, "step": step["id"],
                            "resource": name, "action": prepared, "before": observation}
        state["observations"].pop(name, None)
        self.store.save(state, "action_dispatching", state["pending"])
        try:
            result = resource.execute(prepared)
        except Exception as exc:
            if getattr(exc, "dispatched", None) is False:
                state["pending"] = None
                self.store.save(state, "action_not_dispatched", {
                    "action_id": action_id, "step": step["id"], "dispatched": False,
                    "error": f"{type(exc).__name__}: {exc}"})
                if recorded_op:
                    from saygo.recording import finalize_after_dispatch
                    finalize_after_dispatch(rec_session, recorded_op, dispatched=False, uncertain=False, error=str(exc))
            else:
                evidence = self._action_evidence(state, step, uncertain=True)
                if recorded_op:
                    from saygo.recording import finalize_after_dispatch
                    finalize_after_dispatch(
                        rec_session,
                        recorded_op,
                        dispatched=True,
                        uncertain=True,
                        after_obs=(evidence or {}).get("after"),
                        request_id=action_id,
                        error=str(exc),
                    )
            raise
        self._complete(state, step, result)
        evidence = self._action_evidence(state, step)
        if recorded_op:
            from saygo.recording import finalize_after_dispatch
            finalize_after_dispatch(
                rec_session,
                recorded_op,
                dispatched=True,
                uncertain=False,
                after_obs=(evidence or {}).get("after"),
                request_id=step.get("_recording_request_id") or action_id,
            )

    def _locate_action(self, state, step, context):
        name = step["resource"]
        mode = state.get("locator_mode") or self.locator_mode
        resource = self._resource(state, name)
        action = _substitute_inputs(resolve(step["action"], context), context.get("inputs") or {})
        kind = action["type"]
        loc_meta = {"mode": mode}

        if kind in COORDINATE_ACTIONS:
            loc = step.get("locator") or {}
            tree_loc = loc.get("tree")
            image_loc = loc.get("image") or {}
            use_tree = (mode == "tree") or (mode == "hybrid" and isinstance(tree_loc, dict))
            if use_tree:
                if not isinstance(tree_loc, dict):
                    raise PreconditionError(
                        f"Step '{step['id']}' has no tree locator in mode '{mode}'; refusing to guess coordinates"
                    )
                t0 = time.monotonic()
                located = resource.locate_tree(tree_loc, timeout_s=float(step.get("timeout_s", 3.0)))
                match = located["match"]
                action = {**action, "x": int(match["x"]), "y": int(match["y"]), "coordinate_space": "screen"}
                loc_meta.update(strategy="tree", located=match, elapsed_s=round(time.monotonic() - t0, 3))
                observation = self._observe(state, name)
            else:
                desc = (image_loc.get("description") or "").strip()
                if not desc:
                    raise PreconditionError(f"Step '{step['id']}' has no image locator description")
                observation = self._observe(state, name)
                png = Path(observation["path"]).read_bytes()
                img_locator = self._get_image_locator()
                coords = img_locator.locate(png, desc, tuple(observation["screen_size"]))
                if coords is None:
                    raise PreconditionError(f"Step '{step['id']}' image locator could not find '{desc}'")
                action = {**action, "x": int(coords[0]), "y": int(coords[1]), "coordinate_space": "screen"}
                loc_meta.update(strategy="image", description=desc, coordinates=list(coords))
        else:
            observation = self._observe(state, name)

        prepared = resource.prepare(action, observation)
        if self._control(state):
            return
        state["pending"] = {"id": uuid.uuid4().hex, "step": step["id"],
                            "resource": name, "action": prepared, "before": observation, "locator": loc_meta}
        state["observations"].pop(name, None)
        self.store.save(state, "action_dispatching", state["pending"])
        try:
            result = resource.execute(prepared)
        except Exception as exc:
            if getattr(exc, "dispatched", None) is False:
                action_id = state["pending"]["id"]
                state["pending"] = None
                self.store.save(state, "action_not_dispatched", {
                    "action_id": action_id, "step": step["id"], "dispatched": False,
                    "error": f"{type(exc).__name__}: {exc}"})
            else:
                self._action_evidence(state, step, uncertain=True)
            raise
        if isinstance(result, dict):
            result = dict(result, locator=loc_meta)
        self._complete(state, step, result)
        self._action_evidence(state, step)

    def _element_check(self, state, step, context):
        name = step["resource"]
        mode = state.get("locator_mode") or self.locator_mode
        if mode == "image":
            raise PreconditionError(f"Step '{step['id']}': element_check requires tree locator mode")
        loc = step.get("locator") or {}
        tree_loc = loc.get("tree")
        if not isinstance(tree_loc, dict):
            raise PreconditionError(f"Step '{step['id']}': element_check requires locator.tree")
        expect = step["expect"]
        resource = self._resource(state, name)
        timeout_s = float(step.get("timeout_s", 3.0))
        allow_zero = expect == "not_visible"
        located = resource.locate_tree(tree_loc, timeout_s=timeout_s, allow_zero=allow_zero)
        count = int(located.get("count") or 0)
        if expect == "visible":
            if count != 1:
                raise PreconditionError(f"element_check '{step['id']}' expected 1 visible element, found {count}")
            self._complete(state, step, {"verified": True, "expect": expect, "match": located["match"]})
        elif expect == "not_visible":
            if count != 0:
                raise PreconditionError(f"element_check '{step['id']}' expected element hidden, found {count}")
            self._complete(state, step, {"verified": True, "expect": expect, "count": 0})
        elif expect == "text_contains":
            expected_text = _substitute_inputs(resolve(step["text"], context), context.get("inputs") or {})
            match = located["match"]
            haystack = f"{match.get('name') or ''}\n{match.get('value') or ''}"
            if expected_text not in haystack:
                raise PreconditionError(
                    f"element_check '{step['id']}' expected text containing {expected_text!r}, got {haystack.strip()!r}"
                )
            self._complete(state, step, {"verified": True, "expect": expect, "expected_text": expected_text, "match": match})

    def _action_evidence(self, state, step, uncertain=False):
        """Capture dispatch aftermath without confusing capture failure with lost input."""
        data = {"step": step["id"], "resource": step["resource"], "uncertain": uncertain}
        try:
            resource = self._resource(state, step["resource"])
            if not uncertain and callable(getattr(resource, "wait", None)):
                data["wait"] = resource.wait()
            data["after"] = self._observe(state, step["resource"])
        except Exception as exc:
            data["error"] = f"{type(exc).__name__}: {exc}"
        if not uncertain:
            state["outputs"][step["id"]]["evidence"] = data
        self.store.save(state, "action_evidence", data)
        return data

    def resume(self, run_id, note, data=None):
        if not note.strip():
            raise ValueError("resume requires a note describing what the user completed")
        if data is None:
            data = {}
        if not isinstance(data, dict):
            raise ValueError("human data must be a JSON object")
        json.dumps(data, allow_nan=False)
        with self.store.guard(run_id):
            state = self.store.get(run_id)
            if state["status"] != "waiting_for_human":
                raise ValueError("only waiting_for_human runs can resume")
            from .locking import resource_guard
            with resource_guard(self._resource_keys(state), owner=run_id):
                try:
                    if self.store.control(run_id) == "cancel":
                        self._control(state)
                        return state
                    # Invalidate all pre-handoff observations; reconnect and see current state.
                    state["observations"] = {}
                    state["error"] = None
                    self.store.save(state, "human_resume_requested", {"note": note})
                    try:
                        for name, spec in state["workflow"]["resources"].items():
                            if spec["kind"] != "sqlite":
                                resume = getattr(self._resource(state, name), "resume", None)
                                if callable(resume):
                                    resume(note)
                        for name, spec in state["workflow"]["resources"].items():
                            if spec["kind"] != "sqlite":
                                self._observe(state, name)
                    except Exception as exc:
                        state.update(observations={}, error=f"{type(exc).__name__}: {exc}")
                        self.store.save(state, "human_resume_failed", {"error": state["error"]})
                        raise
                    human = state["human"]
                    state["human"] = None
                    state["status"] = "queued"
                    if state["cursor"] < len(state["workflow"]["steps"]):
                        state["revalidate_step"] = state["workflow"]["steps"][state["cursor"]]["id"]
                    if human.get("kind") == "human":
                        step = state["workflow"]["steps"][state["cursor"]]
                        self._complete(state, step, {"acknowledged": True, "note": note, "data": data,
                                                  "verification_pending": human["verify_step"]})
                    self.store.save(state, "human_returned", {"note": note, "data": data})
                    return self._drive_locked(state)
                finally:
                    self._close()
                    if state["status"] in TERMINAL:
                        from .locking import release
                        release(run_id)

    def recover(self, run_id):
        """Only possible when the OS executor lock is free; never replays input."""
        with self.store.guard(run_id):
            state = self.store.get(run_id)
            if state["status"] != "running":
                raise ValueError("recover requires an interrupted running task")
            state["observations"] = {}
            state["status"] = "needs_review" if state["pending"] else "queued"
            if state["cursor"] < len(state["workflow"]["steps"]):
                state["revalidate_step"] = state["workflow"]["steps"][state["cursor"]]["id"]
            self.store.save(state, "recovered", {"pending": state["pending"]})
            return state

    def resolve_action(self, run_id, outcome, note):
        if outcome not in {"completed", "not_executed"} or not note.strip():
            raise ValueError("resolution requires completed/not_executed and evidence in --note")
        with self.store.guard(run_id):
            state = self.store.get(run_id)
            if state["status"] != "needs_review" or not state["pending"]:
                raise ValueError("no uncertain action to resolve")
            step = state["workflow"]["steps"][state["cursor"]]
            action_id = state["pending"]["id"]
            state["status"] = "queued"
            state["observations"] = {}
            if outcome == "completed":
                output = {"resolved_by_human": True, "note": note}
                pending_action = state["pending"]["action"]
                if pending_action.get("type") == "select_page":
                    output["page_id"] = pending_action["page_id"]
                self._complete(state, step, output)
            else:
                # Replay only after explicit reconciliation. Re-observe the resource on run.
                state["pending"] = None
                state["revalidate_step"] = step["id"]
            state["observations"] = {}
            state["status"] = "queued"
            state["error"] = None
            self.store.save(state, "action_resolved", {"action_id": action_id, "outcome": outcome, "note": note})
            return state

    def cancel(self, run_id):
        # An active executor observes this between actions; never interrupt a click mid-call.
        self.store.request(run_id, "cancel")
        from .store import BusyError
        try:
            with self.store.guard(run_id):
                state = self.store.get(run_id)
                if state["status"] in TERMINAL:
                    from .locking import release
                    release(run_id)
                    return state
                # Keep uncertain results visible even when cancelling; no replay on cancellation.
                self._clear_session_handoffs(state)
                state["status"] = "cancelled"
                self.store.save(state, "cancelled", {"unresolved_action": state["pending"]}, release=True, clear_control="cancel")
                from .locking import release
                release(run_id)
                return state
        except BusyError:
            return self.store.get(run_id)
