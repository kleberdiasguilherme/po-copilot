"""Configuracao da API, lida do ambiente ou do .env local."""

from pathlib import Path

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

    # Modelo usado em todas as chamadas. Trocar de modelo e decisao registrada
    # (ADR-004), nao detalhe de implementacao: mude aqui, junto com um ADR.
    anthropic_model: str = "claude-sonnet-5"

    environment: str = "development"

    # Geracoes de user story por IP dentro da janela: um visitante nao toma a
    # cota diaria dos outros (veja rate_limit.py).
    rate_limit_requests: int = 3
    rate_limit_window_seconds: int = 3600

    # Geracoes por dia somando todos os visitantes: o teto de gasto que nenhum
    # numero de IPs ultrapassa. Com o max_tokens do provider, o pior caso e
    # ~US$0,66/dia (ADR-007).
    daily_generation_quota: int = 20

    # Origens liberadas no CORS, separadas por virgula. Em producao recebe a
    # URL da Vercel. E uma string, e nao uma lista, porque o painel do Render
    # so aceita texto — uma lista JSON teria de ser digitada com aspas.
    cors_origins: str = DEFAULT_CORS_ORIGINS

    @property
    def cors_origin_list(self) -> list[str]:
        """As origens do CORS ja separadas e sem espacos em volta."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()
