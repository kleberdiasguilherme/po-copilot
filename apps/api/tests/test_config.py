"""Testes da leitura de configuracao."""

from pathlib import Path

from app.config import Settings


def test_cors_origins_splits_on_commas() -> None:
    settings = Settings(cors_origins="https://po-copilot.vercel.app,http://localhost:3000")

    assert settings.cors_origin_list == [
        "https://po-copilot.vercel.app",
        "http://localhost:3000",
    ]


def test_cors_origins_tolerates_spaces_and_trailing_commas() -> None:
    """O painel do Render convida a digitar com espacos depois da virgula."""
    settings = Settings(cors_origins="https://a.vercel.app, http://localhost:3000, ")

    assert settings.cors_origin_list == [
        "https://a.vercel.app",
        "http://localhost:3000",
    ]


def test_cors_origins_defaults_to_localhost() -> None:
    assert Settings().cors_origin_list == ["http://localhost:3000"]


API_DIR = Path(__file__).resolve().parents[1]


def test_env_file_points_to_the_api_folder() -> None:
    """O .env e o de apps/api, em caminho absoluto, nao o da pasta atual."""
    env_file = Settings.model_config["env_file"]

    assert Path(env_file).is_absolute()
    assert Path(env_file) == API_DIR / ".env"


def test_env_file_ignores_the_working_directory(tmp_path, monkeypatch) -> None:
    """Rodando de outra pasta (a raiz do repo, por exemplo), o .env dela nao vale."""
    (tmp_path / ".env").write_text("ANTHROPIC_MODEL=from-working-directory\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)

    assert Settings().demo_model != "from-working-directory"


def test_demo_model_reads_demo_model_variable(monkeypatch) -> None:
    monkeypatch.setenv("DEMO_MODEL", "model-from-demo-variable")
    monkeypatch.setenv("ANTHROPIC_MODEL", "model-from-old-variable")

    assert Settings().demo_model == "model-from-demo-variable"


def test_demo_model_falls_back_to_the_old_variable_name(monkeypatch) -> None:
    """Um painel do Render que ainda tem ANTHROPIC_MODEL nao quebra no deploy."""
    monkeypatch.delenv("DEMO_MODEL", raising=False)
    monkeypatch.setenv("ANTHROPIC_MODEL", "model-from-old-variable")

    assert Settings().demo_model == "model-from-old-variable"


def test_byok_models_split_on_commas() -> None:
    settings = Settings(byok_allowed_models="claude-haiku-5-5, claude-sonnet-5,")

    assert settings.byok_allowed_model_list == ["claude-haiku-5-5", "claude-sonnet-5"]


def test_byok_default_model_is_allowed() -> None:
    settings = Settings()

    assert settings.byok_default_model in settings.byok_allowed_model_list
