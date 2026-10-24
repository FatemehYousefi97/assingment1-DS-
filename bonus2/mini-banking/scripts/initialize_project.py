"""Create local config from samples safely; never reset account or log files.

Usage (from project root): python -m scripts.initialize_project
"""
from __future__ import annotations

from pathlib import Path
import argparse
import shutil

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_DIRS = ("server", "client", "config", "scripts", "tests", "data", "logs", "report")


def initialize(root: Path = ROOT) -> dict[str, str]:
    """Idempotently prepare folders and local configs, preserving existing data."""
    results = {}
    for dirname in REQUIRED_DIRS:
        (root / dirname).mkdir(parents=True, exist_ok=True)
    for component in ("server", "client"):
        example = root / "config" / f"{component}.example.env"
        destination = root / "config" / f"{component}.env"
        if not example.is_file():
            raise FileNotFoundError(f"Missing sample configuration: {example}")
        if destination.exists():
            results[str(destination.relative_to(root))] = "PRESERVED"
        else:
            shutil.copyfile(example, destination)
            results[str(destination.relative_to(root))] = "CREATED"
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Project root, used by unit tests")
    args = parser.parse_args()
    try:
        statuses = initialize(args.root)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"ERROR: {exc}\n")
    for path, status in statuses.items():
        print(f"[{status}] {path}")
    print("Local project structure ready. No database was created or reset.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
