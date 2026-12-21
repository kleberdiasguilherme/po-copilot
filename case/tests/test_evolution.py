"""The /evolution data (correction of 21/12). No network, no git history needed:
CI checks out one commit, so the committed JSON is checked, not rebuilt."""

from __future__ import annotations

import json

from case import build, evolution

DATA = json.loads(evolution.OUT.read_text(encoding="utf-8"))


def test_parse_merge_reads_phase_stories_and_pr():
    merge = evolution.parse_merge(
        "2026-12-17\tfeat(F5): objectives, metrics and a Now/Next/Later roadmap "
        "as a view of the backlog (US-070, US-071) (#93)"
    )
    assert merge == {
        "number": 93,
        "date": "2026-12-17",
        "phase": "F5",
        "title": "objectives, metrics and a Now/Next/Later roadmap as a view of the backlog",
        "stories": ["US-070", "US-071"],
    }


def test_parse_merge_keeps_the_last_pr_number_and_fixes_have_no_phase():
    merge = evolution.parse_merge("2026-12-21\tfix: corrections of 21/12 — x (#136) (#137)")
    assert merge is not None
    assert (merge["number"], merge["phase"], merge["title"]) == (
        137,
        None,
        "corrections of 21/12 — x",
    )
    assert evolution.parse_merge("2026-09-15\tdocs: align Next.js version") is None
    assert evolution.parse_merge("2026-12-16\tfeat(F0B): own key (US-045) (#44)")["phase"] == "F0B"


def test_every_story_of_the_plan_has_a_merged_pr():
    ids = [s["id"] for s in DATA["stories"]]
    expected = [f"US-{n:03d}" for n in range(evolution.FIRST_US, evolution.LAST_US + 1)]
    assert ids == expected
    assert [s["id"] for s in DATA["stories"] if not s["pr"]] == []


def test_the_committed_data_passes_its_own_check():
    assert evolution.check(DATA) == []


def test_a_story_without_pr_fails_the_check():
    data = json.loads(json.dumps(DATA))
    data["stories"][0]["pr"] = None
    assert evolution.check(data) == ["US-037 has no merged pull request"]


def test_the_committed_data_is_not_stale():
    """A new ADR, eval run or phase result must reach the page: rebuild with
    `python -m case.evolution` after changing them."""
    adrs = [f"ADR-{a.number}" for a in build.load_adrs()]
    assert [a["id"] for a in DATA["adrs"]] == adrs
    reports = [f"docs/evals/{n}" for _, n in build.load_eval_reports()]
    assert [r["file"] for r in DATA["eval_reports"]] == reports
    content = evolution.load_content()
    assert [p["id"] for p in DATA["phases"]] == [p["id"] for p in content["phases"]]
    assert DATA["state"] == content["state"]
    assert DATA["modules"] == evolution.load_modules()
    assert DATA["pilot_end"] == build.PILOT_END


def test_sessions_and_phase_status_agree():
    for phase in evolution.load_content()["phases"]:
        assert 0 <= phase["done"] <= phase["sessions"], phase["id"]
    done = sum(p["sessions_done"] for p in DATA["phases"])
    assert DATA["sessions"] == {"done": done, "total": sum(p["sessions"] for p in DATA["phases"])}
    assert {p["id"] for p in DATA["phases"] if p["status"] == "in_progress"} == {"F9"}


def test_every_text_has_both_languages():
    for phase in DATA["phases"]:
        for key in ("title", "proves", "result"):
            assert phase[key]["en"] and phase[key]["pt"], (phase["id"], key)
    for card in DATA["state"].values():
        assert card["en"] and card["pt"]
