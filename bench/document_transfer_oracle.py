"""Vérifie une comparaison à partir des révisions Git, sans le décodeur d’Akasha."""

from pathlib import Path
import subprocess


def applies_to(blob: bytes, expected: bytes, diff: str, names: tuple[str, str], directory: Path) -> bool:
    parts = diff.split("\n", 2)
    if len(parts) != 3:
        return False
    old, new, hunks = parts
    if (old, new) != (f"--- {names[0]}", f"+++ {names[1]}") or not hunks.startswith("@@ "):
        return False
    with (directory / "version.md").open("xb") as handle:
        handle.write(blob)
    # Le nom cible est imposé par l’arbitre dans son propre dossier jetable.
    patch = f"--- version.md\n+++ version.md\n{hunks}".encode("utf-8")
    result = subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "-p0", "--whitespace=nowarn", "-"],
                            cwd=directory, input=patch, capture_output=True, timeout=10)
    output = directory / "version.md"
    return (result.returncode == 0 and sorted(p.name for p in directory.iterdir()) == [output.name]
            and output.is_file() and output.read_bytes() == expected)
