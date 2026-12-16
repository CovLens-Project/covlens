"""D-32: the run request no longer has a run mode, but older clients may still send one."""

import uuid

from covlens.api.schemas.projects import LatestRunBrief
from covlens.api.schemas.runs import RunDetail, RunRequest, RunSummary

BODY = {
    "project_id": str(uuid.uuid4()),
    "period": {"start": "2025-04-01", "end": "2026-03-31"},
    "reference_date": "2025-12-31",
}


def test_removed_fields_are_ignored_not_rejected() -> None:
    legacy = RunRequest.model_validate({**BODY, "mode": "public", "apply_mock_defaults": False})
    assert legacy == RunRequest.model_validate(BODY)
    assert not hasattr(legacy, "mode")
    assert not hasattr(legacy, "apply_mock_defaults")


def test_run_responses_carry_no_run_mode() -> None:
    gone = {"mode", "is_mock", "apply_mock_defaults"}
    for model in (RunRequest, RunSummary, RunDetail, LatestRunBrief):
        assert not gone & set(model.model_fields), model.__name__
