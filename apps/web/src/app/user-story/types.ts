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
};

export type SizeWarning = {
  too_big: boolean;
  reason: string;
  /** So no prompt v2.1: descricoes menores, uma por capacidade independente. */
  suggested_splits?: string[];
};

// v2 (ADR-008): o que nao veio da descricao fica em `assumptions`, cada item
// comecando com "[confirm]" — o backend garante o marcador.
export type UserStory = {
  title: string;
  as_a: string;
  i_want: string;
  so_that: string;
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
  assumptions?: string[];
  acceptance_criteria?: Partial<AcceptanceCriterion>[];
  definition_of_done?: string[];
  edge_cases?: string[];
  open_questions?: string[];
  out_of_scope?: string[];
  success_metric?: Partial<SuccessMetric>;
  size_warning?: Partial<SizeWarning>;
};
