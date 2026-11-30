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
