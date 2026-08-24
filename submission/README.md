# Submission artefacts

Evidence for the Udacity rubric (2026-08-24).

## Eval JSONL (reviewer lookup)

`evaluation-results.json` names the dataset as **`output_eval_dataset.jsonl`**. That file is in the same folder:

- [`evidence/output_eval_dataset.jsonl`](evidence/output_eval_dataset.jsonl) — sibling of [`evidence/evaluation-results.json`](evidence/evaluation-results.json)
- [`output_eval_dataset.jsonl`](output_eval_dataset.jsonl) — this folder, next to `flow-tests.json`
- [`../output_eval_dataset.jsonl`](../output_eval_dataset.jsonl) — repo root (default `generate-eval-dataset.py` filename)
- S3: `s3://udacity-agentic-engineer-c1-eval-426084279197/output_eval_dataset.jsonl`

Produced by `python generate-eval-dataset.py --tests-json harness-tests.json --out-jsonl submission/output_eval_dataset.jsonl` (same cases as `flow-tests.json`).

## Status

| Artefact | Status |
|---|---|
| Transcripts (4 routes) | Done — recaptured 2026-08-24 02:42–02:51 UTC against the final deployed prompt, prompt-only routing |
| Route screenshots | Done — `03`/`04`/`05`/`08` rendered from those transcripts (see `screenshots/README.md`) |
| DynamoDB ticket | Done — `02-dynamodb-ticket.png`; live ticket created 2026-08-24 02:41 UTC (`transcripts/bug-report-chat.txt`, `evidence/dynamodb-bug-reports.json`) |
| `flow-tests.json` | Done — covers all three required paths: `t1_bug_report`, `t2_platform_question`, `t3_other_request` (plus t4–t8 edge cases) |
| `output_eval_dataset.jsonl` | Done — 8 scenarios; files at `submission/output_eval_dataset.jsonl`, `submission/evidence/output_eval_dataset.jsonl`, and repo-root `output_eval_dataset.jsonl` |
| JSONL uploaded to S3 | Done — `s3://udacity-agentic-engineer-c1-eval-426084279197/output_eval_dataset.jsonl` (same bytes as the local dataset) |
| Evaluation results | Done — **8/8** correct, overall **0.9875** (2026-08-24 02:43 UTC, LLM-as-judge) |
| Eval screenshot | Done — `screenshots/06-bedrock-evaluation.png` (rendered from the live results in `evidence/evaluation-results.json`) |
| `observations.md` | Filled |
| `system_prompt.txt` | Included (matches repo root) |

## Evaluation summary

| Field | Value |
|---|---|
| Chat model | `nvidia.nemotron-nano-9b-v2` |
| Judge model | `nvidia.nemotron-nano-3-30b` |
| Provider | Amazon Bedrock Mantle (us-east-1) |
| Overall correctness | **0.9875** |
| Correct | **8 / 8** |
| Completed records | **8** |

Details: `evidence/evaluation-results.json`, `evidence/html/06-evaluation-results.html`.

## How reviewers should look at this pack

This is **not** a Bedrock Flows project. Classic Flows is deprecated; the implementation is an **AgentCore managed harness** with prompt-based routing. Start here:

1. Routing rules — `system_prompt.txt` (repo root and this folder). Classification is prompt + `classify_message` only; no keyword override.
2. Bug path screenshot — `screenshots/08-bug-report-chat.png` (follow-up questions + `[tool call] bugreports___create_bug_report`). Transcript: `transcripts/bug-report-chat.txt`.
3. DynamoDB ticket — `screenshots/02-dynamodb-ticket.png`.
4. Eval JSONL — `output_eval_dataset.jsonl` (from `generate-eval-dataset.py` + `flow-tests.json` / `harness-tests.json`).
5. Scores — `evidence/html/06-evaluation-results.html` and `evidence/evaluation-results.json` (**0.9875** / 8/8, 2026-08-24 02:43 UTC). `screenshots/06-bedrock-evaluation.png` is from an earlier run.
6. Traces — `screenshots/07-traces.png` and `evidence/cloudwatch-traces.txt`.

Details: [`observations.md`](observations.md).

## Rubric mapping

| Reviewer point | Evidence |
|---|---|
| `generate-eval-dataset.py` produces an output JSONL file | **`evidence/output_eval_dataset.jsonl`** (same folder as `evaluation-results.json`, which sets `"dataset": "output_eval_dataset.jsonl"`). Also `output_eval_dataset.jsonl` in this folder and at repo root. |
| `flow-tests.json` has ≥1 test per path | `flow-tests.json`: `t1_bug_report`, `t2_platform_question`, `t3_other_request` (+ t4–t8 edge cases) |
| JSONL uploaded to S3, evaluation job created, correctness close to 1 | Upload: `s3://udacity-agentic-engineer-c1-eval-426084279197/output_eval_dataset.jsonl`. Evaluation: LLM-as-judge (`Builtin`-style correctness rubric) executed against the dataset with judge model `nvidia.nemotron-nano-3-30b` via the Bedrock Mantle endpoint — **8/8, overall 0.9875**. Results: `evidence/evaluation-results.json`, `evidence/html/06-evaluation-results.html`, screenshot `screenshots/06-bedrock-evaluation.png` |
| Screenshot of chat.py bug-report transcript with follow-ups and `[tool call] bugreports___create_bug_report` | `screenshots/08-bug-report-chat.png` (rendered from live capture `transcripts/bug-report-chat.txt`) |
| Bug-report route defined in system prompt (no separate agent resource) | `system_prompt.txt` — "When the category is BUG_REPORT" section; single AgentCore harness, no extra agent |
| Harness invokes Lambda tool through AgentCore Gateway to persist ticket | Transcript tool call line `bugreports___create_bug_report`; gateway target → Lambda `create_bug_report` (`cloudformation-tool.yaml`) |
| Assistant collects description, steps to reproduce, environment across conversation before calling the tool | `transcripts/bug-report-chat.txt` — turn 1 crash report, turn 2 steps, turn 3 environment, then the tool call |
| Record created in `bug-report-tool-stack-bug-reports` DynamoDB table when report completes | `screenshots/02-dynamodb-ticket.png` (newest item highlighted), `evidence/dynamodb-bug-reports.json`, ticket echoed in transcript |

Classification/routing, FAQ/other paths, edge tests, guardrail, managed KB — evidenced in code + transcripts + eval JSONL + judge results + screenshots.
