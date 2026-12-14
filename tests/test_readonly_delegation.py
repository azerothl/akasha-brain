import io
import json
from urllib.request import HTTPRedirectHandler

import pytest

from akasha_brain import readonly_delegation as routing
from akasha_brain.readonly_delegation import Answer, Evidence, ORCHESTRATOR, PRIMARY, select_evidence


def test_invalid_delegation_falls_back_to_orchestrator_without_returning_unverified_ref():
    calls = []

    def infer(model, data, *, max_tokens, timeout):
        calls.append(model)
        assert tuple(data) == ("question", "evidence") and max_tokens <= 48
        assert 0 < timeout <= 10
        assert set(data["evidence"][0]) == {"ref", "excerpt"}
        return Answer("forged" if model == PRIMARY else "authorized", 45, 10)

    result = select_evidence("Who owns the blue folder?",
                             (Evidence("authorized", "The blue folder belongs to the design team."),),
                             lambda item: "design team" in item.excerpt, infer=infer, enabled=True, timeout=10)
    assert calls == [PRIMARY, ORCHESTRATOR]
    assert result["status"] == "resolved" and result["ref"] == "authorized"
    assert [attempt["status"] for attempt in result["attempts"]] == ["unverified", "verified"]


def test_default_and_low_budget_use_orchestrator_once_and_ambiguity_uses_no_model():
    calls = []

    def infer(model, data, *, max_tokens, timeout):
        calls.append(model)
        return Answer(None, 45, 3)

    data = (Evidence("one", "An unverified item"),)
    assert select_evidence("Who?", data, lambda _: False, infer=infer)["status"] == "abstained"
    assert select_evidence("Who?", data, lambda _: False, infer=infer,
                           enabled=True, ram_mib=256)["status"] == "abstained"
    assert calls == [ORCHESTRATOR, ORCHESTRATOR]
    data += (Evidence("two", "Another unverified item"),)
    assert select_evidence("Who?", data, lambda _: True, infer=infer, enabled=True)["status"] == "ambiguous"
    assert calls == [ORCHESTRATOR, ORCHESTRATOR]


def test_disabled_route_never_reads_the_specialist_registry(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("A disabled specialist must not be used")

    monkeypatch.setattr(routing, "select_specialist", forbidden)
    result = select_evidence("Who?", (), lambda _: False, infer=lambda *a, **k: Answer(None, 1, 1))
    assert result["route"] == "orchestrator"
    for config in ({"enabled": "false"}, {"enabled": 1}, {"ram_mib": -1}, {"timeout": True}):
        with pytest.raises(ValueError):
            select_evidence("Who?", (), lambda _: False, infer=forbidden, **config)


@pytest.mark.parametrize("answer", [None, Answer("a", -1, 2), Answer("a", 3, True), Answer("a", 2, 49)])
def test_invalid_usage_or_answer_cannot_verify_a_specialist(answer):
    def infer(model, *args, **kwargs):
        return answer if model == PRIMARY else Answer("a", 3, 1)

    result = select_evidence("Who?", (Evidence("a", "Alice"),), lambda _: True,
                             infer=infer, enabled=True)
    assert result["route"] == "orchestrator"
    assert [attempt["status"] for attempt in result["attempts"]] == ["unverified", "verified"]


def test_late_answer_reserves_the_remaining_deadline_for_fallback(monkeypatch):
    now = [0]
    monkeypatch.setattr(routing, "monotonic", lambda: now[0])

    def infer(model, data, *, max_tokens, timeout):
        if model == PRIMARY:
            assert timeout == 6
            now[0] = 7
        else:
            assert timeout == 3
        return Answer("a", 3, 1)

    result = select_evidence("Who?", (Evidence("a", "Alice"),), lambda _: True,
                             infer=infer, enabled=True, timeout=10)
    assert result["route"] == "orchestrator"


def test_local_provider_accepts_only_complete_bounded_json_without_redirects(monkeypatch):
    valid = {"message": {"content": '{"ref":"a"}'}, "done": True, "done_reason": "stop",
             "prompt_eval_count": 3, "eval_count": 4}

    class Client:
        reply = json.dumps(valid).encode()

        def open(self, request, timeout):
            assert request.full_url == "http://127.0.0.1:12345/api/chat"
            return io.BytesIO(self.reply)

    handlers = []
    client = Client()
    monkeypatch.setattr(routing, "build_opener", lambda *args: handlers.extend(args) or client)
    infer = routing.ollama(12345)

    def call():
        return infer(PRIMARY, {}, max_tokens=48, timeout=4)

    assert call() == Answer("a", 3, 4)
    for payload in ([], {**valid, "done": False}, {**valid, "done_reason": "length"},
                    {**valid, "message": {"content": '{"ref":"b","ref":"a"}'}}):
        client.reply = json.dumps(payload).encode()
        with pytest.raises(ValueError):
            call()
    client.reply = json.dumps(valid).encode().ljust(16385)
    with pytest.raises(ValueError):
        call()
    redirect = next(handler for handler in handlers if isinstance(handler, HTTPRedirectHandler))
    assert redirect.redirect_request(None, None, 302, "", {}, "https://example.invalid/") is None


def test_benchmark_rejects_missing_usage_even_after_successful_fallback(monkeypatch, capsys):
    import sys
    from http.client import IncompleteRead
    from bench import run_readonly_delegation as bench

    expected = {question: ref for _, question, _, ref, _ in bench.CASES}

    def infer(model, data, **kwargs):
        if model == PRIMARY:
            raise IncompleteRead(b"")
        return Answer(expected.get(data["question"]), 10, 4)

    monkeypatch.setattr(sys, "argv", ["readonly-probe"])
    monkeypatch.setattr(bench, "ollama", lambda port: infer)
    with pytest.raises(SystemExit) as failure:
        bench.main()
    assert failure.value.code == 1
    results = json.loads(capsys.readouterr().out)["results"]
    assert results["orchestrator"]["usage_complete"] is True
    assert results["delegation"]["correct"] == len(bench.CASES)
    assert results["delegation"]["usage_complete"] is False
