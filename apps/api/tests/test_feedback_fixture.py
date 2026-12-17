"""The synthetic feedback dataset (US-060) matches its README.

The F3 eval scores the synthesizer against the answer key, so the key, the CSV
and the volumes documented in the README must agree. No database, no API.
"""

import csv
import re
from collections import Counter, defaultdict
from pathlib import Path

import pytest

FIXTURE_DIR = Path(__file__).resolve().parents[3] / "evals" / "fixtures" / "feedback"
DATASET = FIXTURE_DIR / "saas_feedback_synthetic.csv"
LABELS = FIXTURE_DIR / "saas_feedback_labels.csv"
README = FIXTURE_DIR / "README.md"

THEMES = [f"T{n}" for n in range(1, 9)]
PT_WORDS = {"não", "para", "com", "do", "da", "de", "está", "muito"}


def _read(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


@pytest.fixture(scope="module")
def dataset() -> tuple[list[str], list[dict[str, str]]]:
    return _read(DATASET)


@pytest.fixture(scope="module")
def rows(dataset) -> list[dict[str, str]]:
    labels = {row["id"]: row for row in _read(LABELS)[1]}
    out = []
    for row in dataset[1]:
        key = labels[row["id"]]
        out.append({**row, "label": key["label"], "duplicate_of": key["duplicate_of"]})
    return out


@pytest.fixture(scope="module")
def readme_table() -> dict[str, dict[str, int]]:
    """Rows of the "Planted themes" table: key -> rows, duplicates, oct, nov."""
    table = {}
    for line in README.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 8 and (cells[0] in THEMES or cells[0] in {"other", "noise"}):
            table[cells[0]] = {
                "rows": int(cells[2]),
                "dup": int(cells[3]),
                "oct": int(cells[4]),
                "nov": int(cells[5]),
            }
    return table


def test_columns_and_ids(dataset):
    header, data = dataset
    assert header == ["id", "date", "source", "segment", "nps_score", "text"]
    assert len(data) == 300
    assert [r["id"] for r in data] == [f"FB-{n:04d}" for n in range(1, 301)]


def test_answer_key_is_aligned_and_complete():
    header, key = _read(LABELS)
    assert header == ["id", "label", "duplicate_of"]
    assert [r["id"] for r in key] == [f"FB-{n:04d}" for n in range(1, 301)]
    assert {r["label"] for r in key} == {*THEMES, "other", "noise"}


def test_field_values(rows):
    dates = [r["date"] for r in rows]
    assert dates == sorted(dates)
    assert dates[0] >= "2026-10-01" and dates[-1] <= "2026-11-30"
    for row in rows:
        assert re.fullmatch(r"2026-1[01]-\d{2}", row["date"])
        assert row["source"] in {"ticket", "nps", "review"}
        assert row["segment"] in {"smb", "mid-market", "enterprise"}
        assert row["text"].strip()
        if row["source"] == "nps":
            assert 0 <= int(row["nps_score"]) <= 10
        else:
            assert row["nps_score"] == ""


def test_volumes_match_readme(rows, readme_table):
    assert set(readme_table) == {*THEMES, "other", "noise"}
    stats: dict[str, Counter] = defaultdict(Counter)
    for row in rows:
        s = stats[row["label"]]
        s["rows"] += 1
        s["dup"] += bool(row["duplicate_of"])
        s["nov" if row["date"].startswith("2026-11") else "oct"] += 1
    for label, documented in readme_table.items():
        actual = {k: stats[label][k] for k in ("rows", "dup", "oct", "nov")}
        assert actual == documented, label
    assert sum(v["rows"] for v in readme_table.values()) == 300


def test_themes_have_different_volumes_and_both_languages(rows):
    volumes = Counter(r["label"] for r in rows)
    ordered = [volumes[t] for t in THEMES]
    assert ordered == sorted(ordered, reverse=True)
    assert len(set(ordered)) == len(ordered)
    for theme in THEMES:
        texts = [r["text"] for r in rows if r["label"] == theme]
        portuguese = [t for t in texts if PT_WORDS & set(re.findall(r"\w+", t.lower()))]
        assert portuguese and len(portuguese) < len(texts), theme


def test_weak_hypothesis_theme_has_a_single_source(rows):
    assert {r["source"] for r in rows if r["label"] == "T8"} == {"review"}
    for theme in THEMES[:-1]:
        assert len({r["source"] for r in rows if r["label"] == theme}) >= 2, theme


def test_duplicates_point_to_an_identical_original(rows):
    by_id = {r["id"]: r for r in rows}
    for row in rows:
        if not row["duplicate_of"]:
            continue
        original = by_id[row["duplicate_of"]]
        assert not original["duplicate_of"]
        assert original["id"] < row["id"]
        for field in ("text", "label", "source", "segment"):
            assert row[field] == original[field], (row["id"], field)
    # Outside the noise, every repeated text is marked, except its first row.
    repeated = Counter(r["text"] for r in rows if r["label"] != "noise")
    for text, count in repeated.items():
        group = [r for r in rows if r["text"] == text]
        assert sum(not r["duplicate_of"] for r in group) == 1, text
        assert len(group) == count


def test_no_personal_data(rows):
    email = re.compile(r"\S+@\S+")
    phone = re.compile(r"\d[\d\s().-]{7,}\d")
    for row in rows:
        assert not email.search(row["text"]), row["id"]
        assert not phone.search(row["text"]), row["id"]
