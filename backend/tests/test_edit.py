import pytest

from app.crypto import encrypt
from app.db import session_scope
from app.models import PendingRemoval, PlaylistHistory, PlaylistSnapshot, User
from app.services import builder, editor
from app.services.jobs import JobControl, manager
from app.services.musictheory import Thresholds
from app.services.users import client_for

from .conftest import ScriptedLLM


@pytest.fixture()
def alice(seeded, fake_nd):
    with session_scope() as db:
        u = User(username="alice", enc_password=encrypt("pw"), is_admin=True)
        db.add(u)
        db.flush()
        uid = u.id
    fake_nd.playlists["P"] = {"name": "Mine", "owner": "alice", "entries": ["1", "3", "5"], "comment": ""}
    return uid


def client(uid):
    with session_scope() as db:
        return client_for(db.get(User, uid))


async def run_edit(uid, monkeypatch, script, **params):
    llm = ScriptedLLM(script)
    monkeypatch.setattr(builder, "BACKEND_FACTORY", lambda st: llm)
    ctl = JobControl(manager.create("edit", {}))
    return await editor.run_edit(ctl, {"user_id": uid, "playlist_id": "P", "discovery": 0.5, **params}), llm


async def test_adds_applied_directly_and_removals_never(alice, fake_nd, monkeypatch):
    script = [
        [("get_playlist_tracks", {"playlist_id": "P"})],
        [("add_songs", {"song_ids": ["7", "2", "1", "FAKE", "6"]})],  # 1 dup, FAKE unknown, 6 unlearned
        [("propose_removals", {"song_ids": ["5", "NOTIN"], "reasons": ["too slow", "x"]})],
        [("finish_edit", {"summary": "Added house."})],
    ]
    res, llm = await run_edit(alice, monkeypatch, script, instruction="more house, remove slow", optimize_flow=False)
    entries = fake_nd.playlists["P"]["entries"]
    assert entries == ["1", "3", "5", "7", "2"]  # added directly, 5 still present
    assert "Added 2 songs, 1 removal awaiting your approval." == res["text"]
    tool_out = [m["content"] for m in llm.seen[-1] if m["role"] == "tool"]
    assert "FAKE: unknown id" in tool_out[1] and "already in the playlist" in tool_out[1] and "not learned" in tool_out[1]
    with session_scope() as db:
        pend = db.query(PendingRemoval).all()
        assert [(p.song_id, p.status) for p in pend] == [("5", "pending")]
        assert db.query(PlaylistSnapshot).count() == 1
        h = db.get(PlaylistHistory, res["history_id"])
        assert h.summary["before"] == ["1", "3", "5"] and h.summary["added"] == ["7", "2"]
    # No removal-capable call was ever made by the LLM path:
    assert not any(ep == "updatePlaylist" and any(k == "songIndexToRemove" for k, _ in p) for ep, p in fake_nd.calls)


async def test_llm_has_no_remove_tool(alice, monkeypatch):
    res, llm = await run_edit(alice, monkeypatch, [[("remove_songs", {"song_ids": ["1"]})], [("finish_edit", {"summary": "x"})]],
                              instruction="remove 1")
    assert "Unknown tool" in [m for m in llm.seen[-1] if m["role"] == "tool"][0]["content"]


async def test_removal_requires_approval_and_maps_by_id(alice, fake_nd, monkeypatch):
    res, _ = await run_edit(alice, monkeypatch, [[("propose_removals", {"song_ids": ["3"], "reasons": ["off vibe"]})],
                                                 [("finish_edit", {"summary": "x"})]], instruction="remove off-vibe")
    with session_scope() as db:
        rid = db.query(PendingRemoval).one().id
    c = client(alice)
    # Without approval -> refuse
    with pytest.raises(editor.EditError):
        await editor.apply_removals(c, alice, "P", [rid])
    assert fake_nd.playlists["P"]["entries"] == ["1", "3", "5"]
    # Playlist changes behind our back (stale index): someone prepends songs and duplicates "3".
    fake_nd.playlists["P"]["entries"] = ["8", "1", "3", "5", "3"]
    approved = editor.set_removal_decisions(alice, [rid], [])
    assert approved == [rid]
    out = await editor.apply_removals(c, alice, "P", approved)
    assert fake_nd.playlists["P"]["entries"] == ["8", "1", "5"]
    assert out["removed"] == ["3"]
    with session_scope() as db:
        assert db.get(PendingRemoval, rid).status == "applied"
    # Approving again does nothing (already applied)
    assert editor.set_removal_decisions(alice, [rid], []) == []


async def test_reject(alice, fake_nd, monkeypatch):
    await run_edit(alice, monkeypatch, [[("propose_removals", {"song_ids": ["3"]})], [("finish_edit", {"summary": "x"})]], instruction="x")
    with session_scope() as db:
        rid = db.query(PendingRemoval).one().id
    assert editor.set_removal_decisions(alice, [], [rid]) == []
    with session_scope() as db:
        assert db.get(PendingRemoval, rid).status == "rejected"
    with pytest.raises(editor.EditError):
        await editor.apply_removals(client(alice), alice, "P", [rid])
    assert fake_nd.playlists["P"]["entries"] == ["1", "3", "5"]


async def test_other_users_cannot_approve(alice, fake_nd, monkeypatch):
    await run_edit(alice, monkeypatch, [[("propose_removals", {"song_ids": ["3"]})], [("finish_edit", {"summary": "x"})]], instruction="x")
    with session_scope() as db:
        rid = db.query(PendingRemoval).one().id
    assert editor.set_removal_decisions(alice + 999, [rid], []) == []


async def test_flow_insertion_and_undo(alice, fake_nd, monkeypatch):
    await run_edit(alice, monkeypatch, [[("add_songs", {"song_ids": ["2"]})], [("finish_edit", {"summary": "x"})]],
                   instruction="more house", optimize_flow=True)
    entries = fake_nd.playlists["P"]["entries"]
    assert sorted(entries) == ["1", "2", "3", "5"]
    assert entries.index("2") in (0, 1)  # 126bpm house goes next to 124bpm house (1), not after the jazz track
    out = await editor.undo_last(client(alice), alice, "P")
    assert fake_nd.playlists["P"]["entries"] == ["1", "3", "5"] == out["after"]
    with pytest.raises(editor.EditError):
        await editor.undo_last(client(alice), alice, "P")


async def test_add_cap(alice, fake_nd, monkeypatch):
    res, _ = await run_edit(alice, monkeypatch, [[("add_songs", {"song_ids": ["2", "7", "8"]})], [("finish_edit", {"summary": "x"})]],
                            instruction="more", add_count=2, optimize_flow=False)
    assert fake_nd.playlists["P"]["entries"] == ["1", "3", "5", "2", "7"]


def test_best_insert_positions(seeded):
    with session_scope() as db:
        out = editor.best_insert_positions(db, ["1", "3", "5"], ["2"], Thresholds())
    assert out.index("2") in (0, 1)
