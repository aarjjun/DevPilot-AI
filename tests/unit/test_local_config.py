from devpilot.config.local_config import SUPPORTED_PROVIDERS, LocalConfigStore


def test_local_config_stores_provider_model_and_encrypted_key(tmp_path) -> None:
    store = LocalConfigStore(root=tmp_path)

    config = store.set_provider("openai")
    store.set_model("gpt-test")
    store.save_api_key("secret-value")

    assert config.provider == "openai"
    assert store.read_config().model == "gpt-test"
    assert store.read_api_key() == "secret-value"
    assert b"secret-value" not in store.credentials_path.read_bytes()


def test_local_config_stores_provider_specific_api_keys(tmp_path) -> None:
    store = LocalConfigStore(root=tmp_path)

    store.save_api_key("gemini-key", provider="gemini")
    store.save_api_key("openrouter-key", provider="openrouter")

    assert store.read_api_key(provider="gemini") == "gemini-key"
    assert store.read_api_key(provider="openrouter") == "openrouter-key"
    assert store.read_api_key(provider="openai") is None


def test_local_config_remembers_model_per_provider(tmp_path) -> None:
    store = LocalConfigStore(root=tmp_path)

    store.set_provider("gemini")
    store.set_model("gemini-custom")
    store.set_provider("openrouter")
    store.set_model("openai/gpt-custom")
    gemini_config = store.set_provider("gemini")

    assert gemini_config.model == "gemini-custom"
    assert store.read_config().provider_models == {
        "gemini": "gemini-custom",
        "openrouter": "openai/gpt-custom",
    }


def test_local_config_can_clear_credentials_and_list_providers(tmp_path) -> None:
    store = LocalConfigStore(root=tmp_path)
    store.save_api_key("secret-value")

    store.clear_api_key()

    assert store.read_api_key() is None
    assert {"gemini", "openai", "openrouter"} <= set(SUPPORTED_PROVIDERS)


def test_local_config_store_creates_release_runtime_layout(tmp_path) -> None:
    store = LocalConfigStore(root=tmp_path / ".devpilot")

    store.ensure()

    assert store.config_path == tmp_path / ".devpilot" / "config.json"
    assert store.credentials_path == tmp_path / ".devpilot" / "credentials.enc"
    assert store.workspace_path.is_dir()
    assert store.logs_path.is_dir()
    assert store.history_path.is_dir()
    assert store.database_path.is_dir()
    assert store.cache_path.is_dir()
    assert store.indexes_path.is_dir()
