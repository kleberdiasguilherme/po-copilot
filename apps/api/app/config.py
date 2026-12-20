"""Configuracao da API, lida do ambiente ou do .env local."""

from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_CORS_ORIGINS = "http://localhost:3000"

# O .env de apps/api, achado a partir deste arquivo e nao da pasta atual: assim a
# chave carrega tanto rodando de apps/api quanto da raiz do repo. Se o arquivo
# nao existe (CI, Render), valem so as variaveis de ambiente.
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class Settings(BaseSettings):
    """Variaveis de ambiente da API.

    O .env fica fora do git — veja .env.example para os campos esperados.
    """

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    anthropic_api_key: str = ""

    # Modelo por modo (US-044). Trocar de modelo e decisao registrada, nao
    # detalhe de implementacao: mude aqui, junto com o relatorio de eval.
    #
    # demo_model: o do demo gratis, pago pelo credito do projeto. Escolhido pela
    # mini-eval: Sonnet 5 na de 16/12 (docs/evals/2026-12-haiku55-vs-sonnet5.md);
    # Haiku 5.5 na de 17/12, com o raciocinio desligado (ADR-010,
    # docs/evals/2026-12-thinking-disabled.md). Antes se chamava
    # anthropic_model: a variavel antiga ANTHROPIC_MODEL ainda vale quando
    # DEMO_MODEL nao existe, para um painel com o nome antigo nao quebrar.
    demo_model: str = Field(
        default="claude-haiku-5-5",
        validation_alias=AliasChoices("DEMO_MODEL", "ANTHROPIC_MODEL", "demo_model"),
    )

    # "Traga sua IA" (F0B, sessao 2): os modelos que o visitante pode escolher
    # com a propria chave, separados por virgula, e o padrao quando nao escolhe.
    byok_allowed_models: str = "claude-haiku-5-5,claude-sonnet-5"
    byok_default_model: str = "claude-haiku-5-5"

    # Geracoes por IP com a chave do visitante. Nao protege dinheiro (o credito
    # e dele), protege o servidor gratuito (0,1 CPU): por isso generoso, e
    # separado do limite do demo. Nao ha cota diaria nesse modo.
    byok_rate_limit_requests: int = 30
    byok_rate_limit_window_seconds: int = 3600

    # Raciocinio do modelo nas geracoes (ADR-010). O raciocinio adaptativo conta
    # no mesmo max_tokens da resposta e cortava a story (mini-eval de 16/12).
    # "disabled" e o padrao decidido pelo Kleber em 17/12. Os tipos sao os que o
    # models.retrieve diz que o Sonnet 5 e o Haiku 5.5 aceitam: `enabled`
    # (orcamento fixo) nao e aceito por nenhum dos dois.
    generation_thinking: Literal["disabled", "adaptive"] = "disabled"

    environment: str = "development"

    # Postgres com pgvector (Neon em producao; ADR-001). Vazio: a API sobe sem
    # banco, o gerador de story funciona e as rotas de workspace respondem 503.
    database_url: str = ""

    # Workspaces anonimos (ADR-011). O teto global protege o armazenamento do
    # Neon gratuito: 10 documentos de 100 KB mais os vetores dao ~2,6 MB por
    # workspace no pior caso; 200 cheios dariam ~520 MB, metade do 1 GB do plano.
    max_workspaces: int = 200
    # Criacoes por IP: sem isto, um script esgota o teto global num minuto.
    workspace_create_rate_limit_requests: int = 10
    workspace_create_rate_limit_window_seconds: int = 3600

    # Embeddings da ingestao (ADR-001, F1-S3). Sem chave, o upload responde 503
    # antes de abrir o banco; o resto da API funciona igual.
    voyage_api_key: str = ""
    voyage_model: str = "voyage-4-lite"
    # Tokens estimados por requisicao a Voyage. O limite sem cartao nao esta
    # documentado: lotes pequenos (~11 trechos) ficam abaixo de um limite por
    # minuto apertado, e um 429 espera e tenta de novo (app/embeddings.py).
    voyage_batch_max_tokens: int = 8000
    # Uploads por IP: cada um gasta tokens da Voyage (gratis ate 200M) e CPU.
    document_upload_rate_limit_requests: int = 30
    document_upload_rate_limit_window_seconds: int = 3600

    # Pergunta com fontes (F1-S4, US-051). Similaridade de cosseno minima do
    # melhor trecho para chamar o modelo; abaixo dela a resposta e "not enough
    # evidence" sem gastar nada. Calibrada na chamada live da F1-S4 (relatorio
    # em docs/evals/2026-12-rag-threshold.md); trocar e decisao com medicao.
    rag_min_similarity: float = 0.35
    # Perguntas por IP: cada uma gasta um embedding (gratis) e abre o banco. As
    # que chamam o modelo tambem contam no limite e na cota do demo.
    ask_rate_limit_requests: int = 60
    ask_rate_limit_window_seconds: int = 3600

    # Geracoes de user story por IP dentro da janela: um visitante nao toma a
    # cota diaria dos outros (veja rate_limit.py). O limite e dividido com as
    # perguntas do RAG que chamam o modelo. Era 3 (ADR-007); subiu para 10 na
    # revisao de 20/12 (ADR-016): com 3, duas perguntas e uma story ja
    # esgotavam a hora de quem avaliava o demo.
    rate_limit_requests: int = 10
    rate_limit_window_seconds: int = 3600

    # Geracoes por dia somando todos os visitantes: o teto de gasto que nenhum
    # numero de IPs ultrapassa. Era 20 (ADR-007); caiu para 10 com o demo no
    # Sonnet 5 (16/12), voltou a 20 com o Haiku 5.5 (ADR-010, 17/12) e subiu
    # para 40 em 20/12 (ADR-016). Com o max_tokens do provider, o pior caso no
    # Haiku e 40 x (3.500 de entrada + 3.000 de saida) ~ US$0,07/dia.
    daily_generation_quota: int = 40

    # Temas de feedback no demo (F3-S3, ADR-012): uma geracao faz ate 12
    # chamadas pequenas ao modelo (~US$0,004 no Haiku; pior caso ~US$0,007),
    # por isso um limite proprio, separado do gerador de story: 2 por IP por
    # hora e 5 por dia somando todos os visitantes (pior caso ~US$0,035/dia).
    # Com a chave do visitante vale o limite do BYOK.
    theme_rate_limit_requests: int = 2
    theme_rate_limit_window_seconds: int = 3600
    daily_theme_quota: int = 5

    # Piloto (F9-S1, US-090): os convites usam o modelo do demo, com cota
    # propria por convite (tabela invites). O teto do piloto inteiro e o plano
    # da F9 (~US$2 para 5 pilotos no Haiku 5.5). A margem para o convite PERTO
    # do teto: maior que a pior requisicao (temas: ~US$0,007; story no Haiku:
    # ~US$0,002), para nenhuma passar do teto. Os padroes de um convite novo
    # ficam no script (scripts/pilot_invites.py).
    pilot_total_cost_cap_usd: float = 2.0
    pilot_cost_margin_usd: float = 0.02

    # Saldo do credito pre-pago da Anthropic, como o Kleber leu no Console, e a
    # data da leitura (F8-S1, US-084). O /metrics desconta o que o demo gastou
    # desde essa data e projeta quantos dias o resto dura. O padrao e US$4,90
    # menos o gasto do robo ate 18/12 (PROGRESSO.md); ao conferir o Console,
    # atualize os dois no painel do Render.
    demo_credit_balance_usd: float = 4.01
    demo_credit_balance_as_of: str = "2026-12-18"

    # Origens liberadas no CORS, separadas por virgula. Em producao recebe a
    # URL da Vercel. E uma string, e nao uma lista, porque o painel do Render
    # so aceita texto — uma lista JSON teria de ser digitada com aspas.
    cors_origins: str = DEFAULT_CORS_ORIGINS

    @property
    def cors_origin_list(self) -> list[str]:
        """As origens do CORS ja separadas e sem espacos em volta."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def byok_allowed_model_list(self) -> list[str]:
        """Os modelos do "Traga sua IA" ja separados e sem espacos em volta."""
        return [m.strip() for m in self.byok_allowed_models.split(",") if m.strip()]


settings = Settings()
