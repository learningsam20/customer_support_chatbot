# Setup

Region: **us-east-1**. Scripts use the default AWS credential chain (`aws sts get-caller-identity`).

---

## 1. Local environment

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
aws sts get-caller-identity
cp .env.example .env
```

Requires **boto3 ≥ 1.43** (AgentCore APIs).

---

## 2. IAM for the deploying user

Do **not** paste a mega-policy as an **inline** user policy (2 048 non-whitespace character cap). Create three **customer managed** policies and attach them:

| Managed policy name | Document |
|---|---|
| `SupportChatbotCfnIam` | `iam-policies/01-cfn-iam.json` |
| `SupportChatbotDataPlane` | `iam-policies/02-data-plane.json` |
| `SupportChatbotBedrockAgentCore` | `iam-policies/03-bedrock-agentcore.json` |

Console: IAM → Policies → Create policy (JSON) → attach to your user.  
CLI (admin):

```bash
aws iam create-policy --policy-name SupportChatbotCfnIam \
  --policy-document file://iam-policies/01-cfn-iam.json
aws iam create-policy --policy-name SupportChatbotDataPlane \
  --policy-document file://iam-policies/02-data-plane.json
aws iam create-policy --policy-name SupportChatbotBedrockAgentCore \
  --policy-document file://iam-policies/03-bedrock-agentcore.json

ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
USER=iam_customer_chat   # or your deploy user
aws iam attach-user-policy --user-name "$USER" \
  --policy-arn arn:aws:iam::$ACCOUNT:policy/SupportChatbotCfnIam
aws iam attach-user-policy --user-name "$USER" \
  --policy-arn arn:aws:iam::$ACCOUNT:policy/SupportChatbotDataPlane
aws iam attach-user-policy --user-name "$USER" \
  --policy-arn arn:aws:iam::$ACCOUNT:policy/SupportChatbotBedrockAgentCore
```

After any `AccessDenied` on AgentCore (`InvokeAgentRuntime`, `UpdateAgentRuntime`, etc.), refresh `SupportChatbotBedrockAgentCore` from the latest `03-bedrock-agentcore.json`.

Full notes: [`iam-policies/README.md`](iam-policies/README.md).

---

## 3. Configure models (`.env`)

```bash
BEDROCK_MODEL_ID=...                 # chat — always used by AgentCore harness
BEDROCK_EVALUATOR_MODEL_ID=...       # judge
USE_BEDROCK_MANTLE=false             # or true — selects harness apiFormat only
# If true (optional overrides):
# BEDROCK_MANTLE_API_FORMAT=chat_completions
# BEDROCK_MANTLE_API_KEY=...         # only for run_mantle_evaluation.py judge
```

Chat **always** calls `InvokeHarness`. The flag only switches the harness model endpoint:

| Flag | Harness endpoint | Example chat id |
|---|---|---|
| `false` | Bedrock Runtime (`converse_stream`) | `us.amazon.nova-pro-v1:0` |
| `true` | Bedrock Mantle (`chat_completions`) | `nvidia.nemotron-nano-9b-v2` |

After changing models or the flag, re-pin the harness:

```bash
python create_harness.py
```

---

## 4. Deploy AWS resources

If leftover AgentCore resources named `support-chatbot-gateway` / `support_chatbot` exist **outside** CloudFormation:

```bash
python cleanup_agentcore.py
```

**One-shot:**

```bash
python setup_all.py
```

This runs bootstrap → tool → testing → standout → FAQ ingest → Lambda smoke test → harness prompt update.

**Manual sequence:**

| Step | Command | Creates / does |
|---|---|---|
| 1 | `python deploy.py --stack bootstrap` | CFN execution role |
| 2 | `python deploy.py --stack tool` | DynamoDB + `create_bug_report` Lambda |
| 3 | `python deploy.py --stack testing` | Eval S3 + Bedrock Evaluations role |
| 4 | `python deploy.py --stack standout` | Guardrail, KB, gateway, harness |
| 5 | `python setup_standout.py` | Upload FAQ, ingest KB, write `agentcore_config.json` |
| 6 | `python test_lambda.py` | Smoke-test ticket write |
| 7 | `python create_harness.py` | Load full `system_prompt.txt` onto harness |

`python deploy.py` with no args runs stacks 1–4. Tool Lambda source is `create_bug_report.py` embedded via `generate_cloudformation_tool.py` into `cloudformation-tool.yaml`.

---

## 5. Chat

```bash
python chat.py
```

Always uses AgentCore `InvokeHarness` (gateway tools + session traces). Model is Nova/Bedrock Runtime or Mantle per `.env`. Type `/quit` to exit.

---

## 6. Tests and evaluation

### Generate BYOI dataset

```bash
python generate-eval-dataset.py \
  --tests-json harness-tests.json \
  --out-jsonl submission/output_eval_dataset.jsonl
```

Also keep copies of `harness-tests.json` / `flow-tests.json` under `submission/` for the rubric.

### Score the dataset

**Bedrock Evaluations** (managed job — AgentCore/Bedrock path):

```bash
python run_evaluation.py --dataset submission/output_eval_dataset.jsonl
aws bedrock get-evaluation-job --job-name <job-name> --region us-east-1
```

Requires testing-stack bucket/role and a Bedrock-compatible judge id in `BEDROCK_EVALUATOR_MODEL_ID`.

**LLM-as-judge via Mantle** (when `USE_BEDROCK_MANTLE=true`):

```bash
python run_mantle_evaluation.py \
  --dataset submission/output_eval_dataset.jsonl \
  --out submission/evidence/evaluation-results.json
```

Uses `BEDROCK_EVALUATOR_MODEL_ID` as the judge.

### AgentCore Evaluations console

Batch / online jobs under **Bedrock → AgentCore → Evaluations** pull CloudWatch **session spans**, not `submission/output_eval_dataset.jsonl`.

**Why the console looks empty today (this account):**

1. **IAM** — `iam_customer_chat` cannot call AgentCore eval APIs (`ListBatchEvaluations`, `StartBatchEvaluation`, `ListOnlineEvaluationConfigs`, …) or observability setup (`logs:PutResourcePolicy`, `logs:PutDeliverySource`, `xray:UpdateTraceSegmentDestination`, `logs:FilterLogEvents` on `aws/spans`). Update and re-attach:
   - `iam-policies/02-data-plane.json` (ObservabilitySetup + log read on `aws/spans` / AgentCore groups)
   - `iam-policies/03-bedrock-agentcore.json` (`AgentCoreEvaluations`)
2. **No durable harness telemetry** — `/aws/bedrock-agentcore/runtimes/harness_support_chatbot-*-DEFAULT` shows streams but **`storedBytes: 0`**. Empty logs ⇒ empty eval jobs.
3. **Transaction Search** — one-time per account/region. Without destination `CloudWatchLogs` + `ACTIVE`, spans are not searchable for Evaluations.

Enable CloudWatch logs + traces (Transaction Search + runtime APPLICATION_LOGS/TRACES delivery):

```bash
python enable_agentcore_observability.py
```

Then generate harness traffic (`python chat.py` or `python generate-eval-dataset.py ...`) so session spans land in CloudWatch. Course rubric scoring still uses the JSONL + Mantle LLM-as-judge results under `submission/` (see `observations.md`).

Console alternative for Transaction Search: CloudWatch → Settings → Account → X-Ray traces → Enable Transaction Search.

### Capture submission pack

```bash
python capture_submission_evidence.py
```

Writes transcripts, DynamoDB dump, eval dataset, and (if Mantle) judge results under [`submission/`](submission/).

---

## 7. Tear down

```bash
python teardown.py
# or
python cleanup_stacks.py
```

Do not delete gateway/harness via AgentCore APIs while the standout stack still owns them — delete the CloudFormation stacks.

---

## Quick reference

| Goal | Command |
|---|---|
| Full deploy | `python setup_all.py` |
| Interactive chat | `python chat.py` |
| Update prompt | `python create_harness.py` |
| Eval dataset | `python generate-eval-dataset.py ...` |
| Score (Bedrock job) | `python run_evaluation.py` |
| Score (Mantle judge) | `python run_mantle_evaluation.py` |
| Submission capture | `python capture_submission_evidence.py` |

Architecture diagrams: [`architecture.md`](architecture.md).
