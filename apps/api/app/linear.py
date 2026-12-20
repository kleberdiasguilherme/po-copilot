"""Exportar o pacote aprovado para o Linear (F7-S3, US-081).

Duas partes:

- O que sera criado (`issue_draft`): titulo, descricao em Markdown e labels,
  montados no codigo a partir da story APROVADA do run. A tela mostra isto na
  confirmacao, e a criacao monta de novo e confere o hash (`draft_hash`): o que
  vai para o Linear e exatamente o que o usuario viu.
- O cliente da API GraphQL do Linear (`LinearClient`), com a API key pessoal
  do usuario. A chave vem no cabecalho de cada requisicao e vive so nela: nao e
  gravada, nao vai para o log (app/log_redaction.py mascara `lin_api_...`) e
  nao volta em mensagem de erro. Os erros viram um tipo (`LinearError.kind`)
  com mensagem nossa; o texto do Linear nao e repassado.

Os campos da API foram conferidos no schema publico do SDK do Linear
(packages/sdk/src/schema.graphql): `teams`, `team(id)`, `issueLabels(filter)`,
`issueLabelCreate(input: {name, teamId})` e `issueCreate(input: {teamId,
title, description, labelIds})`; a descricao e Markdown.
"""

import hashlib
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from app.story_labels import EN, StoryLabels, story_labels

LINEAR_API_URL = "https://api.linear.app/graphql"
# O formato das API keys pessoais do Linear. Fora dele, 422 sem chamar ninguem.
KEY_FORMAT = re.compile(r"lin_api_[A-Za-z0-9_-]{4,200}")
# As labels da issue: as mesmas do CSV do Jira e do Azure (EXPORT_LABEL na web)
# mais o tipo. As que faltam no time sao criadas nele (a confirmacao avisa).
LABELS: tuple[str, ...] = ("po-copilot", "user-story")
MAX_TITLE_CHARS = 255
TIMEOUT_SECONDS = 20.0

ErrorKind = Literal[
    "invalid_token", "forbidden", "team_not_found", "rate_limited", "unavailable", "rejected"
]

# A mensagem de cada erro, nossa: nunca o texto do Linear, nunca a chave.
ERROR_DETAIL: dict[str, str] = {
    "invalid_token": (
        "Linear rejected this API key. Check that it was copied whole and was not revoked"
        " (Linear → Settings → Security & access → Personal API keys)."
    ),
    "forbidden": (
        "This Linear API key has no permission to do this. Use a key with write access"
        " to the team, or ask a Linear admin."
    ),
    "team_not_found": (
        "That Linear team was not found for this API key. Connect again and pick a team"
        " from the list."
    ),
    "rate_limited": "Linear is rate limiting this API key. Wait a minute and try again.",
    "unavailable": "Could not reach Linear. Try again in a moment.",
    "rejected": "Linear did not accept the request. Nothing was created; try again.",
}
ERROR_STATUS: dict[str, int] = {
    "invalid_token": 401,
    "forbidden": 403,
    "team_not_found": 404,
    "rate_limited": 429,
    "unavailable": 502,
    "rejected": 502,
}


class LinearError(Exception):
    """Um erro do Linear, ja classificado. A mensagem e so o tipo: o texto da
    resposta do Linear nunca entra aqui."""

    def __init__(self, kind: ErrorKind) -> None:
        super().__init__(kind)
        self.kind: ErrorKind = kind

    @property
    def detail(self) -> str:
        return ERROR_DETAIL[self.kind]

    @property
    def status_code(self) -> int:
        return ERROR_STATUS[self.kind]


def is_key_format(key: str) -> bool:
    return bool(KEY_FORMAT.fullmatch(key))


# --- O que sera criado ------------------------------------------------------------


@dataclass(frozen=True)
class IssueDraft:
    title: str
    description: str
    labels: tuple[str, ...]


def _line(text: Any) -> str:
    return " ".join(str(text or "").split())


def _source_label(source_id: str, sources: Sequence[Mapping[str, Any]]) -> str:
    """ "[S1] Refund policy", "Your description", ou so "[S1]"."""
    sid = source_id.strip()
    if sid.lower() == "description":
        return "Your description"
    match = re.fullmatch(r"[Ss](\d+)", sid)
    if match:
        index = int(match.group(1)) - 1
        if 0 <= index < len(sources):
            return f"[{sid.upper()}] {_line(sources[index].get('document_title'))}"
    return f"[{sid.upper()}]"


def _fence(body: str) -> str:
    """Uma cerca de crases maior que qualquer sequencia dentro do texto."""
    longest = max((len(m) for m in re.findall(r"`+", body)), default=0)
    return "`" * max(3, longest + 1)


def _gherkin(criteria: Sequence[Mapping[str, Any]], labels: StoryLabels = EN) -> str:
    blocks = []
    for c in criteria:
        lines = [f"{labels.scenario}: {_line(c.get('scenario'))}"]
        for keyword, key in ((labels.given, "given"), (labels.when, "when"), (labels.then, "then")):
            for i, step in enumerate(c.get(key) or []):
                lines.append(f"  {keyword if i == 0 else labels.and_} {_line(step)}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def issue_draft(story: Mapping[str, Any], sources: Sequence[Mapping[str, Any]]) -> IssueDraft:
    """A issue que o Linear vai receber, a partir da story aprovada e dos
    trechos aprovados (na ordem S1, S2...). O mesmo desenho do "Linear
    (Markdown)" da exportacao por arquivo (exports.ts): premissas e Definition
    of done como checklist, as premissas com `[confirm]` intactas, as citacoes
    ao lado das afirmacoes e um rodape Sources."""
    so_that = _line(story.get("so_that")).removesuffix(".")
    # Rotulos no idioma da story (revisao de 20/12, story_labels.py).
    labels = story_labels(story)
    blocks = [
        f"**{labels.as_a}** {_line(story.get('as_a'))}, **{labels.i_want}** "
        f"{_line(story.get('i_want'))}, **{labels.so_that}** {so_that}."
    ]
    size = story.get("size_warning") or {}
    if size.get("too_big"):
        lines = [f"> **Size warning:** {_line(size.get('reason'))}"]
        for i, split in enumerate(size.get("split_suggestion") or []):
            if i == 0:
                lines += [">", "> Suggested split:"]
            lines.append(
                f"> {i + 1}. **{_line(split.get('title'))}** — {_line(split.get('reason'))}"
            )
        blocks.append("\n".join(lines))

    cited: dict[str, str] = {}
    claims = story.get("problem_and_evidence") or []
    if claims:
        items = []
        for claim in claims:
            citation = claim.get("citation") if claim.get("kind") == "evidence" else None
            if citation and citation.get("source_id"):
                label = _source_label(str(citation["source_id"]), sources)
                cited.setdefault(str(citation["source_id"]).strip().lower(), label)
                quote = _line(citation.get("quote"))
                items.append(f'- {_line(claim.get("claim"))} — *{label}*: "{quote}"')
            else:
                items.append(f"- {_line(claim.get('claim'))}")
        blocks.append("## Problem and evidence\n\n" + "\n".join(items))

    def listing(title: str, key: str, checklist: bool) -> None:
        values = [_line(v) for v in story.get(key) or [] if _line(v)]
        if values:
            bullet = "- [ ] " if checklist else "- "
            blocks.append(f"## {title}\n\n" + "\n".join(bullet + v for v in values))

    listing("Assumptions", "assumptions", True)
    criteria = story.get("acceptance_criteria") or []
    if criteria:
        body = _gherkin(criteria, labels)
        fence = _fence(body)
        blocks.append(f"## Acceptance criteria\n\n{fence}gherkin\n{body}\n{fence}")
    listing("Definition of done", "definition_of_done", True)
    listing("Edge cases", "edge_cases", False)
    listing("Open questions", "open_questions", False)
    listing("Out of scope", "out_of_scope", False)

    metric = story.get("success_metric") or {}
    metric_lines = [
        f"- **{label}:** {_line(metric.get(key))}"
        for label, key in (
            ("Metric", "metric"),
            ("How to measure", "how_to_measure"),
            ("Baseline", "baseline"),
        )
        if _line(metric.get(key))
    ]
    if metric_lines:
        blocks.append("## Success metric\n\n" + "\n".join(metric_lines))
    if cited:
        blocks.append("---\n\n**Sources**\n\n" + "\n".join(f"- {v}" for v in cited.values()))
    blocks.append("*Created by PO Copilot after human approval.*")

    title = _line(story.get("title")) or "Untitled story"
    if len(title) > MAX_TITLE_CHARS:
        title = title[: MAX_TITLE_CHARS - 1].rstrip() + "…"
    return IssueDraft(title=title, description="\n\n".join(blocks) + "\n", labels=LABELS)


def draft_hash(draft: IssueDraft, team_id: str) -> str:
    """O hash do que foi mostrado na confirmacao, incluindo o time escolhido."""
    payload = json.dumps(
        {
            "team_id": team_id,
            "title": draft.title,
            "description": draft.description,
            "labels": list(draft.labels),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# --- O cliente ---------------------------------------------------------------------


@dataclass(frozen=True)
class Team:
    id: str
    key: str
    name: str


@dataclass(frozen=True)
class CreatedIssue:
    id: str
    identifier: str
    url: str
    title: str
    labels: tuple[str, ...]
    # As labels que nao existiam e foram criadas no time.
    created_labels: tuple[str, ...]


_TEAMS = "query Teams { teams(first: 100) { nodes { id key name } } }"
_TEAM = "query Team($id: String!) { team(id: $id) { id key name } }"
_LABELS = (
    "query Labels($names: [String!]) { issueLabels(first: 250, filter: {name: {in: $names}})"
    " { nodes { id name isGroup team { id } } } }"
)
_LABEL_CREATE = (
    "mutation LabelCreate($input: IssueLabelCreateInput!) { issueLabelCreate(input: $input)"
    " { success issueLabel { id name } } }"
)
_ISSUE_CREATE = (
    "mutation IssueCreate($input: IssueCreateInput!) { issueCreate(input: $input)"
    " { success issue { id identifier url title } } }"
)


def _classify(errors: Sequence[Any]) -> ErrorKind:
    """O tipo de erro a partir do array `errors` do GraphQL, sem repassar o texto."""
    for error in errors:
        if not isinstance(error, Mapping):
            continue
        extensions = error.get("extensions") if isinstance(error.get("extensions"), Mapping) else {}
        text = " ".join(
            str(v)
            for v in (error.get("message"), extensions.get("code"), extensions.get("type"))
            if v
        ).lower()
        if "authenticat" in text:
            return "invalid_token"
        if "forbidden" in text or "permission" in text or "not authorized" in text:
            return "forbidden"
        if "ratelimit" in text or "rate limit" in text:
            return "rate_limited"
        if "not found" in text or "entity_not_found" in text:
            return "team_not_found"
    return "rejected"


class LinearClient:
    """A API GraphQL do Linear com a chave pessoal do usuario. Um objeto por
    requisicao: a chave nao sobrevive a ela."""

    def __init__(
        self,
        api_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = TIMEOUT_SECONDS,
    ) -> None:
        self._key = api_key
        self._transport = transport
        self._timeout = timeout

    def __repr__(self) -> str:  # a chave nunca aparece num repr
        return "LinearClient(api_key=lin_api_***)"

    def _query(self, query: str, variables: Mapping[str, Any] | None = None) -> dict[str, Any]:
        try:
            with httpx.Client(transport=self._transport, timeout=self._timeout) as client:
                response = client.post(
                    LINEAR_API_URL,
                    json={"query": query, "variables": dict(variables or {})},
                    # Chave pessoal: vai crua no Authorization (OAuth usaria Bearer).
                    headers={"Authorization": self._key, "Content-Type": "application/json"},
                )
        except httpx.HTTPError:
            # Sem `from exc`: a excecao do httpx leva a requisicao junto.
            raise LinearError("unavailable") from None
        if response.status_code == 401:
            raise LinearError("invalid_token")
        if response.status_code == 403:
            raise LinearError("forbidden")
        if response.status_code == 429:
            raise LinearError("rate_limited")
        if response.status_code >= 500:
            raise LinearError("unavailable")
        try:
            body = response.json()
        except ValueError:
            raise LinearError("rejected") from None
        if not isinstance(body, Mapping):
            raise LinearError("rejected")
        errors = body.get("errors")
        if errors:
            raise LinearError(_classify(errors if isinstance(errors, list) else [errors]))
        if response.status_code >= 400 or not isinstance(body.get("data"), Mapping):
            raise LinearError("rejected")
        return dict(body["data"])

    def teams(self) -> list[Team]:
        """Os times que a chave enxerga, para o usuario escolher."""
        nodes = ((self._query(_TEAMS).get("teams") or {}).get("nodes")) or []
        return [_team(n) for n in nodes if isinstance(n, Mapping)]

    def team(self, team_id: str) -> Team:
        data = self._query(_TEAM, {"id": team_id}).get("team")
        if not isinstance(data, Mapping):
            raise LinearError("team_not_found")
        return _team(data)

    def _label_ids(self, team_id: str, names: Sequence[str]) -> tuple[list[str], list[str]]:
        """Os ids das labels pelo nome (do time ou do workspace), criando no
        time as que faltam. Devolve os ids e os nomes criados."""
        nodes = (self._query(_LABELS, {"names": list(names)}).get("issueLabels") or {}).get(
            "nodes"
        ) or []
        found: dict[str, str] = {}
        for n in nodes:
            if not isinstance(n, Mapping) or n.get("isGroup"):
                continue
            owner = n.get("team")
            owner_id = owner.get("id") if isinstance(owner, Mapping) else None
            if owner_id in (None, team_id):
                found.setdefault(str(n.get("name", "")).lower(), str(n["id"]))
        ids, created = [], []
        for name in names:
            if name.lower() in found:
                ids.append(found[name.lower()])
                continue
            result = self._query(_LABEL_CREATE, {"input": {"name": name, "teamId": team_id}})
            label = (result.get("issueLabelCreate") or {}).get("issueLabel")
            if not isinstance(label, Mapping) or not label.get("id"):
                raise LinearError("rejected")
            ids.append(str(label["id"]))
            created.append(name)
        return ids, created

    def create_issue(self, team_id: str, draft: IssueDraft) -> CreatedIssue:
        """Cria a issue no time. Chame so depois da confirmacao do usuario."""
        label_ids, created = self._label_ids(team_id, draft.labels)
        result = self._query(
            _ISSUE_CREATE,
            {
                "input": {
                    "teamId": team_id,
                    "title": draft.title,
                    "description": draft.description,
                    "labelIds": label_ids,
                }
            },
        )
        payload = result.get("issueCreate") or {}
        issue = payload.get("issue") if isinstance(payload, Mapping) else None
        if not payload.get("success") or not isinstance(issue, Mapping):
            raise LinearError("rejected")
        return CreatedIssue(
            id=str(issue.get("id", "")),
            identifier=str(issue.get("identifier", "")),
            url=str(issue.get("url", "")),
            title=str(issue.get("title", draft.title)),
            labels=draft.labels,
            created_labels=tuple(created),
        )


def _team(n: Mapping[str, Any]) -> Team:
    return Team(id=str(n.get("id", "")), key=str(n.get("key", "")), name=str(n.get("name", "")))


LinearClientFactory = Callable[[str], LinearClient]


def default_factory(api_key: str) -> LinearClient:
    return LinearClient(api_key)
