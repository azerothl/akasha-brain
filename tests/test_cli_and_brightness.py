from dataclasses import replace
from hashlib import sha256
import os
from zipfile import ZipFile

import pytest

from akasha_brain import cli_install, monitor_brightness


@pytest.mark.skipif(os.name != "nt", reason="Installation portable Windows")
def test_installation_approval_integrity_retry_and_existing_file(tmp_path, monkeypatch):
    archive = tmp_path / "fixture.zip"
    release = cli_install.RELEASE
    with ZipFile(archive, "w") as bundle:
        bundle.writestr(release.member, b"fixture-verified-program")
        bundle.writestr("../outside.txt", b"ignored")
    release = replace(release, sha256=sha256(archive.read_bytes()).hexdigest())
    destination = tmp_path / "cache"
    token = cli_install.plan(destination, release)["approval_sha256"]
    calls = []
    monkeypatch.setattr(cli_install.platform, "machine", lambda: "AMD64")

    def version(command):
        assert command[0].read_bytes() == b"fixture-verified-program" and command[1] == "--version"
        calls.append(command)
        return (1, b"") if len(calls) == 1 else (0, f"ripgrep {release.version} (rev fixture)\n".encode())

    monkeypatch.setattr(cli_install, "run", version)
    with pytest.raises(ValueError, match="Accord"):
        cli_install.install(archive, destination, "", release=release)
    assert not destination.exists()
    with pytest.raises(ValueError, match="vérifiée"):
        cli_install.install(archive, destination, token, release=release)
    assert not (destination / "rg.exe").exists() and not list(destination.iterdir())
    assert cli_install.install(archive, destination, token, release=release)["status"] == "installed"
    assert cli_install.install(archive, destination, token, release=release)["status"] == "already_installed"
    assert not (tmp_path / "outside.txt").exists()
    archive.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="archive"):
        cli_install.install(archive, destination, token, release=release)


def test_brightness_refuses_stale_and_rolls_back_unverified_change():
    original = monitor_brightness.Monitor("monitor", 40, (10, 40, 60, 80))
    current = original
    calls = []

    def read():
        return current

    def wrong_level(instance, level):
        nonlocal current
        assert instance == "monitor"
        calls.append(level)
        current = replace(current, current=80 if level == 60 else level)

    def correct_level(instance, level):
        nonlocal current
        assert instance == "monitor"
        current = replace(current, current=level)

    preview = monitor_brightness.plan(original, 60)
    assert monitor_brightness.apply(60, "", read=read, change=wrong_level)["status"] == "denied"
    assert not calls
    current = replace(original, current=80)
    assert monitor_brightness.apply(60, preview["approval_sha256"], read=read, change=wrong_level)["status"] == "denied"
    current = original
    assert monitor_brightness.apply(60, preview["approval_sha256"], read=read,
                                    change=wrong_level, pause=lambda _: None)["status"] == "rolled_back"
    assert calls == [60, 40] and current == original
    assert monitor_brightness.apply(60, preview["approval_sha256"], read=read,
                                    change=correct_level)["status"] == "verified"
    assert current.current == 60
    with pytest.raises(ValueError):
        monitor_brightness.plan(current, 10)
