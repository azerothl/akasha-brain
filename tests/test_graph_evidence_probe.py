import pytest

from bench import run_graph_evidence_probe as probe


def test_graph_continues_from_cited_session_within_budget(monkeypatch):
    admitted = [
        {"id": "seed", "source": "initial-session", "name": "Acme release", "value": "first party"},
        {"id": "linked", "source": "initial-session", "name": "Delivery permit", "value": "blue"},
        {"id": "unlinked", "source": "another-session", "name": "Delivery permit", "value": "green"},
    ]
    monkeypatch.setattr(probe, "rank", lambda items, request: [{"id": items[0]["id"]}])
    requirements = {"supplier": "Acme release", "permit": "delivery permit"}
    fixed = probe.retrieve(admitted, "Acme release", requirements, adaptive=False)
    assert fixed["missing"] == ["permit"] and fixed["abstained"] and fixed["reads"] == 1
    bounded = probe.retrieve(admitted, "Acme release", requirements, adaptive=True, read_limit=1)
    assert bounded == fixed
    adaptive = probe.retrieve(admitted, "Acme release", requirements, adaptive=True)
    assert adaptive == {
        "proofs": {
            "supplier": {"id": "seed", "source": "initial-session", "excerpt": "Acme release: first party"},
            "permit": {"id": "linked", "source": "initial-session", "excerpt": "Delivery permit: blue"},
        },
        "missing": [], "reads": 2, "abstained": False,
    }


def test_full_probe_detects_lexical_decoys_and_requires_the_linked_fact(tmp_path):
    cases = probe.measure(tmp_path)["cases"]
    assert all(case["adaptive"]["correct"] for case in cases.values())
    for name in ("expedition", "travel", "inventory"):
        fixed, adaptive = cases[name]["fixed_topk"], cases[name]["adaptive"]
        assert fixed["abstained"] and fixed["recalled_sources"] == 1
        assert not adaptive["abstained"] and adaptive["recalled_sources"] == 2
        assert fixed["reads"] < adaptive["reads"] <= probe.READ_LIMIT


def test_rejects_mixed_scopes_duplicate_ids_and_unresolved_revisions():
    fact = {"id": "1", "scope": "A", "source": "s1", "name": "Permit", "value": "blue"}
    for other in ({"id": "2", "scope": "B", "name": "Office"},
                  {"name": "Office"}, {"id": "2", "value": "green"}):
        with pytest.raises(ValueError):
            probe.retrieve([fact, {**fact, **other}], "Permit", {"request": "permit"}, adaptive=True)
