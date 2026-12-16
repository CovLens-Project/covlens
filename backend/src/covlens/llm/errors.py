"""LLM call failures. The caller (D-04) acts on the escalation signal; this module only reports."""

from covlens.llm.tasks import TaskSpec


class LlmError(Exception):
    """Base class. `escalate_to` / `needs_human` tell the caller where to go next (03 §6)."""

    outcome = "error"

    def __init__(self, message: str, *, task: TaskSpec | None = None) -> None:
        super().__init__(message)
        self.task = task.name if task else None
        self.escalate_to: str | None = task.escalates_to if task else None
        # No further model step defined for this task -> a person decides.
        self.needs_human: bool = task is not None and task.escalates_to is None


class LlmRefused(LlmError):
    outcome = "refused"


class LlmFailed(LlmError):
    """max_tokens, schema-invalid output, or an API error after SDK retries."""

    def __init__(self, message: str, *, task: TaskSpec | None = None, outcome: str = "error"):
        super().__init__(message, task=task)
        self.outcome = outcome


class LlmBudgetExceeded(LlmError):
    """Per-run cost reached the limit; raised before calling the model."""

    outcome = "budget_exceeded"

    def __init__(self, message: str, *, task: TaskSpec | None = None) -> None:
        super().__init__(message, task=task)
        # Escalating would spend more, so no model escalation is offered.
        self.escalate_to = None
        self.needs_human = True
