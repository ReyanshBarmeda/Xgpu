#!/usr/bin/env python3
"""Summarize LibreLane signoff metrics and fail on anything that blocks a tapeout.

usage: signoff_summary.py <final/metrics.json> [summary.md]

Blocking (non-zero count fails the job): DRC errors (Magic / KLayout / router), LVS errors,
setup and hold timing violations in any corner, antenna violations, XOR differences,
unmapped cells, inferred latches and synthesis check errors.
Reported only: max slew / cap / fanout violations, lint warnings, and the informational metrics.
"""
import json
import re
import sys

BLOCKING = re.compile(
    r"(drc_error|drc_errors|lvs_error|setup_vio__count|hold_vio__count|"
    r"antenna__violating__nets|xor_difference|instance_unmapped|inferred_latch|"
    r"check_error|lint_error)"
)
WARNING = re.compile(r"(max_slew_violation|max_cap_violation|max_fanout_violation|lint_warning)")
INFO = [
    "design__instance__count",
    "design__instance__utilization",
    "design__instance__area",
    "design__core__bbox",
    "design__die__bbox",
    "timing__setup__ws",
    "timing__hold__ws",
    "power__total",
]


def is_nonzero(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value != 0


def main() -> int:
    if len(sys.argv) not in (2, 3):
        print(__doc__)
        return 2
    with open(sys.argv[1]) as handle:
        metrics = json.load(handle)

    # `route__drc_errors__iter:N` are per-iteration counts of the detailed router (they start high
    # and converge to 0); only the final value (`route__drc_errors`) and the signoff DRC count.
    def is_final(key: str) -> bool:
        return "__iter:" not in key

    blocking = {
        k: v for k, v in metrics.items() if BLOCKING.search(k) and is_final(k) and is_nonzero(v)
    }
    warnings = {k: v for k, v in metrics.items() if WARNING.search(k) and is_nonzero(v)}
    checked = [k for k in metrics if BLOCKING.search(k) and is_final(k)]

    lines = ["### Signoff summary", ""]
    lines.append(f"- Blocking metrics checked: {len(checked)}")
    if blocking:
        lines.append(f"- **Blocking violations: {len(blocking)}**")
        lines += [f"  - `{k}` = {v}" for k, v in sorted(blocking.items())]
    else:
        lines.append("- Blocking violations: none")
    if warnings:
        lines.append(f"- Warnings (non-blocking): {len(warnings)}")
        lines += [f"  - `{k}` = {v}" for k, v in sorted(warnings.items())]
    info = {
        k: v for k, v in metrics.items() if any(k == name or k.startswith(name + "__") for name in INFO)
    }
    if info:
        lines += ["", "| Metric | Value |", "| --- | --- |"]
        lines += [f"| `{k}` | {v} |" for k, v in sorted(info.items())]

    text = "\n".join(lines)
    print(text)
    if len(sys.argv) == 3:
        with open(sys.argv[2], "a") as handle:
            handle.write(text + "\n")

    if not checked:
        print("ERROR: no signoff metrics found; the flow did not reach signoff", file=sys.stderr)
        return 1
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
