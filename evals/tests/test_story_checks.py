from typing import Any

from evals.checks import run_checks
from evals.checks import story as story_checks
from evals.context import Context


def _record(output: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"case_id": "t-story", "prompt": "user_story_v3", "output": output, **extra}


def _by_name(results):
    return {r.check: r for r in results}


def test_a_good_story_passes_every_applicable_check(story, story_case, ctx: Context) -> None:
    results = run_checks("story", story_case, _record(story), ctx)
    assert [r for r in results if r.passed is False] == []
    assert _by_name(results)["citations_exist"].passed is True


# Gherkin (US-075): a citation that is not in the source fails.
def test_a_quote_that_is_not_in_the_cited_document_fails(story, story_case, ctx) -> None:
    story["problem_and_evidence"][0]["citation"]["quote"] = "45% of tickets are about refunds."
    result = story_module_check("citations_exist", story_case, _record(story), ctx)
    assert result.passed is False
    assert "45% of tickets are about refunds." in result.detail
    assert "S1" in result.detail


def story_module_check(name, case, record, ctx):
    return _by_name(run_checks("story", case, record, ctx))[name]


def test_quote_is_checked_against_the_mapped_document(story, story_case, ctx) -> None:
    # The quote exists in support-ticket-analysis.md, but S1 was another document.
    record = _record(story, sources={"S1": "checkout-usability-study.md"})
    assert story_checks.citations_exist(story_case, record, ctx).passed is False
    record["sources"] = {"S1": "support-ticket-analysis.md"}
    assert story_checks.citations_exist(story_case, record, ctx).passed is True


def test_description_quotes_are_checked_against_the_description(story, story_case, ctx) -> None:
    story["problem_and_evidence"][1]["citation"]["quote"] = "customers hate the login page"
    assert story_module_check("citations_exist", story_case, _record(story), ctx).passed is False


def test_quote_matching_ignores_spacing_and_typographic_quotes(story, story_case, ctx) -> None:
    story["problem_and_evidence"][0]["citation"]["quote"] = (
        "  30%  of tickets\nare about password reset "
    )
    assert story_module_check("citations_exist", story_case, _record(story), ctx).passed is True


def test_schema_rejects_a_missing_field_and_an_extra_one(story, story_case, ctx) -> None:
    del story["so_that"]
    story["priority"] = "high"
    result = story_module_check("schema_valid", story_case, _record(story), ctx)
    assert result.passed is False
    assert "$.so_that: missing" in result.detail
    assert "$.priority: unexpected field" in result.detail


def test_schema_follows_the_prompt_version(story, story_case, ctx) -> None:
    # A v3 story is not a valid v2.1 story (different size_warning fields).
    result = story_module_check(
        "schema_valid", story_case, _record(story, prompt="user_story_v2_1"), ctx
    )
    assert result.passed is False


def test_a_generation_error_fails_the_schema(story_case, ctx) -> None:
    record = {"case_id": "t-story", "output": None, "error": "stop_reason=max_tokens"}
    result = story_module_check("schema_valid", story_case, record, ctx)
    assert result.passed is False and "max_tokens" in result.detail


def test_criteria_count_is_three_to_five(story, story_case, ctx) -> None:
    story["acceptance_criteria"] = story["acceptance_criteria"][:2]
    result = story_module_check("criteria_count", story_case, _record(story), ctx)
    assert result.passed is False and "2 criteria" in result.detail
    story["acceptance_criteria"] = story["acceptance_criteria"] * 3
    assert story_module_check("criteria_count", story_case, _record(story), ctx).passed is False


def test_assumptions_required_when_the_input_has_no_facts(story, story_case, ctx) -> None:
    story["assumptions"] = []
    assert story_module_check("assumptions_marked", story_case, _record(story), ctx).passed is False
    story_case["expected"]["assumptions_required"] = False
    assert story_module_check("assumptions_marked", story_case, _record(story), ctx).passed is True


def test_every_assumption_carries_the_confirm_marker(story, story_case, ctx) -> None:
    story["assumptions"].append("Customers use the web app")
    result = story_module_check("assumptions_marked", story_case, _record(story), ctx)
    assert result.passed is False and "Customers use the web app" in result.detail


def test_evidence_from_documents_min_and_max(story, story_case, ctx) -> None:
    story_case["expected"]["min_evidence"] = 2
    assert (
        story_module_check("evidence_from_documents", story_case, _record(story), ctx).passed
        is False
    )
    story_case["expected"] = {"assumptions_required": True, "max_evidence": 0}
    result = story_module_check("evidence_from_documents", story_case, _record(story), ctx)
    assert result.passed is False and "at most 0" in result.detail


def test_size_warning_must_match_and_offer_splits(story, story_case, ctx) -> None:
    story_case["expected"]["too_big"] = True
    assert (
        story_module_check("size_warning_matches", story_case, _record(story), ctx).passed is False
    )
    story["size_warning"] = {
        "too_big": True,
        "reason": "Three capabilities",
        "split_suggestion": [{"title": "A", "reason": "r", "description": "d"}],
    }
    result = story_module_check("size_warning_matches", story_case, _record(story), ctx)
    assert result.passed is False and "1 split" in result.detail
    story["size_warning"]["split_suggestion"] *= 2
    assert (
        story_module_check("size_warning_matches", story_case, _record(story), ctx).passed is True
    )


def test_metric_needs_a_number(story, story_case, ctx) -> None:
    story["success_metric"]["metric"] = "Customers are happier"
    assert story_module_check("metric_has_target", story_case, _record(story), ctx).passed is False


def test_a_requirement_that_needs_an_unmentioned_login_must_be_confirmed(
    story, story_case, ctx
) -> None:
    # The F0 finding (Kleber, 16/12): the DoD assumed a login nobody mentioned.
    story_case["input"]["description"] = "estudar para teste de ingles"
    story_case["expected"]["watch_terms"] = ["login", "logging out"]
    story["definition_of_done"].append("Progress persists after logging out and back in")
    result = story_module_check("no_unconfirmed_dependency", story_case, _record(story), ctx)
    assert result.passed is False and "logging out" in result.detail
    story["assumptions"].append("[confirm] Students have an account and can log in and out")
    story["open_questions"].append("Is logging out part of this product?")
    result = story_module_check("no_unconfirmed_dependency", story_case, _record(story), ctx)
    assert result.passed is True


def test_being_logged_in_is_always_watched_in_english_and_portuguese(
    story, story_case, ctx
) -> None:
    # The site review (20/12): "Given o usuário está logado" with no login in
    # the input nor in the assumptions — and no watch_terms in the case.
    story_case["input"]["description"] = "Quero importar o extrato do banco em CSV."
    story["acceptance_criteria"][0]["given"] = ["o usuário está logado"]
    result = story_module_check("no_unconfirmed_dependency", story_case, _record(story), ctx)
    assert result.passed is False and "logado" in result.detail

    story["acceptance_criteria"][0]["given"] = ["the user is logged in"]
    result = story_module_check("no_unconfirmed_dependency", story_case, _record(story), ctx)
    assert result.passed is False and "logged in" in result.detail

    # An assumption about the login, in any of the words, confirms it.
    story["assumptions"].append("[confirm] The app already has a login")
    result = story_module_check("no_unconfirmed_dependency", story_case, _record(story), ctx)
    assert result.passed is True


def test_a_login_mentioned_in_the_input_needs_no_assumption(story, story_case, ctx) -> None:
    # The fixture's description says "after a failed login".
    story["acceptance_criteria"][0]["given"] = ["a customer who is not logged in"]
    result = story_module_check("no_unconfirmed_dependency", story_case, _record(story), ctx)
    assert result.passed is True


def test_watch_terms_match_whole_words_only(story, story_case, ctx) -> None:
    story_case["expected"]["watch_terms"] = ["log in"]
    story["definition_of_done"].append("The blog index is updated")
    assert story_module_check("no_unconfirmed_dependency", story_case, _record(story), ctx).passed


def test_output_language(story, story_case, ctx) -> None:
    story_case["expected"]["output_language"] = "pt-BR"
    assert story_module_check("output_language", story_case, _record(story), ctx).passed is False
    story["title"] = "Redefinição de senha pelo próprio cliente"
    story["i_want"] = "redefinir a minha senha sem abrir um chamado"
    story["so_that"] = "eu volte a acessar a conta sem esperar um atendente"
    story["acceptance_criteria"][0]["then"] = ["o cliente recebe o link de redefinição da senha"]
    story["definition_of_done"] = ["O fluxo de redefinição é testado de ponta a ponta"]
    story["edge_cases"] = ["O cliente pede dois links em seguida"]
    for c in story["acceptance_criteria"]:
        c["given"] = ["um cliente que não consegue entrar na conta"]
        c["when"] = ["ele pede a redefinição da senha"]
        c["then"] = ["ele recebe o link no e-mail da conta"]
    assert story_module_check("output_language", story_case, _record(story), ctx).passed is True


def test_checks_that_do_not_apply_say_so(story, story_case, ctx) -> None:
    story_case["expected"] = {"assumptions_required": True}
    results = _by_name(run_checks("story", story_case, _record(story), ctx))
    for name in ("size_warning_matches", "no_unconfirmed_dependency", "output_language"):
        assert results[name].passed is None, name


def test_a_malformed_output_fails_without_crashing(story_case, ctx) -> None:
    results = run_checks("story", story_case, _record(["not", "a", "story"]), ctx)  # type: ignore[arg-type]
    assert results[0].passed is False
    assert all(r.passed is not True for r in results)


def test_every_check_is_registered() -> None:
    assert len(story_checks.CHECKS) == 9
