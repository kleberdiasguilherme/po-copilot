// Dados de exemplo com um clique (trial de 21/12): recrutador e piloto chegam
// sem documento nem CSV. Os arquivos sao copias dos fixtures sinteticos do
// repo (evals/fixtures/...), servidos pelo proprio site em /samples/ — carregar
// nao chama a API nem modelo nenhum: so preenche o formulario. Nada e enviado
// ate o usuario clicar em "Add document" ou "Import". samples.test.mts confere
// que as copias continuam iguais aos fixtures.

export type Sample = {
  /** Caminho no site (apps/web/public). */
  href: string;
  /** O fixture de onde a copia veio, a partir da raiz do repo. */
  fixture: string;
  /** Nome mostrado no formulario, como se fosse o arquivo escolhido. */
  fileName: string;
  /** Titulo do documento no /context. */
  title: string;
};

export const SAMPLE_DOCUMENT: Sample = {
  href: "/samples/subscription-policy.md",
  fixture: "evals/fixtures/rag_docs/subscription-policy.md",
  fileName: "subscription-policy.md",
  title: "Subscription policy (synthetic sample)",
};

export const SAMPLE_FEEDBACK: Sample = {
  href: "/samples/saas_feedback_synthetic.csv",
  fixture: "evals/fixtures/feedback/saas_feedback_synthetic.csv",
  fileName: "saas_feedback_synthetic.csv",
  title: "Synthetic SaaS feedback (300 invented rows)",
};

export const SAMPLE_BUTTON = "Use sample data";

export function sampleLoadedNote(sample: Sample, action: "Add document" | "Import"): string {
  return `Loaded the synthetic sample “${sample.title}” — invented data, nothing real. Nothing was sent: click ${action} to use it.`;
}

/** Reads a sample from the site itself (no API, no model). */
export async function loadSample(sample: Sample, fetcher: typeof fetch = fetch): Promise<string> {
  const response = await fetcher(sample.href);
  if (!response.ok) throw new Error(`sample ${sample.href}: HTTP ${response.status}`);
  return response.text();
}
