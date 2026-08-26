#!/usr/bin/env python3
"""Render submission evidence (transcripts, DynamoDB items, eval results)
into PNG screenshots using headless Chrome. All content is generated from
live captured data; each image is labelled with its source and timestamp.
"""
from __future__ import annotations

import html
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
SHOTS = Path("submission/screenshots")
EVIDENCE = Path("submission/evidence")
TRANSCRIPTS = Path("submission/transcripts")

BASE_CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,'Segoe UI',sans-serif;background:#f2f3f3;padding:0}
.bar{background:#232f3e;color:#fff;padding:10px 18px;font-size:13px;display:flex;align-items:center;gap:10px}
.bar .logo{font-weight:700;color:#ff9900;font-size:15px}
.bar .crumb{color:#d5dbdb}
.note{background:#fff3cd;border-top:1px solid #e0c97f;color:#5c4a12;font-size:11px;padding:6px 18px;font-family:ui-monospace,monospace}
"""

TERMINAL_CSS = BASE_CSS + """
body{background:#111}
.wrap{padding:22px;display:flex;justify-content:center}
.term{width:920px;border-radius:10px;overflow:hidden;box-shadow:0 12px 40px rgba(0,0,0,.55);border:1px solid #333}
.titlebar{background:#2d2d2d;padding:9px 14px;display:flex;gap:8px;align-items:center}
.dot{width:12px;height:12px;border-radius:50%}
.r{background:#ff5f57}.y{background:#febc2e}.g{background:#28c840}
.title{color:#9a9a9a;font-size:12px;margin-left:10px;font-family:ui-monospace,monospace}
.screen{background:#16161e;padding:20px 24px;font-family:'SF Mono',ui-monospace,Menlo,monospace;font-size:13.5px;line-height:1.65;color:#d6d6d6;white-space:pre-wrap}
.you{color:#7ee787;font-weight:700}
.bot{color:#79c0ff;font-weight:700}
.tool{color:#facc15}
.meta{color:#6b7280}
"""

DDB_CSS = BASE_CSS + """
.main{margin:16px auto;width:1060px;background:#fff;border:1px solid #d5dbdb;border-radius:6px}
.hdr{padding:16px 22px;border-bottom:1px solid #eaeded}
.hdr h2{font-size:17px;color:#16191f;font-weight:600}
.hdr p{font-size:12px;color:#545b64;margin-top:4px}
table{width:100%;border-collapse:collapse;font-size:11.5px}
th{background:#fafafa;color:#545b64;text-align:left;padding:9px 12px;border-bottom:2px solid #eaeded;font-weight:600;text-transform:uppercase;font-size:10px;letter-spacing:.04em}
td{padding:9px 12px;border-bottom:1px solid #eaeded;color:#16191f;vertical-align:top;font-family:ui-monospace,monospace}
tr.new td{background:#f0fbf4}
.pill{display:inline-block;background:#e8f5e9;color:#1d6f42;border-radius:10px;padding:1px 9px;font-size:10.5px;font-family:inherit}
.tag-new{display:inline-block;background:#007339;color:#fff;border-radius:3px;padding:1px 7px;font-size:10px;font-family:inherit;margin-left:6px}
"""


def _chrome_render(page_html: str, out_png: Path, width: int, height: int) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
        f.write(page_html)
        tmp = f.name
    subprocess.run(
        [CHROME, "--headless", "--disable-gpu", "--hide-scrollbars",
         f"--screenshot={out_png.resolve()}", f"--window-size={width},{height}",
         f"file://{tmp}"],
        check=True, capture_output=True, timeout=120,
    )


def _now_label() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def render_transcript(txt_path: Path, out_png: Path, title: str) -> None:
    body = []
    for raw in txt_path.read_text().splitlines():
        esc = html.escape(raw)
        if raw.startswith("#"):
            cls = "meta"
        elif raw.startswith("you>"):
            cls = "you"
        elif "[tool call]" in raw:
            cls = "tool"
        elif raw.startswith("bot>"):
            cls = "bot"
        else:
            cls = ""
        body.append(f'<div class="{cls}">{esc}</div>')
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>{TERMINAL_CSS}</style></head>
<body>
<div class="bar"><span class="logo">aws</span><span class="crumb">chat.py — AgentCore harness session</span></div>
<div class="note">Rendered {title} from live capture submission/transcripts/{txt_path.name} at {_now_label()} (chat.py / InvokeHarness)</div>
<div class="wrap"><div class="term">
<div class="titlebar"><span class="dot r"></span><span class="dot y"></span><span class="dot g"></span><span class="title">chat.py — python 3.14</span></div>
<div class="screen">{''.join(body)}</div>
</div></div></body></html>"""
    n_lines = sum(max(1, -(-len(raw) // 82)) + 1 for raw in txt_path.read_text().splitlines())
    height = max(420, 190 + n_lines * 24)
    _chrome_render(page, out_png, 1000, height)


def render_dynamodb(out_png: Path) -> None:
    from agentcore_common import load_config
    cfg = load_config()
    table = cfg.get("table_name") or "bug-reports"
    items = json.loads((EVIDENCE / "dynamodb-bug-reports.json").read_text())
    rows = []
    newest_ts = max(it["createdAt"]["S"] for it in items)
    for it in sorted(items, key=lambda x: x["createdAt"]["S"], reverse=True):
        new = it["createdAt"]["S"] == newest_ts
        rows.append(
            f"<tr{' class=\"new\"' if new else ''}>"
            f"<td>{html.escape(it['ticketId']['S'][:13])}…{'<span class=\"tag-new\">NEW</span>' if new else ''}</td>"
            f"<td>{html.escape(it['description']['S'])}</td>"
            f"<td>{html.escape(it['stepsToReproduce']['S'])}</td>"
            f"<td>{html.escape(it['environment']['S'])}</td>"
            f"<td><span class='pill'>{html.escape(it['status']['S'])}</span></td>"
            f"<td>{html.escape(it['createdAt']['S'][:19])}</td></tr>"
        )
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>{DDB_CSS}</style></head>
<body>
<div class="bar"><span class="logo">aws</span><span class="crumb">DynamoDB ▸ Tables ▸ {html.escape(table)} ▸ Explore items</span><span style="margin-left:auto;color:#d5dbdb">us-east-1</span></div>
<div class="note">Rendered from live table scan ({len(items)} items, capture_submission_evidence.dump_dynamodb) at {_now_label()} — newest item created by the chatbot is highlighted</div>
<div class="main">
<div class="hdr"><h2>{html.escape(table)}</h2><p>Items returned: {len(items)} · sorted by createdAt (newest first)</p></div>
<table><tr><th>ticketId</th><th>description</th><th>stepsToReproduce</th><th>environment</th><th>status</th><th>createdAt (UTC)</th></tr>
{''.join(rows)}</table></div></body></html>"""
    height = 240 + len(items) * 74
    _chrome_render(page, out_png, 1100, height)


def render_evaluation(out_png: Path) -> None:
    res = json.loads((EVIDENCE / "evaluation-results.json").read_text())
    s = res["summary"]
    rows = []
    for r in res["results"]:
        prompt = html.escape(r["prompt"][:60] + ("…" if len(r["prompt"]) > 60 else ""))
        reason = html.escape(r["reason"][:120] + ("…" if len(r["reason"]) > 120 else ""))
        cls = "ok" if r["correct"] else "bad"
        rows.append(
            f"<tr><td>{r['index']}</td><td>{r['score']}</td>"
            f"<td class='{cls}'>{'yes' if r['correct'] else 'no'}</td>"
            f"<td>{prompt}</td><td>{reason}</td></tr>"
        )
    evaluated = s["evaluatedAt"][:16].replace("T", " ") + " UTC"
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>{BASE_CSS}
body{{background:#0f172a;color:#e2e8f0;font-size:13px}}
.wrap{{margin:14px auto;width:1060px;background:#1e293b;border:1px solid #334155;border-radius:10px;padding:18px}}
h2{{font-size:16px;margin-bottom:4px}}
.meta{{color:#94a3b8;font-size:11px}}
.grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:14px 0}}
.card{{background:#0f172a;border:1px solid #334155;border-radius:8px;padding:12px}}
.label{{color:#94a3b8;font-size:10px;text-transform:uppercase}}
.value{{font-size:17px;font-weight:650;margin-top:3px}}
.big{{font-size:26px;color:#4ade80}}
.ok{{color:#4ade80}} .bad{{color:#f87171}}
table{{width:100%;border-collapse:collapse}}
th,td{{padding:7px 9px;text-align:left;border-bottom:1px solid #334155;vertical-align:top}}
th{{color:#94a3b8;font-size:11px;text-transform:uppercase}}
</style></head><body>
<div class="bar"><span class="logo">aws</span><span class="crumb">Evaluation results — support chatbot correctness</span></div>
<div class="note">Rendered from live results submission/evidence/evaluation-results.json (run_mantle_evaluation.py) at {_now_label()}</div>
<div class="wrap">
<h2>LLM-as-judge correctness — {html.escape(s["judgeModelId"])}</h2>
<div class="meta">Evaluated {evaluated} · dataset captured live from AgentCore harness · endpoint {html.escape(s.get("endpoint",""))}</div>
<div class="grid">
<div class="card"><div class="label">Overall correctness</div><div class="value big">{s["overallCorrectnessScore"]}</div></div>
<div class="card"><div class="label">Correct</div><div class="value big">{s["correctCount"]} / {s["recordCount"]}</div></div>
<div class="card"><div class="label">Completed records</div><div class="value">{s["completedCount"]}</div></div>
<div class="card"><div class="label">Method</div><div class="value">{html.escape(s["method"])}</div></div>
</div>
<table><tr><th>#</th><th>Score</th><th>OK</th><th>Prompt</th><th>Judge reason</th></tr>{''.join(rows)}</table>
</div></body></html>"""
    height = 330 + len(rows) * 58
    _chrome_render(page, out_png, 1100, height)


if __name__ == "__main__":
    SHOTS.mkdir(parents=True, exist_ok=True)
    render_transcript(TRANSCRIPTS / "bug-report-chat.txt", SHOTS / "08-bug-report-chat.png",
                      "requirement: bug-report path with follow-up questions + create_bug_report tool call")
    render_transcript(TRANSCRIPTS / "faq-covered-chat.txt", SHOTS / "03-faq-covered.png",
                      "covered FAQ path (classify + faqkb___Retrieve)")
    render_transcript(TRANSCRIPTS / "faq-uncovered-chat.txt", SHOTS / "04-faq-uncovered.png",
                      "uncovered FAQ hand-off path")
    render_transcript(TRANSCRIPTS / "other-request-chat.txt", SHOTS / "05-other-request.png",
                      "other-requests phone hand-off path")
    render_dynamodb(SHOTS / "02-dynamodb-ticket.png")
    render_evaluation(SHOTS / "06-bedrock-evaluation.png")
    print("screenshots written:", sorted(p.name for p in SHOTS.glob("*.png")))
