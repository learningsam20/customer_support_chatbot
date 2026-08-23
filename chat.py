#!/usr/bin/env python3
"""Interactive terminal client for one fresh harness conversation.

Each run starts a new runtimeSessionId so turns in this session stay
together, but they do not leak into the next chat.py process.
"""
from __future__ import annotations

import argparse
import sys
import uuid

from agentcore_common import (
    REGION,
    invoke_harness,
    load_config,
    require_config,
    use_bedrock_mantle,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default=REGION)
    args = parser.parse_args()

    if use_bedrock_mantle():
        config = load_config()
        if not config.get("lambda_function_arn") or not config.get("knowledge_base_id"):
            raise SystemExit(
                "Mantle mode needs lambda_function_arn and knowledge_base_id in "
                "agentcore_config.json (deploy tool + standout stacks first)."
            )
        endpoint = "bedrock-mantle"
    else:
        config = require_config("harness_arn", "gateway_arn")
        endpoint = "bedrock-agentcore"

    session_id = str(uuid.uuid4())
    print(f"New conversation ({session_id}) via {endpoint}. Type /quit to exit.\n")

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
        seen_tools = set()

        def on_text(chunk: str) -> None:
            sys.stdout.write(chunk)
            sys.stdout.flush()

        def on_tool(name: str) -> None:
            if name not in seen_tools:
                seen_tools.add(name)
                sys.stdout.write(f"\n[tool call] {name}\n")
                sys.stdout.flush()

        result = invoke_harness(
            user,
            runtime_session_id=session_id,
            config=config,
            on_text=on_text,
            on_tool=on_tool,
        )
        if result["errors"]:
            print(f"\n[error] {'; '.join(result['errors'])}")
        elif not result["text"]:
            print()
        else:
            print()


if __name__ == "__main__":
    main()
