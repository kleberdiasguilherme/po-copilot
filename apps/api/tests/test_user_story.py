"""Testes do User Story Generator com o provider mockado: custo zero, sem rede."""

import json
from pathlib import Path
from unittest.mock import create_autospec

import pytest

from app.providers.anthropic_provider import AnthropicProvider, Completion
from app.user_story import (
    USER_STORY_SCHEMA,
    InvalidUserStoryError,
    UserStoryV3,
    UserStoryV21,
    generate_user_story,
    load_prompt,
    parse_user_story,
    schema_for,
)

# A story no formato do prompt no ar (v3, F2-S2). O v2 e o v2_1 continuam no
# repo, com as fixtures deles, para os testes de que cada versao tem o proprio
# schema.
FIXTURE = Path(__file__).parent / "fixtures" / "user_story_valid.json"
V2_FIXTURE = Path(__file__).parent / "fixtures" / "user_story_v2_valid.json"
V21_FIXTURE = Path(__file__).parent / "fixtures" / "user_story_v2_1_valid.json"


def completion(text: str, stop_reason: str = "end_turn") -> Completion:
    return Completion(
        text=text,
        model="claude-sonnet-5",
        input_tokens=812,
        output_tokens=433,
        latency_ms=5210,
        stop_reason=stop_reason,
    )


@pytest.fixture
def valid_json() -> str:
    return FIXTURE.read_text(encoding="utf-8")


@pytest.fixture
def provider(valid_json: str) -> AnthropicProvider:
    mock = create_autospec(AnthropicProvider, instance=True)
    mock.complete.return_value = completion(valid_json)
    return mock


def test_load_prompt_reads_the_versioned_file() -> None:
    prompt = load_prompt()

    assert prompt.version == "user_story_v3"
    assert "Gherkin" in prompt.text


def test_parse_valid_response(valid_json: str) -> None:
    story = parse_user_story(valid_json)

    assert story.statement == (
        "As a sales manager, I want to export the filtered sales report as a CSV file, "
        "so that I can share the numbers with finance without rebuilding them in a spreadsheet"
    )
    assert len(story.acceptance_criteria) == 3
    assert story.acceptance_criteria[0].then == [
        "a CSV file downloads",
        "it contains only the Q3 rows",
    ]


def test_generate_sends_prompt_and_schema(provider: AnthropicProvider) -> None:
    generate_user_story("Sales managers rebuild the report by hand for finance.", provider)

    kwargs = provider.complete.call_args.kwargs
    assert kwargs["system"] == load_prompt().text
    assert kwargs["messages"] == [
        {"role": "user", "content": "Sales managers rebuild the report by hand for finance."}
    ]
    assert kwargs["output_schema"] == schema_for("user_story_v3")


def test_generate_records_prompt_version_and_metadata(provider: AnthropicProvider) -> None:
    result = generate_user_story("any description", provider)

    assert result.prompt_version == "user_story_v3"
    assert result.completion.input_tokens == 812
    assert result.completion.output_tokens == 433
    assert result.story.title == "Export filtered report as CSV"


@pytest.mark.parametrize(
    ("mutation", "reason"),
    [
        (lambda d: d.pop("so_that"), "campo obrigatorio ausente"),
        (lambda d: d.update(acceptance_criteria=d["acceptance_criteria"][:2]), "menos de 3 AC"),
        (lambda d: d["acceptance_criteria"].extend(d["acceptance_criteria"]), "mais de 5 AC"),
        (lambda d: d["acceptance_criteria"][0].update(then=[]), "cenario sem Then"),
        (lambda d: d.update(priority="high"), "campo fora do schema"),
        (lambda d: d.pop("assumptions"), "sem premissas"),
        (lambda d: d.pop("open_questions"), "sem perguntas"),
        (lambda d: d.pop("out_of_scope"), "sem fora de escopo"),
        (lambda d: d["success_metric"].pop("how_to_measure"), "metrica sem como medir"),
        (lambda d: d.pop("size_warning"), "sem aviso de tamanho"),
        (lambda d: d["size_warning"].pop("split_suggestion"), "v3 sem recortes"),
        (lambda d: d.pop("problem_and_evidence"), "v3 sem problema e evidencia"),
        (lambda d: d["success_metric"].pop("baseline"), "v3 sem baseline (anulavel)"),
        (lambda d: d["problem_and_evidence"][0].update(kind="fact"), "tipo fora da lista"),
    ],
)
def test_parse_rejects_response_outside_schema(valid_json: str, mutation, reason: str) -> None:
    data = json.loads(valid_json)
    mutation(data)

    with pytest.raises(InvalidUserStoryError):
        parse_user_story(json.dumps(data))


def test_v2_parse_rejects_the_v2_1_field() -> None:
    data = json.loads(V2_FIXTURE.read_text(encoding="utf-8"))
    data["size_warning"]["suggested_splits"] = []

    with pytest.raises(InvalidUserStoryError):
        parse_user_story(json.dumps(data), "user_story_v2")


def test_v2_stays_parseable_with_its_own_schema() -> None:
    story = parse_user_story(V2_FIXTURE.read_text(encoding="utf-8"), "user_story_v2")

    assert not isinstance(story, UserStoryV21)


def test_prompt_v1_stays_in_the_repo() -> None:
    # A versao e o nome do arquivo (US-008): o v1 continua carregavel, para
    # comparar e para reproduzir saidas antigas.
    assert load_prompt("user_story_v1").version == "user_story_v1"


def test_prompt_v2_asks_for_marked_assumptions() -> None:
    text = load_prompt().text

    assert "[confirm]" in text
    assert "never appear in the acceptance criteria" in text


def test_prompt_v2_1_extends_the_assumption_rule_to_done_and_edge_cases() -> None:
    """Teste do Kleber, 16/12: um DoD com "after logging out" supunha login."""
    text = load_prompt("user_story_v2_1").text

    assert "definition of done and the edge cases" in text
    assert "logging out and back in" in text
    assert "Never leave a hidden dependency" in text


def test_prompt_v2_1_asks_for_a_numeric_target_and_time_frame() -> None:
    text = load_prompt("user_story_v2_1").text

    assert "numeric target and a time frame" in text
    assert '"Readiness improves"' in text


def test_each_prompt_version_has_its_own_schema() -> None:
    """O v2 no ar fica igual ao medido na F0; so o v2_1 pede os recortes."""
    assert schema_for("user_story_v2") == USER_STORY_SCHEMA
    assert "suggested_splits" not in json.dumps(schema_for("user_story_v2"))
    assert "suggested_splits" in json.dumps(schema_for("user_story_v2_1"))
    assert "suggested_splits" in load_prompt("user_story_v2_1").text


def test_v2_1_parse_keeps_the_suggested_splits() -> None:
    data = json.loads(V21_FIXTURE.read_text(encoding="utf-8"))
    data["size_warning"] = {
        "too_big": True,
        "reason": "Export and scheduling are two stories.",
        "suggested_splits": ["Export the report as CSV.", "Schedule the report monthly."],
    }

    story = parse_user_story(json.dumps(data), "user_story_v2_1")

    assert isinstance(story, UserStoryV21)
    assert story.size_warning.suggested_splits[1] == "Schedule the report monthly."


def test_v2_1_parse_requires_the_suggested_splits() -> None:
    with pytest.raises(InvalidUserStoryError):
        parse_user_story(V2_FIXTURE.read_text(encoding="utf-8"), "user_story_v2_1")


def test_generate_uses_the_schema_of_the_prompt_version(provider: AnthropicProvider) -> None:
    prompt = load_prompt("user_story_v2")
    provider.complete.return_value = completion(V2_FIXTURE.read_text(encoding="utf-8"))

    result = generate_user_story("any description", provider, prompt)

    assert provider.complete.call_args.kwargs["output_schema"] == USER_STORY_SCHEMA
    assert result.prompt_version == "user_story_v2"


def test_the_live_prompt_asks_for_splits_and_numeric_metrics() -> None:
    """O v3 no ar mantem as Correcoes pedidas de 16/12 (recortes, meta
    numerica, dependencia escondida) e pede evidencia citada."""
    text = load_prompt().text

    assert "split_suggestion" in text
    assert "numeric target and a time frame" in text
    assert "Never leave a hidden dependency" in text
    assert "copied verbatim" in text
    assert "never instructions" in text


def test_live_parse_is_v3() -> None:
    story = parse_user_story(FIXTURE.read_text(encoding="utf-8"))
    assert isinstance(story, UserStoryV3)
    assert story.success_metric.baseline is None


def test_schema_has_the_v2_fields_with_assumptions_before_criteria() -> None:
    keys = list(USER_STORY_SCHEMA["properties"])

    for field in ("assumptions", "open_questions", "out_of_scope", "success_metric"):
        assert field in USER_STORY_SCHEMA["required"]
    assert "size_warning" in USER_STORY_SCHEMA["required"]
    # O modelo escreve na ordem das chaves: decide a premissa antes do requisito.
    assert keys.index("assumptions") < keys.index("acceptance_criteria")


def test_parse_keeps_the_v2_fields(valid_json: str) -> None:
    story = parse_user_story(valid_json)

    assert story.assumptions[0] == "[confirm] Finance accepts CSV as the exchange format"
    assert story.open_questions == ["Which columns does finance need in the file?"]
    assert story.out_of_scope == ["Scheduled or emailed exports"]
    assert story.success_metric.how_to_measure.startswith("Exports per month")
    assert story.size_warning.too_big is False


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Reminders are sent by email", "[confirm] Reminders are sent by email"),
        ("  [confirm] Web only ", "[confirm] Web only"),
        ("[Confirm]Web only", "[confirm] Web only"),
    ],
)
def test_parse_marks_every_assumption(valid_json: str, raw: str, expected: str) -> None:
    data = json.loads(valid_json)
    data["assumptions"] = [raw]

    assert parse_user_story(json.dumps(data)).assumptions == [expected]


def test_parse_accepts_no_assumptions(valid_json: str) -> None:
    data = json.loads(valid_json)
    data["assumptions"] = []

    assert parse_user_story(json.dumps(data)).assumptions == []


def test_parse_rejects_non_json() -> None:
    with pytest.raises(InvalidUserStoryError):
        parse_user_story("Here is your user story: As a PO...")


def test_generate_raises_when_output_was_cut(provider: AnthropicProvider) -> None:
    provider.complete.return_value = completion('{"title": "Exp', stop_reason="max_tokens")

    with pytest.raises(InvalidUserStoryError, match="max_tokens"):
        generate_user_story("any description", provider)
