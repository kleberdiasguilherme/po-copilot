// Espelho do UserStory de apps/api/app/user_story.py. Se um mudar, o outro
// muda junto: o backend valida a resposta do modelo contra o modelo Pydantic,
// e esta tela confia nesse formato.

export type AcceptanceCriterion = {
  scenario: string;
  given: string[];
  when: string[];
  then: string[];
};

export type SuccessMetric = {
  metric: string;
  how_to_measure: string;
  /** So no v3: o valor de hoje, quando um fato o da; senao null. */
  baseline?: string | null;
};

/** v3: uma story menor sugerida quando a story e grande demais. */
export type SplitSuggestion = {
  title: string;
  reason: string;
  /** O texto que vira a nova descricao, ao clicar. */
  description: string;
};

export type SizeWarning = {
  too_big: boolean;
  reason: string;
  /** So no prompt v2.1: descricoes menores, uma por capacidade independente. */
  suggested_splits?: string[];
  /** So no v3: stories menores, com titulo e motivo. */
  split_suggestion?: SplitSuggestion[];
};

/**
 * v3 (F2-S2): de onde vem a afirmacao. `source_id` e "S1", "S2"... (os trechos
 * do evento `done`, na mesma ordem) ou "description" (o texto do PO).
 */
export type EvidenceCitation = {
  source_id: string;
  quote: string;
};

/**
 * v3: uma afirmacao do problema. O backend ja conferiu a citacao palavra por
 * palavra: "evidence" sempre tem citacao que confere; a que nao conferiu
 * chegou aqui como "assumption", com "[confirm]" e sem citacao.
 */
export type ProblemClaim = {
  claim: string;
  kind: "evidence" | "assumption";
  citation: EvidenceCitation | null;
};

// v2 (ADR-008): o que nao veio da descricao fica em `assumptions`, cada item
// comecando com "[confirm]" — o backend garante o marcador.
export type UserStory = {
  title: string;
  as_a: string;
  i_want: string;
  so_that: string;
  /** So no v3. Stories salvas antes dele nao tem. */
  problem_and_evidence?: ProblemClaim[];
  assumptions: string[];
  acceptance_criteria: AcceptanceCriterion[];
  definition_of_done: string[];
  edge_cases: string[];
  open_questions: string[];
  out_of_scope: string[];
  success_metric: SuccessMetric;
  size_warning: SizeWarning;
};

// Os mesmos limites do UserStoryRequest no backend.
export const DESCRIPTION_MIN = 10;
export const DESCRIPTION_MAX = 4000;

// O objeto ainda chegando pelo stream (ADR-006): qualquer campo pode faltar, e
// um cenario pode estar pela metade. Nao validado — so o evento `done` e.
export type PartialUserStory = {
  title?: string;
  as_a?: string;
  i_want?: string;
  so_that?: string;
  problem_and_evidence?: Partial<ProblemClaim>[];
  assumptions?: string[];
  acceptance_criteria?: Partial<AcceptanceCriterion>[];
  definition_of_done?: string[];
  edge_cases?: string[];
  open_questions?: string[];
  out_of_scope?: string[];
  success_metric?: Partial<SuccessMetric>;
  size_warning?: Partial<SizeWarning>;
};

/** O id da fonte que e a propria descricao do PO (v3). */
export const DESCRIPTION_SOURCE_ID = "description";
