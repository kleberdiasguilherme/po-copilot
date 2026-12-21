"""Tests of the case builder (F9-S2, US-092). No network, no paid API."""

from __future__ import annotations

import json

import pytest

from case import build

NARRATIVE = """<!-- notes to the writer, not case text: 99 calls -->
## problem
POs write a lot.
## hypothesis
Traceable claims earn trust.
## architecture
- A web app and an API.
## limitations
- One _(source: report A)_.
- Two.
- Three.
## learned
- Haiku scored 4.68 _(source: report B)_.
"""

HISTORY = [
    {
        "date": "2026-12-17",
        "run": "2026-12-17_story_v3",
        "module": "story",
        "prompt": "user_story_v3",
        "model": "claude-haiku-5-5",
        "cases": "22",
        "errors": "1",
        "schema_failures": "0",
        "cost_usd": "0.026",
        "main_criteria": "assumptions_marked;testable_criteria",
        "scores": "assumptions_marked=4.76;testable_criteria=4.57;evidence_grounded=4.62",
    }
]

METRICS = {
    "generated_at": "2026-12-21T18:23:24+00:00",
    "window_days": 30,
    "modules": [
        {
            "module": "story",
            "mode": "demo",
            "generations": 1,
            "cost_per_generation_usd": 0.001262,
            "latency_p50_ms": 8296.0,
            "latency_p95_ms": 8296.0,
            "first_token_p50_ms": 2981.0,
            "error_rate": 0.0,
        }
    ],
    "demo_credit": {"month_usd": 0.0018, "remaining_usd": 4.008, "days_left": 2547.6},
    "adoption": {"active_workspaces_7d": 2, "returning_rate": 0.0},
    "rag": {"questions": 2, "not_found_rate": 0.5},
    "votes": [{"module": "story", "votes": 0}],
    "demo_model": "claude-haiku-5-5",
}

PILOT_EMPTY = {
    "generated_at": "2026-12-21T18:23:44+00:00",
    "summary": {"pilots": 5, "active_pilots": 0, "entry_forms": 0, "exit_forms": 0},
    "pilots": [{"pilot": 1, "label": "pilot-1", "generations": 0}],
}

PILOT_USED = {
    "generated_at": "2027-01-12T10:00:00+00:00",
    "summary": {
        "pilots": 5,
        "active_pilots": 4,
        "entry_forms": 4,
        "exit_forms": 3,
        "median_minutes_per_story_before": 45,
        "median_minutes_to_first_approved_story": 12,
        "mean_share_of_sections_edited": 0.3,
        "mean_rating_by_module": {"story": 4.3, "rag": None, "metrics": 3.5, "evals": None},
        "would_use_again": {"yes": 2, "maybe": 1, "no": 0},
        "generations": 120,
        "decisions": 9,
        "cost_usd": 0.31,
    },
    "pilots": [{"pilot": 1, "label": "pilot-1", "generations": 40}],
}

ADR_TEXT = (
    "# ADR-016: Demo limits — 10 per IP per hour\n\n## Status\n\nAccepted — 2026-12-20\n\n"
    "Supersedes: the limits of ADR-007 (and the value restated in ADR-010). "
    "Superseded by: none. Every other guard of ADR-007 stands.\n\n## Decision\n"
)


def make(pilot=None, metrics=METRICS, history=HISTORY):
    adrs = [build.parse_adr(ADR_TEXT, "ADR-016-demo-limits.md")]
    reports = [("Mini-eval: Haiku 5.5 vs Sonnet 5", "2026-12-haiku55-vs-sonnet5.md")]
    return build.build(adrs, history, reports, metrics, pilot, build.parse_narrative(NARRATIVE))


# --- ADRs --------------------------------------------------------------------


def test_parse_adr_reads_number_date_and_supersessions():
    adr = build.parse_adr(ADR_TEXT, "ADR-016-demo-limits.md")
    assert adr is not None
    assert (adr.number, adr.status, adr.date) == ("016", "Accepted", "2026-12-20")
    assert adr.supersedes == ("ADR-007", "ADR-010")
    # "Every other guard of ADR-007 stands" is not a supersession.
    assert adr.superseded_by == ()


def test_superseded_by_is_filled_from_newer_adrs():
    old = build.parse_adr(
        "# ADR-007: Free hosting\n\n## Status\n\nAccepted — 2026-10-05\n\n"
        "Supersedes: none. Superseded by: none.\n",
        "ADR-007.md",
    )
    new = build.parse_adr(ADR_TEXT, "ADR-016.md")
    linked = build.link_supersessions([old, new])
    assert linked[0].superseded_by == ("ADR-016",)
    assert linked[1].superseded_by == ()


def test_the_repository_adrs_all_parse_with_a_date():
    adrs = build.load_adrs()
    assert len(adrs) >= 16
    assert all(adr.date for adr in adrs), [a.number for a in adrs if not a.date]
    assert "003" not in {adr.number for adr in adrs}  # reserved, not written


# --- The rule: every number has its source -----------------------------------


def test_the_built_case_has_a_source_next_to_every_number():
    assert build.check_sources(make()) == []


@pytest.mark.parametrize(
    "line",
    [
        "The demo costs US$0.0013 per story.",
        "Sonnet was cut off in 7 of 10 generations.",
        "The judge scored 4.68 on average.",
        "Latency was 8.3 s at p95.",
        "Half of the questions (50%) were not found.",
        "It took 12 minutes.",
    ],
)
def test_a_number_without_a_source_is_refused(line):
    assert build.check_sources(f"## 1. Problem\n\n{line}\n") != []
    assert build.check_sources(f"{line} _(source: report)_\n") == []


@pytest.mark.parametrize(
    "line",
    [
        "Decided in ADR-016 on 2026-12-20, delivered in F9-S2 (US-092, PR #131).",
        "The prompt `user_story_v3` runs on `claude-haiku-5-5` and Haiku 5.5.",
        "## 10. Next steps",
    ],
)
def test_ids_dates_and_versions_are_not_metrics(line):
    assert build.check_sources(line + "\n") == []


def test_table_rows_pass_only_when_the_table_has_a_source_column():
    with_source = "| Metric | Value | Source |\n|---|---|---|\n| Cost | US$0.01 | snapshot |\n"
    without = "| Metric | Value |\n|---|---|\n| Cost | US$0.01 |\n"
    assert build.check_sources(with_source) == []
    assert build.check_sources(without) != []


def test_the_build_refuses_to_write_a_case_that_breaks_the_rule(tmp_path):
    narrative = tmp_path / "narrative.md"
    narrative.write_text(
        NARRATIVE.replace("POs write a lot.", "POs spend 40% of the week writing."),
        encoding="utf-8",
    )
    out = tmp_path / "case.md"
    code = build.main(
        [
            "--narrative",
            str(narrative),
            "--out",
            str(out),
            "--metrics",
            str(tmp_path / "none.json"),
            "--pilot",
            str(tmp_path / "none.json"),
        ]
    )
    assert code == 1
    assert not out.exists()


# --- Limitations -------------------------------------------------------------


def test_the_case_lists_at_least_three_limitations():
    assert build.count_limitations(make()) >= 3


def test_fewer_than_three_limitations_fail_verification():
    case = make().replace("- Three.\n", "").replace("- Two.\n", "")
    assert any("limitations" in p for p in build.verify(case))


def test_a_narrative_section_missing_is_an_error():
    with pytest.raises(ValueError, match="limitations"):
        build.parse_narrative(NARRATIVE.replace("## limitations", "## other"))


# --- Pilot -------------------------------------------------------------------


@pytest.mark.parametrize("pilot", [None, PILOT_EMPTY])
def test_the_pilot_section_is_pending_without_usage(pilot):
    case = make(pilot=pilot)
    section = case.split("## 7. Pilot", 1)[1].split("## 8.", 1)[0]
    assert "**Pending.**" in section
    # No number before there is data; the only digits are the session id and the end date.
    plain = section.replace("F9-S1", "").replace(build.PILOT_END, "")
    assert not any(ch.isdigit() for ch in plain)
    assert "pilot pending" in case
    assert any("Run the pilot" in line for line in case.splitlines())


@pytest.mark.parametrize("pilot", [None, PILOT_EMPTY, "used"])
def test_the_pilot_section_says_who_the_pilot_is_in_both_states(pilot):
    case = make(pilot=PILOT_USED if pilot == "used" else pilot)
    section = case.split("## 7. Pilot", 1)[1].split("## 8.", 1)[0]
    assert "one person: the author of this project" in section
    assert f"until {build.PILOT_END}" in section
    assert "not adoption" in section
    assert "three pilots" not in case  # the old rule (before 2026-12-21)


def test_the_pilot_section_shows_aggregates_only_never_a_pilot_row():
    case = make(pilot=PILOT_USED)
    section = case.split("## 7. Pilot", 1)[1].split("## 8.", 1)[0]
    assert "**Pending.**" not in section
    assert "| Median minutes to the first approved story | 12 |" in section
    assert "2 / 1 / 0" in section
    assert "| Mean usefulness, User Story Generator (1–5, exit form) | 4.3 |" in section
    assert "| Mean usefulness, Metrics & costs (1–5, exit form) | 3.5 |" in section
    assert "Evals (1–5" not in section  # not rated: no row
    assert "pilot-1" not in case  # the per-pilot rows are never read
    assert build.check_sources(case) == []


# --- Evals, metrics and next steps -------------------------------------------


def test_evals_show_main_criteria_and_modules_without_a_run():
    case = make()
    assert "assumptions marked 4.76; testable criteria 4.57" in case
    assert "evidence grounded" not in case  # not a main criterion
    assert "22 cases (1 error, 0 schema failures)" in case
    assert "Modules without an accepted judged run: RAG context, Feedback" in case


def test_metrics_come_from_the_snapshot_with_its_date():
    case = make()
    assert "| story (demo): cost per generation | US$0.0013 |" in case
    assert "| story (demo): latency p50 / p95 | 8.3 s / 8.3 s |" in case
    assert "`/api/metrics` snapshot of 2026-12-21" in case


def test_without_a_snapshot_the_case_says_so():
    case = make(metrics=None)
    assert "No `/api/metrics` snapshot was found" in case
    assert build.check_sources(case) == []


def test_next_steps_are_derived_from_the_data():
    steps = make().split("## 10.", 1)[1]
    assert "Run the first judged eval for RAG context" in steps
    assert "Run the first judged eval for User stories" not in steps
    assert "0 useful / not useful votes" in steps
    # Two RAG questions are too few to call the threshold into question.
    assert "RAG threshold" not in steps
    many = {**METRICS, "rag": {"questions": 40, "not_found_rate": 0.5}}
    assert "RAG threshold" in make(metrics=many).split("## 10.", 1)[1]


# --- The committed files -----------------------------------------------------


def test_the_committed_case_study_follows_the_rule():
    text = build.OUT.read_text(encoding="utf-8")
    assert build.verify(text) == []
    for number in range(1, 11):
        assert f"\n## {number}. " in text


def test_the_committed_narrative_parses():
    narrative = build.parse_narrative(build.NARRATIVE.read_text(encoding="utf-8"))
    assert set(build.NARRATIVE_KEYS) <= set(narrative)


def test_the_committed_metrics_snapshot_has_no_user_text():
    data = json.loads(build.METRICS.read_text(encoding="utf-8"))
    allowed = {
        "generated_at",
        "window_days",
        "modules",
        "errors",
        "demo_credit",
        "adoption",
        "rag",
        "votes",
        "demo_model",
        "daily_generation_quota",
        "prices",
    }
    assert set(data) <= allowed
