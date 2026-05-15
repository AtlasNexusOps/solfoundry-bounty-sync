"""Tests for SyncState improvements — WAL mode, stats, thread safety."""

from solfoundry_bounty_sync.state import SyncState


def test_state_stats(tmp_path):
    state = SyncState(f"sqlite:///{tmp_path / 'stats.db'}")
    assert state.stats() == {"total_tracked": 0, "with_bounty_id": 0}
    state.mark("repo#1", "abc", "bounty-1")
    state.mark("repo#2", "def", None)
    stats = state.stats()
    assert stats["total_tracked"] == 2
    assert stats["with_bounty_id"] == 1


def test_state_wal_mode(tmp_path):
    state = SyncState(f"sqlite:///{tmp_path / 'wal.db'}")
    with state._connect() as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert mode.lower() == "wal"
