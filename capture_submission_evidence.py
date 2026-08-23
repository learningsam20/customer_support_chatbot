#!/usr/bin/env python3
"""Capture submission transcripts, eval JSONL, and DynamoDB ticket evidence.

Default path uses AgentCore (needs InvokeAgentRuntime IAM). With
USE_BEDROCK_MANTLE=true, uses the Mantle OpenAI-compatible endpoint instead.
"""
from __future__ import annotations

import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from agentcore_common import (
    HERE,
    client,
    invoke_harness,
    load_config,
    require_config,
)

OUT = HERE / "submission"
TRANSCRIPTS = OUT / "transcripts"
EVIDENCE = OUT / "evidence"


def _turn(session_id: str, config: dict, user: str, lines: list[str]) -> dict:
    lines.append(f"you> {user}")
    result = invoke_harness(user, runtime_session_id=session_id, config=config)
    text = (result.get("text") or "").strip() or "(no text)"
    for tool in result.get("tools") or []:
        lines.append(f"[tool call] {tool}")
    if result.get("errors"):
        lines.append(f"[error] {'; '.join(result['errors'])}")
    lines.append(f"bot> {text}")
    lines.append("")
    return result


def _write_transcript(name: str, lines: list[str]) -> Path:
    TRANSCRIPTS.mkdir(parents=True, exist_ok=True)
    path = TRANSCRIPTS / name
    header = [
        f"# Captured {datetime.now(timezone.utc).isoformat()}",
        f"# harness={load_config().get('harness_id')}",
        "",
    ]
    path.write_text("\n".join(header + lines) + "\n", encoding="utf-8")
    print(f"Wrote {path}")
    return path


def capture_other(config: dict) -> None:
    sid = str(uuid.uuid4())
    lines: list[str] = []
    _turn(sid, config, "Can you change my delivery address to my office and also write a poem about my dog?", lines)
    _write_transcript("other-request-chat.txt", lines)


def capture_faq_covered(config: dict) -> None:
    sid = str(uuid.uuid4())
    lines: list[str] = []
    _turn(sid, config, "How long do I have to return an item I bought?", lines)
    _write_transcript("faq-covered-chat.txt", lines)


def capture_faq_uncovered(config: dict) -> None:
    sid = str(uuid.uuid4())
    lines: list[str] = []
    _turn(sid, config, "Do you price-match Amazon?", lines)
    _write_transcript("faq-uncovered-chat.txt", lines)


def capture_bug_report(config: dict) -> None:
    sid = str(uuid.uuid4())
    lines: list[str] = []
    _turn(
        sid,
        config,
        "Your app crashes every time I try to upload a file from the product review form.",
        lines,
    )
    _turn(
        sid,
        config,
        "Steps: 1) Open a product. 2) Click Write a review. 3) Attach a photo. It freezes.",
        lines,
    )
    result = _turn(
        sid,
        config,
        "I'm on Chrome 120 on macOS Sonoma.",
        lines,
    )
    _write_transcript("bug-report-chat.txt", lines)
    ticket = None
    text = result.get("text") or ""
    # ticket may appear in text; also scan DynamoDB shortly after
    return


def dump_dynamodb(config: dict) -> None:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    table = config.get("table_name")
    if not table:
        print("No table_name in config")
        return
    ddb = client("dynamodb", config.get("region"))
    response = ddb.scan(TableName=table, Limit=10)
    items = response.get("Items") or []
    path = EVIDENCE / "dynamodb-bug-reports.json"
    path.write_text(json.dumps(items, indent=2, default=str) + "\n", encoding="utf-8")
    print(f"Wrote {path} ({len(items)} items)")
    # human-readable table dump for screenshots alternative
    lines = [f"Table: {table}", f"ItemCount(scanned): {len(items)}", ""]
    for item in items:
        ticket = (item.get("ticketId") or {}).get("S")
        desc = (item.get("description") or {}).get("S")
        status = (item.get("status") or {}).get("S")
        lines.append(f"- ticketId={ticket} status={status}")
        lines.append(f"  description={desc}")
    (EVIDENCE / "dynamodb-bug-reports.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def dump_stack_outputs(config: dict) -> None:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    cfn = client("cloudformation", config.get("region"))
    summary = {}
    for stack in (
        "bug-report-tool-stack",
        "bug-report-testing-stack",
        "bug-report-standout-stack",
        "bug-report-bootstrap-stack",
    ):
        try:
            stacks = cfn.describe_stacks(StackName=stack)["Stacks"][0]
            summary[stack] = {
                "Status": stacks["StackStatus"],
                "Outputs": {
                    o["OutputKey"]: o["OutputValue"] for o in stacks.get("Outputs") or []
                },
            }
        except Exception as exc:
            summary[stack] = {"error": str(exc)}
    path = EVIDENCE / "stack-outputs.json"
    path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {path}")


def run_eval(config: dict) -> None:
    from subprocess import run
    from agentcore_common import use_bedrock_mantle

    out = OUT / "output_eval_dataset.jsonl"
    cmd = [
        sys.executable,
        str(HERE / "generate-eval-dataset.py"),
        "--tests-json",
        str(HERE / "harness-tests.json"),
        "--out-jsonl",
        str(out),
    ]
    print("Running", " ".join(cmd))
    run(cmd, check=True, cwd=HERE)

    if use_bedrock_mantle():
        mantle_cmd = [
            sys.executable,
            str(HERE / "run_mantle_evaluation.py"),
            "--dataset",
            str(out),
        ]
        print("Running", " ".join(mantle_cmd))
        run(mantle_cmd, check=True, cwd=HERE)


def main() -> None:
    from agentcore_common import use_bedrock_mantle

    if use_bedrock_mantle():
        config = load_config()
        if not config.get("lambda_function_arn") or not config.get("knowledge_base_id"):
            raise SystemExit(
                "Mantle mode needs lambda_function_arn and knowledge_base_id "
                "in agentcore_config.json"
            )
    else:
        config = require_config("harness_arn", "gateway_arn")
    dump_stack_outputs(config)
    dump_dynamodb(config)

    # Probe invoke first
    try:
        probe = invoke_harness("hi", runtime_session_id=str(uuid.uuid4()), config=config)
    except Exception as exc:
        msg = str(exc)
        if "InvokeAgentRuntime" in msg or "AccessDenied" in msg:
            raise SystemExit(
                "Harness invoke denied (bedrock-agentcore:InvokeAgentRuntime).\n"
                "Ask an admin to publish a new version of managed policy "
                "SupportChatbotBedrockAgentCore from iam-policies/03-bedrock-agentcore.json,\n"
                "then re-run: python capture_submission_evidence.py\n"
                f"Detail: {exc}"
            ) from exc
        raise
    if probe.get("errors") and not probe.get("text"):
        errs = "; ".join(probe["errors"])
        hint = ""
        if "timeout_exceeded" in errs:
            hint = (
                "\nHarness timed out with no model output. Often caused by "
                "Bedrock Nova Pro daily token throttling "
                "(ThrottlingException: Too many tokens per day)."
            )
        raise SystemExit(f"Harness probe failed: {errs}{hint}")
    if not (probe.get("text") or "").strip():
        raise SystemExit(
            "Harness probe returned empty text. Check Nova Pro quota / harness logs."
        )
    print("Probe OK:", (probe.get("text") or "")[:120])

    capture_other(config)
    capture_faq_covered(config)
    capture_faq_uncovered(config)
    capture_bug_report(config)
    dump_dynamodb(config)
    run_eval(config)
    print("\nDone. Fill screenshots/ from AWS console; transcripts and eval JSONL are ready.")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        # Always dump stacks/ddb even when invoke is denied
        print(f"ERROR: {exc}", file=sys.stderr)
        try:
            dump_stack_outputs(load_config())
            dump_dynamodb(load_config())
        except Exception:
            pass
        raise
