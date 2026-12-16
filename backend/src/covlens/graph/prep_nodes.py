"""What the three prep nodes share: per-item isolation and the branch result (03 §2.1)."""

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from covlens.graph.state import PrepResult

logger = logging.getLogger("covlens.graph")

MAX_REASON_ITEMS = 5


@dataclass
class PrepTally:
    """Counts of one branch. An item that raised is recorded by id and error type only."""

    node: str
    work: int = 0
    reuse: int = 0
    skipped: int = 0
    failed: list[str] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)
    total: int = 0

    def warn(self, code: str, message: str, **extra: Any) -> None:
        self.warnings.append({"source": self.node, "code": code, "message": message, **extra})

    def result(self, **extra: int) -> PrepResult:
        if self.total and len(self.failed) == self.total:
            # Nothing worked: raise so the wrapper retries and then marks the branch failed.
            raise RuntimeError(f"all {self.total} inputs failed: {self._failed_text()}")
        result: PrepResult = {
            "status": "partial" if self.failed else "ok",
            "reason": f"failed: {self._failed_text()}" if self.failed else None,
            "work": self.work,
            "reuse": self.reuse,
        }
        if "clauses" in extra:
            result["clauses"] = extra["clauses"]
        return result

    def _failed_text(self) -> str:
        shown = self.failed[:MAX_REASON_ITEMS]
        more = len(self.failed) - len(shown)
        return ", ".join(shown) + (f" (+{more} more)" if more > 0 else "")

    def update(self, key: str, **extra: int) -> dict[str, Any]:
        return {"prep": {key: self.result(**extra)}, "warnings": self.warnings}


async def isolated(
    tally: PrepTally, version_id: uuid.UUID, step: Callable[[], Awaitable[None]]
) -> bool:
    """Run one item; a failure is counted and the next item goes on."""
    tally.total += 1
    try:
        await step()
    except Exception as exc:
        # The reason keeps the type only: messages can carry document text.
        tally.failed.append(f"{version_id}:{type(exc).__name__}")
        logger.warning(
            "prep item failed",
            extra={
                "node": tally.node,
                "document_version_id": str(version_id),
                "error": type(exc).__name__,
            },
        )
        return False
    return True
