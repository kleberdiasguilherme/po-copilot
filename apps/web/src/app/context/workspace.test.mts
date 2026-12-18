// Roda com `npm test`. Tela /context (US-051): workspace no navegador, leitura
// das respostas da API e o destaque da citacao no trecho.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  documentsUrl,
  fileError,
  formatSize,
  highlightQuote,
  notFoundExplanation,
  parseAnswer,
  personalDataQuestion,
  parseDocuments,
  passageFor,
  readWorkspace,
  reindexNote,
  reindexUrl,
  similarityPercent,
  votePayload,
  voteThanks,
  voteUrl,
  WORKSPACE_KEY,
  workspaceHeaders,
  writeWorkspace,
  type AskResponse,
} from "./workspace.ts";

class MemoryStorage {
  data = new Map<string, string>();
  getItem(key: string) {
    return this.data.get(key) ?? null;
  }
  setItem(key: string, value: string) {
    this.data.set(key, value);
  }
  removeItem(key: string) {
    this.data.delete(key);
  }
}

const ID = "3f2b8c1e-9d4a-4c2b-8e1f-0a1b2c3d4e5f";

test("workspace credentials survive a reload and can be forgotten", () => {
  const storage = new MemoryStorage();
  writeWorkspace(storage, { id: ID, token: "secret" });
  assert.deepEqual(readWorkspace(storage), { id: ID, token: "secret" });
  writeWorkspace(storage, null);
  assert.equal(readWorkspace(storage), null);
});

test("broken or tampered credentials count as none", () => {
  const storage = new MemoryStorage();
  for (const raw of ["{", "null", '{"id":"x","token":"t"}', `{"id":"${ID}","token":""}`]) {
    storage.setItem(WORKSPACE_KEY, raw);
    assert.equal(readWorkspace(storage), null, raw);
  }
  assert.equal(readWorkspace(null), null);
});

test("blocked storage does not throw", () => {
  const blocked = {
    getItem: () => {
      throw new Error("blocked");
    },
    setItem: () => {
      throw new Error("blocked");
    },
    removeItem: () => {
      throw new Error("blocked");
    },
  };
  assert.equal(readWorkspace(blocked), null);
  writeWorkspace(blocked, { id: ID, token: "t" });
});

test("the token travels only in its header", () => {
  assert.deepEqual(workspaceHeaders({ id: ID, token: "abc" }), { "X-Workspace-Token": "abc" });
});

test("document list is parsed and a malformed one is refused", () => {
  const docs = parseDocuments({
    documents: [
      {
        document_id: "d1",
        title: "Refund policy",
        source_format: "paste",
        size_bytes: 120,
        chunk_count: 1,
        created_at: "2026-12-17T10:00:00Z",
      },
    ],
  });
  assert.equal(docs?.[0].title, "Refund policy");
  assert.equal(parseDocuments({ documents: [{ title: 1 }] }), null);
  assert.equal(parseDocuments(null), null);
});

test("file checks mirror the API before any upload", () => {
  assert.equal(fileError("notes.md", 10, 102400), null);
  assert.equal(fileError("DATA.CSV", 10, 102400), null);
  assert.match(fileError("report.pdf", 10, 102400) ?? "", /PDF is not supported yet/);
  assert.match(fileError("big.txt", 200_000, 102400) ?? "", /100 KB/);
  assert.match(fileError("empty.txt", 0, 102400) ?? "", /empty/);
});

test("sizes read like people expect", () => {
  assert.equal(formatSize(512), "512 B");
  assert.equal(formatSize(1536), "1.5 KB");
  assert.equal(formatSize(50 * 1024), "50 KB");
});

function response(overrides: Partial<AskResponse> = {}): AskResponse {
  return {
    query_id: "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d",
    not_found: false,
    not_found_reason: null,
    answer: "Customers can ask for a refund within 30 days.",
    citations: [{ chunk_id: "c1", document_id: "d1", document_title: "Refund policy", quote: "within 30 days" }],
    confidence: { level: "high", reason: "S1 states it." },
    conflicts: [],
    passages: [
      {
        chunk_id: "c1",
        document_id: "d1",
        document_title: "Refund policy",
        position: 0,
        text: "Customers can ask for a refund within\n30  days of delivery.",
        similarity: 0.71,
      },
    ],
    citations_removed: 0,
    model: "claude-haiku-5-5",
    mode: "demo",
    threshold: 0.35,
    retrieval: "semantic",
    ...overrides,
  };
}

test("an answer is parsed and a malformed one is refused", () => {
  assert.equal(parseAnswer(response())?.answer.startsWith("Customers"), true);
  assert.equal(parseAnswer({ answer: "x" }), null);
  assert.equal(parseAnswer({ ...response(), citations: [{ quote: 1 }] }), null);
});

test("clicking a citation finds its passage", () => {
  const answer = response();
  assert.equal(passageFor(answer, "c1")?.document_title, "Refund policy");
  assert.equal(passageFor(answer, "missing"), undefined);
});

test("the quote is highlighted across line breaks and double spaces", () => {
  const passage = response().passages[0];
  const { before, match, after } = highlightQuote(passage.text, "within 30 days of delivery");
  assert.equal(before, "Customers can ask for a refund ");
  assert.equal(match, "within\n30  days of delivery");
  assert.equal(after, ".");
});

test("curly quotes and surrounding quote marks still highlight", () => {
  const { match } = highlightQuote("It's the customer's choice.", "“It’s the customer’s choice”");
  assert.equal(match, "It's the customer's choice");
});

test("a quote that is not in the passage shows the passage without highlight", () => {
  const text = "Some passage.";
  assert.deepEqual(highlightQuote(text, "not here"), { before: text, match: "", after: "" });
  assert.deepEqual(highlightQuote(text, ""), { before: text, match: "", after: "" });
  // Caracteres de regex na citacao nao quebram nada.
  assert.equal(highlightQuote("Costs $10 (yearly).", "$10 (yearly)").match, "$10 (yearly)");
});

test("each not-found reason explains itself, and the free one says so", () => {
  assert.match(
    notFoundExplanation(response({ not_found: true, not_found_reason: "below_threshold" })) ?? "",
    /model was not called/,
  );
  assert.match(
    notFoundExplanation(response({ not_found: true, not_found_reason: "unverified", citations_removed: 2 })) ?? "",
    /2 removed/,
  );
  assert.match(notFoundExplanation(response({ not_found: true, not_found_reason: "no_documents" })) ?? "", /no documents/);
  assert.match(notFoundExplanation(response({ not_found: true, not_found_reason: "model_not_found" })) ?? "", /do not answer/);
  assert.equal(notFoundExplanation(response()), null);
});

test("similarity reads as a clamped percentage", () => {
  assert.equal(similarityPercent(0.714), "71%");
  assert.equal(similarityPercent(-0.2), "0%");
  assert.equal(similarityPercent(1.3), "100%");
});

test("the query id for the vote is read, and an older API without it is still accepted", () => {
  assert.equal(parseAnswer(response())?.query_id, "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d");
  assert.equal(parseAnswer(response({ query_id: null }))?.query_id, null);
  const { query_id: _omit, ...older } = response();
  void _omit;
  assert.equal(parseAnswer(older)?.query_id, null);
  assert.equal(parseAnswer({ ...response(), query_id: 42 }), null);
});

test("vote and reindex go to the workspace's own routes", () => {
  assert.equal(voteUrl(ID, "q1"), `/api/workspaces/${ID}/queries/q1/vote`);
  assert.equal(reindexUrl(ID, "d1"), `/api/workspaces/${ID}/documents/d1/reindex`);
});

test("after reindexing, the note says how many passages were re-embedded", () => {
  assert.equal(reindexNote("Refund", { chunk_count: 3 }), 'Reindexed "Refund" — 3 passages re-embedded.');
  assert.equal(reindexNote("Refund", { chunk_count: 1 }), 'Reindexed "Refund" — 1 passage re-embedded.');
  assert.equal(reindexNote("Refund", null), 'Reindexed "Refund".');
});

test("the question is offered as an example only with consent on a not-useful vote", () => {
  assert.deepEqual(votePayload("not_useful"), { vote: "not_useful" });
  assert.deepEqual(votePayload("useful", true), { vote: "useful" });
  assert.deepEqual(votePayload("not_useful", true), {
    vote: "not_useful",
    allow_example_use: true,
  });
});

test("the vote is acknowledged in plain words", () => {
  assert.match(voteThanks("useful"), /useful/);
  assert.match(voteThanks("not_useful"), /not useful/);
});

// --- F8-S2 (US-085) ----------------------------------------------------------

test("personal data: the 409 becomes the 'index anyway?' question, nothing else does", () => {
  const body = {
    detail: "This looks like personal data (1 e-mail address). Nothing was stored. Index it anyway?",
    code: "personal_data_confirmation_required",
    personal_data: { email: 1 },
  };
  assert.deepEqual(personalDataQuestion(409, body), {
    detail: body.detail,
    personal_data: { email: 1 },
  });
  // Another 409 (workspace full) is an ordinary error.
  assert.equal(personalDataQuestion(409, { detail: "This workspace already has the maximum" }), null);
  assert.equal(personalDataQuestion(201, body), null);
  assert.equal(personalDataQuestion(409, null), null);
});

test("the upload confirms personal data only after the user said so", () => {
  assert.equal(documentsUrl(ID, false), `/api/workspaces/${ID}/documents`);
  assert.equal(documentsUrl(ID, true), `/api/workspaces/${ID}/documents?confirm_personal_data=true`);
});

test("an answer keeps the instruction-like flags and an older answer without them still parses", () => {
  const flagged = {
    ...response(),
    instruction_warning: "1 passage used here contains text that looks like an instruction",
    passages: response().passages.map((p) => ({ ...p, instruction_like: true })),
  };
  const parsed = parseAnswer(flagged);
  assert.ok(parsed);
  assert.equal(parsed.instruction_warning, flagged.instruction_warning);
  assert.equal(parsed.passages[0].instruction_like, true);
  assert.equal(parseAnswer(response())?.passages[0].instruction_like, undefined);
});
