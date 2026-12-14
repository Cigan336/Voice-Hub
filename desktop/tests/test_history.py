from pathlib import Path

from app.history import HistoryStore


def test_history_add_list_delete_clear(tmp_path: Path):
    store = HistoryStore(tmp_path / "history.db")
    id1 = store.add("первая запись", provider="local", profile="chat")
    id2 = store.add("вторая запись", provider="groq", profile="raw")

    items = store.list_recent(limit=10)
    assert len(items) == 2
    assert items[0].id == id2
    assert items[0].text == "вторая запись"
    assert items[0].provider == "groq"
    assert items[1].id == id1

    store.delete(id1)
    assert len(store.list_recent()) == 1

    store.clear()
    assert store.list_recent() == []
    store.close()
