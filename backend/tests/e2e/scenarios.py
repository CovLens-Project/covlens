"""CASE data for the end-to-end tests.

The fake LLM is scripted from the rules fixtures (`tests/fixtures/rules/*.yaml`) and the
CASE JSON, so thresholds are typed in one place only.
"""

import datetime as dt
import uuid
from typing import Any

import yaml
from sqlalchemy.orm import Session

from covlens.ingest.actuals import save_actual_cod

from . import mockdocs as m
from .harness import Pipe, Registered
from .scripted_llm import RuleScript, ScriptedBackend

PERIOD_2025 = ("2025-04-01", "2026-03-31")
REFERENCE_2025 = "2025-12-31"


def rules_fixture(name: str) -> dict[str, dict[str, Any]]:
    raw = yaml.safe_load((m.FIXTURES / "rules" / name).read_text(encoding="utf-8"))
    return {r["rule_id"]: r for r in raw["rules"]}


# --- Viking Link -----------------------------------------------------------------------------


def script_vl(backend: ScriptedBackend) -> None:
    """The model reads the minimum and the target from the two VL slots (fixture rules
    VL-R-MIN and VL-R-TARGET). The model assumption rule is made by code from the mapping."""
    fixtures = rules_fixture("case2_viking_availability.yaml")
    fixture, target = fixtures["VL-R-MIN"], fixtures["VL-R-TARGET"]
    backend.labels.update(
        {"SC4": "interconnector_availability", "SC5": "interconnector_availability"}
    )
    backend.rules["availability_minimum"] = RuleScript(
        metric=fixture["metric"],
        comparator=">=",
        value=fixture["threshold"],
        quote=m.VL_QUOTE_MIN,
        formula_id=fixture["formula_id"],
    )
    backend.rules["availability_target"] = RuleScript(
        metric=target["metric"],
        comparator=">=",
        value=target["threshold"],
        unit="MWh",
        quote=m.VL_QUOTE_TARGET,
        formula_id=target["formula_id"],
    )


def add_vl_documents(
    pipe: Pipe,
    project: uuid.UUID,
    *,
    model: float | None = 0.95,
    outages: list[str] | None = None,
    approvals: tuple[str, ...] = ("OUT-2025-02",),
    notices: tuple[str, ...] = ("OUT-2025-03",),
) -> dict[str, Registered]:
    """CASE-2 inputs: the conditions, the seller model, the outage log and the approval and
    notice documents (names carry the outage id, which is how outages are paired)."""
    case = m.load_case("case2_viking_availability.json")
    docs: dict[str, Registered] = {
        "license": pipe.register(
            project, "license", "MOCK_vl_special_conditions.pdf", m.vl_conditions(), m.PDF
        ),
        "actuals": pipe.register(
            project, "actuals", "MOCK_vl_outage_log.csv", m.outage_csv(case, only=outages), m.CSV
        ),
    }
    if model is not None:
        docs["model"] = pipe.register(
            project, "model", "MOCK_vl_seller_model_v1.0.xlsx", m.vl_model(model), m.XLSX
        )
    for outage in approvals:
        docs[f"approval:{outage}"] = pipe.register(
            project,
            "approval",
            f"MOCK_vl_allowed_outage_specification_{outage}.pdf",
            m.approval_pdf(outage),
            m.PDF,
        )
    for outage in notices:
        docs[f"notice:{outage}"] = pipe.register(
            project,
            "notice",
            f"MOCK_vl_outage_notification_{outage}.pdf",
            m.notice_pdf(outage),
            m.PDF,
        )
    return docs


# --- AT Solar --------------------------------------------------------------------------------

PERIOD_AT = ("2019-10-01", "2019-12-31")
REFERENCE_AT = "2019-12-31"


def script_at(backend: ScriptedBackend) -> None:
    """The model reads the three COD slots of the AT config from the mock contract."""
    fixture = rules_fixture("case3_atsolar_cod.yaml")
    backend.labels.update(
        {
            "7.1(a)": "completion_obligation",
            "7.1(e)": "termination_event",
            "7.1(f)": "completion_obligation",
        }
    )
    cod, end, change = (
        fixture["AT-R-CONTRACT-COD"],
        fixture["AT-R-TERMINATION"],
        fixture["AT-R-CHANGE-LIMIT"],
    )
    backend.rules["cod_obligation"] = RuleScript(
        metric=cod["metric"], comparator="by_date", value=cod["threshold"],
        quote=m.AT_QUOTES["contract_cod"], formula_id=cod["formula_id"],
        also_cites=("La penalidad por retraso se aplica",),
    )  # fmt: skip
    backend.rules["cod_termination_right"] = RuleScript(
        metric=end["metric"], comparator=">=", value=end["threshold"], unit="months",
        quote=m.AT_QUOTES["termination"], formula_id=end["formula_id"],
    )  # fmt: skip
    backend.rules["cod_change_limit"] = RuleScript(
        metric=change["metric"], comparator="<=", value=change["threshold"], unit="years",
        quote=m.AT_QUOTES["change_limit"], formula_id=change["formula_id"],
    )  # fmt: skip


def add_at_documents(pipe: Pipe, project: uuid.UUID) -> dict[str, Registered]:
    """CASE-3 inputs. The actual COD has no automatic source in `prep_actuals` (B-07 takes a
    value a person transcribed from the commissioning confirmation), so it is saved with
    `save_actual_cod` on the actuals version, the way the person's entry would."""
    case = m.load_case("case3_atsolar_cod.json")
    expected = case["expected"]
    docs = {
        "contract": pipe.register(
            project, "contract", "MOCK_at_model_contract_es.pdf", m.at_contract(), m.PDF,
            language="es",
        ),
        "signed_terms": pipe.register(
            project, "signed_terms", "MOCK_at_signed_ppa_terms.json",
            m.at_signed_terms(expected["contract_cod"]), m.JSON,
        ),
        "model": pipe.register(
            project, "model", "MOCK_at_financial_model_v1.0.xlsx",
            m.at_model(dt.date.fromisoformat(expected["model_planned_cod"])), m.XLSX,
        ),
        "actuals": pipe.register(
            project, "actuals", "MOCK_at_operator_milestones.csv", m.at_milestones(), m.CSV
        ),
    }  # fmt: skip
    with Session(pipe.engine) as session, session.begin():
        save_actual_cod(
            session,
            docs["actuals"].version_id,
            dt.date.fromisoformat(expected["actual_cod"]),
            f"doc:{docs['actuals'].version_id}",
        )
    return docs
