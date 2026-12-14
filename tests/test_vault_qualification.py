from subprocess import CompletedProcess

from bench import run_conversation_vault as qualification


def test_native_vault_refusal_is_reported_as_blocked(tmp_path, monkeypatch):
    def seal(command, *, check):
        assert command[command.index("--stage") + 1] == "seal"
        assert not check
        return CompletedProcess(command, qualification.BLOCKED_SEAL)

    def never_backup(*args, **kwargs):
        raise AssertionError("A blocked native seal must stop the qualification.")

    monkeypatch.setattr(qualification.subprocess, "run", seal)
    monkeypatch.setattr(qualification, "backup", never_backup)
    assert qualification.run(tmp_path) == {
        "status": "blocked", "platform": "Windows", "stage": "desktop_seal",
        "reason": "native_vault_did_not_create_entry",
    }
