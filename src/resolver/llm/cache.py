"""Disk cache for LLM responses (SQLite, stdlib only).

The key covers everything that changes the answer: model, prompt version, system prompt,
user content and output schema. Re-running an evaluation costs nothing; changing the
prompt (bump its version) re-queries only what changed.

Each entry also keeps what the original call cost and how long the API took, so a cached
re-run can still report the pipeline's true cost and latency per line.
"""

import hashlib
import json
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path


def cache_key(*parts: str) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


@dataclass(frozen=True)
class CachedResponse:
    value: str
    cost_usd: float
    latency_s: float


class ResponseCache:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Usable from any thread (the HTTP service answers on a thread pool); the lock keeps
        # one statement at a time on the shared connection.
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._db:
            # Take the write lock before looking at the columns: workers may open a new cache at
            # the same moment, and two of them would add the same column.
            self._db.execute("BEGIN IMMEDIATE")
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS responses (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            columns = {row[1] for row in self._db.execute("PRAGMA table_info(responses)")}
            for column in ("cost_usd", "latency_s"):  # migrate caches made before these existed
                if column not in columns:
                    self._db.execute(f"ALTER TABLE responses ADD COLUMN {column} REAL DEFAULT 0")

    def get(self, key: str) -> CachedResponse | None:
        with self._lock:
            row = self._db.execute(
                "SELECT value, cost_usd, latency_s FROM responses WHERE key = ?", (key,)
            ).fetchone()
        if row is None:
            return None
        return CachedResponse(str(row[0]), float(row[1] or 0.0), float(row[2] or 0.0))

    def put(self, key: str, value: str, cost_usd: float = 0.0, latency_s: float = 0.0) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO responses (key, value, cost_usd, latency_s) "
                "VALUES (?, ?, ?, ?)",
                (key, value, cost_usd, latency_s),
            )

    def __len__(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM responses").fetchone()[0])
