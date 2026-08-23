# Customer Support Chatbot

Amazon Bedrock **AgentCore** support agent for a fictional online shop. It classifies each message, files bug tickets, answers FAQ questions from a managed knowledge base, and hands off everything else to a human phone line.

| | |
|---|---|
| **Region** | `us-east-1` |
| **Agent** | `support_chatbot` (AgentCore harness) |
| **Eval score** | **0.975** overall · **8 / 8** correct |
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

Chat can run on either:

- **AgentCore harness** (`USE_BEDROCK_MANTLE=false`) with Nova/Bedrock model IDs, or  
- **Bedrock Mantle** (`USE_BEDROCK_MANTLE=true`) with Mantle catalog model IDs and local tool execution.

`BEDROCK_MODEL_ID` is always the chat model; `BEDROCK_EVALUATOR_MODEL_ID` is always the judge. The flag only selects the provider/endpoint.

---

## Technology stack

| Layer | Technology |
|---|---|
| Agent runtime | Amazon Bedrock AgentCore harness + gateway |
| Alternate chat API | Amazon Bedrock Mantle (OpenAI-compatible) |
| Models | Configurable via `.env` (Nova Pro/Lite or Mantle catalog, e.g. Nemotron) |
| Tools | Lambda `create_bug_report`, KB `Retrieve`, inline `classify_message` |
| Memory / tickets | Amazon DynamoDB |
| FAQ | S3 + Bedrock managed Knowledge Base |
| Safety | Bedrock Guardrail |
| IaC | CloudFormation (bootstrap, tool, testing, standout) |
| Eval | BYOI JSONL + Bedrock Evaluations **or** Mantle LLM-as-judge |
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

Prompt source of truth: [`system_prompt.txt`](system_prompt.txt).

---

## Evaluation results

| Metric | Value |
|---|---|
| Overall correctness | [**0.975**](submission/evidence/evaluation-summary.json) |
| Correct / completed | **8 / 8** |
| Dataset | [`submission/output_eval_dataset.jsonl`](submission/output_eval_dataset.jsonl) |
| Per-record scores | [`submission/evidence/evaluation-results.json`](submission/evidence/evaluation-results.json) |
| Observations | [`submission/observations.md`](submission/observations.md) |
| Screenshot | [`submission/screenshots/06-bedrock-evaluation.png`](submission/screenshots/06-bedrock-evaluation.png) |

**Eval path used for this score:** Mantle LLM-as-judge (`run_mantle_evaluation.py`) because `USE_BEDROCK_MANTLE=true`.

**AgentCore Evaluations console:** scores CloudWatch harness traces. It stays empty when chat only used Mantle (no harness log bytes). That does not block submission — use the JSONL + judge results above.

**Bedrock Evaluations API:** use `run_evaluation.py` when the flag is false and the judge id is a Bedrock foundation model.

---

## Submission artefacts

Packaged under [`submission/`](submission/README.md):

| Artefact | Link |
|---|---|
| Route transcripts | [`submission/transcripts/`](submission/transcripts/) |
| Screenshots | [`submission/screenshots/`](submission/screenshots/) |
| Eval JSONL | [`submission/output_eval_dataset.jsonl`](submission/output_eval_dataset.jsonl) |
| Eval HTML | [`submission/evidence/html/06-evaluation-results.html`](submission/evidence/html/06-evaluation-results.html) |
| System prompt copy | [`submission/system_prompt.txt`](submission/system_prompt.txt) |
| FAQ copy | [`submission/online_shop_faq.md`](submission/online_shop_faq.md) |
| Test suites | [`submission/harness-tests.json`](submission/harness-tests.json), [`flow-tests.json`](submission/flow-tests.json) |

Rubric checklist is tracked in [`submission/README.md`](submission/README.md). **Ready to submit** with current evidence (eval 8/8, transcripts, DynamoDB, screenshots, observations).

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
mantle_client.py         # Mantle path + local tools
agentcore_common.py      # shared AWS helpers
generate-eval-dataset.py
run_evaluation.py        # Bedrock Evaluations job
run_mantle_evaluation.py # Mantle LLM-as-judge
capture_submission_evidence.py
submission/              # rubric evidence pack
```

Teardown: `python teardown.py`.
