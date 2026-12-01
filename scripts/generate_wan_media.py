"""Generate a Wan image or video and save a local receipt."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

ASSET_ROOT = Path(r"C:\assets\D&T")
REGIONS = ("cn-beijing", "ap-southeast-1")
MODELS = {"image": "wan2.7-image-pro", "video": "wan3.0-video"}
SUFFIXES = {"image": ".png", "video": ".mp4"}
VIDEO_TIMEOUT = 900
POLL_INTERVAL = 15
JSON_LIMIT = 1024 * 1024
MEDIA_LIMIT = 64 * 1024 * 1024


class WanError(Exception):
    """A diagnostic safe to show without the provider body or result URL."""


class InputError(WanError):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse can echo a credential accidentally passed on the command line.
        super().error("invalid arguments (see --help)")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def as_dict(value):
    return value if isinstance(value, dict) else {}


class WanClient:
    def __init__(self, region, workspace_id, key):
        self.base_url = f"https://{workspace_id}.{region}.maas.aliyuncs.com/api/v1"
        self.key = key
        self.http = build_opener(NoRedirect())
        self.request_id = None
        self.task_id = None

    def safe_token(self, value):
        if (
            isinstance(value, str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value)
            and self.key.lower() not in value.lower()
        ):
            return value
        return None

    def error(self, stage, detail=None, response=None):
        body = as_dict(response)
        output = as_dict(body.get("output"))
        fields = [stage]
        if detail:
            fields.append(detail)
        code = self.safe_token(body.get("code") or output.get("code"))
        request_id = self.safe_token(body.get("request_id")) or self.request_id
        task_id = self.task_id or self.safe_token(output.get("task_id"))
        for label, value in (("code", code), ("request_id", request_id), ("task_id", task_id)):
            if value:
                fields.append(f"{label}={value}")
        return WanError(" | ".join(fields))

    def read(self, request, stage, limit, deadline, request_timeout):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise self.error(stage, "deadline exceeded")
        try:
            with self.http.open(request, timeout=min(remaining, request_timeout)) as response:
                data = response.read(limit + 1)
                expected_length = response.headers.get("Content-Length")
        except HTTPError as exc:
            body = None
            with exc:
                if limit == JSON_LIMIT:
                    try:
                        body = json.loads(exc.read(JSON_LIMIT + 1))
                    except (ValueError, OSError, HTTPException, RecursionError):
                        pass
            raise self.error(stage, f"HTTP {exc.code}", body) from None
        except (TimeoutError, URLError) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            detail = "request timed out" if isinstance(reason, TimeoutError) else "transport error"
            raise self.error(stage, detail) from None
        except (OSError, ValueError, HTTPException):
            raise self.error(stage, "transport error") from None
        if time.monotonic() >= deadline:
            raise self.error(stage, "deadline exceeded")
        if len(data) > limit:
            raise self.error(stage, "response exceeded size limit")
        if expected_length is not None and (
            not re.fullmatch(r"[0-9]{1,20}", expected_length) or int(expected_length) != len(data)
        ):
            raise self.error(stage, "Content-Length did not match response bytes")
        return data

    def api(self, path, stage, deadline, payload=None, *, asynchronous=False):
        headers = {"Authorization": f"Bearer {self.key}"}
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if asynchronous:
            headers["X-DashScope-Async"] = "enable"
        request = Request(self.base_url + path, data=data, headers=headers)
        raw = self.read(request, stage, JSON_LIMIT, deadline, 60 if asynchronous or data is None else 300)
        try:
            response = json.loads(raw)
        except (ValueError, RecursionError):
            raise self.error(stage, "invalid JSON response") from None
        if not isinstance(response, dict):
            raise self.error(stage, "invalid JSON response")
        if response.get("code"):
            raise self.error(stage, "provider rejected request", response)
        return response

    def video_url(self, prompt, deadline):
        stage = "video creation"
        response = self.api(
            "/services/aigc/video-generation/video-synthesis",
            stage,
            deadline,
            {"model": MODELS["video"], "input": {"prompt": prompt},
             "parameters": {"resolution": "480P", "ratio": "9:16", "duration": 5}},
            asynchronous=True,
        )
        self.request_id = self.safe_token(response.get("request_id"))
        output = as_dict(response.get("output"))
        self.task_id = self.safe_token(output.get("task_id"))
        if not self.task_id or not self.request_id:
            raise self.error(stage, "missing or unsafe request/task ID", response)
        status = output.get("task_status")
        while status in ("PENDING", "RUNNING"):
            stage = "video status"
            remaining = deadline - time.monotonic()
            if remaining > 0:
                time.sleep(min(POLL_INTERVAL, remaining))
            response = self.api(f"/tasks/{self.task_id}", stage, deadline)
            output = as_dict(response.get("output"))
            if output.get("task_id") != self.task_id:
                raise self.error(stage, "missing or mismatched task ID", response)
            status = output.get("task_status")
        if status != "SUCCEEDED":
            detail = self.safe_token(status) or "missing or invalid task status"
            raise self.error(stage, detail, response)
        served_model = as_dict(response.get("usage")).get("served_model")
        if served_model is not None and served_model != MODELS["video"]:
            raise self.error(stage, "unexpected served model", response)
        return output.get("video_url")

    def image_url(self, prompt, deadline):
        stage = "image creation"
        response = self.api(
            "/services/aigc/multimodal-generation/generation",
            stage,
            deadline,
            {"model": MODELS["image"],
             "input": {"messages": [{"role": "user", "content": [{"text": prompt}]}]},
             "parameters": {"size": "1K", "n": 1}},
        )
        self.request_id = self.safe_token(response.get("request_id"))
        if not self.request_id:
            raise self.error(stage, "missing or unsafe request ID")
        served_model = as_dict(response.get("usage")).get("served_model")
        if served_model is not None and served_model != MODELS["image"]:
            raise self.error(stage, "unexpected served model", response)
        choices = as_dict(response.get("output")).get("choices")
        if isinstance(choices, list) and len(choices) == 1:
            content = as_dict(as_dict(choices[0]).get("message")).get("content")
            if isinstance(content, list):
                images = [item.get("image") for item in content if as_dict(item).get("type") == "image"]
                if len(images) == 1:
                    return images[0]
        raise self.error(stage, "expected one result image")

    def generate(self, kind, prompt):
        if kind == "image":
            url = self.image_url(prompt, time.monotonic() + 300)
        else:
            url = self.video_url(prompt, time.monotonic() + VIDEO_TIMEOUT)

        # Model Studio documents signed OSS media URLs. Keep the API key off downloads.
        try:
            location = urlsplit(url) if isinstance(url, str) else None
        except ValueError:
            location = None
        if (
            location is None
            or location.scheme != "https"
            or not location.path
            or location.fragment
            or not url.isascii()
            or any(ord(char) <= 32 or ord(char) == 127 for char in url)
            or not re.fullmatch(r"[a-z0-9-]+\.oss-[a-z0-9-]+\.aliyuncs\.com", location.netloc)
            or self.key in url
        ):
            raise self.error("download", "missing or invalid signed OSS URL")
        media = self.read(Request(url), "download", MEDIA_LIMIT, time.monotonic() + 120, 120)
        valid = media.startswith(b"\x89PNG\r\n\x1a\n") if kind == "image" else media[4:8] == b"ftyp"
        if not valid:
            raise self.error("download", f"response is not a {SUFFIXES[kind]} file")
        return media


def load_inputs(args):
    try:
        key = (
            args.key_file.read_text(encoding="utf-8-sig")
            if args.key_file is not None else os.environ.get("DASHSCOPE_API_KEY", "")
        ).strip()
    except (OSError, UnicodeError):
        raise InputError("could not read private key file") from None
    if not re.fullmatch(r"[A-Za-z0-9_.~+/=-]{8,512}", key):
        raise InputError("missing or invalid Model Studio API key (DASHSCOPE_API_KEY or --key-file)")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", args.workspace_id):
        raise InputError("invalid workspace ID")
    try:
        prompt = args.prompt_file.read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeError):
        raise InputError("could not read UTF-8 prompt file") from None
    if not prompt.strip():
        raise InputError("prompt file is empty")
    path = args.output
    if (
        not path.is_absolute()
        or not path.is_relative_to(ASSET_ROOT)
        or path.suffix.lower() != SUFFIXES[args.kind]
        or any(
            part == ".." or ":" in part or part.endswith((".", " ")) or Path(part).is_reserved()
            for part in path.parts[1:]
        )
    ):
        raise InputError(f"expected a new absolute {SUFFIXES[args.kind]} path under the asset root")
    try:
        output = path.parent.resolve() / path.name
    except (OSError, RuntimeError):
        raise InputError("could not resolve output directory") from None
    if not output.is_relative_to(ASSET_ROOT):
        raise InputError("output directory resolves outside the asset root")
    if any(key.lower() in value.lower() for value in (prompt, str(output), args.workspace_id)):
        raise InputError("credential found in a generation input")
    return key, prompt, output


def save_generation(output, client, kind, prompt):
    receipt_path = output.with_suffix(".receipt.json")
    owned = []
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        # Reserve both destinations before issuing the only paid POST.
        with output.open("xb") as media_file:
            owned.append(output)
            with receipt_path.open("xb") as receipt_file:
                owned.append(receipt_path)
                media = client.generate(kind, prompt)
                receipt = {
                    "model": MODELS[kind],
                    "request_id": client.request_id,
                    "task_id": client.task_id,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "prompt": prompt,
                    "output_file": str(output),
                    "output_sha256": hashlib.sha256(media).hexdigest(),
                }
                media_file.write(media)
                receipt_file.write((json.dumps(receipt, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    except BaseException:
        for path in reversed(owned):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                print("wan: could not remove a partial output", file=sys.stderr)
        raise
    return receipt


def main(argv=None):
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("kind", choices=MODELS)
    parser.add_argument("--region", required=True, choices=REGIONS)
    parser.add_argument("--workspace-id", required=True)
    parser.add_argument("--prompt-file", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--key-file", type=Path)
    args = parser.parse_args(argv)

    try:
        key, prompt, output = load_inputs(args)
    except InputError as exc:
        print(f"wan: {exc}", file=sys.stderr)
        return 2
    client = WanClient(args.region, args.workspace_id, key)
    try:
        receipt = save_generation(output, client, args.kind, prompt)
    except FileExistsError:
        print("wan: output or receipt already exists", file=sys.stderr)
        return 2
    except (OSError, KeyboardInterrupt) as exc:
        detail = "interrupted" if isinstance(exc, KeyboardInterrupt) else "local I/O error"
        print(f"wan: {client.error('generation', detail)}", file=sys.stderr)
        return 1
    except WanError as exc:
        print(f"wan: {exc}", file=sys.stderr)
        return 1

    print(json.dumps({field: receipt[field] for field in ("request_id", "task_id", "output_sha256")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
