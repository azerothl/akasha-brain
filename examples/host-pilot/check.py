from pathlib import Path

from value import VALUE

if VALUE != 2:
    raise SystemExit("Expected VALUE = 2")
if Path(__file__).with_name("context.txt").read_text(encoding="utf-8").strip() != "akasha-host-pilot":
    raise SystemExit("Unexpected project context")
