"""JSON-line logging with secret masking, shared by api and worker (A-05)."""

import json
import logging
import re
import sys
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from covlens.settings import Settings

MASK = "***"

_SENSITIVE_KEY = re.compile(
    r"password|passwd|secret|token|api[_-]?key|authorization|jwt|credential|signature",
    re.IGNORECASE,
)
_VALUE_PATTERNS = (
    re.compile(r"sk-ant-[A-Za-z0-9_\-]+"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/\-]+=*"),
    re.compile(r"(?i)(X-Amz-(?:Signature|Credential|Security-Token))=[^&\s\"']+"),
)
_STANDARD_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", None, None).__dict__.keys()) | {
    "message",
    "asctime",
    "taskName",
}


class MaskingFilter(logging.Filter):
    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        # Longest first so a secret containing another is replaced whole.
        self._secrets = sorted({s for s in secrets if s}, key=len, reverse=True)

    def mask_text(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, MASK)
        for pattern in _VALUE_PATTERNS:
            if pattern.groups:
                text = pattern.sub(lambda m: f"{m.group(1)}={MASK}", text)
            else:
                text = pattern.sub(MASK, text)
        return text

    def mask_json(self, text: str) -> str:
        # Last line of defence on the serialized line: secrets may also appear
        # JSON-escaped, which the plain replacement would miss.
        text = self.mask_text(text)
        for secret in self._secrets:
            escaped = json.dumps(secret, ensure_ascii=False)[1:-1]
            if escaped != secret:
                text = text.replace(escaped, MASK)
        return text

    def mask_value(self, value: Any) -> Any:
        if value is None or isinstance(value, bool | int | float):
            return value
        if isinstance(value, str):
            return self.mask_text(value)
        if isinstance(value, bytes | bytearray):
            return self.mask_text(bytes(value).decode("utf-8", errors="replace"))
        if isinstance(value, dict):
            return {
                self.mask_text(str(k)): MASK
                if _SENSITIVE_KEY.search(str(k))
                else self.mask_value(v)
                for k, v in value.items()
            }
        if isinstance(value, list | tuple | set | frozenset):
            return [self.mask_value(v) for v in value]
        # Exceptions and arbitrary objects would otherwise be stringified after masking.
        return self.mask_text(str(value))

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self.mask_text(record.getMessage())
        record.args = None
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = self.mask_text(record.exc_text)
        for key in set(record.__dict__) - _STANDARD_ATTRS:
            if _SENSITIVE_KEY.search(key):
                setattr(record, key, MASK)
            else:
                setattr(record, key, self.mask_value(getattr(record, key)))
        return True


class JsonFormatter(logging.Formatter):
    def __init__(self, masker: MaskingFilter | None = None) -> None:
        super().__init__()
        self._masker = masker or MaskingFilter()

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _STANDARD_ATTRS:
                payload[key] = value
        if record.exc_text:
            payload["exc"] = record.exc_text
        line = json.dumps(payload, ensure_ascii=False, default=str)
        return self._masker.mask_json(line)


def configure_logging(settings: Settings, *, stream: Any = None, level: int = logging.INFO) -> None:
    """Replace root handlers so api and worker emit the same masked JSON lines."""
    handler = logging.StreamHandler(stream or sys.stderr)
    masker = MaskingFilter(settings.secret_values())
    handler.setFormatter(JsonFormatter(masker))
    handler.addFilter(masker)
    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(level)
