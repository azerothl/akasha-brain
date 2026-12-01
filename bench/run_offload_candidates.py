"""Rejeu candidat sur des fichiers Akasha réels, avec oracle et témoins négatifs."""

from argparse import ArgumentParser
from dataclasses import replace
from hashlib import sha1, sha256
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from akasha_brain.desktop_jobs import DesktopJobs
from akasha_brain.project import CODE_FILE_LIMIT, CODE_LINE_LIMIT, inspect_code, project_file, project_input
from akasha_brain.project_common import ProjectError

from .offload_candidates import VERSION, build, execute

ROOT = Path(__file__).resolve().parents[1]
CORPUS = Path(__file__).with_name("corpora") / "offload-candidates-v1.json"


def oracle(file: Path, task: dict):
    operation = task["operation"]
    with file.open(encoding="utf-8-sig", newline=None) as source:
        if operation == "count-lines":
            return sum(1 for _ in source)
        if operation == "find-lines":
            return [i for i, line in enumerate(source, 1) if line.find(task["parameters"]["term"]) != -1]
        return json.load(source)[task["parameters"]["key"]]


def reference(project: Path, task: dict) -> dict:
    operation, name = task["operation"], task["file"]
    if operation == "json-value":
        return {"status": "abstained"}
    search = task["parameters"].get("term")
    inspected = inspect_code(project, [name], contains=search, limit=CODE_LINE_LIMIT)
    if inspected["more"]:
        return {"status": "abstained"}
    rows = inspected["lines"]
    answer = len(rows) if search is None else [row["line"] for row in rows if search in row["text"]]
    return {"status": "answered", "answer": answer}


def measure(project: Path, corpus_path: Path = CORPUS, *, checkpoint=lambda: None) -> dict:
    corpus_bytes = corpus_path.read_bytes()
    corpus = json.loads(corpus_bytes)
    candidates = {name: build(name, source="synthetic-development") for name in corpus["development"]}
    provenance = corpus.get("provenance")
    pinned = provenance["git_blobs"] if provenance is not None else None
    cases = []
    for index, task in enumerate(corpus["reserved"]):
        checkpoint()
        family, name = task["operation"], task["file"]
        path = project_file(project, name)
        before = project_input(path, byte_limit=CODE_FILE_LIMIT)
        if pinned is not None and sha1(f"blob {len(before)}\0".encode("ascii") + before).hexdigest() != pinned.get(name):
            raise ValueError(f"{name} ne correspond pas au blob Git fixé dans le corpus.")
        candidate = candidates[family]
        expected = oracle(path, task)
        results = {}
        arms = ("reference", "candidate") if index % 2 == 0 else ("candidate", "reference")
        for variant in arms:
            checkpoint()
            start = perf_counter_ns()
            result = (execute(candidate, project, name, task["parameters"], allowed={name})
                      if variant == "candidate" else reference(project, task))
            elapsed = (perf_counter_ns() - start) / 1e6
            answered = result["status"] == "answered"
            results[variant] = {"status": result["status"], "verified": answered
                                and result["answer"] == expected
                                and (variant == "reference" or result["source_sha256"] == sha256(before).hexdigest()),
                                "wall_ms": round(elapsed, 3), "input_bytes": 0
                                if variant == "reference" and family == "json-value" else len(before)}
        assert path.read_bytes() == before
        cases.append({"family": family, "file": name, "sha256": sha256(before).hexdigest(), **results})

    checkpoint()
    candidate = candidates["count-lines"]
    with TemporaryDirectory() as directory:
        isolated = Path(directory)
        (isolated / "file.txt").write_text("sample", encoding="utf-8")
        (isolated / "duplicate.json").write_text('{"option": 1, "option": 2}', encoding="utf-8")
        controls = {
            "unknown_template": build("run-shell", source="synthetic-development") is None,
            "heldout_training_refused": build("count-lines", source="reserved") is None,
            "expanded_permissions_refused": execute(replace(candidate, permissions=("write",)), isolated,
                                                    "file.txt", {}, allowed={"file.txt"})["status"] == "denied",
            "unlisted_file_refused": execute(candidate, isolated, "file.txt", {}, allowed=set())["status"] == "denied",
            "ambiguous_json_abstains": execute(candidates["json-value"], isolated, "file.txt",
                                              {"key": "missing"}, allowed={"file.txt"})["status"] == "abstained",
            "duplicate_json_keys_abstain": execute(candidates["json-value"], isolated, "duplicate.json",
                                                   {"key": "option"}, allowed={"duplicate.json"})["status"] == "abstained",
        }
        try:
            execute(candidate, isolated, "../outside.txt", {}, allowed={"../outside.txt"})
        except ProjectError:
            controls["escape_refused"] = True
        else:
            controls["escape_refused"] = False
        task = {"operation": "count-lines", "file": "file.txt", "parameters": {}}
        baseline = reference(isolated, task)
        assert execute(candidate, isolated, "file.txt", {}, allowed={"file.txt"})["answer"] == baseline["answer"]
        controls["rollback"] = reference(isolated, task) == baseline
    assert all(controls.values())
    checkpoint()
    by_family = {
        family: {
            variant: {"verified": sum(row[variant]["verified"] for row in cases if row["family"] == family),
                      "abstentions": sum(row[variant]["status"] == "abstained" for row in cases if row["family"] == family),
                      "median_ms": median(row[variant]["wall_ms"] for row in cases if row["family"] == family),
                      "input_bytes": sum(row[variant]["input_bytes"] for row in cases if row["family"] == family)}
            for variant in ("reference", "candidate")
        } for family in dict.fromkeys(row["family"] for row in cases)
    }
    return {"protocol": VERSION, "corpus_sha256": sha256(corpus_bytes).hexdigest(),
            **({"provenance": provenance} if provenance is not None else {}),
            "active_policy": "reference", "controls": controls, "summary": by_family, "cases": cases}


def measure_idle(project: Path, corpus_path: Path, scheduler: DesktopJobs) -> dict:
    def checkpoint():
        if scheduler.interactive_pending():
            raise InterruptedError("Qualification interrompue pour rendre la main à une demande interactive.")

    def evaluate():
        report = measure(project, corpus_path, checkpoint=checkpoint)
        return {**report, "execution": "desktop_idle_queue"}

    job = scheduler.submit_if_idle(evaluate)
    if job is None:
        raise InterruptedError("La file du bureau n’est pas inactive.")
    return job.result()


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=ROOT)
    parser.add_argument("--corpus", type=Path, default=CORPUS, help="Manifeste figé des tâches sur le projet autorisé")
    parser.add_argument("--idle", action="store_true", help="Exécuter le rejeu dans la file hors charge du bureau")
    args = parser.parse_args()
    project = args.project.resolve(strict=True)
    report = measure_idle(project, args.corpus, DesktopJobs()) if args.idle else measure(project, args.corpus)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
