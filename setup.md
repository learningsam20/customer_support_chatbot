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
# Chat + judge always from these two vars
BEDROCK_MODEL_ID=...
BEDROCK_EVALUATOR_MODEL_ID=...

# Endpoint switch only
USE_BEDROCK_MANTLE=false   # or true
# If true:
# BEDROCK_MANTLE_API_KEY=...
# optional BEDROCK_MANTLE_BASE_URL=https://bedrock-mantle.us-east-1.api.aws/v1
```

### AgentCore / Bedrock Runtime (`USE_BEDROCK_MANTLE=false`)

```bash
BEDROCK_MODEL_ID=us.amazon.nova-pro-v1:0
BEDROCK_EVALUATOR_MODEL_ID=amazon.nova-pro-v1:0
USE_BEDROCK_MANTLE=false
```

Then pin the harness after changing the chat model:

```bash
python create_harness.py
```

### Bedrock Mantle (`USE_BEDROCK_MANTLE=true`)

```bash
BEDROCK_MODEL_ID=nvidia.nemotron-nano-9b-v2
BEDROCK_EVALUATOR_MODEL_ID=nvidia.nemotron-nano-3-30b
USE_BEDROCK_MANTLE=true
BEDROCK_MANTLE_API_KEY=...
```

Use Mantle **catalog** ids only. Nova ids will 404 on Mantle.

Provider labels in submission screenshots should match the flag (**Bedrock** vs **Mantle**).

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

- Mantle flag **false** → AgentCore harness + gateway tools  
- Mantle flag **true** → Mantle chat + local classify / Retrieve / Lambda  

Type `/quit` to exit. Each process uses a fresh `runtimeSessionId`.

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

Batch jobs under **Bedrock → AgentCore → Evaluations** pull **CloudWatch harness session traces**, not the JSONL file.

- After AgentCore chat traffic, runtime log group  
  `/aws/bedrock-agentcore/runtimes/harness_support_chatbot-*-DEFAULT` must have data.
- With **only Mantle** chat, that log group stays empty → console jobs look blank. That is expected; use LLM-as-judge / Bedrock Evaluations JSONL results for submission instead.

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
