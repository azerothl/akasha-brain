from akasha_brain.memory import NOTES_SCOPE, NotesMemory
from akasha_brain.retention import load_policy
from akasha_brain.workflow_utility import ObservedWorkflowLibrary


def test_shadow_observes_cost_and_failures_only_after_preconditions(tmp_path):
    memory = NotesMemory(tmp_path / "journal.sqlite")
    memory.initialize()
    library = ObservedWorkflowLibrary(memory)
    library.install()
    policy = load_policy()
    with memory.access() as (control, db):
        now = memory.clock()
        items = []
        for key, elapsed, failures, refused in (("slow", 100, 1, False), ("fast", 2, 0, False),
                                                ("forbidden", 0, 0, True)):
            workflow = memory.save(control, db, kind="workflow", scope=NOTES_SCOPE, payload={}, now=now, policy=policy)
            index = memory.save(control, db, kind="index", scope=NOTES_SCOPE, payload={},
                                now=now, policy=policy, parents=(workflow,))
            memory.save(control, db, kind="workflow_cost", scope=NOTES_SCOPE, now=now,
                        policy=policy, parents=(index,), payload={"index": index, "sandbox_wall_s": elapsed})
            control.execute("INSERT INTO memory_skill_state VALUES (?, 'active', ?, 3)", (workflow, 3 + failures))
            items.append({"index": index, "workflow": workflow, "score": 0.6, "graph": key,
                          "refusals": ["missing_confinement"] if refused else []})
        assert library.observe_utility(control, db, items)["graph"] == "fast"
        memory.mark(control, db, items[1]["index"], "user_request", now)
        assert library.observe_utility(control, db, items)["graph"] == "slow"
import json

from akasha_brain import workflow_utility


def test_compare_cli_observes_without_executing_a_workflow(tmp_path, monkeypatch, capsys):
    goal = tmp_path / "goal.json"
    goal.write_text('{"operation":"inspecter"}', encoding="utf-8")
    runtime = tmp_path / "python-portable"
    received = []
    monkeypatch.setattr(workflow_utility, "load_catalog", lambda: {"catalog": "pinned"})
    monkeypatch.setattr(workflow_utility, "observe", lambda path, desktop: (path, desktop))

    def compare(self, objective, catalog, context):
        received.append((objective, catalog, context))
        return {"utility_shadow": {"graph": "verified-observation"}}

    monkeypatch.setattr(ObservedWorkflowLibrary, "compare", compare)
    assert workflow_utility.main(["--db", str(tmp_path / "journal.sqlite"), "compare",
                                  "--goal", str(goal), "--runtime", str(runtime), "--desktop"]) == 0
    assert received == [({"operation": "inspecter"}, {"catalog": "pinned"}, (runtime, True))]
    assert json.loads(capsys.readouterr().out)["utility_shadow"]["graph"] == "verified-observation"
