"""Opt-in specialist routing for read-only selection over admitted evidence."""

from dataclasses import dataclass
from time import monotonic
from typing import Callable
import json
import re
from urllib.request import ProxyHandler, Request, build_opener

from .specialist_registry import select_specialist

CAPABILITY = "evidence.select"
CONTRACT = "readonly-evidence-id.v1"
PRIMARY = "qwen2.5:0.5b"
ORCHESTRATOR = "qwen3.5:2b"
TOKEN_LIMIT = 48
INPUT_BYTES = 4096
MAX_EVIDENCE = 8
ID = re.compile(r"[A-Za-z0-9_.-]{1,48}")


@dataclass(frozen=True)
class Evidence:
    ref: str
    excerpt: str


@dataclass(frozen=True)
class Answer:
    ref: str | None
    input_tokens: int
    output_tokens: int


def select_evidence(question: str, candidate_data: tuple[Evidence, ...], eligible: Callable[[Evidence], bool], *,
                    infer, enabled: bool = False, ram_mib: int = 1024, timeout: float = 25.0):
    """Call the model with text only. The caller supplies already authorized evidence and the proof rule."""
    data = {"question": question, "evidence": [{"ref": item.ref, "excerpt": item.excerpt} for item in candidate_data]}
    if (len(candidate_data) > MAX_EVIDENCE or len(json.dumps(data, ensure_ascii=False).encode()) > INPUT_BYTES
            or any(not ID.fullmatch(item.ref) for item in candidate_data) or not 1 <= timeout <= 90):
        raise ValueError("Invalid evidence selection budget.")
    candidates = {item.ref: item for item in candidate_data}
    if len(candidates) != len(candidate_data):
        raise ValueError("Evidence references must be unique.")
    verified = [item.ref for item in candidate_data if eligible(item)]
    if len(verified) > 1:
        return {"status": "ambiguous", "route": "none", "ref": None, "attempts": []}
    expected = verified[0] if verified else None
    specialist = select_specialist(CAPABILITY, "intent", CONTRACT)
    delegate = enabled and ram_mib >= specialist.ram_mib and specialist.engine == f"ollama:{PRIMARY}"
    attempts = []
    started = monotonic()
    routes = ((PRIMARY, specialist.id), (ORCHESTRATOR, "orchestrator")) if delegate else (
        (ORCHESTRATOR, "orchestrator"),)
    for index, (model, route) in enumerate(routes):
        remaining = timeout - (monotonic() - started)
        if remaining <= 0:
            break
        # Reserve a portion of the total deadline for an orchestrator fallback.
        budget = min(remaining, timeout * .6) if len(routes) == 2 and index == 0 else remaining
        attempt = {"route": route, "model": model}
        attempts.append(attempt)
        try:
            answer = infer(model, data, max_tokens=TOKEN_LIMIT, timeout=budget)
        except (OSError, ValueError, RuntimeError):
            attempt["status"] = "unavailable"
            continue
        attempt.update(input_tokens=answer.input_tokens, output_tokens=answer.output_tokens)
        if answer.output_tokens > TOKEN_LIMIT or answer.ref != expected or monotonic() - started >= timeout:
            attempt["status"] = "unverified"
            continue
        attempt["status"] = "verified"
        return {"status": "resolved" if answer.ref is not None else "abstained", "route": route,
                "ref": answer.ref, "attempts": attempts}
    return {"status": "unverified", "route": "none", "ref": None, "attempts": attempts}


def ollama(port: int):
    if not 1 <= port <= 65535:
        raise ValueError("Invalid local Ollama port.")
    origin = f"http://127.0.0.1:{port}/api/chat"
    client = build_opener(ProxyHandler({}))

    def infer(model, data, *, max_tokens, timeout):
        body = {"model": model, "messages": [
            {"role": "system", "content": "Select the evidence reference that answers the question. "
             "Use the supplied text only. Return JSON with one key ref, its exact reference or null."},
            {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
        ], "stream": False, "think": False,
            "format": {"type": "object", "properties": {"ref": {"type": ["string", "null"]}},
                       "required": ["ref"], "additionalProperties": False},
            "options": {"temperature": 0, "num_gpu": 0, "num_predict": max_tokens, "num_ctx": 4096}}
        request = Request(origin, json.dumps(body).encode(), {"Content-Type": "application/json"})
        with client.open(request, timeout=timeout) as response:
            result = json.loads(response.read(16384))
        counts = result.get("prompt_eval_count"), result.get("eval_count")
        if not all(type(count) is int and count >= 0 for count in counts):
            raise ValueError("The provider returned no bounded usage evidence.")
        try:
            document = json.loads(result["message"]["content"])
        except (TypeError, KeyError) as error:
            raise ValueError("The provider returned no evidence selection.") from error
        if not isinstance(document, dict) or set(document) != {"ref"} or (
                document["ref"] is not None and not isinstance(document["ref"], str)):
            raise ValueError("Invalid evidence selection.")
        return Answer(document["ref"], *counts)

    return infer
