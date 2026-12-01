"""Comparaison locale du rappel textuel, vectoriel et par provenance."""

from argparse import ArgumentParser
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter_ns
import tracemalloc
from urllib.request import ProxyHandler, Request, build_opener

from akasha_brain.conversation_memory import ConversationMemory
from akasha_brain.conversation_sessions import SessionStore

TOKEN = re.compile(r"\w+", re.UNICODE)
TOP_K = 3
CONTEXT_BYTES = 2048


def tokens(value: str) -> list[str]:
    return TOKEN.findall(value.casefold())


def rank(corpus: list[dict], query: str, *, embed=None, graph: bool = False) -> list[dict]:
    """Build a disposable index from already authorized facts for this operation."""
    words = list(dict.fromkeys(tokens(query)))
    if not words or not corpus:
        return []
    with sqlite3.connect(":memory:") as index:
        index.execute("CREATE VIRTUAL TABLE facts USING fts5(name, value)")
        index.executemany("INSERT INTO facts VALUES (?, ?)", [(item["name"], item["value"]) for item in corpus])
        expression = " OR ".join(f'"{word}"' for word in words)
        matches = [row[0] - 1 for row in index.execute(
            "SELECT rowid FROM facts WHERE facts MATCH ? ORDER BY bm25(facts), rowid", (expression,))]
    score = {row: 1 / (position + 1) for position, row in enumerate(matches)}
    if embed is not None:
        vectors = embed([query, *(f'{fact["name"]} {fact["value"]}' for fact in corpus)])
        for row, vector in enumerate(vectors[1:]):
            similarity = sum(left * right for left, right in zip(vectors[0], vector))
            if similarity >= 0.35:
                score[row] = score.get(row, 0) + similarity
    if graph:
        for row, relevance in tuple(score.items()):
            for neighbor, item in enumerate(corpus):
                if row != neighbor and item["source"] == corpus[row]["source"]:
                    score[neighbor] = score.get(neighbor, 0) + 0.1 * relevance
    selected = []
    for row in sorted(score, key=lambda i: (-score[i], i))[:TOP_K]:
        item = corpus[row]
        summary = {field: item[field] for field in ("id", "name", "source", "valid_from", "valid_to")}
        if len(json.dumps([*selected, summary], ensure_ascii=False).encode()) > CONTEXT_BYTES:
            break
        selected.append(summary)
    return selected


def measure(directory: Path, *, embed=None) -> dict:
    now = datetime(2026, 11, 27, tzinfo=timezone.utc)
    sessions = SessionStore(directory / "sessions.sqlite", clock=lambda: now)
    memory = ConversationMemory.from_sessions(sessions)
    first, second = sessions.create(), sessions.create()
    project = directory / "app"
    other = directory / "other"
    project.mkdir()
    other.mkdir()
    sessions.bind_project(first, project)
    sessions.bind_project(second, other)
    original = memory.record(sessions, first, "Moteur de recherche", "SQLite", project=project)
    target = memory.record(sessions, first, "Procédure de tests", "Exécuter unittest", project=project)
    forgotten = memory.record(sessions, first, "Couleur provisoire", "Magenta", project=project)
    hidden = memory.record(sessions, second, "Procédure de tests", "Exécuter pytest", project=other)
    memory.forget(sessions, first, "Couleur provisoire", project=project)
    before = now
    now += timedelta(minutes=1)
    corrected = memory.record(sessions, first, "Moteur de recherche", "FTS5 hybride", project=project, correction=True)
    sessions.bind_project(second, project)
    cases = (
        ("multisession", "Procédure de tests", target, now),
        ("temporal", "Moteur de recherche", original, before),
        ("correction", "Moteur FTS5", corrected, now),
        ("abstention", "Couleur provisoire", None, now),
    )
    arms = {"akasha": None, "sqlite": (None, False), "sqlite_graph": (None, True)}
    if embed is not None:
        arms.update({"sqlite_embeddings": (embed, False), "sqlite_embeddings_graph": (embed, True)})
    results = {}
    for name, settings in arms.items():
        rows = []
        tracemalloc.start()
        try:
            for family, query, expected, valid_at in cases:
                began = perf_counter_ns()
                if settings is None:
                    selection = memory.recall(sessions, second, query, project=project, valid_at=valid_at)
                else:
                    corpus = memory.recall(sessions, second, project=project, valid_at=valid_at)
                    selection = rank(corpus, query, embed=settings[0], graph=settings[1])
                duration = (perf_counter_ns() - began) / 1e6
                identifiers = {item["id"] for item in selection}
                assert not {hidden, forgotten} & identifiers
                rows.append({"family": family, "correct": (expected in identifiers if expected else not identifiers),
                             "abstained": not identifiers, "latency_ms": round(duration, 3),
                             "context_bytes": len(json.dumps(selection, ensure_ascii=False).encode())})
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        results[name] = {"cases": rows, "correct": sum(row["correct"] for row in rows),
                         "latency_p95_ms": sorted(row["latency_ms"] for row in rows)[math.ceil(.95 * len(rows)) - 1],
                         "peak_python_kib": round(peak / 1024, 1)}
    return {"protocol": "conversation-recall-synthetic.v1", "data": "synthetic",
            "embedding_model_available": embed is not None, "context_limit_bytes": CONTEXT_BYTES,
            "results": results}


def ollama_embedding(model: str, port: int, *, auto_device: bool = False):
    client = build_opener(ProxyHandler({}))
    origin = f"http://127.0.0.1:{port}"

    def request(endpoint, payload=None):
        body = json.dumps(payload).encode() if payload is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        with client.open(Request(origin + endpoint, data=body, headers=headers), timeout=75) as response:
            return json.load(response)

    version = request("/api/version")["version"]
    tag = model if ":" in model.rsplit("/", 1)[-1] else f"{model}:latest"
    installed = request("/api/tags")["models"]
    entry = next((candidate for candidate in installed if candidate["name"] == tag), None)
    if entry is None:
        raise ValueError(f"{tag} est absent du service Ollama local.")

    def embed(documents):
        payload = {"model": tag, "input": documents, "truncate": False}
        if not auto_device:
            payload["options"] = {"num_gpu": 0}
        return request("/api/embed", payload)["embeddings"]

    dimensions = len(embed(["Échauffement synthétique de qualification"])[0])
    device = "CPU"
    if auto_device:
        running = next((row for row in request("/api/ps")["models"] if row["name"] == tag), None)
        device = ("GPU ou hybride" if running["size_vram"] > 0 else "CPU") if running else "indéterminé"
    return embed, {"name": "ollama", "version": version, "model": tag, "digest": entry["digest"],
                   "device": device, "dimensions": dimensions, "warmup": True}


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    models = parser.add_mutually_exclusive_group()
    models.add_argument("--embedding-model", type=Path, help="Modèle Sentence Transformers installé localement")
    models.add_argument("--ollama-model", help="Nom d’un modèle d’embedding déjà disponible dans Ollama")
    parser.add_argument("--ollama-port", type=int, default=11434, help="Port d’Ollama sur 127.0.0.1")
    args = parser.parse_args()
    embed = None
    embedding_runtime = None
    if args.embedding_model is not None:
        from sentence_transformers import SentenceTransformer

        model = SentenceTransformer(str(args.embedding_model.resolve(strict=True)), local_files_only=True,
                                    trust_remote_code=False, device="cpu")
        embed = lambda documents: model.encode(documents, normalize_embeddings=True).tolist()
    if args.ollama_model is not None:
        if not 1 <= args.ollama_port <= 65535:
            parser.error("Le port Ollama doit être compris entre 1 et 65535.")
        try:
            embed, embedding_runtime = ollama_embedding(args.ollama_model, args.ollama_port)
        except (OSError, ValueError) as error:
            parser.error(f"Embeddings Ollama indisponibles · {error}")
    with TemporaryDirectory(prefix="akasha-recall-") as directory:
        report = measure(Path(directory), embed=embed)
    if embedding_runtime is not None:
        report["embedding_runtime"] = embedding_runtime
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
