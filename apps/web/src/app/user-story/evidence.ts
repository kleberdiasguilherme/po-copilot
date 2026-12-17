// O problema com evidencia da story v3 (F2-S2, US-055). Dados puros, sem
// React, para os testes rodarem no node --test.
//
// O backend ja conferiu cada citacao palavra por palavra: aqui so se mostra.
// Uma afirmacao "evidence" sempre tem citacao; a que nao conferiu chegou como
// "assumption", com "[confirm]".

import { DESCRIPTION_SOURCE_ID } from "./types.ts";
import type { EvidenceCitation, ProblemClaim, UserStory } from "./types.ts";

/** O minimo de um trecho do evento `done` para dar nome a fonte. */
export type SourceTitle = { document_title: string };

/** "S1" -> 0, "S12" -> 11; qualquer outra coisa -> null. */
export function sourceIndex(sourceId: string): number | null {
  const match = /^S(\d+)$/i.exec(sourceId.trim());
  if (!match) return null;
  const index = Number(match[1]) - 1;
  return index >= 0 ? index : null;
}

/**
 * Como a fonte aparece ao lado da afirmacao: "Your description", ou "[S1]
 * Ticket analysis" quando a tela tem os trechos, ou so "[S1]".
 */
export function citationLabel(
  citation: EvidenceCitation,
  sources?: SourceTitle[] | null,
): string {
  if (citation.source_id === DESCRIPTION_SOURCE_ID) return "Your description";
  const index = sourceIndex(citation.source_id);
  const id = citation.source_id.toUpperCase();
  const title = index !== null ? sources?.[index]?.document_title : undefined;
  return title ? `[${id}] ${title}` : `[${id}]`;
}

export type EvidenceSummary = {
  evidence: number;
  fromSources: number;
  assumptions: number;
};

/** Contagens para a linha de resumo acima da secao. */
export function evidenceSummary(story: Pick<UserStory, "problem_and_evidence">): EvidenceSummary {
  const claims = story.problem_and_evidence ?? [];
  const evidence = claims.filter((c) => c.kind === "evidence" && c.citation);
  return {
    evidence: evidence.length,
    fromSources: evidence.filter((c) => c.citation?.source_id !== DESCRIPTION_SOURCE_ID).length,
    assumptions: claims.length - evidence.length,
  };
}

/** A frase do resumo: "2 backed by your documents, 1 by your description, 1 to confirm". */
export function evidenceSummaryText(summary: EvidenceSummary): string {
  const parts = [
    summary.fromSources > 0 && `${summary.fromSources} backed by your documents`,
    summary.evidence - summary.fromSources > 0 &&
      `${summary.evidence - summary.fromSources} by your description`,
    summary.assumptions > 0 && `${summary.assumptions} to confirm`,
  ].filter(Boolean) as string[];
  return parts.join(", ");
}

/**
 * Uma linha de Markdown por afirmacao. Evidencia: a afirmacao, a fonte e a
 * citacao entre aspas. Premissa: so a afirmacao, que ja traz "[confirm]".
 */
export function claimMarkdown(claim: ProblemClaim, sources?: SourceTitle[] | null): string {
  const text = oneLine(claim.claim);
  if (claim.kind !== "evidence" || !claim.citation) return `- ${text}`;
  const quote = oneLine(claim.citation.quote);
  return `- ${text} — ${citationLabel(claim.citation, sources)}: "${quote}"`;
}

function oneLine(text: string): string {
  return text.replace(/\s+/g, " ").trim();
}
