from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json

import pytest

from akasha_brain.conversation_memory import ConversationMemory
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


def test_archive_restores_only_admissible_facts_after_forget(tmp_path):
    sessions = SessionStore(tmp_path / "sessions.sqlite")
    first = sessions.create()
    memory = ConversationMemory.from_sessions(sessions)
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
