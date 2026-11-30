"""Rejeu candidat sur des fichiers Akasha réels, avec oracle et témoins négatifs."""

from argparse import ArgumentParser
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from akasha_brain.project import CODE_LINE_LIMIT, inspect_code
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


def measure(project: Path) -> dict:
    corpus = json.loads(CORPUS.read_bytes())
    candidates = {name: build(name, source="synthetic-development") for name in corpus["development"]}
    cases = []
    for index, task in enumerate(corpus["reserved"]):
        family, name = task["operation"], task["file"]
        path = project / name
        before = path.read_bytes()
        candidate = candidates[family]
        expected = oracle(path, task)
        results = {}
        arms = ("reference", "candidate") if index % 2 == 0 else ("candidate", "reference")
        for variant in arms:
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

    candidate = candidates["count-lines"]
    with TemporaryDirectory() as directory:
        isolated = Path(directory)
        (isolated / "file.txt").write_text("sample", encoding="utf-8")
        controls = {
            "unknown_template": build("run-shell", source="synthetic-development") is None,
            "heldout_training_refused": build("count-lines", source="reserved") is None,
            "expanded_permissions_refused": execute(replace(candidate, permissions=("write",)), isolated,
                                                    "file.txt", {}, allowed={"file.txt"})["status"] == "denied",
            "unlisted_file_refused": execute(candidate, isolated, "file.txt", {}, allowed=set())["status"] == "denied",
            "ambiguous_json_abstains": execute(candidates["json-value"], isolated, "file.txt",
                                              {"key": "missing"}, allowed={"file.txt"})["status"] == "abstained",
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
    by_family = {
        family: {
            variant: {"verified": sum(row[variant]["verified"] for row in cases if row["family"] == family),
                      "abstentions": sum(row[variant]["status"] == "abstained" for row in cases if row["family"] == family),
                      "median_ms": median(row[variant]["wall_ms"] for row in cases if row["family"] == family),
                      "input_bytes": sum(row[variant]["input_bytes"] for row in cases if row["family"] == family)}
            for variant in ("reference", "candidate")
        } for family in candidates
    }
    return {"protocol": VERSION, "corpus_sha256": sha256(CORPUS.read_bytes()).hexdigest(),
            "active_policy": "reference", "controls": controls, "summary": by_family, "cases": cases}


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=ROOT)
    args = parser.parse_args()
    print(json.dumps(measure(args.project.resolve(strict=True)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
