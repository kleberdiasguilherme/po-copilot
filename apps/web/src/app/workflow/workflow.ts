// Tela /workflow (F7-S1, US-080, ADR-014): o "Pacote de refinamento".
// Logica pura, sem React: o node --test a testa direto.
//
// Passos fixos: contexto -> story -> prioridade -> horizonte. Cada um para e
// espera o usuario aprovar, editar ou descartar; o seguinte recebe sempre a
// versao APROVADA (a editada, se ele editou), nunca a gerada.

export type StepId = "context" | "story" | "priority" | "horizon";
export type Decision = "approved" | "edited" | "discarded";

export const STEPS: { id: StepId; title: string; source: string; model: boolean }[] = [
  { id: "context", title: "Context", source: "Search in your documents (RAG)", model: false },
  { id: "story", title: "Story with evidence", source: "Generated from the approved context", model: true },
  { id: "priority", title: "Suggested priority", source: "Reach, Impact and Confidence suggested from the approved story", model: true },
  { id: "horizon", title: "Suggested horizon", source: "Computed in code from where the item would rank (no model)", model: false },
];

export type Passage = {
  chunk_id: string;
  document_id: string;
  document_title: string;
  position: number;
  text: string;
  similarity: number;
};

export type Usage = {
  mode: "demo" | "byok";
  model: string | null;
  model_calls: number;
  max_model_calls: number;
  input_tokens: number;
  output_tokens: number;
  estimated_cost_usd: number;
  counted_in_demo_quota: boolean;
};

export type Criterion = { scenario: string; given: string[]; when: string[]; then: string[] };

/** A story como a API devolve. Os campos que a tela nao edita passam como vieram. */
export type Story = {
  title: string;
  as_a: string;
  i_want: string;
  so_that: string;
  assumptions: string[];
  acceptance_criteria: Criterion[];
  [key: string]: unknown;
};

export type Suggestion = { value: number | null; reason: string; valid: boolean };
export type PriorityField = "reach" | "impact" | "confidence" | "effort";
export type Values = Record<PriorityField, number>;
export type Horizon = "now" | "next" | "later";

export type StartResult = { run_id: string; passages: Passage[]; retrieved: number; searched: boolean; usage: Usage };
export type StoryResult = { generation_id: string; story: Story; sources: Passage[]; usage: Usage };
export type PriorityResult = { reach: Suggestion; impact: Suggestion; confidence: Suggestion; usage: Usage };
export type HorizonResult = { horizon: Horizon; reason: string; position: number; ranked: number; usage: Usage };
export type FinishResult = { generation_id: string; item: { item_id: string; title: string; horizon: string | null }; usage: Usage };

export const HORIZON_LABEL: Record<Horizon, string> = { now: "Now", next: "Next", later: "Later" };
export const IMPACT_STEPS = [0.25, 0.5, 1, 2, 3] as const;
export const IMPACT_LABEL: Record<string, string> = {
  "0.25": "Minimal (0.25)",
  "0.5": "Low (0.5)",
  "1": "Medium (1)",
  "2": "High (2)",
  "3": "Massive (3)",
};

// --- Ordem dos passos ----------------------------------------------------------

export type Approvals = Partial<Record<StepId, Decision>>;

/** O passo so comeca depois de o anterior ser aprovado, editado ou descartado. */
export function canStart(step: StepId, approvals: Approvals): boolean {
  const index = STEPS.findIndex((s) => s.id === step);
  if (index <= 0) return true;
  return approvals[STEPS[index - 1].id] !== undefined;
}

/** Contexto: todos os trechos mantidos e aprovar; alguns e editar; nenhum e descartar. */
export function contextDecision(kept: string[], passages: Passage[]): Decision {
  if (kept.length === passages.length) return "approved";
  return kept.length === 0 ? "discarded" : "edited";
}

export function storyBody(kept: string[], passages: Passage[]): { passage_ids: string[] } {
  // Na ordem da busca, e so os que a busca mostrou.
  const ids = new Set(kept);
  return { passage_ids: passages.filter((p) => ids.has(p.chunk_id)).map((p) => p.chunk_id) };
}

// --- Passo 2: editar a story ------------------------------------------------------

const SECTION_FIELDS: Record<string, string[]> = {
  story: ["title", "as_a", "i_want", "so_that"],
  assumptions: ["assumptions"],
  acceptance_criteria: ["acceptance_criteria"],
};

/** As secoes em que a versao aprovada difere da gerada. */
export function editedSections(generated: Story, approved: Story): string[] {
  return Object.entries(SECTION_FIELDS)
    .filter(([, fields]) =>
      fields.some((f) => JSON.stringify(generated[f]) !== JSON.stringify(approved[f])),
    )
    .map(([section]) => section);
}

/**
 * O corpo do passo 3. E a versao APROVADA que vai: a editada, se houver, e
 * nunca a gerada (Gherkin da US-080).
 */
export function priorityBody(
  generated: Story,
  edited: Story | null,
): { story: Story; edited_sections: string[] } {
  const approved = edited ?? generated;
  return { story: approved, edited_sections: editedSections(generated, approved) };
}

/** Um criterio como texto editavel: uma linha por passo, com a palavra-chave. */
export function criterionToText(c: Criterion): string {
  const lines = [`Scenario: ${c.scenario}`];
  const block = (keyword: string, steps: string[]) =>
    steps.forEach((step, i) => lines.push(`${i === 0 ? keyword : "And"} ${step}`));
  block("Given", c.given);
  block("When", c.when);
  block("Then", c.then);
  return lines.join("\n");
}

const LINE = /^(scenario:|given|when|then|and)\s*(.*)$/i;

/** O texto de volta; null se falta um Given, um When ou um Then. */
export function textToCriterion(text: string): Criterion | null {
  const c: Criterion = { scenario: "", given: [], when: [], then: [] };
  let current: "given" | "when" | "then" | null = null;
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const m = LINE.exec(line);
    if (!m) return null;
    const keyword = m[1].toLowerCase();
    const rest = m[2].trim();
    if (keyword === "scenario:") {
      c.scenario = rest;
      continue;
    }
    if (keyword !== "and") current = keyword as "given" | "when" | "then";
    if (!current || !rest) return null;
    c[current].push(rest);
  }
  if (!c.scenario || !c.given.length || !c.when.length || !c.then.length) return null;
  return c;
}

// --- Passo 3 -> 4: os valores aprovados ------------------------------------------

/** Os valores da sugestao para o formulario (Effort fica para o usuario). */
export function suggestedValues(p: PriorityResult): Partial<Values> {
  const out: Partial<Values> = {};
  for (const f of ["reach", "impact", "confidence"] as const) {
    const s = p[f];
    if (s.valid && s.value !== null) out[f] = s.value;
  }
  return out;
}

export function valuesError(values: Partial<Values>): string | null {
  const { reach, impact, confidence, effort } = values;
  if (reach === undefined || !Number.isFinite(reach) || reach < 0) return "Reach must be a number of 0 or more.";
  if (impact === undefined || !(IMPACT_STEPS as readonly number[]).includes(impact)) return "Pick an Impact.";
  if (confidence === undefined || !Number.isFinite(confidence) || confidence < 0 || confidence > 100)
    return "Confidence must be between 0 and 100.";
  if (effort === undefined || !Number.isFinite(effort) || effort <= 0) return "Effort must be more than 0 (person-months).";
  return null;
}

/** O corpo do passo 4: os valores aprovados e o que mudou em relacao a sugestao. */
export function horizonBody(
  suggestion: PriorityResult | null,
  values: Values,
  discarded: boolean,
): { values: Values; edited_fields: PriorityField[]; discarded_suggestion: boolean } {
  const suggested = suggestion && !discarded ? suggestedValues(suggestion) : {};
  const edited = (["reach", "impact", "confidence", "effort"] as const).filter(
    (f) => suggested[f] !== values[f],
  );
  return { values, edited_fields: discarded ? [] : edited, discarded_suggestion: discarded };
}

export function riceScore(v: Values): number {
  return (v.reach * v.impact * (v.confidence / 100)) / v.effort;
}

// --- Custo visivel ------------------------------------------------------------------

export function costText(usd: number): string {
  if (usd === 0) return "US$0";
  return usd < 0.01 ? `~US$${usd.toFixed(4)}` : `~US$${usd.toFixed(3)}`;
}

export function usageLine(u: Usage): string {
  const tokens = (u.input_tokens + u.output_tokens).toLocaleString("en-US");
  const mode =
    u.mode === "byok"
      ? "your own Anthropic key (billed to your account)"
      : u.counted_in_demo_quota
        ? "free demo — this workflow counts as 1 generation"
        : "free demo — counts as 1 generation at the first model call";
  return `${u.model_calls} of ${u.max_model_calls} model calls · ${tokens} tokens · ${costText(u.estimated_cost_usd)} · ${mode}`;
}

// --- Leitura das respostas -------------------------------------------------------

function isObject(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null;
}

export function parseUsage(v: unknown): Usage | null {
  if (!isObject(v)) return null;
  const nums = ["model_calls", "max_model_calls", "input_tokens", "output_tokens", "estimated_cost_usd"];
  if (!nums.every((k) => typeof v[k] === "number")) return null;
  if (v.mode !== "demo" && v.mode !== "byok") return null;
  return v as unknown as Usage;
}

function passages(v: unknown): Passage[] | null {
  if (!Array.isArray(v)) return null;
  const ok = v.every((p) => isObject(p) && typeof p.chunk_id === "string" && typeof p.text === "string");
  return ok ? (v as Passage[]) : null;
}

export function parseStart(v: unknown): StartResult | null {
  if (!isObject(v) || typeof v.run_id !== "string") return null;
  const ps = passages(v.passages);
  const usage = parseUsage(v.usage);
  if (!ps || !usage) return null;
  return { run_id: v.run_id, passages: ps, retrieved: Number(v.retrieved) || 0, searched: v.searched === true, usage };
}

export function parseStory(v: unknown): StoryResult | null {
  if (!isObject(v) || typeof v.generation_id !== "string" || !isObject(v.story)) return null;
  const s = v.story;
  if (typeof s.title !== "string" || !Array.isArray(s.acceptance_criteria)) return null;
  const sources = passages(v.sources);
  const usage = parseUsage(v.usage);
  if (!sources || !usage) return null;
  return { generation_id: v.generation_id, story: s as Story, sources, usage };
}

function suggestion(v: unknown): Suggestion | null {
  if (!isObject(v) || typeof v.reason !== "string") return null;
  return { value: typeof v.value === "number" ? v.value : null, reason: v.reason, valid: v.valid === true };
}

export function parsePriority(v: unknown): PriorityResult | null {
  if (!isObject(v)) return null;
  const reach = suggestion(v.reach);
  const impact = suggestion(v.impact);
  const confidence = suggestion(v.confidence);
  const usage = parseUsage(v.usage);
  if (!reach || !impact || !confidence || !usage) return null;
  return { reach, impact, confidence, usage };
}

export function parseHorizon(v: unknown): HorizonResult | null {
  if (!isObject(v) || typeof v.reason !== "string") return null;
  if (v.horizon !== "now" && v.horizon !== "next" && v.horizon !== "later") return null;
  const usage = parseUsage(v.usage);
  if (!usage) return null;
  return { horizon: v.horizon, reason: v.reason, position: Number(v.position), ranked: Number(v.ranked), usage };
}

export function parseFinish(v: unknown): FinishResult | null {
  if (!isObject(v) || typeof v.generation_id !== "string" || !isObject(v.item)) return null;
  const usage = parseUsage(v.usage);
  if (!usage || typeof v.item.item_id !== "string") return null;
  return v as unknown as FinishResult;
}
