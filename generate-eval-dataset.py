#!/usr/bin/env python3
"""Run harness-tests.json and write a Bedrock Evaluations JSONL dataset.

When USE_BEDROCK_MANTLE=true, invokes via Mantle using BEDROCK_MODEL_ID.
Otherwise uses AgentCore harness with BEDROCK_MODEL_ID (default Nova Pro).
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

from agentcore_common import MODEL_ID, REGION, invoke_harness, require_config, use_bedrock_mantle


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tests-json", required=True, help="Path to harness-tests.json")
    parser.add_argument("--model-identifier", default="my-support-chatbot")
    parser.add_argument("--out-jsonl", default="output_eval_dataset.jsonl")
    parser.add_argument("--region", default=REGION)
    args = parser.parse_args()

    config = require_config("harness_arn", "gateway_arn")
    suite = json.loads(Path(args.tests_json).read_text(encoding="utf-8"))
    tests = suite["tests"]

    out_path = Path(args.out_jsonl)
    n_ok = 0

    with out_path.open("w", encoding="utf-8") as handle:
        for test in tests:
            test_id = test["id"]
            reference = test.get("expected", "")
            prompt = test.get("prompt", "")
            if not isinstance(prompt, str):
                prompt = json.dumps(prompt)

            try:
                result = invoke_harness(
                    prompt,
                    runtime_session_id=str(uuid.uuid4()),
                    config=config,
                )
                if result["errors"]:
                    response_text = f"[HARNESS_ERROR] {'; '.join(result['errors'])}"
                else:
                    response_text = result["text"]
                    n_ok += 1
                if result["tools"]:
                    print(f"{test_id}: tools={result['tools']}", file=sys.stderr)
            except Exception as exc:
                print(exc, file=sys.stderr)
                response_text = f"[HARNESS_ERROR] {type(exc).__name__}: {exc}"

            record = {
                "prompt": prompt,
                "referenceResponse": reference,
                "modelResponses": [
                    {
                        "response": response_text,
                        "modelIdentifier": args.model_identifier,
                    }
                ],
            }
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            print(f"{test_id}: wrote eval line", file=sys.stderr)

    endpoint = "bedrock-mantle" if use_bedrock_mantle() else "bedrock-agentcore"
    print(
        f"\nWrote {len(tests)} JSONL lines to {out_path} "
        f"({n_ok} harness calls succeeded, model={MODEL_ID}, endpoint={endpoint}).",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
