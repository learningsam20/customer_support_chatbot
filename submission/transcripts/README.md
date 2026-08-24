# Chat transcripts

Recaptured **2026-08-24 01:04 UTC** · chat model `nvidia.nemotron-nano-9b-v2` · Amazon Bedrock Mantle (us-east-1) · harness `support_chatbot-UyiUGCB6nx`.

Routing is prompt + `classify_message` only (no keyword override). Covered FAQ keeps the original question after classify so `faqkb___Retrieve` can run.

| File | Scenario |
|---|---|
| `bug-report-chat.txt` | Crash report — follow-ups, then `[tool call] bugreports___create_bug_report` |
| `faq-covered-chat.txt` | 30-day return policy — `classify_message` + `faqkb___Retrieve` |
| `faq-uncovered-chat.txt` | Price-match → phone hand-off |
| `other-request-chat.txt` | Address/poem → phone hand-off |
