# Submission artefacts

Evidence for the Udacity rubric (2026-08-23).

## Status

| Artefact | Status |
|---|---|
| Transcripts (4 routes) | Done — `transcripts/*-chat.txt` |
| Route screenshots | Done — `03`/`04`/`05`/`08` |
| DynamoDB ticket | Done — `02-dynamodb-ticket.png` |
| `output_eval_dataset.jsonl` | Done — 8 scenarios |
| Evaluation results | Done — **8/8** correct, overall **0.975** |
| Eval screenshot | Done — `screenshots/06-bedrock-evaluation.png` |
| `observations.md` | Filled |
| `system_prompt.txt` | Included |

## Evaluation summary

| Field | Value |
|---|---|
| Chat model | `nvidia.nemotron-nano-9b-v2` |
| Judge model | `nvidia.nemotron-nano-3-30b` |
| Provider | Amazon Bedrock Mantle (us-east-1) |
| Overall correctness | **0.975** |
| Correct | **8 / 8** |
| Completed records | **8** |

Details: `evidence/evaluation-results.json`, `evidence/html/06-evaluation-results.html`.

## Rubric mapping

Classification/routing, bug path, FAQ/other paths, edge tests, guardrail, managed KB — evidenced in code + transcripts + eval JSONL + judge results + screenshots.
