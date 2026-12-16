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

// Conferido no codigo antes de afirmar (apps/api/app): a descricao vai so para
// a chamada a Anthropic; o log guarda metadados (prompt, modelo, tokens,
// latencia), e nao ha banco.
export const INPUT_NOTES = [
  "Don't paste confidential data.",
  "Text is sent to Anthropic to generate the story and is not stored by PO Copilot.",
  "AI output — review before using.",
];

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
