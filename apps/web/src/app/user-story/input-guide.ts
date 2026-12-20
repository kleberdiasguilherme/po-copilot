// Entrada que ensina (US-038): exemplos clicaveis, o placeholder com o formato,
// a validacao explicada e o microcopy junto ao campo. Dados puros, sem React,
// para os testes rodarem no node --test.

// Com extensao: o node --test importa este arquivo direto, sem bundler.
import { DESCRIPTION_MAX, DESCRIPTION_MIN } from "./types.ts";

export type InputExample = { label: string; text: string };

// Tres casos sinteticos: um bom, um com contexto de plataforma, um com
// restricao. Nenhum dado real (regra 6 do plano).
export const INPUT_EXAMPLES: InputExample[] = [
  {
    label: "A good description",
    text: "Support agents can't see a customer's previous tickets when a new one arrives, so they ask the customer to repeat the whole history. It happens on every repeat contact, about a third of our tickets.",
  },
  {
    label: "With platform context",
    text: "In our mobile app (iOS and Android), field technicians lose the inspection checklist they were filling in when the connection drops in basements. They have to start over once they are back online.",
  },
  {
    label: "With a constraint",
    text: "Clinic receptionists double-book appointment slots because the calendar only refreshes every few minutes. Known constraint: we can't replace the scheduling vendor this year, only build on its existing API.",
  },
];

// O formato que gera uma boa story: problema, quem sofre, quando, restricao.
export const PLACEHOLDER = [
  "Problem: what goes wrong today",
  "Who: who suffers it",
  "When: the situation where it happens",
  "Constraint: anything already known (optional)",
].join("\n");

// Conferido no codigo antes de afirmar (revisao de 20/12): a geracao manda a
// descricao para a Anthropic; o log e o usage_events guardam so metadados
// (prompt, modelo, tokens, latencia). A story concluida fica no localStorage
// (saved.ts). Com workspace, o PUT /stories (story-store.ts,
// storyRecordPayload) grava tambem a descricao, a story, as fontes e as
// edicoes, apagados depois de 7 dias sem uso (ADR-011).
export const STORAGE_NOTE_BROWSER =
  "Text is sent to Anthropic to generate the story. The description and the story are kept only in this browser — PO Copilot does not store them.";
export const STORAGE_NOTE_WORKSPACE =
  "Text is sent to Anthropic to generate the story. The description, the story and its sources are kept in this browser and in your workspace, deleted after 7 days without use.";

export function inputNotes(hasWorkspace: boolean): string[] {
  return [
    "Don't paste confidential data.",
    hasWorkspace ? STORAGE_NOTE_WORKSPACE : STORAGE_NOTE_BROWSER,
    "AI output — review before using.",
  ];
}

/** O titulo do historico, sem contradizer a linha acima. */
export function historyStorageLabel(hasWorkspace: boolean): string {
  return hasWorkspace
    ? "saved in this browser and in your workspace"
    : "saved only in this browser";
}

/**
 * Por que a descricao ainda nao pode ser enviada, ou null se pode. Conta o
 * texto sem os espacos das pontas, que e o que vai para a API.
 */
export function descriptionError(description: string): string | null {
  const length = description.trim().length;
  if (length < DESCRIPTION_MIN) {
    return `Write at least ${DESCRIPTION_MIN} characters — one sentence about the problem and who has it is enough. You have ${length}.`;
  }
  if (length > DESCRIPTION_MAX) {
    return `Keep it under ${DESCRIPTION_MAX.toLocaleString("en")} characters. You have ${length.toLocaleString("en")}.`;
  }
  return null;
}
