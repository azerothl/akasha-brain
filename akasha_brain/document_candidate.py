"""Qualification de capacités de lecture produites à partir de gabarits figés."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from io import StringIO
from pathlib import Path, PurePosixPath

from akasha_brain.project import CODE_FILE_LIMIT, project_file, project_input

VERSION = "offload-text-candidates.v1"
MAX_OUTPUT_BYTES = 8192
READ_ONLY = {"count-lines": (), "find-lines": ("term",), "json-value": ("key",)}


@dataclass(frozen=True)
class Candidate:
    template: str
    version: str
    source: str
    permissions: tuple[str, ...] = ("read-selected-file",)


def build(template: str, *, source: str) -> Candidate | None:
    if template not in READ_ONLY or source != "synthetic-development":
        return None
    return Candidate(template, VERSION, source)


def unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Clé JSON dupliquée.")
        result[key] = value
    return result


def execute(candidate: Candidate, project: Path, file: str, parameters: dict, *, allowed: set[str]) -> dict:
    if candidate != build(candidate.template, source=candidate.source):
        return {"status": "denied", "reason": "candidate_unverified"}
    if file not in allowed or len(parameters) != len(READ_ONLY[candidate.template]) or not all(
        name in parameters and type(parameters[name]) is str and 0 < len(parameters[name]) <= 120
        for name in READ_ONLY[candidate.template]
    ):
        return {"status": "denied", "reason": "scope_or_parameters"}
    root = project.resolve(strict=True)
    data = project_input(project_file(root, file), byte_limit=CODE_FILE_LIMIT)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return {"status": "abstained", "reason": "not_text"}
    if "\0" in text:
        return {"status": "abstained", "reason": "not_text"}
    if candidate.template == "count-lines":
        value = sum(1 for _ in StringIO(text, newline=None))
    elif candidate.template == "find-lines":
        value = [number for number, line in enumerate(StringIO(text, newline=None), 1)
                 if parameters["term"] in line.rstrip("\n")]
    else:
        if PurePosixPath(file).suffix.lower() != ".json":
            return {"status": "abstained", "reason": "not_json"}
        try:
            tree = json.loads(text, object_pairs_hook=unique_json_object)
        except (ValueError, RecursionError):
            return {"status": "abstained", "reason": "invalid_json"}
        if not isinstance(tree, dict) or parameters["key"] not in tree:
            return {"status": "abstained", "reason": "missing_key"}
        value = tree[parameters["key"]]
    try:
        serialized = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, RecursionError):
        return {"status": "abstained", "reason": "invalid_output"}
    if len(serialized) > MAX_OUTPUT_BYTES:
        return {"status": "abstained", "reason": "output_limit"}
    return {"status": "answered", "answer": value, "source_sha256": sha256(data).hexdigest(),
            "candidate": asdict(candidate)}
