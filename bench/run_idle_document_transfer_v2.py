"""Compare la qualification UTF-16 réutilisée au banc publié, à corpus constant."""

import argparse
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path
import re
from statistics import median
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bench import run_idle_document_transfer as original


FREEZE = original.RESULTS / "idle-document-freeze-v2.json"
REPORT = original.RESULTS / "idle-document-transfer-v2.json"
PARENT = "b3b6fdf0c353ab3890494449a6332efa5ad8a193"
ARMS = ("reference", "candidate_v1", "candidate_v2")
ORDERS = tuple(permutations(ARMS))


def freeze():
    frozen = json.loads(original.FREEZE.read_text(encoding="utf-8"))
    if original.freeze() != frozen or frozen["simulation"]["selected"] != "candidate":
        raise ValueError("Le gel et la sélection du premier banc doivent rester identiques.")
    return {"protocol": "idle-document-transfer-v2", "parent_revision": PARENT,
            "parent_freeze_sha256_utf8_lf": original.rotation.source_hash(original.FREEZE),
            "corpus_sha256_utf8_lf": frozen["corpus_sha256_utf8_lf"],
            "runner_sha256_utf8_lf": original.rotation.source_hash(__file__),
            "intervention": "reuse one successful UTF-16 qualification within the same request",
            "orders": [list(order) for order in ORDERS]}


def run_arm(directory, case, fixtures, catalog, arm):
    conversation, gap = original.conversation, original.gap_resolution
    qualify = gap.replay_comparison
    proof = None
    qualifications = reuses = 0

    def qualify_with_trace(compare, *, utf16=False):
        nonlocal proof, qualifications, reuses
        if utf16 and arm == "candidate_v2" and proof is not None:
            reuses += 1
            return proof
        qualifications += 1
        result = qualify(compare, utf16=utf16)
        if utf16:
            # Les deux appels qualifient le même comparateur et le même décodeur UTF-16.
            proof = result
        return result

    selection = "reference" if arm == "reference" else "candidate"
    with (patch.object(gap, "replay_comparison", qualify_with_trace),
          patch.object(conversation, "replay_comparison", qualify_with_trace)):
        reply, attempts, unchanged, elapsed_ms = original.run_arm(directory, case, fixtures, catalog, selection)
    return reply, {"elapsed_ms": round(elapsed_ms, 3), "source_unchanged": unchanged,
                   "attempts": len(attempts), "qualifications": qualifications, "proof_reuses": reuses}


def summarize(cases, arm):
    trials = [trial for case in cases for trial in case["arms"][arm]]
    return {"tasks_verified": sum(all(t["passed"] for t in case["arms"][arm]) for case in cases),
            "median_ms": round(median(t["elapsed_ms"] for t in trials), 3),
            **{key: sum(t[key] for t in trials) for key in ("attempts", "qualifications", "proof_reuses")}}


def evaluate():
    corpus = json.loads(original.CORPUS.read_text(encoding="utf-8"))
    catalog = original.conversation.load_conversation_catalog()
    cases = []
    negative_control = None
    with TemporaryDirectory(prefix="akasha-document-transfer-v2-") as temp:
        for index, case in enumerate(corpus["cases"]):
            originals = tuple(original.read_revision(corpus["revisions"][ref], case["path"])
                              for ref in case["versions"])
            fixtures = tuple(original.encode_fixture(raw, fmt)
                             for raw, fmt in zip(originals, case["encodings"], strict=True))
            arms = {arm: [] for arm in ARMS}
            for replay in range(len(ORDERS)):
                for arm in ORDERS[(index + replay) % len(ORDERS)]:
                    directory = Path(temp) / f"{index}-{replay}-{arm}"
                    directory.mkdir()
                    reply, trial = run_arm(directory, case, fixtures, catalog, arm)
                    verification = directory / "verification"
                    verification.mkdir()
                    verified, output = original.check_output(verification, case["expected"], originals, reply)
                    trial["passed"] = verified and trial["source_unchanged"]
                    trial["output_sha256"] = sha256(output.encode("utf-8")).hexdigest() if output is not None else None
                    arms[arm].append(trial)
                    if negative_control is None and arm == "candidate_v2" and verified and case["expected"] == "diff":
                        altered, count = re.subn(r"(?m)^\+(?!\+\+ )[^\n]*", r"\g<0> [témoin altéré]", output, count=1)
                        control = directory / "negative"
                        control.mkdir()
                        negative_control = {"case": case["id"], "rejected": count == 1 and not original.oracle.applies_to(
                            *originals, altered, original.NAMES, control)}
            cases.append({**case, "input_sha256": [sha256(raw).hexdigest() for raw in fixtures], "arms": arms})
    if not negative_control or not negative_control["rejected"]:
        raise RuntimeError("Le vérificateur n’a pas rejeté le témoin altéré.")
    truncated = [case for case in cases if any(name.endswith("-truncated") for name in case["encodings"])]
    return {"freeze_sha256_utf8_lf": original.rotation.source_hash(FREEZE),
            "all_cases": {arm: summarize(cases, arm) for arm in ARMS},
            "truncated_utf16": {arm: summarize(truncated, arm) for arm in ARMS},
            "negative_control": negative_control, "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("freeze", "evaluate"))
    parser.add_argument("--output", type=Path, default=REPORT)
    args = parser.parse_args()
    current = freeze()
    if args.stage == "freeze":
        destination, result = FREEZE, current
    else:
        sealed = json.loads(FREEZE.read_text(encoding="utf-8"))
        if sealed != current:
            raise ValueError("Le protocole corrigé ou le banc d’origine diffère du gel.")
        destination, result = args.output, evaluate()
    with destination.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(result.get("all_cases", destination))


if __name__ == "__main__":
    main()
