"""Probe an application's HTTP status without following redirects."""
import argparse
from datetime import datetime, timezone
import http.client
import json
import ssl
import time
from urllib.parse import quote, urlsplit


def check(url, timeout=5, ca=None, expect=None):
    if any(ord(c) <= 32 or ord(c) == 127 for c in url):
        raise ValueError("encode spaces and control characters in the URL")
    target = urlsplit(url)
    if target.scheme not in ("http", "https") or not target.hostname:
        raise ValueError("provide an HTTP or HTTPS URL with a host")
    if target.username is not None or target.port == 0:
        raise ValueError("embedded credentials and port zero are unsupported")
    if ca and target.scheme != "https":
        raise ValueError("--ca requires HTTPS")
    options = {"timeout": timeout}
    client = http.client.HTTPConnection
    if target.scheme == "https":
        client = http.client.HTTPSConnection
        options["context"] = ssl.create_default_context(cafile=ca)
    conn = client(target.hostname, target.port, **options)
    try:
        # http.client expects an ASCII request target; preserve existing escapes.
        safe = "/%:@!$&'()*+,;=-._~"
        path = quote(target.path or "/", safe=safe)
        if target.query:
            path += "?" + quote(target.query, safe=safe + "?")
        conn.request("GET", path)
        with conn.getresponse() as response:
            status = response.status
            if not 200 <= status < 300:
                return False, f"HTTP {status}"
            if expect and expect.encode("utf-8") not in response.read(65536):
                return False, f"HTTP {status}, expected text missing"
            return True, f"HTTP {status}"
    except http.client.InvalidURL as exc:
        raise ValueError(str(exc)) from exc
    except (OSError, http.client.HTTPException) as exc:
        return False, str(exc)
    finally:
        conn.close()


def _append_log(path, line):
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"{datetime.now(timezone.utc).isoformat()} | {line}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--timeout", type=float, default=5)
    parser.add_argument("--ca", help="trusted PEM certificate for HTTPS")
    parser.add_argument("--expect", help="require UTF-8 text in the first 64 KiB of the body")
    parser.add_argument("--count", type=int, default=1, help="number of probes")
    parser.add_argument("--interval", type=float, default=1, help="seconds between probes")
    parser.add_argument("--log", help="append timestamped probe results to a file")
    parser.add_argument("--json", action="store_true", help="emit one JSON report")
    args = parser.parse_args()
    if not 0 < args.timeout <= 300:
        parser.error("timeout must be positive and at most 300 seconds")
    if not 1 <= args.count <= 10000 or not 0 <= args.interval <= 3600:
        parser.error("count must be 1..10000 and interval 0..3600 seconds")
    samples = []
    successes = 0
    for index in range(args.count):
        if index:
            time.sleep(args.interval)
        start = time.monotonic()
        try:
            ok, detail = check(args.url, args.timeout, args.ca, args.expect)
        except (ValueError, OSError, OverflowError, http.client.InvalidURL) as exc:
            parser.error(str(exc))
        elapsed = round((time.monotonic() - start) * 1000, 2)
        state = "UP" if ok else "DOWN"
        successes += int(ok)
        samples.append({"status": state, "detail": detail, "elapsed_ms": elapsed})
        line = f"{state} | {detail} | {elapsed:.0f} ms"
        if args.log:
            try:
                _append_log(args.log, f"{args.url} | {line}")
            except OSError as exc:
                parser.error(str(exc))
        if not args.json:
            print(line, flush=True)
    availability = round(100 * successes / args.count, 2)
    if args.json:
        print(json.dumps({"samples": samples, "availability_percent": availability}))
    elif args.count > 1:
        print(f"Availability: {successes}/{args.count} ({availability:.2f}%)")
    return 0 if successes == args.count else 1


if __name__ == "__main__":
    raise SystemExit(main())
