"""Rotulos no idioma da story na exportacao ao Linear e na auditoria (revisao 20/12)."""

from app.audit import section_text
from app.linear import issue_draft
from app.story_labels import EN, PT, story_labels, story_language

PT_STORY = {
    "title": "Importar extrato bancário em CSV",
    "as_a": "usuário que controla as finanças pessoais",
    "i_want": "importar o extrato do banco em CSV",
    "so_that": "consigo ver os gastos do mês sem digitar cada lançamento",
    "assumptions": ["[confirm] O usuário tem acesso ao extrato em CSV"],
    "acceptance_criteria": [
        {
            "scenario": "Importação de um arquivo válido",
            "given": ["o usuário tem um arquivo CSV do banco"],
            "when": ["ele envia o arquivo"],
            "then": ["os lançamentos aparecem na lista", "o total do mês é atualizado"],
        }
    ],
    "definition_of_done": ["Testes de importação passam"],
    "edge_cases": [],
    "open_questions": [],
    "out_of_scope": [],
    "success_metric": {"metric": "Tempo cai 50%", "how_to_measure": "Pesquisa"},
    "size_warning": {"too_big": False, "reason": ""},
}

EN_STORY = {
    **PT_STORY,
    "title": "Import a bank statement as CSV",
    "as_a": "person who tracks their own budget",
    "i_want": "to import the statement from my bank as a CSV file",
    "so_that": "I can see the month's spending without typing every entry",
    "acceptance_criteria": [
        {
            "scenario": "A valid file is imported",
            "given": ["the user has a CSV file"],
            "when": ["they upload the file"],
            "then": ["the entries appear", "the total is updated"],
        }
    ],
}


def test_language_comes_from_the_story_text():
    assert story_language(PT_STORY) == "pt"
    assert story_language(EN_STORY) == "en"
    assert story_language({}) == "en"
    assert story_labels(PT_STORY) is PT
    assert story_labels(EN_STORY) is EN


def test_linear_issue_of_a_portuguese_story_uses_portuguese_labels():
    description = issue_draft(PT_STORY, []).description
    assert "**Como** usuário" in description
    assert "**quero** importar" in description
    assert "**para que** consigo" in description
    assert "Cenário: Importação" in description
    assert "  Dado o usuário" in description
    assert "  Quando ele envia" in description
    assert "  Então os lançamentos" in description
    assert "  E o total" in description
    for english in ("As a", "I want", "so that", "Given", "When ", "Then", "And ", "Scenario"):
        assert english not in description


def test_linear_issue_of_an_english_story_is_unchanged():
    description = issue_draft(EN_STORY, []).description
    assert "**As a** person" in description
    assert "Scenario: A valid file" in description
    assert "  Given the user" in description
    assert "  And the total" in description


def test_audit_section_text_follows_the_story_language():
    assert section_text(PT_STORY, "story").splitlines()[1].startswith("Como usuário")
    criteria = section_text(PT_STORY, "acceptance_criteria")
    assert criteria.startswith("Cenário: Importação")
    assert "\nE o total" in criteria
    assert section_text(EN_STORY, "acceptance_criteria").startswith("Scenario: A valid")
