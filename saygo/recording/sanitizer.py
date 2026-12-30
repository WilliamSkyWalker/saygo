"""Sensitive value redaction for action recordings and compiled cases."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from saygo.config import config_files

_SENSITIVE_KEY_RE = re.compile(
    r"(?:PASSWORD|PASSWD|SECRET|TOKEN|API_KEY|EMAIL|ACCOUNT|PHONE)",
    re.I,
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PLACEHOLDER_RE = re.compile(r"\$\{[A-Z0-9_]+\}")


def _parse_env_file(path: Path) -> dict[str, str]:
    pairs: dict[str, str] = {}
    if not path.is_file():
        return pairs
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return pairs
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] in ("'", '"') and val.find(val[0], 1) != -1:
            val = val[1:val.find(val[0], 1)]
        else:
            val = re.sub(r"\s+#.*$", "", val).strip()
        if key and val:
            pairs[key] = val
    return pairs


def _placeholder_name(key: str) -> str:
    upper = re.sub(r"[^A-Za-z0-9]+", "_", key.strip()).strip("_").upper()
    if "PASSWORD" in upper or "PASSWD" in upper:
        return "PASSWORD"
    if "EMAIL" in upper:
        return "EMAIL"
    if "PHONE" in upper:
        return "PHONE"
    if "TOKEN" in upper:
        return "TOKEN"
    if "API_KEY" in upper:
        return "API_KEY"
    if "SECRET" in upper:
        return "SECRET"
    return upper or "SECRET"


class Sanitizer:
    """Redact passwords, configured secrets, account values, and emails."""

    def __init__(
        self,
        *,
        target_dir: Path | str | None = None,
        extra_secrets: dict[str, str] | None = None,
        redact_emails: bool = True,
    ) -> None:
        self.redact_emails = redact_emails
        self._value_map: list[tuple[str, str]] = []
        raw_pairs: dict[str, str] = {}

        try:
            files = config_files()
        except FileNotFoundError:
            files = []
        for env_path in files:
            for key, value in _parse_env_file(env_path).items():
                if _SENSITIVE_KEY_RE.search(key) and len(value) >= 4:
                    raw_pairs[key] = value

        for key, value in os.environ.items():
            if _SENSITIVE_KEY_RE.search(key) and len(value) >= 4:
                raw_pairs[key] = value

        if target_dir:
            accounts_path = Path(target_dir) / "_accounts.json"
            if accounts_path.is_file():
                try:
                    data = json.loads(accounts_path.read_text(encoding="utf-8"))
                except Exception:
                    data = None
                rows = data if isinstance(data, list) else (data.get("accounts", []) if isinstance(data, dict) else [])
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    for key, value in row.items():
                        if isinstance(value, str) and len(value) >= 4:
                            raw_pairs[key] = value

        if extra_secrets:
            for key, value in extra_secrets.items():
                if isinstance(value, str) and len(value) >= 4:
                    raw_pairs[key] = value

        seen: dict[str, str] = {}
        for key, value in raw_pairs.items():
            if _PLACEHOLDER_RE.fullmatch(value):
                continue
            seen.setdefault(value, f"${{{_placeholder_name(key)}}}")

        # Longer secrets first to avoid partial substring replacement.
        self._value_map = sorted(seen.items(), key=lambda item: len(item[0]), reverse=True)

    def sanitize_text(self, text: str, *, is_password: bool = False) -> tuple[str, bool, list[str]]:
        """Return (sanitized_text, was_sensitive, placeholder_names)."""
        if not isinstance(text, str):
            return "", False, []
        if is_password:
            return "${PASSWORD}", True, ["PASSWORD"]

        result = text
        sensitive = False
        for raw_value, placeholder in self._value_map:
            if raw_value in result:
                result = result.replace(raw_value, placeholder)
                sensitive = True

        if self.redact_emails and _EMAIL_RE.search(result):
            result = _EMAIL_RE.sub("${EMAIL}", result)
            sensitive = True

        placeholders = sorted({m.group(0)[2:-1] for m in _PLACEHOLDER_RE.finditer(result)})
        return result, sensitive, placeholders

    def sanitize_action(self, action: dict, *, is_password: bool = False) -> dict:
        """Return a sanitized shallow copy of an action payload."""
        cleaned = dict(action)
        if cleaned.get("type") == "input" and isinstance(cleaned.get("text"), str):
            text, sensitive, placeholders = self.sanitize_text(
                cleaned["text"], is_password=is_password
            )
            cleaned["text"] = text
            if sensitive or is_password:
                cleaned["sensitive"] = True
            if placeholders:
                cleaned["placeholders"] = placeholders
        return cleaned
