// Feedback util / nao util (US-042). Logica pura: a tela monta o corpo aqui, e
// o node --test confere que nenhum texto da story ou da entrada vai junto.

export type Vote = "useful" | "not_useful";

// Os mesmos valores do FeedbackReason em apps/api/app/main.py.
export type FeedbackReason =
  | "invented_requirement"
  | "vague_criteria"
  | "too_big"
  | "wrong_language"
  | "other";

export const FEEDBACK_REASONS: { value: FeedbackReason; label: string }[] = [
  { value: "invented_requirement", label: "Invented a requirement" },
  { value: "vague_criteria", label: "Vague criteria" },
  { value: "too_big", label: "Story too big" },
  { value: "wrong_language", label: "Wrong language" },
  { value: "other", label: "Other" },
];

export type FeedbackPayload = {
  generation_id: string;
  prompt_version: string;
  vote: Vote;
  reasons: FeedbackReason[];
  // F6-S4 (US-079): so quando o usuario marcou a caixa de consentimento.
  allow_example_use?: true;
  example_text?: string;
};

/** O texto da caixa de consentimento (desmarcada por padrao). */
export const EXAMPLE_CONSENT_LABEL =
  "Allow this example (your description) to be used to improve quality";

export const EXAMPLE_CONSENT_HINT =
  "E-mails, phone numbers and CPFs are removed, and a person reviews it before it becomes a test case. Kept for 30 days.";

/** O limite do texto do exemplo na API (FeedbackRequest.example_text). */
export const EXAMPLE_MAX_CHARS = 4000;

/**
 * O corpo do POST /api/feedback. So metadados, campo a campo: a API recusa
 * qualquer chave a mais. A unica excecao e o consentimento explicito (F6-S4):
 * num voto "not useful" com a caixa marcada, a descricao vai junto.
 */
export function feedbackPayload(
  generation: { generationId: string; promptVersion: string; input?: string },
  vote: Vote,
  reasons: FeedbackReason[] = [],
  allowExampleUse = false,
): FeedbackPayload {
  const payload: FeedbackPayload = {
    generation_id: generation.generationId,
    prompt_version: generation.promptVersion,
    vote,
    // Motivo so no voto negativo, sem repetir, na ordem da lista.
    reasons:
      vote === "not_useful"
        ? FEEDBACK_REASONS.map((r) => r.value).filter((value) => reasons.includes(value))
        : [],
  };
  if (vote === "not_useful" && allowExampleUse) {
    payload.allow_example_use = true;
    const text = (generation.input ?? "").trim().slice(0, EXAMPLE_MAX_CHARS);
    if (text) payload.example_text = text;
  }
  return payload;
}
