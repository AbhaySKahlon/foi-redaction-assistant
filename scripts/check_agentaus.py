"""Check that your Agentaus key works and see a real detector reply.

python scripts/check_agentaus.py
"""

from __future__ import annotations

import sys

from foi_redact.agentaus_client import AgentausClient, AgentausError
from foi_redact.config import ConfigError
from foi_redact.detectors.agentaus import SYSTEM_PROMPT, parse_findings

SAMPLE = (
    "Ms Priya Ramanathan advised that she was on stress leave in February. "
    "Legal advice from the Australian Government Solicitor recommends a reassessment."
)


def main() -> int:
    try:
        with AgentausClient() as client:
            print("Asking Agentaus to review a one-line sample...\n")
            reply = client.chat(SYSTEM_PROMPT, f"Page 1 text:\n\n{SAMPLE}")
    except (ConfigError, AgentausError) as exc:
        print(f"Failed: {exc}")
        return 1

    print("Raw reply:\n", reply, "\n", sep="")
    findings = parse_findings(reply, page=0, page_text=SAMPLE)
    print(f"Parsed {len(findings)} valid finding(s):")
    for f in findings:
        print(f"  - {f.text!r} -> {f.exemption.value} ({f.confidence:.0%}): {f.reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
