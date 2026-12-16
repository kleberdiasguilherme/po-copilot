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
};

/**
 * O corpo do POST /api/feedback. So metadados, campo a campo: a API recusa
 * qualquer chave a mais, e o texto nunca deve sair daqui.
 */
export function feedbackPayload(
  generation: { generationId: string; promptVersion: string },
  vote: Vote,
  reasons: FeedbackReason[] = [],
): FeedbackPayload {
  return {
    generation_id: generation.generationId,
    prompt_version: generation.promptVersion,
    vote,
    // Motivo so no voto negativo, sem repetir, na ordem da lista.
    reasons:
      vote === "not_useful"
        ? FEEDBACK_REASONS.map((r) => r.value).filter((value) => reasons.includes(value))
        : [],
  };
}
