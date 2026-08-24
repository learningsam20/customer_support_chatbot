#!/usr/bin/env python3
"""Run harness-tests.json and write a Bedrock Evaluations JSONL dataset.

Always invokes the AgentCore harness. USE_BEDROCK_MANTLE selects Mantle vs
Bedrock Runtime for the harness model (BEDROCK_MODEL_ID).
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
    parser.add_argument(
        "--out-jsonl",
        default="submission/output_eval_dataset.jsonl",
        help="BYOI JSONL path (kept under submission/ so reviewers can find it)",
    )
    parser.add_argument("--region", default=REGION)
    args = parser.parse_args()

    config = require_config("harness_arn", "gateway_arn")
    suite = json.loads(Path(args.tests_json).read_text(encoding="utf-8"))
    tests = suite["tests"]

    out_path = Path(args.out_jsonl)
    n_ok = 0
    session_ids: dict[str, str] = {}

    with out_path.open("w", encoding="utf-8") as handle:
        for test in tests:
            test_id = test["id"]
            reference = test.get("expected", "")
            prompt = test.get("prompt", "")
            if not isinstance(prompt, str):
                prompt = json.dumps(prompt)
            session_id = str(uuid.uuid4())

            try:
                result = invoke_harness(
                    prompt,
                    runtime_session_id=session_id,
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

            session_ids[test_id] = session_id
            record = {
                "prompt": prompt,
                "referenceResponse": reference,
                "modelResponses": [
                    {
                        "response": response_text,
                        "modelIdentifier": args.model_identifier,
                    }
                ],
                "sessionId": session_id,
            }
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            print(f"{test_id}: wrote eval line", file=sys.stderr)

    provider = "bedrock-mantle" if use_bedrock_mantle() else "bedrock-runtime"
    ids_path = out_path.with_suffix(".session-ids.json")
    ids_path.write_text(json.dumps(session_ids, indent=2) + "\n", encoding="utf-8")
    print(
        f"\nWrote {len(tests)} JSONL lines to {out_path} "
        f"({n_ok} harness calls succeeded, model={MODEL_ID}, "
        f"endpoint=bedrock-agentcore/{provider}).",
        file=sys.stderr,
    )
    print(f"Wrote session-id map to {ids_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
