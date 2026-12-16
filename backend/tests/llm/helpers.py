"""Test helpers: a fake SDK client and a run row factory. No network."""

import datetime as dt
import uuid
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any


class FakeSdkMessages:
    """Stands in for `AsyncAnthropic().beta.messages`; records kwargs, never uses the network."""

    def __init__(self, response: Any) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self.response


def sdk_message(
    *,
    text: str = "{}",
    model: str = "claude-haiku-5-5",
    stop_reason: str = "end_turn",
    input_tokens: int = 10,
    output_tokens: int = 5,
    cache_read: int | None = 0,
    cache_write: int | None = 0,
) -> Any:
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)],
        model=model,
        stop_reason=stop_reason,
        usage=SimpleNamespace(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_input_tokens=cache_read,
            cache_creation_input_tokens=cache_write,
        ),
    )


def fake_sdk_client(response: Any) -> tuple[Any, FakeSdkMessages]:
    messages = FakeSdkMessages(response)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


def new_run_id(session_scope: Callable[[], Any]) -> uuid.UUID:
    from covlens.db.models import Project, Run, User

    with session_scope() as s:
        user = User(
            email=f"{uuid.uuid4()}@x.test", password_hash="h", role="operator", display_name="u"
        )
        project = s.query(Project).filter_by(code="VL").one_or_none() or Project(
            code="VL", name="p", language="en", config_key="vl"
        )
        s.add_all([user, project])
        s.flush()

        run = Run(
            project_id=project.id, run_no=f"R-{uuid.uuid4().hex[:6]}", mode="public",
            apply_mock_defaults=False, period_start=dt.date(2026, 1, 1),
            period_end=dt.date(2026, 3, 31), tz="UTC", reference_date=dt.date(2026, 3, 31),
            status="queued", missing=[], requested_by=user.id,
        )  # fmt: skip
        s.add(run)
        s.flush()
        return run.id
