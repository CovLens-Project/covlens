"""Prompt files (03 §6): text plus a content hash used as the prompt version."""

import hashlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from covlens.llm.tasks import TaskSpec

PROMPT_DIR = Path(__file__).parent / "prompts"


@dataclass(frozen=True)
class Prompt:
    text: str
    version: str


@lru_cache
def load_prompt(prompt_file: str) -> Prompt:
    data = (PROMPT_DIR / prompt_file).read_bytes()
    return Prompt(text=data.decode("utf-8"), version=hashlib.sha256(data).hexdigest()[:16])


def prompt_for(spec: TaskSpec) -> Prompt:
    return load_prompt(spec.prompt_file)
