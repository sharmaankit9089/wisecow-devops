"""Summarize Apache or Nginx common and combined access logs."""
import argparse
from collections import Counter
from contextlib import nullcontext
import gzip
import json
import re
import sys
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
        "server_error_percent": round(100 * failures / total, 2) if total else 0.0,
        "status_counts": dict(sorted(statuses.items())),
        "top_pages": dict(pages.most_common(top)),
        "top_clients": dict(clients.most_common(top)),
    }


def format_text(report):
    lines = [
        f"Requests: {report['requests']} (skipped: {report['skipped_lines']})",
        f"404 errors: {report['errors_404']} | 5xx errors: {report['errors_5xx']} ({report['server_error_percent']:.2f}%)",
    ]
    for label, key in (
        ("Top pages", "top_pages"),
        ("Top missing pages", "top_missing_pages"),
        ("Top clients", "top_clients"),
        ("Status counts", "status_counts"),
    ):
        if report[key]:
            items = ", ".join(f"{name}={count}" for name, count in report[key].items())
            lines.append(f"{label}: {items}")
    return "\n".join(lines)


def _iter_lines(paths):
    for path in paths:
        if path == "-":
            ctx = nullcontext(sys.stdin)
        else:
            opener = gzip.open if path.lower().endswith(".gz") else open
            ctx = opener(path, "rt", encoding="utf-8", errors="replace")
        with ctx as stream:
            yield from stream


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+", help="log file path(s), or '-' for stdin")
    parser.add_argument("--top", type=int, default=5)
    parser.add_argument("--format", choices=("json", "text"), default="json")
    args = parser.parse_args()
    if args.top < 1:
        parser.error("--top must be positive")
    try:
        report = analyze(_iter_lines(args.logs), args.top)
    except (OSError, EOFError, zlib.error) as exc:
        parser.error(str(exc))
    print(format_text(report) if args.format == "text" else json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
