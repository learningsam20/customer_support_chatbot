#!/usr/bin/env python3
"""Invoke the bug-report Lambda the same way the AgentCore Gateway will.

The gateway (and the Lambda console test event in the README) send a plain
JSON object — not the Agents Classic messageVersion wrapper.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from agentcore_common import REGION, TOOL_STACK_NAME, client, load_config, stack_outputs, tool_stack_identity

SAMPLE_EVENT = {
    "description": "The checkout page crashes when I click the Pay button",
    "stepsToReproduce": "1. Add an item to the cart. 2. Go to checkout. 3. Click Pay.",
    "environment": "Chrome 120 on macOS Sonoma",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default=REGION)
    parser.add_argument(
        "--event-json",
        help="Path to a JSON event file. Defaults to the README sample payload.",
    )
    args = parser.parse_args()

    config = load_config()
    identity = tool_stack_identity(
        stack_outputs(config.get("tool_stack_name") or TOOL_STACK_NAME, args.region)
    )
    function_name = config.get("lambda_function_name") or identity["lambda_function_name"]
    table_name = config.get("table_name") or identity["table_name"]
    if not function_name:
        raise SystemExit("Could not find the Lambda function name. Deploy the tool stack first.")

    event = SAMPLE_EVENT
    if args.event_json:
        event = json.loads(Path(args.event_json).read_text(encoding="utf-8"))

    lambda_client = client("lambda", args.region)
    response = lambda_client.invoke(
        FunctionName=function_name,
        InvocationType="RequestResponse",
        Payload=json.dumps(event).encode("utf-8"),
    )
    payload = json.loads(response["Payload"].read().decode("utf-8"))
    print(json.dumps(payload, indent=2))
    if response.get("FunctionError"):
        raise SystemExit(f"Lambda reported FunctionError={response['FunctionError']}")
    if not payload.get("ticketId"):
        raise SystemExit("Lambda did not return a ticketId")
    print(f"OK — ticket {payload['ticketId']} should now be in {table_name}")


if __name__ == "__main__":
    main()
