use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use rusqlite::{Connection, params};
use serde::{Deserialize, Serialize};

use crate::config::default_data_dir;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct HistoryEntry {
    pub id: i64,
    pub text: String,
    pub provider: String,
    pub profile: String,
    pub created_at: String,
}

fn utc_now_iso() -> String {
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    // Civil date-time from Unix timestamp (Howard Hinnant algorithm)
    let days = secs.div_euclid(86_400);
    let rem = secs.rem_euclid(86_400);
    let hour = rem / 3600;
    let minute = (rem % 3600) / 60;
    let second = rem % 60;

    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = (z - era * 146_097) as u64;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = (yoe as i64) + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = y + if m <= 2 { 1 } else { 0 };

    format!("{year:04}-{m:02}-{d:02}T{hour:02}:{minute:02}:{second:02}+00:00")
}

pub struct HistoryStore {
    pub db_path: PathBuf,
    conn: Connection,
}

impl HistoryStore {
    pub fn open(db_path: Option<&Path>) -> Result<Self, rusqlite::Error> {
        let path = db_path
            .map(PathBuf::from)
            .unwrap_or_else(|| default_data_dir().join("history.db"));
        if let Some(parent) = path.parent() {
            let _ = fs::create_dir_all(parent);
        }
        let conn = Connection::open(&path)?;
        conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT NOT NULL,
                provider TEXT NOT NULL,
                profile TEXT NOT NULL,
                created_at TEXT NOT NULL
            );",
        )?;
        Ok(Self {
            db_path: path,
            conn,
        })
    }

    pub fn add(&self, text: &str, provider: &str, profile: &str) -> Result<i64, rusqlite::Error> {
        let now = utc_now_iso();
        self.conn.execute(
            "INSERT INTO history (text, provider, profile, created_at) VALUES (?1, ?2, ?3, ?4)",
            params![text, provider, profile, now],
        )?;
        Ok(self.conn.last_insert_rowid())
    }

    pub fn list_recent(&self, limit: usize) -> Result<Vec<HistoryEntry>, rusqlite::Error> {
        let mut stmt = self.conn.prepare(
            "SELECT id, text, provider, profile, created_at FROM history ORDER BY id DESC LIMIT ?1",
        )?;
        let rows = stmt.query_map(params![limit as i64], |row| {
            Ok(HistoryEntry {
                id: row.get(0)?,
                text: row.get(1)?,
                provider: row.get(2)?,
                profile: row.get(3)?,
                created_at: row.get(4)?,
            })
        })?;
        rows.collect()
    }

    pub fn search(&self, query: &str, limit: usize) -> Result<Vec<HistoryEntry>, rusqlite::Error> {
        let q = query.trim().to_lowercase();
        if q.is_empty() {
            return self.list_recent(limit);
        }
        let mut stmt = self.conn.prepare(
            "SELECT id, text, provider, profile, created_at FROM history ORDER BY id DESC",
        )?;
        let rows = stmt.query_map([], |row| {
            Ok(HistoryEntry {
                id: row.get(0)?,
                text: row.get(1)?,
                provider: row.get(2)?,
                profile: row.get(3)?,
                created_at: row.get(4)?,
            })
        })?;

        let mut out = Vec::new();
        for item in rows {
            let entry = item?;
            if entry.text.to_lowercase().contains(&q) || entry.provider.to_lowercase().contains(&q)
            {
                out.push(entry);
                if out.len() >= limit {
                    break;
                }
            }
        }
        Ok(out)
    }

    pub fn latest(&self) -> Result<Option<HistoryEntry>, rusqlite::Error> {
        let mut items = self.list_recent(1)?;
        Ok(items.pop())
    }

    pub fn delete(&self, entry_id: i64) -> Result<(), rusqlite::Error> {
        self.conn
            .execute("DELETE FROM history WHERE id = ?1", params![entry_id])?;
        Ok(())
    }

    pub fn clear(&self) -> Result<(), rusqlite::Error> {
        self.conn.execute("DELETE FROM history", [])?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn history_add_list_search_delete_clear() {
        let tmp =
            std::env::temp_dir().join(format!("voicehub_hist_test_{}.db", std::process::id()));
        let _ = fs::remove_file(&tmp);

        let store = HistoryStore::open(Some(&tmp)).unwrap();
        let id1 = store
            .add("первая запись про Docker", "tinyasr", "chat")
            .unwrap();
        let id2 = store
            .add("вторая запись про Rust", "gigaam", "raw")
            .unwrap();

        let recent = store.list_recent(10).unwrap();
        assert_eq!(recent.len(), 2);
        assert_eq!(recent[0].id, id2);
        assert_eq!(recent[0].text, "вторая запись про Rust");
        assert_eq!(recent[1].id, id1);

        let found = store.search("docker", 10).unwrap();
        assert_eq!(found.len(), 1);
        assert_eq!(found[0].id, id1);

        assert_eq!(store.latest().unwrap().unwrap().id, id2);

        store.delete(id1).unwrap();
        assert_eq!(store.list_recent(10).unwrap().len(), 1);

        store.clear().unwrap();
        assert!(store.list_recent(10).unwrap().is_empty());

        drop(store);
        let _ = fs::remove_file(&tmp);
    }

    #[test]
    fn reads_python_v1_schema_database() {
        let tmp = std::env::temp_dir().join(format!("voicehub_hist_v1_{}.db", std::process::id()));
        let _ = fs::remove_file(&tmp);

        {
            let conn = Connection::open(&tmp).unwrap();
            conn.execute_batch(
                "CREATE TABLE history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    text TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    profile TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                INSERT INTO history (text, provider, profile, created_at)
                VALUES ('тест из python', 'gigaam', 'chat', '2026-12-14T12:00:00+00:00');",
            )
            .unwrap();
        }

        let store = HistoryStore::open(Some(&tmp)).unwrap();
        let items = store.list_recent(10).unwrap();
        assert_eq!(items.len(), 1);
        assert_eq!(items[0].text, "тест из python");
        assert_eq!(items[0].provider, "gigaam");
        assert_eq!(items[0].created_at, "2026-12-14T12:00:00+00:00");

        drop(store);
        let _ = fs::remove_file(&tmp);
    }
}
