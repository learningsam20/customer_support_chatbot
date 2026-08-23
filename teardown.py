#!/usr/bin/env python3
"""Tear down leftover AgentCore resources, then the CloudFormation stacks.

The standout stack owns the gateway, harness, guardrail, and knowledge base.
cleanup_agentcore.py is a no-op while that stack exists.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> None:
    for script in ("cleanup_agentcore.py", "cleanup_stacks.py"):
        cmd = [sys.executable, str(HERE / script)]
        print("\n==>", " ".join(cmd))
        subprocess.run(cmd, check=True, cwd=HERE)
    print("\nTeardown complete.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
