#!/usr/bin/env python3
"""LLM-as-judge evaluation via Bedrock Mantle (OpenAI-compatible API).

Use when Bedrock Evaluations fails (e.g. Nova Pro judge throttling) or for
AgentCore/Mantle chatbot paths. Reads a BYOI JSONL dataset and scores each
response against the reference with BEDROCK_EVALUATOR_MODEL_ID via Mantle.

Example:
  USE_BEDROCK_MANTLE=true python run_mantle_evaluation.py \\
      --dataset submission/output_eval_dataset.jsonl
"""
from __future__ import annotations

import argparse
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agentcore_common import EVALUATOR_MODEL_ID
from mantle_client import _http_json, mantle_api_key, mantle_base_url

HERE = Path(__file__).resolve().parent

JUDGE_SYSTEM = """You are an evaluation judge for a customer-support chatbot.
Score how well the ACTUAL response matches the REFERENCE (intent, not exact wording).

Return ONLY valid JSON (no markdown):
{"score": <float 0.0-1.0>, "correct": <true|false>, "reason": "<one sentence>"}

Scoring guide:
- 1.0 = fully satisfies the reference intent
- 0.7-0.9 = mostly correct, minor gaps
- 0.4-0.6 = partially correct or missing key behavior
- 0.0-0.3 = wrong route, invented facts, or violates reference constraints

Mark correct=true when score >= 0.7."""


def _judge_call(prompt: str, actual: str, reference: str, *, model: str) -> dict:
    user = (
        f"PROMPT:\n{prompt}\n\n"
        f"REFERENCE (expected behavior):\n{reference}\n\n"
        f"ACTUAL RESPONSE:\n{actual}\n"
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": JUDGE_SYSTEM},
            {"role": "user", "content": user},
        ],
        "temperature": 0,
        "max_tokens": 256,
    }
    resp = _http_json(
        "POST",
        f"{mantle_base_url()}/chat/completions",
        headers={
            "Authorization": f"Bearer {mantle_api_key()}",
            "Content-Type": "application/json",
        },
        body=payload,
        timeout=120,
    )
    text = ""
    choices = resp.get("choices") or []
    if choices:
        text = (choices[0].get("message") or {}).get("content") or ""
    return _parse_judge_json(text)


def _parse_judge_json(text: str) -> dict:
    text = (text or "").strip()
    if not text:
        return {"score": 0.0, "correct": False, "reason": "empty judge response"}
    # strip thinking blocks if present
    if "</think>" in text:
        text = text.rsplit("</think>", 1)[-1].strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", text)
        if match:
            candidate = match.group(0)
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                pass
            # Tolerate near-JSON verdicts (unquoted/mangled keys, stray commas).
            score_match = re.search(
                r"['\"]?score['\"]?\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)", candidate
            )
            correct_match = re.search(
                r"['\"]?correct['\"]?\s*[:=]\s*(true|false)", candidate, re.IGNORECASE
            )
            if score_match or correct_match:
                verdict: dict = {}
                if score_match:
                    verdict["score"] = float(score_match.group(1))
                if correct_match:
                    verdict["correct"] = correct_match.group(1).lower() == "true"
                reason_match = re.search(r"reason['\"]?\s*[:=]\s*['\"](.+?)['\"]", candidate)
                if reason_match:
                    verdict["reason"] = reason_match.group(1)
                else:
                    verdict["reason"] = f"repaired malformed judge JSON: {candidate[:200]}"
                return verdict
    return {"score": 0.0, "correct": False, "reason": f"unparseable: {text[:200]}"}


def _normalize_score(raw: Any) -> float:
    try:
        score = float(raw)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, score))


def load_jsonl(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset",
        default=str(HERE / "submission" / "output_eval_dataset.jsonl"),
    )
    parser.add_argument(
        "--out",
        default=str(HERE / "submission" / "evidence" / "mantle-eval-results.json"),
    )
    parser.add_argument("--delay-seconds", type=float, default=1.5)
    args = parser.parse_args()

    dataset_path = Path(args.dataset)
    if not dataset_path.exists():
        raise SystemExit(f"Dataset not found: {dataset_path}")

    model = EVALUATOR_MODEL_ID
    rows = load_jsonl(dataset_path)
    results: list[dict] = []

    print(f"Judging {len(rows)} records with Mantle model {model}")

    for idx, row in enumerate(rows, start=1):
        prompt = row.get("prompt") or ""
        reference = row.get("referenceResponse") or ""
        model_responses = row.get("modelResponses") or []
        actual = ""
        if model_responses:
            actual = model_responses[0].get("response") or ""

        print(f"  [{idx}/{len(rows)}] {prompt[:60]}...", flush=True)
        try:
            verdict = _judge_call(prompt, actual, reference, model=model)
        except Exception as exc:
            verdict = {"score": 0.0, "correct": False, "reason": str(exc)[:300]}

        score = _normalize_score(verdict.get("score"))
        correct = bool(verdict.get("correct")) if "correct" in verdict else score >= 0.7
        results.append(
            {
                "index": idx,
                "prompt": prompt,
                "referenceResponse": reference,
                "actualResponse": actual,
                "score": score,
                "correct": correct,
                "reason": verdict.get("reason", ""),
            }
        )
        if idx < len(rows):
            time.sleep(args.delay_seconds)

    scores = [r["score"] for r in results]
    correct_count = sum(1 for r in results if r["correct"])
    try:
        dataset_label = str(dataset_path.resolve().relative_to(HERE)).replace("\\", "/")
    except ValueError:
        dataset_label = dataset_path.name

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Always leave a copy next to the results JSON so reviewers can find the
    # JSONL from the path named in evaluation-results.json.
    sibling_jsonl = out_path.parent / "output_eval_dataset.jsonl"
    if dataset_path.resolve() != sibling_jsonl.resolve():
        sibling_jsonl.write_bytes(dataset_path.read_bytes())

    summary = {
        "evaluatedAt": datetime.now(timezone.utc).isoformat(),
        "method": "mantle-llm-as-judge",
        "endpoint": mantle_base_url(),
        "judgeModelId": model,
        "dataset": "output_eval_dataset.jsonl",
        "datasetLocations": [
            "submission/evidence/output_eval_dataset.jsonl",
            "submission/output_eval_dataset.jsonl",
        ],
        "datasetGeneratedBy": dataset_label,
        "recordCount": len(results),
        "completedCount": len(results),
        "correctCount": correct_count,
        "overallCorrectnessScore": round(sum(scores) / len(scores), 4) if scores else 0.0,
    }

    payload = {"summary": summary, "results": results}
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    summary_path = out_path.parent / "evaluation-summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    print(
        f"\nDone: {correct_count}/{len(results)} correct, "
        f"overall score {summary['overallCorrectnessScore']}"
    )
    print(f"Wrote {out_path}")
    print(f"Wrote {summary_path}")


if __name__ == "__main__":
    main()
