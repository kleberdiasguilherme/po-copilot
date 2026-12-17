// O que fazer depois de gerar (Correcoes pedidas, teste do Kleber de 16/12):
// o passo 2 do bloco "You are here" e o painel "What to do next". Dados puros,
// sem React, para os testes rodarem no node --test.

// Com extensao: o node --test importa estes arquivos direto, sem bundler.
import type { YouAreHere } from "../status.ts";
import type { UserStory } from "./types.ts";

function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

/** O bloco "You are here" com uma story na tela: passo 2, revisar. */
export function reviewStage(story: UserStory): YouAreHere {
  const assumptions = story.assumptions.length;
  const questions = story.open_questions.length;

  const todo = [
    assumptions > 0 && `confirm the ${plural(assumptions, "assumption")}`,
    questions > 0 && "answer the open questions",
  ].filter(Boolean) as string[];

  const nextStep =
    todo.length > 0
      ? `${capitalize(todo.join(" and "))}, then copy the story.`
      : "Review the acceptance criteria, then copy the story.";

  return {
    stage: "User stories — review the story",
    nextStep,
    why: "Unconfirmed assumptions become wrong requirements.",
    doneWhen:
      "Every [confirm] is confirmed or corrected and the story is copied to your tool.",
    progress: { current: 2, total: 2, label: "Step 2 of 2: review" },
  };
}

function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** A story pede para ser dividida antes de ir para um sprint. */
export function isTooBig(story: UserStory): boolean {
  return story.size_warning.too_big && story.size_warning.reason.trim().length > 0;
}

/**
 * Os recortes sugeridos pelo modelo (prompt v2.1), prontos para virar
 * descricao: no maximo 3, sem vazios. O prompt v2 nao os pede, e a story volta
 * sem eles; a tela mostra entao so o conselho de dividir.
 */
export function splitSuggestions(story: UserStory): string[] {
  return splitOptions(story).map((option) => option.text);
}

/** Um recorte clicavel: o texto que vai para a descricao e, no v3, titulo e motivo. */
export type SplitOption = { text: string; title?: string; reason?: string };

/**
 * Os recortes do v3 (`split_suggestion`, com titulo e motivo) ou do v2.1
 * (`suggested_splits`, so o texto). No maximo 3, sem vazios.
 */
export function splitOptions(story: UserStory): SplitOption[] {
  if (!isTooBig(story)) return [];
  const v3 = story.size_warning.split_suggestion;
  const options: SplitOption[] = v3
    ? v3.map((split) => ({
        text: split.description.trim(),
        title: split.title.trim() || undefined,
        reason: split.reason.trim() || undefined,
      }))
    : (story.size_warning.suggested_splits ?? []).map((text) => ({ text: text.trim() }));
  return options.filter((option) => option.text.length > 0).slice(0, 3);
}

export const KNOWN_FACTS_HEADING = "Known facts:";

/**
 * Acrescenta a descricao um bloco "Known facts:" com uma linha por pergunta
 * aberta, para o usuario completar e gerar de novo. Se o bloco ja existe (o
 * usuario clicou duas vezes), a descricao volta como esta.
 */
export function withKnownFacts(description: string, questions: string[]): string {
  if (questions.length === 0 || description.includes(KNOWN_FACTS_HEADING)) {
    return description;
  }
  const lines = questions.map((question) => `- ${question.trim()} → `);
  return `${description.trimEnd()}\n\n${KNOWN_FACTS_HEADING}\n${lines.join("\n")}`;
}
