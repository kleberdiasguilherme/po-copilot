# RAG aplicado ao trabalho de PO/PM: pesquisa para o PO Copilot

*Data: 08/10/2026. Escopo: gerador de User Stories, sintetizador de feedback via RAG e priorizador RICE. Stack: Next.js + FastAPI + Claude + LangChain + pgvector, com orçamento de ~US$100/mês.*

> **Aviso de método (leia primeiro).** Nesta sessão a busca web e o acesso a sites de fornecedores e ao GitHub estavam **bloqueados** pela política do ambiente. Só deu para consultar diretamente os registros **PyPI e npm**: versões e datas abaixo marcadas com ✅ foram conferidas hoje. O restante (funcionalidades de produtos de mercado, números de artigos técnicos) vem do meu conhecimento até jun/2026 e está marcado com ⚠️ **"não verificado"**. Antes de citar qualquer coisa numa entrevista ou num README público, confira o link. Não incluí preços de fornecedores porque não deu para confirmar.

---

## Resumo executivo

- **O mercado já cobre a síntese de feedback "genérica".** Productboard, Dovetail, Atlassian (Rovo + Jira Product Discovery) e Notion AI já agrupam e resumem feedback dentro dos próprios dados ⚠️. Para se diferenciar, o caminho não é "resumir feedback". É **rastreabilidade de ponta a ponta**: insight → evidência citada → User Story → score RICE justificado, tudo com avaliação mensurável.
- **Um MVP bem feito não precisa de GraphRAG nem de agentes.** O que dá retorno é chunking simples por item de feedback, embeddings bons, **busca híbrida (BM25 + vetor com RRF)**, um reranker opcional e citações obrigatórias.
- **Avaliação é o que vai te diferenciar como candidato a PM de IA.** Um *golden set* pequeno (30 a 50 perguntas), métricas de faithfulness e context precision/recall (RAGAS ou DeepEval), tracing no Langfuse e regressão no CI com Promptfoo. Tudo isso é open source e cabe no orçamento ✅.
- **pgvector + LangChain continua sensato em 2026, com ressalvas.** O pacote `langchain-postgres` está ativo (v0.0.19, 06/10/2026 ✅), já traz hybrid search com RRF e marcou o `PGVector` antigo como deprecated em favor do `PGVectorStore` ✅. Use LangChain só na camada de retrieval; para chamar o Claude, use o SDK direto.
- **Riscos principais:** feedback sintético homogêneo demais (avaliação otimista), custo de LLM-as-judge somado ao custo de geração, e a falta de pt-BR/japonês no produto, o que pesa para vagas no Japão.

---

## 1. Casos de uso de RAG para PO/PM e ferramentas de mercado

### 1.1 Casos de uso que se repetem

| Caso de uso | Onde o RAG entra | Valor para o PO |
|---|---|---|
| Síntese de feedback (tickets, NPS, entrevistas, reviews) | Recupera os trechos relevantes por tema e gera clusters ou resumos **com citação** | Reduz horas de leitura e liga cada insight à evidência |
| Discovery e perguntas ad hoc ("por que clientes enterprise cancelam?") | Q&A sobre a base de pesquisa e feedback | Responde rápido sem precisar de analista |
| Escrita de specs e User Stories | Recupera PRDs anteriores, glossário, regras de negócio e feedback relacionado | Histórias consistentes com o domínio e critérios de aceite fundamentados |
| Busca em docs internos (Confluence, Notion, Drive) | Busca semântica e Q&A corporativo | Menos retrabalho e menos "quem sabe disso?" |
| Priorização | Recupera a evidência que alimenta o Reach e o Impact do RICE | O score deixa de ser chute e passa a ter justificativa auditável |

### 1.2 Ferramentas de mercado ⚠️ (não verificado nesta sessão)

| Ferramenta | O que faz com IA (até onde sei) | Limitação / brecha |
|---|---|---|
| **Productboard AI** | Vincula feedback a features automaticamente, resume insights e ajuda a rascunhar specs | Só funciona dentro do Productboard, caro para times pequenos, a priorização segue o modelo da ferramenta |
| **Dovetail** | Transcrição, tagging e clustering de temas, resumos e busca/Q&A sobre a base de pesquisa | Foco em UX research. Não gera backlog nem prioriza |
| **Atlassian Rovo + Jira Product Discovery** | Busca e chat corporativo sobre Jira/Confluence/conectores, agentes que geram e refinam issues, ideias e insights no JPD | Preso ao ecossistema Atlassian. Qualidade depende da higiene dos dados |
| **Notion AI** | Q&A e busca sobre o workspace e conectores, resumos e rascunhos de docs | Genérico. Não tem modelo de feedback → insight → priorização |
| Outros (Enterpret, Unwrap, Zeda.io, Kraftful, ChatPRD) | Análise de feedback em escala e geração de PRDs | Produtos de nicho, cada um cobre um pedaço do fluxo |

### 1.3 O espaço que sobra para o PO Copilot (como portfólio)

1. **Fluxo fechado e auditável**: feedback → tema (com N evidências citadas) → User Story com critérios de aceite → RICE com Reach e Impact derivados das evidências. As ferramentas acima cobrem pedaços desse fluxo. Ver o fluxo inteiro e auditável é o que convence um entrevistador.
2. **Avaliação pública**: um painel com faithfulness, precisão de citação, custo por query e latência p95. Isso mostra maturidade de PM de produto de IA, e quase nenhum projeto de portfólio tem.
3. **Multilíngue (pt-BR / en / ja)**: para Cybozu, Mercari e Rakuten, mostrar feedback em japonês sendo sintetizado (mesmo sintético) é um diferencial concreto.
4. **Transparência de custo**: um dashboard de US$/query alinhado ao orçamento de US$100/mês. É um argumento de produto, não só de engenharia.

---

## 2. Estado da arte técnico: o que vale para o MVP

| Técnica | O que é | Veredito para o MVP |
|---|---|---|
| **Chunking** | Divisão dos documentos em pedaços | ✅ **Faça simples.** Feedback já é curto: 1 item = 1 chunk, com metadados (fonte, data, segmento, plano, sentimento). Docs longos (PRDs): recursivo por cabeçalho, ~300 a 800 tokens com pequena sobreposição. Chunking "semântico" sofisticado raramente compensa no início |
| **Embeddings** | Vetores densos | ✅ Use um modelo multilíngue de API (a Anthropic não oferece embeddings próprios e indica a Voyage AI na documentação ⚠️) ou um open source multilíngue via `sentence-transformers` (v6.1.0, 18/09/2026 ✅). Teste em pt-BR e ja antes de fixar |
| **Hybrid search (BM25 + vetor)** | Combina termos exatos (nomes de feature, códigos) com semântica, fundindo via RRF | ✅ **Vale muito.** Feedback tem jargão e nomes próprios. O `PGVectorStore` já suporta isso com `HybridSearchConfig(fusion_function=reciprocal_rank_fusion)` ✅ |
| **Reranking** | Um cross-encoder reordena o top-k (ex.: 50 → 5) | 🟡 **Fase 2.** Ganho alto e barato, mas meça antes e depois com o golden set |
| **Contextual Retrieval** (Anthropic) | O LLM gera um contexto curto para cada chunk antes de indexar | 🟡 **Opcional.** O artigo da Anthropic (set/2024, anterior à janela 2025–26) relata −35% de falhas de retrieval com contextual embeddings, −49% somando BM25 contextual e −67% somando reranking ⚠️. Para feedback curto o ganho tende a ser menor. Para PRDs longos, vale. Com prompt caching o custo de indexação cai |
| **"Sem RAG" (contexto longo)** | Colocar tudo no prompt | ✅ **Considere.** A própria Anthropic sugere que bases pequenas (~200k tokens) podem ir direto no prompt com caching ⚠️. Com poucas centenas de feedbacks sintéticos isso pode bastar. Use como baseline para justificar o RAG |
| **GraphRAG** | Grafo de entidades e comunidades para perguntas globais | ❌ **Exagero para o MVP.** Indexação cara e complexa. Uma alternativa barata para perguntas globais ("quais os top temas?") é clustering + resumo por cluster (map-reduce) |
| **Agentic RAG** | LLM decide quando, onde e quantas vezes buscar | ❌/🟡 Desnecessário no MVP. No máximo um roteador simples (query de tema vs. query factual) |

**Pipeline recomendado (MVP):** ingestão → 1 chunk por feedback + metadados → embeddings → `PGVectorStore` híbrido (top-30) → filtro por metadados → (fase 2: rerank top-5) → Claude com instrução de **citar IDs** → validação de que cada citação existe.

---

## 3. Avaliação e LLMOps

### 3.1 Métricas

| Métrica | Pergunta que responde | Como medir |
|---|---|---|
| **Faithfulness / groundedness** | A resposta se apoia só no contexto recuperado? | LLM-as-judge (RAGAS/DeepEval) |
| **Context precision** | O que foi recuperado é relevante (e veio bem ranqueado)? | Golden set + juiz |
| **Context recall** | Recuperou tudo o que era necessário? | Golden set com evidências esperadas |
| **Answer relevancy** | Respondeu à pergunta? | Juiz |
| **Precisão de citação** (custom) | Os IDs citados existem e sustentam a frase? | Checagem determinística + juiz |
| **Qualidade de User Story** (custom) | Segue INVEST, tem critérios de aceite testáveis? | G-Eval/rubrica no DeepEval |
| **Operacionais** | Custo/query, latência p50/p95, tokens in/out, taxa de erro | Langfuse + PostHog + Sentry |

### 3.2 Frameworks (versões verificadas no PyPI/npm hoje ✅)

| Ferramenta | Versão / data | Papel no PO Copilot |
|---|---|---|
| **RAGAS** | 0.4.3 (13/01/2026) | Métricas RAG clássicas e geração de test set sintético. Atenção: o repositório aparece agora sob `vibrantlabsai/ragas` e o último release no PyPI tem ~9 meses, então fique de olho na manutenção |
| **DeepEval** | 4.2.8 (02/10/2026) | Testes estilo pytest com métricas RAG, G-Eval e hallucination. Muito ativo |
| **Langfuse** | SDK 4.17.0 (05/10/2026) | Tracing, datasets, experimentos e LLM-as-judge. Open source, pode ser self-hosted ou rodar no free tier ⚠️ |
| **Promptfoo** | 0.124.1 (npm) | Regressão de prompts no CI (GitHub Actions) e red teaming |

**Sugestão:** Langfuse (tracing e custo) + DeepEval **ou** RAGAS (escolha um) + Promptfoo no CI. Não use os três de eval ao mesmo tempo.

### 3.3 Custo e latência (dentro de US$100/mês)

- **Prompt caching** do Claude para o system prompt e o contexto fixo (glossário, templates de US).
- **Roteamento por modelo**: modelo menor (família Haiku) para classificação, tagging e juiz. Modelo maior (Sonnet) só para síntese final e geração de User Story. Confira os preços atuais na página oficial antes de calcular.
- **Batch API** para indexação e para gerar o feedback sintético (assíncrono e mais barato ⚠️).
- **Evals com amostragem**: rode a suíte completa só no CI ou semanalmente, não a cada request.
- **Hard limits**: teto de gasto no console da Anthropic, rate limit por usuário na demo pública e cache de respostas para queries repetidas.
- 🚩 **Bloqueio de custo a vigiar:** demo pública aberta mais LLM-as-judge pode estourar o orçamento. Coloque um login simples ou um limite diário.

---

## 4. pgvector + LangChain em 2026: ainda faz sentido?

**Veredito: sim para pgvector, e sim com moderação para LangChain.**

| Opção | Prós | Contras para projeto solo |
|---|---|---|
| **pgvector (Neon/Supabase)** | Um banco só (dados relacionais + vetores + BM25/FTS), SQL, filtros por metadados triviais, free tiers ⚠️, suficiente para milhares a milhões de vetores | Tuning de índice (HNSW) e hybrid search exigem algum SQL. Escala extrema não é o caso aqui |
| **LangChain (`langchain` 1.4.3 ✅ + `langchain-postgres` 0.0.19 ✅)** | `PGVectorStore` com hybrid search e RRF pronto, loaders e splitters, integração com LangSmith/Langfuse. "LangChain" é palavra-chave em vagas | Abstrações mudam com frequência (`PGVector` foi deprecated → `PGVectorStore` ✅), o pacote postgres ainda está na versão 0.0.x e depurar é mais difícil |
| **LlamaIndex** (0.14.25, 21/09/2026 ✅) | Muito focado em RAG/ingestão, bons componentes de indexação e query | Mais uma abstração. Não traz ganho claro sobre LangChain neste escopo |
| **SDK direto (`anthropic` 1.12.1 ✅ + `pgvector` 0.5.0 ✅ + SQL)** | Controle total, menos dependências, tracing limpo, ótimo para mostrar entendimento | Você escreve chunking, hybrid search e RRF à mão (cerca de 100 a 200 linhas) |
| Vector DBs dedicados (Qdrant, Pinecone, Weaviate) ⚠️ | Hybrid e rerank nativos, escala | Mais um serviço, mais custo e mais complexidade. Desnecessário |

**Recomendação prática:** **pgvector no Supabase ou Neon** + **`langchain-postgres` (`PGVectorStore`) só para ingestão e retrieval** + **SDK `anthropic` direto para geração** (streaming, caching, tool use e citações sem camada intermediária). Fixe as versões no `requirements.txt`.

---

## 5. Recomendações para o PO Copilot

1. **Comece com uma baseline sem RAG.** Feedbacks no prompt com caching. Depois mostre, com números do golden set, quanto o RAG híbrido melhora. Essa narrativa de PM ("medi antes de construir") vale muito em entrevista.
2. **Faça das citações obrigatórias o centro do produto.** Todo tema, User Story e score RICE aponta para IDs de feedback. A UI mostra a evidência ao clicar. Valide as citações de forma determinística.
3. **Hybrid search no `PGVectorStore` desde o dia 1 e reranker na fase 2**, com comparação antes e depois publicada no README.
4. **Golden set de 30 a 50 casos e evals no CI.** DeepEval (ou RAGAS) + Promptfoo no GitHub Actions, com Langfuse para tracing e custo. Mostre o painel no portfólio.
5. **Feedback sintético com diversidade controlada.** Gere a partir de personas, segmentos, tons, erros de digitação, idiomas (pt-BR/en/ja) e temas plantados (ground truth conhecido). Assim dá para medir se o sintetizador recupera os temas que você plantou. Documente que os dados são sintéticos.
6. **RICE transparente.** Reach e Impact derivados de contagens e severidade das evidências, Confidence ligado à quantidade e diversidade de fontes, Effort informado pelo humano. O LLM explica, mas não "inventa" o score.
7. **Suporte a japonês e um caso de uso ligado ao kintone** (ex.: importar feedback de um app kintone via API). Isso conversa diretamente com a vaga da Cybozu. ⚠️ Confirme a API e os termos do kintone antes.

### Riscos

| Risco | Impacto | Mitigação |
|---|---|---|
| Feedback sintético homogêneo → métricas infladas | Alto | Temas plantados, ruído, idiomas variados, alguns dados públicos reais (ex.: reviews públicas, respeitando os termos) |
| Custo (geração + juiz + demo pública) | Médio/Alto | Roteamento Haiku/Sonnet, caching, batch, teto de gasto, rate limit |
| Alucinação de citações/IDs | Alto | Validação determinística e recusa quando a evidência for insuficiente |
| Breaking changes no LangChain/`langchain-postgres` (0.0.x) | Médio | Fixar versões e isolar o retrieval atrás de uma interface própria |
| Escopo inflado (GraphRAG, agentes) | Médio | Roadmap com critérios de saída baseados em métricas |
| Embeddings fracos em japonês | Médio | Testar 2 ou 3 modelos multilíngues no golden set em ja |
| LGPD/privacidade se usar dados reais | Médio | Manter dados sintéticos ou anonimizar; documentar |

---

## Fontes

**Verificadas nesta sessão (registros oficiais, consultados em 08/10/2026):**
- RAGAS (PyPI): https://pypi.org/project/ragas/ · docs: https://docs.ragas.io/
- DeepEval (PyPI): https://pypi.org/project/deepeval/
- Langfuse SDK (PyPI): https://pypi.org/project/langfuse/
- Promptfoo (npm): https://www.npmjs.com/package/promptfoo
- LangChain (PyPI): https://pypi.org/project/langchain/
- langchain-postgres (PyPI, README com deprecation do `PGVector` e hybrid search via RRF): https://pypi.org/project/langchain-postgres/ · repo: https://github.com/langchain-ai/langchain-postgres
- LlamaIndex (PyPI): https://pypi.org/project/llama-index/
- pgvector-python (PyPI): https://pypi.org/project/pgvector/ · pgvector: https://github.com/pgvector/pgvector
- Anthropic Python SDK (PyPI): https://pypi.org/project/anthropic/
- sentence-transformers (PyPI): https://pypi.org/project/sentence-transformers/

**Não verificadas nesta sessão (acesso web bloqueado). Confira antes de citar:**
- Anthropic, "Introducing Contextual Retrieval" (set/2024): https://www.anthropic.com/news/contextual-retrieval
- Anthropic docs (embeddings / Voyage AI): https://docs.anthropic.com/en/docs/build-with-claude/embeddings
- Productboard AI: https://www.productboard.com/
- Dovetail: https://dovetail.com/
- Atlassian Rovo: https://www.atlassian.com/software/rovo · Jira Product Discovery: https://www.atlassian.com/software/jira/product-discovery
- Notion AI: https://www.notion.so/product/ai
- Microsoft GraphRAG: https://github.com/microsoft/graphrag
- Langfuse: https://langfuse.com/ · Promptfoo: https://www.promptfoo.dev/

*Lacuna conhecida: não consegui levantar fontes 2025–2026 sobre funcionalidades e preços atuais das ferramentas de mercado nem benchmarks recentes de retrieval. Recomendo rodar esta pesquisa de novo num ambiente com busca web habilitada para completar as seções 1.2 e 2.*
