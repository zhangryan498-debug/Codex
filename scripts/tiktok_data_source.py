"""Fetch TikTok data from a confirmed free Monid endpoint, with a fallback reason."""
import argparse
import json
import os
from pathlib import Path
import sys
from urllib.request import HTTPRedirectHandler, Request, build_opener

API = "https://api.monid.ai/v1/"
ROOT = Path(__file__).resolve().parents[1]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_key():
    key = os.environ.get("MONID_API_KEY", "").strip()
    if key:
        return key
    try:
        with (ROOT / ".env").open(encoding="utf-8-sig") as config:
            for line in config:
                name, sep, value = line.partition("=")
                if sep and name.strip() == "MONID_API_KEY":
                    return value.strip().strip("\x22\x27")
    except OSError:
        pass
    return ""


def request(key, operation, body):
    req = Request(
        API + operation,
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    with build_opener(NoRedirect()).open(req, timeout=30) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object")
    return result


def absent(value):
    return value is None or (
        isinstance(value, (str, list, dict)) and not value
    )


def read_pointer(value, pointer):
    for part in pointer[1:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict):
            value = value.get(part)
        elif isinstance(value, list) and part.isascii() and part.isdecimal():
            index = int(part)
            value = value[index] if index < len(value) else None
        else:
            return None
    return value


def fetch_monid(post, provider, endpoint, body, required):
    """Return (payload, fallback_reason). Callers supply endpoint-specific input and fields."""
    identity = {"provider": provider, "endpoint": endpoint}
    try:
        details = post("inspect", identity)
        price = details.get("price")
        if (details.get("provider") != provider or details.get("endpoint") != endpoint
                or not isinstance(price, dict) or price.get("currency") != "USD"
                or price.get("type") not in ("PER_CALL", "PER_RESULT")):
            return None, "Monid price unconfirmed"
        amount, fee = price.get("amount"), price.get("flatFee")
        if type(amount) not in (int, float) or (
            fee is not None and type(fee) not in (int, float)
        ):
            return None, "Monid price unconfirmed"
        if amount != 0 or fee not in (None, 0):
            return None, "paid endpoint, skipped"
        print("Monid price=0 confirmed", file=sys.stderr, flush=True)
        inputs = {
            parameter: body[name]
            for name, parameter in (("input", "body"), ("query", "queryParams"), ("path", "pathParams"))
            if body.get(name)
        }
        run = post("run", {**identity, "input": inputs})
        response = run.get("providerResponse") or {}
        status = response.get("httpStatus") if isinstance(response, dict) else None
        if run.get("status") != "COMPLETED" or type(status) is not int or not 200 <= status < 300:
            return None, "Monid error"
        data = run.get("output")
        if absent(data):
            return None, "Monid empty"
        if any(absent(read_pointer(data, field)) for field in required):
            return None, "Monid field missing"
        return data, None
    except (OSError, ValueError):
        return None, "Monid error"


def fetch_tiktok(monid, fallback, fallback_source):
    """Fetch with an existing caller-supplied authorized fallback and preserve provenance."""
    data, reason = monid()
    if reason is None:
        return {"data": data, "source": "Monid", "fallback_reason": None}
    data = fallback()
    return {
        "data": data,
        "source": None if absent(data) else fallback_source,
        "fallback_reason": reason,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    discover = commands.add_parser("discover")
    discover.add_argument("need", help="Short TikTok data need and site")
    run = commands.add_parser("run")
    run.add_argument("--provider", required=True)
    run.add_argument("--endpoint", required=True)
    run.add_argument("--require", action="append", required=True, help="Required JSON pointer in output")
    args = parser.parse_args()
    body = {}
    if args.command == "run":
        if any(not field.startswith("/") for field in args.require):
            parser.error("--require takes a JSON pointer beginning with /")
        try:
            body = json.load(sys.stdin)
        except ValueError:
            parser.error("stdin must contain a JSON object")
        if (not isinstance(body, dict) or set(body) - {"input", "query", "path"}
                or not all(isinstance(value, dict) for value in body.values())):
            parser.error("stdin accepts input, query and path objects only")
    key = read_key()
    if not key:
        print(json.dumps({"data": None, "source": None, "fallback_reason": "Monid unavailable"}))
        return 2

    def post(operation, payload):
        return request(key, operation, payload)

    if args.command == "discover":
        try:
            print(json.dumps(post("discover", {"query": f"TikTok {args.need}", "tags": ["free"]})))
            return 0
        except (OSError, ValueError):
            result = {"data": None, "source": None, "fallback_reason": "Monid error"}
    else:
        data, reason = fetch_monid(post, args.provider, args.endpoint, body, args.require)
        result = {"data": data, "source": "Monid" if reason is None else None,
                  "fallback_reason": reason}
    print(json.dumps(result))
    return 0 if result["source"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
