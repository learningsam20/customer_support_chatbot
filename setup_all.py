#!/usr/bin/env python3
"""One-command setup: CloudFormation stacks, FAQ ingest, Lambda smoke test, prompt.

Uses the default AWS CLI credential chain throughout. Gateway, harness,
guardrail, and knowledge-base resources are created only by CloudFormation.
After this finishes, run: python chat.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _run(script: str, extra: list[str] | None = None) -> None:
    cmd = [sys.executable, str(HERE / script), *(extra or [])]
    print("\n==>", " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=HERE)


def main() -> None:
    from agentcore_common import print_caller_identity

    print_caller_identity()
    _run("deploy.py")
    _run("setup_standout.py")
    _run("test_lambda.py")
    _run("create_harness.py")
    _run("enable_agentcore_observability.py")
    print("\nSetup complete. Next: python chat.py")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
