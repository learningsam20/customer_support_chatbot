#!/usr/bin/env python3
"""Embed create_bug_report.py into cloudformation-tool.yaml.

Edit cloudformation-tool-base.yaml and create_bug_report.py, then run this
script so the deployed Lambda always matches the source file.
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE / "cloudformation-tool-base.yaml"
LAMBDA = HERE / "create_bug_report.py"
OUT = HERE / "cloudformation-tool.yaml"
MARKER = "__LAMBDA_SOURCE__"
INDENT = "          "


def main() -> None:
    template = BASE.read_text(encoding="utf-8")
    if MARKER not in template:
        raise SystemExit(f"{BASE.name} is missing the {MARKER} placeholder")

    source = LAMBDA.read_text(encoding="utf-8").rstrip() + "\n"
    indented = "\n".join(
        (INDENT + line) if line else INDENT.rstrip()
        for line in source.splitlines()
    )
    placeholder = INDENT + MARKER
    if placeholder not in template:
        raise SystemExit(f"{BASE.name} is missing an indented {MARKER} line")
    rendered = template.replace(placeholder, indented)
    header = (
        "# Auto-generated from cloudformation-tool-base.yaml — do not edit directly.\n"
        "# To regenerate: edit cloudformation-tool-base.yaml and create_bug_report.py,\n"
        "# then run:\n"
        "#   python generate_cloudformation_tool.py\n\n"
    )
    OUT.write_text(header + rendered, encoding="utf-8")
    print(f"Wrote {OUT.name} from {BASE.name} + {LAMBDA.name}")


if __name__ == "__main__":
    main()
