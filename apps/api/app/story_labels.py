"""Rotulos da story no idioma da saida (revisao de 20/12).

A mesma regra do `apps/web/src/app/user-story/labels.ts`: o idioma vem do
proprio texto da story, e uma story em portugues sai com "Como / quero / para
que" e com as palavras-chave do Gherkin em portugues (`# language: pt`):
Cenario, Dado, Quando, Entao, E. Vale para a exportacao ao Linear e para a
trilha de auditoria. O texto que vai ao modelo nao muda (prompts intactos).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class StoryLabels:
    as_a: str
    i_want: str
    so_that: str
    scenario: str
    given: str
    when: str
    then: str
    and_: str


EN = StoryLabels("As a", "I want", "so that", "Scenario", "Given", "When", "Then", "And")
PT = StoryLabels("Como", "quero", "para que", "Cenário", "Dado", "Quando", "Então", "E")

# Palavras curtas e frequentes de cada idioma; "a", "e" e "o" existem nos dois.
_PT_WORDS = frozenset(
    "de do da dos das que para não nao com uma um em no na nos nas os ao aos pelo pela "
    "seu sua seus suas mais quando sem já também ser está são é por como meu minha eu "
    "consigo quero usuário usuario cliente possa precisa tela dado então".split()
)
_EN_WORDS = frozenset(
    "the to of and with for is are can my their when without that it be in on an from "
    "they user want so has have not by this after".split()
)
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
_PT_LETTERS = re.compile(r"[ãõçâêô]")


def story_language(story: Mapping[str, Any]) -> str:
    """ "pt" quando a story foi escrita em portugues; senao "en"."""
    parts: list[str] = [str(story.get(k) or "") for k in ("title", "as_a", "i_want", "so_that")]
    for c in story.get("acceptance_criteria") or []:
        if isinstance(c, Mapping):
            parts.append(str(c.get("scenario") or ""))
            for key in ("given", "when", "then"):
                parts.extend(str(s) for s in c.get(key) or [])
    pt = en = 0
    for word in _WORD.findall(" ".join(parts).lower()):
        pt += word in _PT_WORDS
        en += word in _EN_WORDS
        pt += bool(_PT_LETTERS.search(word))
    return "pt" if pt > en else "en"


def story_labels(story: Mapping[str, Any]) -> StoryLabels:
    return PT if story_language(story) == "pt" else EN
