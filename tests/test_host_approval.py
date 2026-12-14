import base64
from concurrent.futures import ThreadPoolExecutor
import json
import sys
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from akasha_brain import host_approval, project
from akasha_brain.project_common import ProjectError, project_scope


@pytest.fixture(params=["akasha", "akasha-os"])
def host_case(tmp_path, monkeypatch, request):
    host = request.param
    root = tmp_path / "project"
    root.mkdir()
    target = root / "value.py"
    target.write_bytes(b"VALUE = 1\n")
    (root / "check.py").write_bytes(b"from value import VALUE\nassert VALUE == 2\n")
    candidate = tmp_path / "replacement.txt"
    candidate.write_bytes(b"VALUE = 2\n")
    runs = tmp_path / "runs"
    identifier = str(uuid4())
    folder = runs / "projects" / identifier
    proposal = folder / "proposal"
    monkeypatch.setattr(project, "validate_in_sandbox", lambda *args: {"status": "passed", "guest_exit_code": 0x4700})
    project.prepare(root, proposal, "value.py", candidate, "check.py", tmp_path)
    scope = project_scope(root)
    (folder / "report.json").write_text(json.dumps({"scope": scope, "status": "awaiting_approval",
        "validation": {"status": "passed", "guest_exit_code": 0x4700}}), encoding="utf-8")
    registry = tmp_path / "trusted-project-hosts.json"
    key = Ed25519PrivateKey.generate()
    binding = {"user": "test-user", "scope": scope, "project": str(root), "runs": str(runs),
               "public_key": key.public_key().public_bytes_raw().hex()}
    registry.write_text(json.dumps({host: binding}), encoding="utf-8")
    review = host_approval.status(registry, host, "test-user", identifier)
    receipt = {"version": 1, "decision": "approve", "host": host, "user": "test-user", "scope": scope,
               "proposal_id": identifier, "nonce": str(uuid4()), "proposal_sha256": review["proposal_sha256"],
               "diff_sha256": review["diff_sha256"], "expires_at": int(host_approval.utc_now().timestamp()) + 60}
    return registry, key, receipt, target


def signed(key, receipt):
    payload = json.dumps(receipt).encode("utf-8")
    return {"payload": base64.b64encode(payload), "signature": base64.b64encode(key.sign(payload))}


@pytest.mark.parametrize("change", [
    {"user": "other-user"}, {"scope": "other-project"},
    {"proposal_sha256": "0" * 64}, {"diff_sha256": "0" * 64}, {"expires_at": 1},
    {"decision": "refuse"},
])
def test_refuses_a_receipt_outside_the_exact_review(host_case, change):
    registry, key, receipt, target = host_case
    with pytest.raises(ProjectError):
        host_approval.consume(registry, signed(key, {**receipt, **change}))
    assert target.read_bytes() == b"VALUE = 1\n"


def test_refuses_wrong_key_and_revoked_host(host_case):
    registry, key, receipt, target = host_case
    with pytest.raises(ProjectError):
        host_approval.consume(registry, signed(Ed25519PrivateKey.generate(), receipt))
    registry.write_text("{}", encoding="utf-8")
    with pytest.raises(ProjectError):
        host_approval.consume(registry, signed(key, receipt))
    assert target.read_bytes() == b"VALUE = 1\n"


def test_refuses_a_receipt_for_the_other_host(host_case):
    registry, key, receipt, target = host_case
    other_host = "akasha-os" if receipt["host"] == "akasha" else "akasha"
    with pytest.raises(ProjectError):
        host_approval.consume(registry, signed(key, {**receipt, "host": other_host}))
    assert target.read_bytes() == b"VALUE = 1\n"


@pytest.mark.skipif(sys.platform != "win32", reason="The native replacement path targets Windows.")
@pytest.mark.parametrize("reuse_receipt", [True, False])
def test_applies_once_and_reports_status_after_disconnect(host_case, reuse_receipt):
    registry, key, receipt, target = host_case
    second = receipt if reuse_receipt else {**receipt, "nonce": str(uuid4())}

    def attempt(candidate):
        try:
            return host_approval.consume(registry, signed(key, candidate))["status"]
        except ProjectError:
            return "refused"

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(attempt, (receipt, second))) == ["applied", "refused"]
    assert target.read_bytes() == b"VALUE = 2\n"
    assert host_approval.status(registry, receipt["host"], "test-user", receipt["proposal_id"])["status"] == "applied"


def test_never_overwrites_a_changed_target(host_case):
    registry, key, receipt, target = host_case
    target.write_bytes(b"VALUE = 3\n")
    with pytest.raises(ProjectError):
        host_approval.consume(registry, signed(key, receipt))
    assert target.read_bytes() == b"VALUE = 3\n"


def test_changed_verdict_and_stale_status(host_case):
    registry, key, receipt, target = host_case
    target.write_bytes(b"VALUE = 4\n")
    assert host_approval.status(registry, receipt["host"], "test-user", receipt["proposal_id"])["status"] == "stale_target"
    target.write_bytes(b"VALUE = 1\n")
    report = registry.parent / "runs" / "projects" / receipt["proposal_id"] / "report.json"
    changed = json.loads(report.read_bytes())
    changed["validation"]["guest_exit_code"] = 0x4714
    report.write_text(json.dumps(changed))
    with pytest.raises(ProjectError):
        host_approval.consume(registry, signed(key, receipt))
    assert target.read_bytes() == b"VALUE = 1\n"


@pytest.mark.skipif(sys.platform != "win32", reason="Native replacement")
@pytest.mark.parametrize("event", ["revoke", "edit"])
def test_changed_during_checkpoint(host_case, monkeypatch, event):
    registry, key, receipt, target = host_case
    mark = project.mark_application

    def interrupt(folder, action, state):
        mark(folder, action, state)
        if state == "applying":
            if event == "revoke":
                registry.write_text("{}")
            else:
                target.write_bytes(b"VALUE = 9\n")

    monkeypatch.setattr(project, "mark_application", interrupt)
    with pytest.raises(ProjectError):
        host_approval.consume(registry, signed(key, receipt))
    assert target.read_bytes() == (b"VALUE = 1\n" if event == "revoke" else b"VALUE = 9\n")


def test_proposal_checkpoint_is_exclusive_across_temp_directories(tmp_path):
    project.mark_application(tmp_path, "same", "applying")
    with pytest.raises(ProjectError):
        project.mark_application(tmp_path, "same", "applying")
    project.mark_application(tmp_path, "same", "applied")
    with pytest.raises(ProjectError):
        project.mark_application(tmp_path, "same", "applying")
    assert project.application_state(tmp_path, "same") == "applied"
