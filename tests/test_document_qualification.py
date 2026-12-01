import json

import pytest

from akasha_brain.desktop_jobs import DesktopJobs
from akasha_brain.document_candidate import build, execute
from akasha_brain.mcp_server import create_server
from akasha_brain.desktop_tasks import NotesTasks
from bench.run_offload_qualification import qualify


def test_candidate_abstains_when_value_exceeds_the_response_budget(tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"large": "a" * 10000}), encoding="utf-8")
    candidate = build("json-value", source="synthetic-development")
    outcome = execute(candidate, tmp_path, path.name, {"key": "large"}, allowed={path.name})
    assert outcome == {"status": "abstained", "reason": "output_limit"}


def test_mcp_qualification_requires_an_explicit_project(tmp_path):
    tasks = NotesTasks(tmp_path / "runs", None, None, False)
    with pytest.raises(ValueError, match="projet autorisé"):
        create_server(tasks, qualification_file="file.txt")


def test_synthetic_selection_transfers_through_the_real_mcp_adapter(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    target = project / "package.json"
    original = b'{"version":"4.2.0"}\n'
    target.write_bytes(original)
    manifest = tmp_path / "reserved.json"
    manifest.write_text(json.dumps({"reserved": [
        {"operation": "json-value", "file": "package.json", "parameters": {"key": "version"}},
    ]}), encoding="utf-8")
    report = qualify(project.resolve(), manifest, DesktopJobs())
    assert report["active_policy"] == "reference"
    assert report["development"]["json-value"]["selected"] == "candidate"
    assert all(report["controls"].values())
    row, = report["cases"]
    assert row["reference"]["status"] == "abstained"
    assert row["learned"]["implementation"] == "mcp_qualification" and row["learned"]["verified"]
    assert target.read_bytes() == original
