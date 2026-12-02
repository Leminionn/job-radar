import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

ROOT = Path(__file__).resolve().parents[1]


def fixture(name):
    import json

    return json.loads((ROOT / "tests" / "fixtures" / name).read_text(encoding="utf-8"))
