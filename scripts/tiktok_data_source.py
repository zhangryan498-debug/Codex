"""Fetch TikTok data from a confirmed free Monid endpoint, with a fallback reason."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import subprocess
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


def usd_amount(amount, currency):
    if isinstance(amount, dict):
        if currency not in (None, "USD"):
            return None
        currency, amount = amount.get("currency"), amount.get("value")
    if currency != "USD" or type(amount) not in (int, float):
        return None
    if type(amount) is float and not math.isfinite(amount):
        return None
    return amount


def fetch_monid(post, provider, endpoint, body, required):
    """Return (payload, fallback_reason). Callers supply endpoint-specific input and fields."""
    identity = {"provider": provider, "endpoint": endpoint}
    try:
        details = post("inspect", identity)
        price = details.get("price")
        if (details.get("provider") != provider or details.get("endpoint") != endpoint
                or not isinstance(price, dict)
                or price.get("type") not in ("PER_CALL", "PER_RESULT")):
            return None, "Monid price unconfirmed"
        if price["type"] == "PER_RESULT" and "flatFee" not in price:
            return None, "Monid price unconfirmed"
        currency = price.get("currency")
        amount = usd_amount(price.get("amount"), currency)
        flat_fee = price.get("flatFee")
        fee = 0 if flat_fee is None else usd_amount(flat_fee, currency)
        if amount is None or fee is None:
            return None, "Monid price unconfirmed"
        if amount != 0 or fee != 0:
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


def fetch_content_video(video_id, monid_post, fastmoss_fetch):
    """Return single-video metadata with the source of the matched record."""
    def from_monid():
        if monid_post is None:
            return None, "Monid unavailable"
        payload, reason = fetch_monid(
            monid_post, "sft", "/free/tiktok/video",
            {"input": {"video": video_id}}, ["/id", "/views"],
        )
        if reason is not None:
            return None, reason
        if str(payload["id"]) != video_id:
            return None, "Monid video ID mismatch"
        if type(payload["views"]) is not int or payload["views"] < 0:
            return None, "Monid field invalid"
        return payload, None

    return fetch_tiktok(from_monid, fastmoss_fetch, "FastMoss")


def fastmoss_product_video(video_id, product_id):
    """Search one FastMoss product-video page for an exact video match."""
    try:
        response = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "RemoteSigned", "-File",
             str(ROOT / "scripts/fastmoss_openapi.ps1"),
             "-Endpoint", "/product/v1/videoList", "-ReadBodyFromStdin"],
            input=json.dumps({"filter": {"product_id": product_id}, "page": 1, "pagesize": 10}),
            capture_output=True, encoding="utf-8", timeout=45, check=True,
        )
        rows = read_pointer(json.loads(response.stdout), "/response/data/list")
    except (OSError, ValueError, subprocess.SubprocessError):
        print("FastMoss video lookup failed", file=sys.stderr)
        return None
    if not isinstance(rows, list):
        return None
    return next((row for row in rows if isinstance(row, dict)
                 and str(row.get("video_id")) == video_id
                 and str(row.get("product_id")) == product_id
                 and re.fullmatch(r"[0-9]+", str(row.get("play_count")))), None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    discover = commands.add_parser("discover")
    discover.add_argument("need", help="Short TikTok data need and site")
    video = commands.add_parser("video", help="Collect one public TikTok video by ID")
    video.add_argument("video_id")
    video.add_argument("--fastmoss-product-id", help="Allow one FastMoss fallback call for this product")
    run = commands.add_parser("run")
    run.add_argument("--provider", required=True)
    run.add_argument("--endpoint", required=True)
    run.add_argument("--require", action="append", required=True, help="Required JSON pointer in output")
    args = parser.parse_args()
    if args.command == "video":
        for label, identifier in (("video ID", args.video_id), ("product ID", args.fastmoss_product_id)):
            if identifier is not None and not re.fullmatch(r"[0-9]{1,25}", identifier):
                parser.error(f"{label} must contain 1 to 25 digits")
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
    if not key and args.command != "video":
        print(json.dumps({"data": None, "source": None, "fallback_reason": "Monid unavailable"}))
        return 2

    def post(operation, payload):
        return request(key, operation, payload)

    if args.command == "video":
        def fallback():
            if args.fastmoss_product_id is not None:
                return fastmoss_product_video(args.video_id, args.fastmoss_product_id)
            return None

        result = fetch_content_video(args.video_id, post if key else None, fallback)
    elif args.command == "discover":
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
