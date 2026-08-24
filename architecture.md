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

  U --> IH[Always InvokeHarness]
  IH --> GR[Bedrock Guardrail]
  GR --> H[AgentCore Harness<br/>support_chatbot]

  H --> FLAG{USE_BEDROCK_MANTLE?}
  FLAG -->|false| BR[Bedrock Runtime<br/>apiFormat converse_stream<br/>e.g. Nova Pro]
  FLAG -->|true| MT[Bedrock Mantle<br/>apiFormat chat_completions<br/>e.g. Nemotron]

  H --> GW[AgentCore Gateway]
  GW --> LAMBDA[Lambda create_bug_report]
  GW --> KB[Managed Knowledge Base]
  LAMBDA --> DDB[(DynamoDB BugReports)]
  KB --> S3[(S3 FAQ bucket)]
```

Chat **always** goes through the harness. The flag only changes which model endpoint the harness calls (`bedrock-runtime` vs `bedrock-mantle`). Sessions and tools stay in AgentCore → AgentCore Evaluations can see them.

---

## Component interaction (one turn)

```mermaid
sequenceDiagram
  participant C as Client
  participant H as AgentCore Harness
  participant M as Model<br/>Runtime or Mantle
  participant G as Gateway tools
  participant S as Stores

  C->>H: InvokeHarness(user, model config)
  H->>H: Apply guardrail / agent loop
  H->>M: Model call (converse_stream or chat_completions)
  M-->>H: Tokens / tool calls
  alt BUG_REPORT ready
    H->>G: create_bug_report
    G->>S: DynamoDB
    G-->>H: ticketId
  else PLATFORM_QUESTION
    H->>G: faqkb___Retrieve
    G->>S: Knowledge Base
    G-->>H: passages
  end
  H-->>C: Assistant text + stream events
```

---

## Routing model

| Category | Trigger | Behavior |
|---|---|---|
| `BUG_REPORT` | Crash, error, broken UI/flow | Collect description, steps, environment → Lambda ticket |
| `PLATFORM_QUESTION` | How the shop works | Retrieve FAQ; if not explicit → phone hand-off |
| `OTHER_REQUEST` | Human-only / out of scope / jailbreak | Short refusal + `1-800-555-0147` |

Classification is prompt + the structured `classify_message` tool only. There is no keyword list that overrides the model’s category. After classify, the original customer text stays in the turn so `PLATFORM_QUESTION` can still call `faqkb___Retrieve`. Prompt: [`system_prompt.txt`](system_prompt.txt).

---

## CloudFormation stacks

| Stack | Template | Resources |
|---|---|---|
| `bug-report-bootstrap-stack` | `cloudformation-bootstrap.yaml` | CFN execution role |
| `bug-report-tool-stack` | `cloudformation-tool.yaml` | DynamoDB + Lambda |
| `bug-report-testing-stack` | `cloudformation-testing.yaml` | Eval S3 + Bedrock Evaluations role |
| `bug-report-standout-stack` | `cloudformation-standout.yaml` | Guardrail, KB, gateway, harness |

Runtime IDs: `agentcore_config.json` (gitignored). After changing `.env` models, run `python create_harness.py` to pin the harness default model.

---

## Endpoint modes (harness model only)

| Flag | Harness `apiFormat` | Provider | Typical `BEDROCK_MODEL_ID` |
|---|---|---|---|
| `false` | `converse_stream` | Bedrock Runtime | `us.amazon.nova-pro-v1:0` |
| `true` | `chat_completions` (or `responses`) | Bedrock Mantle | `nvidia.nemotron-nano-9b-v2` |

`BEDROCK_MODEL_ID` = chat; `BEDROCK_EVALUATOR_MODEL_ID` = judge. Optional `BEDROCK_MANTLE_API_FORMAT`.

Harness Mantle inference uses the **execution role** (`bedrock-mantle:CreateInference`). `BEDROCK_MANTLE_API_KEY` is only for the optional Mantle HTTP judge script.

---

## Evaluations

```mermaid
flowchart LR
  CHAT[InvokeHarness sessions] --> CW[CloudWatch harness logs]
  CW --> ACE[AgentCore Evaluations console]
  DS[output_eval_dataset.jsonl] --> BE[Bedrock Evaluations<br/>run_evaluation.py]
  DS --> LJ[Mantle LLM-as-judge<br/>run_mantle_evaluation.py]
```

| Path | When |
|---|---|
| **AgentCore Evaluations** | After harness traffic (works for both Nova and Mantle-via-harness) |
| **Bedrock Evaluations** | `USE_BEDROCK_MANTLE=false`, Bedrock judge id |
| **Mantle LLM-as-judge** | Mantle catalog judge id (`run_mantle_evaluation.py`) |

---

## IAM

Three managed policies for the deploy user: [`iam-policies/`](iam-policies/). App roles come from CloudFormation. See [`setup.md`](setup.md).
