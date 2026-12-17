"""Ranking, sugestao e justificativa com banco (F4-S2, US-066).

Rodam com TEST_DATABASE_URL (na CI, o container pgvector); sem ela, sao
pulados. O modelo e falso: nada sai para a rede."""

import logging

import pytest
from fastapi.testclient import TestClient

from app.db import Database
from tests import test_backlog_api as base
from tests.test_backlog_ai import GOOD as GOOD_WITH_THEME
from tests.test_backlog_ai import SUGGESTION, completion, rationale_payload
from tests.test_backlog_api import add, url
from tests.test_feedback_themes_api import create
from tests.test_opportunity_story_api import Env

# Os mesmos fixtures dos testes do backlog (banco, modelo falso, limites).
env = base.env
client = base.client


def three_items(client: TestClient, workspace_id: str, token: dict[str, str]) -> dict[str, str]:
    """a 640, c 105, b 36 (RICE sem risco)."""
    a = add(
        client,
        workspace_id,
        token,
        title="Faster login",
        reach=800,
        impact=2,
        confidence=80,
        effort=2,
    )
    b = add(
        client,
        workspace_id,
        token,
        title="SSO for teams",
        reach=120,
        impact=3,
        confidence=50,
        effort=5,
    )
    c = add(
        client,
        workspace_id,
        token,
        title="Dark mode",
        reach=300,
        impact=0.5,
        confidence=70,
        effort=1,
    )
    return {"a": a["item_id"], "b": b["item_id"], "c": c["item_id"]}


PLAIN = {"model": "rice", "risk_penalty": False, "dependencies_block": False}

# Aqui os itens nao tem oportunidade ligada: o "theme with 42 rows" do texto
# dos testes sem banco nao esta na tabela, e a conferencia o recusaria.
GOOD = dict(
    GOOD_WITH_THEME,
    R1="#1: Reach 800, Impact 2, Confidence 80% and Effort 2 give the top score, 640.",
)


def test_a_number_from_evidence_that_is_not_linked_is_refused(client: TestClient, env: Env) -> None:
    workspace_id, token = create(client)
    three_items(client, workspace_id, token)
    env.provider.complete.side_effect = None
    env.provider.complete.return_value = completion(rationale_payload(GOOD_WITH_THEME))
    body = client.post(url(workspace_id, "/ranking/rationale"), json=PLAIN, headers=token).json()
    first = body["rows"][0]["rationale"]
    assert first["verified"] is False
    assert "cited 42, which is not in the table" in first["problems"]


def test_ranking_is_computed_in_code_without_a_model_call(client: TestClient, env: Env) -> None:
    workspace_id, token = create(client)
    ids = three_items(client, workspace_id, token)
    add(client, workspace_id, token, title="Unestimated")
    env.provider.complete.reset_mock()

    response = client.get(url(workspace_id, "/ranking?risk_penalty=false"), headers=token)

    assert response.status_code == 200, response.text
    body = response.json()
    assert [r["item_id"] for r in body["rows"][:3]] == [ids["a"], ids["c"], ids["b"]]
    assert [r["position"] for r in body["rows"]] == [1, 2, 3, None]
    assert body["rows"][0]["score"] == 640
    assert body["rows"][0]["explanation"].startswith("RICE = Reach 800 × Impact 2")
    assert body["rows"][3]["missing"] == ["Reach", "Impact", "Confidence", "Effort"]
    assert body["rationale"] is None
    env.provider.complete.assert_not_called()


def test_ranking_options_change_the_order(client: TestClient) -> None:
    workspace_id, token = create(client)
    ids = three_items(client, workspace_id, token)
    # Faster login fica high risk: 640 x 0,25 = 160, ainda primeiro; com 0,1 = 64 cai.
    client.patch(url(workspace_id, f"/{ids['a']}"), json={"risk": "high"}, headers=token)
    rows = client.get(url(workspace_id, "/ranking?risk_high=0.1"), headers=token).json()["rows"]
    assert [r["item_id"] for r in rows] == [ids["c"], ids["a"], ids["b"]]
    assert rows[1]["risk_multiplier"] == 0.1
    # Dependencia: Faster login depende de SSO -> so entra depois dele. Dark
    # mode (105) ja estava liberado e tem score maior que SSO (36).
    client.patch(
        url(workspace_id, f"/{ids['a']}"), json={"dependencies": [ids["b"]]}, headers=token
    )
    rows = client.get(url(workspace_id, "/ranking?risk_penalty=false"), headers=token).json()[
        "rows"
    ]
    assert [r["item_id"] for r in rows] == [ids["c"], ids["b"], ids["a"]]
    assert rows[2]["held_back"] is True and rows[2]["waits_for"] == [ids["b"]]
    bad = client.get(url(workspace_id, "/ranking?model=moscow"), headers=token)
    assert bad.status_code == 422


def test_wsjf_inputs_are_stored_and_ranked(client: TestClient) -> None:
    workspace_id, token = create(client)
    item = add(
        client,
        workspace_id,
        token,
        title="Audit log",
        business_value=8,
        time_criticality=5,
        risk_reduction=3,
        effort=2,
    )
    assert item["provenance"]["business_value"] == "human"
    rows = client.get(url(workspace_id, "/ranking?model=wsjf"), headers=token).json()["rows"]
    assert rows[0]["score"] == 8 and rows[0]["inputs"]["business_value"] == 8
    bad = client.post(url(workspace_id), json={"title": "x", "business_value": 4}, headers=token)
    assert bad.status_code == 422
    imported = client.post(
        url(workspace_id, "/import"),
        json={"content": "title,business_value,time_criticality,rr_oe,effort\nX,13,8,1,4\n"},
        headers=token,
    )
    assert imported.status_code == 201, imported.text
    assert imported.json()["items"][0]["risk_reduction"] == 1


def test_gherkin_rationale_quotes_the_real_numbers(
    client: TestClient, env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app")
    # Given three items with confirmed RICE inputs
    workspace_id, token = create(client)
    ids = three_items(client, workspace_id, token)
    env.provider.complete.side_effect = None
    env.provider.complete.return_value = completion(rationale_payload(GOOD))

    # When the ranking is generated
    response = client.post(url(workspace_id, "/ranking/rationale"), json=PLAIN, headers=token)

    # Then each item has a rationale that quotes its own R, I, C and E
    assert response.status_code == 200, response.text
    body = response.json()
    assert env.provider.complete.call_count == 1
    by_id = {r["item_id"]: r for r in body["rows"]}
    assert by_id[ids["a"]]["rationale"] == {"text": GOOD["R1"], "verified": True, "problems": []}
    assert all(r["rationale"]["verified"] for r in body["rows"])
    assert body["rationale"]["stale"] is False and body["rationale"]["discarded"] == 0
    # A justificativa guardada volta no GET com a mesma regra...
    again = client.get(
        url(workspace_id, "/ranking?risk_penalty=false&dependencies_block=false"), headers=token
    ).json()
    assert again["rationale"]["stale"] is False
    # ... e fica desatualizada quando uma entrada muda.
    client.patch(url(workspace_id, f"/{ids['c']}"), json={"effort": 2}, headers=token)
    stale = client.get(
        url(workspace_id, "/ranking?risk_penalty=false&dependencies_block=false"), headers=token
    ).json()
    assert stale["rationale"]["stale"] is True
    # O log tem contagens, nao titulos nem paragrafos.
    assert "backlog rationale" in caplog.text and "verified=3" in caplog.text
    assert "Faster login" not in caplog.text and "Login fails" not in caplog.text


def test_gherkin_rationale_with_wrong_numbers_is_discarded(client: TestClient, env: Env) -> None:
    workspace_id, token = create(client)
    ids = three_items(client, workspace_id, token)
    wrong = dict(GOOD, R2="#2: Reach 300, Impact 0.5, Confidence 70%, Effort 1, beats 999.")
    env.provider.complete.side_effect = [
        completion(rationale_payload(wrong)),
        completion(rationale_payload({"R2": wrong["R2"]})),
    ]
    body = client.post(url(workspace_id, "/ranking/rationale"), json=PLAIN, headers=token).json()
    # And any rationale whose numbers do not match the table is discarded
    assert env.provider.complete.call_count == 2
    by_id = {r["item_id"]: r for r in body["rows"]}
    assert by_id[ids["c"]]["rationale"]["verified"] is False
    assert by_id[ids["c"]]["rationale"]["text"] is None
    assert "cited 999, which is not in the table" in by_id[ids["c"]]["rationale"]["problems"]
    # A conta do codigo continua la.
    assert by_id[ids["c"]]["explanation"].startswith("RICE = Reach 300")
    assert body["rationale"]["discarded"] == 1 and body["rationale"]["retried"] is True


def test_rationale_with_nothing_ranked_does_not_call_the_model(
    client: TestClient, env: Env
) -> None:
    workspace_id, token = create(client)
    add(client, workspace_id, token, title="Unestimated")
    env.provider.complete.reset_mock()
    response = client.post(url(workspace_id, "/ranking/rationale"), json=PLAIN, headers=token)
    assert response.status_code == 422
    env.provider.complete.assert_not_called()
    assert env.rate_limit.remaining("testclient") == env.rate_limit.limit


def test_gherkin_ai_suggestion_is_not_a_confirmation(client: TestClient, env: Env) -> None:
    workspace_id, token = create(client)
    item = add(client, workspace_id, token, title="Faster dashboard", reach=500)
    env.provider.complete.side_effect = None
    env.provider.complete.return_value = completion(SUGGESTION)

    # When the AI suggests an Impact value
    response = client.post(url(workspace_id, f"/{item['item_id']}/suggest"), headers=token)

    # Then the value is shown as "AI suggested" until the user confirms it
    assert response.status_code == 200, response.text
    got = response.json()["item"]
    assert got["impact"] == 2 and got["provenance"]["impact"] == "ai_suggested"
    assert got["confidence"] == 80 and got["provenance"]["confidence"] == "ai_suggested"
    # The human's Reach is never overwritten.
    assert got["reach"] == 500 and got["provenance"]["reach"] == "human"
    assert got["suggestions"]["reach"]["applied"] is False
    assert got["suggestions"]["reach"]["kept"] == "human"
    assert got["suggestions"]["impact"]["reason"] == "Customers describe being blocked."
    # Reenviar o mesmo valor no formulario nao confirma.
    client.patch(url(workspace_id, f"/{item['item_id']}"), json={"impact": 2}, headers=token)
    listed = client.get(url(workspace_id), headers=token).json()["items"][0]
    assert listed["provenance"]["impact"] == "ai_suggested"
    # Confirmar passa a "human".
    confirmed = client.post(
        url(workspace_id, f"/{item['item_id']}/confirm"),
        json={"fields": ["impact"]},
        headers=token,
    ).json()["item"]
    assert confirmed["provenance"]["impact"] == "human"
    assert confirmed["provenance"]["confidence"] == "ai_suggested"
    assert confirmed["suggestions"]["impact"]["confirmed"] is True
    # Editar a Confidence para outro valor tira a sugestao dela.
    edited = client.patch(
        url(workspace_id, f"/{item['item_id']}"), json={"confidence": 60}, headers=token
    ).json()["item"]
    assert edited["provenance"]["confidence"] == "human"
    assert "confidence" not in edited["suggestions"]


def test_suggest_again_only_touches_fields_still_suggested(client: TestClient, env: Env) -> None:
    workspace_id, token = create(client)
    item = add(client, workspace_id, token, title="Faster dashboard")
    env.provider.complete.side_effect = None
    env.provider.complete.return_value = completion(SUGGESTION)
    client.post(url(workspace_id, f"/{item['item_id']}/suggest"), headers=token)
    client.post(
        url(workspace_id, f"/{item['item_id']}/confirm"),
        json={"fields": ["reach"]},
        headers=token,
    )
    env.provider.complete.return_value = completion({**SUGGESTION, "reach": 50, "impact": "low"})
    got = client.post(url(workspace_id, f"/{item['item_id']}/suggest"), headers=token).json()[
        "item"
    ]
    assert got["reach"] == 800 and got["provenance"]["reach"] == "human"
    assert got["impact"] == 0.5 and got["provenance"]["impact"] == "ai_suggested"


def test_suggest_with_every_field_owned_does_not_call_the_model(
    client: TestClient, env: Env
) -> None:
    workspace_id, token = create(client)
    item = add(client, workspace_id, token, title="X", reach=1, impact=1, confidence=50)
    env.provider.complete.reset_mock()
    response = client.post(url(workspace_id, f"/{item['item_id']}/suggest"), headers=token)
    assert response.status_code == 409
    env.provider.complete.assert_not_called()


def test_suggest_sends_linked_feedback_rows_and_stays_out_of_the_log(
    client: TestClient, env: Env, pg: Database, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app")
    workspace_id, token = create(client)
    client.post(
        f"/api/workspaces/{workspace_id}/feedback/import",
        json={"format": "paste", "content": "The dashboard takes thirty seconds to load"},
        headers=token,
    )
    with pg.connect() as conn:
        row_id = conn.execute(
            "SELECT id FROM feedback_items WHERE workspace_id = %s", (workspace_id,)
        ).fetchone()[0]
    item = add(
        client,
        workspace_id,
        token,
        title="Faster dashboard",
        evidence=[{"kind": "feedback", "ref": str(row_id), "label": "Feedback row 1"}],
    )
    env.provider.complete.side_effect = None
    env.provider.complete.return_value = completion(SUGGESTION)
    response = client.post(url(workspace_id, f"/{item['item_id']}/suggest"), headers=token)
    assert response.status_code == 200, response.text
    message = env.provider.complete.call_args.kwargs["messages"][0]["content"]
    assert "The dashboard takes thirty seconds to load" in message
    assert "feedback_rows=1" in caplog.text
    assert "thirty seconds" not in caplog.text and "Faster dashboard" not in caplog.text


def test_other_workspace_cannot_suggest_or_confirm(client: TestClient, env: Env) -> None:
    workspace_id, token = create(client)
    item = add(client, workspace_id, token, title="Mine")
    other_id, other_token = create(client)
    env.provider.complete.reset_mock()
    for path, body in (("/suggest", None), ("/confirm", {"fields": ["reach"]})):
        response = client.post(
            url(other_id, f"/{item['item_id']}{path}"), json=body, headers=other_token
        )
        assert response.status_code == 404
    env.provider.complete.assert_not_called()
