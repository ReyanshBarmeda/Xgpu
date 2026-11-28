#!/usr/bin/env python3
"""Fail the job unless a cocotb results.xml ran the expected number of tests with no failures."""
import sys
import xml.etree.ElementTree as ET


def main() -> int:
    if len(sys.argv) != 4:
        print("usage: check_cocotb_results.py <results.xml> <name> <expected_testcases>")
        return 2
    path, name, expected = sys.argv[1], sys.argv[2], int(sys.argv[3])
    tree = ET.parse(path)
    testcases = tree.findall(".//testcase")
    problems = tree.findall(".//failure") + tree.findall(".//error")
    skipped = tree.findall(".//skipped")
    if len(testcases) != expected:
        print(f"ERROR: {name} executed {len(testcases)} testcase(s), expected {expected}")
        return 1
    if problems or skipped:
        print(f"ERROR: {name} reported {len(problems)} failure(s) and {len(skipped)} skipped test(s)")
        return 1
    print(f"PASS: {name} executed {len(testcases)} testcase(s) with 0 failures")
    return 0


if __name__ == "__main__":
    sys.exit(main())
