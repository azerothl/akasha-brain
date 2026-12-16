"""Faits explicites, personnels ou associés à un projet de conversation."""

from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
from uuid import UUID

from .conversation_sessions import GlobalMemoryRef, SessionId, SessionStore
from .conversation_vault import admit_secret, clear
from .file_tools import QUOTED, unquote
from .memory_store import MemoryRefusal, MemoryStore, encode, expiration, stamp, utc_now
from .project_common import project_scope
from .retention import load_policy

PERSONAL = "conversation-personal"
KIND = "conversation_fact"
EVENTS = "conversation_capture_events"
LIMIT = 12
SECRET_FIELDS = re.compile(
    r"\b(?:password|mot de passe|client[_ -]?secret|refresh[_ -]?token|bearer|"
    r"authorization|private[_ -]?key|AKIA[0-9A-Z]{16}|AIza[A-Za-z0-9_-]{30,})\b", re.I)
COMMAND = re.compile(
    rf"^(?P<verb>retiens|rappelle|corrige|oublie)\s+(?P<scope>perso(?:nnel)?|projet)"
    rf"(?:\s+(?P<name>{QUOTED}|[^=]+?))?(?:\s*=\s*(?P<value>{QUOTED}|.+))?$", re.I)


def admitted(text: str, limit: int) -> str:
    if not text.strip() or len(text) > limit or any(not char.isprintable() for char in text):
        raise ValueError("Le fait doit tenir sur une ligne et respecter la limite de longueur.")
    rejected = SECRET_FIELDS.search(text)
    try:
        secret = admit_secret(text)
    except ValueError:
        rejected = True
    else:
        if secret is not None:
            clear(secret)
            rejected = True
    if rejected:
        raise MemoryRefusal("secret_input", "Les secrets doivent être enregistrés dans le coffre.")
    return text.strip()


def _spans_fields(terms: set[str], key: str, value: str) -> bool:
    # Each field must supply a missing word. Keep punctuation in identifiers
    # (C and C++ are different), and never combine separate facts.
    missing = terms.difference(key.split())
    if not missing or len(missing) == len(terms):
        return False
    values = set(value.split())
    return missing <= values and not terms <= values


class ConversationMemory(MemoryStore):
    def __init__(self, path: Path, *, capture_events: bool = False, clock=utc_now):
        super().__init__(path, clock=clock)
        self.capture_events = capture_events

    @staticmethod
    def archive_includes(kind: str, scope: str) -> bool:
        return kind == KIND and (scope == PERSONAL or re.fullmatch(r"local-project:[0-9a-f]{64}", scope) is not None)

    @classmethod
    def from_sessions(cls, sessions: SessionStore, *, capture_events: bool = False):
        return cls(sessions.path.with_name("conversation-memory.sqlite"), clock=sessions.clock,
                   capture_events=capture_events)

    @staticmethod
    def _capture(db, item_id: str, action: str) -> None:
        # Keep payloads, names, scopes and fingerprints of user text out of the journal.
        db.execute("""CREATE TABLE IF NOT EXISTS conversation_capture_events (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT,
            fact_id TEXT NOT NULL UNIQUE REFERENCES memory_items(id) ON DELETE CASCADE,
            action TEXT NOT NULL CHECK (action IN ('record', 'correct')),
            digest TEXT
        )""")
        sequence = db.execute(
            "INSERT INTO conversation_capture_events (fact_id, action) VALUES (?, ?)",
            (item_id, action),
        ).lastrowid
        digest = sha256(encode([sequence, item_id, action]).encode("utf-8")).hexdigest()
        db.execute("UPDATE conversation_capture_events SET digest = ? WHERE sequence = ?", (digest, sequence))

    def capture_status(self) -> dict:
        """Verify surviving metadata without exporting item references or user content."""
        with self.access() as (_, db):
            if not db.execute("SELECT 1 FROM sqlite_schema WHERE name = ?", (EVENTS,)).fetchone():
                return {"events": 0, "last_sequence": 0, "integrity": True}
            previous = 0
            count = 0
            integrity = True
            for sequence, item_id, action, digest, kind in db.execute("""
                SELECT event.sequence, event.fact_id, event.action, event.digest, memory_items.kind
                FROM conversation_capture_events AS event
                LEFT JOIN memory_items ON memory_items.id = event.fact_id
                ORDER BY event.sequence
            """):
                expected = sha256(encode([sequence, item_id, action]).encode("utf-8")).hexdigest()
                integrity = integrity and sequence > previous and digest == expected and kind == KIND
                count += 1
                previous = sequence
            high_watermark = db.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", (EVENTS,)).fetchone()
            last = high_watermark[0] if high_watermark else 0
            return {"events": count, "last_sequence": last, "integrity": integrity and last >= previous}

    def scope(self, sessions: SessionStore, session: SessionId, project: Path | None) -> str:
        current = sessions.open(session)
        scope = PERSONAL
        if project is not None:
            scope = project_scope(project)
            if scope != current.active_project_scope:
                raise MemoryRefusal("out_of_scope", "Sélectionnez ce projet dans la session.")
        self.initialize()
        with self.access() as (control, _):
            reference = GlobalMemoryRef(UUID(control.execute("SELECT id FROM memory_identity").fetchone()[0]))
        if current.global_memory is None:
            sessions.link_global(session, reference)
        elif current.global_memory != reference:
            raise MemoryRefusal("out_of_scope", "La session est liée à un autre espace de mémoire.")
        return scope

    def records(self, control, db, scope: str, now: datetime, policy: dict, *, as_of: datetime,
                exact_key: str = "", mutation: bool = False):
        params = {"scope": scope, "kind": KIND, "as_of": stamp(as_of)}
        columns = "id"
        # Pending erasure takes priority over expiry. Keep trace handling intact.
        narrow = mutation and bool(exact_key) and not control.execute(
            "SELECT 1 FROM memory_erasures WHERE is_trace OR verified = 0 LIMIT 1").fetchone()
        if narrow:
            # Only unrelated independent facts with one unambiguous text key
            # can avoid a recursive lookup. Still verify their retention below.
            params["key"] = exact_key
            columns += """, created_at, expires_at, retention,
                CASE WHEN id IN (SELECT child FROM memory_lineage) THEN 1
                     -- SQLite JSON may accept a complete prefix before a raw NUL.
                     -- Defer ambiguous storage to the full retention/JSON checks.
                     WHEN typeof(payload) != 'text' OR instr(payload, char(0)) THEN 1
                     WHEN json_valid(payload) THEN (
                         SELECT count(*) != 1 OR max(type != 'text' OR value = :key)
                         FROM json_each(memory_items.payload) WHERE key = 'key'
                     ) ELSE 1 END AS needs_check"""
        sql = f"SELECT {columns} FROM memory_items WHERE scope = :scope AND kind = :kind AND created_at <= :as_of"
        if exact_key and not mutation:
            # encode() puts the key first. Skip JSON decoding only for a definite
            # prefix mismatch; other layouts and escaped keys use the parser.
            params.update(prefix='{"key": ' + json.dumps(exact_key, ensure_ascii=False), key=exact_key)
            sql += r"""
                AND (substr(payload, 1, length(:prefix)) = :prefix
                     OR payload NOT GLOB '{"key": "*'
                     OR instr(substr(payload, 1, length(:prefix)), '\'))
                AND json_extract(payload, '$.key') = :key"""
        rows = db.execute(sql + " ORDER BY created_at DESC, rowid DESC", params)
        for row in rows:
            try:
                if narrow and not row["needs_check"] and expiration(row, policy) > now:
                    continue
                current = self.require(control, db, row["id"], scope=scope, now=now, policy=policy)
            except (KeyError, TypeError, ValueError, OverflowError):
                raise MemoryRefusal("storage_unverified", "Rétention du fait invérifiable.") from None
            except MemoryRefusal as error:
                if error.code not in {"erasure_requested", "retention_expired"}:
                    raise
                continue
            try:
                payload = json.loads(current["payload"])
                if not isinstance(payload, dict) or not isinstance(payload.get("key"), str):
                    raise ValueError
            except (TypeError, ValueError, RecursionError):
                raise MemoryRefusal("storage_unverified", "Fait enregistré illisible.") from None
            if not exact_key or payload["key"] == exact_key:
                yield {"id": current["id"], "recorded_at": current["created_at"], **payload}

    def record(self, sessions: SessionStore, session: SessionId, name: str, value: str, *,
               project: Path | None = None, correction: bool = False) -> str:
        name, value = admitted(name, 120), admitted(value, 1200)
        scope = self.scope(sessions, session, project)
        policy = load_policy()
        with self.access() as (control, db):
            now = self.clock()
            key = name.casefold()
            # Immediate retries can read the latest fact directly. For any other
            # name, avoid recursive lookups for unrelated independent facts.
            previous = next(self.records(control, db, scope, now, policy, as_of=now), None)
            if previous is not None and previous["key"] != key:
                previous = next(self.records(control, db, scope, now, policy,
                                             as_of=now, exact_key=key, mutation=True), None)
            if previous and previous["value"] == value:
                return previous["id"]
            if previous and not correction:
                raise MemoryRefusal("contradiction", "Un fait différent existe déjà pour ce nom. Utilisez « Corrige ».")
            if not previous and correction:
                raise MemoryRefusal("missing_object", "Aucun fait à corriger pour ce nom.")
            payload = {"key": key, "name": name, "value": value, "source": str(session),
                       "origin": "user_declaration", "valid_from": stamp(now)}
            item_id = self.save(control, db, kind=KIND, scope=scope, payload=payload, now=now, policy=policy,
                                parents=(previous["id"],) if previous else (), retention="real_contents")
            if self.capture_events:
                self._capture(db, item_id, "correct" if previous else "record")
            return item_id

    def recall(self, sessions: SessionStore, session: SessionId, query: str = "", *,
               project: Path | None = None, valid_at: datetime | None = None,
               recorded_as_of: datetime | None = None) -> list[dict]:
        query = admitted(query, 120).casefold() if query else ""
        scope = self.scope(sessions, session, project)
        policy = load_policy()
        with self.access() as (control, db):
            now = self.clock()
            valid = stamp(valid_at or now)

            def visible(exact_key=""):
                next_revision = {}
                for fact in self.records(control, db, scope, now, policy, as_of=recorded_as_of or now,
                                         exact_key=exact_key):
                    key = fact["key"]
                    valid_to = next_revision.get(key)
                    next_revision[key] = fact["valid_from"]
                    if fact["valid_from"] <= valid and (valid_to is None or valid < valid_to):
                        yield {**fact, "valid_to": valid_to, "scope": scope}

            # A literal match anywhere wins over every split match. Keep a
            # bounded fallback during the same scan, only until the first hit.
            terms = set(query.split())
            result, fallback = [], []
            for fact in visible():
                key, value = fact["key"], fact["value"].casefold()
                if query in key or query in value:
                    result.append(fact)
                    if len(result) == LIMIT:
                        break
                elif not result and len(terms) > 1 and len(fallback) < LIMIT and _spans_fields(terms, key, value):
                    fallback.append(fact)
            if not result:
                return fallback

            # Only a full page of partial matches can hide an exact name.
            # In that case replay just its revision history.
            if query:
                result.sort(key=lambda fact: fact["key"] != query)
                if len(result) == LIMIT and result[0]["key"] != query:
                    exact = next(visible(query), None)
                    if exact is not None:
                        return [exact, *result[:-1]]
            return result

    def forget(self, sessions: SessionStore, session: SessionId, name: str, *, project: Path | None = None) -> dict:
        key = admitted(name, 120).casefold()
        scope = self.scope(sessions, session, project)
        policy = load_policy()
        with self.access() as (control, db):
            now = self.clock()
            ids = [fact["id"] for fact in self.records(control, db, scope, now, policy,
                                                       as_of=now, exact_key=key, mutation=True)]
            for item in ids:
                self.mark(control, db, item, "user_request", now)
        if not ids:
            return {"status": "missing", "removed": 0}
        self.audit_erasure("requested")
        return self.finish_erasures()


def dispatch(memory: ConversationMemory, sessions: SessionStore, session: SessionId,
             command: re.Match, project: Path | None) -> str:
    verb = command["verb"].casefold()
    name = unquote(command["name"] or "")
    value = unquote(command["value"] or "")
    if command["scope"].casefold() != "projet":
        project = None
    elif project is None:
        raise ValueError("Choisissez d’abord un projet.")
    if verb in {"retiens", "corrige"}:
        memory.record(sessions, session, name, value, project=project, correction=verb == "corrige")
        return "Fait corrigé." if verb == "corrige" else "Fait mémorisé."
    if command["value"] is not None:
        raise ValueError("Indiquez uniquement le nom du fait.")
    if verb == "oublie":
        erased = memory.forget(sessions, session, name, project=project)
        return "Effacement vérifié." if erased["status"] == "verified" else "Aucun fait à effacer pour ce nom."
    found = memory.recall(sessions, session, name, project=project)
    return "\n".join(f"{entry['name']} · {entry['value']}\n"
                     f"Déclaration utilisateur · session {entry['source']} · {entry['recorded_at']}"
                     for entry in found) or "Aucun fait admissible trouvé."
