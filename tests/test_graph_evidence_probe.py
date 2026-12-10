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
