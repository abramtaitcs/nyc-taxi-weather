"""Task runner: one entry point that behaves the same on Windows, macOS and Linux.

    uv run python run.py all          load -> dbt build (models + tests) -> publish
    uv run python run.py dashboard    open the analytics page

It only chains commands you could type yourself; each one is printed before it runs.
It is not an orchestrator: no schedule, no retries across steps, no state.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON = sys.executable
DBT_ARGS = ["--project-dir", "transform", "--profiles-dir", "transform"]


def run(*command: str) -> None:
    print("\n$ " + " ".join(command), flush=True)
    subprocess.run(command, cwd=ROOT, check=True)


def tool(name: str) -> str:
    """Find a command-line tool installed in the same environment as this interpreter."""
    scripts = Path(PYTHON).parent
    return shutil.which(name, path=os.pathsep.join([str(scripts), os.environ.get("PATH", "")])) or name


def load(extra: list[str]) -> None:
    run(PYTHON, "-m", "el.load", *extra)


def build() -> None:
    run(tool("dbt"), "build", *DBT_ARGS)


def publish() -> None:
    run(PYTHON, "-m", "el.publish")


TASKS = {
    "all": "load, build and publish",
    "load": "pull the three sources and load bronze (accepts --start YYYY-MM --months N --force)",
    "build": "dbt build: seeds, models, data tests and unit tests",
    "publish": "export the small gold extract the page reads",
    "profile": "print the data-quality findings for the trip data",
    "intensity": "print how the change in trips depends on how hard it rains or snows",
    "docs": "generate the dbt documentation site",
    "dashboard": "open the analytics page in a browser",
    "smoke": "offline end-to-end run on synthetic data with planted bad records",
    "v2-check": "check that the project parses under dbt v2",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("task", choices=TASKS, help="; ".join(f"{name}: {text}" for name, text in TASKS.items()))
    args, extra = parser.parse_known_args()

    if args.task == "all":
        load(extra)
        build()
        publish()
    elif args.task == "load":
        load(extra)
    elif args.task == "build":
        build()
    elif args.task == "publish":
        publish()
    elif args.task == "profile":
        run(tool("dbt"), "show", "--select", "dq_trips_profile", "--limit", "100", *DBT_ARGS)
    elif args.task == "intensity":
        run(tool("dbt"), "show", "--select", "weather_intensity", "--limit", "100", *DBT_ARGS)
    elif args.task == "docs":
        run(tool("dbt"), "docs", "generate", *DBT_ARGS)
        print("\nOpen the site with: uv run dbt docs serve --project-dir transform --profiles-dir transform")
    elif args.task == "dashboard":
        run(tool("streamlit"), "run", "app/dashboard.py")
    elif args.task == "smoke":
        run(PYTHON, "tests/smoke.py")
    elif args.task == "v2-check":
        run(tool("dbt"), "parse", "--use-v2-parser", *DBT_ARGS)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
