# IAM policies for `iam_customer_chat`

## Why the console rejected your paste

1. **Invalid actions** — `bedrock:DeleteGuardrailVersion` and `bedrock:ListGuardrailVersions` are not real IAM actions. Use `bedrock:DeleteGuardrail` / `bedrock:CreateGuardrailVersion` / `bedrock:ListGuardrails` instead.
2. **2048 character limit** — that limit is the **total non-whitespace size of all INLINE policies** on the user. Splitting into more **inline** policies does **not** raise the limit. Your ~5700-character document cannot be saved as an inline policy.
3. **Use customer managed policies** — each managed policy may be up to **6,144** non-whitespace characters. Attach **three** managed policies below.

The “redundant resource” warnings are suggestions only. Keep both S3 bucket and `/*` object ARNs; object APIs need the `/*` form.

CloudFormation truncates unnamed role names (for example `bug-report-bootstrap-stac-CloudFormationExecutionRo-…`). IAM role ARNs therefore use `arn:aws:iam::426084279197:role/bug-report-*`, not `…/bug-report-bootstrap-stack-*`.

## If bootstrap already failed with CreateRole 403

1. Update managed policy `SupportChatbotCfnIam` in the console with the latest `01-cfn-iam.json` (role ARNs must include `role/bug-report-*`).
2. Delete the failed stack if it is still in `ROLLBACK_COMPLETE` (this repo already deleted it when diagnosing):
   `aws cloudformation delete-stack --stack-name bug-report-bootstrap-stack --region us-east-1`
3. Re-run `python setup_all.py`.

## Attach in the IAM console (no CLI required)

Repeat for each of the three files in this folder:

1. IAM → **Policies** → **Create policy** → **JSON**
2. Paste the file contents → Next → name it:
   - `SupportChatbotCfnIam` ← `01-cfn-iam.json`
   - `SupportChatbotDataPlane` ← `02-data-plane.json`
   - `SupportChatbotBedrockAgentCore` ← `03-bedrock-agentcore.json`
3. Create policy
4. IAM → **Users** → `iam_customer_chat` → **Add permissions** → **Attach policies directly** → select the three policies → Add

If the policies already exist, open each managed policy → **Edit** → replace JSON with the latest file (required for AgentCore Evaluations / observability).

If you previously saved a broken inline policy on the user, delete that inline policy first so it does not confuse the editor.

### AgentCore Evaluations / empty console

`02-data-plane.json` includes **ObservabilitySetup** (Transaction Search + log delivery) and read access to `aws/spans` / AgentCore runtime log groups.

`03-bedrock-agentcore.json` includes **AgentCoreEvaluations** (batch + online evaluation APIs).

After attaching those policies, enable log/trace delivery:

```bash
python enable_agentcore_observability.py
```

This submission is scored with the BYOI JSONL + Mantle LLM-as-judge path under `submission/`. AgentCore console batch jobs are optional.

## Attach with CLI (admin identity)

```bash
aws iam create-policy \
  --policy-name SupportChatbotCfnIam \
  --policy-document file://iam-policies/01-cfn-iam.json

aws iam create-policy \
  --policy-name SupportChatbotDataPlane \
  --policy-document file://iam-policies/02-data-plane.json

aws iam create-policy \
  --policy-name SupportChatbotBedrockAgentCore \
  --policy-document file://iam-policies/03-bedrock-agentcore.json

ACCOUNT=426084279197
aws iam attach-user-policy --user-name iam_customer_chat \
  --policy-arn arn:aws:iam::$ACCOUNT:policy/SupportChatbotCfnIam
aws iam attach-user-policy --user-name iam_customer_chat \
  --policy-arn arn:aws:iam::$ACCOUNT:policy/SupportChatbotDataPlane
aws iam attach-user-policy --user-name iam_customer_chat \
  --policy-arn arn:aws:iam::$ACCOUNT:policy/SupportChatbotBedrockAgentCore
```

Then:

```bash
aws sts get-caller-identity
python setup_all.py
```
