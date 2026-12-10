from akasha_brain.project_instruction_policy import Evidence, resolve_test_convention
from akasha_brain.project_summary import summarize_project


def test_detailed_summary_prefers_observed_test_convention(tmp_path):
    (tmp_path / "AGENTS.md").write_text("Use `jest` for all tests.\n", encoding="utf-8")
    (tmp_path / "package.json").write_text('{"scripts":{"test":"node --test"}}', encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/main.test.js").write_text("import test from 'node:test';\n", encoding="utf-8")
    saved = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}

    result = summarize_project(tmp_path, detailed=True)
    assert "AGENTS.md:1" in result and "tests/main.test.js:1" in result and "package.json scripts.test" in result
    assert "Choix proposé · node --test" in result
    assert "Consignes en divergence · AGENTS.md:1" in result
    assert {path: path.read_bytes() for path in saved} == saved

    result = summarize_project(tmp_path, detailed=True, accepted_migration=Evidence("vitest", "SPEC.md:5"))
    assert "Choix proposé · vitest" in result and "Migration acceptée · vitest [SPEC.md:5]" in result
    assert "tests/main.test.js:1" in result and "AGENTS.md:1" in result


def test_conflicting_memory_can_be_traced_without_overriding_project_or_vice_versa():
    lines = resolve_test_convention([], [], remembered=[Evidence("unittest", "session-old"), Evidence("pytest", "session-new")])
    assert any("session-old" in line for line in lines)
    assert any("session-new" in line for line in lines)
    assert not any("Choix proposé" in line for line in lines)
