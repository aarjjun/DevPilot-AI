from pathlib import Path

from devpilot.config.local_config import LocalConfigStore
from devpilot.config.settings import Settings


def test_settings_loads_active_local_provider_and_provider_key(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    store = LocalConfigStore()
    store.set_provider("openrouter")
    store.save_api_key("openrouter-key", provider="openrouter")
    store.save_api_key("gemini-key", provider="gemini")

    settings = Settings(environment="development")

    assert settings.llm_provider == "openrouter"
    assert settings.llm_model == "openai/gpt-4.1-mini"
    assert settings.llm_api_key == "openrouter-key"
