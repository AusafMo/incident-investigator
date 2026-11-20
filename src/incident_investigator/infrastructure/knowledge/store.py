"""The knowledge store: a document store in the MongoDB idiom, stubbed with local JSON files.

`KnowledgeStore` is the contract (collections, insert/find/update with Mongo-style filters and `$set`
updates, plus keyword search standing in for a `$text` index). `JsonStore` keeps one JSON file per
collection and is safe across processes (file locks). A Mongo implementation on the official async
`pymongo` client, a light Postgres table, or a hosted memory service can replace it without touching agents.
"""

import asyncio
import fcntl
import json
import math
import re
import uuid
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Protocol


class ReadOnlyStoreError(RuntimeError):
    """A write was attempted on a read-only store (evaluation runs use one, so runs cannot leak answers)."""


class KnowledgeStore(Protocol):
    async def insert_one(self, collection: str, doc: dict[str, Any]) -> str: ...
    async def find(self, collection: str, filter: dict[str, Any] | None = None, *, limit: int = 50) -> list[dict]: ...
    async def find_one(self, collection: str, filter: dict[str, Any]) -> dict | None: ...
    async def update_one(self, collection: str, filter: dict[str, Any], update: dict[str, Any], *,
                         upsert: bool = False) -> int: ...
    async def search(self, collection: str, text: str, *, fields: list[str], filter: dict[str, Any] | None = None,
                     limit: int = 5) -> list[dict]: ...


def _get(doc: dict, dotted: str) -> Any:
    value: Any = doc
    for part in dotted.split("."):
        value = value.get(part) if isinstance(value, dict) else None
    return value


def matches(doc: dict, filter: dict[str, Any] | None) -> bool:
    """Equality on (dotted) keys, list membership, and $in / $gte / $lte / $ne / $exists operators."""
    for key, cond in (filter or {}).items():
        value = _get(doc, key)
        if isinstance(cond, dict) and any(k.startswith("$") for k in cond):
            for op, arg in cond.items():
                ok = {"$in": lambda: value in arg or (isinstance(value, list) and bool(set(value) & set(arg))),
                      "$gte": lambda: value is not None and value >= arg,
                      "$lte": lambda: value is not None and value <= arg,
                      "$ne": lambda: value != arg,
                      "$exists": lambda: (value is not None) == arg}.get(op)
                if ok is None:
                    raise ValueError(f"unsupported operator {op}")
                if not ok():
                    return False
        elif isinstance(value, list) and not isinstance(cond, list):
            if cond not in value:
                return False
        elif value != cond:
            return False
    return True


_TOKEN = re.compile(r"[a-z0-9_.-]{3,}")


def tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


class JsonStore:
    def __init__(self, root: Path, *, read_only: bool = False) -> None:
        self.root = root
        self.read_only = read_only
        self.root.mkdir(parents=True, exist_ok=True)
        self._locks: dict[str, asyncio.Lock] = {}

    def _path(self, collection: str) -> Path:
        if not re.fullmatch(r"[a-z_]+", collection):
            raise ValueError(f"invalid collection name {collection!r}")
        return self.root / f"{collection}.json"

    @contextmanager
    def _file_lock(self, collection: str) -> Iterator[None]:
        with (self.root / f".{collection}.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def _read(self, collection: str) -> list[dict]:
        path = self._path(collection)
        return json.loads(path.read_text()) if path.exists() else []

    def _write(self, collection: str, docs: list[dict]) -> None:
        if self.read_only:
            raise ReadOnlyStoreError(f"store is read-only; refused write to {collection}")
        tmp = self._path(collection).with_suffix(".tmp")
        tmp.write_text(json.dumps(docs, indent=1, default=str))
        tmp.replace(self._path(collection))

    def _lock(self, collection: str) -> asyncio.Lock:
        return self._locks.setdefault(collection, asyncio.Lock())

    async def insert_one(self, collection: str, doc: dict[str, Any]) -> str:
        async with self._lock(collection):
            with self._file_lock(collection):
                docs = self._read(collection)
                doc = {"_id": doc.get("_id") or uuid.uuid4().hex, **doc}
                if any(d["_id"] == doc["_id"] for d in docs):
                    raise ValueError(f"duplicate _id {doc['_id']} in {collection}")
                docs.append(doc)
                self._write(collection, docs)
                return doc["_id"]

    async def find(self, collection: str, filter: dict[str, Any] | None = None, *, limit: int = 50) -> list[dict]:
        return [d for d in self._read(collection) if matches(d, filter)][:limit]

    async def find_one(self, collection: str, filter: dict[str, Any]) -> dict | None:
        found = await self.find(collection, filter, limit=1)
        return found[0] if found else None

    async def update_one(self, collection: str, filter: dict[str, Any], update: dict[str, Any], *,
                         upsert: bool = False) -> int:
        unknown = set(update) - {"$set", "$push"}
        if unknown:
            raise ValueError(f"unsupported update operators {unknown}")
        async with self._lock(collection):
            with self._file_lock(collection):
                docs = self._read(collection)
                for d in docs:
                    if matches(d, filter):
                        d.update(update.get("$set", {}))
                        for key, item in update.get("$push", {}).items():
                            d.setdefault(key, []).append(item)
                        self._write(collection, docs)
                        return 1
                if not upsert:
                    return 0
                new = {k: v for k, v in filter.items() if not isinstance(v, dict)}
                new.update(update.get("$set", {}))
                new = {"_id": new.get("_id") or uuid.uuid4().hex, **new}
                docs.append(new)
                self._write(collection, docs)
                return 1

    async def search(self, collection: str, text: str, *, fields: list[str], filter: dict[str, Any] | None = None,
                     limit: int = 5) -> list[dict]:
        """Keyword relevance (TF-IDF over the given fields), the stub's stand-in for a `$text` index."""
        docs = [d for d in self._read(collection) if matches(d, filter)]
        if not docs:
            return []
        bags = [Counter(tokens(" ".join(str(_get(d, f) or "") for f in fields))) for d in docs]
        df = Counter(t for bag in bags for t in bag)
        query = set(tokens(text))
        scored = []
        for doc, bag in zip(docs, bags):
            score = sum(bag[t] * math.log(1 + len(docs) / df[t]) for t in query if t in bag)
            if score > 0:
                scored.append((score, doc))
        scored.sort(key=lambda p: (-p[0], str(p[1].get("_id"))))
        return [{**d, "_score": round(s, 3)} for s, d in scored[:limit]]
