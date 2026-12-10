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
