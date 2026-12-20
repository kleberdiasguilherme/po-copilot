// Rotulos da story no idioma da saida (revisao de 20/12). Logica pura, sem
// React: o node --test a testa direto.
//
// Com descricao em portugues, o modelo escreve o conteudo em portugues, mas a
// tela e as exportacoes punham "As a / I want / so that" e "Given / When /
// Then / And" em ingles. O idioma vem do proprio texto da story (nao da
// opcao escolhida): vale igual para a story na tela, a do historico, a do
// workspace e todas as exportacoes. As palavras-chave em portugues sao as do
// Gherkin oficial (`# language: pt`): Cenario, Dado, Quando, Entao, E.

export type StoryLanguage = "en" | "pt";

export type StoryLabels = {
  // Na frase da story: "**As a** …, **I want** …, **so that** …".
  asA: string;
  iWant: string;
  soThat: string;
  // Nos campos de edicao, com inicial maiuscula.
  asAField: string;
  iWantField: string;
  soThatField: string;
  scenario: string;
  given: string;
  when: string;
  then: string;
  and: string;
};

export const LABELS: Record<StoryLanguage, StoryLabels> = {
  en: {
    asA: "As a",
    iWant: "I want",
    soThat: "so that",
    asAField: "As a",
    iWantField: "I want",
    soThatField: "So that",
    scenario: "Scenario",
    given: "Given",
    when: "When",
    then: "Then",
    and: "And",
  },
  pt: {
    asA: "Como",
    iWant: "quero",
    soThat: "para que",
    asAField: "Como",
    iWantField: "Quero",
    soThatField: "Para que",
    scenario: "Cenário",
    given: "Dado",
    when: "Quando",
    then: "Então",
    and: "E",
  },
};

// Palavras curtas e frequentes de cada idioma. "a", "e" e "o" ficam de fora:
// existem nos dois (artigo, letra solta).
const PT_WORDS = new Set([
  "de", "do", "da", "dos", "das", "que", "para", "não", "nao", "com", "uma",
  "um", "em", "no", "na", "nos", "nas", "os", "ao", "aos", "pelo", "pela",
  "seu", "sua", "seus", "suas", "mais", "quando", "sem", "já", "também", "ser",
  "está", "são", "é", "por", "como", "meu", "minha", "eu", "consigo", "quero",
  "usuário", "usuario", "cliente", "possa", "precisa", "tela", "dado", "então",
]);
const EN_WORDS = new Set([
  "the", "to", "of", "and", "with", "for", "is", "are", "can", "my", "their",
  "when", "without", "that", "it", "be", "in", "on", "an", "from", "they",
  "user", "want", "so", "has", "have", "not", "by", "this", "after",
]);

type LanguageSource = {
  title?: string;
  as_a?: string;
  i_want?: string;
  so_that?: string;
  acceptance_criteria?: { scenario?: string; given?: string[]; when?: string[]; then?: string[] }[];
};

/** O idioma em que a story foi escrita: "pt" ou, por padrao, "en". */
export function storyLanguage(story: LanguageSource): StoryLanguage {
  const parts = [story.title, story.as_a, story.i_want, story.so_that];
  for (const criterion of story.acceptance_criteria ?? []) {
    parts.push(criterion.scenario, ...(criterion.given ?? []), ...(criterion.when ?? []), ...(criterion.then ?? []));
  }
  const text = parts.filter(Boolean).join(" ").toLowerCase();
  let pt = 0;
  let en = 0;
  for (const word of text.match(/[\p{L}]+/gu) ?? []) {
    if (PT_WORDS.has(word)) pt += 1;
    if (EN_WORDS.has(word)) en += 1;
    // Letras que o ingles nao usa.
    if (/[ãõçâêô]/.test(word)) pt += 1;
  }
  return pt > en ? "pt" : "en";
}

export function storyLabels(story: LanguageSource): StoryLabels {
  return LABELS[storyLanguage(story)];
}
