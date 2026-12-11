from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol

from opentelemetry.trace import SpanKind

from app.shared.telemetry import get_tracer


class DocumentStore(Protocol):
    def get(self, collection: str, doc_id: str) -> dict[str, Any] | None: ...
    def put(self, collection: str, doc_id: str, data: dict[str, Any]) -> None: ...
    def delete(self, collection: str, doc_id: str) -> bool: ...
    def list_all(self, collection: str) -> list[dict[str, Any]]: ...


class LocalJsonStore:
    """Zero-config local JSON document store mimicking Firestore collections."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._root.mkdir(parents=True, exist_ok=True)

    def _path(self, collection: str, doc_id: str) -> Path:
        safe_id = doc_id.replace("/", "_")
        col_dir = self._root / collection
        col_dir.mkdir(parents=True, exist_ok=True)
        return col_dir / f"{safe_id}.json"

    def get(self, collection: str, doc_id: str) -> dict[str, Any] | None:
        with get_tracer("app.db").start_as_current_span(
            f"GET {collection}",
            kind=SpanKind.CLIENT,
            attributes={
                "db.system.name": "local_json",
                "db.collection.name": collection,
                "db.operation.name": "GET",
            },
        ):
            path = self._path(collection, doc_id)
            if not path.exists():
                return None
            return json.loads(path.read_text(encoding="utf-8"))

    def put(self, collection: str, doc_id: str, data: dict[str, Any]) -> None:
        with get_tracer("app.db").start_as_current_span(
            f"PUT {collection}",
            kind=SpanKind.CLIENT,
            attributes={
                "db.system.name": "local_json",
                "db.collection.name": collection,
                "db.operation.name": "PUT",
            },
        ):
            path = self._path(collection, doc_id)
            path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2, default=str),
                encoding="utf-8",
            )

    def delete(self, collection: str, doc_id: str) -> bool:
        with get_tracer("app.db").start_as_current_span(
            f"DELETE {collection}",
            kind=SpanKind.CLIENT,
            attributes={
                "db.system.name": "local_json",
                "db.collection.name": collection,
                "db.operation.name": "DELETE",
            },
        ):
            path = self._path(collection, doc_id)
            if not path.exists():
                return False
            path.unlink()
            return True

    def list_all(self, collection: str) -> list[dict[str, Any]]:
        with get_tracer("app.db").start_as_current_span(
            f"LIST {collection}",
            kind=SpanKind.CLIENT,
            attributes={
                "db.system.name": "local_json",
                "db.collection.name": collection,
                "db.operation.name": "LIST",
            },
        ):
            col_dir = self._root / collection
            if not col_dir.exists():
                return []
            docs: list[dict[str, Any]] = []
            for path in sorted(col_dir.glob("*.json")):
                docs.append(json.loads(path.read_text(encoding="utf-8")))
            return docs


_store_instance: DocumentStore | None = None


def get_store() -> DocumentStore:
    global _store_instance
    if _store_instance is None:
        from app.shared.config import get_settings

        settings = get_settings()
        _store_instance = LocalJsonStore(settings.data_dir)
    return _store_instance


def set_store(store: DocumentStore) -> None:
    """Override store instance (primarily for tests or Firestore wiring)."""
    global _store_instance
    _store_instance = store
