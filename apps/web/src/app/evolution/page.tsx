import type { Metadata } from "next";

import data from "./data.json";
import type { EvolutionData } from "./evolution";
import { EvolutionView } from "./evolution-view";

export const metadata: Metadata = {
  title: "Evolution — PO Copilot",
  description:
    "How PO Copilot evolved into an AI Product Manager tool: the phases, what each one measured, the backlog with its pull requests and the decisions — all generated from the repository.",
};

// O data.json e gerado por `python -m case.evolution` e commitado: a pagina e
// estatica e nao chama nada em runtime.
export const dynamic = "force-static";

export default function EvolutionPage() {
  return <EvolutionView data={data as unknown as EvolutionData} />;
}
