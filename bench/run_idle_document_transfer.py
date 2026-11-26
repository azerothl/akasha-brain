"""Gèle la sélection Notes et la compare au parcours de comparaison de documents publié."""

import argparse
import codecs
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from akasha_brain import capability_recovery, conversation_planning as conversation, gap_resolution, project as project_io
from akasha_brain.capability_recovery import Recovery
from bench import document_transfer_oracle as oracle, run_idle_rotation_transfer as rotation
from contracts.akasha_contracts.errors import AkashaError, ErrorCode


ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "bench/results"
CORPUS = ROOT / "bench/corpora/idle-document-transfer-v1.json"
FREEZE = RESULTS / "idle-document-freeze-v1.json"
REPORT = RESULTS / "idle-document-transfer-v1.json"
NAMES = ("avant.md", "après.md")
ROUTES = ("utf8", "with_utf16_bom")
REPLAYS = 4
CAPABILITY = "documents.compare"
ENCODINGS = {
    "utf8": (b"", "utf-8"), "utf8-sig": (codecs.BOM_UTF8, "utf-8"), "utf8-crlf": (b"", "utf-8"),
    "utf16-le": (codecs.BOM_UTF16_LE, "utf-16-le"), "utf16-be": (codecs.BOM_UTF16_BE, "utf-16-be"),
    "utf32-le": (codecs.BOM_UTF32_LE, "utf-32-le"), "utf32-be": (codecs.BOM_UTF32_BE, "utf-32-be"),
}


def freeze():
    notes = rotation.freeze()
    sources = [__file__, oracle.__file__, conversation.__file__, gap_resolution.__file__, conversation.REGISTRY,
               capability_recovery.__file__, project_io.__file__]
    hashes = {Path(file).resolve().relative_to(ROOT).as_posix(): rotation.source_hash(file) for file in sources}
    hashes.update({f"notes/{name}": digest for name, digest in notes["sha256_utf8_lf"].items()})
    return {"protocol": "idle-document-transfer-v1", "simulation": {key: notes[key] for key in
            ("source_seed", "source_cases", "scores", "selected")},
            "source_sha256_utf8_lf": hashes, "corpus_sha256_utf8_lf": rotation.source_hash(CORPUS),
            "reference": "released UTF-8 first, with the existing G3 recovery on decoding failure",
            "forecast": "a UTF-16 BOM predicts failure of the direct UTF-8 reader",
            "replays_per_case_and_arm": REPLAYS,
            "success_criterion": "strictly more verified tasks and zero paired regressions",
            "efficiency_criterion": "zero paired regressions and fewer failed direct reads and full attempts"}


def read_revision(revision, path):
    data = subprocess.check_output(["git", "show", f"{revision}:{path}"], cwd=ROOT, timeout=10)
    return data.replace(b"\r\n", b"\n")


def encode_fixture(original, encoding):
    name, truncated, _ = encoding.partition("-truncated")
    prefix, codec = ENCODINGS[name]
    text = original.decode("utf-8")
    if name == "utf8-crlf":
        text = text.replace("\n", "\r\n")
    result = prefix + text.encode(codec)
    return result[:-1] if truncated else result


def choose_route(project, names, arm):
    if arm == "reference":
        return ROUTES[0]
    marks = []
    for name in names:
        with project_io.project_file(project, name).open("rb") as stream:
            marks.append(stream.read(4))
    utf16 = any(mark.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) and
                not mark.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)) for mark in marks)
    return rotation.choose(ROUTES, dict(zip(ROUTES, (not utf16, True))), arm)


def run_arm(directory, case, fixtures, catalog, arm):
    project = directory / "documents"
    project.mkdir()
    for name, content in zip(NAMES, fixtures, strict=True):
        (project / name).write_bytes(content)
    recovery = Recovery(directory / "recovery.sqlite", None, lambda _: None, lambda: False)
    compare = conversation.compare_documents
    attempts = []

    def compare_with_trace(folder, names, *, decode=None):
        if folder != project:
            return compare(folder, names, decode=decode)
        route = ROUTES[1] if decode is not None else ROUTES[0]
        predicted = not attempts and choose_route(folder, names, arm) == ROUTES[1]
        if predicted:
            # Le chemin B conserve sa qualification et ses contrôles sur le contenu décodé.
            recovery.checkpoint()
            decode = gap_resolution.decode_with_utf16_bom
            proof = gap_resolution.replay_comparison(partial(compare, decode=decode), utf16=True)
            recovery.checkpoint()
            route = ROUTES[1]
        attempt = {"route": route, "predicted": predicted, "decode_error": False}
        attempts.append(attempt)
        try:
            output = compare(folder, names, decode=decode)
        except UnicodeDecodeError:
            attempt["decode_error"] = True
            raise
        if predicted:
            recovery.record(CAPABILITY, "resumed", ["candidate", "replay", "resumed"], diagnostic=proof)
        return output

    refs = conversation.references(case["request"])
    if tuple(refs) != NAMES:
        raise ValueError(f"Cibles inattendues dans {case['id']}.")
    intent = {"tool": CAPABILITY, "refs": [1, 2], "detail": ""}
    started = perf_counter()
    # Le registre, le plan et l’exécution G3 restent ceux de la conversation.
    with patch.object(conversation, "compare_documents", compare_with_trace):
        reply, = conversation.execute_intents(case["request"], intent, refs, project, catalog, recovery=recovery)
    elapsed_ms = (perf_counter() - started) * 1000
    unchanged = (sorted(p.name for p in project.iterdir()) == sorted(NAMES) and
                 all((project / name).read_bytes() == data for name, data in zip(NAMES, fixtures, strict=True)))
    return reply, attempts, unchanged, elapsed_ms


def check_output(directory, expected, originals, reply):
    if isinstance(reply, AkashaError):
        return (expected == "missing" and reply.code == ErrorCode.CAPABILITY_UNAVAILABLE
                and reply.details.get("outcome") == "missing", None)
    if reply.plan.capability != CAPABILITY or reply.plan.inputs != NAMES or not isinstance(reply.output, str):
        return False, None
    if expected == "equal":
        return originals[0] == originals[1] and reply.output == "Les deux documents ont le même contenu.", reply.output
    if expected != "diff" or originals[0] == originals[1]:
        return False, reply.output
    return oracle.applies_to(*originals, reply.output, NAMES, directory), reply.output


def evaluate(frozen):
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    catalog = conversation.load_conversation_catalog()
    selected = frozen["simulation"]["selected"]
    cases = []
    negative_control = None
    with TemporaryDirectory(prefix="akasha-document-transfer-") as temp:
        base = Path(temp)
        for index, case in enumerate(corpus["cases"]):
            originals = tuple(read_revision(corpus["revisions"][ref], case["path"]) for ref in case["versions"])
            fixtures = tuple(encode_fixture(raw, fmt) for raw, fmt in zip(originals, case["encodings"], strict=True))
            arms = {arm: [] for arm in rotation.ARMS}
            for replay in range(REPLAYS):
                order = rotation.ARMS if (index + replay) % 2 == 0 else reversed(rotation.ARMS)
                for arm in order:
                    directory = base / f"{index}-{replay}-{arm}"
                    directory.mkdir()
                    reply, attempts, unchanged, elapsed_ms = run_arm(directory, case, fixtures, catalog, arm)
                    verification = directory / "verification"
                    verification.mkdir()
                    verified, output = check_output(verification, case["expected"], originals, reply)
                    arms[arm].append({"passed": verified and unchanged, "source_unchanged": unchanged,
                                      "attempts": attempts, "output_sha256": sha256(output.encode()).hexdigest()
                                      if output is not None else None, "elapsed_ms": round(elapsed_ms, 3)})
                    if negative_control is None and verified and case["expected"] == "diff":
                        mutated, count = re.subn(r"(?m)^\+(?!\+\+ )[^\n]*", r"\g<0> [témoin altéré]", output, count=1)
                        control = directory / "negative"
                        control.mkdir()
                        negative_control = {"case": case["id"], "rejected": count == 1 and
                                            not oracle.applies_to(*originals, mutated, NAMES, control)}
            cases.append({**case, "input_sha256": [sha256(raw).hexdigest() for raw in fixtures], "arms": arms})
    if not negative_control or not negative_control["rejected"]:
        raise RuntimeError("Le témoin de diff altéré n’a pas été rejeté.")
    scores = {}
    for arm in rotation.ARMS:
        trials = [trial for case in cases for trial in case["arms"][arm]]
        scores[arm] = {"tasks_verified": sum(all(t["passed"] for t in c["arms"][arm]) for c in cases),
                       "failed_utf8_attempts": sum(a["route"] == "utf8" and a["decode_error"]
                                                   for t in trials for a in t["attempts"]),
                       "full_attempts": sum(len(t["attempts"]) for t in trials),
                       "median_ms": round(median(t["elapsed_ms"] for t in trials), 3)}
    regressions = sum(all(t["passed"] for t in case["arms"]["reference"]) and
                      not all(t["passed"] for t in case["arms"][selected]) for case in cases)
    return {"freeze_sha256_utf8_lf": rotation.source_hash(FREEZE), "scores": scores,
            "paired_regressions": regressions, "negative_control": negative_control,
            "success_criterion_met": not regressions and scores[selected]["tasks_verified"] > scores["reference"]["tasks_verified"],
            "efficiency_criterion_met": not regressions and
            scores[selected]["failed_utf8_attempts"] < scores["reference"]["failed_utf8_attempts"] and
            scores[selected]["full_attempts"] < scores["reference"]["full_attempts"], "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("freeze", "evaluate"))
    parser.add_argument("--output", type=Path, default=REPORT)
    args = parser.parse_args()
    current = freeze()
    if args.stage == "freeze":
        destination, result = FREEZE, current
    else:
        frozen = json.loads(FREEZE.read_text(encoding="utf-8"))
        if frozen != current:
            raise ValueError("La stratégie, le code ou le corpus diffère du gel.")
        destination, result = args.output, evaluate(frozen)
    with destination.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(result.get("scores", current["simulation"]))


if __name__ == "__main__":
    main()
