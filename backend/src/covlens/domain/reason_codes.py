"""Reason codes attached to verdicts (02 MVP verdict policy). Korean labels: labels.ko.json."""

from enum import StrEnum


class ReasonCode(StrEnum):
    # Row 1: undeterminable
    NO_EVIDENCE = "NO_EVIDENCE"
    MISSING_INPUT = "MISSING_INPUT"
    NO_FORMULA = "NO_FORMULA"
    NO_CRITERION = "NO_CRITERION"
    RULE_REJECTED = "RULE_REJECTED"
    VERSION_CONFLICT = "VERSION_CONFLICT"
    DEFINITION_MISMATCH = "DEFINITION_MISMATCH"
    # Row 2: verdict held for human check
    INTERPRETATION_UNRESOLVED = "INTERPRETATION_UNRESOLVED"
    # Row 3: suspected breach
    COMPLIANCE_NOT_MET = "COMPLIANCE_NOT_MET"
    # Row 4: caution
    MARGIN_BELOW_THRESHOLD = "MARGIN_BELOW_THRESHOLD"
    MATERIAL_DEVIATION = "MATERIAL_DEVIATION"
    MODEL_MISMATCH = "MODEL_MISMATCH"
    BELOW_TARGET = "BELOW_TARGET"
