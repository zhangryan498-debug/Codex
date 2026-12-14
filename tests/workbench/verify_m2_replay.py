"""Verify the M1-to-M2 offline journey, including real browser readback."""
from contextlib import contextmanager, nullcontext
from hashlib import sha256
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
from threading import Thread
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
LISTING = "/api/m2/listing"
DRY = LISTING + "/dry-run"
VALIDATE = LISTING + "/validate"
RECONCILE = LISTING + "/reconcile"
M1_DRAFT = "/api/m1/draft"
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
ACCEPTED = "SIMULATED_DRY_RUN_ACCEPTED"
UNCERTAIN = "SIMULATED_SUBMIT_UNCERTAIN"
HISTORICAL = "M2_BLOCKED_HISTORICAL"
INELIGIBLE = "M2_BLOCKED_INELIGIBLE_DECISION"


class Audit:
    def __init__(self, root):
        self.root = root
        self.port = None
        self.external = []
        self.outside = []
        self.writes = None

    def __call__(self, event, args):
        if event.startswith("socket."):
            if event in ("socket.connect", "socket.bind", "socket.sendto"):
                expected = ("127.0.0.1", self.port)
                if self.port is None or args[1] != expected:
                    self.external.append(event)
                    raise AssertionError(f"Unapproved socket operation: {event}")
            elif event in ("socket.getaddrinfo", "socket.gethostbyname",
                           "socket.gethostbyaddr", "socket.getnameinfo"):
                self.external.append(event)
                raise AssertionError(f"Name lookup is outside the replay: {event}")
        if event == "open":
            paths = args[:1] if args[2] & WRITE_FLAGS else ()
        elif event in ("os.rename", "os.link", "os.symlink"):
            paths = args[:2]
        elif event in ("os.mkdir", "os.rmdir", "os.remove", "os.chmod", "os.utime",
                       "os.truncate", "os.chown", "os.setxattr", "os.removexattr"):
            paths = args[:1]
        else:
            paths = ()
        for raw in paths:
            if not isinstance(raw, (str, bytes, os.PathLike)):
                continue
            target = Path(os.fsdecode(raw)).absolute()
            if not target.resolve().is_relative_to(self.root):
                self.outside.append(event)
                raise AssertionError(f"Write outside disposable root: {event}")
            if self.writes is not None:
                self.writes.append(event)

    @contextmanager
    def read_only(self):
        self.writes = []
        try:
            yield
        finally:
            writes, self.writes = self.writes, None
            assert not writes, writes

    def counts(self):
        return {"external_requests": len(self.external), "outside_writes": len(self.outside)}


def emit(value):
    print(json.dumps(value, ensure_ascii=False), flush=True)


def fixture_server(root, audit):
    # Test-only imports. Production starts with the normal Workbench and Handler.
    import verify_m2_route as r
    from m2_case import CASE, SELLER
    from run_workbench_tests import bind_qa_port, reserved_ports
    from verify_m1_seller_mapping import Handler

    class Replay(r.RouteTest):
        def setUp(self):
            self.profile = self.enterContext(tempfile.TemporaryDirectory(prefix="case-", dir=root))
            self.case = r.M2Case(self.profile)
            self.addCleanup(self.case.close)
            self.app = self.case.app
            self.screening = self.case.first
            self.store = r.manifest.SourceStore(self.app)
            self.second = None
            self.draft_id = None
            self.crash = None

        def info(self, screen):
            task = json.loads((self.app.tasks_dir / screen / "task.json").read_bytes())
            self.app.store[screen] = dict(task, kind="role_tool", created_at=r.FIRST, updated_at=r.FIRST,
                                          name="PH screening", message="", local_files={})
            return {"screen": screen, "profile": self.case.profile.name, "seller": SELLER}

        def pin_draft(self):
            self.decision, = self.app.m1.decisions.read_history(CASE)
            self.decision_id = self.decision["decision_id"]
            assert self.decision["actor_choice"] == "prepare"
            assert self.decision["decision_revision"] == 1
            with audit.read_only():
                status, view = self.call("GET", f"{M1_DRAFT}?screening={self.screening}")
                assert status == 200, view
            draft = view["current_draft"]
            assert view["can_reuse"] is True and draft["reuse_allowed"] is True
            assert view["state"] == "LOCAL_SYNTHETIC_DRAFT", view.keys()
            self.draft_id = draft["draft_task_id"]
            self.ready()

        def seed_prepare(self):
            self.decision = self.case.decide(self.screening)
            self.case.save_draft(self.screening, self.decision)
            self.pin_draft()

        def call(self, method, route, payload=None):
            host = f"127.0.0.1:{server.server_port}"
            headers = {"Host": host}
            if payload is not None:
                headers.update({"Origin": f"http://{host}", "X-DT-Local": "1",
                                "Content-Type": "application/json"})
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=12)
            try:
                connection.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                connection.sock.settimeout(12)
                connection.sock.connect(("127.0.0.1", server.server_port))
                connection.request(method, route, None if payload is None else json.dumps(payload), headers)
                response = connection.getresponse()
                assert response.getheader("Cache-Control") == "no-store"
                assert response.getheader("X-Content-Type-Options") == "nosniff"
                assert response.getheader("Referrer-Policy") == "no-referrer"
                assert response.getheader("Content-Security-Policy")
                return response.status, json.loads(response.read())
            finally:
                connection.close()

        def ledger(self):
            def hashes(folder):
                return {p.relative_to(self.case.profile).as_posix(): sha256(p.read_bytes()).hexdigest()
                        for p in sorted(folder.rglob("*")) if p.is_file()}

            drafts = [p.parent for p in self.app.tasks_dir.glob(f"*/{r.listing.FILES['json']}")
                      if json.loads(p.read_bytes())["tool_id"] == r.listing.DRAFT]
            assert [p.name for p in drafts] == [self.draft_id]
            draft, = drafts
            assert {p.name for p in draft.iterdir()} == set(r.listing.FILES.values())
            decisions = self.app.m1.decisions.read_history(CASE)
            return {"draft": hashes(draft), "journal": hashes(self.app.m2_journal.root),
                    "decisions": decisions}

        def prove(self):
            reservation, = self.app.m2_journal.root.rglob("*.json")
            envelope = json.loads(reservation.read_bytes())["value"]["envelope"]
            actual = {row["path"]: row["proposed"] for row in envelope["payload"]["fields"]}
            proof = r.encode(r.simulation.finish_simulation(envelope, actual, completion="complete"))
            self.reopen(lambda ident: proof if ident == envelope["envelope_id"] else None)
            server.workbench = self.app

        def action(self, name, data):
            screen = self.second or self.screening
            if name == "prepare-sources":
                self.pin_draft()
            elif name == "restart":
                before = r.snapshot(self.case.profile)
                self.reopen()
                server.workbench = self.app
                assert r.snapshot(self.case.profile) == before
            elif name == "ledger":
                return self.ledger()
            elif name == "renewal" or name == "red-line":
                self.second = screen = self.case.successor(stop=name == "red-line")
            elif name == "stop":
                stopped, created = self.app.record_m1_system_stop(
                    screen, parent_decision_id=self.decision_id, idempotency_key="m2-r-stop",
                    reason="The later synthetic observation withdrew the supply commitment.",
                )
                assert created is True
                return stopped
            elif name == "defer":
                return self.case.decide(screen, choice="defer",
                                        parent=self.decision_id if self.second else None, key="m2-r-defer")
            elif name == "crash":
                # Failure is injected after the real journal reservation. No HTTP hook.
                def crash(_):
                    raise RuntimeError("Synthetic interruption after reservation")
                self.crash = patch.object(r.simulation, "simulate", side_effect=crash)
                self.crash.start()
                self.addCleanup(self.crash.stop)
            elif name == "proof":
                self.prove()
            elif name == "journal-count":
                return len(list(self.app.m2_journal.root.rglob("*.json")))
            elif name == "api":
                with audit.read_only() if data["read_only"] else nullcontext():
                    return self.call(data["method"], data["path"], data.get("body"))
            else:
                raise AssertionError(name)
            return self.info(screen)

    def listen(port):
        audit.port = port
        with patch("socket.getfqdn", return_value="127.0.0.1"):
            return ThreadingHTTPServer(("127.0.0.1", port), Handler)

    with bind_qa_port(listen) as server:
        assert server.server_port not in reserved_ports()
        worker = Thread(target=server.serve_forever)
        worker.start()
        case = None
        try:
            emit({"port": server.server_port})
            for line in sys.stdin:
                message = json.loads(line)
                name = message["name"]
                if name == "end":
                    break
                if name == "fresh":
                    if case is not None:
                        assert case.doCleanups()
                    case = Replay()
                    case.setUp()
                    server.workbench = case.app
                    if message.get("prepared"):
                        case.seed_prepare()
                    result = case.info(case.screening)
                else:
                    result = case.action(name, message)
                emit(result)
        finally:
            server.shutdown()
            worker.join()
            if case is not None:
                assert case.doCleanups()
    assert audit.counts() == {"external_requests": 0, "outside_writes": 0}
    emit(audit.counts())


def verify_wording(snapshots, audit):
    # Invoke Mode A directly, in a child with the same audit guard as HTTP.
    import verify_m2_wording as wording

    # The standalone temp picker can prefer a shorter path outside the replay.
    with patch.object(wording, "_pick_short_temp_base", return_value=audit.root):
        code = wording.main(["--snapshots-dir", str(snapshots)])
    assert audit.counts() == {"external_requests": 0, "outside_writes": 0}
    return code


def verify(root):
    node = shutil.which("node")
    assert node, "Node must already be installed"
    env = {**os.environ, "DT_M2R_ROOT": str(root), "DT_M2R_PYTHON": sys.executable,
           "PYTHONDONTWRITEBYTECODE": "1", "TEMP": str(root), "TMP": str(root), "TMPDIR": str(root)}
    env.pop("NODE_OPTIONS", None)
    print(f"Runtime Python={sys.executable} Node={node} TEMP={root} ({len(str(root))} chars)", flush=True)
    subprocess.run([node, str(HERE / "m2-replay.cjs")], cwd=PROJECT, env=env, check=True, timeout=240)
    snapshots = root / "snapshots"
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), "--wording", str(snapshots)],
        cwd=PROJECT, env=env, stdout=subprocess.PIPE, text=True, encoding="utf-8", timeout=90,
    )
    print(result.stdout, end="", flush=True)
    result.check_returncode()
    wording = json.loads(result.stdout)
    assert wording["status"] == "PASS" and wording["mode"] == "snapshots_dir"
    assert wording["browser_invoked"] is False and wording["external_requests"] == 0
    assert wording["intact_audit"]["total_errors"] == 0
    for name, key, expected in (("seeded_faults", "detected", 18), ("text_only_fault_tests", "passed", 21),
                                ("malformed_input_tests", "passed", 105)):
        assert wording[name]["total"] == wording[name][key] == expected
    for flag in ("commercial_signoff", "native_language_hs08_signoff"):
        assert wording[flag] is False
    assert set(wording["hs_open"]) == {f"HS-{n:02}" for n in range(1, 9)}
    assert {p.name for p in root.iterdir()} == {"snapshots"}, sorted(p.name for p in root.iterdir())
    assert not list(PROJECT.rglob("*.pyc")) and not list(PROJECT.rglob("__pycache__"))


def main():
    if not sys.dont_write_bytecode or not sys.flags.utf8_mode or not __debug__:
        raise SystemExit("Run with python -B -X utf8 and assertions enabled.")
    if len(sys.argv) > 1:
        root = Path(os.environ["DT_M2R_ROOT"]).resolve(strict=True)
        assert len(str(root)) <= 81 and Path(tempfile.gettempdir()).resolve() == root
        audit = Audit(root)
        sys.addaudithook(audit)
        if sys.argv[1:] == ["--serve"]:
            fixture_server(root, audit)
            return 0
        assert len(sys.argv) == 3 and sys.argv[1] == "--wording"
        return verify_wording(Path(sys.argv[2]), audit)
    base = Path(tempfile.gettempdir()).resolve(strict=True)
    if len(str(base)) > 67 and os.name == "nt":
        base = Path("C:/tmp").resolve(strict=True)
    assert len(str(base)) <= 67, "Use a shorter existing TEMP/TMP directory"
    with tempfile.TemporaryDirectory(prefix="m2r-", dir=base) as temporary:
        root = Path(temporary).resolve()
        verify(root)
    assert not root.exists()
    emit({"status": "PASS", "external_requests": 0, "outside_writes": 0,
          "leftover_temp_roots": 0, "stray_owned_processes": 0, "bytecode_caches": 0})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
