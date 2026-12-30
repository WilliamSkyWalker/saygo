"""Action recording and dual compilation (element locator & visual BDD case)."""

from __future__ import annotations

from .bundle import (
    COORDINATE_ACTIONS,
    active_recording_id,
    capture_before_dispatch,
    create_from_task,
    finalize_after_dispatch,
    list_recordings,
    load_recording,
    recording_status,
    recordings_root,
    resolve_recorded_action,
    start_recording,
    stop_recording,
)
from .compiler_locator import build_visual_description, compile_to_locator, spatial_zone_zh
from .compiler_visual_case import compile_to_visual_case
from .sanitizer import Sanitizer

__all__ = [
    "COORDINATE_ACTIONS",
    "Sanitizer",
    "active_recording_id",
    "build_visual_description",
    "capture_before_dispatch",
    "compile_to_locator",
    "compile_to_visual_case",
    "create_from_task",
    "finalize_after_dispatch",
    "list_recordings",
    "load_recording",
    "recording_status",
    "recordings_root",
    "resolve_recorded_action",
    "spatial_zone_zh",
    "start_recording",
    "stop_recording",
]
