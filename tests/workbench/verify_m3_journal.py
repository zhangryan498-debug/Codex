"""Offline M3 journal acceptance with process-fresh OPTION_A attribution."""

import ast
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from importlib.util import find_spec
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import tokenize
import unittest
from unittest.mock import patch
from zoneinfo import TZPATH, ZoneInfo

import verify_m3_key as key_tests


MODULE = "workflow_m3_journal"
KEY = "workflow_m3_identity"
PRODUCTION = key_tests.PRODUCTION
SOURCE = PRODUCTION / f"{MODULE}.py"
SITES = tuple(key_tests.PROFILES)
QA = "bava-tokenplan-new-test-design-qa-"
CORRUPT = "M3_CORRUPT_HISTORY"
CONFLICT = "M3_IDEMPOTENCY_CONFLICT"
UNCERTAIN = "M3_UNCERTAIN_RECONCILIATION_REQUIRED"
STALE = "M3_STALE_PREVIEW"
STAMP = "2026-12-14T08:00:00+08:00"
HITS = []
CALLS = set()
ZONE_FILES = set()
PROOF_FILES = set()
STARTING = False
ACTIVE = False
ATTRIBUTION = True
TEST_ROOT = None
journal = identity = None


def static_scan():
    git = str(key_tests.SYS_GIT) if key_tests.SYS_GIT.is_file() else shutil.which("git")
    tracked = subprocess.check_output(
        [git, "ls-files", "-z", "--", "tools/dt-client-poster-mvp"], cwd=key_tests.ROOT,
    ).decode("utf-8").split("\0")
    paths = {key_tests.ROOT / name for name in tracked if name.endswith(".py")}
    assert SOURCE in paths, "Journal must be staged or committed before verification"
    forbidden = key_tests.BLOCKED_NAMES - {"open", "read", "write"}
    forbidden |= {"__loader__", "sys", "insert", "run_path", "run_module"}
    for path in sorted(paths):
        data = path.read_bytes()
        for node in ast.walk(ast.parse(data, filename=str(path))):
            for module, member in key_tests.imports(node):
                root = module.split(".")[0]
                assert root not in {"tests", "scripts"}, (path, node.lineno)
                assert module or member not in {"tests", "scripts"}, (path, node.lineno)
                if path == SOURCE:
                    assert not getattr(node, "level", 0), node.lineno
                    assert root == KEY or (root in sys.stdlib_module_names
                                           and root not in key_tests.BLOCKED_MODULES), (node.lineno, root)
        if path == SOURCE:
            for token in tokenize.tokenize(io.BytesIO(data).readline):
                if token.type == tokenize.NAME:
                    assert token.string not in forbidden, token
                if token.type == tokenize.STRING:
                    parts = token.string.replace("\\", "/").strip("'\"").split("/")
                    assert not set(parts) & {"tests", "scripts", "fixtures"}, token
    print(f"OPTION_A static_files={len(paths)} static_hits=0", flush=True)


def block(reason):
    HITS.append(reason)
    raise AssertionError(reason)


def profile(frame, event, _arg):
    if event == "call":
        name = frame.f_globals.get("__name__")
        if name in {MODULE, KEY}:
            CALLS.add((name, frame.f_code.co_name))
        if name in key_tests.EXCLUDED and attributed(frame.f_back):
            block(f"excluded call: {name}.{frame.f_code.co_name}")


def attributed(frame):
    if ATTRIBUTION:
        while frame is not None:
            if frame.f_globals.get("__name__") in {MODULE, KEY}:
                return True
            frame = frame.f_back
    return False


def allowed_path(value):
    if type(value) is int:
        return True
    path = Path(os.fsdecode(value))
    if not path.is_relative_to(TEST_ROOT) or ".." in path.parts:
        return False
    return (path.parent == TEST_ROOT and path.name.startswith(".m3-journal-")
            or path.parent.name == "m3-journal" and path.suffix == ".event")


def audit(event, args):
    watched = event.startswith(("subprocess.", "socket.")) or event in {
        "open", "exec", "os.listdir", "os.mkdir", "os.remove", "os.rmdir", "os.rename",
        "os.link", "os.exec", "os.spawn", "os.system", "os.startfile", "ctypes.dlopen",
    }
    if not ACTIVE or not watched or not attributed(sys._getframe(1)):
        return
    if (event.startswith(("subprocess.", "socket."))
            or event in {"os.exec", "os.spawn", "os.system", "os.startfile", "ctypes.dlopen"}):
        block(f"forbidden process/network: {event}")
    if event == "exec":
        filename = Path(args[0].co_filename)
        if not STARTING or filename not in {SOURCE, PRODUCTION / f"{KEY}.py"}:
            block("forbidden dynamic execution")
    if event == "open":
        path = Path(os.fsdecode(args[0])) if type(args[0]) in (str, bytes) else None
        if path in ZONE_FILES | PROOF_FILES and args[1] in {"r", "rb"}:
            return
        if STARTING and path is not None:
            if path in {SOURCE, PRODUCTION / f"{KEY}.py"} or (
                path.parent == PRODUCTION / "__pycache__"
                and any(path.name.startswith(name + ".cpython-") for name in (MODULE, KEY))
            ):
                return
        if not allowed_path(args[0]):
            block("forbidden indirect open")
    if event == "os.listdir":
        path = Path(args[0])
        if path.name != "m3-journal" or not path.is_relative_to(TEST_ROOT) or ".." in path.parts:
            block("forbidden directory read")
    if event in {"os.mkdir", "os.remove", "os.rmdir", "os.rename", "os.link"}:
        values = args[:2] if event in {"os.rename", "os.link"} else args[:1]
        for value in values:
            path = Path(value)
            if (event == "os.mkdir" and path.name == "m3-journal"
                    and path.is_relative_to(TEST_ROOT) and ".." not in path.parts):
                continue
            if not allowed_path(value):
                block(f"forbidden indirect mutation: {event}")


@contextmanager
def monitor(root):
    global TEST_ROOT, ACTIVE, STARTING, journal, identity
    TEST_ROOT = Path(root).resolve(strict=True)
    assert MODULE not in sys.modules and KEY not in sys.modules
    zone_roots = [Path(path) for path in TZPATH]
    tzdata = find_spec("tzdata")
    if tzdata is not None:
        zone_roots += [Path(path) / "zoneinfo" for path in tzdata.submodule_search_locations]
    for site in SITES:
        zone = key_tests.PROFILES[site][3]
        ZoneInfo(zone)
        ZONE_FILES.update(root / zone for root in zone_roots)
    ZoneInfo.clear_cache()
    sys.path.insert(0, str(PRODUCTION))
    sys.addaudithook(audit)
    sys.setprofile(profile)
    threading.setprofile(profile)
    ACTIVE = STARTING = True
    try:
        import workflow_m3_identity as key
        import workflow_m3_journal as module
        STARTING = False
        journal, identity = module, key
        yield
    finally:
        ACTIVE = STARTING = False
        threading.setprofile(None)
        sys.setprofile(None)


class Workspace:
    def __init__(self, site, suffix, *, create=True, checkpoint=None):
        site_code, platform, currency, timezone, *_ = key_tests.PROFILES[site]
        self.scope = {
            "scope": "synthetic_offline", "site_profile": site, "profile": QA + suffix,
            "workspace_id": "a3-" + suffix, "case_id": "1" * 32, "loop_product_id": "loop",
            "site": site_code, "platform": platform, "currency": currency, "timezone": timezone,
            "observed_shop": "other", "competitor_product_id": "competitor",
            "competitor_sku_id": "other-sku", "seller_shop": "seller",
            "product_id": "product", "sku_id": "shared-sku", "sku_revision": "r1",
        }
        self.profile = TEST_ROOT / self.scope["profile"]
        if create:
            self.profile.mkdir()
        self.directory = self.profile / "m3-journal"
        self.gate = threading.RLock()
        self.clock_calls = 0
        self.clock_stamp = STAMP
        self.parent = {"revision": 3, "decision_sha256": "a" * 64}
        self.external_pins = {"policy": "f" * 64}
        self.cutoffs = [STAMP]
        self.block = None
        self.called = []
        self.store = self.open(checkpoint)

    def clock(self):
        assert self.gate._is_owned()
        self.clock_calls += 1
        return self.clock_stamp

    def state(self, _intent, now):
        assert self.gate._is_owned() and now == self.clock_stamp
        return {
            "parent": self.parent, "external_pins": self.external_pins,
            "linked_cutoffs": self.cutoffs, "block": self.block,
        }

    def open(self, checkpoint, *, scope=None, gate=None):
        return journal.open_journal(
            TEST_ROOT, identity=self.scope if scope is None else scope, checkpoint=checkpoint,
            gate=self.gate if gate is None else gate, clock=self.clock, read_state=self.state,
        )

    def intent(self, **changes):
        return {
            "decision_id": "2" * 32, "domain": "listing", "operation": "prepare",
            "channel": {"kind": "product", "id": key_tests.PROFILES[self.scope["site_profile"]][7]},
            "source_graph_sha256": "c" * 64, "parent": dict(self.parent),
            "preview_sha256": "d" * 64, "choices": {"note": "样本"}, **changes,
        }

    def receipt(self, outcome="APPLIED"):
        if outcome == "APPLIED":
            revision = self.parent["revision"] + 1
            self.parent = {"revision": revision, "decision_sha256": sha256(str(revision).encode()).hexdigest()}
        return {
            "outcome": outcome, "parent_after": dict(self.parent),
            "flags": identity.offline_flags(*journal._NON_EXECUTION),
            "data": {"detail": "样本"},
        }

    def execute(self, attempt_id, now):
        assert self.gate._is_owned() and now == self.clock_stamp
        self.called.append(attempt_id)
        return self.receipt()

    def bytes(self):
        return {path.name: path.read_bytes() for path in sorted(self.directory.glob("*.event"))}


class VerifyJournal(unittest.TestCase):
    def deny(self, code, function, *args, **kwargs):
        with self.assertRaises(identity.IdentityError) as error:
            function(*args, **kwargs)
        self.assertEqual(error.exception.code, code)

    def test_scope_clock_and_exact_replay(self):
        self.assertIsNone(journal.open_journal())
        self.assertEqual(list(TEST_ROOT.glob("ordinary*")), [])
        self.assertFalse((TEST_ROOT / "m3-journal").exists())
        identities = set()
        for idx, site in enumerate(SITES):
            with self.subTest(site=site):
                ws = Workspace(site, f"scope-{idx}")
                self.assertFalse(ws.directory.exists())
                before = ws.clock_calls
                intent = ws.intent()
                result = ws.store.commit("same-key", intent, ws.execute)
                identities.add(result["attempt_id"])
                self.assertEqual(ws.clock_calls - before, 1)
                files = ws.bytes()
                self.assertEqual(len(files), 2)
                self.assertFalse((ws.profile / "tasks").exists())
                reservation, settlement = map(json.loads, files.values())
                body = settlement["event"]
                self.assertEqual(body["scope"], ws.scope)
                self.assertEqual(body["previous_byte_sha256"], sha256(next(iter(files.values()))).hexdigest())
                self.assertEqual(ws.store.checkpoint, sha256(list(files.values())[-1]).hexdigest())
                self.assertEqual(settlement["event_semantic_sha256"], identity.semantic_sha256(body))
                self.assertIn("样本".encode(), result["receipt_bytes"])
                self.assertFalse(result["receipt_bytes"].endswith(b"\n"))
                receipt = json.loads(result["receipt_bytes"])
                self.assertFalse(receipt["flags"]["execution_authorized"])
                self.assertEqual(receipt["scope"], ws.scope)
                self.assertEqual(receipt["attempt_id"], result["attempt_id"])
                self.assertEqual(reservation["event"]["payload"]["intent"], intent)
                self.assertFalse(ws.store.commit("same-key", intent, self.fail)["created"])
                self.assertEqual(ws.store.commit("same-key", intent, self.fail)["receipt_bytes"],
                                 result["receipt_bytes"])
                self.deny(CONFLICT, ws.store.commit, "same-key", dict(intent, operation="change"), self.fail)
                self.deny(CONFLICT, ws.store.commit, "another-key", intent, self.fail)
                self.assertEqual(ws.bytes(), files)
                ws.block = "M3_BLOCKED_HISTORICAL"
                self.deny(ws.block, ws.store.commit, "same-key", intent, self.fail)
                self.assertEqual(ws.store.inspect(result["attempt_id"])["block"], ws.block)
                ws.block = None
                ws.clock_stamp = "2026-12-14T07:59:59+08:00"
                self.deny("CLOCK_ROLLBACK", ws.store.inspect, result["attempt_id"])
                ws.clock_stamp = STAMP
                ws.cutoffs = ["2026-12-14T08:00:01+08:00"]
                self.deny("CLOCK_ROLLBACK", ws.store.inspect, result["attempt_id"])
                ws.cutoffs = [STAMP]
                foreign = dict(ws.scope, observed_shop="seller")
                self.deny(CORRUPT, ws.open, ws.store.checkpoint, scope=foreign)
        self.assertEqual(len(identities), 2)

    def test_retry_pins_parent_and_terminal_failure(self):
        for idx, site in enumerate(SITES):
            with self.subTest(site=site):
                ws = Workspace(site, f"retry-{idx}")
                intent = ws.intent()
                result = ws.store.commit("failure", intent, lambda *_: ws.receipt("FAILED"))
                self.assertEqual(json.loads(result["receipt_bytes"])["outcome"], "FAILED")
                self.assertEqual(ws.store.commit("failure", intent, self.fail)["receipt_bytes"],
                                 result["receipt_bytes"])
                ws.external_pins = {"policy": "9" * 64}
                self.deny(STALE, ws.store.commit, "failure", intent, self.fail)
                ws.external_pins = {"policy": "f" * 64}
                latest = ws.parent
                ws.parent = dict(latest, revision=latest["revision"] + 1)
                self.deny(STALE, ws.store.commit, "failure", intent, self.fail)
                self.deny(STALE, ws.store.commit, "stale", dict(intent, operation="release"), self.fail)
                ws.parent = latest
                ws.store.commit("next", ws.intent(operation="release"), ws.execute)
                self.deny(STALE, ws.store.commit, "failure", intent, self.fail)
                self.assertEqual(len(ws.bytes()), 4)

    def test_shared_gate_race_and_distinct_next_operation(self):
        for idx, site in enumerate(SITES):
            with self.subTest(site=site):
                ws = Workspace(site, f"race-{idx}")
                barrier = threading.Barrier(2)
                intent = ws.intent()

                def submit(key, operation):
                    barrier.wait(timeout=5)
                    try:
                        return ws.store.commit(key, dict(intent, operation=operation), ws.execute)
                    except identity.IdentityError as error:
                        return error.code

                with ThreadPoolExecutor(max_workers=2) as pool:
                    pending = [pool.submit(submit, key, op) for key, op in (("one", "prepare"), ("two", "edit"))]
                    results = [future.result(timeout=10) for future in pending]
                self.assertEqual(sum(isinstance(item, dict) and item["created"] for item in results), 1)
                self.assertIn(STALE, results)
                self.assertEqual(len(ws.called), 1)
                self.assertEqual(len(ws.bytes()), 2)
                next_intent = ws.intent(operation="follow_up")
                with ThreadPoolExecutor(max_workers=2) as pool:
                    duplicates = [pool.submit(ws.store.commit, "next", next_intent, ws.execute)
                                  for _ in range(2)]
                    first, second = (future.result(timeout=10) for future in duplicates)
                self.assertEqual(sum(view["created"] for view in (first, second)), 1)
                self.assertEqual(first["receipt_bytes"], second["receipt_bytes"])
                self.assertEqual(len(ws.called), 2)
                self.assertEqual(len(ws.bytes()), 4)

    def test_exclusive_publish_preserves_winning_bytes(self):
        ws = Workspace(SITES[0], "exclusive")
        publish = os.rename if os.name == "nt" else os.link

        def occupy(stage, target):
            target.write_bytes(stage.read_bytes())
            publish(stage, target)

        name = "rename" if os.name == "nt" else "link"
        with patch.object(journal.os, name, side_effect=occupy):
            self.deny(CONFLICT, ws.store.commit, "loser", ws.intent(), self.fail)
        record, = ws.bytes().values()
        self.assertIsNone(ws.store.checkpoint)
        self.deny(CORRUPT, ws.open, None)
        reopened = ws.open(sha256(record).hexdigest())
        attempt = json.loads(record)["event"]["event_id"]
        self.assertEqual(reopened.inspect(attempt)["status"], "UNCERTAIN")

    def test_corrupt_history_preflight(self):
        for idx, site in enumerate(SITES):
            with self.subTest(site=site):
                ws = Workspace(site, f"corrupt-{idx}")
                attempt = ws.store.commit("key", ws.intent(), ws.execute)["attempt_id"]
                records = ws.bytes()
                first, last = (ws.directory / name for name in records)
                for changed in (b"{", records[last.name] + b"\n", records[first.name]):
                    last.write_bytes(changed)
                    self.deny(CORRUPT, ws.store.inspect, attempt)
                    self.deny(CORRUPT, ws.store.commit, "next", ws.intent(), self.fail)
                    self.deny(CORRUPT, ws.open, ws.store.checkpoint)
                last.write_bytes(records[last.name])
                corrupt = json.loads(records[last.name])
                corrupt["event"]["scope"]["case_id"] = "4" * 32
                corrupt["event_semantic_sha256"] = identity.semantic_sha256(corrupt["event"])
                last.write_bytes(identity.semantic_json_bytes(corrupt))
                self.deny(CORRUPT, ws.open, sha256(last.read_bytes()).hexdigest())
                last.unlink()
                self.deny(CORRUPT, ws.open, ws.store.checkpoint)
                last.write_bytes(records[last.name])
                rogue = ws.directory / "rogue"
                rogue.mkdir()
                self.deny(CORRUPT, ws.store.inspect, attempt)
                rogue.rmdir()
                first.unlink()
                self.deny(CORRUPT, ws.store.inspect, attempt)
                first.write_bytes(records[first.name])
                target = ws.profile / "outside"
                target.write_bytes(first.read_bytes())
                first.unlink()
                os.link(target, first)
                self.deny(CORRUPT, ws.store.inspect, attempt)
                first.unlink()
                first.write_bytes(records[first.name])
                target.unlink()
                outside = ws.profile / "outside"
                ws.directory.rename(outside)
                try:
                    if os.name == "nt":
                        import _winapi
                        _winapi.CreateJunction(str(outside), str(ws.directory))
                    else:
                        ws.directory.symlink_to(outside, target_is_directory=True)
                    self.deny(CORRUPT, ws.store.inspect, attempt)
                    if os.name == "nt":
                        ws.directory.rmdir()
                    else:
                        ws.directory.unlink()
                    ws.directory.write_bytes(b"not a directory")
                    self.deny(CORRUPT, ws.open, ws.store.checkpoint)
                    ws.directory.unlink()
                finally:
                    outside.rename(ws.directory)
                self.assertEqual(ws.bytes(), records)

    def test_uncertain_repair_and_original_time(self):
        for idx, site in enumerate(SITES):
            with self.subTest(site=site):
                ws = Workspace(site, f"repair-{idx}")
                intent = ws.intent()

                def lost_after_effect(*args):
                    receipt = ws.execute(*args)
                    self.proof_receipt = receipt
                    raise OSError("effect done before reply")

                with self.assertRaisesRegex(OSError, "effect done"):
                    ws.store.commit("key", intent, lost_after_effect)
                attempt, = ws.called
                self.assertEqual(len(ws.bytes()), 1)
                evidence = ws.profile / "local-effect.proof"
                evidence.write_bytes(identity.semantic_json_bytes(self.proof_receipt))
                PROOF_FILES.add(evidence)
                ws.store = ws.open(ws.store.checkpoint)
                for key in ("key", "fresh"):
                    self.deny(UNCERTAIN, ws.store.commit, key, intent, self.fail)
                self.assertEqual(ws.store.reconcile(attempt, lambda *_: None)["status"], "UNCERTAIN")
                self.assertEqual(len(ws.bytes()), 1)
                ws.block = "M3_BLOCKED_HISTORICAL"
                ws.clock_stamp = "2026-12-16T08:00:00+08:00"
                ws.parent = {"revision": 9, "decision_sha256": "9" * 64}

                def proof(reservation, now):
                    self.assertEqual(now, ws.clock_stamp)
                    self.assertEqual(reservation["intent"], intent)
                    self.assertEqual(reservation["reserved_at"], STAMP)
                    raw = evidence.read_bytes()
                    receipt = json.loads(raw)
                    return {
                        **{field: reservation[field] for field in (
                            "scope", "attempt_id", "key", "intent_sha256", "external_pins",
                        )},
                        "effect_byte_sha256": sha256(raw).hexdigest(), "effect_recorded_at": STAMP,
                        "effect_parent": reservation["intent"]["parent"],
                        "effect_decision_sha256": receipt["parent_after"]["decision_sha256"],
                        "receipt": receipt,
                    }

                def wrong(reservation, now):
                    return dict(proof(reservation, now), intent_sha256="5" * 64)

                self.deny(CONFLICT, ws.store.reconcile, attempt, wrong)
                self.deny(CONFLICT, ws.store.reconcile, attempt, lambda *args: dict(
                    proof(*args), effect_parent={"revision": 99, "decision_sha256": "a" * 64},
                ))
                self.assertEqual(len(ws.bytes()), 1)
                result = ws.store.reconcile(attempt, proof)
                self.assertEqual(result["block"], ws.block)
                self.assertTrue(result["created"])
                ws.store = ws.open(ws.store.checkpoint)
                self.assertEqual(ws.store.inspect(attempt)["receipt_bytes"], result["receipt_bytes"])
                self.assertFalse(ws.store.reconcile(attempt, proof)["created"])

                def changed(reservation, now):
                    return dict(proof(reservation, now), effect_byte_sha256="5" * 64)

                self.deny(CONFLICT, ws.store.reconcile, attempt, changed)
                self.assertEqual(len(ws.bytes()), 2)
                self.assertEqual(len(ws.called), 1)

    def test_fault_windows(self):
        for idx, site in enumerate(SITES):
            with self.subTest(site=site):
                ws = Workspace(site, f"fault-{idx}")
                intent = ws.intent()
                with patch.object(journal.os, "fsync", side_effect=OSError):
                    self.deny("M3_JOURNAL_IO_ERROR", ws.store.commit, "key", intent, self.fail)
                self.assertFalse(ws.directory.exists())
                self.assertEqual(list(TEST_ROOT.glob(".m3-journal-*")), [])
                append = ws.store._append

                def lost_after_result(*args):
                    result = append(*args)
                    if args[3] == "RESULT":
                        raise OSError("durable result before reply")
                    return result

                with patch.object(ws.store, "_append", side_effect=lost_after_result):
                    with self.assertRaisesRegex(OSError, "durable result"):
                        ws.store.commit("key", intent, ws.execute)
                attempt, = ws.called
                ws.store = ws.open(ws.store.checkpoint)
                view = ws.store.inspect(attempt)
                self.assertEqual(view["status"], "SETTLED")
                self.assertEqual(view["receipt_bytes"],
                                 ws.store.commit("key", intent, self.fail)["receipt_bytes"])
                ambiguous = ws.store.commit("unknown", ws.intent(operation="next"), lambda *_: None)
                self.assertEqual(ambiguous["status"], "UNCERTAIN")
                self.assertEqual(len(ws.bytes()), 4)
                self.deny(UNCERTAIN, ws.store.commit, "new", ws.intent(operation="other"), self.fail)
                self.assertEqual(len(ws.bytes()), 4)

    def test_invalid_payload_and_result_validation(self):
        ws = Workspace(SITES[1], "invalid")
        self.deny("invalid_json_value", ws.store.commit, "key", ws.intent(choices={"x": 1.1}), self.fail)
        self.deny("channel_mismatch", ws.store.commit, "key",
                  ws.intent(channel={"kind": "product", "id": "product_gmv_max"}), self.fail)
        self.assertFalse(ws.directory.exists())

        def invalid_result(*args):
            result = ws.execute(*args)
            result["flags"]["spend_executed"] = True
            return result

        self.deny("contradictory_offline_flags", ws.store.commit, "key", ws.intent(), invalid_result)
        self.assertEqual(len(ws.bytes()), 1)


def child(args):
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), *args],
        capture_output=True, encoding="utf-8", check=False, timeout=30,
    )


def reload_journal(root, site, suffix, checkpoint, attempt, intent, mode):
    global ATTRIBUTION
    ATTRIBUTION = mode != "attribution-disabled"
    with monitor(root):
        assert {(MODULE, "<module>"), (KEY, "<module>")} <= CALLS
        ws = Workspace(site, suffix, create=False, checkpoint=checkpoint)
        intent = json.loads(intent)
        view = ws.store.inspect(attempt)
        ws.parent = json.loads(view["receipt_bytes"])["parent_after"]

        def must_not_execute(*_):
            raise AssertionError("replay executed again")

        replay = ws.store.commit("replay", intent, must_not_execute)
        assert replay == view and replay["status"] == "SETTLED"
        assert {(MODULE, "_read_file"), (MODULE, "inspect"), (MODULE, "commit")} <= CALLS
        assert not HITS
        print(f"OPTION_A restart site={site} startup=2 inspect=1 replay=1 hits=0 "
              f"receipt_sha256={sha256(view['receipt_bytes']).hexdigest()}")
        if mode == "normal":
            return 0

        parse = journal._object

        def delegated_read(data):
            SOURCE.read_bytes()
            return parse(data)

        with patch.object(journal, "_object", side_effect=delegated_read):
            try:
                ws.store.inspect(attempt)
            except AssertionError as error:
                if str(error) != "forbidden indirect open" or HITS != ["forbidden indirect open"]:
                    raise
                print(f"OPTION_A restart site={site} seeded_indirect_open_blocked=1")
                return 0
        print("Indirect read missed when attribution was disabled", file=sys.stderr)
        return 1


def verify():
    assert sys.flags.utf8_mode and sys.dont_write_bytecode
    assert os.environ.get("PYTHONDONTWRITEBYTECODE") == "1"
    static_scan()
    with TemporaryDirectory(prefix="a3-", dir="C:/tmp") as directory:
        root = Path(directory).resolve(strict=True)
        print(f"DISPOSABLE_ROOT {root}", flush=True)
        assert len(str(root)) <= 25
        with monitor(root):
            result = unittest.TextTestRunner(verbosity=2).run(
                unittest.defaultTestLoader.loadTestsFromTestCase(VerifyJournal),
            )
            if not result.wasSuccessful() or result.skipped:
                return 1
            required = {"<module>", "open_journal", "_preflight", "_append", "commit", "inspect", "reconcile"}
            assert required <= {name for module, name in CALLS if module == MODULE}
            assert not HITS
            print(f"OPTION_A runtime_entrypoints={len(required)} runtime_hits=0")
            for idx, site in enumerate(SITES):
                suffix = f"restart-{idx}"
                ws = Workspace(site, suffix)
                intent = ws.intent()
                view = ws.store.commit("replay", intent, ws.execute)
                args = ["--reload", str(root), site, suffix, ws.store.checkpoint,
                        view["attempt_id"], json.dumps(intent, ensure_ascii=True)]
                for mode, code in (("normal", 0), ("seed", 0), ("attribution-disabled", 1)):
                    proc = child([*args, mode])
                    assert proc.returncode == code, (mode, proc.returncode, proc.stdout, proc.stderr)
                    assert "hits=0" in proc.stdout, proc.stdout
                    assert sha256(view["receipt_bytes"]).hexdigest() in proc.stdout
                    if mode == "seed":
                        assert "seeded_indirect_open_blocked=1" in proc.stdout, proc.stdout
                    if mode == "attribution-disabled":
                        assert "Indirect read missed" in proc.stderr, proc.stderr
                        print(f"OPTION_A restart site={site} attribution_disabled_exit=1")
                    print(proc.stdout, end="")
            assert not list(root.glob(".m3-journal-*"))
        print(f"PARITY profiles={len(SITES)} tests={result.testsRun} failures=0 errors=0 skips=0")
    assert not root.exists(), root
    print("ISOLATION owned_root_absent=1 child_processes_joined=6")
    return 0


if __name__ == "__main__":
    sys.exit(reload_journal(*sys.argv[2:]) if sys.argv[1:2] == ["--reload"] else verify())
