"""Export independent synthetic training/validation worlds for a RED Tiny MASK pilot.

Never exports calibration/test cases. Generated data and checkpoints stay local.
"""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from akasha_model.red_selector import Candidate, menu
from bench.run_conversation_recall import rank
from bench.run_red_benchmark import FAMILIES, expand, fixture


def export(root, destination, split, count):
    if split not in ("train", "validation") or count < 1:
        raise ValueError("only independent training or validation splits")
    examples = 0
    digest = sha256()
    with destination.open("w", encoding="utf-8") as handle:
        for family in FAMILIES:
            for i in range(count):
                with TemporaryDirectory(dir=root, prefix="world-") as directory:
                    case, memory, sessions, session, project = fixture(Path(directory), split, family, i)
                    corpus = memory.recall(sessions, session, project=project, valid_at=case.point)
                    by_id = {r["id"]: r for r in corpus}
                    if case.denied.intersection(by_id) or not case.relevant <= by_id.keys():
                        raise RuntimeError("incorrect admission")
                    direct = [r["id"] for r in rank(corpus, case.query)]
                    for pool in (direct, expand(direct, corpus)):
                        if not pool:
                            continue
                        request, options = menu(case.query, tuple(
                            Candidate(i, f'{by_id[i]["name"]}: {by_id[i]["value"]}') for i in pool))
                        winner = next((name for name, ids in options.items()
                                       if case.expected is not None and set(ids) == case.relevant), "none")
                        question = request.questions[0]
                        row = {"context": request.state, "questions": [{
                            "id": question.question_id, "type": "choice",
                            "instructions": question.instructions, "options": list(options),
                            "label": list(options).index(winner),
                        }]}
                        line = json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
                        handle.write(line)
                        digest.update(line.encode())
                        examples += 1
    return {"split": split, "worlds": count * len(FAMILIES), "examples": examples,
            "sha256": digest.hexdigest()}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--train-per-family", type=int, default=100)
    parser.add_argument("--validation-per-family", type=int, default=25)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="akasha-red-train-") as directory:
        report = [export(Path(directory), args.out / f"{split}.jsonl", split, count)
                  for split, count in (("train", args.train_per_family),
                                       ("validation", args.validation_per_family))]
    (args.out / "manifest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
