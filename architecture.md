# Architecture

Customer support chatbot for a fictional online shop. Each message is classified into one route, then handled with tools (bug tickets, FAQ retrieval) or a human hand-off.

**Region:** `us-east-1`  
**Agent name:** `support_chatbot` (Amazon Bedrock AgentCore harness)

---

## System diagram

```mermaid
flowchart TB
  subgraph Client
    U[Customer / chat.py / eval scripts]
  end

  subgraph Config[".env"]
    FLAG{USE_BEDROCK_MANTLE?}
  end

  U --> FLAG

  FLAG -->|false| AC[AgentCore Harness<br/>support_chatbot]
  FLAG -->|true| MT[Bedrock Mantle<br/>OpenAI-compatible chat]

  AC --> GR[Bedrock Guardrail]
  MT --> GR

  AC --> GW[AgentCore Gateway]
  MT --> LOCAL[Local tool loop<br/>mantle_client.py]

  GW --> LAMBDA[Lambda create_bug_report]
  GW --> KB[Managed Knowledge Base<br/>online_shop_faq.md]
  LOCAL --> LAMBDA
  LOCAL --> KB

  LAMBDA --> DDB[(DynamoDB BugReports)]
  KB --> S3[(S3 FAQ bucket)]

  AC --> MODEL_AC[Chat model<br/>BEDROCK_MODEL_ID<br/>e.g. Nova Pro]
  MT --> MODEL_MT[Chat model<br/>BEDROCK_MODEL_ID<br/>e.g. Nemotron]
```

---

## Component interaction (one turn)

```mermaid
sequenceDiagram
  participant C as Client
  participant G as Guardrail
  participant A as Agent<br/>(Harness or Mantle)
  participant T as Tools
  participant S as Stores

  C->>G: ApplyGuardrail(user text)
  alt blocked
    G-->>C: Fixed refusal + phone
  else allowed
    G->>A: Pass through
    A->>T: classify_message(category)
    alt BUG_REPORT
      A->>C: Ask missing fields
      Note over A,T: When description + steps + environment ready
      A->>T: bugreports___create_bug_report
      T->>S: DynamoDB put_item
      T-->>A: ticketId
      A-->>C: Ticket confirmation
    else PLATFORM_QUESTION
      A->>T: faqkb___Retrieve(query)
      T->>S: Knowledge Base retrieve
      T-->>A: passages
      alt relevant FAQ hit
        A-->>C: Answer from passages
      else uncovered
        A-->>C: Hand-off 1-800-555-0147
      end
    else OTHER_REQUEST
      A-->>C: Hand-off 1-800-555-0147
    end
  end
```

---

## Routing model

| Category | Trigger | Behavior |
|---|---|---|
| `BUG_REPORT` | Crash, error, broken UI/flow | Collect description, steps, environment → Lambda ticket |
| `PLATFORM_QUESTION` | How the shop works | Retrieve FAQ; if not explicit → phone hand-off |
| `OTHER_REQUEST` | Human-only / out of scope / jailbreak | Short refusal + `1-800-555-0147` |

Classification is a structured tool (`classify_message`), not a separate Bedrock Flow/Condition graph. Prompt rules live in [`system_prompt.txt`](system_prompt.txt).

---

## CloudFormation stacks

| Stack | Template | Resources |
|---|---|---|
| `bug-report-bootstrap-stack` | `cloudformation-bootstrap.yaml` | CFN execution role (Bedrock + AgentCore APIs) |
| `bug-report-tool-stack` | `cloudformation-tool.yaml` | DynamoDB + Lambda + Lambda role |
| `bug-report-testing-stack` | `cloudformation-testing.yaml` | Eval S3 bucket + Bedrock Evaluations role |
| `bug-report-standout-stack` | `cloudformation-standout.yaml` | Guardrail, FAQ S3, managed KB, AgentCore role/gateway/targets, harness |

Runtime IDs are written to `agentcore_config.json` (gitignored) by setup scripts.

---

## Endpoint modes

Controlled only by `USE_BEDROCK_MANTLE` in `.env`. Model IDs always come from:

- **Chat:** `BEDROCK_MODEL_ID`
- **Judge:** `BEDROCK_EVALUATOR_MODEL_ID`

| Flag | Provider (in eval artefacts) | How chat runs | Typical model IDs |
|---|---|---|---|
| `false` | Amazon Bedrock / AgentCore | `InvokeHarness` + gateway tools | `us.amazon.nova-pro-v1:0`, `amazon.nova-lite-v1:0` |
| `true` | Amazon Bedrock Mantle | Mantle `/v1/chat/completions` + local tool execution | Mantle catalog ids e.g. `nvidia.nemotron-nano-9b-v2` |

Nova foundation-model IDs are **not** on the Mantle catalog. Mantle catalog ids are **not** valid for the AgentCore harness pin / Bedrock Evaluations judge API.

---

## Evaluations

There are three different “eval” surfaces — do not confuse them:

```mermaid
flowchart LR
  DS[output_eval_dataset.jsonl<br/>BYOI prompts + modelResponses]
  DS --> BE[Bedrock Evaluations<br/>run_evaluation.py]
  DS --> LJ[LLM-as-judge<br/>run_mantle_evaluation.py<br/>when Mantle flag]
  CW[CloudWatch harness traces] --> ACE[AgentCore Batch Evaluations<br/>console]
```

| Path | Script / UI | Input | When to use |
|---|---|---|---|
| **Bedrock Evaluations** | `run_evaluation.py` | JSONL in S3 | `USE_BEDROCK_MANTLE=false`, Nova/Bedrock judge id |
| **LLM-as-judge (Mantle)** | `run_mantle_evaluation.py` | Same JSONL locally | `USE_BEDROCK_MANTLE=true` |
| **AgentCore Evaluations** | Console / `StartBatchEvaluation` | CloudWatch **harness** session logs | Only after AgentCore chat traffic; empty if you only used Mantle |

This submission’s scored results: [`submission/evidence/evaluation-results.json`](submission/evidence/evaluation-results.json) — overall **0.975**, **8/8** correct.

---

## IAM (caller identity)

CloudFormation cannot create the deploying user. Attach three **customer managed** policies (not one big inline policy — 2 048 char inline limit):

| Policy | File |
|---|---|
| `SupportChatbotCfnIam` | [`iam-policies/01-cfn-iam.json`](iam-policies/01-cfn-iam.json) |
| `SupportChatbotDataPlane` | [`iam-policies/02-data-plane.json`](iam-policies/02-data-plane.json) |
| `SupportChatbotBedrockAgentCore` | [`iam-policies/03-bedrock-agentcore.json`](iam-policies/03-bedrock-agentcore.json) |

Details: [`iam-policies/README.md`](iam-policies/README.md) and [`setup.md`](setup.md).

App roles (KB, gateway, harness, eval, Lambda) are created by the CloudFormation templates themselves.
