// Recalculo instantaneo e sensibilidade do /backlog (F4-S3, US-067). Logica
// pura, sem React e sem modelo.
//
// E a MESMA formula de apps/api/app/prioritization.py, copiada para o
// navegador: mudar uma entrada ou uma opcao recalcula o ranking na hora, sem
// ida a API. Os dois lados conferem os mesmos casos de
// evals/fixtures/backlog/ranking_cases.json (prioritization.test.mts e
// apps/api/tests/test_ranking_parity.py). Mudou um lado, mude o outro.

import type { BacklogItem, Risk } from "./backlog";
// So tipos: o node --test nao resolve import de valor sem a extensao.
import type { PriorityModel, RankedRow, RankingConfig, RankingResult } from "./ranking";

export type RankInput = Pick<
  BacklogItem,
  | "item_id"
  | "title"
  | "status"
  | "reach"
  | "impact"
  | "confidence"
  | "effort"
  | "business_value"
  | "time_criticality"
  | "risk_reduction"
  | "risk"
  | "dependencies"
>;

export type InputField =
  | "reach"
  | "impact"
  | "confidence"
  | "effort"
  | "business_value"
  | "time_criticality"
  | "risk_reduction";

export type LocalRow = {
  item_id: string;
  title: string;
  position: number | null;
  base_score: number | null;
  score: number | null;
  risk_multiplier: number;
  inputs: Partial<Record<InputField, number | null>>;
  missing: string[];
  waits_for: string[];
  held_back: boolean;
  excluded: string | null;
};

const OPEN_STATUSES = new Set(["new", "ready", "in_progress"]);
const CLOSED_STATUSES = new Set(["done", "dropped"]);

export const RICE_INPUTS: InputField[] = ["reach", "impact", "confidence", "effort"];
export const WSJF_INPUTS: InputField[] = ["business_value", "time_criticality", "risk_reduction", "effort"];

export const INPUT_LABELS: Record<InputField, string> = {
  reach: "Reach",
  impact: "Impact",
  confidence: "Confidence",
  effort: "Effort",
  business_value: "Business value",
  time_criticality: "Time criticality",
  risk_reduction: "Risk reduction",
};

export function modelInputs(model: PriorityModel): InputField[] {
  return model === "rice" ? RICE_INPUTS : WSJF_INPUTS;
}

export function riceScore(reach: number, impact: number, confidence: number, effort: number): number {
  if (effort <= 0) throw new Error("effort must be greater than 0");
  // Mesma ordem das operacoes do Python, para o mesmo float.
  return (reach * impact * (confidence / 100)) / effort;
}

export function wsjfScore(businessValue: number, timeCriticality: number, riskReduction: number, effort: number): number {
  if (effort <= 0) throw new Error("effort must be greater than 0");
  return (businessValue + timeCriticality + riskReduction) / effort;
}

function baseScore(item: RankInput, model: PriorityModel): number | null {
  const values = modelInputs(model).map((f) => item[f]);
  if (values.some((v) => v === null || v === undefined)) return null;
  const [a, b, c, d] = values as number[];
  return model === "rice" ? riceScore(a, b, c, d) : wsjfScore(a, b, c, d);
}

function missingInputs(item: RankInput, model: PriorityModel): string[] {
  return modelInputs(model)
    .filter((f) => item[f] === null || item[f] === undefined)
    .map((f) => INPUT_LABELS[f]);
}

// Python: round(x, n). Arredonda o valor decimal EXATO do float (2.675 e
// 2.67499999…, entao vira 2.67), com empate exato para o par (0.125 -> 0.12).
// toFixed tambem usa o valor exato, mas no empate sobe; por isso o teste do
// empate antes. x * 10**n nao serve: 2.675 * 100 da 267.5 em float.
export function pyRound(value: number, decimals: number): number {
  if (!Number.isFinite(value)) return value;
  const sign = value < 0 ? -1 : 1;
  const x = Math.abs(value);
  const full = x.toFixed(Math.min(100, decimals + 25));
  const dot = full.indexOf(".");
  const tail = full.slice(dot + 1 + decimals);
  if (tail === "5" + "0".repeat(tail.length - 1)) {
    const kept = full.slice(0, dot + 1 + decimals).replace(/\.$/, "");
    const lastDigit = Number(kept[kept.length - 1]);
    const rounded = lastDigit % 2 === 0 ? Number(kept) : Number(x.toFixed(decimals));
    return sign * rounded;
  }
  return sign * Number(x.toFixed(decimals));
}

// Python: str.casefold() (o bastante para titulos; "ß" vira "ss").
const fold = (text: string): string => text.toLowerCase().replace(/ß/g, "ss");

function compareText(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0;
}

function orderCompare(scores: Map<string, number>) {
  return (x: RankInput, y: RankInput): number => {
    // Arredondar antes de comparar: 0.1 + 0.2 nao pode desempatar dois itens.
    const sx = pyRound(scores.get(x.item_id) ?? 0, 9);
    const sy = pyRound(scores.get(y.item_id) ?? 0, 9);
    if (sx !== sy) return sy - sx;
    return compareText(fold(x.title), fold(y.title)) || compareText(x.item_id, y.item_id);
  };
}

function riskMultiplier(config: RankingConfig, risk: Risk | null): number {
  if (!config.risk_penalty || risk === null) return 1;
  return config.risk_multipliers[risk];
}

/** O ranking do backlog: a mesma conta de app/prioritization.py rank(). */
export function rankItems(items: RankInput[], config: RankingConfig): LocalRow[] {
  const byId = new Map(items.map((i) => [i.item_id, i]));
  const openIds = new Set(items.filter((i) => OPEN_STATUSES.has(i.status)).map((i) => i.item_id));

  const scored = new Map<string, { base: number; mult: number; final: number }>();
  for (const item of items) {
    if (!OPEN_STATUSES.has(item.status)) continue;
    const base = baseScore(item, config.model);
    if (base === null) continue;
    const mult = riskMultiplier(config, item.risk);
    scored.set(item.item_id, { base, mult, final: base * mult });
  }
  const finals = new Map([...scored].map(([id, s]) => [id, s.final]));
  const waitsFor = (item: RankInput): string[] =>
    item.dependencies.filter((d) => openIds.has(d) && byId.has(d));

  const candidates = [...scored.keys()].map((id) => byId.get(id)!).sort(orderCompare(finals));
  const order = config.dependencies_block
    ? dependencyOrder(candidates, waitsFor, new Set(scored.keys()))
    : candidates;
  const plainRank = new Map(candidates.map((it, n) => [it.item_id, n + 1]));
  const inputsOf = (item: RankInput) =>
    Object.fromEntries(modelInputs(config.model).map((f) => [f, item[f] ?? null]));

  const ranked: LocalRow[] = order.map((item, n) => {
    const s = scored.get(item.item_id)!;
    const position = n + 1;
    return {
      item_id: item.item_id,
      title: item.title,
      position,
      base_score: s.base,
      score: s.final,
      risk_multiplier: s.mult,
      inputs: inputsOf(item),
      missing: [],
      waits_for: waitsFor(item),
      held_back: config.dependencies_block && position > plainRank.get(item.item_id)!,
      excluded: null,
    };
  });
  const unranked: LocalRow[] = items
    .filter((item) => !scored.has(item.item_id))
    .map((item) => {
      const excluded = CLOSED_STATUSES.has(item.status) ? item.status : null;
      return {
        item_id: item.item_id,
        title: item.title,
        position: null,
        base_score: null,
        score: null,
        risk_multiplier: 1,
        inputs: inputsOf(item),
        missing: excluded ? [] : missingInputs(item, config.model),
        waits_for: excluded ? [] : waitsFor(item),
        held_back: false,
        excluded,
      };
    });
  // Sem entradas antes dos fechados; cada grupo na ordem de entrada.
  return [...ranked, ...unranked.filter((r) => !r.excluded), ...unranked.filter((r) => r.excluded)];
}

function dependencyOrder(
  candidates: RankInput[],
  waitsFor: (item: RankInput) => string[],
  scored: Set<string>,
): RankInput[] {
  const placed = new Set<string>();
  const order: RankInput[] = [];
  const free = (item: RankInput, allowUnscored: boolean): boolean => {
    for (const dep of waitsFor(item)) {
      if (scored.has(dep)) {
        if (!placed.has(dep)) return false;
      } else if (!allowUnscored) {
        return false;
      }
    }
    return true;
  };
  for (const allowUnscored of [false, true]) {
    let progress = true;
    while (progress) {
      progress = false;
      for (const item of candidates) {
        if (!placed.has(item.item_id) && free(item, allowUnscored)) {
          order.push(item);
          placed.add(item.item_id);
          progress = true;
          break;
        }
      }
    }
  }
  return order;
}

/** 800 -> "800", 0.25 -> "0.25", 213.3333 -> "213.33" (Python format_number). */
export function formatNumber(value: number, decimals = 2): string {
  const rounded = pyRound(value, decimals);
  if (Number.isInteger(rounded)) return String(rounded);
  return rounded.toFixed(decimals).replace(/0+$/, "").replace(/\.$/, "");
}

const quoted = (titles: Map<string, string>, id: string): string => `“${titles.get(id) ?? "another item"}”`;

/** A conta escrita pelo codigo (Python explain()), palavra por palavra. */
export function explainRow(row: LocalRow, config: RankingConfig, titles: Map<string, string>): string {
  if (row.excluded) return `Not ranked: the item is ${row.excluded}.`;
  if (row.position === null) {
    let text = `Not ranked: fill in ${row.missing.join(", ")}.`;
    if (row.waits_for.length) text += ` It depends on ${row.waits_for.map((d) => quoted(titles, d)).join(", ")}.`;
    return text;
  }
  const v = (f: InputField): string => formatNumber(row.inputs[f] ?? 0);
  const base = formatNumber(row.base_score ?? 0);
  let text =
    config.model === "rice"
      ? `RICE = Reach ${v("reach")} × Impact ${v("impact")} × Confidence ${v("confidence")}% ÷ Effort ${v("effort")} = ${base}`
      : `WSJF = (Business value ${v("business_value")} + Time criticality ${v("time_criticality")} + Risk reduction ${v("risk_reduction")}) ÷ Effort ${v("effort")} = ${base}`;
  if (row.risk_multiplier !== 1) {
    text += `; × ${formatNumber(row.risk_multiplier)} for its risk = ${formatNumber(row.score ?? 0)}`;
  }
  text += ".";
  if (row.waits_for.length) {
    const deps = row.waits_for.map((d) => quoted(titles, d)).join(", ");
    text += config.dependencies_block
      ? ` Placed after ${deps}, which it depends on.`
      : ` Depends on ${deps} (dependencies are not blocking in this ranking).`;
  }
  return text;
}

// --- Sensibilidade -------------------------------------------------------------

export const IMPACT_SCALE = [0.25, 0.5, 1, 2, 3];
export const FIBONACCI_SCALE = [1, 2, 3, 5, 8, 13, 20];
// Effort (pessoa-mes): os passos usuais de estimativa.
export const EFFORT_SCALE = [0.25, 0.5, 1, 2, 3, 5, 8, 13, 20];
export const CONFIDENCE_STEP = 10;
export const REACH_STEP_SHARE = 0.25;

export type Direction = "down" | "up";
export type SensitiveField = InputField | "risk";

const RISK_ORDER: Risk[] = ["low", "medium", "high"];

function neighbour(scale: number[], value: number, direction: Direction): number | null {
  if (direction === "up") return scale.find((s) => s > value) ?? null;
  for (let i = scale.length - 1; i >= 0; i--) if (scale[i] < value) return scale[i];
  return null;
}

/**
 * O valor de um passo acima ou abaixo, ou null se nao ha passo (fim da
 * escala). Impact segue a escala RICE; Business value, Time criticality e
 * Risk reduction, a de Fibonacci; Effort, a escala usual de estimativa;
 * Confidence, 10 pontos; Reach, 25% (no minimo 1).
 */
export function stepValue(field: InputField, value: number, direction: Direction): number | null {
  switch (field) {
    case "impact":
      return neighbour(IMPACT_SCALE, value, direction);
    case "business_value":
    case "time_criticality":
    case "risk_reduction":
      return neighbour(FIBONACCI_SCALE, value, direction);
    case "effort":
      return neighbour(EFFORT_SCALE, value, direction);
    case "confidence": {
      const next = direction === "up" ? Math.min(100, value + CONFIDENCE_STEP) : Math.max(0, value - CONFIDENCE_STEP);
      return next === value ? null : next;
    }
    case "reach": {
      const delta = Math.max(1, Math.round(value * REACH_STEP_SHARE));
      const next = direction === "up" ? value + delta : Math.max(0, value - delta);
      return next === value ? null : next;
    }
  }
}

export function stepRisk(risk: Risk, direction: Direction): Risk | null {
  const i = RISK_ORDER.indexOf(risk) + (direction === "up" ? 1 : -1);
  return RISK_ORDER[i] ?? null;
}

export type Override = Partial<Record<InputField, number>> & { risk?: Risk };

/** Os itens com os valores de "e se" no lugar dos salvos. */
export function applyOverrides<T extends RankInput>(items: T[], overrides: Record<string, Override>): T[] {
  return items.map((item) => (overrides[item.item_id] ? { ...item, ...overrides[item.item_id] } : item));
}

export type SensitivityStep = {
  direction: Direction;
  // O valor novo (numero, ou o nome do risco).
  value: number | Risk;
  position: number;
  // Quantas posicoes sobe (positivo) ou desce (negativo).
  change: number;
};

export type SensitivityLine = {
  field: SensitiveField;
  label: string;
  current: number | Risk;
  down: SensitivityStep | null;
  up: SensitivityStep | null;
};

export type Sensitivity = {
  item_id: string;
  position: number;
  lines: SensitivityLine[];
  // As entradas que mais mudam a posicao num passo (mais de uma se empatam);
  // vazio se nenhuma muda.
  most_sensitive: SensitiveField[];
};

function positionOf(rows: LocalRow[], itemId: string): number | null {
  return rows.find((r) => r.item_id === itemId)?.position ?? null;
}

/**
 * "O que muda a posicao": para cada entrada do modelo (e o risco, se ele
 * pesa), um passo para baixo e um para cima, com a posicao que o item teria.
 * So o item muda; os outros ficam como estao. Sem modelo, deterministico.
 */
export function sensitivity(items: RankInput[], config: RankingConfig, itemId: string): Sensitivity | null {
  const position = positionOf(rankItems(items, config), itemId);
  const item = items.find((i) => i.item_id === itemId);
  if (position === null || !item) return null;

  const tryValue = (patch: Override): number | null =>
    positionOf(rankItems(applyOverrides(items, { [itemId]: patch }), config), itemId);

  const lines: SensitivityLine[] = [];
  for (const field of modelInputs(config.model)) {
    const current = item[field];
    if (current === null) continue;
    const step = (direction: Direction): SensitivityStep | null => {
      const value = stepValue(field, current, direction);
      if (value === null) return null;
      const next = tryValue({ [field]: value });
      return next === null ? null : { direction, value, position: next, change: position - next };
    };
    lines.push({ field, label: INPUT_LABELS[field], current, down: step("down"), up: step("up") });
  }
  if (config.risk_penalty && item.risk !== null) {
    const risk = item.risk;
    const step = (direction: Direction): SensitivityStep | null => {
      const value = stepRisk(risk, direction);
      if (value === null) return null;
      const next = tryValue({ risk: value });
      return next === null ? null : { direction, value, position: next, change: position - next };
    };
    lines.push({ field: "risk", label: "Risk", current: risk, down: step("down"), up: step("up") });
  }

  // A mais sensivel: a que move mais num passo; no empate, a que move mais
  // somando os dois sentidos. Empate de novo: todas, na ordem do modelo.
  const keyOf = (line: SensitivityLine): [number, number] => {
    const down = Math.abs(line.down?.change ?? 0);
    const up = Math.abs(line.up?.change ?? 0);
    return [Math.max(down, up), down + up];
  };
  let best: [number, number] = [0, 0];
  for (const line of lines) {
    const key = keyOf(line);
    if (key[0] > best[0] || (key[0] === best[0] && key[1] > best[1])) best = key;
  }
  const most =
    best[0] === 0
      ? []
      : lines.filter((l) => {
          const key = keyOf(l);
          return key[0] === best[0] && key[1] === best[1];
        }).map((l) => l.field);
  return { item_id: itemId, position, lines, most_sensitive: most };
}

/** "#2 → #1 (up 1)", "#2 (no change)". */
export function stepNote(from: number, step: SensitivityStep): string {
  if (step.change === 0) return `#${step.position} (no change)`;
  const n = Math.abs(step.change);
  return `#${from} → #${step.position} (${step.change > 0 ? "up" : "down"} ${n})`;
}

export function fieldValueText(field: SensitiveField, value: number | Risk): string {
  if (typeof value === "string") return value;
  return field === "confidence" ? `${formatNumber(value)}%` : formatNumber(value);
}

/** A linha-resumo do painel. */
export function sensitivitySummary(s: Sensitivity): string {
  if (s.most_sensitive.length === 0) return "One step in any input keeps this item where it is.";
  const lines = s.lines.filter((l) => s.most_sensitive.includes(l.field));
  const parts = lines.flatMap((line) =>
    [line.down, line.up]
      .filter((x): x is SensitivityStep => x !== null && x.change !== 0)
      .map(
        (m) =>
          `${line.label} ${fieldValueText(line.field, line.current)} → ${fieldValueText(line.field, m.value)} moves it to #${m.position}`,
      ),
  );
  const names = lines.map((l) => l.label);
  const list = names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
  return `Most sensitive: ${list}. ${parts.join("; ")}.`;
}

/** Os valores de "e se" pendentes, em texto, para o aviso no topo. */
export function overrideNotes(items: RankInput[], overrides: Record<string, Override>): string[] {
  const notes: string[] = [];
  for (const [id, patch] of Object.entries(overrides)) {
    const item = items.find((i) => i.item_id === id);
    if (!item) continue;
    for (const [field, value] of Object.entries(patch) as [SensitiveField, number | Risk][]) {
      const before = item[field];
      const label = field === "risk" ? "Risk" : INPUT_LABELS[field];
      notes.push(
        `${item.title}: ${label} ${before === null ? "—" : fieldValueText(field, before)} → ${fieldValueText(field, value)}`,
      );
    }
  }
  return notes;
}

// --- Tela: o ranking local com a justificativa guardada -------------------------

export type ServerRanking = { result: RankingResult; configKey: string };

export const configKey = (config: RankingConfig): string =>
  JSON.stringify([
    config.model,
    config.risk_penalty,
    config.dependencies_block,
    config.risk_multipliers.low,
    config.risk_multipliers.medium,
    config.risk_multipliers.high,
  ]);

/** A resposta da API descreve a tabela da tela (mesma configuracao, sem "e se"). */
export function serverMatches(
  config: RankingConfig,
  overrides: Record<string, Override>,
  server: ServerRanking | null,
): boolean {
  return server !== null && server.configKey === configKey(config) && Object.keys(overrides).length === 0;
}

/**
 * As linhas da tela: posicao, score e conta do calculo local (na hora); a
 * justificativa da IA so entra se descreve exatamente esta tabela: a mesma
 * configuracao que a API usou e nenhum valor de "e se" pendente.
 */
export function displayRows(
  items: RankInput[],
  config: RankingConfig,
  overrides: Record<string, Override>,
  server: ServerRanking | null,
): RankedRow[] {
  const titles = new Map(items.map((i) => [i.item_id, i.title]));
  const rows = rankItems(applyOverrides(items, overrides), config);
  const rationale = new Map(
    server && serverMatches(config, overrides, server) ? server.result.rows.map((r) => [r.item_id, r.rationale]) : [],
  );
  return rows.map((row) => ({
    ...row,
    inputs: row.inputs as Record<string, number | null>,
    explanation: explainRow(row, config, titles),
    rationale: rationale.get(row.item_id) ?? null,
  }));
}

// --- Decisao humana (F4-S4, US-068) --------------------------------------------
// A MESMA regra de apply_decisions em apps/api/app/prioritization.py, conferida
// pelos casos "decision_cases" de ranking_cases.json nos dois lados.

export type DecisionAction = "approve" | "change" | "reject";

export type PinDecision = {
  item_id: string;
  action: DecisionAction;
  position: number | null;
  // A ordem em que as decisoes foram tomadas: a mais antiga fica com a vaga.
  order: number;
};

export type DecidedOrder = {
  // A ordem final dos ranqueados (posicao = indice + 1), sem os rejeitados.
  order: string[];
  rejected: string[];
  // Fixados que nao couberam na posicao pedida.
  shifted: string[];
};

/**
 * A ordem calculada com as decisoes humanas por cima: o calculo nunca
 * sobrescreve uma decisao. reject tira o item da ordem; approve e change o
 * fixam na posicao (limitada ao tamanho da lista), e os outros preenchem as
 * vagas na ordem calculada. Conflito: a decisao mais antiga fica com a vaga; a
 * outra vai para a proxima livre abaixo (ou a mais proxima acima). Decisao de
 * item fora da ordem calculada nao se aplica.
 */
export function applyDecisions(rankedIds: string[], decisions: PinDecision[]): DecidedOrder {
  const present = new Set(rankedIds);
  const active = new Map<string, PinDecision>();
  for (const d of [...decisions].sort((a, b) => a.order - b.order)) {
    if (present.has(d.item_id)) active.set(d.item_id, d);
  }
  const rejected = rankedIds.filter((id) => active.get(id)?.action === "reject");
  const pool = rankedIds.filter((id) => !rejected.includes(id));
  const size = pool.length;
  const slots: (string | null)[] = new Array(size).fill(null);
  const shifted: string[] = [];
  const pins = [...active.values()]
    .filter((d) => d.action !== "reject" && d.position !== null)
    .sort((a, b) => a.order - b.order);
  for (const pin of pins) {
    const target = Math.min(Math.max(pin.position ?? 1, 1), size) - 1;
    let slot = -1;
    for (let n = target; n < size; n++) {
      if (slots[n] === null) {
        slot = n;
        break;
      }
    }
    if (slot === -1) {
      for (let n = size - 1; n >= 0; n--) {
        if (slots[n] === null) {
          slot = n;
          break;
        }
      }
    }
    slots[slot] = pin.item_id;
    if (slot !== target) shifted.push(pin.item_id);
  }
  const pinned = new Set(pins.map((p) => p.item_id));
  const rest = pool.filter((id) => !pinned.has(id));
  let next = 0;
  const order = slots.map((s) => s ?? rest[next++]);
  return { order, rejected, shifted };
}
