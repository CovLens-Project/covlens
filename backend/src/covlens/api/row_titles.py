"""Display title of a finding row, from one place for the table and the report (D-56).

Rows without a rule have no metric name, so the title comes from the item key's shape:
`xref:<clause>`, `<item>/<sub-item or outage id>` and `slot:<slot key>`. The Korean text is
read from `labels.ko.json`, the same file the screens use.
"""

import json
import os
from functools import cache
from pathlib import Path
from typing import Any

from covlens.domain.config import ProjectConfig, load_clause_types

# src/covlens/api/row_titles.py -> repository root; an image without the repository sets the path.
_DEFAULT_PATH = Path(__file__).parents[4] / "packages/contracts/labels.ko.json"
LABELS_PATH_ENV = "COVLENS_LABELS_PATH"


@cache
def _findings_labels(path: str) -> dict[str, str]:
    data: dict[str, Any] = json.loads(Path(path).read_text(encoding="utf-8"))
    labels: dict[str, str] = data["findings"]
    return labels


def _label(key: str, **values: str) -> str:
    text = _findings_labels(os.environ.get(LABELS_PATH_ENV) or str(_DEFAULT_PATH))[key]
    return text.format(**values)


def row_title(config: ProjectConfig, item_key: str, metric_name: str | None) -> str:
    # A sub-row shares its parent's rule, so the parent's metric name must not win over it.
    parent, sep, sub_key = item_key.rpartition("/")
    if sep and parent:
        if any(s.key == sub_key for s in config.subitems.get(config.check_item, [])):
            return _label(f"subitem_{sub_key}")
        return _label("subitem_outage", outage_id=sub_key)
    if item_key.startswith("xref:"):
        return _label("xref_title", clause_no=item_key.removeprefix("xref:"))
    if item_key.startswith("slot:"):
        slot_key = item_key.removeprefix("slot:")
        slot = next((s for s in config.slots if s.slot_key == slot_key), None)
        names = {t.key: t.name_ko for t in load_clause_types().types}
        name = names.get(slot.clause_type, slot_key) if slot else slot_key
        return _label("slot_title", slot=name)
    return metric_name or item_key
