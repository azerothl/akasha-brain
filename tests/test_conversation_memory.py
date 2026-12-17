from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import sqlite3
import subprocess
import sys

import pytest

from akasha_brain.conversation_memory import COMMAND, LIMIT, ConversationMemory, dispatch
from akasha_brain.conversation_sessions import SessionStore
from akasha_brain.conversation_vault import SessionVault
from akasha_brain.memory_backup import archive_path, backup, restore
from akasha_brain.memory_store import MemoryRefusal
from akasha_brain.project_common import ProjectError
from akasha_brain.telemetry import export_trace
from bench.run_conversation_recall import rank


def test_explicit_admission_scope_bitemporality_restart_and_erasure(tmp_path):
    now = datetime(2026, 11, 27, tzinfo=timezone.utc)
    clock = lambda: now
    store = SessionStore(tmp_path / "sessions.sqlite", clock=clock)
    first, second = store.create(), store.create()
    project = tmp_path / "project"
    project.mkdir()
    store.bind_project(first, project)
    memory = ConversationMemory.from_sessions(store)
    with pytest.raises(MemoryRefusal, match="coffre"):
        memory.record(store, first, "clé API", "ghp_" + "x" * 30)
    assert not memory.path.exists()
    memory.record(store, first, "Éditeur", "VS Code")
    memory.record(store, first, "Tests", "unittest", project=project)
    with pytest.raises(MemoryRefusal, match="Sélectionnez"):
        memory.recall(store, second, project=project)
    assert memory.recall(store, second)[0]["value"] == "VS Code"
    assert store.open(first).global_memory == store.open(second).global_memory
    initial = now
    now += timedelta(hours=1)
    store = SessionStore(store.path, clock=clock)
    memory = ConversationMemory.from_sessions(store)
    store.bind_project(second, project)
    with pytest.raises(MemoryRefusal, match="Corrige"):
        memory.record(store, second, "Tests", "pytest", project=project)
    memory.record(store, second, "Tests", "pytest", project=project, correction=True)
    assert memory.recall(store, first, "pytest", project=project)[0]["value"] == "pytest"
    older = memory.recall(store, second, project=project, valid_at=initial)
    assert older[0]["value"] == "unittest" and older[0]["valid_to"].startswith("2026-11-27T01")
    assert memory.recall(store, second, project=project, recorded_as_of=initial)[0]["valid_to"] is None
    assert memory.forget(store, second, "Tests", project=project)["removed"] == 2
    assert memory.recall(store, first, project=project, valid_at=initial) == []
    with memory.access() as (control, db):
        assert control.execute("SELECT COUNT(*) FROM memory_erasures WHERE verified = 1").fetchone()[0] == 2
        assert "pytest" not in json.dumps([row[0] for row in db.execute("SELECT payload FROM memory_items")])


def test_recall_across_name_and_value_uses_one_visible_revision(tmp_path):
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    store = SessionStore(tmp_path / "sessions.sqlite", clock=lambda: now)
    first, second = store.create(), store.create()
    project = tmp_path / "app"
    project.mkdir()
    store.bind_project(first, project)
    store.bind_project(second, project)
    memory = ConversationMemory.from_sessions(store)
    memory.record(store, first, "Moteur personnel", "FTS5")
    memory.record(store, first, "Documentation", "FTS5", project=project)
    old = memory.record(store, first, "Moteur de recherche", "SQLite", project=project)
    before = now
    now += timedelta(minutes=1)
    current = memory.record(store, first, "Moteur de recherche", "FTS5 hybride", project=project, correction=True)

    store = SessionStore(store.path, clock=lambda: now)
    memory = ConversationMemory.from_sessions(store)

    def ids(query, **dates):
        return [fact["id"] for fact in memory.recall(store, second, query, project=project, **dates)]

    assert ids("moteur  FTS5") == ids("hybride FTS5 MOTEUR") == [current]
    assert ids("Moteur SQLite") == ids("Moteur SQLite FTS5") == []
    assert ids("Moteur FTS5", valid_at=before) == ids("Moteur FTS5", recorded_as_of=before) == []
    assert ids("Moteur SQLite", valid_at=before) == ids("Moteur SQLite", recorded_as_of=before) == [old]
    reply = dispatch(memory, store, second, COMMAND.fullmatch("Rappelle projet Moteur FTS5"), project)
    assert reply.startswith(f"Moteur de recherche · FTS5 hybride\nDéclaration utilisateur · session {first} · ")
    memory.request_erasure(old)
    assert ids("Moteur FTS5") == []
    assert memory.finish_erasures()["removed"] == 2
    assert ids("Moteur SQLite", valid_at=before) == []


def test_split_recall_is_bounded_and_never_displaces_a_literal_match(tmp_path):
    store = SessionStore(tmp_path / "sessions.sqlite")
    session = store.create()
    memory = ConversationMemory.from_sessions(store)
    exact = memory.record(store, session, "Moteur FTS5", "exact")
    mention = memory.record(store, session, "Avis", "Choisir Moteur FTS5")
    split = [memory.record(store, session, f"Moteur {i}", "FTS5 hybride") for i in range(LIMIT + 1)]
    memory.record(store, session, "Moteur ancien", "FTS50")
    memory.record(store, session, "Langage du moteur", "C++")

    def ids(query):
        return [fact["id"] for fact in memory.recall(store, session, query)]

    assert ids("Moteur FTS5") == [exact, mention]
    memory.forget(store, session, "Moteur FTS5")
    assert ids("Moteur FTS5") == [mention]
    memory.forget(store, session, "Avis")
    assert ids("Moteur FTS5") == list(reversed(split))[:LIMIT]
    assert ids("moteur FTS") == ids("moteur FTS5 manquant") == ids("langage C") == []
    assert ids("hybride FTS5") == []  # Both words in the value alone are not a phrase match.


def test_exact_name_precedes_recent_mentions_without_bypassing_history_or_erasure(tmp_path):
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    store = SessionStore(tmp_path / "sessions.sqlite", clock=lambda: now)
    first, second = store.create(), store.create()
    memory = ConversationMemory.from_sessions(store)
    initial = memory.record(store, first, "Éditeur", "premier")
    before = now
    now += timedelta(minutes=1)
    current = memory.record(store, first, "Éditeur", "second", correction=True)
    # Same timestamp: rowid still breaks ties among partial matches.
    mentions = [memory.record(store, second, f"note {i}", "éditeur suggéré") for i in range(LIMIT)]
    recent = list(reversed(mentions))

    def ids(query="", **dates):
        return [fact["id"] for fact in memory.recall(store, second, query, **dates)]

    assert ids() == ids("suggéré") == recent
    assert ids("  ÉDITEUR  ") == [current, *recent[:-1]]
    assert ids("éditeur", valid_at=before) == [initial]
    assert ids("éditeur", recorded_as_of=before) == [initial]
    assert memory.recall(store, second, "éditeur")[0]["source"] == str(first)
    memory.request_erasure(initial)
    assert ids("éditeur") == recent
    assert ids("éditeur", valid_at=before) == []
    assert memory.finish_erasures()["removed"] == 2
    assert ids("éditeur") == recent


@pytest.mark.parametrize(("name", "layout"), [
    ("Échéance", "ascii"), ('Dossier "été" \\ 50 %', "canonical"), ("A_[1]*", "compact"),
])
def test_exact_fallback_keeps_revision_dates_across_json_layouts(tmp_path, name, layout):
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    store = SessionStore(tmp_path / "sessions.sqlite", clock=lambda: now)
    session = store.create()
    memory = ConversationMemory.from_sessions(store)
    initial = memory.record(store, session, name, "avril")
    if layout != "canonical":
        with memory.access() as (_, db):
            text, = db.execute("SELECT payload FROM memory_items WHERE id = ?", (initial,)).fetchone()
            payload = json.loads(text)
            alternate = json.dumps(payload) if layout == "ascii" else json.dumps(payload, separators=(",", ":"))
            assert alternate != text
            db.execute("UPDATE memory_items SET payload = ? WHERE id = ?", (alternate, initial))

    now += timedelta(minutes=1)
    for i in range(LIMIT):
        memory.record(store, session, f"{name} {i}", "mention")
    before = now
    now += timedelta(minutes=1)
    current = memory.record(store, session, name, "mai", correction=True)
    latest = memory.recall(store, session, name)
    prior = memory.recall(store, session, name, valid_at=before)
    earlier = memory.recall(store, session, name, recorded_as_of=before)
    assert len(latest) == len(prior) == len(earlier) == LIMIT
    assert latest[0]["id"] == current
    assert prior[0]["id"] == earlier[0]["id"] == initial
    assert prior[0]["valid_to"] == latest[0]["valid_from"]
    assert earlier[0]["valid_to"] is None
    assert latest[1:] == prior[1:] == earlier[1:]


def test_archive_restores_only_admissible_facts_after_forget(tmp_path):
    sessions = SessionStore(tmp_path / "sessions.sqlite")
    first = sessions.create()
    memory = ConversationMemory.from_sessions(sessions, capture_events=True)
    memory.record(sessions, first, "sujet", "donnée supprimable")
    memory.record(sessions, first, "préférence", "donnée conservée")
    try:
        saved = backup(memory)
    except ProjectError as error:
        if error.error.details.get("reason") == "key_unavailable":
            pytest.skip("Coffre de sauvegarde Windows inaccessible")
        raise
    memory.forget(sessions, first, "sujet")
    with memory.access() as (_, db):
        db.execute("DELETE FROM memory_items")
    assert restore(memory, saved["id"]) == {"status": "restored", "added": 1, "erased_omitted": 1}
    assert [fact["name"] for fact in memory.recall(sessions, first)] == ["préférence"]
    assert b"supprimable" not in archive_path(memory, saved["id"]).read_bytes()
    assert memory.capture_status() == {"events": 0, "last_sequence": 2, "integrity": True}
    memory.record(sessions, first, "next", "record")
    assert memory.capture_status() == {"events": 1, "last_sequence": 3, "integrity": True}


def test_vault_secret_does_not_reach_recall_indexes_or_durable_traces(tmp_path):
    class FixtureKeyStore:
        entries = {}

        def put(self, handle, value):
            self.entries[handle] = bytes(value)

        def get(self, handle):
            return bytearray(self.entries[handle])

        def erase(self, handle):
            self.entries.pop(handle, None)

    witness = b"ghp_AkashaSyntheticSecretForQualification"
    sessions = SessionStore(tmp_path / "sessions.sqlite")
    first = sessions.create()
    memory = ConversationMemory.from_sessions(sessions)
    vault = SessionVault(tmp_path, sessions, keystore=FixtureKeyStore)
    handle = vault.seal(first, bytearray(witness))
    with pytest.raises(MemoryRefusal, match="coffre"):
        memory.record(sessions, first, "clé", witness.decode())
    memory.record(sessions, first, "editeur", "VS Code")
    memory = ConversationMemory.from_sessions(SessionStore(sessions.path))
    embedded = []

    def embed(inputs):
        embedded.extend(inputs)
        return [(1.0,)] * len(inputs)

    facts = memory.recall(sessions, first)
    assert rank(facts, "editeur", embed=embed, graph=True)
    assert all(witness.decode() not in value for value in embedded)
    graph = {"graph_id": "qualification", "graph_version": "1.0.0",
             "goal_id": "123e4567-e89b-12d3-a456-426614174001", "user_intent": witness.decode(),
             "steps": [{"id": "verify", "capability_id": "memory.verify", "version": "1.0.0", "depends_on": []}]}
    exported = export_trace({"graph": graph, "status": "passed", "trace": [
        {"id": "verify", "started_at": "2026-11-27T00:00:00+00:00", "wall_s": 0.1, "status": "passed",
         "result": {"memory": witness.decode(), "digest": sha256(witness).hexdigest()}},
    ]})
    wire = json.dumps(exported).encode()
    assert witness not in wire and sha256(witness).hexdigest().encode() not in wire
    with pytest.raises(MemoryRefusal, match="refusée"):
        with vault.resolve(first, handle, approve=lambda: False):
            pytest.fail("Secret accessible après refus")
    vault.erase(first, handle)
    assert vault.handles(first) == ()
    try:
        saved = backup(memory)
    except ProjectError as error:
        if error.error.details.get("reason") != "key_unavailable":
            raise
    else:
        with memory.access() as (_, db):
            db.execute("DELETE FROM memory_items")
        assert restore(memory, saved["id"])["added"] == 1
        assert [item["name"] for item in memory.recall(sessions, first)] == ["editeur"]
    for artifact in tmp_path.rglob("*"):
        if artifact.is_file():
            data = artifact.read_bytes()
            assert witness not in data and sha256(witness).hexdigest().encode() not in data

def test_capture_is_atomic_opt_in_and_does_not_duplicate_a_replay(tmp_path):
    sessions = SessionStore(tmp_path / "sessions.sqlite")
    session = sessions.create()
    base = ConversationMemory.from_sessions(sessions)
    base.record(sessions, session, "legacy", "preserved")
    assert base.capture_status() == {"events": 0, "last_sequence": 0, "integrity": True}
    memory = ConversationMemory.from_sessions(sessions, capture_events=True)
    crash = """
import os
from pathlib import Path
import sys
from uuid import UUID

from akasha_brain.conversation_memory import ConversationMemory
from akasha_brain.conversation_sessions import SessionId, SessionStore

class InterruptedMemory(ConversationMemory):
    @staticmethod
    def _capture(db, item_id, action):
        ConversationMemory._capture(db, item_id, action)
        os._exit(25)

sessions = SessionStore(Path(sys.argv[1]))
memory = InterruptedMemory.from_sessions(sessions, capture_events=True)
memory.record(sessions, SessionId(UUID(sys.argv[2])), "color", "blue")
"""
    crashed = subprocess.run([sys.executable, "-B", "-c", crash, str(sessions.path), str(session)],
                             check=False, timeout=30)
    assert crashed.returncode == 25
    assert memory.recall(sessions, session, "color") == []
    assert memory.capture_status()["events"] == 0

    first = memory.record(sessions, session, "color", "blue")
    memory = ConversationMemory.from_sessions(SessionStore(sessions.path), capture_events=True)
    assert memory.record(sessions, session, "color", "blue") == first
    with pytest.raises(MemoryRefusal) as conflict:
        memory.record(sessions, session, "color", "red")
    assert conflict.value.code == "contradiction"
    memory.record(sessions, session, "color", "red", correction=True)
    assert memory.capture_status() == {"events": 2, "last_sequence": 2, "integrity": True}

    witness = "ghp_AkashaCaptureSyntheticQualification"
    with pytest.raises(MemoryRefusal):
        memory.record(sessions, session, "credential", witness)
    with memory.access() as (_, db):
        assert [row["action"] for row in db.execute(
            "SELECT action FROM conversation_capture_events ORDER BY sequence")] == ["record", "correct"]
        db.execute("UPDATE conversation_capture_events SET digest = 'damaged' WHERE sequence = 2")
    assert memory.capture_status()["integrity"] is False
    assert witness.encode() not in memory.path.read_bytes()

    assert memory.forget(sessions, session, "color")["removed"] == 2
    assert memory.capture_status() == {"events": 0, "last_sequence": 2, "integrity": True}
    memory.record(sessions, session, "material", "wood")
    assert memory.capture_status() == {"events": 1, "last_sequence": 3, "integrity": True}
    assert [entry["name"] for entry in memory.recall(sessions, session, "legacy")] == ["legacy"]


def test_exact_mutations_bound_unrelated_history_checks(tmp_path, monkeypatch):
    store = SessionStore(tmp_path / "sessions.sqlite")
    first, second = store.create(), store.create()
    memory = ConversationMemory.from_sessions(store)
    initial = memory.record(store, first, "Éditeur", "ancien")
    # Keep an older escaped spelling, plus a page of more recent partial matches.
    with memory.access() as (_, db):
        text, = db.execute("SELECT payload FROM memory_items WHERE id = ?", (initial,)).fetchone()
        db.execute("UPDATE memory_items SET payload = ? WHERE id = ?", (json.dumps(json.loads(text)), initial))
    others = [memory.record(store, second, f"Éditeur {i}", "Éditeur") for i in range(LIMIT)]
    checked = set()
    original = memory.require

    def track(control, db, item_id, **kwargs):
        checked.add(item_id)
        return original(control, db, item_id, **kwargs)

    monkeypatch.setattr(memory, "require", track)
    assert memory.record(store, second, "ÉDITEUR", "ancien") == initial
    with pytest.raises(MemoryRefusal) as conflict:
        memory.record(store, second, "éditeur", "nouveau")
    assert conflict.value.code == "contradiction"
    current = memory.record(store, second, "éditeur", "nouveau", correction=True)
    assert checked == {others[-1], initial}
    checked.clear()
    assert memory.forget(store, second, "ÉDITEUR") == {"status": "verified", "removed": 2}
    assert checked == {initial, current}
    checked.clear()
    assert memory.forget(store, first, "éditeur")["status"] == "missing"
    assert not checked
    assert [item["id"] for item in memory.recall(store, first)] == others[::-1]


def test_exact_update_skips_revision_pending_erasure(tmp_path):
    store = SessionStore(tmp_path / "sessions.sqlite")
    session = store.create()
    memory = ConversationMemory.from_sessions(store)
    initial = memory.record(store, session, "Moteur", "SQLite")
    revised = memory.record(store, session, "Moteur", "FTS5", correction=True)
    memory.request_erasure(revised)
    memory.record(store, session, "Langage", "Python")
    assert memory.record(store, session, "moteur", "SQLite") == initial
    with pytest.raises(MemoryRefusal) as conflict:
        memory.record(store, session, "moteur", "nouveau")
    assert conflict.value.code == "contradiction"
    assert memory.finish_erasures()["removed"] == 1
    assert [entry["id"] for entry in memory.recall(store, session, "moteur")] == [initial]


@pytest.mark.parametrize("operation", ["record", "forget"])
@pytest.mark.parametrize(("damage", "code"), [
    ("orphan", "missing_object"),
    ("json", "storage_unverified"),
    ("trailing_nul", "storage_unverified"),
    ("created", "storage_unverified"),
    ("expired", "storage_unverified"),
    ("retention", "storage_unverified"),
    ("missing_key", "storage_unverified"),
    ("marker", "redacted_by_deletion"),
    ("ledger", "ledger_unverified"),
])
def test_exact_mutations_fail_closed_before_changing_a_damaged_scope(tmp_path, operation, damage, code):
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    store = SessionStore(tmp_path / "sessions.sqlite", clock=lambda: now)
    session = store.create()
    memory = ConversationMemory.from_sessions(store)
    memory.record(store, session, "Éditeur", "ancien")
    now += timedelta(days=1)
    damaged = memory.record(store, session, "Langage", "Python")
    now += timedelta(days=1)
    memory.record(store, session, "Récent", "texte")

    if damage == "orphan":
        # Separate connection simulates a damaged original file, not a permitted app write.
        with closing(sqlite3.connect(memory.path)) as db, db:
            db.execute("PRAGMA foreign_keys = OFF")
            db.execute("INSERT INTO memory_lineage VALUES (?, ?)", (damaged, "missing"))
    else:
        with memory.access() as (control, db):
            if damage == "ledger":
                control.execute("UPDATE memory_identity SET id = 'unrelated'")
            elif damage == "created":
                db.execute("UPDATE memory_items SET created_at = '2026-12-02T28:00:00+00:00' WHERE id = ?", (damaged,))
            elif damage == "expired":
                db.execute("UPDATE memory_items SET expires_at = 'illisible' WHERE id = ?", (damaged,))
            elif damage == "retention":
                db.execute("UPDATE memory_items SET retention = 'inconnue' WHERE id = ?", (damaged,))
            elif damage == "trailing_nul":
                db.execute("UPDATE memory_items SET payload = payload || char(0) || 'incomplete' WHERE id = ?",
                           (damaged,))
            elif damage == "marker":
                control.execute("INSERT INTO memory_erasures VALUES (?, '', '', 0, 1)", (damaged,))
            else:
                payload = '{"key": "langage", "name": ' if damage == "json" else '{}'
                db.execute("UPDATE memory_items SET payload = ? WHERE id = ?", (payload, damaged))

    before = memory.path.read_bytes(), memory.control.read_bytes()
    with pytest.raises(MemoryRefusal) as failure:
        if operation == "record":
            memory.record(store, session, "Éditeur", "nouveau", correction=True)
        else:
            memory.forget(store, session, "Éditeur")
    assert failure.value.code == code
    assert (memory.path.read_bytes(), memory.control.read_bytes()) == before


def test_pending_erasure_takes_priority_over_invalid_deadline(tmp_path):
    store = SessionStore(tmp_path / "sessions.sqlite")
    session = store.create()
    memory = ConversationMemory.from_sessions(store)
    memory.record(store, session, "Éditeur", "ancien")
    damaged = memory.record(store, session, "Langage", "Python")
    memory.request_erasure(damaged)
    with memory.access() as (_, db):
        db.execute("UPDATE memory_items SET expires_at = 'illisible' WHERE id = ?", (damaged,))
    assert memory.forget(store, session, "Éditeur") == {"status": "verified", "removed": 2}
    assert memory.recall(store, session) == []
