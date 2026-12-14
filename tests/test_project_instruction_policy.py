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


def test_late_conflicting_import_and_documentation_are_not_hidden_by_repetitions(tmp_path):
    (tmp_path / "AGENTS.md").write_text("Use `jest`.\n" * 40, encoding="utf-8")
    (tmp_path / "README.md").write_text("Run `vitest`.\n", encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "check.py").write_text("import pytest\n" * 40 + "import unittest\n", encoding="utf-8")

    result = summarize_project(tmp_path, detailed=True)
    assert "Consignes · jest [AGENTS.md:1]" in result
    assert "Documentation · vitest [README.md:1]" in result
    assert "tests/check.py:41" in result and "tests/check.py:1" in result
    assert "ne suffisent pas" in result and "Choix proposé" not in result
    assert result.count("Consignes · jest") == 1


def test_partial_test_scan_abstains_without_an_explicit_migration(tmp_path):
    (tmp_path / "README.md").write_text("Cible de migration acceptée : `jest`.", encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    for index in range(33):
        (tests / f"case{index:02}.py").write_text(
            "import pytest" if index < 32 else "import unittest", encoding="utf-8"
        )
    result = summarize_project(tmp_path, detailed=True)
    assert "Échantillon incomplet" in result and "Choix proposé" not in result
    assert "Migration acceptée ·" not in result
    assert "Convention de test" not in summarize_project(tmp_path)

    accepted = summarize_project(tmp_path, detailed=True, accepted_migration=Evidence("jest", "operator:1"))
    assert "Choix proposé · jest" in accepted and "Échantillon incomplet" in accepted
    assert "Migration acceptée · jest [operator:1]" in accepted


def test_unreadable_test_does_not_count_as_agreement(tmp_path):
    (tmp_path / "AGENTS.md").write_text("Use `jest`.\n", encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "a.py").write_text("import pytest", encoding="utf-8")
    (tests / "b.py").write_bytes(b"\xff")
    result = summarize_project(tmp_path, detailed=True)
    assert "Échantillon incomplet" in result and "Choix proposé" not in result


def test_examples_inside_comments_and_strings_are_not_imported(tmp_path):
    (tmp_path / "AGENTS.md").write_text("Use `pytest`.\n", encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "check.py").write_text('"""Example:\nimport unittest\n"""\nassert True\n', encoding="utf-8")
    (tests / "check.js").write_text(
        "/*\nimport { test } from 'vitest';\n*/\n"
        "const example = `\nimport test from 'node:test';\n`;\n", encoding="utf-8"
    )
    result = summarize_project(tmp_path, detailed=True)
    assert "Convention de test" not in result and "Choix proposé" not in result


def test_multiline_typescript_import_preserves_its_start_line_and_prevents_false_choice(tmp_path):
    (tmp_path / "AGENTS.md").write_text("Use `vitest`.", encoding="utf-8")
    (tmp_path / "package.json").write_text('{"scripts":{"test":"jest"}}', encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "check.ts").write_text(
        "// Header\nimport {\n describe, test\n} from 'vitest';\n", encoding="utf-8"
    )
    result = summarize_project(tmp_path, detailed=True)
    assert "vitest [tests/check.ts:2]" in result
    assert "ne suffisent pas" in result and "Choix proposé" not in result


def test_python_aliases_and_unparseable_modules_do_not_hide_uncertainty(tmp_path):
    (tmp_path / "README.md").write_text("Use `jest`.", encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "check.py").write_text("import os, pytest as p\n", encoding="utf-8")
    (tests / "invalid.py").write_text("from unittest import (\n", encoding="utf-8")
    result = summarize_project(tmp_path, detailed=True)
    assert "pytest [tests/check.py:1]" in result
    assert "Échantillon incomplet" in result and "Choix proposé" not in result


def test_commonjs_ignores_member_calls_and_identifies_the_actual_module(tmp_path):
    (tmp_path / "AGENTS.md").write_text("Use `jest`.", encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "check.cjs").write_text(
        "service.require('vitest');\nconst test = require('node:test');", encoding="utf-8"
    )
    result = summarize_project(tmp_path, detailed=True)
    assert "node --test [tests/check.cjs:2]" in result
    assert "Choix proposé · node --test" in result
