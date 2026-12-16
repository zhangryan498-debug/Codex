"""Local gflow CLI schema probe; generation requires provider-side billing guards."""

import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
from threading import Thread
from time import monotonic, time

from provider_google_flow import (
    CONSENT_SECONDS, Command, Evidence, ImageQuota, Request, Result, Scope,
    Selection, VideoQuote, _choice, _request_error, _unknown, _valid_id, _valid_scope,
)


# CLI spellings from gflow-cli 0.111.0, separate from the adapter's operation names.
_CLI_MODELS = {"image": "nano2", "video": "veo-lite"}
_REVIEWED_VERSION = "0.111.0"
_MAX_OUTPUT = 32 * 1024
_TIMEOUT = 5
_CLEANUP_TIMEOUT = 1


def _read_schema(executable: Path, command: tuple[str, str]) -> object:
    """Cap the pipe read and discard diagnostics, including on timeout."""
    deadline = monotonic() + _TIMEOUT
    output: Queue[bytes] = Queue(maxsize=1)
    # RootGroup.parse_args answers this exact help request before CLI bootstrap.
    env = {name: os.environ[name] for name in ("SystemRoot",) if name in os.environ}
    process = subprocess.Popen(
        (str(executable), *command, "--help", "--json"),
        shell=False, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, cwd=executable.parent, env=env,
    )

    def capture() -> None:
        try:
            with process.stdout as pipe:
                raw = pipe.read(_MAX_OUTPUT + 1)
        except OSError:
            raw = b""
        output.put_nowait(raw)

    reader_started = False
    try:
        reader = Thread(target=capture, daemon=True)
        reader.start()
        reader_started = True
        raw = output.get(timeout=max(0, deadline - monotonic()))
        if len(raw) > _MAX_OUTPUT:
            return None
        if process.wait(timeout=max(0, deadline - monotonic())) == 0:
            return json.loads(raw.decode("utf-8"))
    except (Empty, subprocess.TimeoutExpired, ValueError, RecursionError):
        return None
    finally:
        cleanup_deadline = monotonic() + _CLEANUP_TIMEOUT
        try:
            if process.poll() is None:
                process.kill()
                try:
                    process.wait(timeout=max(0, cleanup_deadline - monotonic()))
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if reader_started:
                # The reader owns stdout until the read unblocks after child termination.
                reader.join(timeout=max(0, cleanup_deadline - monotonic()))
            else:
                process.stdout.close()
    return None


def _supports_model(payload: object, command: tuple[str, str], alias: str) -> bool:
    if (not isinstance(payload, dict) or type(payload.get("schema")) is not int
            or payload["schema"] != 1 or payload.get("name") != "gflow"
            or payload.get("version") != _REVIEWED_VERSION):
        return False
    entries = payload.get("commands")
    if not isinstance(entries, list) or len(entries) != 1:
        return False
    entry = entries[0]
    if not isinstance(entry, dict) or entry.get("path") != list(command):
        return False
    params = entry.get("params")
    if not isinstance(params, list):
        return False
    models = [p for p in params if isinstance(p, dict) and p.get("name") == "--model"]
    if len(models) != 1:
        return False
    choices = models[0].get("choices")
    return isinstance(choices, list) and alias in choices


class GoogleFlowCliTransport:
    """The host supplies an absolute, trusted installation path outside task input."""

    def __init__(self, executable: Path, *, clock=time):
        # Batch files can route through a Windows shell even with shell=False.
        if not executable.is_absolute() or (os.name == "nt" and executable.suffix.lower() != ".exe"):
            raise ValueError("invalid CLI executable")
        self._executable = executable
        self._clock = clock

    def probe(self, selection: Selection) -> Evidence:
        modes = frozenset()
        if _valid_id(selection.profile) and _choice(selection):
            alias = _CLI_MODELS[selection.modality]
            command = (selection.modality, selection.mode)
            try:
                exe = self._executable.resolve(strict=True)
                if exe.is_file() and (os.name != "nt" or exe.suffix.lower() == ".exe"):
                    if _supports_model(_read_schema(exe, command), command, alias):
                        modes = frozenset({(selection.model, selection.mode)})
            except (OSError, RuntimeError):
                pass
        # Help proves CLI syntax. Profile health, retirement and guarded operations remain unknown.
        return Evidence(selection.profile, frozenset(), None, None, modes, False, None)

    def quote(self, request: Request) -> ImageQuota | VideoQuote | None:
        # Neither an atomic image quota guard nor an exact video quote guard is verified.
        return None

    def submit(self, command: Command) -> Result:
        request = command.request
        if _request_error(request) is None:
            now = self._clock()
            expiry = command.consent_expires_at
            if type(expiry) not in (int, float) or not now < expiry <= now + CONSENT_SECONDS:
                return Result(request.scope, "blocked", "consent_stale")
        # The adapter accepts this pre-submit denial when approved billing cannot be verified.
        return Result(request.scope, "blocked", "billing_changed")

    def lookup(self, scope: Scope, provider_job_id: str | None) -> Result:
        # tasks/get is an MCP queue operation. No exact-job CLI read has been verified.
        job_id = provider_job_id if _valid_scope(scope) and _valid_id(provider_job_id) else None
        return _unknown(scope, job_id)
