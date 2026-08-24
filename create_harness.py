#!/usr/bin/env python3
"""Update the CloudFormation-created harness from system_prompt.txt.

The harness resource itself is created only by cloudformation-standout.yaml.
Re-run this after every prompt change. It never calls create_harness.
"""
from __future__ import annotations

import argparse

from botocore.exceptions import ClientError

from agentcore_common import (
    HARNESS_NAME,
    MODEL_ID,
    REGION,
    STANDOUT_STACK_NAME,
    bedrock_model,
    client,
    find_harness,
    harness_tools,
    load_config,
    render_system_prompt,
    require_config,
    retry_on_iam_delay,
    save_config,
    stack_exists,
    unwrap_resource,
    use_bedrock_mantle,
    wait_until,
)


def _wait_ready(control, harness_id: str) -> dict:
    def describe():
        return unwrap_resource(control.get_harness(harnessId=harness_id), "harness")

    return wait_until(
        describe,
        is_done=lambda harness: harness.get("status") == "READY",
        is_failed=lambda harness: harness.get("status") in {"CREATE_FAILED", "UPDATE_FAILED"},
        description="harness",
        timeout_seconds=360,
        interval_seconds=8,
    )


def _harness_kwargs(config: dict, prompt: str) -> dict:
    return {
        "executionRoleArn": config["harness_role_arn"],
        "model": bedrock_model(),
        "systemPrompt": [{"text": prompt}],
        "tools": harness_tools(config["gateway_arn"]),
        "maxIterations": 12,
        "timeoutSeconds": 120,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default=REGION)
    args = parser.parse_args()

    if not stack_exists(STANDOUT_STACK_NAME, args.region) and not load_config().get("harness_id"):
        raise SystemExit(
            f"The harness is created by {STANDOUT_STACK_NAME}. "
            "Deploy it with: python deploy.py --stack standout"
        )

    config = require_config("gateway_arn", "harness_role_arn")
    prompt = render_system_prompt()
    control = client("bedrock-agentcore-control", args.region)

    existing = None
    if config.get("harness_id"):
        try:
            existing = unwrap_resource(
                control.get_harness(harnessId=config["harness_id"]),
                "harness",
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") not in {
                "ResourceNotFoundException",
                "ResourceNotFound",
            }:
                raise
    if existing is None:
        existing = find_harness(control, HARNESS_NAME)
    if existing is None:
        raise SystemExit(
            f"Harness {HARNESS_NAME!r} was not found. "
            "It must be created by cloudformation-standout.yaml — "
            "run: python deploy.py --stack standout && python setup_standout.py"
        )

    harness_id = existing["harnessId"]
    provider = "bedrock-mantle" if use_bedrock_mantle() else "bedrock-runtime"
    print(
        f"Updating harness {harness_id} ({existing.get('status')}) "
        f"with {MODEL_ID} via {provider}"
    )
    kwargs = _harness_kwargs(config, prompt)

    def update():
        return control.update_harness(harnessId=harness_id, **kwargs)

    retry_on_iam_delay(update, description="update_harness")
    harness = _wait_ready(control, harness_id)
    save_config(
        {
            "region": args.region,
            "harness_id": harness["harnessId"],
            "harness_arn": harness.get("arn") or harness.get("harnessArn"),
            "harness_name": harness.get("harnessName", HARNESS_NAME),
        }
    )
    print(f"Harness READY: {harness.get('arn') or harness.get('harnessArn')}")


if __name__ == "__main__":
    try:
        main()
    except ClientError as exc:
        raise SystemExit(f"AWS error: {exc}") from exc
