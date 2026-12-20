"use client";

import {
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
  type RefObject,
} from "react";

import Link from "next/link";

import {
  formatSize,
  parseDocuments,
  readWorkspace,
  workspaceHeaders,
  type DocumentItem,
  type WorkspaceCredentials,
} from "../context/workspace";
import { backlogFromStoryHref } from "../backlog/backlog";
import {
  parsePilotStatus,
  pilotExhausted,
  pilotHeaders,
  pilotModeText,
  type PilotStatus,
} from "../pilot/pilot";
import { YOU_ARE_HERE } from "../status";
import { markAwake, wakeApi } from "../wake";
import { YouAreHere } from "../you-are-here";
import {
  browserSessionStorage,
  byokHeaders,
  demoExhausted,
  EMPTY_BYOK,
  isKeyFormat,
  keyModelMismatch,
  modeText,
  modelCost,
  modelLabel,
  notEvaluatedModels,
  parseQuota,
  readByok,
  usingOwnKey,
  writeByok,
  type ByokSettings,
  type Quota,
} from "./byok";
import {
  EXAMPLE_CONSENT_HINT,
  EXAMPLE_CONSENT_LABEL,
  FEEDBACK_REASONS,
  feedbackPayload,
  type FeedbackReason,
  type Vote,
} from "./feedback";
import {
  SECTION_TITLES,
  sectionMarkdown,
  storyMarkdown,
  toJson,
  toMarkdown,
  withoutConfirm,
  type StorySection,
} from "./format";
import { storyLabels, type StoryLabels } from "./labels";
import { EXPORT_FORMATS, exportFilename, type ExportFormat } from "./exports";
import {
  descriptionError,
  historyStorageLabel,
  INPUT_EXAMPLES,
  inputNotes,
  PLACEHOLDER,
} from "./input-guide";
import { isTooBig, reviewStage, splitOptions, withKnownFacts } from "./next-steps";
import { citationLabel, evidenceSummary, evidenceSummaryText } from "./evidence";
import {
  applyDraft,
  EDITABLE_TITLES,
  editorFields,
  editedSections,
  saveEdit,
  sectionDraft,
  type EditableSection,
  type SectionDraft,
} from "./edits";
import {
  actionsFor,
  applyRefinement,
  editsAtRisk,
  REFINE_ACTIONS,
  REFINE_KEPT_NOTE,
  refineFailureMessage,
  requestRefinement,
  type RefineAction,
  type Refinement,
} from "./refine";
import {
  compareStories,
  defaultPair,
  latestVersion,
  versionLabel,
  versionsOf,
  withVersion,
  type DiffLine,
  type StoryVersion,
} from "./versions";
import {
  addToHistory,
  browserStorage,
  isOutOfDate,
  readDraft,
  readHistory,
  removeFromHistory,
  updateInHistory,
  writeDraft,
  writeHistory,
  type SavedGeneration,
} from "./saved";
import {
  canStoreInWorkspace,
  mergeHistories,
  parseStoredStories,
  storyRecordPayload,
} from "./story-store";
import {
  feedbackHref,
  parseStoryOpportunity,
  storyFromSearch,
  takeHandoff,
  type OpportunityHandoff,
  type StoryOpportunity,
} from "./opportunity";
import {
  EMPTY_OPTIONS,
  filledCount,
  keepExisting,
  LANGUAGE_OPTIONS,
  NO_SOURCES,
  OPTION_FIELDS,
  OPTION_LIMITS,
  parseStorySources,
  readOptions,
  requestBody,
  sourcesError,
  sourcesNote,
  sourcesPayload,
  toggleDocument,
  writeOptions,
  type OutputLanguage,
  type SourceChoice,
  type StoryOptions,
  type StorySource,
} from "./story-options";
import {
  DESCRIPTION_MAX,
  DESCRIPTION_MIN,
  type AcceptanceCriterion,
  type PartialUserStory,
  type UserStory,
} from "./types";

const API_URL = process.env.NEXT_PUBLIC_API_URL;

// O codigo que trata a chave, para quem quiser conferir a promessa do painel.
const KEY_HANDLING_CODE_URL =
  "https://github.com/kleberdiasguilherme/po-copilot/blob/main/apps/api/app/log_redaction.py";
const ANTHROPIC_CONSOLE_KEYS_URL = "https://console.anthropic.com/settings/keys";

// Sem nenhum byte novo por este tempo, a geracao e dada como travada. Com
// streaming o relogio zera a cada trecho: uma geracao longa mas viva nao cai.
const IDLE_TIMEOUT_MS = 20000;

type State =
  | { kind: "idle" }
  | { kind: "waking"; startedAt: number }
  | { kind: "loading"; startedAt: number }
  | { kind: "streaming"; startedAt: number; story: PartialUserStory }
  // offerKey: o demo barrou (429) e a pessoa ainda nao usa a propria chave.
  | { kind: "error"; message: string; story?: PartialUserStory; offerKey?: boolean };

type StreamEvent = { event: string; data: unknown };

// O evento `done`. Uma API anterior a US-042 manda so a story; `sources` (F2-S1)
// e null sem fontes pedidas.
type DoneEvent = {
  story: UserStory;
  generation_id?: string;
  prompt_version?: string;
  sources?: unknown;
  // F3-S4: a oportunidade de origem, ou null.
  opportunity?: unknown;
};

// Onde a story na tela esta guardada (US-056): so no navegador, ou tambem no
// workspace do visitante.
type StoreState = "browser" | "saving" | "workspace" | "failed";

// O refinamento dirigido (US-057): em andamento, esperando o usuario decidir
// sobre uma edicao dele, ou o resultado da ultima acao.
type RefineState =
  | { kind: "idle" }
  | { kind: "running"; action: RefineAction; section: EditableSection }
  | { kind: "confirm"; refinement: Refinement; atRisk: EditableSection[] }
  | { kind: "done"; tone: "ok" | "info" | "error"; message: string; offerKey?: boolean };

// Um refinamento e uma chamada curta, sem streaming: alem disto, cancela.
const REFINE_TIMEOUT_MS = 45000;

type DocumentsState =
  | { kind: "idle" }
  | { kind: "loading" }
  | { kind: "ready"; documents: DocumentItem[] }
  | { kind: "missing" }
  | { kind: "error" };

// O formato do generation_id da API: uuid4 em hex. So com ele o voto e aceito.
const GENERATION_ID = /^[0-9a-f]{32}$/;

/**
 * Sem NEXT_PUBLIC_API_URL (rodando local sem backend, ou num preview) o
 * formulario fica desabilitado com um aviso, em vez de falhar a cada clique.
 */
export function Generator({ children }: { children?: ReactNode }) {
  const [description, setDescription] = useState("");
  const [state, setState] = useState<State>({ kind: "idle" });
  // Liga depois da primeira tentativa de enviar: a mensagem de minimo nao
  // aparece enquanto a pessoa ainda esta digitando a primeira frase.
  const [attempted, setAttempted] = useState(false);
  // A ultima story concluida e as anteriores (US-040). Vivem no localStorage.
  const [result, setResult] = useState<SavedGeneration | null>(null);
  const [history, setHistory] = useState<SavedGeneration[]>([]);
  // So grava depois de ler: senao o estado vazio do primeiro render
  // sobrescreveria o rascunho salvo antes de ele ser restaurado.
  const [restored, setRestored] = useState(false);
  // "Use your own Anthropic key" (US-046) e a cota do demo (US-047).
  const [byok, setByok] = useState<ByokSettings>(EMPTY_BYOK);
  const [byokOpen, setByokOpen] = useState(false);
  const [quota, setQuota] = useState<Quota | null>(null);
  // F9-S1 (US-090): com um codigo de convite, o modo e "Pilot".
  const [pilot, setPilot] = useState<PilotStatus | null>(null);
  // Contexto e campos opcionais (US-054). Os campos ficam no localStorage; a
  // escolha de fontes vale so nesta visita.
  const [options, setOptions] = useState<StoryOptions>(EMPTY_OPTIONS);
  const [contextOpen, setContextOpen] = useState(false);
  const [workspace, setWorkspace] = useState<WorkspaceCredentials | null>(null);
  const [sourceChoice, setSourceChoice] = useState<SourceChoice>(NO_SOURCES);
  const [documents, setDocuments] = useState<DocumentsState>({ kind: "idle" });
  const [storeState, setStoreState] = useState<StoreState>("browser");
  const [refineState, setRefineState] = useState<RefineState>({ kind: "idle" });
  // F3-S4 (US-064): a story sai de uma oportunidade de feedback; as linhas do
  // tema vao como fontes. Vale ate o PO tirar.
  const [fromOpportunity, setFromOpportunity] = useState<OpportunityHandoff | null>(null);
  // ?story=<id>: a story a abrir quando o historico chegar (link da /feedback).
  const [pendingStory, setPendingStory] = useState<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const keyInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => () => controllerRef.current?.abort(), []);
  useFirstContentMeasure(state);

  // O storage so existe no navegador: a leitura espera a montagem, e o HTML do
  // servidor e o do primeiro render continuam iguais.
  useEffect(() => {
    const storage = browserStorage();
    const draft = readDraft(storage);
    /* eslint-disable react-hooks/set-state-in-effect -- sincroniza com o
       localStorage, um sistema externo que so existe depois da montagem */
    if (draft) {
      setDescription(draft.description);
      setResult(draft.result);
    }
    setHistory(readHistory(storage));
    const savedKey = readByok(browserSessionStorage(), storage);
    setByok(savedKey);
    if (savedKey.apiKey) setByokOpen(true);
    const savedOptions = readOptions(storage);
    setOptions(savedOptions);
    if (filledCount(savedOptions) > 0) setContextOpen(true);
    const savedWorkspace = readWorkspace(storage);
    setWorkspace(savedWorkspace);
    // Vindo do "Create story from opportunity": a descricao preenchida e as
    // linhas do tema como fontes. So no mesmo workspace (o token esta aqui).
    const handoff = takeHandoff(storage);
    if (handoff && savedWorkspace && savedWorkspace.id === handoff.workspaceId) {
      setDescription(handoff.description);
      setFromOpportunity(handoff);
    }
    setPendingStory(storyFromSearch(window.location.search));
    setRestored(true);
    /* eslint-enable react-hooks/set-state-in-effect */
  }, []);

  // O link "story criada a partir desta oportunidade" abre a story quando ela
  // aparece no historico (local, ou trazido do workspace).
  useEffect(() => {
    if (!pendingStory) return;
    const item = history.find((h) => h.generationId === pendingStory);
    if (!item) return;
    /* eslint-disable react-hooks/set-state-in-effect -- reage ao historico que chegou */
    setPendingStory(null);
    setDescription(item.input);
    setResult(item);
    /* eslint-enable react-hooks/set-state-in-effect */
  }, [history, pendingStory]);

  useEffect(() => {
    if (restored) writeDraft(browserStorage(), { description, result });
  }, [restored, description, result]);

  useEffect(() => {
    if (restored) writeByok(browserSessionStorage(), browserStorage(), byok);
  }, [restored, byok]);

  useEffect(() => {
    if (restored) writeOptions(browserStorage(), options);
  }, [restored, options]);

  // A lista de documentos so e pedida com o painel aberto: cada pedido acorda o
  // banco gratuito, e quem nao usa fontes nao precisa disso.
  useEffect(() => {
    if (!API_URL || !contextOpen || !workspace || documents.kind !== "idle") return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- busca numa API externa
    setDocuments({ kind: "loading" });
    fetch(`${API_URL}/api/workspaces/${workspace.id}/documents`, {
      headers: workspaceHeaders(workspace),
    })
      .then(async (response) => {
        if (response.status === 404) return setDocuments({ kind: "missing" });
        const parsed = response.ok ? parseDocuments(await response.json()) : null;
        if (!parsed) return setDocuments({ kind: "error" });
        setDocuments({ kind: "ready", documents: parsed });
        setSourceChoice((current) =>
          keepExisting(
            current,
            parsed.map((d) => d.document_id),
          ),
        );
      })
      .catch(() => setDocuments({ kind: "error" }));
  }, [contextOpen, workspace, documents.kind]);

  async function refreshQuota() {
    if (!API_URL) return;
    try {
      const response = await fetch(`${API_URL}/api/quota`);
      const next = response.ok ? parseQuota(await response.json()) : null;
      setQuota(next);
      const invite = pilotHeaders();
      let pilotNow: PilotStatus | null = null;
      if (Object.keys(invite).length > 0) {
        const pilotResponse = await fetch(`${API_URL}/api/pilot`, { headers: invite });
        pilotNow = pilotResponse.ok ? parsePilotStatus(await pilotResponse.json()) : null;
      }
      setPilot(pilotNow);
      if (pilotNow ? pilotExhausted(pilotNow) : demoExhausted(next)) setByokOpen(true);
    } catch {
      // Servidor dormindo ou fora: o indicador diz so o modo, sem numero.
      setQuota(null);
    }
  }

  // A cota so le os limites, nao gasta nada (US-047). Pedir na montagem tambem
  // comeca a acordar o servidor gratuito, como o indicador da home.
  useEffect(() => {
    // O setState so roda depois da resposta da API, um sistema externo.
    // eslint-disable-next-line react-hooks/set-state-in-effect -- veja acima
    void refreshQuota();
  }, []);

  function offerOwnKey() {
    setByokOpen(true);
    // Depois de o <details> abrir, o campo ja existe para receber o foco.
    requestAnimationFrame(() => keyInputRef.current?.focus());
  }

  useEffect(() => {
    if (restored) writeHistory(browserStorage(), history);
  }, [restored, history]);

  // Com workspace, as stories guardadas nele entram no historico (US-056): a
  // edicao feita antes de limpar o navegador, ou noutra aba, volta. Uma vez por
  // visita; sem workspace, nada e pedido e o banco gratuito continua dormindo.
  const workspaceId = workspace?.id;
  useEffect(() => {
    if (!API_URL || !restored || !workspace) return;
    let cancelled = false;
    fetch(`${API_URL}/api/workspaces/${workspace.id}/stories`, {
      headers: workspaceHeaders(workspace),
    })
      .then(async (response) => {
        if (cancelled || !response.ok) return;
        const remote = parseStoredStories(await response.json());
        if (remote.length === 0) return;
        setHistory((current) => mergeHistories(current, remote));
        // A story na tela pode ter uma edicao mais nova no workspace.
        setResult((current) => {
          if (!current) return current;
          const [newest] = mergeHistories([current], remote.filter(
            (item) => item.generationId === current.generationId,
          ));
          return newest ?? current;
        });
      })
      .catch(() => {
        // Servidor dormindo ou fora: o historico local continua valendo.
      });
    return () => {
      cancelled = true;
    };
    // So o id importa: o mesmo workspace nao e pedido de novo.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [restored, workspaceId]);

  /**
   * Grava a story no workspace, se houver um; senao ela fica so no navegador.
   * Toda gravacao daqui cria uma versao (US-058): vai junto a mais nova.
   */
  async function storeInWorkspace(saved: SavedGeneration) {
    if (!API_URL || !workspace || !canStoreInWorkspace(saved)) {
      setStoreState("browser");
      return;
    }
    setStoreState("saving");
    try {
      const response = await fetch(
        `${API_URL}/api/workspaces/${workspace.id}/stories/${saved.generationId}`,
        {
          method: "PUT",
          headers: { "Content-Type": "application/json", ...workspaceHeaders(workspace) },
          body: JSON.stringify(storyRecordPayload(saved, latestVersion(saved))),
        },
      );
      setStoreState(response.ok ? "workspace" : "failed");
    } catch {
      setStoreState("failed");
    }
  }

  /** A story mudou: tela, historico e workspace recebem a mesma versao. */
  function commit(next: SavedGeneration) {
    setResult(next);
    setHistory((current) => updateInHistory(current, next));
    void storeInWorkspace(next);
  }

  // Uma secao editada (US-056) vira uma versao do usuario (US-058).
  function saveSectionEdit(section: EditableSection, story: UserStory) {
    if (!result) return;
    const next = saveEdit(result, section, story);
    if (next === result) return;
    setRefineState({ kind: "idle" });
    commit(withVersion(next, "user", "edit", section));
  }

  // O patch do refinamento na story. `replace`: as secoes editadas que o
  // usuario confirmou trocar.
  function applyRefined(refinement: Refinement, replace: EditableSection[]) {
    if (!result) return;
    const outcome = applyRefinement(result, refinement, replace);
    const what = REFINE_ACTIONS[refinement.action].label;
    const where = EDITABLE_TITLES[refinement.section].toLowerCase();
    if (!outcome.changed) {
      setRefineState({
        kind: "done",
        tone: "info",
        message:
          outcome.kept.length > 0
            ? `Kept your edits in ${where} — nothing changed.`
            : `${what} on ${where}: the AI returned the same text — nothing changed.`,
      });
      return;
    }
    commit(outcome.saved);
    const version = latestVersion(outcome.saved);
    setRefineState({
      kind: "done",
      tone: "ok",
      message: `${what} on ${where}${version ? ` — saved as v${version.number}` : ""}. Compare it with the previous version below.`,
    });
  }

  // Refinamento dirigido (US-057): so o resumo e a secao vao ao modelo.
  async function refineSection(action: RefineAction, section: EditableSection) {
    if (!API_URL || !result || busy) return;
    if (byok.apiKey.trim() && !isKeyFormat(byok.apiKey)) {
      offerOwnKey();
      return;
    }
    const ownKey = usingOwnKey(byok);
    setRefineState({ kind: "running", action, section });
    const controller = new AbortController();
    const awake = await wakeApi(API_URL, { signal: controller.signal });
    if (!awake) {
      setRefineState({
        kind: "done",
        tone: "error",
        message: `The demo server did not wake up in time. Try again shortly. ${REFINE_KEPT_NOTE}`,
      });
      return;
    }
    const timer = setTimeout(() => controller.abort(), REFINE_TIMEOUT_MS);
    // F8-S3 (US-086): a falha nunca toca a story salva; so um "refined" e aplicado.
    try {
      const outcome = await requestRefinement(
        fetch,
        `${API_URL}/api/user-story/refine`,
        byokHeaders(byok),
        result.story,
        action,
        section,
        controller.signal,
      );
      markAwake();
      if (outcome.kind === "failed") {
        const demoBlocked = !ownKey && (outcome.status === 429 || outcome.status === 503);
        setRefineState({
          kind: "done",
          tone: "error",
          message: refineFailureMessage(outcome.status, outcome.body),
          offerKey: demoBlocked,
        });
        return;
      }
      if (outcome.kind === "unexpected") {
        setRefineState({
          kind: "done",
          tone: "error",
          message: `The API returned an unexpected answer. Try again. ${REFINE_KEPT_NOTE}`,
        });
        return;
      }
      const { refinement } = outcome;
      // Secao editada pelo usuario: pergunta antes de trocar (US-056).
      const atRisk = editsAtRisk(result, refinement);
      if (atRisk.length > 0) {
        setRefineState({ kind: "confirm", refinement, atRisk });
        return;
      }
      applyRefined(refinement, []);
    } catch {
      setRefineState({
        kind: "done",
        tone: "error",
        message: controller.signal.aborted
          ? `The refinement took too long and was cancelled. Try again. ${REFINE_KEPT_NOTE}`
          : refineFailureMessage(null, null),
      });
    } finally {
      clearTimeout(timer);
      if (!ownKey) void refreshQuota();
    }
  }

  const trimmed = description.trim();
  const busy =
    state.kind === "waking" ||
    state.kind === "loading" ||
    state.kind === "streaming" ||
    refineState.kind === "running";
  const generating = busy && refineState.kind !== "running";
  const inputDisabled = !API_URL || busy;
  // O botao fica clicavel com entrada curta: desabilitado, a falha era muda.
  // O clique mostra o porque e nao envia nada.
  const validationError = attempted ? descriptionError(description) : null;

  // Exemplos, recortes sugeridos e o bloco "Known facts" preenchem o campo do
  // mesmo jeito. O foco leva a tela de volta ao campo, perto do Generate.
  function fillDescription(text: string) {
    setDescription(text);
    setAttempted(false);
    textareaRef.current?.focus();
  }

  function openSaved(item: SavedGeneration) {
    if (busy) return;
    setDescription(item.input);
    setResult(item);
    setAttempted(false);
    setState({ kind: "idle" });
    setRefineState({ kind: "idle" });
    setStoreState(workspace && canStoreInWorkspace(item) ? "workspace" : "browser");
  }

  function deleteSaved(generationId: string) {
    setHistory((current) => removeFromHistory(current, generationId));
    // Apagada aqui, apagada no workspace: senao ela voltaria na proxima visita.
    if (API_URL && workspace && /^[0-9a-f]{32}$/.test(generationId)) {
      void fetch(`${API_URL}/api/workspaces/${workspace.id}/stories/${generationId}`, {
        method: "DELETE",
        headers: workspaceHeaders(workspace),
      }).catch(() => undefined);
    }
  }

  function finish(done: DoneEvent, input: string) {
    const generationId = done.generation_id ?? "";
    // A geracao e a versao 1 (US-058).
    const saved = withVersion(
      {
        // Sem id da API (versao anterior), um id local so para o historico.
        generationId: GENERATION_ID.test(generationId) ? generationId : `local-${Date.now()}`,
        promptVersion: done.prompt_version ?? "",
        createdAt: new Date().toISOString(),
        input,
        story: done.story,
        sources: parseStorySources(done.sources),
        opportunity: parseStoryOpportunity(done.opportunity),
      },
      "ai",
      "generate",
      null,
    );
    setResult(saved);
    setHistory((current) => addToHistory(current, saved));
    setState({ kind: "idle" });
    setRefineState({ kind: "idle" });
    void storeInWorkspace(saved);
  }

  async function generate(event?: FormEvent) {
    event?.preventDefault();
    if (!API_URL || busy) return;
    if (descriptionError(description)) {
      setAttempted(true);
      textareaRef.current?.focus();
      return;
    }

    // Chave digitada fora do formato: avisar aqui, e nao cair no demo calado.
    if (byok.apiKey.trim() && !isKeyFormat(byok.apiKey)) {
      offerOwnKey();
      return;
    }
    const ownKey = usingOwnKey(byok);

    // Fontes ligadas sem documento marcado: avisar no painel, e nao gerar sem
    // fonte calado.
    if (sourcesError(sourceChoice)) {
      setContextOpen(true);
      return;
    }
    const opportunityId = fromOpportunity?.opportunity.opportunity_id ?? null;
    const body = requestBody(trimmed, options, workspace, sourceChoice, opportunityId);
    const withSources =
      workspace !== null &&
      (opportunityId !== null || sourcesPayload(workspace, sourceChoice) !== undefined);

    const controller = new AbortController();
    controllerRef.current = controller;

    // O servidor pode estar dormindo (ADR-007). Acordar vem antes da geracao, e
    // fora do relogio dela: o minuto de wake-up nao conta como geracao travada.
    setState({ kind: "loading", startedAt: Date.now() });
    const awake = await wakeApi(API_URL, {
      signal: controller.signal,
      onSlow: () => setState({ kind: "waking", startedAt: Date.now() }),
    });
    if (controller.signal.aborted) return;
    if (!awake) {
      setState({
        kind: "error",
        message:
          "The demo server did not wake up in time. The free tier can take a minute or two — try again shortly.",
      });
      return;
    }

    let timer = setTimeout(() => controller.abort(), IDLE_TIMEOUT_MS);
    const keepAlive = () => {
      clearTimeout(timer);
      timer = setTimeout(() => controller.abort(), IDLE_TIMEOUT_MS);
    };

    const startedAt = Date.now();
    performance.clearMarks(CLICK_MARK);
    performance.mark(CLICK_MARK);
    setState({ kind: "loading", startedAt });

    // O ultimo parcial recebido: se o stream falhar, ele fica na tela com o erro.
    let story: PartialUserStory | undefined;

    try {
      const response = await fetch(`${API_URL}/api/user-story/stream`, {
        method: "POST",
        // Com a chave do visitante, ela vai so neste cabecalho (ADR-009).
        // O token do workspace vai so no cabecalho, e so com fontes escolhidas.
        headers: {
          "Content-Type": "application/json",
          ...byokHeaders(byok),
          ...(withSources && workspace ? workspaceHeaders(workspace) : {}),
        },
        body: JSON.stringify(body),
        signal: controller.signal,
      });
      markAwake();
      // 422, 429 e 503 saem antes do stream abrir, como JSON comum.
      if (!response.ok || !response.body) {
        const errorBody = await response.json().catch(() => null);
        // Com oportunidade, o 404 pode ser so ela (os temas foram gerados de
        // novo): a mensagem da API diz isso, e o workspace continua valendo.
        const opportunityGone =
          opportunityId !== null &&
          response.status === 404 &&
          /opportunity/i.test(String((errorBody as { detail?: unknown } | null)?.detail ?? ""));
        const workspaceGone = withSources && response.status === 404 && !opportunityGone;
        if (workspaceGone) setDocuments({ kind: "missing" });
        // Com fontes, um 503 pode ser o banco ou a Voyage: a propria chave nao
        // resolveria, entao nao e oferecida.
        const demoBlocked =
          !ownKey && (response.status === 429 || (response.status === 503 && !withSources));
        setState({
          kind: "error",
          message: workspaceGone
            ? "Your workspace was not found — it may have expired after 7 days without use. Turn off the sources, or start a new workspace on the RAG context page."
            : errorMessage(response.status, errorBody),
          offerKey: demoBlocked,
        });
        if (demoBlocked) offerOwnKey();
        return;
      }

      for await (const { event, data } of readEvents(response.body, keepAlive)) {
        if (event === "partial") {
          story = data as PartialUserStory;
          // O carregamento continua ate haver algo para ler.
          if (hasText(story)) setState({ kind: "streaming", startedAt, story });
        } else if (event === "done") {
          logFieldOrder(story);
          finish(data as DoneEvent, trimmed);
          return;
        } else if (event === "error") {
          setState({ kind: "error", message: errorMessage(502, data), story });
          return;
        }
      }
      // O stream terminou sem `done` nem `error`: a conexao caiu no meio.
      setState({
        kind: "error",
        message: "The connection dropped before the story was complete. Try again.",
        story,
      });
    } catch {
      setState({
        kind: "error",
        message: controller.signal.aborted
          ? story
            ? "The generation stopped responding before it finished. Try again."
            : "The generation took too long and was cancelled. Try again."
          : story
            ? "The connection dropped before the story was complete. Try again."
            : "Could not reach the API. Is the backend running?",
        story,
      });
    } finally {
      clearTimeout(timer);
      // A geracao do demo gastou uma vez (ou foi barrada): o numero na tela
      // acompanha. Com a chave do visitante, a cota nao muda.
      if (!ownKey) void refreshQuota();
    }
  }

  // Passo 2 so com a story concluida na tela; gerando, ainda e o passo 1.
  // F8-S3 (US-086): uma geracao que falha no meio mostra o parcial E a story
  // anterior, com as edicoes e versoes: o erro nunca esconde trabalho salvo.
  const showingResult = result !== null && (state.kind === "idle" || state.kind === "error");

  return (
    <>
      <YouAreHere data={showingResult ? reviewStage(result.story) : YOU_ARE_HERE.userStory} />
      {children}
      <div className="mt-10">
        {!API_URL && (
          <p className="mb-6 rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm text-black/70 dark:text-white/70">
            This build is not connected to the API. To try the generator here,
            clone the repository and run it locally with your own API key.
          </p>
        )}

        {API_URL && (
          <div className="mb-8">
            <ModeIndicator byok={byok} quota={quota} pilot={pilot} />
            <ByokPanel
              open={byokOpen}
              onToggle={setByokOpen}
              settings={byok}
              onChange={setByok}
              models={quota?.byok_models ?? []}
              defaultModel={quota?.byok_default_model ?? ""}
              notEvaluated={notEvaluatedModels(quota)}
              disabled={busy}
              inputRef={keyInputRef}
            />
          </div>
        )}

        <form onSubmit={generate} noValidate>
          <label
            htmlFor="description"
            className="text-sm font-medium tracking-wide text-black/50 uppercase dark:text-white/50"
          >
            Problem description
          </label>

          <div className="mt-3 flex flex-wrap items-center gap-2">
            <span className="text-sm text-black/55 dark:text-white/55">Try an example:</span>
            {INPUT_EXAMPLES.map((example) => (
              <button
                key={example.label}
                type="button"
                onClick={() => fillDescription(example.text)}
                disabled={inputDisabled}
                className="rounded-full border border-black/15 px-3 py-1 text-sm transition-colors hover:bg-black/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black disabled:cursor-not-allowed disabled:opacity-40 dark:border-white/20 dark:hover:bg-white/10 dark:focus-visible:outline-white"
              >
                {example.label}
              </button>
            ))}
          </div>

          <textarea
            ref={textareaRef}
            id="description"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder={PLACEHOLDER}
            rows={5}
            maxLength={DESCRIPTION_MAX}
            disabled={inputDisabled}
            aria-invalid={validationError ? true : undefined}
            aria-describedby={`description-notes${validationError ? " description-error" : ""}`}
            className="mt-3 block w-full resize-y rounded-xl border border-black/15 bg-transparent px-4 py-3 text-base leading-relaxed placeholder:text-black/35 focus-visible:border-black/40 focus-visible:outline-none disabled:opacity-60 aria-[invalid=true]:border-red-500/60 dark:border-white/20 dark:placeholder:text-white/35 dark:focus-visible:border-white/50"
          />

          {validationError && (
            <p
              id="description-error"
              role="alert"
              className="mt-2 text-sm text-red-700 dark:text-red-400"
            >
              {validationError}
            </p>
          )}

          <ul
            id="description-notes"
            className="mt-3 space-y-1 text-xs leading-relaxed text-black/55 dark:text-white/55"
          >
            {inputNotes(Boolean(API_URL && workspace)).map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>

          {API_URL && fromOpportunity && (
            <div
              role="status"
              className="mt-4 rounded-lg border border-sky-500/30 bg-sky-500/5 px-4 py-3 text-sm text-black/75 dark:text-white/75"
            >
              <p>
                <span className="font-medium">Sources: customer feedback.</span> The sample rows of
                the theme &ldquo;{fromOpportunity.opportunity.theme_name}&rdquo;
                {fromOpportunity.rowCount > 0 && ` (${fromOpportunity.rowCount} rows`}
                {fromOpportunity.rowCount > 0 &&
                  (fromOpportunity.strengthLabel ? `, ${fromOpportunity.strengthLabel})` : ")")}{" "}
                go to the AI as sources, up to 12. Each quote in &ldquo;Problem and evidence&rdquo;
                is checked word for word against its row. The story will be linked to the
                opportunity &ldquo;{fromOpportunity.opportunity.title}&rdquo;.
              </p>
              <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
                <Link
                  href={feedbackHref(fromOpportunity.opportunity)}
                  className="underline underline-offset-4"
                >
                  Back to the opportunity
                </Link>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setFromOpportunity(null)}
                  className="underline underline-offset-4 disabled:opacity-40"
                >
                  Don&rsquo;t use the feedback rows
                </button>
              </p>
            </div>
          )}

          {API_URL && (
            <ContextPanel
              open={contextOpen}
              onToggle={setContextOpen}
              options={options}
              onOptionsChange={setOptions}
              workspace={workspace}
              documents={documents}
              onRetryDocuments={() => setDocuments({ kind: "idle" })}
              choice={sourceChoice}
              onChoiceChange={setSourceChoice}
              disabled={busy}
            />
          )}

          <div className="mt-4 flex flex-wrap items-center gap-4">
            <button
              type="submit"
              disabled={inputDisabled}
              className="inline-flex items-center gap-2 rounded-lg bg-black px-5 py-2.5 text-sm font-medium text-white transition-colors hover:bg-black/80 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black disabled:cursor-not-allowed disabled:opacity-40 dark:bg-white dark:text-black dark:hover:bg-white/80 dark:focus-visible:outline-white"
            >
              {generating && (
                <span
                  aria-hidden="true"
                  className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent"
                />
              )}
              {generating ? "Generating…" : "Generate"}
            </button>
            <span
              className="font-mono text-xs text-black/45 dark:text-white/45"
            >
              {description.length.toLocaleString("en")} /{" "}
              {DESCRIPTION_MAX.toLocaleString("en")} characters
            </span>
          </div>
        </form>

        {history.length > 0 && (
          <HistoryList
            items={history}
            currentId={result?.generationId}
            disabled={busy}
            onOpen={openSaved}
            onDelete={deleteSaved}
            hasWorkspace={Boolean(API_URL && workspace)}
          />
        )}

        <div aria-live="polite" className="mt-12">
          {state.kind === "waking" && <Waking startedAt={state.startedAt} />}
          {state.kind === "loading" && <Loading startedAt={state.startedAt} />}
          {state.kind === "error" && (
            <p
              role="alert"
              className="rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-3 text-sm text-black/75 dark:text-white/75"
            >
              {state.message}
              {state.offerKey && (
                <>
                  {" "}
                  <button
                    type="button"
                    onClick={offerOwnKey}
                    className="font-medium underline underline-offset-4"
                  >
                    Use your own Anthropic key
                  </button>
                </>
              )}
            </p>
          )}
          {state.kind === "streaming" && (
            <Provisional status="generating" startedAt={state.startedAt}>
              <StoryView story={state.story} provisional />
            </Provisional>
          )}
          {state.kind === "error" && state.story && hasText(state.story) && (
            <Provisional status="incomplete">
              <StoryView story={state.story} provisional />
            </Provisional>
          )}
          {/* A story salva fica na tela fora de uma geracao em andamento — e
              tambem junto de um erro que nao trouxe parcial (um 429, por
              exemplo): o trabalho anterior nao some por causa dele. */}
          {showingResult && state.kind === "error" && state.story && hasText(state.story) && (
            <p className="mt-8 text-sm font-medium text-black/70 dark:text-white/70">
              Your previous story, unchanged — with its versions and your edits:
            </p>
          )}
          {showingResult && (
            <ResultView
              key={result.generationId}
              result={result}
              outOfDate={isOutOfDate(result, description)}
              onRegenerate={() => generate()}
              onUseSplit={fillDescription}
              onAnswerQuestions={() =>
                fillDescription(
                  withKnownFacts(description, result.story.open_questions.map(withoutConfirm)),
                )
              }
              onSaveEdit={saveSectionEdit}
              storeText={storeText(storeState, workspace !== null)}
              hasWorkspace={workspace !== null}
              refine={{
                state: refineState,
                disabled: busy,
                onRefine: (action, section) => void refineSection(action, section),
                onConfirm: (replace) => {
                  if (refineState.kind !== "confirm") return;
                  applyRefined(refineState.refinement, replace ? refineState.atRisk : []);
                },
                onDismiss: () => setRefineState({ kind: "idle" }),
                onOfferKey: offerOwnKey,
              }}
            />
          )}
        </div>
      </div>
    </>
  );
}

/** Demo gratis ou a chave do visitante: sempre visivel (US-046). */
function ModeIndicator({
  byok,
  quota,
  pilot,
}: {
  byok: ByokSettings;
  quota: Quota | null;
  pilot: PilotStatus | null;
}) {
  const own = usingOwnKey(byok);
  if (!own && pilot) {
    const out = pilotExhausted(pilot);
    return (
      <p
        role="status"
        className="inline-flex items-center gap-2 rounded-full border border-black/10 px-3 py-1 text-sm font-medium text-black/70 dark:border-white/15 dark:text-white/70"
      >
        <span
          aria-hidden="true"
          className={`h-2 w-2 rounded-full ${out ? "bg-red-500" : "bg-violet-500"}`}
        />
        {pilotModeText(pilot, modelLabel(pilot.model))}
        <Link href="/pilot" className="underline">
          Pilot page
        </Link>
      </p>
    );
  }
  const exhausted = !own && demoExhausted(quota);
  return (
    <p
      role="status"
      className="inline-flex items-center gap-2 rounded-full border border-black/10 px-3 py-1 text-sm font-medium text-black/70 dark:border-white/15 dark:text-white/70"
    >
      <span
        aria-hidden="true"
        className={`h-2 w-2 rounded-full ${
          own ? "bg-sky-500" : exhausted ? "bg-red-500" : "bg-emerald-500"
        }`}
      />
      {modeText(byok, quota)}
    </p>
  );
}

/**
 * Contexto e campos opcionais (US-054): fontes do workspace e os campos que o
 * PO ja sabe. Recolhido por padrao; campo vazio nao vai para o modelo.
 */
function ContextPanel({
  open,
  onToggle,
  options,
  onOptionsChange,
  workspace,
  documents,
  onRetryDocuments,
  choice,
  onChoiceChange,
  disabled,
}: {
  open: boolean;
  onToggle: (open: boolean) => void;
  options: StoryOptions;
  onOptionsChange: (options: StoryOptions) => void;
  workspace: WorkspaceCredentials | null;
  documents: DocumentsState;
  onRetryDocuments: () => void;
  choice: SourceChoice;
  onChoiceChange: (choice: SourceChoice) => void;
  disabled: boolean;
}) {
  const baseId = useId();
  const filled = filledCount(options);
  const sourcesOn = choice.use && workspace !== null && documents.kind === "ready";
  const choiceError = sourcesError(choice);
  const input =
    "mt-1.5 block w-full rounded-lg border border-black/15 bg-transparent px-3 py-2 text-sm placeholder:text-black/35 focus-visible:border-black/40 focus-visible:outline-none disabled:opacity-60 dark:border-white/20 dark:placeholder:text-white/35 dark:focus-visible:border-white/50";
  const hint = "text-xs leading-relaxed text-black/55 dark:text-white/55";
  const link = "underline underline-offset-4 hover:text-black dark:hover:text-white";

  const summaryParts = [
    filled > 0 ? `${filled} field${filled === 1 ? "" : "s"} filled` : null,
    sourcesOn ? "documents as sources" : null,
  ].filter(Boolean);

  return (
    <details
      open={open}
      onToggle={(event) => onToggle(event.currentTarget.open)}
      className="mt-5 rounded-xl border border-black/10 px-4 py-3 dark:border-white/15"
    >
      <summary className="cursor-pointer text-sm font-medium text-black/75 dark:text-white/75">
        Context and optional fields{" "}
        <span className="font-normal text-black/50 dark:text-white/50">
          — {summaryParts.length > 0 ? summaryParts.join(" · ") : "sources, persona, platform, language…"}
        </span>
      </summary>

      <div className="mt-4 space-y-6">
        <fieldset disabled={disabled}>
          <legend className="text-sm font-medium">Sources</legend>
          {!workspace && (
            <p className={`mt-1.5 ${hint}`}>
              No workspace in this browser.{" "}
              <Link href="/context" className={link}>
                Add documents on the RAG context page
              </Link>{" "}
              to use them as sources for the story.
            </p>
          )}
          {workspace && documents.kind === "loading" && (
            <p className={`mt-1.5 ${hint}`}>Loading your documents…</p>
          )}
          {workspace && documents.kind === "missing" && (
            <p className={`mt-1.5 ${hint}`}>
              Your workspace was not found — it may have expired after 7 days without
              use.{" "}
              <Link href="/context" className={link}>
                Start a new one
              </Link>
              .
            </p>
          )}
          {workspace && documents.kind === "error" && (
            <p className={`mt-1.5 ${hint}`}>
              Could not load your documents.{" "}
              <button type="button" onClick={onRetryDocuments} className={link}>
                Try again
              </button>
            </p>
          )}
          {workspace && documents.kind === "ready" && documents.documents.length === 0 && (
            <p className={`mt-1.5 ${hint}`}>
              Your workspace has no documents yet.{" "}
              <Link href="/context" className={link}>
                Add one on the RAG context page
              </Link>
              .
            </p>
          )}
          {workspace && documents.kind === "ready" && documents.documents.length > 0 && (
            <div className="mt-2 space-y-2">
              <label className="flex items-start gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={choice.use}
                  onChange={(event) => onChoiceChange({ ...choice, use: event.target.checked })}
                  className="mt-1"
                />
                <span>
                  Use documents from my workspace as sources
                  <span className={`block ${hint}`}>
                    The passages closest to your description are sent with it, as data.
                    Passages not close enough are left out.
                  </span>
                </span>
              </label>
              {choice.use && (
                <div className="ml-6 space-y-1.5">
                  <label className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={choice.all}
                      onChange={(event) =>
                        onChoiceChange({ ...choice, all: event.target.checked, documentIds: [] })
                      }
                    />
                    All documents ({documents.documents.length})
                  </label>
                  {documents.documents.map((doc) => (
                    <label key={doc.document_id} className="flex items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        checked={choice.all || choice.documentIds.includes(doc.document_id)}
                        onChange={() =>
                          onChoiceChange(
                            choice.all
                              ? // Saindo do "todos": ficam todos menos este.
                                {
                                  ...choice,
                                  all: false,
                                  documentIds: documents.documents
                                    .map((d) => d.document_id)
                                    .filter((id) => id !== doc.document_id),
                                }
                              : toggleDocument(choice, doc.document_id),
                          )
                        }
                      />
                      <span className="min-w-0 truncate">{doc.title}</span>
                      <span className="shrink-0 font-mono text-xs text-black/45 dark:text-white/45">
                        {formatSize(doc.size_bytes)}
                      </span>
                    </label>
                  ))}
                  {choiceError && (
                    <p role="alert" className="text-sm text-red-700 dark:text-red-400">
                      {choiceError}
                    </p>
                  )}
                </div>
              )}
            </div>
          )}
        </fieldset>

        <fieldset disabled={disabled} className="grid gap-4 sm:grid-cols-2">
          <legend className="mb-1 text-sm font-medium">
            What you already know{" "}
            <span className="font-normal text-black/50 dark:text-white/50">
              — empty fields are not sent
            </span>
          </legend>
          {OPTION_FIELDS.map(({ key, label, placeholder, multiline }) => {
            const id = `${baseId}-${key}`;
            const common = {
              id,
              value: options[key],
              placeholder,
              maxLength: OPTION_LIMITS[key],
              onChange: (event: { target: { value: string } }) =>
                onOptionsChange({ ...options, [key]: event.target.value }),
              className: input,
            };
            return (
              <div key={key} className={multiline ? "sm:col-span-2" : undefined}>
                <label htmlFor={id} className="text-sm">
                  {label}
                </label>
                {multiline ? <textarea rows={2} {...common} /> : <input type="text" {...common} />}
              </div>
            );
          })}
          <div>
            <label htmlFor={`${baseId}-language`} className="text-sm">
              Output language
            </label>
            <select
              id={`${baseId}-language`}
              value={options.outputLanguage}
              onChange={(event) =>
                onOptionsChange({ ...options, outputLanguage: event.target.value as OutputLanguage })
              }
              className={`${input} dark:bg-black`}
            >
              {LANGUAGE_OPTIONS.map(({ value, label }) => (
                <option key={value || "default"} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
        </fieldset>
        {filled > 0 && (
          <button
            type="button"
            onClick={() => onOptionsChange(EMPTY_OPTIONS)}
            disabled={disabled}
            className="rounded-md border border-black/15 px-2.5 py-1 text-xs transition-colors hover:bg-black/5 disabled:cursor-not-allowed disabled:opacity-40 dark:border-white/20 dark:hover:bg-white/10"
          >
            Clear fields
          </button>
        )}
      </div>
    </details>
  );
}

/**
 * De qual oportunidade de feedback a story saiu (F3-S4, US-064): o caminho de
 * volta story -> oportunidade -> tema -> linhas originais.
 */
function OpportunityOrigin({ opportunity }: { opportunity: StoryOpportunity }) {
  return (
    <p className="mb-3 rounded-lg border border-sky-500/30 bg-sky-500/5 px-4 py-3 text-sm text-black/75 dark:text-white/75">
      From the feedback opportunity{" "}
      <span className="font-medium">&ldquo;{opportunity.title}&rdquo;</span> in the theme{" "}
      <span className="font-medium">&ldquo;{opportunity.theme_name}&rdquo;</span>.{" "}
      <Link href={feedbackHref(opportunity)} className="font-medium underline underline-offset-4">
        Open it in Feedback
      </Link>{" "}
      <span className="text-xs text-black/55 dark:text-white/55">
        (the theme lists all its original rows; if the themes were generated again, the
        opportunity is gone, and the rows this story cites stay below)
      </span>
    </p>
  );
}

/** Os trechos que foram ao modelo com a descricao (US-054). */
function SourcesUsed({ sources }: { sources: StorySource[] | null | undefined }) {
  const note = sourcesNote(sources);
  if (!note) return null;
  return (
    <div className="mb-6 rounded-lg border border-black/10 px-4 py-3 text-sm dark:border-white/15">
      <p className="text-black/70 dark:text-white/70">{note}</p>
      {sources && sources.length > 0 && (
        <details className="mt-2">
          <summary className="cursor-pointer text-xs text-black/55 dark:text-white/55">
            {sources.some((s) => s.kind === "feedback") ? "Show the sources" : "Show the passages"}
          </summary>
          <ol className="mt-2 space-y-3">
            {sources.map((source, index) => (
              <li key={source.chunk_id} className="text-xs leading-relaxed">
                <p className="font-medium">
                  [S{index + 1}] {source.document_title}{" "}
                  <span className="font-normal text-black/45 dark:text-white/45">
                    {source.kind === "feedback"
                      ? "· customer feedback row"
                      : `· similarity ${Math.round(source.similarity * 100)}%`}
                  </span>
                </p>
                <p className="mt-1 whitespace-pre-wrap text-black/65 dark:text-white/65">
                  {source.text}
                </p>
              </li>
            ))}
          </ol>
        </details>
      )}
    </div>
  );
}

/**
 * "Use your own Anthropic key" (US-046). A chave fica na aba por padrao
 * (sessionStorage); "Remember on this browser" a leva para o localStorage.
 */
function ByokPanel({
  open,
  onToggle,
  settings,
  onChange,
  models,
  defaultModel,
  notEvaluated,
  disabled,
  inputRef,
}: {
  open: boolean;
  onToggle: (open: boolean) => void;
  settings: ByokSettings;
  onChange: (settings: ByokSettings) => void;
  models: string[];
  defaultModel: string;
  notEvaluated: string[];
  disabled: boolean;
  inputRef: RefObject<HTMLInputElement | null>;
}) {
  const [visible, setVisible] = useState(false);
  const keyId = useId();
  const modelId = useId();
  const hintId = useId();
  const typed = settings.apiKey.trim();
  const badFormat = typed.length > 0 && !isKeyFormat(typed);
  // Sem a cota (servidor dormindo), os modelos que a tela conhece.
  const options = models.length > 0 ? models : ["claude-haiku-5-5", "claude-sonnet-5"];
  const selected = settings.model || defaultModel || options[0];
  const mismatch = badFormat ? null : keyModelMismatch(typed, selected);
  const small =
    "rounded-md border border-black/15 px-2.5 py-1 text-xs transition-colors hover:bg-black/5 disabled:cursor-not-allowed disabled:opacity-40 dark:border-white/20 dark:hover:bg-white/10";
  const link = "underline underline-offset-4 hover:text-black dark:hover:text-white";

  return (
    <details
      open={open}
      onToggle={(event) => onToggle(event.currentTarget.open)}
      className="mt-4 rounded-xl border border-black/10 px-4 py-3 dark:border-white/15"
    >
      <summary className="cursor-pointer text-sm font-medium text-black/75 dark:text-white/75">
        Use your own Anthropic key{" "}
        <span className="font-normal text-black/50 dark:text-white/50">
          — no demo limits, billed to your Anthropic account
        </span>
      </summary>

      <div className="mt-4 space-y-4">
        <div>
          <label htmlFor={keyId} className="text-sm font-medium">
            API key
          </label>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <input
              ref={inputRef}
              id={keyId}
              type={visible ? "text" : "password"}
              value={settings.apiKey}
              onChange={(event) => onChange({ ...settings, apiKey: event.target.value })}
              placeholder="sk-ant-…"
              autoComplete="off"
              spellCheck={false}
              disabled={disabled}
              aria-invalid={badFormat ? true : undefined}
              aria-describedby={hintId}
              className="min-w-0 flex-1 rounded-lg border border-black/15 bg-transparent px-3 py-2 font-mono text-sm focus-visible:border-black/40 focus-visible:outline-none disabled:opacity-60 aria-[invalid=true]:border-red-500/60 dark:border-white/20 dark:focus-visible:border-white/50"
            />
            <button
              type="button"
              onClick={() => setVisible((v) => !v)}
              aria-pressed={visible}
              className={small}
            >
              {visible ? "Hide" : "Show"}
            </button>
            <button
              type="button"
              onClick={() => onChange({ ...settings, apiKey: "" })}
              disabled={disabled || !settings.apiKey}
              className={small}
            >
              Clear
            </button>
          </div>
          {badFormat && (
            <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-400">
              This does not look like an Anthropic API key: they start with
              &ldquo;sk-ant-&rdquo;. Until it does, the free demo is used.
            </p>
          )}
          {mismatch && (
            <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-400">
              {mismatch} Pick a model from the same provider as your key.
            </p>
          )}
          <div id={hintId} className="mt-2 space-y-1 text-xs leading-relaxed text-black/55 dark:text-white/55">
            <p>
              Your key is sent only with each request, over HTTPS, and is never
              stored on our server.{" "}
              <a href={KEY_HANDLING_CODE_URL} target="_blank" rel="noopener noreferrer" className={link}>
                Code
              </a>
              .
            </p>
            <p>
              Create a dedicated key with a low spend limit in the{" "}
              <a href={ANTHROPIC_CONSOLE_KEYS_URL} target="_blank" rel="noopener noreferrer" className={link}>
                Anthropic Console
              </a>
              .
            </p>
          </div>
        </div>

        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            checked={settings.remember}
            onChange={(event) => onChange({ ...settings, remember: event.target.checked })}
            className="mt-1"
          />
          <span>
            Remember on this browser
            <span className="block text-xs text-black/55 dark:text-white/55">
              {settings.remember
                ? "Saved in this browser's local storage until you clear it. Anyone using this browser profile can use it — avoid on shared computers."
                : "Off: the key is forgotten when you close this tab."}
            </span>
          </span>
        </label>

        <div>
          <label htmlFor={modelId} className="text-sm font-medium">
            Model
          </label>
          <select
            id={modelId}
            value={selected}
            onChange={(event) => onChange({ ...settings, model: event.target.value })}
            disabled={disabled}
            className="mt-2 block rounded-lg border border-black/15 bg-transparent px-3 py-2 text-sm dark:border-white/20 dark:bg-black"
          >
            {options.map((model) => (
              <option key={model} value={model}>
                {modelLabel(model)} — {modelCost(model)}
              </option>
            ))}
          </select>
          <p className="mt-1 text-xs text-black/55 dark:text-white/55">
            Estimated from measured token usage; your Anthropic bill is the source of truth.
          </p>
          {notEvaluated.length > 0 && (
            <p className="mt-2 text-xs text-black/55 dark:text-white/55">
              <span className="mr-1 rounded border border-amber-600/40 px-1 py-px text-[10px] font-medium uppercase tracking-wide text-amber-800 dark:text-amber-300">
                Not evaluated
              </span>
              {notEvaluated.map(modelLabel).join(", ")}: supported by the code, not offered
              yet. Each turns on after its 10-case story eval passes.
            </p>
          )}
        </div>
      </div>
    </details>
  );
}

function errorMessage(status: number, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  // O 422 da chave ou do modelo do visitante vem com uma frase pronta.
  if (typeof detail === "string") return detail;
  // O 422 da descricao vem do FastAPI com a lista de erros de validacao em
  // `detail`; uma frase basta, ja que o unico campo e a descricao.
  if (status === 422) {
    return `Describe the problem in ${DESCRIPTION_MIN} to ${DESCRIPTION_MAX.toLocaleString("en")} characters.`;
  }
  return `The API returned an error (HTTP ${status}). Try again.`;
}

/**
 * O servidor esta acordando. Dizer o porque e melhor que uma tela parada, e
 * mostra que o plano gratuito foi uma escolha, nao um defeito (ADR-007). O tom
 * e de "esta tudo certo, so espere" (US-041), sem esconder o motivo.
 */
function Waking({ startedAt }: { startedAt: number }) {
  return (
    <div aria-busy="true" className="flex flex-col gap-2">
      <p className="flex flex-wrap items-center gap-x-2 text-sm font-medium text-black/75 dark:text-white/75">
        <span aria-hidden="true" className="h-2 w-2 animate-pulse rounded-full bg-amber-500" />
        Starting the demo server (free hosting sleeps when idle) — usually under a minute
        <Elapsed startedAt={startedAt} />
      </p>
      <p className="max-w-2xl text-sm leading-relaxed text-black/60 text-pretty dark:text-white/60">
        Nothing is wrong: this portfolio demo sleeps after 15 minutes without
        visitors, and waking it happens once. Your story starts generating right
        after — keep this tab open.
      </p>
    </div>
  );
}

/**
 * A story concluida (US-040, US-041, US-042): o aviso de desatualizada, as
 * acoes de copiar no topo e no fim, e o voto.
 */
function storeText(state: StoreState, hasWorkspace: boolean): string {
  switch (state) {
    case "saving":
      return "saving to your workspace…";
    case "workspace":
      return "saved in this browser and in your workspace (deleted after 7 days without use)";
    case "failed":
      return "saved in this browser only — could not save to your workspace";
    default:
      return hasWorkspace ? "saved in this browser" : "saved in this browser only";
  }
}

function ResultView({
  result,
  outOfDate,
  onRegenerate,
  onUseSplit,
  onAnswerQuestions,
  onSaveEdit,
  storeText,
  refine,
  hasWorkspace,
}: {
  result: SavedGeneration;
  outOfDate: boolean;
  onRegenerate: () => void;
  onUseSplit: (text: string) => void;
  onAnswerQuestions: () => void;
  onSaveEdit: (section: EditableSection, story: UserStory) => void;
  storeText: string;
  refine: RefineControls;
  hasWorkspace: boolean;
}) {
  const edited = editedSections(result);
  return (
    <div>
      {outOfDate && (
        <div
          role="status"
          className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm text-black/75 dark:text-white/75"
        >
          <span>Input changed — this story may be out of date.</span>
          <button
            type="button"
            onClick={onRegenerate}
            className="rounded-lg bg-black px-3 py-1.5 text-sm font-medium text-white transition-colors hover:bg-black/80 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black dark:bg-white dark:text-black dark:hover:bg-white/80 dark:focus-visible:outline-white"
          >
            Regenerate
          </button>
        </div>
      )}

      <p className="mb-4 text-xs text-black/50 dark:text-white/50">
        Generated <LocalDate iso={result.createdAt} />
        {result.promptVersion && ` · prompt ${result.promptVersion}`}
        {result.updatedAt && (
          <>
            {" "}
            · edited <LocalDate iso={result.updatedAt} />
          </>
        )}{" "}
        · {storeText}
      </p>
      <p className="mb-4 text-xs text-black/50 dark:text-white/50">
        {edited.length > 0
          ? `You edited ${edited.length} section${edited.length === 1 ? "" : "s"}. Generating again creates a new story — this one stays in Recent stories.`
          : "Every section has an Edit button: fix it in place, no need to generate again. Most sections also have Refine (shorten, split, add questions, regenerate criteria): the AI changes just that section."}
      </p>

      {result.opportunity && <OpportunityOrigin opportunity={result.opportunity} />}
      <SourcesUsed sources={result.sources} />
      <CopyActions story={result.story} sources={result.sources} />
      <RefineStatus refine={refine} />
      <div className={outOfDate ? "opacity-60" : undefined}>
        <StoryView
          story={result.story}
          copyable
          sources={result.sources}
          edit={{ edited, onSave: onSaveEdit, refine }}
        />
      </div>

      {/* Uma versao nova volta a comparacao para "anterior x atual". */}
      <VersionsPanel key={latestVersion(result)?.number ?? 0} versions={versionsOf(result)} />

      <NextSteps
        result={result}
        onUseSplit={onUseSplit}
        onAnswerQuestions={onAnswerQuestions}
        hasWorkspace={hasWorkspace}
      />
    </div>
  );
}

/** O que a tela passa para cada secao poder ser refinada (US-057). */
type RefineControls = {
  state: RefineState;
  disabled: boolean;
  onRefine: (action: RefineAction, section: EditableSection) => void;
  /** Resposta a "replace your edits?": true troca, false mantem a do usuario. */
  onConfirm: (replace: boolean) => void;
  onDismiss: () => void;
  onOfferKey: () => void;
};

/**
 * O estado do refinamento, acima da story: em andamento, a pergunta antes de
 * trocar uma edicao do usuario (US-056), ou o resultado.
 */
function RefineStatus({ refine }: { refine: RefineControls }) {
  const { state } = refine;
  if (state.kind === "idle") return null;
  if (state.kind === "running") {
    return (
      <p
        role="status"
        aria-busy="true"
        className="mb-6 flex items-center gap-2 rounded-lg border border-sky-500/40 bg-sky-500/5 px-4 py-3 text-sm text-black/75 dark:text-white/75"
      >
        <span
          aria-hidden="true"
          className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent"
        />
        {REFINE_ACTIONS[state.action].label}: {EDITABLE_TITLES[state.section].toLowerCase()}… only
        this section and the story summary go to the AI.
      </p>
    );
  }
  if (state.kind === "confirm") {
    const sections = state.atRisk.map((s) => EDITABLE_TITLES[s].toLowerCase()).join(", ");
    return (
      <div
        role="alertdialog"
        aria-label="Replace your edits?"
        className="mb-6 rounded-lg border border-amber-500/50 bg-amber-500/10 px-4 py-3 text-sm text-black/75 dark:text-white/75"
      >
        <p>
          <span className="font-semibold">You edited {sections}.</span> The AI has a new
          version of it. Replace your edits with the AI version?
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => refine.onConfirm(false)}
            autoFocus
            className="rounded-lg bg-black px-3 py-1.5 text-sm font-medium text-white transition-colors hover:bg-black/80 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black dark:bg-white dark:text-black dark:hover:bg-white/80 dark:focus-visible:outline-white"
          >
            Keep my edits
          </button>
          <button
            type="button"
            onClick={() => refine.onConfirm(true)}
            className="rounded-lg border border-black/15 px-3 py-1.5 text-sm transition-colors hover:bg-black/5 dark:border-white/20 dark:hover:bg-white/10"
          >
            Replace with the AI version
          </button>
        </div>
      </div>
    );
  }
  const tones = {
    ok: "border-emerald-500/40 bg-emerald-500/10",
    info: "border-black/15 bg-black/5 dark:border-white/20 dark:bg-white/5",
    error: "border-red-500/40 bg-red-500/10",
  };
  return (
    <div
      role={state.tone === "error" ? "alert" : "status"}
      className={`mb-6 flex flex-wrap items-center justify-between gap-3 rounded-lg border px-4 py-3 text-sm text-black/75 dark:text-white/75 ${tones[state.tone]}`}
    >
      <span>
        {state.message}
        {state.offerKey && (
          <>
            {" "}
            <button
              type="button"
              onClick={refine.onOfferKey}
              className="font-medium underline underline-offset-4"
            >
              Use your own Anthropic key
            </button>
          </>
        )}
      </span>
      <button
        type="button"
        onClick={refine.onDismiss}
        aria-label="Dismiss"
        className="rounded px-1.5 text-black/50 hover:text-black dark:text-white/50 dark:hover:text-white"
      >
        ×
      </button>
    </div>
  );
}

/** O menu de acoes de uma secao. Escolher dispara; o select volta ao rotulo. */
function RefineMenu({
  section,
  name,
  refine,
}: {
  section: EditableSection;
  name: string;
  refine: RefineControls;
}) {
  const actions = actionsFor(section);
  if (actions.length === 0) return null;
  return (
    <select
      value=""
      disabled={refine.disabled}
      aria-label={`Refine ${name} with AI`}
      onChange={(event) => {
        const action = event.target.value as RefineAction;
        if (action) refine.onRefine(action, section);
      }}
      className="shrink-0 rounded-md border border-black/15 bg-transparent px-2 py-1 text-xs font-medium tracking-normal text-black/60 normal-case transition-colors hover:bg-black/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black disabled:cursor-not-allowed disabled:opacity-40 dark:border-white/20 dark:text-white/60 dark:hover:bg-white/10 dark:focus-visible:outline-white"
    >
      <option value="">Refine…</option>
      {actions.map((action) => (
        <option key={action} value={action} title={REFINE_ACTIONS[action].hint}>
          {REFINE_ACTIONS[action].label}
        </option>
      ))}
    </select>
  );
}

/**
 * As versoes da story e a comparacao lado a lado (US-058): so as secoes que
 * mudaram ficam destacadas, com o que saiu a esquerda e o que entrou a direita.
 */
function VersionsPanel({ versions }: { versions: StoryVersion[] }) {
  const pair = defaultPair(versions);
  const [left, setLeft] = useState<number | null>(null);
  const [right, setRight] = useState<number | null>(null);
  const [showSame, setShowSame] = useState(false);
  if (versions.length === 0) return null;

  const latestNumber = versions[versions.length - 1].number;
  // A escolha do usuario vale enquanto a versao existir; senao, o par padrao.
  const exists = (n: number | null) => n !== null && versions.some((v) => v.number === n);
  const a = exists(left) ? left : (pair?.[0] ?? null);
  const b = exists(right) ? right : (pair?.[1] ?? null);
  const before = versions.find((v) => v.number === a);
  const after = versions.find((v) => v.number === b);
  const diffs = before && after ? compareStories(before.story, after.story) : [];
  const changed = diffs.filter((d) => d.changed);
  const same = diffs.filter((d) => !d.changed);
  const select =
    "rounded-md border border-black/15 bg-transparent px-2 py-1 text-sm dark:border-white/20";

  return (
    <section className="mt-12 border-t border-black/10 pt-8 dark:border-white/15">
      <h3 className="text-sm font-medium tracking-wide text-black/50 uppercase dark:text-white/50">
        Versions ({versions.length})
      </h3>
      <ol className="mt-3 space-y-1 text-sm text-black/65 dark:text-white/65">
        {versions.map((version) => (
          <li key={version.number}>
            {versionLabel(version)}
            {version.number === latestNumber && (
              <span className="ml-2 text-xs text-black/45 dark:text-white/45">(current)</span>
            )}
            {version.createdAt && (
              <span className="ml-2 text-xs text-black/45 dark:text-white/45">
                <LocalDate iso={version.createdAt} />
              </span>
            )}
          </li>
        ))}
      </ol>

      {versions.length < 2 ? (
        <p className="mt-3 text-sm text-black/55 dark:text-white/55">
          Edit or refine a section to create a second version and compare them.
        </p>
      ) : (
        <>
          <div className="mt-5 flex flex-wrap items-center gap-2 text-sm">
            <label htmlFor="compare-left">Compare</label>
            <select
              id="compare-left"
              value={a ?? ""}
              onChange={(event) => setLeft(Number(event.target.value))}
              className={select}
            >
              {versions.map((v) => (
                <option key={v.number} value={v.number}>
                  v{v.number}
                </option>
              ))}
            </select>
            <label htmlFor="compare-right">with</label>
            <select
              id="compare-right"
              value={b ?? ""}
              onChange={(event) => setRight(Number(event.target.value))}
              className={select}
            >
              {versions.map((v) => (
                <option key={v.number} value={v.number}>
                  v{v.number}
                </option>
              ))}
            </select>
          </div>

          {before && after && (
            <div className="mt-5">
              <p className="text-sm text-black/60 dark:text-white/60">
                {changed.length === 0
                  ? "These two versions are identical."
                  : `${changed.length} section${changed.length === 1 ? "" : "s"} changed: ${changed.map((d) => d.title.toLowerCase()).join(", ")}.`}
              </p>
              <div className="mt-4 hidden grid-cols-2 gap-4 text-xs font-medium tracking-wide text-black/50 uppercase sm:grid dark:text-white/50">
                <p>{versionLabel(before)}</p>
                <p>{versionLabel(after)}</p>
              </div>
              {[...changed, ...(showSame ? same : [])].map((diff) => (
                <div key={diff.section} className="mt-4">
                  <h4 className="text-sm font-semibold">
                    {diff.title}
                    {diff.changed && (
                      <span className="ml-2 rounded bg-amber-500/15 px-1.5 py-0.5 text-xs font-medium text-amber-800 dark:text-amber-300">
                        changed
                      </span>
                    )}
                  </h4>
                  <div className="mt-2 grid gap-2 sm:grid-cols-2 sm:gap-4">
                    <DiffColumn label={`v${before.number}`} lines={diff.before} />
                    <DiffColumn label={`v${after.number}`} lines={diff.after} />
                  </div>
                </div>
              ))}
              {same.length > 0 && (
                <button
                  type="button"
                  onClick={() => setShowSame(!showSame)}
                  className="mt-4 text-sm underline underline-offset-4 text-black/60 dark:text-white/60"
                >
                  {showSame
                    ? "Hide the unchanged sections"
                    : `Show the ${same.length} unchanged section${same.length === 1 ? "" : "s"}`}
                </button>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}

function DiffColumn({ label, lines }: { label: string; lines: DiffLine[] }) {
  const styles: Record<DiffLine["kind"], string> = {
    same: "text-black/65 dark:text-white/65",
    removed: "bg-red-500/10 text-red-900 line-through decoration-red-500/50 dark:text-red-200",
    added: "bg-emerald-500/10 text-emerald-900 dark:text-emerald-200",
  };
  const marks: Record<DiffLine["kind"], string> = { same: " ", removed: "−", added: "+" };
  return (
    <div className="rounded-lg border border-black/10 p-3 dark:border-white/15">
      <p className="mb-1 text-xs text-black/45 sm:hidden dark:text-white/45">{label}</p>
      {lines.length === 0 ? (
        <p className="text-sm text-black/40 dark:text-white/40">(empty)</p>
      ) : (
        <ul className="space-y-0.5 font-mono text-xs leading-relaxed">
          {lines.map((line, index) => (
            <li key={index} className={`rounded px-1 ${styles[line.kind]}`}>
              <span aria-hidden="true" className="mr-1 select-none">
                {marks[line.kind]}
              </span>
              <span className="sr-only">
                {line.kind === "removed" ? "Removed: " : line.kind === "added" ? "Added: " : ""}
              </span>
              {line.text}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/**
 * "What to do next", no fim da story (teste do Kleber, 16/12): quem chega ao fim
 * sabe o proximo passo, em ordem — dividir se for grande, responder as
 * perguntas, levar para a ferramenta, votar.
 */
function NextSteps({
  result,
  onUseSplit,
  onAnswerQuestions,
  hasWorkspace,
}: {
  result: SavedGeneration;
  onUseSplit: (text: string) => void;
  onAnswerQuestions: () => void;
  hasWorkspace: boolean;
}) {
  const { story } = result;
  const tooBig = isTooBig(story);
  const splits = splitOptions(story);
  const questions = story.open_questions.length;
  const canVote = Boolean(
    API_URL && GENERATION_ID.test(result.generationId) && result.promptVersion,
  );

  const step = "border-t border-black/10 pt-6 first:border-t-0 first:pt-0 dark:border-white/15";
  const title = "text-base font-semibold";
  const hint = "mt-1 text-sm leading-relaxed text-black/60 dark:text-white/60";
  const action =
    "rounded-lg border border-black/15 px-3 py-1.5 text-left text-sm transition-colors hover:bg-black/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black dark:border-white/20 dark:hover:bg-white/10 dark:focus-visible:outline-white";

  return (
    <section
      aria-labelledby="next-steps-title"
      className="mt-12 rounded-xl border border-black/10 p-5 sm:p-6 dark:border-white/15"
    >
      <h2 id="next-steps-title" className="text-lg font-semibold tracking-tight">
        What to do next
      </h2>
      <ol className="mt-5 space-y-6">
        {tooBig && (
          <li className={step}>
            <p className={title}>
              This story is too big — describe just one part and generate again
            </p>
            {splits.length > 0 ? (
              <>
                <p className={hint}>Pick one part to fill in the description:</p>
                <div className="mt-3 flex flex-col gap-2">
                  {splits.map((split) => (
                    <button
                      key={split.text}
                      type="button"
                      onClick={() => onUseSplit(split.text)}
                      className={action}
                    >
                      {split.title ? (
                        <>
                          <span className="font-medium">{split.title}</span>
                          {split.reason && (
                            <span className="block text-xs text-black/55 dark:text-white/55">
                              {split.reason}
                            </span>
                          )}
                          <span className="mt-1 block">{split.text}</span>
                        </>
                      ) : (
                        split.text
                      )}
                    </button>
                  ))}
                </div>
              </>
            ) : (
              <p className={hint}>
                Edit the description above so it covers one of the capabilities in
                the size warning, then generate again.
              </p>
            )}
          </li>
        )}

        {questions > 0 && (
          <li className={step}>
            <p className={title}>Answer the open questions</p>
            <p className={hint}>
              Adds a &ldquo;Known facts&rdquo; block to your description with one
              line per question. Fill in the answers, then click Generate.
            </p>
            <button type="button" onClick={onAnswerQuestions} className={`${action} mt-3`}>
              Add the {questions === 1 ? "question" : `${questions} questions`} to my
              description
            </button>
          </li>
        )}

        <li className={step}>
          <p className={title}>Export to Jira / Azure DevOps / Linear</p>
          <p className={hint}>
            Download a file to import, or copy the text. Every format keeps the
            sections, the [confirm] assumptions and the cited sources. How to
            import each one:{" "}
            <a
              href={EXPORTS_GUIDE_URL}
              target="_blank"
              rel="noreferrer"
              className="underline underline-offset-4"
            >
              export guide
            </a>
            .
          </p>
          <ExportActions story={story} sources={result.sources} />
        </li>

        {hasWorkspace && GENERATION_ID.test(result.generationId) && (
          <li className={step}>
            <p className={title}>Add to the backlog</p>
            <p className={hint}>
              Creates a backlog item from this story, linked to it and to the
              feedback rows it cites, so it can be ranked.
            </p>
            <Link href={backlogFromStoryHref(result.generationId)} className={`${action} mt-3 inline-block`}>
              Add to backlog
            </Link>
          </li>
        )}

        {canVote && (
          <li className={step}>
            <Feedback generation={result} />
          </li>
        )}
      </ol>
    </section>
  );
}

/** As ultimas geracoes, so neste navegador (US-040). */
function HistoryList({
  items,
  currentId,
  disabled,
  onOpen,
  onDelete,
  hasWorkspace,
}: {
  items: SavedGeneration[];
  currentId?: string;
  disabled: boolean;
  onOpen: (item: SavedGeneration) => void;
  onDelete: (generationId: string) => void;
  hasWorkspace: boolean;
}) {
  return (
    <details className="mt-8 rounded-xl border border-black/10 px-4 py-3 dark:border-white/15">
      <summary className="cursor-pointer text-sm font-medium text-black/70 dark:text-white/70">
        Recent stories ({items.length}) — {historyStorageLabel(hasWorkspace)}
      </summary>
      <ul className="mt-3 divide-y divide-black/10 dark:divide-white/10">
        {items.map((item) => (
          <li key={item.generationId} className="flex flex-wrap items-start gap-3 py-3">
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium">
                {item.story.title}
                {item.generationId === currentId && (
                  <span className="ml-2 text-xs font-normal text-black/50 dark:text-white/50">
                    (showing)
                  </span>
                )}
              </p>
              <p className="mt-0.5 text-xs text-black/50 dark:text-white/50">
                <LocalDate iso={item.createdAt} />
              </p>
              <p className="mt-1 line-clamp-2 text-xs text-black/60 dark:text-white/60">
                {item.input}
              </p>
            </div>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => onOpen(item)}
                disabled={disabled}
                aria-label={`Open “${item.story.title}”`}
                className="rounded-md border border-black/15 px-2.5 py-1 text-xs transition-colors hover:bg-black/5 disabled:cursor-not-allowed disabled:opacity-40 dark:border-white/20 dark:hover:bg-white/10"
              >
                Open
              </button>
              <button
                type="button"
                onClick={() => onDelete(item.generationId)}
                aria-label={`Delete “${item.story.title}”`}
                className="rounded-md border border-black/15 px-2.5 py-1 text-xs text-red-700 transition-colors hover:bg-red-500/10 dark:border-white/20 dark:text-red-400"
              >
                Delete
              </button>
            </div>
          </li>
        ))}
      </ul>
    </details>
  );
}

// Data no fuso e no idioma do navegador. So depois da montagem: no servidor o
// fuso e outro, e o HTML nao bateria com o do primeiro render.
function LocalDate({ iso }: { iso: string }) {
  const [text, setText] = useState("");
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- fuso do navegador
    setText(new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }));
  }, [iso]);
  return <time dateTime={iso}>{text}</time>;
}

/**
 * Util / nao util (US-042). O voto manda so metadados — id da geracao, versao
 * do prompt, voto e motivos. A descricao so vai junto se o usuario marcar a
 * caixa de consentimento (F6-S4, US-079), desmarcada por padrao.
 */
function Feedback({ generation }: { generation: SavedGeneration }) {
  const [step, setStep] = useState<"ask" | "reasons" | "sending" | "sent" | "failed">("ask");
  const [reasons, setReasons] = useState<FeedbackReason[]>([]);
  const [allowExample, setAllowExample] = useState(false);

  async function send(vote: Vote) {
    setStep("sending");
    try {
      const response = await fetch(`${API_URL}/api/feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(feedbackPayload(generation, vote, reasons, allowExample)),
      });
      setStep(response.ok ? "sent" : "failed");
    } catch {
      setStep("failed");
    }
  }

  function toggle(reason: FeedbackReason) {
    setReasons((current) =>
      current.includes(reason) ? current.filter((r) => r !== reason) : [...current, reason],
    );
  }

  const button =
    "rounded-lg border border-black/15 px-3 py-1.5 text-sm transition-colors hover:bg-black/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black disabled:cursor-not-allowed disabled:opacity-40 dark:border-white/20 dark:hover:bg-white/10 dark:focus-visible:outline-white";

  if (step === "sent") {
    return (
      <p role="status" className="mt-6 text-sm text-black/65 dark:text-white/65">
        Thanks — your vote helps improve the prompt.
      </p>
    );
  }

  return (
    <fieldset className="mt-6" disabled={step === "sending"}>
      <legend className="text-sm font-medium text-black/70 dark:text-white/70">
        Was this story useful?
      </legend>
      {step !== "reasons" && (
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" onClick={() => send("useful")} className={button}>
            Useful
          </button>
          <button type="button" onClick={() => setStep("reasons")} className={button}>
            Not useful
          </button>
        </div>
      )}
      {step === "reasons" && (
        <div className="mt-3">
          <p className="text-sm text-black/60 dark:text-white/60">What went wrong? Pick any.</p>
          <div className="mt-2 flex flex-wrap gap-x-4 gap-y-2">
            {FEEDBACK_REASONS.map(({ value, label }) => (
              <label key={value} className="flex items-center gap-1.5 text-sm">
                <input
                  type="checkbox"
                  checked={reasons.includes(value)}
                  onChange={() => toggle(value)}
                />
                {label}
              </label>
            ))}
          </div>
          <label className="mt-3 flex items-start gap-1.5 text-sm">
            <input
              type="checkbox"
              className="mt-1"
              checked={allowExample}
              onChange={(event) => setAllowExample(event.target.checked)}
            />
            <span>
              {EXAMPLE_CONSENT_LABEL}
              <span className="block text-xs text-black/50 dark:text-white/50">
                {EXAMPLE_CONSENT_HINT}
              </span>
            </span>
          </label>
          <div className="mt-3 flex gap-2">
            <button type="button" onClick={() => send("not_useful")} className={button}>
              Send
            </button>
            <button type="button" onClick={() => setStep("ask")} className={button}>
              Cancel
            </button>
          </div>
        </div>
      )}
      {step === "failed" && (
        <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-400">
          Could not send the vote. Try again.
        </p>
      )}
      <p className="mt-2 text-xs text-black/50 dark:text-white/50">
        {step === "reasons" && allowExample
          ? "The vote, the reasons and your description are sent — never the story."
          : "Only the vote and reasons are sent, never the story or your description."}
      </p>
    </fieldset>
  );
}

/** O intervalo antes do primeiro trecho legivel: o mesmo estado de antes. */
function Loading({ startedAt }: { startedAt: number }) {
  return (
    <div aria-busy="true" className="flex flex-col gap-4">
      <p className="text-sm text-black/60 dark:text-white/60">
        Writing the story and its acceptance criteria — usually 5 to 10 seconds.
        <Elapsed startedAt={startedAt} />
      </p>
      <div className="animate-pulse space-y-3" aria-hidden="true">
        <div className="h-6 w-2/3 rounded bg-black/10 dark:bg-white/10" />
        <div className="h-4 w-full rounded bg-black/5 dark:bg-white/5" />
        <div className="h-4 w-5/6 rounded bg-black/5 dark:bg-white/5" />
        <div className="mt-6 h-28 w-full rounded-xl bg-black/5 dark:bg-white/5" />
      </div>
    </div>
  );
}

/** Contador visivel: uma tela parada por segundos parece travada. */
function Elapsed({ startedAt }: { startedAt: number }) {
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    const interval = setInterval(
      () => setElapsed(Math.floor((Date.now() - startedAt) / 1000)),
      250,
    );
    return () => clearInterval(interval);
  }, [startedAt]);

  return <span className="ml-1.5 font-mono tabular-nums normal-case">{elapsed}s</span>;
}

type CopyFormat = "markdown" | "json";

const COPY_FORMATS: {
  format: CopyFormat;
  label: string;
  render: (story: UserStory, sources?: StorySource[] | null) => string;
}[] = [
  { format: "markdown", label: "Copy as Markdown", render: toMarkdown },
  { format: "json", label: "Copy as JSON", render: toJson },
];

// O guia de importacao (US-059), no repo publico.
const EXPORTS_GUIDE_URL =
  "https://github.com/kleberdiasguilherme/po-copilot/blob/main/docs/exports.md";

// F9-S1 (US-091): copiar ou exportar a story inteira e o fim do fluxo do
// gerador; para o piloto, conta como "story aprovada". Uma vez por story na
// tela, sem texto: so o tipo do passo. Sem convite, nao manda nada.
const approvedForPilot = new WeakSet<UserStory>();

function notePilotApproval(story: UserStory) {
  const invite = pilotHeaders();
  if (!API_URL || Object.keys(invite).length === 0 || approvedForPilot.has(story)) return;
  approvedForPilot.add(story);
  void fetch(`${API_URL}/api/pilot/activity`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...invite },
    body: JSON.stringify({ kind: "story_approved", module: "story" }),
  }).catch(() => {
    // Perder a contagem nao atrapalha quem copiou.
  });
}

/** Baixa o texto como arquivo, sem servidor: um Blob e um link temporario. */
function downloadFile(filename: string, mimeType: string, content: string) {
  const url = URL.createObjectURL(new Blob([content], { type: `${mimeType};charset=utf-8` }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

/**
 * A exportacao (US-059): um botao de baixar e um de copiar por formato. So
 * arquivo ou copia; enviar por API e a F7.
 */
function ExportActions({
  story,
  sources,
}: {
  story: UserStory;
  sources: StorySource[] | null | undefined;
}) {
  const { copied, fallback, copy, closeFallback } = useClipboard<ExportFormat>();
  const button =
    "rounded-md border border-black/15 px-2.5 py-1 text-xs font-medium transition-colors hover:bg-black/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black dark:border-white/20 dark:hover:bg-white/10 dark:focus-visible:outline-white";

  return (
    <div className="mt-3">
      <ul className="divide-y divide-black/10 rounded-lg border border-black/10 dark:divide-white/15 dark:border-white/15">
        {EXPORT_FORMATS.map(({ format, label, hint, mimeType, render }) => (
          <li key={format} className="flex flex-wrap items-center gap-3 px-3 py-2">
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium">{label}</p>
              <p className="text-xs text-black/55 dark:text-white/55">{hint}</p>
            </div>
            <button
              type="button"
              onClick={() => {
                downloadFile(exportFilename(story, format), mimeType, render(story, sources));
                notePilotApproval(story);
              }}
              aria-label={`Download ${label}`}
              className={button}
            >
              Download
            </button>
            <button
              type="button"
              onClick={() => {
                void copy(format, render(story, sources));
                notePilotApproval(story);
              }}
              aria-label={copied === format ? `${label} copied` : `Copy ${label}`}
              className={button}
            >
              {copied === format ? "✓ Copied" : "Copy"}
            </button>
          </li>
        ))}
      </ul>
      {fallback && <CopyFallback text={fallback} onClose={closeFallback} />}
    </div>
  );
}

// Tempo em que o botao mostra "Copied" antes de voltar ao normal.
const COPIED_MS = 2000;

/**
 * Os botoes de copiar (US-007). So existem para a story validada: o parcial do
 * stream ainda pode falhar na validacao (ADR-006), e nao deve sair da tela.
 */
function CopyActions({
  story,
  sources,
}: {
  story: UserStory;
  sources?: StorySource[] | null;
}) {
  const { copied, fallback, copy, closeFallback } = useClipboard<CopyFormat>();

  return (
    <div className="mb-8">
      <div className="flex flex-wrap gap-3">
        {COPY_FORMATS.map(({ format, label, render }) => {
          const done = copied === format;
          return (
            <button
              key={format}
              type="button"
              onClick={() => {
                void copy(format, render(story, sources));
                notePilotApproval(story);
              }}
              className={`inline-flex items-center gap-2 rounded-lg border px-4 py-2 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black dark:focus-visible:outline-white ${
                done
                  ? "border-emerald-600/50 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400"
                  : "border-black/15 hover:bg-black/5 dark:border-white/20 dark:hover:bg-white/10"
              }`}
            >
              {done && <span aria-hidden="true">✓</span>}
              {done ? "Copied" : label}
            </button>
          );
        })}
      </div>

      {fallback && <CopyFallback text={fallback} onClose={closeFallback} />}
    </div>
  );
}

/** Copiar uma secao so, em Markdown (US-041). */
function CopySection({ text, name }: { text: string; name: string }) {
  const { copied, fallback, copy, closeFallback } = useClipboard<"section">();
  const done = copied === "section";

  return (
    <>
      <button
        type="button"
        onClick={() => copy("section", text)}
        aria-label={done ? `${name} copied` : `Copy ${name} as Markdown`}
        className={`shrink-0 rounded-md border px-2.5 py-1 text-xs font-medium normal-case tracking-normal transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black dark:focus-visible:outline-white ${
          done
            ? "border-emerald-600/50 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400"
            : "border-black/15 text-black/60 hover:bg-black/5 dark:border-white/20 dark:text-white/60 dark:hover:bg-white/10"
        }`}
      >
        {done ? "✓ Copied" : "Copy"}
      </button>
      {fallback && (
        <div className="basis-full">
          <CopyFallback text={fallback} onClose={closeFallback} />
        </div>
      )}
    </>
  );
}

/**
 * A API de clipboard exige contexto seguro e o navegador pode negar a
 * permissao. Nesse caso `fallback` recebe o texto, para a tela mostra-lo num
 * campo ja selecionado em vez de o clique nao fazer nada.
 */
function useClipboard<Key extends string>() {
  const [copied, setCopied] = useState<Key | null>(null);
  const [fallback, setFallback] = useState<string | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout>>(undefined);

  useEffect(() => () => clearTimeout(timerRef.current), []);

  async function copy(key: Key, text: string) {
    clearTimeout(timerRef.current);
    try {
      // Sem contexto seguro, navigator.clipboard nem existe.
      if (!navigator.clipboard) throw new Error("clipboard unavailable");
      await navigator.clipboard.writeText(text);
    } catch {
      setCopied(null);
      setFallback(text);
      return;
    }
    setFallback(null);
    setCopied(key);
    timerRef.current = setTimeout(() => setCopied(null), COPIED_MS);
  }

  return { copied, fallback, copy, closeFallback: () => setFallback(null) };
}

function CopyFallback({ text, onClose }: { text: string; onClose: () => void }) {
  // Varias areas de copia na mesma tela: o id precisa ser unico.
  const id = useId();

  return (
    <div className="mt-4 rounded-lg border border-amber-500/40 bg-amber-500/10 p-4 text-left normal-case tracking-normal">
      <div className="flex items-start justify-between gap-4">
        <label htmlFor={id} className="text-sm font-normal text-black/70 dark:text-white/70">
          The browser blocked the clipboard. The text is selected below —
          copy it with Ctrl+C (⌘C on a Mac).
        </label>
        <button
          type="button"
          onClick={onClose}
          className="text-sm text-black/55 underline-offset-4 hover:text-black hover:underline dark:text-white/55 dark:hover:text-white"
        >
          Close
        </button>
      </div>
      <textarea
        id={id}
        readOnly
        autoFocus
        value={text}
        onFocus={(event) => event.currentTarget.select()}
        rows={12}
        className="mt-3 block w-full resize-y rounded-md border border-black/15 bg-white px-3 py-2 font-mono text-xs leading-relaxed text-black dark:border-white/20 dark:bg-black dark:text-white"
      />
    </div>
  );
}

/**
 * Renderiza tanto a story validada quanto o parcial que ainda chega: cada parte
 * aparece quando o primeiro trecho dela chega, e cresce dali.
 *
 * `copyable` so com a story validada: cada secao ganha o proprio "Copy".
 * `edit` (US-056) so com a story validada: cada secao ganha "Edit", e a que o
 * usuario mudou mostra "edited by you".
 */
function StoryView(
  props:
    | {
        story: PartialUserStory;
        provisional: true;
        copyable?: never;
        sources?: never;
        edit?: never;
      }
    | {
        story: UserStory;
        copyable: true;
        provisional?: never;
        sources?: StorySource[] | null;
        edit?: EditControls;
      },
) {
  const { story } = props;
  const [editing, setEditing] = useState<EditableSection | null>(null);
  const sources = props.sources ?? null;
  const claims = (story.problem_and_evidence ?? []).filter((claim) => claim.claim);
  const provisional = props.provisional === true;
  const full = props.copyable ? props.story : null;
  const controls = props.copyable ? props.edit : undefined;
  // Editando, a secao vazia tambem aparece: e onde se acrescenta o primeiro item.
  const editable = full !== null && controls !== undefined;
  const copyOf = (section: StorySection) =>
    full
      ? { text: sectionMarkdown(full, section), name: SECTION_TITLES[section].toLowerCase() }
      : undefined;
  const editOf = (section: EditableSection): SectionEdit | undefined =>
    full && controls
      ? {
          edited: controls.edited.includes(section),
          editing: editing === section,
          // Uma secao por vez: abrir outra fecha a anterior sem salvar.
          onEdit: () => setEditing(section),
          editor: (
            <SectionEditor
              key={section}
              section={section}
              story={full}
              onCancel={() => setEditing(null)}
              onSave={(next) => {
                controls.onSave(section, next);
                setEditing(null);
              }}
            />
          ),
          refineMenu: controls.refine && (
            <RefineMenu
              section={section}
              name={EDITABLE_TITLES[section].toLowerCase()}
              refine={controls.refine}
            />
          ),
        }
      : undefined;
  const scenarios = (story.acceptance_criteria ?? []).filter(
    (criterion) => criterion.scenario,
  );
  // Rotulos no idioma da story (revisao de 20/12): "Como / quero / para que"
  // e "Dado / Quando / Então / E" quando ela saiu em portugues.
  const labels = storyLabels({ ...story, acceptance_criteria: scenarios as AcceptanceCriterion[] });
  const storyEdit = editOf("story");
  const shows = (items: string[] | undefined) => (items?.length ?? 0) > 0 || editable;

  return (
    <article>
      {storyEdit?.editing && (
        <section>
          <h2 className="text-sm font-medium tracking-wide text-black/50 uppercase dark:text-white/50">
            Editing the story
          </h2>
          <div className="mt-4">{storyEdit.editor}</div>
        </section>
      )}

      {!storyEdit?.editing && story.title && (
        // flex-wrap (revisao de 20/12): a 375 px a barra de acoes descia para a
        // linha de baixo em vez de estourar a largura da pagina.
        <div className="flex flex-wrap items-start justify-between gap-4">
          <h2 className="min-w-0 text-2xl font-semibold tracking-tight text-balance break-words">
            {story.title}
            {storyEdit?.edited && <EditedBadge />}
          </h2>
          <div className="flex flex-wrap gap-2">
            {storyEdit && <EditButton name="story" onClick={storyEdit.onEdit} />}
            {storyEdit?.refineMenu}
            {full && <CopySection text={storyMarkdown(full)} name="story" />}
          </div>
        </div>
      )}

      {!storyEdit?.editing && story.as_a !== undefined && (
        <p className="mt-4 max-w-3xl text-lg leading-relaxed text-black/75 text-pretty dark:text-white/75">
          <Keyword>{labels.asA}</Keyword> {story.as_a}
          {story.i_want !== undefined && (
            <>
              , <Keyword>{labels.iWant}</Keyword> {story.i_want}
            </>
          )}
          {story.so_that !== undefined && (
            <>
              , <Keyword>{labels.soThat}</Keyword> {story.so_that.replace(/\.$/, "")}
              {/* Ponto final so quando a frase acabou de chegar. */}
              {!provisional && "."}
            </>
          )}
        </p>
      )}

      {story.size_warning?.too_big && story.size_warning.reason && (
        <p className="mt-6 max-w-3xl rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm text-black/75 dark:text-white/75">
          <span className="font-semibold">Size warning:</span> {story.size_warning.reason}
        </p>
      )}

      {/* v3 (US-055): cada afirmacao do problema com a fonte conferida, ou
          marcada como premissa. Enquanto gera, a citacao ainda nao foi
          conferida: so o `done` traz a versao checada. */}
      {claims.length > 0 && (
        <Section title="Problem and evidence" copy={copyOf("problem_and_evidence")}>
          {full && (
            <p className="mb-3 text-sm text-black/55 dark:text-white/55">
              {evidenceSummaryText(evidenceSummary(full)) ||
                "Each claim cites where it comes from, or is marked to confirm"}
              . Quotes were checked word for word against the source.
            </p>
          )}
          <ul className="space-y-3 text-sm leading-relaxed text-black/70 dark:text-white/70">
            {claims.map((claim, index) => (
              <li key={index} className="flex gap-3">
                <span
                  className={`mt-0.5 h-fit shrink-0 rounded px-1.5 py-0.5 text-xs font-medium ${
                    claim.kind === "evidence"
                      ? "bg-emerald-500/15 text-emerald-800 dark:text-emerald-300"
                      : "bg-amber-500/15 text-amber-800 dark:text-amber-300"
                  }`}
                >
                  {claim.kind === "evidence" ? "Evidence" : "To confirm"}
                </span>
                <div>
                  <p>{claim.claim}</p>
                  {claim.kind === "evidence" && claim.citation?.quote && (
                    <p className="mt-1 text-xs text-black/55 dark:text-white/55">
                      {claim.citation.source_id &&
                        citationLabel(
                          {
                            source_id: claim.citation.source_id,
                            quote: claim.citation.quote,
                          },
                          sources,
                        )}
                      : <q className="italic">{claim.citation.quote}</q>
                    </p>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </Section>
      )}

      {/* Antes dos criterios: o que precisa de confirmacao antes de qualquer
          criterio valer (ADR-008). */}
      {shows(story.assumptions) && (
        <Section
          title="Assumptions to confirm"
          copy={copyOf("assumptions")}
          edit={editOf("assumptions")}
        >
          <p className="mb-3 text-sm text-black/55 dark:text-white/55">
            Not in your description. Confirm or correct before using the story.
          </p>
          <BulletList items={story.assumptions ?? []} />
        </Section>
      )}

      {(scenarios.length > 0 || editable) && (
        <Section
          title="Acceptance criteria"
          copy={copyOf("acceptance_criteria")}
          edit={editOf("acceptance_criteria")}
        >
          <ol className="space-y-4">
            {scenarios.map((criterion, index) => (
              <li key={index}>
                <Scenario criterion={criterion} labels={labels} />
              </li>
            ))}
          </ol>
        </Section>
      )}

      {shows(story.definition_of_done) && (
        <Section
          title="Definition of done"
          copy={copyOf("definition_of_done")}
          edit={editOf("definition_of_done")}
        >
          <BulletList items={story.definition_of_done ?? []} />
        </Section>
      )}

      {shows(story.edge_cases) && (
        <Section title="Edge cases" copy={copyOf("edge_cases")} edit={editOf("edge_cases")}>
          <BulletList items={story.edge_cases ?? []} />
        </Section>
      )}

      {shows(story.open_questions) && (
        <Section
          title="Open questions"
          copy={copyOf("open_questions")}
          edit={editOf("open_questions")}
        >
          <BulletList items={(story.open_questions ?? []).map(withoutConfirm)} />
        </Section>
      )}

      {shows(story.out_of_scope) && (
        <Section title="Out of scope" copy={copyOf("out_of_scope")} edit={editOf("out_of_scope")}>
          <BulletList items={story.out_of_scope ?? []} />
        </Section>
      )}

      {story.success_metric?.metric && (
        <Section
          title="Success metric"
          copy={copyOf("success_metric")}
          edit={editOf("success_metric")}
        >
          <dl className="space-y-2 text-sm leading-relaxed text-black/70 dark:text-white/70">
            <div>
              <dt className="inline font-semibold text-black dark:text-white">Metric: </dt>
              <dd className="inline">{story.success_metric.metric}</dd>
            </div>
            {story.success_metric.how_to_measure && (
              <div>
                <dt className="inline font-semibold text-black dark:text-white">
                  How to measure:{" "}
                </dt>
                <dd className="inline">{story.success_metric.how_to_measure}</dd>
              </div>
            )}
            {story.success_metric.baseline && (
              <div>
                <dt className="inline font-semibold text-black dark:text-white">Baseline: </dt>
                <dd className="inline">{story.success_metric.baseline}</dd>
              </div>
            )}
          </dl>
        </Section>
      )}
    </article>
  );
}

/**
 * Moldura do conteudo nao validado (ADR-006). Enquanto gera, avisa que aquilo
 * ainda nao e definitivo: quem le um sexto cenario e depois recebe erro de
 * validacao precisa ter sido avisado antes. Se o stream falha, o conteudo fica,
 * marcado como incompleto, junto da mensagem de erro.
 */
function Provisional({
  status,
  startedAt,
  children,
}: {
  status: "generating" | "incomplete";
  startedAt?: number;
  children: ReactNode;
}) {
  const generating = status === "generating";

  return (
    <div
      aria-busy={generating}
      className={`mt-6 rounded-xl border border-dashed p-5 first:mt-0 sm:p-6 ${
        generating
          ? "border-amber-500/60 bg-amber-500/5"
          : "border-red-500/50 bg-red-500/5 opacity-75"
      }`}
    >
      <p className="mb-5 flex items-center gap-2 text-xs font-medium tracking-wide text-black/55 uppercase dark:text-white/55">
        <span
          aria-hidden="true"
          className={`h-2 w-2 rounded-full ${
            generating ? "animate-pulse bg-amber-500" : "bg-red-500"
          }`}
        />
        {generating ? (
          <>
            Generating — not final until it finishes
            {startedAt !== undefined && <Elapsed startedAt={startedAt} />}
          </>
        ) : (
          "Incomplete — this is not a valid story"
        )}
      </p>
      {children}
    </div>
  );
}

// Cada passo e uma lista: o primeiro item leva a palavra-chave, os seguintes
// viram "And" ("E" em portugues). O texto do modelo vem sem palavra-chave.
function steps(keyword: string, items: string[], and: string) {
  return items.map((text, index) => ({
    keyword: index === 0 ? keyword : and,
    continued: index > 0,
    text,
  }));
}

function Scenario({
  criterion,
  labels,
}: {
  criterion: Partial<AcceptanceCriterion>;
  labels: StoryLabels;
}) {
  const lines = [
    ...steps(labels.given, criterion.given ?? [], labels.and),
    ...steps(labels.when, criterion.when ?? [], labels.and),
    ...steps(labels.then, criterion.then ?? [], labels.and),
  ];

  return (
    <div className="rounded-xl border border-black/10 p-5 font-mono text-sm leading-relaxed break-words dark:border-white/15">
      <p>
        <span className="font-semibold">{labels.scenario}:</span> {criterion.scenario}
      </p>
      <ul className="mt-2 space-y-1">
        {lines.map((line, index) => (
          <li
            key={index}
            className={line.continued ? "pl-10" : "pl-4"}
          >
            <span className="font-semibold text-black/55 dark:text-white/55">
              {line.keyword}
            </span>{" "}
            {line.text}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** O que a tela passa para a story poder ser editada (US-056). */
type EditControls = {
  edited: EditableSection[];
  onSave: (section: EditableSection, story: UserStory) => void;
  refine?: RefineControls;
};

/** O estado de edicao de uma secao. */
type SectionEdit = {
  edited: boolean;
  editing: boolean;
  onEdit: () => void;
  editor: ReactNode;
  /** O menu "Refine…" (US-057), se a secao tem acoes. */
  refineMenu?: ReactNode;
};

function Section({
  title,
  copy,
  edit,
  children,
}: {
  title: string;
  copy?: { text: string; name: string };
  edit?: SectionEdit;
  children: ReactNode;
}) {
  return (
    <section className="mt-10">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <h3 className="text-sm font-medium tracking-wide text-black/50 uppercase dark:text-white/50">
          {title}
          {edit?.edited && <EditedBadge />}
        </h3>
        {!edit?.editing && (
          <div className="flex gap-2">
            {edit && <EditButton name={title.toLowerCase()} onClick={edit.onEdit} />}
            {edit?.refineMenu}
            {copy?.text && <CopySection text={copy.text} name={copy.name} />}
          </div>
        )}
      </div>
      <div className="mt-4">{edit?.editing ? edit.editor : children}</div>
    </section>
  );
}

/** Proveniencia: esta secao e do usuario, nao da IA (US-056). */
function EditedBadge() {
  return (
    <span className="ml-2 inline-block rounded bg-sky-500/15 px-1.5 py-0.5 align-middle text-xs font-medium tracking-normal text-sky-800 normal-case dark:text-sky-300">
      edited by you
    </span>
  );
}

function EditButton({ name, onClick }: { name: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={`Edit ${name}`}
      className="shrink-0 rounded-md border border-black/15 px-2.5 py-1 text-xs font-medium tracking-normal text-black/60 normal-case transition-colors hover:bg-black/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black dark:border-white/20 dark:text-white/60 dark:hover:bg-white/10 dark:focus-visible:outline-white"
    >
      Edit
    </button>
  );
}

/**
 * O formulario de uma secao (US-056). Comeca com o texto atual; "Save" so
 * muda esta secao, e um rascunho que nao forma a secao (um cenario sem Then,
 * uma lista de DoD vazia) mostra o porque e nao grava nada.
 */
function SectionEditor({
  section,
  story,
  onSave,
  onCancel,
}: {
  section: EditableSection;
  story: UserStory;
  onSave: (story: UserStory) => void;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState<SectionDraft>(() => sectionDraft(story, section));
  const [error, setError] = useState<string | null>(null);
  const baseId = useId();
  const errorId = `${baseId}-error`;
  const input =
    "mt-1.5 block w-full rounded-lg border border-black/15 bg-transparent px-3 py-2 text-sm leading-relaxed focus-visible:border-black/40 focus-visible:outline-none aria-[invalid=true]:border-red-500/60 dark:border-white/20 dark:focus-visible:border-white/50";
  const fields = editorFields(section, story);

  function save(event: FormEvent) {
    event.preventDefault();
    const result = applyDraft(story, section, draft);
    if ("error" in result) {
      setError(result.error);
      return;
    }
    onSave(result.story);
  }

  return (
    <form
      onSubmit={save}
      onKeyDown={(event) => {
        if (event.key === "Escape") onCancel();
      }}
      aria-label={`Edit ${EDITABLE_TITLES[section].toLowerCase()}`}
      className="space-y-4 rounded-xl border border-sky-500/40 bg-sky-500/5 p-4"
    >
      {fields.map((field, index) => {
        const id = `${baseId}-${field.key}`;
        const common = {
          id,
          value: draft[field.key] ?? "",
          onChange: (event: { target: { value: string } }) => {
            setDraft({ ...draft, [field.key]: event.target.value });
            setError(null);
          },
          autoFocus: index === 0,
          "aria-invalid": error ? true : undefined,
          "aria-describedby": [field.hint ? `${id}-hint` : "", error ? errorId : ""]
            .filter(Boolean)
            .join(" ") || undefined,
          className: `${input} ${section === "acceptance_criteria" ? "font-mono" : ""}`,
        };
        return (
          <div key={field.key}>
            <label htmlFor={id} className="text-sm font-medium">
              {field.label}
            </label>
            {field.multiline ? (
              <textarea rows={field.rows ?? 3} {...common} />
            ) : (
              <input type="text" {...common} />
            )}
            {field.hint && (
              <p id={`${id}-hint`} className="mt-1 text-xs text-black/55 dark:text-white/55">
                {field.hint}
              </p>
            )}
          </div>
        );
      })}
      {error && (
        <p id={errorId} role="alert" className="text-sm text-red-700 dark:text-red-400">
          {error}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="submit"
          className="rounded-lg bg-black px-3 py-1.5 text-sm font-medium text-white transition-colors hover:bg-black/80 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black dark:bg-white dark:text-black dark:hover:bg-white/80 dark:focus-visible:outline-white"
        >
          Save
        </button>
        <button
          type="button"
          onClick={onCancel}
          className="rounded-lg border border-black/15 px-3 py-1.5 text-sm transition-colors hover:bg-black/5 dark:border-white/20 dark:hover:bg-white/10"
        >
          Cancel
        </button>
        <span className="text-xs text-black/50 dark:text-white/50">
          Only this section changes. The AI will not overwrite it without asking you.
        </span>
      </div>
    </form>
  );
}

function BulletList({ items }: { items: string[] }) {
  if (items.length === 0) {
    return <p className="text-sm text-black/45 dark:text-white/45">None yet.</p>;
  }
  return (
    <ul className="list-disc space-y-2 pl-5 text-sm leading-relaxed text-black/70 marker:text-black/30 dark:text-white/70 dark:marker:text-white/30">
      {items.map((item, index) => (
        <li key={index}>{item}</li>
      ))}
    </ul>
  );
}

function Keyword({ children }: { children: ReactNode }) {
  return <span className="font-semibold text-black dark:text-white">{children}</span>;
}

/**
 * Le o corpo em Server-Sent Events. EventSource nao serve: so faz GET, e a
 * descricao vai no corpo de um POST. `onChunk` roda a cada trecho recebido.
 */
async function* readEvents(
  body: ReadableStream<Uint8Array>,
  onChunk: () => void,
): AsyncGenerator<StreamEvent> {
  const reader = body.getReader();
  // stream: true guarda um caractere multibyte cortado entre dois trechos.
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) return;
    onChunk();
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let end: number;
    while ((end = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      let event = "message";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data += line.slice(5).trim();
      }
      if (data) yield { event, data: JSON.parse(data) };
    }
  }
}

/** Ha algo para ler: qualquer string nao vazia, em qualquer campo. */
function hasText(value: unknown): boolean {
  if (typeof value === "string") return value.trim().length > 0;
  if (Array.isArray(value)) return value.some(hasText);
  if (value && typeof value === "object") return Object.values(value).some(hasText);
  return false;
}

// Medicao da AC da US-006 ("primeiro trecho em menos de 3s"): do clique em
// Generate ate o primeiro conteudo legivel pintado na tela, e nao o primeiro
// byte do JSON. Fica no painel Performance do DevTools como "first-content".
const CLICK_MARK = "generate-click";
const DEV = process.env.NODE_ENV !== "production";

function useFirstContentMeasure(state: State) {
  const measured = useRef(false);

  useEffect(() => {
    if (state.kind === "loading") measured.current = false;
    if (state.kind !== "streaming" || measured.current) return;
    measured.current = true;
    // O efeito roda depois do commit; o proximo frame ja vem depois da pintura.
    requestAnimationFrame(() => {
      const entry = performance.measure("first-content", CLICK_MARK);
      if (DEV) console.info(`[po-copilot] first-content ms=${Math.round(entry.duration)}`);
    });
  }, [state]);
}

// A ordem em que os campos chegaram no stream: a das chaves do JSON gerado.
function logFieldOrder(story: PartialUserStory | undefined) {
  if (DEV && story) console.info(`[po-copilot] field-order ${Object.keys(story).join(",")}`);
}
