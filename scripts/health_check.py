"""Probe an application's HTTP status without following redirects."""
import argparse
import http.client
import ssl
import time
from urllib.parse import urlsplit


def check(url, timeout=5, ca=None):
    target = urlsplit(url)
    if target.scheme not in ("http", "https") or not target.hostname:
        raise ValueError("provide an HTTP or HTTPS URL with a host")
    options = {"timeout": timeout}
    client = http.client.HTTPConnection
    if target.scheme == "https":
        client = http.client.HTTPSConnection
        options["context"] = ssl.create_default_context(cafile=ca)
    conn = client(target.hostname, target.port, **options)
    try:
        path = target.path or "/"
        if target.query:
            path += "?" + target.query
        conn.request("GET", path)
        status = conn.getresponse().status
        return 200 <= status < 300, f"HTTP {status}"
    except (OSError, http.client.HTTPException) as exc:
        return False, str(exc)
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--timeout", type=float, default=5)
    parser.add_argument("--ca", help="trusted PEM certificate for HTTPS")
    args = parser.parse_args()
    if not 0 < args.timeout <= 300:
        parser.error("timeout must be positive and at most 300 seconds")
    start = time.monotonic()
    try:
        ok, detail = check(args.url, args.timeout, args.ca)
    except (ValueError, OSError, OverflowError) as exc:
        parser.error(str(exc))
    elapsed = (time.monotonic() - start) * 1000
    print(f"{'UP' if ok else 'DOWN'} | {detail} | {elapsed:.0f} ms")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
