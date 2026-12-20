# Deploy

| Parte | Onde | Custo | Status |
|---|---|---|---|
| Frontend (`apps/web`) | Vercel Hobby | US$0 | No ar desde o M0 |
| Backend (`apps/api`) | Render, plano gratuito (`render.yaml`) | US$0 | US-034 — decisão no ADR-007 |

A escolha de hospedagem e a estratégia de custo são uma decisão só, registrada no [ADR-007](adr/ADR-007-free-hosting-and-cost-guards.md). Em resumo: nenhum gasto novo; o Render gratuito roda uma instância só, e é isso que mantém válidos o limite por IP e a cota diária em memória.

## A ordem importa

Cada lado precisa da URL do outro:

1. **Render primeiro.** O `render.yaml` já traz a URL da Vercel em `CORS_ORIGINS`, então o CORS sai certo no primeiro deploy. O deploy gera a URL da API.
2. **Vercel depois**, com a URL da API em `NEXT_PUBLIC_API_URL`, e um redeploy.

## 1. Render — backend

1. Em <https://render.com>, entre com o GitHub. **Se em algum momento pedir cartão, pare**: a premissa do ADR-007 deixou de valer.
2. **New → Blueprint**, escolha o repositório `kleberdiasguilherme/po-copilot`. O Render lê o `render.yaml` da raiz.
3. Ele pede o valor de `ANTHROPIC_API_KEY` (no arquivo, `sync: false`). Cole a chave ali. Ela fica só no painel, nunca no git.
4. Confirme. O build roda `pip install -r requirements.txt` em `apps/api`, e o serviço sobe com `--no-proxy-headers`: o IP do visitante vem do `CF-Connecting-IP` (ADR-007).

O que o `render.yaml` já define, para não preencher à mão:

| Campo | Valor |
|---|---|
| Plano | `free` |
| Região | `virginia` |
| Root directory | `apps/api` |
| Start | `uvicorn app.main:app --host 0.0.0.0 --port $PORT --no-proxy-headers` |
| Healthcheck | `/health` |
| `PYTHON_VERSION` | `3.13.13` |
| `ENVIRONMENT` | `production` |
| `CORS_ORIGINS` | `https://po-copilot-kleberdias.vercel.app` |

Os limites de custo têm padrão no código (`app/config.py`) e podem ser trocados por variável no painel, sem commit:

| Variável | Padrão | O que limita |
|---|---|---|
| `DAILY_GENERATION_QUOTA` | `40` | gerações por dia, somando todos os visitantes (foi 10 com o demo no Sonnet; voltou a 20 com o Haiku, [ADR-010](adr/ADR-010-thinking-disabled-and-haiku-demo.md); 40 desde 20/12, [ADR-016](adr/ADR-016-demo-limits-for-evaluators.md)) |
| `DEMO_MODEL` | `claude-haiku-5-5` | o modelo do demo grátis ([mini-eval de 17/12](evals/2026-12-thinking-disabled.md)). Antes se chamava `ANTHROPIC_MODEL` |
| `GENERATION_THINKING` | `disabled` | raciocínio do modelo nas gerações: `disabled` ou `adaptive` ([ADR-010](adr/ADR-010-thinking-disabled-and-haiku-demo.md)). `adaptive` é o caminho de volta sem deploy |
| `BYOK_ALLOWED_MODELS` | `claude-haiku-5-5,claude-sonnet-5` | modelos que o visitante pode usar com a própria chave (F0B, sessão 2). Todo modelo aqui precisa de preço em `app/pricing.py` (um teste quebra sem) |
| `DEMO_CREDIT_BALANCE_USD` / `DEMO_CREDIT_BALANCE_AS_OF` | `4.01` / `2026-12-18` | não limita nada: é o saldo do crédito da Anthropic lido no Console e a data da leitura. O `/metrics` desconta o gasto do demo desde essa data e projeta quantos dias o resto dura (F8-S1). Ao conferir o Console, atualize os dois |
| `BYOK_DEFAULT_MODEL` | `claude-haiku-5-5` | o padrão quando o visitante não escolhe |
| `RATE_LIMIT_REQUESTS` | `10` | gerações do demo por IP na janela, divididas entre stories e perguntas do RAG (era 3; [ADR-016](adr/ADR-016-demo-limits-for-evaluators.md)) |
| `RATE_LIMIT_WINDOW_SECONDS` | `3600` | a janela do limite por IP do demo |
| `BYOK_RATE_LIMIT_REQUESTS` | `30` | gerações por IP com a chave do visitante ([ADR-009](adr/ADR-009-demo-model-and-bring-your-own-key.md)): protege o servidor, não o crédito |
| `BYOK_RATE_LIMIT_WINDOW_SECONDS` | `3600` | a janela desse limite |
| `MAX_WORKSPACES` | `200` | workspaces anônimos ativos no total ([ADR-011](adr/ADR-011-anonymous-workspaces-retention-limits.md)); protege o armazenamento do Neon grátis |
| `WORKSPACE_CREATE_RATE_LIMIT_REQUESTS` | `10` | workspaces novos por IP na janela |
| `WORKSPACE_CREATE_RATE_LIMIT_WINDOW_SECONDS` | `3600` | a janela desse limite |
| `VOYAGE_BATCH_MAX_TOKENS` | `8000` | tokens estimados por requisição à Voyage na ingestão (F1-S3); o limite da conta sem cartão não é publicado, e um 429 espera e tenta de novo |
| `DOCUMENT_UPLOAD_RATE_LIMIT_REQUESTS` | `30` | uploads de documento por IP na janela |
| `DOCUMENT_UPLOAD_RATE_LIMIT_WINDOW_SECONDS` | `3600` | a janela desse limite |
| `RAG_MIN_SIMILARITY` | `0.35` | similaridade mínima do melhor trecho para chamar o modelo na pergunta com fontes (F1-S4); abaixo, "not enough evidence" sem custo. Medida em `docs/evals/2026-12-rag-threshold.md` |
| `ASK_RATE_LIMIT_REQUESTS` | `60` | perguntas por IP na janela (as que chamam o modelo também contam no limite e na cota do demo) |
| `ASK_RATE_LIMIT_WINDOW_SECONDS` | `3600` | a janela desse limite |
| `THEME_RATE_LIMIT_REQUESTS` | `2` | gerações de temas de feedback por IP na janela, no demo (F3-S3, [ADR-012](adr/ADR-012-feedback-themes-clustered-in-code.md)); separado do gerador de story |
| `THEME_RATE_LIMIT_WINDOW_SECONDS` | `3600` | a janela desse limite |
| `DAILY_THEME_QUOTA` | `5` | gerações de temas por dia, somando todos os visitantes (cada uma faz até 12 chamadas pequenas ao Haiku; pior caso ~US$0,035/dia) |

**Banco (F1).** `DATABASE_URL` (Neon) já está no painel desde a F1-S1. As migrações em `apps/api/migrations/` rodam sozinhas no startup e não apagam nada. Sem `DATABASE_URL`, a API sobe igual e só as rotas `/api/workspaces` respondem 503. O `/health` mostra o estado sem consultar o banco: `"database": "ready"` (migrações aplicadas), `"pending"` (ainda não; a próxima requisição ao banco tenta de novo) ou `"not_configured"`. O upload de documentos (`POST /api/workspaces/{id}/documents`) usa também `VOYAGE_API_KEY`, no painel desde a F1-S1; sem ela, só essa rota responde 503.

Com a chave do visitante (cabeçalho `X-User-Api-Key`), a geração não conta na cota do dia nem no limite por IP do demo. Nenhuma variável nova é obrigatória: os padrões valem sem tocar no painel.

**Migração do nome `ANTHROPIC_MODEL` → `DEMO_MODEL`.** O `render.yaml` nunca definiu `ANTHROPIC_MODEL`, então o normal é não precisar fazer nada. Para conferir:

1. Entre em <https://dashboard.render.com> e clique no serviço **po-copilot-api**.
2. No menu da esquerda, clique em **Environment**.
3. Procure na lista uma linha com a chave `ANTHROPIC_MODEL`.
   - **Não existe:** pronto, nada a fazer. O código usa o padrão.
   - **Existe:** anote o valor. Clique em **Edit**, troque o nome da chave para `DEMO_MODEL` mantendo o valor e clique em **Save Changes**. O Render reinicia o serviço sozinho.
4. `DAILY_GENERATION_QUOTA` com `20` agora é igual ao padrão: pode ficar ou sair. Se `DEMO_MODEL` ou `ANTHROPIC_MODEL` existir com `claude-sonnet-5`, apague a linha para valer o Haiku do ADR-010.

Enquanto `DEMO_MODEL` não existir, o código ainda lê `ANTHROPIC_MODEL`: um painel com o nome antigo não quebra o deploy.

Confirme:

```bash
curl https://<sua-api>.onrender.com/health
# {"status":"ok","version":"0.1.0","environment":"production","database":"ready"}
```

Se `environment` vier `development`, as variáveis não chegaram ao processo.

**O plano gratuito dorme** depois de 15 minutos sem tráfego e leva cerca de um minuto para acordar. O primeiro `curl` depois disso demora; é esperado.

## 2. Vercel — frontend

No projeto da Vercel (Root Directory `apps/web`), adicione:

| Variável | Valor |
|---|---|
| `NEXT_PUBLIC_API_URL` | `https://<sua-api>.onrender.com`, **sem barra no fim** |

E faça um redeploy. O prefixo `NEXT_PUBLIC_` embute o valor no bundle **durante o build**: sem um build novo, nada muda.

Com a variável no build:

- o selo do User Story Generator na landing passa a **Live**, com a bolinha verde;
- o rodapé mostra o status da API. Esse ping também **acorda o servidor** enquanto o visitante lê a página.

Os domínios de preview da Vercel (`po-copilot-<hash>.vercel.app`) não estão em `CORS_ORIGINS`. Nos previews, o status vai mostrar *API unreachable*. É esperado.

## 3. Anthropic Console — o teto físico

O saldo pré-pago só é teto se **a recarga automática estiver desligada**. Confira em Billing antes de abrir o link ao público.

## Verificação final

- [ ] `curl https://<api>/health` devolve 200 com `"environment":"production"`
- [ ] A landing mostra o selo **Live** e, no rodapé, **API online**
- [ ] O console do browser não tem erro de CORS
- [ ] `/user-story` gera uma story em produção
- [ ] Nenhuma chave commitada: `ANTHROPIC_API_KEY` só existe no painel do Render
- [ ] Recarga automática desligada no Anthropic Console
