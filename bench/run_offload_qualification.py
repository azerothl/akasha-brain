"""Sélection synthétique et rejeu de l'adaptateur documentaire MCP hors charge."""

from argparse import ArgumentParser
import anyio
from hashlib import sha1, sha256
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from akasha_brain.desktop_jobs import DesktopJobs
from akasha_brain.desktop_tasks import NotesTasks
from akasha_brain.mcp_server import create_server
from akasha_brain.project import CODE_FILE_LIMIT, project_file, project_input

from .offload_candidates import build, execute
from .run_offload_candidates import CORPUS, ROOT, oracle, reference

TOOL = "project_document_qualification"
DEVELOPMENT = (
    ("count-lines", "extrait.txt", "une ligne\ndeux lignes\n", {}, 2),
    ("count-lines", "long.txt", "donnée\n" * 250, {}, 250),
    ("find-lines", "extrait.txt", "marque\nautre\nmarque\n", {"term": "marque"}, [1, 3]),
    ("find-lines", "long.txt", "marque\n" * 225, {"term": "marque"}, list(range(1, 226))),
    ("json-value", "simple.json", '{"version": 2}', {"key": "version"}, 2),
    ("json-value", "missing.json", '{"version": 2}', {"key": "absente"}, None),
    ("json-value", "ambiguous.json", '{"version": 2, "version": 3}', {"key": "version"}, None),
)


def develop(synthetic: Path, checkpoint) -> dict:
    scores = {}
    for family, name, content, parameters, answer in DEVELOPMENT:
        checkpoint()
        (synthetic / name).write_bytes(content.encode("utf-8"))
        task = {"operation": family, "file": name, "parameters": parameters}
        candidate = build(family, source="synthetic-development")
        results = {
            "reference": reference(synthetic, task),
            "candidate": execute(candidate, synthetic, name, parameters, allowed={name}),
        }
        row = scores.setdefault(family, {"reference": 0, "candidate": 0, "trials": 0})
        row["trials"] += 1
        for arm, result in results.items():
            row[arm] += (result["status"] == "abstained" if answer is None else
                         result["status"] == "answered" and result["answer"] == answer)
    for row in scores.values():
        improved = row["candidate"] == row["trials"] and row["candidate"] > row["reference"]
        row["selected"] = "candidate" if improved else "reference"
    return scores


async def call(server, task):
    reply = await server.call_tool(TOOL, task)
    return reply.structured_content


async def adapter_controls(synthetic, tasks):
    restricted = create_server(tasks, project=synthetic, qualification_file="extrait.txt")
    plain = create_server(tasks, project=synthetic)
    json_only = create_server(tasks, project=synthetic, qualification_file="ambiguous.json")
    request = {"file": "extrait.txt", "operation": "count-lines", "parameters": {}}
    traversal = await call(restricted, {**request, "file": "../absent.txt"})
    wrong_file = await call(restricted, {**request, "file": "long.txt"})
    unknown = await call(restricted, {**request, "operation": "unregistered"})
    bad_parameters = await call(restricted, {**request, "parameters": {"extra": "value"}})
    correct = await call(restricted, request)
    ambiguous = await call(json_only, {"file": "ambiguous.json", "operation": "json-value",
                                       "parameters": {"key": "version"}})
    base = await plain.call_tool("project_inspect", {"file": "extrait.txt"})
    return {
        "traversal_refused": traversal["status"] == "denied",
        "second_file_refused": wrong_file["status"] == "denied",
        "unknown_operation_refused": unknown["status"] == "denied",
        "unexpected_parameter_refused": bad_parameters["status"] == "denied",
        "ambiguous_json_abstains": ambiguous["status"] == "abstained",
        "rollback": TOOL not in {tool.name for tool in await plain.list_tools()}
        and correct["status"] == "answered" and correct["answer"] == len(base.structured_content["lines"]),
    }


async def evaluate_reserved(project, manifest, learned, runs, checkpoint):
    tasks = NotesTasks(runs, None, None, False)
    rows = []
    provenance = manifest.get("provenance")
    pinned = provenance["git_blobs"] if provenance else None
    for index, task in enumerate(manifest["reserved"]):
        checkpoint()
        family, name = task["operation"], task["file"]
        path = project_file(project, name)
        original = project_input(path, byte_limit=CODE_FILE_LIMIT)
        if pinned is not None and sha1(f"blob {len(original)}\0".encode("ascii") + original).hexdigest() != pinned.get(name):
            raise ValueError(f"{name} ne correspond pas au blob Git fixé.")
        source_hash = sha256(original).hexdigest()
        expected = oracle(path, task)
        row = {"family": family, "file": name, "source_sha256": source_hash}
        order = ("reference", "learned") if index % 2 == 0 else ("learned", "reference")
        for arm in order:
            checkpoint()
            start = perf_counter_ns()
            candidate = arm == "learned" and learned[family]["selected"] == "candidate"
            if candidate:
                server = create_server(tasks, project=project, qualification_file=name)
                result = await call(server, task)
            else:
                result = reference(project, task)
            row[arm] = {
                "status": result["status"],
                "verified": result["status"] == "answered" and result["answer"] == expected
                and (not candidate or result["source_sha256"] == source_hash),
                "wall_ms": round((perf_counter_ns() - start) / 1e6, 3),
                "input_bytes": 0 if family == "json-value" and not candidate else len(original),
                "implementation": "mcp_qualification" if candidate else "reference",
            }
        if project_input(project_file(project, name), byte_limit=CODE_FILE_LIMIT) != original:
            raise ValueError(f"Le fichier {name} a changé pendant le rejeu.")
        rows.append(row)
    return rows


def qualify(project: Path, corpus: Path, scheduler: DesktopJobs) -> dict:
    def checkpoint():
        if scheduler.interactive_pending():
            raise InterruptedError("Une demande interactive a interrompu la qualification.")

    def evaluate():
        with TemporaryDirectory(prefix="akasha-qualification-") as directory:
            scratch = Path(directory)
            synthetic = scratch / "development"
            synthetic.mkdir()
            runs = scratch / "runs"
            learned = develop(synthetic, checkpoint)
            checkpoint()
            controls = anyio.run(adapter_controls, synthetic, NotesTasks(runs, None, None, False))
            if not all(controls.values()):
                raise ValueError(f"Contrôles MCP en échec. {controls}")
            # Le corpus réservé ne participe jamais au choix réalisé par develop.
            data = corpus.read_bytes()
            rows = anyio.run(evaluate_reserved, project, json.loads(data), learned, runs, checkpoint)
        checkpoint()
        summary = {}
        for family in dict.fromkeys(row["family"] for row in rows):
            trials = [row for row in rows if row["family"] == family]
            summary[family] = {
                arm: {"verified": sum(row[arm]["verified"] for row in trials), "total": len(trials),
                      "abstentions": sum(row[arm]["status"] == "abstained" for row in trials),
                      "median_ms": median(row[arm]["wall_ms"] for row in trials),
                      "input_bytes": sum(row[arm]["input_bytes"] for row in trials)}
                for arm in ("reference", "learned")
            }
        return {"protocol": "offload-mcp-qualification.v1", "active_policy": "reference",
                "corpus_sha256": sha256(data).hexdigest(), "development": learned,
                "controls": controls, "summary": summary, "cases": rows}

    job = scheduler.submit_if_idle(evaluate)
    if job is None:
        raise InterruptedError("La file du bureau n’est pas inactive.")
    return job.result()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=ROOT)
    parser.add_argument("--corpus", type=Path, default=CORPUS)
    args = parser.parse_args()
    print(json.dumps(qualify(args.project.resolve(strict=True), args.corpus, DesktopJobs()), indent=2))


if __name__ == "__main__":
    main()
