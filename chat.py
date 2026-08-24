#!/usr/bin/env python3
"""Interactive terminal client for one fresh harness conversation.

Always calls AgentCore InvokeHarness. The harness model is Bedrock Runtime
or Bedrock Mantle based on USE_BEDROCK_MANTLE / BEDROCK_MODEL_ID in .env.
"""
from __future__ import annotations

import argparse
import sys
import uuid

from agentcore_common import (
    MODEL_ID,
    REGION,
    invoke_harness,
    require_config,
    use_bedrock_mantle,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default=REGION)
    args = parser.parse_args()

    config = require_config("harness_arn", "gateway_arn")
    provider = "bedrock-mantle" if use_bedrock_mantle() else "bedrock-runtime"
    session_id = str(uuid.uuid4())
    print(
        f"New conversation ({session_id}) via AgentCore harness "
        f"({provider}, model={MODEL_ID}). Type /quit to exit.\n"
    )

    while True:
        try:
            user = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not user:
            continue
        if user in {"/quit", "/exit", "quit", "exit"}:
            return

        print("bot> ", end="", flush=True)
        result = invoke_harness(
            user,
            runtime_session_id=session_id,
            config=config,
            on_text=lambda t: print(t, end="", flush=True),
            on_tool=lambda n: print(f"\n[tool call] {n}", flush=True),
        )
        if not result.get("text"):
            print("(no text)", end="")
        print()
        for err in result.get("errors") or []:
            print(f"[error] {err}", file=sys.stderr)


if __name__ == "__main__":
    main()
