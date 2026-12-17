"""Korean names the draft prompt is given in place of codes and keys (I-49 (3)).

The backend image has no `packages/contracts/labels.ko.json` (the Docker build context is
backend/), so the names a sentence may use are kept here. Names that already live in
labels.ko.json (verdict, reason, flag, ...) are copied and `tests/domain/test_names_ko.py`
keeps the copies equal to the file. Calc result keys are not UI labels, so they are only here:
each has a short name and one line on what the number means, so the model does not guess.
"""

VERDICT: dict[str, str] = {
    "normal": "정상",
    "caution": "주의",
    "suspected_breach": "위반 의심",
    "undeterminable": "판단 불가",
}

REASON: dict[str, str] = {
    "NO_EVIDENCE": "근거 없음",
    "MISSING_INPUT": "필수 자료 결측",
    "NO_FORMULA": "산식 없음",
    "NO_CRITERION": "판정 기준 없음",
    "RULE_REJECTED": "규칙이 반려되어 판단 기준이 없습니다.",
    "VERSION_CONFLICT": "유효판 충돌",
    "DEFINITION_MISMATCH": "정의·단위·기간 불일치",
    "INTERPRETATION_UNRESOLVED": "해석 미확정",
    "COMPLIANCE_NOT_MET": "준수 조건 미충족",
    "MARGIN_BELOW_THRESHOLD": "기준까지 여유 부족",
    "MATERIAL_DEVIATION": "모델 대비 중요 괴리",
    "MODEL_MISMATCH": "모델 반영 불일치",
    "BELOW_TARGET": "목표 미달",
}

DECISION_ACTION: dict[str, str] = {
    "approve": "승인",
    "revise": "수정",
    "reject": "반려",
    "supplement": "자료 보완 요청",
    "reject_run": "실행 반려",
}

HYPOTHESIS_OUTCOME: dict[str, str] = {
    "supported": "뒷받침됨",
    "refuted": "반박됨",
    "no_evidence": "근거 없음",
    "uncertain": "불확실",
}

EVIDENCE_KIND: dict[str, str] = {
    "clause": "조항",
    "document": "문서",
    "model_cell": "모델 칸",
    "actual_row": "실적 행",
    "calc": "계산 기록",
}

# key -> (name, what the number means). Keys are the labels `draft_core._collect` gives a fact.
FACT_NAMES: dict[str, tuple[str, str]] = {
    "vl.availability.actual_availability_mwh": (
        "실제 가용량",
        "최대 가능 가용량에서 공제되지 않은 정전분을 뺀 에너지",
    ),
    "vl.availability.availability_ratio": (
        "가용률(비율)",
        "실제 가용량을 최대 가능 가용량으로 나눈 비율(1이 100%)",
    ),
    "vl.availability.availability_pct": ("가용률(%)", "가용률을 퍼센트로 쓴 값"),
    "vl.margin_to_min.margin_mwh": (
        "최소 가용량 대비 여유",
        "실제 가용량에서 최소 요구 가용량을 뺀 값. 양수면 기준 위, 음수면 기준 미달",
    ),
    "vl.margin_to_min.full_outage_hours": (
        "여유를 전면 정전 시간으로 환산한 값",
        "여유 에너지를 정격 용량으로 나눈 시간. 이 시간만큼 더 전면 정전이 나도 기준을 지킨다는 뜻",
    ),
    "vl.minimum_ratio_from_mwh.minimum_ratio": (
        "최소 가용률(비율)",
        "에너지로 적힌 최소 가용량을 최대 가능 가용량으로 나눈 비율",
    ),
    "vl.target_gap.gap_mwh": (
        "목표 대비 차이",
        "실제 가용량에서 목표 가용량을 뺀 값. 음수면 목표 미달",
    ),
    "vl.model_deviation.model_mwh": (
        "모델 가정 가용량",
        "재무모델의 가용률 가정을 최대 가능 가용량에 적용한 에너지",
    ),
    "vl.model_deviation.deviation_mwh": (
        "모델 대비 괴리",
        "실제 가용량에서 모델 가정 가용량을 뺀 값. 음수면 모델보다 낮다",
    ),
    "vl.deviation_factors.deviation_mwh": (
        "모델 대비 괴리",
        "실제 가용량에서 모델 가정 가용량을 뺀 값. 음수면 모델보다 낮다",
    ),
    "vl.deviation_factors.factors_sum_mwh": (
        "요인으로 설명된 괴리 합계",
        "모델이 이미 가정한 정전분에서 반영된 정전을 뺀 값. 부호가 있고 음수일 수 있다",
    ),
    "vl.deviation_factors.residual_mwh": (
        "설명되지 않은 괴리",
        "괴리에서 요인으로 설명된 합계를 뺀 나머지",
    ),
    "vl.deviation_factors.residual_ratio": (
        "설명되지 않은 비율",
        "설명되지 않은 괴리가 전체 괴리에서 차지하는 비율(1이 100%)",
    ),
    "at.cod_delay_days.delay_days": (
        "지연 일수",
        "실제 COD가 계약 COD보다 늦은 일수. 0 이하면 지연이 없다",
    ),
    "at.termination_right_date.termination_request_from": (
        "해지 요청 가능 시점",
        "계약 COD로부터 계약에 정한 개월 수가 지나 해지를 요청할 수 있게 되는 날",
    ),
    "at.cod_change_limit.latest_changed_cod": (
        "COD 변경 한도(이 날짜까지 변경 가능)",
        "계약 COD에서 계약이 허용하는 최대 기간까지 COD를 늦출 수 있는 마지막 날. "
        "실제로 변경된 COD가 아니다",
    ),
    "consistency.contract_value": ("계약 값", "정합성 대조에서 계약서가 정한 값"),
    "consistency.model_value": ("모델 가정 값", "정합성 대조에서 재무모델이 가정한 값"),
    "compliance.value": ("실적 값", "준수 판정에 쓴 실적 값"),
    "compliance.threshold": ("준수 기준값", "준수 판정의 기준이 되는 값"),
    "compliance.margin.value": (
        "기준까지 여유",
        "실적이 기준에서 얼마나 떨어져 있는지. 음수면 미달",
    ),
    "deviation.value": ("모델 대비 괴리 값", "실적과 재무모델 가정의 차이"),
    "rule.threshold.value": ("규칙 기준값", "규칙이 정한 기준값"),
    "rule.threshold.upper": ("규칙 기준 상한", "규칙이 정한 기준의 상한"),
    "next_test_date": ("다음 테스트일", "다음에 이 항목을 점검할 날"),
}

FORMULA_NAMES: dict[str, str] = {
    "vl.availability": "가용률 계산",
    "vl.margin_to_min": "최소 가용량 여유 계산",
    "vl.minimum_ratio_from_mwh": "최소 가용률 환산",
    "vl.target_gap": "목표 대비 차이 계산",
    "vl.model_deviation": "모델 대비 괴리 계산",
    "vl.deviation_factors": "괴리 요인 분해",
    "at.cod_delay_days": "COD 지연 일수 계산",
    "at.termination_right_date": "해지 요청 가능 시점 계산",
    "at.cod_change_limit": "COD 변경 한도 계산",
}

# Factor rows of the gap breakdown (`vl.deviation_factors`): "model_assumption" and "residual"
# are fixed keys, any other key is an outage id, which is a document id and is shown as it is.
FACTOR_NAMES: dict[str, tuple[str, str]] = {
    "model_assumption": (
        "모델이 가정한 정전분",
        "재무모델의 가용률 가정에 이미 들어 있는 정전 에너지. 괴리 계산에서 부호가 붙는다",
    ),
    "residual": ("설명되지 않은 괴리", "괴리에서 요인으로 설명된 합계를 뺀 나머지"),
}

# Actuals metrics the code adds to every project (tools/actuals.py).
EXTRA_METRIC_NAMES: dict[str, str] = {
    "total_outage_mwh": "정전 에너지 합계",
    "deducted_outage_mwh": "공제된 정전 에너지 합계",
}

UNNAMED_FACT = ("계산값", "코드가 계산한 값")


def fact_name(label: str) -> tuple[str, str]:
    return FACT_NAMES.get(label, UNNAMED_FACT)


def formula_name(formula_id: str) -> str:
    return FORMULA_NAMES.get(formula_id, "계산 기록")


def factor_name(key: str) -> tuple[str, str]:
    """Name and meaning of a factor row; an outage id gets a generic outage name."""
    known = FACTOR_NAMES.get(key)
    if known is not None:
        return known
    return (f"정전 {key}", "이 정전 건이 모델 대비 괴리에 준 영향. 음수면 가용량을 줄인 정전")
