"""Summarize Apache or Nginx common and combined access logs."""
import argparse
from collections import Counter
import gzip
import json
import re
import zlib

ENTRY = re.compile(
    r'^(?P<client>\S+) \S+ \S+ \[[^]]+\] '
    r'"(?:-|[^"\s]+ (?P<target>[^"\s]+) HTTP/[0-9]+(?:\.[0-9]+)?)" '
    r'(?P<status>[1-5][0-9]{2}) (?:[0-9]+|-)(?:\s|$)'
)


def analyze(lines, top=5):
    pages, clients, statuses = Counter(), Counter(), Counter()
    missing = Counter()
    skipped = 0
    for line in lines:
        match = ENTRY.match(line)
        if not match:
            skipped += 1
            continue
        status = match["status"]
        clients[match["client"]] += 1
        statuses[status] += 1
        # An early timeout can produce a valid record without a request line.
        if match["target"] is not None:
            path = match["target"].partition("?")[0]
            pages[path] += 1
            if status == "404":
                missing[path] += 1
    total = sum(statuses.values())
    failures = sum(count for code, count in statuses.items() if code.startswith("5"))
    return {
        "requests": total,
        "skipped_lines": skipped,
        "errors_404": statuses["404"],
        "top_missing_pages": dict(missing.most_common(top)),
        "errors_5xx": failures,
        "server_error_percent": round(100 * failures / total, 2) if total else 0,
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
    except (OSError, EOFError, zlib.error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
