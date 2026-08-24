# Screenshots

All images are rendered from live captured data (transcripts from real
`chat.py` / InvokeHarness sessions, DynamoDB scans, evaluation JSON) using
`make_screenshots.py`; each image carries a footer naming its source and
capture time.

| File | Shows |
|---|---|
| `00-classifier-routing.png` | Classifier routing demo (earlier run) |
| `01-resources-overview.png` | AWS resources overview (CloudFormation stack outputs) |
| `02-dynamodb-ticket.png` | Bug-report DynamoDB table items — newest ticket created by the chatbot highlighted (`2026-08-24 02:41 UTC`, ticketId `0b727d67…`) |
| `03-cloudformation-outputs.png` | CloudFormation stack outputs (gateway, harness, KB ids) |
| `03-faq-covered.png` | Covered FAQ path — `classify_message` then `faqkb___Retrieve`, 30-day return answer |
| `04-faq-uncovered.png` | Uncovered FAQ path — no invented policy, hand-off to `1-800-555-0147` |
| `04-test-suites.png` | Test suites overview (`flow-tests.json` / `harness-tests.json`) |
| `05-other-request.png` | Other-requests path — declines address-change/poem combo, phone hand-off |
| `06-bedrock-evaluation.png` | Evaluation results page — **8/8 correct, overall 0.9875** (judge `nvidia.nemotron-nano-3-30b`, 2026-08-24 02:43 UTC) |
| `07-traces.png` | CloudWatch Transaction Search session spans |
| `08-bug-report-chat.png` | Full bug-report conversation — follow-up questions, `[tool call] bugreports___create_bug_report`, returned ticket ID |

Regenerate with `python make_screenshots.py` after re-running
`capture_submission_evidence.py`.
