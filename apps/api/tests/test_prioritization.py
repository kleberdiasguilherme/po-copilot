"""Modelos de priorizacao (F4-S2, US-066): funcoes puras, testes de tabela."""

import pytest

from app.prioritization import (
    ItemInputs,
    PriorityConfig,
    RiskMultipliers,
    base_score,
    explain,
    format_number,
    missing_inputs,
    rank,
    rice_score,
    wsjf_score,
)

PLAIN = PriorityConfig(risk_penalty=False, dependencies_block=False)


@pytest.mark.parametrize(
    ("reach", "impact", "confidence", "effort", "expected"),
    [
        (800, 2, 80, 2, 640.0),
        (1000, 3, 100, 1, 3000.0),
        (120, 0.25, 50, 5, 3.0),
        (0, 3, 100, 1, 0.0),
        (500, 1, 0, 2, 0.0),
        (300, 0.5, 70, 0.5, 210.0),
        (10, 1, 33, 3, 1.1),
    ],
)
def test_rice_table(
    reach: float, impact: float, confidence: float, effort: float, expected: float
) -> None:
    assert rice_score(reach, impact, confidence, effort) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("bv", "tc", "rr", "effort", "expected"),
    [
        (8, 5, 3, 2, 8.0),
        (20, 20, 20, 1, 60.0),
        (1, 1, 1, 3, 1.0),
        (13, 8, 1, 4, 5.5),
    ],
)
def test_wsjf_table(bv: float, tc: float, rr: float, effort: float, expected: float) -> None:
    assert wsjf_score(bv, tc, rr, effort) == pytest.approx(expected)


@pytest.mark.parametrize("effort", [0, -1])
def test_scores_refuse_zero_effort(effort: float) -> None:
    with pytest.raises(ValueError):
        rice_score(1, 1, 1, effort)
    with pytest.raises(ValueError):
        wsjf_score(1, 1, 1, effort)


def item(item_id: str, **kw: object) -> ItemInputs:
    defaults: dict[str, object] = {
        "title": item_id.upper(),
        "reach": 100,
        "impact": 1,
        "confidence": 100,
        "effort": 1,
    }
    defaults.update(kw)
    return ItemInputs(item_id=item_id, **defaults)  # type: ignore[arg-type]


def order(items: list[ItemInputs], config: PriorityConfig = PLAIN) -> list[str]:
    return [r.item_id for r in rank(items, config).ranked]


@pytest.mark.parametrize(
    ("items", "expected"),
    [
        # Maior score primeiro.
        ([item("a", reach=100), item("b", reach=300), item("c", reach=200)], ["b", "c", "a"]),
        # Esforco menor sobe.
        ([item("a", effort=4), item("b", effort=1)], ["b", "a"]),
        # Empate: titulo, depois id.
        ([item("b", title="Zeta"), item("a", title="Alpha")], ["a", "b"]),
        ([item("b", title="Same"), item("a", title="Same")], ["a", "b"]),
        # Empate com ruido de ponto flutuante continua empate (ordem por titulo).
        (
            [
                item("x", title="B", reach=0.1 + 0.2, effort=1),
                item("y", title="A", reach=0.3, effort=1),
            ],
            ["y", "x"],
        ),
    ],
)
def test_rank_order_table(items: list[ItemInputs], expected: list[str]) -> None:
    assert order(items) == expected


def test_items_without_inputs_or_closed_stay_out_of_the_ranking() -> None:
    ranking = rank(
        [
            item("a"),
            item("b", impact=None, effort=None),
            item("c", status="done", reach=99999),
            item("d", status="dropped"),
            item("e", status="in_progress", reach=50),
        ],
        PLAIN,
    )
    assert [r.item_id for r in ranking.ranked] == ["a", "e"]
    rest = {r.item_id: r for r in ranking.rows if r.position is None}
    assert rest["b"].missing == ["Impact", "Effort"]
    assert rest["c"].excluded == "done" and rest["d"].excluded == "dropped"
    # Sem entradas antes dos fechados.
    assert [r.item_id for r in ranking.rows] == ["a", "e", "b", "c", "d"]


@pytest.mark.parametrize(
    ("risk", "multipliers", "expected"),
    [
        (None, RiskMultipliers(), 100.0),
        ("low", RiskMultipliers(), 100.0),
        ("medium", RiskMultipliers(), 80.0),
        ("high", RiskMultipliers(), 60.0),
        ("high", RiskMultipliers(high=0.25), 25.0),
        ("medium", RiskMultipliers(medium=1), 100.0),
    ],
)
def test_risk_penalty_table(
    risk: str | None, multipliers: RiskMultipliers, expected: float
) -> None:
    config = PriorityConfig(risk_multipliers=multipliers, dependencies_block=False)
    row = rank([item("a", risk=risk)], config).ranked[0]
    assert row.base_score == 100.0
    assert row.score == pytest.approx(expected)


def test_risk_penalty_can_change_the_order_and_can_be_turned_off() -> None:
    items = [item("risky", reach=150, risk="high"), item("safe", reach=100, risk="low")]
    assert order(items, PriorityConfig(dependencies_block=False)) == ["safe", "risky"]
    assert order(items, PLAIN) == ["risky", "safe"]


def test_dependency_blocks_until_its_dependency_is_placed() -> None:
    items = [
        item("child", reach=900, dependencies=["parent"]),
        item("parent", reach=100),
        item("other", reach=500),
    ]
    blocked = rank(items, PriorityConfig(risk_penalty=False))
    assert [r.item_id for r in blocked.ranked] == ["other", "parent", "child"]
    rows = {r.item_id: r for r in blocked.ranked}
    assert rows["child"].held_back and rows["child"].waits_for == ["parent"]
    assert not rows["other"].held_back
    # Sem a regra, so o score conta, e a dependencia continua informada.
    free = rank(items, PLAIN)
    assert [r.item_id for r in free.ranked] == ["child", "other", "parent"]
    assert free.ranked[0].waits_for == ["parent"] and not free.ranked[0].held_back


def test_done_dependency_does_not_block() -> None:
    items = [item("child", reach=900, dependencies=["parent"]), item("parent", status="done")]
    ranking = rank(items, PriorityConfig())
    assert ranking.ranked[0].item_id == "child"
    assert ranking.ranked[0].waits_for == []


def test_dependency_on_unscored_item_goes_to_the_end() -> None:
    items = [
        item("child", reach=900, dependencies=["todo"]),
        item("todo", effort=None),
        item("low", reach=10),
    ]
    ranking = rank(items, PriorityConfig())
    assert [r.item_id for r in ranking.ranked] == ["low", "child"]


def test_dependency_chain_keeps_order() -> None:
    items = [
        item("c", reach=900, dependencies=["b"]),
        item("b", reach=50, dependencies=["a"]),
        item("a", reach=10),
    ]
    assert order(items, PriorityConfig()) == ["a", "b", "c"]


def test_wsjf_uses_its_own_inputs() -> None:
    config = PriorityConfig(model="wsjf", risk_penalty=False)
    items = [
        item("a", business_value=8, time_criticality=5, risk_reduction=3, effort=2),
        item("b", business_value=20, time_criticality=1, risk_reduction=1, effort=1),
        item("c"),  # sem entradas WSJF
    ]
    ranking = rank(items, config)
    assert [r.item_id for r in ranking.ranked] == ["b", "a"]
    assert ranking.ranked[0].score == 22.0
    assert missing_inputs(items[2], "wsjf") == [
        "Business value",
        "Time criticality",
        "Risk reduction",
    ]
    assert base_score(items[2], "rice") == 100.0


@pytest.mark.parametrize(
    ("value", "text"),
    [(800, "800"), (0.25, "0.25"), (213.3333, "213.33"), (1200.0, "1200"), (2.50, "2.5")],
)
def test_format_number(value: float, text: str) -> None:
    assert format_number(value) == text


def test_explain_writes_the_arithmetic() -> None:
    items = [
        item(
            "a", title="Faster login", reach=800, impact=2, confidence=80, effort=2, risk="medium"
        ),
        item("b", title="SSO", dependencies=["a"]),
    ]
    config = PriorityConfig()
    ranking = rank(items, config)
    titles = {"a": "Faster login", "b": "SSO"}
    first = ranking.ranked[0]
    assert explain(first, config, titles) == (
        "RICE = Reach 800 × Impact 2 × Confidence 80% ÷ Effort 2 = 640; × 0.8 for its risk = 512."
    )
    assert explain(ranking.ranked[1], config, titles).endswith(
        "Placed after “Faster login”, which it depends on."
    )
    unscored = rank([item("c", effort=None)], config).rows[0]
    assert explain(unscored, config, {}) == "Not ranked: fill in Effort."
