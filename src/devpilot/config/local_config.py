import base64
import ctypes
import json
import os
from ctypes import wintypes
from dataclasses import dataclass
from getpass import getpass
from pathlib import Path

SUPPORTED_PROVIDERS = {
    "gemini": "gemini-2.5-flash",
    "openai": "gpt-4.1-mini",
    "openrouter": "openai/gpt-4.1-mini",
}

RECOMMENDED_MODELS = {
    "gemini": [
        "gemini-2.5-flash",
        "gemini-2.5-pro",
        "gemini-1.5-flash",
    ],
    "openai": [
        "gpt-4.1-mini",
        "gpt-4.1",
        "gpt-4o-mini",
    ],
    "openrouter": [
        "openai/gpt-4.1-mini",
        "google/gemini-2.5-flash",
        "anthropic/claude-3.5-sonnet",
    ],
}


@dataclass(frozen=True)
class DevPilotConfig:
    provider: str = "gemini"
    model: str = "gemini-2.5-flash"
    provider_models: dict[str, str] | None = None
    splash_enabled: bool = True
    first_run_complete: bool = False


class LocalConfigStore:
    """User-level DevPilot configuration under ~/.devpilot."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or Path.home() / ".devpilot"
        self.config_path = self.root / "config.json"
        self.credentials_path = self.root / "credentials.enc"
        self.logs_path = self.root / "logs"
        self.workspace_path = self.root / "workspace"
        self.history_path = self.root / "history"
        self.database_path = self.root / "database"
        self.cache_path = self.root / "cache"
        self.indexes_path = self.root / "indexes"

    def ensure(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.logs_path.mkdir(parents=True, exist_ok=True)
        self.workspace_path.mkdir(parents=True, exist_ok=True)
        self.history_path.mkdir(parents=True, exist_ok=True)
        self.database_path.mkdir(parents=True, exist_ok=True)
        self.cache_path.mkdir(parents=True, exist_ok=True)
        self.indexes_path.mkdir(parents=True, exist_ok=True)

    def read_config(self) -> DevPilotConfig:
        if not self.config_path.exists():
            return DevPilotConfig()
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return DevPilotConfig()
        provider = str(data.get("provider") or "gemini")
        raw_provider_models = data.get("provider_models", {})
        provider_models = (
            {
                str(item_provider): str(item_model)
                for item_provider, item_model in raw_provider_models.items()
                if item_provider in SUPPORTED_PROVIDERS and isinstance(item_model, str)
            }
            if isinstance(raw_provider_models, dict)
            else {}
        )
        legacy_model = str(data.get("model") or "")
        if legacy_model and provider not in provider_models:
            provider_models[provider] = legacy_model
        model = provider_models.get(provider) or SUPPORTED_PROVIDERS.get(
            provider,
            "gemini-2.5-flash",
        )
        return DevPilotConfig(
            provider=provider,
            model=model,
            provider_models=provider_models,
            splash_enabled=bool(data.get("splash_enabled", True)),
            first_run_complete=bool(data.get("first_run_complete", False)),
        )

    def write_config(self, config: DevPilotConfig) -> None:
        self.ensure()
        temp_path = self.config_path.with_suffix(".json.tmp")
        temp_path.write_text(
            json.dumps(
                {
                    "provider": config.provider,
                    "model": config.model,
                    "provider_models": config.provider_models or {config.provider: config.model},
                    "splash_enabled": config.splash_enabled,
                    "first_run_complete": config.first_run_complete,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        temp_path.replace(self.config_path)

    def set_provider(self, provider: str) -> DevPilotConfig:
        provider = provider.lower()
        if provider not in SUPPORTED_PROVIDERS:
            raise ValueError(f"Unsupported provider: {provider}")
        current = self.read_config()
        provider_models = dict(current.provider_models or {})
        model = provider_models.get(provider) or SUPPORTED_PROVIDERS[provider]
        provider_models[provider] = model
        config = DevPilotConfig(
            provider=provider,
            model=model,
            provider_models=provider_models,
            splash_enabled=current.splash_enabled,
            first_run_complete=current.first_run_complete,
        )
        self.write_config(config)
        return config

    def set_model(self, model: str) -> DevPilotConfig:
        current = self.read_config()
        provider_models = dict(current.provider_models or {})
        provider_models[current.provider] = model
        config = DevPilotConfig(
            provider=current.provider,
            model=model,
            provider_models=provider_models,
            splash_enabled=current.splash_enabled,
            first_run_complete=current.first_run_complete,
        )
        self.write_config(config)
        return config

    def set_splash(self, enabled: bool) -> DevPilotConfig:
        current = self.read_config()
        config = DevPilotConfig(
            provider=current.provider,
            model=current.model,
            provider_models=current.provider_models,
            splash_enabled=enabled,
            first_run_complete=current.first_run_complete,
        )
        self.write_config(config)
        return config

    def mark_first_run_complete(self) -> DevPilotConfig:
        current = self.read_config()
        config = DevPilotConfig(
            provider=current.provider,
            model=current.model,
            provider_models=current.provider_models,
            splash_enabled=current.splash_enabled,
            first_run_complete=True,
        )
        self.write_config(config)
        return config

    def save_api_key(self, api_key: str, *, provider: str | None = None) -> None:
        self.ensure()
        selected_provider = provider or self.read_config().provider
        credentials = self.read_credentials()
        credentials[selected_provider] = api_key
        self.credentials_path.write_bytes(_protect(json.dumps(credentials).encode("utf-8")))

    def read_api_key(self, *, provider: str | None = None) -> str | None:
        selected_provider = provider or self.read_config().provider
        credentials = self.read_credentials()
        return credentials.get(selected_provider)

    def read_credentials(self) -> dict[str, str]:
        if not self.credentials_path.exists():
            return {}
        plaintext = _unprotect(self.credentials_path.read_bytes()).decode("utf-8")
        try:
            data = json.loads(plaintext)
        except json.JSONDecodeError:
            return {"gemini": plaintext} if plaintext else {}
        if not isinstance(data, dict):
            return {}
        return {
            str(provider): str(api_key)
            for provider, api_key in data.items()
            if isinstance(api_key, str) and api_key
        }

    def clear_api_key(self) -> None:
        self.credentials_path.unlink(missing_ok=True)

    def clear(self) -> None:
        self.config_path.unlink(missing_ok=True)
        self.credentials_path.unlink(missing_ok=True)


def prompt_for_api_key() -> str:
    key = getpass("Enter API key: ").strip()
    if not key:
        raise ValueError("API key cannot be empty.")
    return key


def _protect(data: bytes) -> bytes:
    if os.name == "nt":
        return b"dpapi:" + _dpapi_protect(data)
    return b"plain:" + base64.b64encode(data)


def _unprotect(data: bytes) -> bytes:
    if data.startswith(b"dpapi:"):
        return _dpapi_unprotect(data.removeprefix(b"dpapi:"))
    if data.startswith(b"plain:"):
        return base64.b64decode(data.removeprefix(b"plain:"))
    return data


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_protect(data: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, _buffer = _blob_from_bytes(data)
    out_blob = _DataBlob()
    if not crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    ):
        raise OSError("Windows DPAPI encryption failed.")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, _buffer = _blob_from_bytes(data)
    out_blob = _DataBlob()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    ):
        raise OSError("Windows DPAPI decryption failed.")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _blob_from_bytes(data: bytes) -> tuple[_DataBlob, ctypes.Array[ctypes.c_char]]:
    buffer = ctypes.create_string_buffer(data, len(data))
    return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer
