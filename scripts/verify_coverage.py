#!/usr/bin/env python3
"""Coverage check: spoken text in a labelled script vs its source segment.

Usage: verify_coverage.py <source.txt> <script.txt> [threshold=0.99]
Script lines are labelled narrator/male/female turns; labels are stripped.
Comparison ignores whitespace and punctuation. Exit 1 if below threshold.
"""
import re
import sys
from difflib import SequenceMatcher

LABEL = re.compile(r"^[^:：]{1,6}\s*[:：]\s*", re.M)
IGNORE = re.compile(r"[\s，。！？、；：「」『』“”‘’（）()【】\[\]…—·,.!?;:\"'~\-*#/\\|<>]+")


def norm(text):
    return IGNORE.sub("", text)


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    threshold = float(sys.argv[3]) if len(sys.argv) > 3 else 0.99
    with open(sys.argv[1], encoding="utf-8") as f:
        source = norm(f.read())
    with open(sys.argv[2], encoding="utf-8") as f:
        script = norm(LABEL.sub("", f.read()))
    if not source:
        print("empty source")
        return 2
    ratio = SequenceMatcher(None, source, script, autojunk=False).ratio()
    print("source=%d script=%d coverage=%.4f threshold=%.2f" % (len(source), len(script), ratio, threshold))
    return 0 if ratio >= threshold else 1


if __name__ == "__main__":
    raise SystemExit(main())
