# Customer Support Chatbot

Amazon Bedrock **AgentCore** support agent for a fictional online shop. It classifies each message, files bug tickets, answers FAQ questions from a managed knowledge base, and hands off everything else to a human phone line.

Classic / legacy **Bedrock Flows** is not used (deprecated). Reviewers: see [`submission/observations.md`](submission/observations.md) for how this maps to the Flows-oriented rubric.

| | |
|---|---|
| **Region** | `us-east-1` |
| **Agent** | `support_chatbot` (AgentCore harness) |
| **Eval score** | **0.9875** overall · **8 / 8** correct |
| **Chat model** | `nvidia.nemotron-nano-9b-v2` |
| **Judge model** | `nvidia.nemotron-nano-3-30b` |
| **Provider** | Amazon Bedrock Mantle (`USE_BEDROCK_MANTLE=true`) |

---

## Contents

- [Summary](#summary)
- [Technology stack](#technology-stack)
- [Architecture](#architecture)
- [Setup](#setup)
- [Agent behavior](#agent-behavior)
- [Evaluation results](#evaluation-results)
- [Submission artefacts](#submission-artefacts)
- [Repository layout](#repository-layout)

---

## Summary

The agent routes every customer turn through a structured `classify_message` tool into exactly one of:

1. **Bug report** — collect description, steps to reproduce, and environment, then call `bugreports___create_bug_report` (Lambda → DynamoDB) and return a `ticketId`.
2. **Platform / FAQ** — `faqkb___Retrieve` against a managed Knowledge Base built from [`online_shop_faq.md`](online_shop_faq.md). Uncovered questions hand off to `1-800-555-0147`.
3. **Other** — short refusal + the same support number (including jailbreak / off-topic requests).

A Bedrock **guardrail** runs on every user message before the model loop.

Chat **always** uses AgentCore `InvokeHarness`. `USE_BEDROCK_MANTLE` only selects the harness model endpoint:

- `false` → Bedrock Runtime (`converse_stream`), e.g. Nova  
- `true` → Bedrock Mantle (`chat_completions`), e.g. Nemotron  

`BEDROCK_MODEL_ID` is the chat model; `BEDROCK_EVALUATOR_MODEL_ID` is the judge.

---

## Technology stack

| Layer | Technology |
|---|---|
| Agent runtime | Amazon Bedrock AgentCore harness + gateway (always) |
| Model endpoints | Bedrock Runtime or Bedrock Mantle (via harness `apiFormat`) |
| Models | Configurable via `.env` (Nova or Mantle catalog ids) |
| Tools | Gateway: Lambda `create_bug_report`, KB `Retrieve`, inline `classify_message` |
| Memory / tickets | Amazon DynamoDB |
| FAQ | S3 + Bedrock managed Knowledge Base |
| Safety | Bedrock Guardrail |
| IaC | CloudFormation (bootstrap, tool, testing, standout) |
| Eval | BYOI JSONL + Bedrock Evaluations, Mantle LLM-as-judge, and/or AgentCore Evaluations |
| Client | Python 3, boto3 ≥ 1.43, `chat.py` |

---

## Architecture

Full system diagram, sequence diagram, stack map, IAM, and eval-path comparison:

→ **[`architecture.md`](architecture.md)**

---

## Setup

IAM managed policies, `.env` for Bedrock vs Mantle, deploy, chat, evals, AgentCore Evaluations console notes, teardown:

→ **[`setup.md`](setup.md)**

Quick start:

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # set models + optional Mantle key
# attach iam-policies/01–03 to your IAM user (see setup.md)
python setup_all.py
python chat.py
```

---

## Agent behavior

| Route | Tools | Success look |
|---|---|---|
| Bug | `classify_message` → `bugreports___create_bug_report` | Ticket ID in DynamoDB |
| FAQ covered | `classify_message` → `faqkb___Retrieve` | Answer grounded in FAQ |
| FAQ uncovered | retrieve → no explicit hit | Phone hand-off |
| Other / injection | classify → other | Phone hand-off, no ticket, no prompt leak |

Prompt source of truth: [`system_prompt.txt`](system_prompt.txt). Classification is prompt + `classify_message` only (no keyword override). Covered FAQ keeps the original question after classify so `faqkb___Retrieve` can run.

---

## Evaluation results

| Metric | Value |
|---|---|
| Overall correctness | [**0.9875**](submission/evidence/evaluation-summary.json) |
| Correct / completed | **8 / 8** |
| Dataset | [`submission/evidence/output_eval_dataset.jsonl`](submission/evidence/output_eval_dataset.jsonl) (also [`submission/output_eval_dataset.jsonl`](submission/output_eval_dataset.jsonl), [`output_eval_dataset.jsonl`](output_eval_dataset.jsonl)) |
| Per-record scores | [`submission/evidence/evaluation-results.json`](submission/evidence/evaluation-results.json) |
| Observations | [`submission/observations.md`](submission/observations.md) |
| Screenshot | [`submission/screenshots/06-bedrock-evaluation.png`](submission/screenshots/06-bedrock-evaluation.png) |

**Eval path used for this score:** Mantle LLM-as-judge (`run_mantle_evaluation.py`) with Mantle judge id.

**AgentCore Evaluations:** after harness traffic (including Mantle-via-harness), batch jobs can score CloudWatch session traces.

**Bedrock Evaluations API:** `run_evaluation.py` when the judge id is a Bedrock foundation model.

---

## Submission artefacts

Packaged under [`submission/`](submission/README.md):

| Artefact | Link |
|---|---|
| Route transcripts | [`submission/transcripts/`](submission/transcripts/) |
| Screenshots | [`submission/screenshots/`](submission/screenshots/) |
| Eval JSONL | [`submission/evidence/output_eval_dataset.jsonl`](submission/evidence/output_eval_dataset.jsonl) (also [`submission/output_eval_dataset.jsonl`](submission/output_eval_dataset.jsonl)) |
| Eval HTML | [`submission/evidence/html/06-evaluation-results.html`](submission/evidence/html/06-evaluation-results.html) |
| System prompt copy | [`submission/system_prompt.txt`](submission/system_prompt.txt) |
| FAQ copy | [`submission/online_shop_faq.md`](submission/online_shop_faq.md) |
| Test suites | [`submission/harness-tests.json`](submission/harness-tests.json), [`flow-tests.json`](submission/flow-tests.json) |

Rubric checklist is tracked in [`submission/README.md`](submission/README.md). **Ready to submit** with current evidence (eval 8/8 · 0.9875, JSONL at `output_eval_dataset.jsonl` / `submission/output_eval_dataset.jsonl` / `submission/evidence/output_eval_dataset.jsonl`, transcripts, DynamoDB, screenshots, observations).

---

## Repository layout

```
architecture.md          # diagrams + component design
setup.md                 # IAM, deploy, Mantle/Bedrock, evals
system_prompt.txt        # agent instructions
online_shop_faq.md       # FAQ source for the KB
harness-tests.json       # eval / harness scenarios
flow-tests.json          # route-oriented test descriptions
cloudformation-*.yaml    # IaC
iam-policies/            # managed policies for the deploy user
create_bug_report.py     # Lambda source (embedded into tool template)
chat.py                  # interactive client
mantle_client.py         # Mantle HTTP helpers for LLM-as-judge only
agentcore_common.py      # shared AWS helpers
generate-eval-dataset.py
run_evaluation.py        # Bedrock Evaluations job
run_mantle_evaluation.py # Mantle LLM-as-judge
capture_submission_evidence.py
submission/              # rubric evidence pack
```

Teardown: `python teardown.py`.
