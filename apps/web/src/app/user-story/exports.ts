// Exportacao da story (F2-S5, US-059). Logica pura, sem React e sem navegador:
// roda no `node --test` (exports.test.mts), com um arquivo de snapshot por
// formato em __snapshots__/.
//
// So arquivo ou copia: mandar para o Jira/Linear por API e a F7.
//
// Todo formato preserva as secoes, as premissas com "[confirm]" e as citacoes,
// com um rodape "Sources" que da nome a cada fonte citada. Como importar cada
// arquivo: docs/exports.md.

import { citationLabel, type SourceTitle } from "./evidence.ts";
import {
  citedSources,
  fenceFor,
  gherkinText,
  oneLine,
  SECTION_TITLES,
  sectionItems,
  toJson,
  toMarkdown,
} from "./format.ts";
import { storyLabels } from "./labels.ts";
import type { ProblemClaim, UserStory } from "./types";

export type ExportFormat =
  | "markdown"
  | "json"
  | "jira_csv"
  | "jira_wiki"
  | "azure_csv"
  | "linear";

export type ExportFormatInfo = {
  format: ExportFormat;
  label: string;
  /** Uma linha: para que ferramenta e como entra. */
  hint: string;
  /** Vai no nome do arquivo baixado: "<titulo>.<extension>". */
  extension: string;
  mimeType: string;
  render: (story: UserStory, sources?: SourceTitle[] | null) => string;
};

/** Na ordem da tela. */
export const EXPORT_FORMATS: ExportFormatInfo[] = [
  {
    format: "jira_csv",
    label: "Jira (CSV)",
    hint: "Import into Jira with the CSV importer — one Story per file",
    extension: "jira.csv",
    mimeType: "text/csv",
    render: toJiraCsv,
  },
  {
    format: "jira_wiki",
    label: "Jira (wiki markup)",
    hint: "Paste into a Jira Data Center / Server description",
    extension: "jira.txt",
    mimeType: "text/plain",
    render: toJiraWiki,
  },
  {
    format: "azure_csv",
    label: "Azure DevOps (CSV)",
    hint: "Boards → Work items → Import from CSV",
    extension: "azure-devops.csv",
    mimeType: "text/csv",
    render: toAzureCsv,
  },
  {
    format: "linear",
    label: "Linear (Markdown)",
    hint: "Title on the first line, the rest pastes into the issue description",
    extension: "linear.md",
    mimeType: "text/markdown",
    render: toLinearMarkdown,
  },
  {
    format: "markdown",
    label: "Markdown",
    hint: "Notion, Confluence, GitHub, any Markdown editor",
    extension: "md",
    mimeType: "text/markdown",
    render: toMarkdown,
  },
  {
    format: "json",
    label: "JSON",
    hint: "The structured story, for scripts and other tools",
    extension: "json",
    mimeType: "application/json",
    render: toJson,
  },
];

export function exportFormat(format: ExportFormat): ExportFormatInfo {
  const info = EXPORT_FORMATS.find((item) => item.format === format);
  if (!info) throw new Error(`unknown export format: ${format}`);
  return info;
}

/** "story-self-service-password-reset.jira.csv": sem acento, sem espaco. */
export function exportFilename(story: Pick<UserStory, "title">, format: ExportFormat): string {
  const slug = story.title
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60)
    .replace(/-+$/g, "");
  return `story-${slug || "untitled"}.${exportFormat(format).extension}`;
}

// --- As listas comuns ----------------------------------------------------------

type ListSection =
  | "assumptions"
  | "definition_of_done"
  | "edge_cases"
  | "open_questions"
  | "out_of_scope";

// A ordem de format.SECTION_ORDER, sem as secoes que tem forma propria.
const LIST_AFTER_CRITERIA: ListSection[] = [
  "definition_of_done",
  "edge_cases",
  "open_questions",
  "out_of_scope",
];

function nonEmpty(items: string[]): string[] {
  return items.map(oneLine).filter(Boolean);
}

/** A citacao de uma afirmacao: "[S1] Ticket analysis: "quote"" — ou null. */
function claimCitation(claim: ProblemClaim, sources?: SourceTitle[] | null) {
  if (claim.kind !== "evidence" || !claim.citation) return null;
  return {
    label: citationLabel(claim.citation, sources),
    quote: oneLine(claim.citation.quote),
  };
}

// --- Jira: wiki markup -----------------------------------------------------------

// Os caracteres que o wiki markup do Jira le como formatacao ou link. Sem o
// escape, "[confirm]" viraria um link para uma pagina "confirm".
const WIKI_SPECIAL = /[[\]{}|*_^~+!]/g;

function wiki(text: string): string {
  return oneLine(text).replace(/\\/g, "&#92;").replace(WIKI_SPECIAL, (char) => `\\${char}`);
}

/**
 * A story em wiki markup do Jira. E a descricao do CSV do Jira (o importador
 * converte wiki markup) e o texto para colar numa descricao do Jira Data
 * Center / Server. O titulo nao vai: no Jira ele e o Summary.
 */
export function toJiraWiki(story: UserStory, sources?: SourceTitle[] | null): string {
  const soThat = oneLine(story.so_that).replace(/\.$/, "");
  const l = storyLabels(story);
  const blocks = [
    `*${l.asA}* ${wiki(story.as_a)}, *${l.iWant}* ${wiki(story.i_want)}, *${l.soThat}* ${wiki(soThat)}.`,
  ];
  if (story.size_warning.too_big) {
    const lines = [`*Size warning:* ${wiki(story.size_warning.reason)}`];
    for (const split of story.size_warning.split_suggestion ?? []) {
      lines.push(`# *${wiki(split.title)}* — ${wiki(split.reason)}`);
    }
    blocks.push(lines.join("\n"));
  }

  const claims = story.problem_and_evidence ?? [];
  if (claims.length > 0) {
    const items = claims.map((claim) => {
      const citation = claimCitation(claim, sources);
      return citation
        ? `* ${wiki(claim.claim)} — _${wiki(citation.label)}_: "${wiki(citation.quote)}"`
        : `* ${wiki(claim.claim)}`;
    });
    blocks.push(`h2. ${SECTION_TITLES.problem_and_evidence}\n${items.join("\n")}`);
  }

  const wikiList = (section: ListSection) => {
    const items = nonEmpty(sectionItems(story, section));
    if (items.length > 0) {
      blocks.push(`h2. ${SECTION_TITLES[section]}\n${items.map((i) => `* ${wiki(i)}`).join("\n")}`);
    }
  };
  wikiList("assumptions");
  if (story.acceptance_criteria.length > 0) {
    // {noformat} nao formata nada la dentro: o Gherkin sai como esta. So o
    // proprio marcador fecharia o bloco antes da hora.
    const body = gherkinText(story.acceptance_criteria, l).replace(/\{noformat\}/gi, "{ noformat}");
    blocks.push(`h2. ${SECTION_TITLES.acceptance_criteria}\n{noformat}\n${body}\n{noformat}`);
  }
  LIST_AFTER_CRITERIA.forEach(wikiList);

  const metric = story.success_metric;
  const metricLines = [
    `* *Metric:* ${wiki(metric.metric)}`,
    `* *How to measure:* ${wiki(metric.how_to_measure)}`,
  ];
  if (metric.baseline?.trim()) metricLines.push(`* *Baseline:* ${wiki(metric.baseline)}`);
  blocks.push(`h2. ${SECTION_TITLES.success_metric}\n${metricLines.join("\n")}`);

  const footer = citedSources(story, sources);
  if (footer.length > 0) {
    blocks.push(`----\nh3. Sources\n${footer.map((label) => `* ${wiki(label)}`).join("\n")}`);
  }
  return blocks.join("\n\n") + "\n";
}

// --- CSV ---------------------------------------------------------------------------

/**
 * Uma celula RFC 4180: sempre entre aspas, aspas dobradas. Uma celula que
 * comeca com = + - @ (ou tab/CR) ganha um apostrofo: o Excel e o Sheets a
 * executariam como formula ao abrir o arquivo.
 */
export function csvCell(value: string): string {
  const safe = /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
  return `"${safe.replace(/"/g, '""')}"`;
}

function csv(rows: string[][]): string {
  // CRLF entre as linhas, como pede a RFC; dentro de uma celula, \n.
  return rows.map((row) => row.map(csvCell).join(",")).join("\r\n") + "\r\n";
}

// O Summary do Jira e o Title do Azure DevOps aceitam ate 255 caracteres.
function summary(story: UserStory): string {
  return oneLine(story.title).slice(0, 255);
}

/** Uma label que diz de onde a issue veio, para achar as importadas. */
export const EXPORT_LABEL = "po-copilot";

/**
 * CSV para o importador do Jira (Cloud ou Data Center): uma linha, issue type
 * Story, a descricao inteira em wiki markup (o importador converte).
 */
export function toJiraCsv(story: UserStory, sources?: SourceTitle[] | null): string {
  return csv([
    ["Summary", "Issue Type", "Labels", "Description"],
    [summary(story), "Story", EXPORT_LABEL, toJiraWiki(story, sources).trimEnd()],
  ]);
}

// --- Azure DevOps: HTML nos campos -----------------------------------------------

function html(text: string): string {
  return oneLine(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function htmlList(items: string[]): string {
  return `<ul>${items.map((item) => `<li>${item}</li>`).join("")}</ul>`;
}

/**
 * O campo Description do Azure DevOps (HTML): tudo menos os criterios, que
 * vao no campo proprio "Acceptance Criteria".
 */
export function azureDescription(story: UserStory, sources?: SourceTitle[] | null): string {
  const soThat = oneLine(story.so_that).replace(/\.$/, "");
  const l = storyLabels(story);
  const parts = [
    `<p><b>${l.asA}</b> ${html(story.as_a)}, <b>${l.iWant}</b> ${html(story.i_want)}, <b>${l.soThat}</b> ${html(soThat)}.</p>`,
  ];
  if (story.size_warning.too_big) {
    parts.push(`<p><b>Size warning:</b> ${html(story.size_warning.reason)}</p>`);
    const splits = story.size_warning.split_suggestion ?? [];
    if (splits.length > 0) {
      parts.push(
        `<ol>${splits.map((s) => `<li><b>${html(s.title)}</b> — ${html(s.reason)}</li>`).join("")}</ol>`,
      );
    }
  }
  const claims = story.problem_and_evidence ?? [];
  if (claims.length > 0) {
    const items = claims.map((claim) => {
      const citation = claimCitation(claim, sources);
      return citation
        ? `${html(claim.claim)} — <i>${html(citation.label)}</i>: &quot;${html(citation.quote)}&quot;`
        : html(claim.claim);
    });
    parts.push(`<h2>${SECTION_TITLES.problem_and_evidence}</h2>${htmlList(items)}`);
  }
  for (const section of ["assumptions", ...LIST_AFTER_CRITERIA] as ListSection[]) {
    const items = nonEmpty(sectionItems(story, section));
    if (items.length > 0) {
      parts.push(`<h2>${SECTION_TITLES[section]}</h2>${htmlList(items.map(html))}`);
    }
  }
  const metric = story.success_metric;
  const metricItems = [
    `<b>Metric:</b> ${html(metric.metric)}`,
    `<b>How to measure:</b> ${html(metric.how_to_measure)}`,
  ];
  if (metric.baseline?.trim()) metricItems.push(`<b>Baseline:</b> ${html(metric.baseline)}`);
  parts.push(`<h2>${SECTION_TITLES.success_metric}</h2>${htmlList(metricItems)}`);

  const footer = citedSources(story, sources);
  if (footer.length > 0) {
    parts.push(`<hr><p><b>Sources</b></p>${htmlList(footer.map(html))}`);
  }
  return parts.join("");
}

/** O campo Acceptance Criteria (HTML): os cenarios Gherkin num <pre>. */
export function azureAcceptanceCriteria(story: UserStory): string {
  if (story.acceptance_criteria.length === 0) return "";
  const body = gherkinText(story.acceptance_criteria, storyLabels(story))
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
  return `<pre>${body}</pre>`;
}

/**
 * CSV de importacao de work items do Azure DevOps: tipo User Story (processo
 * Agile; Scrum usa "Product Backlog Item" — docs/exports.md), titulo,
 * descricao e criterios em HTML, e a tag.
 */
export function toAzureCsv(story: UserStory, sources?: SourceTitle[] | null): string {
  return csv([
    ["Work Item Type", "Title", "Description", "Acceptance Criteria", "Tags"],
    [
      "User Story",
      summary(story),
      azureDescription(story, sources),
      azureAcceptanceCriteria(story),
      EXPORT_LABEL,
    ],
  ]);
}

// --- Linear: Markdown de issue ------------------------------------------------------

/**
 * Markdown no formato de uma issue do Linear: a primeira linha e o titulo (sem
 * "#", para colar no campo Title), o resto e a descricao. Premissas e
 * Definition of done viram checklist — o Linear mostra caixas de marcar.
 */
export function toLinearMarkdown(story: UserStory, sources?: SourceTitle[] | null): string {
  const soThat = oneLine(story.so_that).replace(/\.$/, "");
  const l = storyLabels(story);
  const blocks = [
    oneLine(story.title),
    `**${l.asA}** ${oneLine(story.as_a)}, **${l.iWant}** ${oneLine(story.i_want)}, **${l.soThat}** ${soThat}.`,
  ];
  if (story.size_warning.too_big) {
    const lines = [`> **Size warning:** ${oneLine(story.size_warning.reason)}`];
    (story.size_warning.split_suggestion ?? []).forEach((split, index) => {
      if (index === 0) lines.push(">", "> Suggested split:");
      lines.push(`> ${index + 1}. **${oneLine(split.title)}** — ${oneLine(split.reason)}`);
    });
    blocks.push(lines.join("\n"));
  }
  const claims = story.problem_and_evidence ?? [];
  if (claims.length > 0) {
    const items = claims.map((claim) => {
      const citation = claimCitation(claim, sources);
      return citation
        ? `- ${oneLine(claim.claim)} — *${citation.label}*: "${citation.quote}"`
        : `- ${oneLine(claim.claim)}`;
    });
    blocks.push(`## ${SECTION_TITLES.problem_and_evidence}\n\n${items.join("\n")}`);
  }
  const list = (section: ListSection, checklist: boolean) => {
    const items = nonEmpty(sectionItems(story, section));
    if (items.length === 0) return;
    const bullet = checklist ? "- [ ] " : "- ";
    blocks.push(`## ${SECTION_TITLES[section]}\n\n${items.map((i) => bullet + i).join("\n")}`);
  };
  list("assumptions", true);
  if (story.acceptance_criteria.length > 0) {
    const body = gherkinText(story.acceptance_criteria, l);
    const fence = fenceFor(body);
    blocks.push(`## ${SECTION_TITLES.acceptance_criteria}\n\n${fence}gherkin\n${body}\n${fence}`);
  }
  list("definition_of_done", true);
  list("edge_cases", false);
  list("open_questions", false);
  list("out_of_scope", false);

  const metric = story.success_metric;
  const metricLines = [
    `- **Metric:** ${oneLine(metric.metric)}`,
    `- **How to measure:** ${oneLine(metric.how_to_measure)}`,
  ];
  if (metric.baseline?.trim()) metricLines.push(`- **Baseline:** ${oneLine(metric.baseline)}`);
  blocks.push(`## ${SECTION_TITLES.success_metric}\n\n${metricLines.join("\n")}`);

  const footer = citedSources(story, sources);
  if (footer.length > 0) {
    blocks.push(`---\n\n**Sources**\n\n${footer.map((label) => `- ${label}`).join("\n")}`);
  }
  return blocks.join("\n\n") + "\n";
}
