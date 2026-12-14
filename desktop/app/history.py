from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from app.config import default_data_dir


@dataclass
class HistoryEntry:
    id: int
    text: str
    provider: str
    profile: str
    created_at: str


class HistoryStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or (default_data_dir() / "history.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT NOT NULL,
                provider TEXT NOT NULL,
                profile TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        self._conn.commit()

    def add(self, text: str, provider: str = "local", profile: str = "chat") -> int:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        cur = self._conn.execute(
            "INSERT INTO history (text, provider, profile, created_at) VALUES (?, ?, ?, ?)",
            (text, provider, profile, now),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def list_recent(self, limit: int = 100) -> list[HistoryEntry]:
        cur = self._conn.execute(
            "SELECT id, text, provider, profile, created_at FROM history ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [
            HistoryEntry(id=row[0], text=row[1], provider=row[2], profile=row[3], created_at=row[4])
            for row in cur.fetchall()
        ]

    def delete(self, entry_id: int) -> None:
        self._conn.execute("DELETE FROM history WHERE id = ?", (entry_id,))
        self._conn.commit()

    def clear(self) -> None:
        self._conn.execute("DELETE FROM history")
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()
