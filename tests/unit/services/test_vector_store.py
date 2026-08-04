import sys
from pathlib import Path
from types import SimpleNamespace

from devpilot.services.vector_store import ChromaVectorStore


def test_chroma_vector_store_recovers_from_invalid_tenant_metadata(
    monkeypatch,
    tmp_path: Path,
) -> None:
    persist_path = tmp_path / "chroma"
    persist_path.mkdir()
    (persist_path / "chroma.sqlite3").write_text("stale metadata", encoding="utf-8")

    calls: list[str] = []

    def persistent_client(*, path: str):
        calls.append(path)
        if len(calls) == 1:
            raise ValueError("Could not connect to tenant default_tenant. Are you sure it exists?")
        return SimpleNamespace(path=path)

    fake_chromadb = SimpleNamespace(
        PersistentClient=persistent_client,
        api=SimpleNamespace(
            client=SimpleNamespace(
                SharedSystemClient=SimpleNamespace(clear_system_cache=lambda: None)
            )
        ),
    )
    monkeypatch.setitem(sys.modules, "chromadb", fake_chromadb)

    store = ChromaVectorStore(persist_path=persist_path)

    assert store._client.path == str(persist_path)
    assert len(calls) == 2
    assert persist_path.exists()
    backups = list(tmp_path.glob("chroma.corrupt-*"))
    assert len(backups) == 1
    assert (backups[0] / "chroma.sqlite3").read_text(encoding="utf-8") == "stale metadata"
