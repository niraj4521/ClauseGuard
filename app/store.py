import sqlite3
import threading
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ReviewStore:
    """Tiny status table. Graph state lives in the LangGraph checkpointer, not here."""

    def __init__(self, path: str):
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.execute(
                """CREATE TABLE IF NOT EXISTS reviews (
                    id TEXT PRIMARY KEY, filename TEXT, status TEXT NOT NULL,
                    error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"""
            )
            self._conn.commit()

    def create(self, review_id: str, filename: str | None) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO reviews VALUES (?, ?, 'running', NULL, ?, ?)",
                (review_id, filename, _now(), _now()),
            )
            self._conn.commit()

    def set_status(self, review_id: str, status: str, error: str | None = None) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE reviews SET status=?, error=?, updated_at=? WHERE id=?",
                (status, error, _now(), review_id),
            )
            self._conn.commit()

    def transition(self, review_id: str, expected: str, new: str) -> bool:
        """Atomic compare-and-set. False if the review was not in the expected status."""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE reviews SET status=?, updated_at=? WHERE id=? AND status=?",
                (new, _now(), review_id, expected),
            )
            self._conn.commit()
            return cur.rowcount == 1

    def get(self, review_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM reviews WHERE id=?", (review_id,)).fetchone()
        return dict(row) if row else None

    def try_create(self, review_id: str, filename: str | None, max_active: int) -> bool:
        """Atomically enforce the concurrent-review cap. False if the server is busy."""
        with self._lock:
            active = self._conn.execute(
                "SELECT COUNT(*) FROM reviews WHERE status='running'"
            ).fetchone()[0]
            if active >= max_active:
                return False
            self._conn.execute(
                "INSERT INTO reviews VALUES (?, ?, 'running', NULL, ?, ?)",
                (review_id, filename, _now(), _now()),
            )
            self._conn.commit()
            return True

    def fail_stale_running(self) -> int:
        """Startup recovery: reviews still 'running' belong to a process that died."""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE reviews SET status='failed', error=?, updated_at=? WHERE status='running'",
                ("Server restarted while this review was running.", _now()),
            )
            self._conn.commit()
            return cur.rowcount

    def ping(self) -> None:
        with self._lock:
            self._conn.execute("SELECT 1").fetchone()