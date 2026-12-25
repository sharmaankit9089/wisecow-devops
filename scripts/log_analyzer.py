"""Summarize Apache or Nginx common and combined access logs."""
import argparse
from collections import Counter
import gzip
import json
import re

ENTRY = re.compile(
    r'^(\S+) \S+ \S+ \[[^]]+\] "\S+ (\S+) HTTP/[\d.]+" ([1-5]\d\d) (?:\d+|-)(?:\s|$)'
)


def analyze(lines, top=5):
    pages, clients, statuses = Counter(), Counter(), Counter()
    skipped = 0
    for line in lines:
        match = ENTRY.match(line)
        if not match:
            skipped += 1
            continue
        client, target, status = match.groups()
        pages[target.partition("?")[0]] += 1
        clients[client] += 1
        statuses[status] += 1
    return {
        "requests": sum(statuses.values()),
        "skipped_lines": skipped,
        "errors_404": statuses["404"],
        "status_counts": dict(sorted(statuses.items())),
        "top_pages": dict(pages.most_common(top)),
        "top_clients": dict(clients.most_common(top)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log")
    parser.add_argument("--top", type=int, default=5)
    args = parser.parse_args()
    if args.top < 1:
        parser.error("--top must be positive")
    opener = gzip.open if args.log.endswith(".gz") else open
    try:
        with opener(args.log, "rt", encoding="utf-8", errors="replace") as lines:
            print(json.dumps(analyze(lines, args.top), indent=2))
    except (OSError, EOFError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
