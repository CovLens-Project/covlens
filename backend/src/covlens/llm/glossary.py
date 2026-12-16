"""Translation glossary loader (D-22). Read-only view of domain/glossary.ko.yaml."""

from functools import cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

GLOSSARY_PATH = Path(__file__).resolve().parents[1] / "domain" / "glossary.ko.yaml"


class GlossaryEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    term: str
    ko: str
    lang: Literal["en", "es"]
    source: str
    status: Literal["confirmed", "draft"]
    # D-36: Korean practice wordings used only to widen search expansion. Translation prompts and
    # the translation check read `ko` alone, since a translation must use one fixed rendering.
    aliases: list[str] = []


class Glossary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    common: list[GlossaryEntry]
    projects: dict[str, list[GlossaryEntry]]

    def entries_for(self, project_code: str, lang: str) -> list[GlossaryEntry]:
        """Common plus project entries written in the document language."""
        project = self.projects.get(project_code, [])
        return [e for e in [*self.common, *project] if e.lang == lang]


@cache
def load_glossary() -> Glossary:
    return Glossary.model_validate(yaml.safe_load(GLOSSARY_PATH.read_text(encoding="utf-8")))
