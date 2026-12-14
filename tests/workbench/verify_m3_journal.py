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
SUPERSEDED = "2026-12-16T08:00:00+08:00"
HITS = []
CALLS = set()
ZONE_FILES = set()
PROOF_FILES = set()
CHECKPOINT_FILES = set()
JOURNAL_ROOTS = set()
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
    return (path.parent in JOURNAL_ROOTS and path.name.startswith(".m3-journal-")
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
        if path in ZONE_FILES and args[1] in {"r", "rb"}:
            return
        if path in PROOF_FILES and args[1] in {"r", "rb", "xb", "x"}:
            return
        if path in CHECKPOINT_FILES:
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
            if event == "os.rename" and path in CHECKPOINT_FILES:
                continue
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


def write_synced(path, data, mode):
    with path.open(mode) as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


class FileCheckpoint:
    """Independent checkpoint fixture owned by the shared gate."""

    def __init__(self, profile):
        self.path = profile / "checkpoint"
        self.stage = profile / "checkpoint.next"
        CHECKPOINT_FILES.update((self.path, self.stage))

    def load(self):
        try:
            return tuple(json.loads(self.path.read_bytes()))
        except FileNotFoundError:
            return None, None, None

    def save(self, state):
        write_synced(self.stage, json.dumps(state, separators=(",", ":")).encode("ascii"), "wb")
        self.stage.replace(self.path)


class Workspace:
    def __init__(self, site, suffix, *, create=True, root=None, stamp=STAMP):
        site_code, platform, currency, timezone, *_ = key_tests.PROFILES[site]
        self.scope = {
            "scope": "synthetic_offline", "site_profile": site, "profile": QA + suffix,
            "workspace_id": "a3-" + suffix, "case_id": "1" * 32, "loop_product_id": "loop",
            "site": site_code, "platform": platform, "currency": currency, "timezone": timezone,
            "observed_shop": "other", "competitor_product_id": "competitor",
            "competitor_sku_id": "other-sku", "seller_shop": "seller",
            "product_id": "product", "sku_id": "shared-sku", "sku_revision": "r1",
        }
        self.root = TEST_ROOT if root is None else root
        assert self.root.is_relative_to(TEST_ROOT)
        JOURNAL_ROOTS.add(self.root)
        self.profile = self.root / self.scope["profile"]
        if create:
            self.profile.mkdir()
        self.directory = self.profile / "m3-journal"
        self.gate = threading.RLock()
        self.clock_calls = 0
        self.clock_stamp = stamp
        self.parent = {"revision": 3, "decision_sha256": "a" * 64}
        self.external_pins = {"policy": "f" * 64}
        self.cutoffs = [STAMP]
        self.block = None
        self.called = []
        self.checkpoints = FileCheckpoint(self.profile)
        self.effect = self.profile / "effect"
        self.effect_pin = self.profile / "effect.sha256"
        PROOF_FILES.update((self.effect, self.effect_pin))
        self.store = self.open()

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

    def open(self, checkpoint=None, *, scope=None):
        return journal.open_journal(
            self.root, identity=self.scope if scope is None else scope, checkpoint=checkpoint,
            gate=self.gate, clock=self.clock, read_state=self.state, checkpoint_store=self.checkpoints,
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

    def execute_recorded(self, key, intent, attempt_id, now):
        receipt = self.execute(attempt_id, now)
        successor = {
            "revision": self.parent["revision"], "attempt_id": attempt_id,
            "parent": intent["parent"], "recorded_at": now,
        }
        self.parent["decision_sha256"] = identity.semantic_sha256(successor)
        receipt["parent_after"] = dict(self.parent)
        record = {
            "scope": self.scope, "attempt_id": attempt_id, "key": key, "intent": intent,
            "external_pins": self.external_pins, "effect_recorded_at": now,
            "effect_parent": intent["parent"], "successor": successor, "receipt": receipt,
        }
        raw = identity.semantic_json_bytes(record)
        write_synced(self.effect, raw, "xb")
        write_synced(self.effect_pin, sha256(raw).hexdigest().encode("ascii"), "xb")
        return receipt

    def read_proof(self, reservation, now):
        raw = self.effect.read_bytes()
        digest = sha256(raw).hexdigest()
        if digest.encode("ascii") != self.effect_pin.read_bytes():
            return None
        record = json.loads(raw)
        identity.require_canonical_json(raw, record)
        for field in ("scope", "attempt_id", "key", "intent", "external_pins"):
            if record[field] != reservation[field]:
                return None
        time = identity.site_timestamp(record["effect_recorded_at"], site_profile=self.scope["site_profile"])
        reserved = identity.site_timestamp(reservation["reserved_at"], site_profile=self.scope["site_profile"])
        current = identity.site_timestamp(now, site_profile=self.scope["site_profile"])
        if not reserved <= time <= current:
            return None
        parent, receipt = record["effect_parent"], record["receipt"]
        journal._parent(parent)
        if parent != reservation["intent"]["parent"] or receipt["outcome"] != "APPLIED":
            return None
        journal._receipt(receipt, parent)
        successor = record["successor"]
        if (identity.semantic_json_bytes(successor) != identity.semantic_json_bytes({
            "revision": parent["revision"] + 1, "attempt_id": reservation["attempt_id"],
            "parent": parent, "recorded_at": record["effect_recorded_at"],
        }) or identity.semantic_sha256(successor) != receipt["parent_after"]["decision_sha256"]):
            return None
        return {
            **{field: record[field] for field in (
                "scope", "attempt_id", "key", "external_pins", "effect_recorded_at", "effect_parent", "receipt",
            )},
            "intent_sha256": identity.semantic_sha256(record["intent"]),
            "effect_byte_sha256": digest,
            "effect_decision_sha256": receipt["parent_after"]["decision_sha256"],
        }

    def bytes(self):
        return {path.name: path.read_bytes() for path in sorted(self.directory.glob("*.event"))}


class VerifyJournal(unittest.TestCase):
    def deny(self, code, function, *args, **kwargs):
        with self.assertRaises(identity.IdentityError) as error:
            function(*args, **kwargs)
        self.assertEqual(error.exception.code, code)

    def test_scope_clock_and_exact_replay(self):
        inventory = sorted(TEST_ROOT.iterdir())
        self.assertIsNone(journal.open_journal())
        self.assertEqual(sorted(TEST_ROOT.iterdir()), inventory)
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
        for idx, site in enumerate(SITES):
            with self.subTest(site=site):
                ws = Workspace(site, f"exclusive-{idx}")
                name = "rename" if os.name == "nt" else "link"
                publish = getattr(os, name)
                winning = []

                def occupy(stage, target):
                    winning.append(stage.read_bytes())
                    target.write_bytes(winning[0])
                    publish(stage, target)

                with patch.object(journal.os, name, side_effect=occupy):
                    self.deny(CONFLICT, ws.store.commit, "loser", ws.intent(), self.fail)
                self.assertEqual(list(ws.bytes().values()), winning)
                self.assertEqual(len(winning), 1)
                attempt = json.loads(winning[0])["event"]["event_id"]
                reopened = ws.open()
                self.assertEqual(reopened.inspect(attempt)["status"], "UNCERTAIN")
                self.assertEqual(list(ws.bytes().values()), winning)
                self.assertFalse(ws.called)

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
            revisions = (1, 0) if site == "CN/Douyin" else (1,)
            for revision in revisions:
                with self.subTest(site=site, revision=revision):
                    self.check_repair(site, f"repair-{idx}-{revision}", revision)

    def check_repair(self, site, suffix, revision):
        ws = Workspace(site, suffix)
        ws.parent = {"revision": revision, "decision_sha256": "a" * 64 if revision else None}
        intent = ws.intent(decision_id="2" * 32 if revision else None)

        def lost_after_effect(attempt, now):
            ws.execute_recorded("key", intent, attempt, now)
            raise OSError("effect done before reply")

        with self.assertRaisesRegex(OSError, "effect done"):
            ws.store.commit("key", intent, lost_after_effect)
        attempt, = ws.called
        reserved = ws.bytes()
        self.assertEqual(len(reserved), 1)
        ws.store = ws.open()
        original, pin = ws.effect.read_bytes(), ws.effect_pin.read_bytes()
        original_receipt = json.loads(original)["receipt"]

        def locked():
            self.assertEqual(ws.store.inspect(attempt)["status"], "UNCERTAIN")
            for key in ("key", "fresh"):
                self.deny(UNCERTAIN, ws.store.commit, key, intent, self.fail)
            self.assertEqual(ws.bytes(), reserved)

        ws.effect.write_bytes(original.replace(b'"key":"key"', b'"key":"tampered"'))
        self.assertNotEqual(ws.effect.read_bytes(), original)
        self.assertEqual(ws.store.reconcile(attempt, ws.read_proof)["status"], "UNCERTAIN")
        locked()
        rival_root = TEST_ROOT / (suffix + "-rival")
        rival_root.mkdir()
        rival = Workspace(site, suffix, root=rival_root)
        rival.parent = dict(intent["parent"])
        rival_intent = rival.intent(decision_id=intent["decision_id"])
        rival.store.commit("rival", rival_intent,
                           lambda aid, now: rival.execute_recorded("rival", rival_intent, aid, now))
        rival_record = json.loads(rival.effect.read_bytes())
        self.assertNotEqual(rival_record["attempt_id"], attempt)
        self.assertEqual(rival_record["effect_parent"], intent["parent"])
        self.assertEqual(rival_record["receipt"]["parent_after"]["revision"],
                         original_receipt["parent_after"]["revision"])
        ws.effect.write_bytes(rival.effect.read_bytes())
        ws.effect_pin.write_bytes(rival.effect_pin.read_bytes())
        self.assertEqual(ws.store.reconcile(attempt, ws.read_proof)["status"], "UNCERTAIN")
        locked()
        ws.effect.write_bytes(original)
        ws.effect_pin.write_bytes(pin)

        def boolean_parent(*args):
            proof = ws.read_proof(*args)
            proof["effect_parent"] = dict(proof["effect_parent"], revision=bool(revision))
            return proof

        self.deny(CONFLICT, ws.store.reconcile, attempt, boolean_parent)
        locked()
        before_link = {p: p.read_bytes() for p in ws.profile.rglob("*") if p.is_file()}

        def wrong_intent(*args):
            proof = ws.read_proof(*args)
            replacement = "0" * 64 if proof["intent_sha256"] != "0" * 64 else "1" * 64
            return dict(proof, intent_sha256=replacement)

        def wrong_parent(*args):
            proof = ws.read_proof(*args)
            return dict(proof, effect_parent=dict(proof["effect_parent"], revision=revision + 1))

        for wrong_proof in (wrong_intent, wrong_parent):
            self.deny(CONFLICT, ws.store.reconcile, attempt, wrong_proof)
            locked()
            self.assertEqual({p: p.read_bytes() for p in ws.profile.rglob("*") if p.is_file()}, before_link)
        ws.block = "M3_BLOCKED_HISTORICAL"
        ws.clock_stamp = SUPERSEDED
        ws.parent = {"revision": 9, "decision_sha256": "9" * 64}

        def changed(*args):
            return dict(ws.read_proof(*args), effect_byte_sha256="5" * 64)

        result = ws.store.reconcile(attempt, ws.read_proof)
        self.assertEqual(result["block"], ws.block)
        self.assertTrue(result["created"])
        records = ws.bytes()
        self.assertEqual(len(records), 2)
        link = json.loads(list(records.values())[-1])["event"]["payload"]
        self.assertEqual(link["proof"]["effect_recorded_at"], STAMP)
        self.assertEqual(link["proof"]["effect_byte_sha256"], pin.decode("ascii"))
        self.assertEqual(link["receipt"], original_receipt)
        ws.store = ws.open()
        self.assertEqual(ws.store.inspect(attempt)["receipt_bytes"], result["receipt_bytes"])
        self.assertFalse(ws.store.reconcile(attempt, ws.read_proof)["created"])
        self.deny(CONFLICT, ws.store.reconcile, attempt, changed)
        self.assertEqual(ws.bytes(), records)
        self.assertEqual(ws.called, [attempt])
        proc = child(["--repair-reload", str(TEST_ROOT), site, suffix, attempt])
        self.assertEqual(proc.returncode, 0, (proc.stdout, proc.stderr))
        self.assertEqual(ws.bytes(), records)
        print(f"REPAIR site={site} revision={revision} altered_denied=1 rival_denied=1 "
              "boolean_denied=1 wrong_intent_denied=1 wrong_parent_denied=1 links=1 restart_links_added=0")

    def test_fault_windows(self):
        for idx, site in enumerate(SITES):
            with self.subTest(site=site):
                ws = Workspace(site, f"fault-{idx}")
                intent = ws.intent()
                with patch.object(journal.os, "fsync", side_effect=OSError):
                    self.deny("M3_JOURNAL_IO_ERROR", ws.store.commit, "key", intent, self.fail)
                self.assertFalse(ws.directory.exists())
                self.assertEqual(list(TEST_ROOT.glob(".m3-journal-*")), [])
                ambiguous = ws.store.commit("unknown", intent, lambda *_: None)
                self.assertEqual(ambiguous["status"], "UNCERTAIN")
                self.deny(UNCERTAIN, ws.store.commit, "new", ws.intent(operation="other"), self.fail)
                self.assertEqual(len(ws.bytes()), 2)

    def test_process_crash_recovery(self):
        windows = ("reserved", "before-result", "published-result", "before-reply")
        for idx, site in enumerate(SITES):
            for window in windows:
                with self.subTest(site=site, window=window):
                    suffix = f"crash-{idx}-{window}"
                    proc = child(["--crash", str(TEST_ROOT), site, suffix, window])
                    self.assertEqual(proc.returncode, 73, (proc.stdout, proc.stderr))
                    profile = TEST_ROOT / (QA + suffix)
                    checkpoint_path = profile / "checkpoint"
                    checkpoint_bytes = checkpoint_path.read_bytes()
                    raw_checkpoint = json.loads(checkpoint_bytes)
                    self.assertEqual(raw_checkpoint[1] is not None, window != "before-reply")
                    if window in ("reserved", "published-result"):
                        published = sorted((profile / "m3-journal").glob("*.event"))[-1]
                        raw = published.read_bytes()
                        published.unlink()
                        if os.name != "nt":
                            stage, = TEST_ROOT.glob(raw_checkpoint[2] + "*")
                            self.deny(CORRUPT, Workspace, site, suffix, create=False)
                            self.assertEqual(stage.read_bytes(), raw)
                            self.assertEqual(checkpoint_path.read_bytes(), checkpoint_bytes)
                            stage.unlink()
                        self.assertFalse(list(TEST_ROOT.glob(".m3-journal-*")))
                        self.deny(CORRUPT, Workspace, site, suffix, create=False)
                        self.assertEqual(checkpoint_path.read_bytes(), checkpoint_bytes)
                        self.assertEqual(sorted((profile / "m3-journal").glob("*.event")),
                                         [] if window == "reserved" else
                                         [published.with_name(journal._name(1))])
                        self.assertEqual((profile / "effect").exists(), window != "reserved")
                        write_synced(published, raw[:-1], "xb")
                        self.deny(CORRUPT, Workspace, site, suffix, create=False)
                        self.assertEqual(checkpoint_path.read_bytes(), checkpoint_bytes)
                        published.write_bytes(raw)
                    if window == "before-result":
                        stage = TEST_ROOT / raw_checkpoint[2]
                        staged_bytes = stage.read_bytes()
                        with patch.object(FileCheckpoint, "save", side_effect=OSError):
                            self.deny("M3_JOURNAL_IO_ERROR", Workspace, site, suffix, create=False)
                        self.assertEqual(stage.read_bytes(), staged_bytes)
                        self.assertEqual(checkpoint_path.read_bytes(), checkpoint_bytes)
                    ws = Workspace(site, suffix, create=False)
                    events = ws.bytes()
                    first, *tail = events.values()
                    reservation = json.loads(first)["event"]
                    attempt = reservation["event_id"]
                    intent = reservation["payload"]["intent"]
                    inspection = ws.store.inspect(attempt)
                    self.assertEqual(ws.called, [])
                    self.assertEqual(ws.effect.exists(), window != "reserved")
                    if window in ("reserved", "before-result"):
                        self.assertEqual(inspection["status"], "UNCERTAIN")
                        self.assertEqual(tail, [])
                        self.deny(UNCERTAIN, ws.store.commit, "key", intent, self.fail)
                        self.deny(UNCERTAIN, ws.store.commit, "fresh", intent, self.fail)
                    else:
                        self.assertEqual(inspection["status"], "SETTLED")
                        receipt = json.loads(ws.effect.read_bytes())["receipt"]
                        expected = identity.semantic_json_bytes({
                            "scope": ws.scope, "attempt_id": attempt, **receipt,
                        }, self_digest_field="receipt_sha256")
                        self.assertEqual(inspection["receipt_bytes"], expected)
                        ws.parent = receipt["parent_after"]
                        self.assertEqual(ws.store.commit("key", intent, self.fail), inspection)
                    self.assertEqual(ws.bytes(), events)
                    last = ws.directory / next(reversed(events))
                    data = last.read_bytes()
                    last.write_bytes(data[:-1])
                    self.deny(CORRUPT, ws.open)
                    last.unlink()
                    self.deny(CORRUPT, ws.open)
                    last.write_bytes(data)
                    self.assertEqual(ws.checkpoints.load()[1:], (None, None))
                    self.assertFalse(list(TEST_ROOT.glob(".m3-journal-*")))
                    print(f"CRASH site={site} window={window} exit=73 status={inspection['status']} "
                          "repeated_effects=0 truncated_tail_denied=1 missing_tail_denied=1")
                    if window in ("reserved", "published-result"):
                        print(f"FIRST_RECOVERY site={site} window={window} missing_event_denied=1 "
                              "pending_unchanged=1 event_restored=1")
                    if window == "before-result":
                        print(f"UNPUBLISHED_STAGE site={site} save_failure_retained_stage=1 "
                              "pending_unchanged=1 explicit_recovery=1")

    def test_pending_reservation_inspection_and_no_proof_are_read_only(self):
        for idx, site in enumerate(SITES):
            with self.subTest(site=site):
                ws = Workspace(site, f"read-only-{idx}")
                intent = ws.intent()
                save = ws.checkpoints.save

                failed = False

                def fail_final(state):
                    nonlocal failed
                    if state[1] is None and not failed:
                        failed = True
                        raise OSError("final checkpoint save")
                    save(state)

                with patch.object(ws.checkpoints, "save", side_effect=fail_final):
                    self.deny("M3_JOURNAL_IO_ERROR", ws.store.commit, "key", intent, self.fail)
                self.assertTrue(failed)
                pending = ws.checkpoints.load()
                self.assertIsNotNone(pending[1])
                event, = ws.bytes().values()
                attempt = json.loads(event)["event"]["event_id"]

                def inventory():
                    paths = (*ws.profile.rglob("*"), *ws.root.glob(pending[2] + "*"))
                    return {p: p.read_bytes() if p.is_file() else None for p in paths}

                before = inventory()
                with (patch.object(ws.checkpoints, "save", wraps=save) as writes,
                      patch.object(Path, "unlink", autospec=True, side_effect=Path.unlink) as unlinks):
                    view = ws.store.inspect(attempt)
                    self.assertEqual(view["status"], "UNCERTAIN")
                    with patch.object(ws, "read_proof", return_value=None) as absent:
                        self.assertEqual(ws.store.reconcile(attempt, ws.read_proof), view)
                        absent.assert_called_once()
                    writes.assert_not_called()
                    unlinks.assert_not_called()
                self.assertEqual(inventory(), before)
                recovered = ws.open()
                self.assertEqual(ws.checkpoints.load(), (pending[1], None, None))
                self.assertEqual(recovered.inspect(attempt), view)
                for key in ("key", "fresh"):
                    self.deny(UNCERTAIN, recovered.commit, key, intent, self.fail)
                self.assertEqual(ws.called, [])
                self.assertEqual(list(ws.bytes().values()), [event])
                print(f"READ_ONLY site={site} status=UNCERTAIN saves=0 unlinks=0 "
                      "inventory_unchanged=1 explicit_recovery=1 both_keys_locked=1")

    def test_unproved_valid_tail_denied(self):
        for idx, site in enumerate(SITES):
            with self.subTest(site=site):
                ws = Workspace(site, f"unproved-{idx}")
                checkpoint = None, None, None
                ws.store.commit("key", ws.intent(), ws.execute)
                records = ws.bytes()
                ws.checkpoints.save(checkpoint)
                self.deny(CORRUPT, ws.open)
                self.assertEqual(ws.checkpoints.load(), checkpoint)
                self.assertEqual(ws.bytes(), records)

    def test_invalid_payload_and_result_validation(self):
        for idx, site in enumerate(SITES):
            with self.subTest(site=site):
                ws = Workspace(site, f"invalid-{idx}")
                for name in ("bava-tokenplan-new-test-design-workspace",
                             "bava-tokenplan-new-customer-demo", "ordinary"):
                    profile = TEST_ROOT / f"{name}-{idx}"
                    profile.mkdir()
                    inventory = sorted(TEST_ROOT.rglob("*"))
                    self.deny("M3_INVALID_EVIDENCE", ws.open, scope=dict(ws.scope, profile=profile.name))
                    self.assertEqual(sorted(TEST_ROOT.rglob("*")), inventory)
                self.deny("invalid_json_value", ws.store.commit, "key",
                          ws.intent(choices={"x": 1.1}), self.fail)
                foreign_channel = key_tests.PROFILES[SITES[1 - idx]][7]
                self.deny("channel_mismatch", ws.store.commit, "key",
                          ws.intent(channel={"kind": "product", "id": foreign_channel}), self.fail)
                self.assertEqual(list(ws.profile.iterdir()), [])

                def invalid_result(*args):
                    result = ws.execute(*args)
                    result["flags"]["spend_executed"] = True
                    return result

                self.deny("contradictory_offline_flags", ws.store.commit, "key", ws.intent(), invalid_result)
                records = ws.bytes()
                self.assertEqual(len(records), 1)
                attempt, = ws.called
                self.assertEqual(ws.open().inspect(attempt)["status"], "UNCERTAIN")
                self.deny(UNCERTAIN, ws.store.commit, "fresh", ws.intent(), self.fail)
                self.assertEqual(ws.bytes(), records)


def child(args):
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), *args],
        capture_output=True, encoding="utf-8", check=False, timeout=30,
    )


def crash_journal(root, site, suffix, window):
    with monitor(root):
        ws = Workspace(site, suffix)
        intent = ws.intent()
        name = "rename" if os.name == "nt" or window == "before-result" else "link"
        publish = getattr(os, name)

        def terminate(stage, target):
            kind = json.loads(stage.read_bytes())["event"]["kind"]
            if window == "before-result" and kind == "RESULT":
                os._exit(73)
            publish(stage, target)
            if (window, kind) in (("reserved", "RESERVED"), ("published-result", "RESULT")):
                os._exit(73)

        with patch.object(journal.os, name, side_effect=terminate):
            ws.store.commit("key", intent, lambda aid, now: ws.execute_recorded("key", intent, aid, now))
        assert window == "before-reply"
        os._exit(73)


def reload_journal(root, site, suffix, attempt, intent, mode):
    global ATTRIBUTION
    ATTRIBUTION = mode != "attribution-disabled"
    with monitor(root):
        assert {(MODULE, "<module>"), (KEY, "<module>")} <= CALLS
        ws = Workspace(site, suffix, create=False)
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


def reload_repair(root, site, suffix, attempt):
    with monitor(root):
        ws = Workspace(site, suffix, create=False, stamp=SUPERSEDED)
        ws.block = "M3_BLOCKED_HISTORICAL"
        ws.parent = {"revision": 9, "decision_sha256": "9" * 64}
        before = ws.store.inspect(attempt)
        assert before["status"] == "SETTLED" and before["block"] == ws.block
        assert ws.store.reconcile(attempt, ws.read_proof) == before
        assert not HITS
    return 0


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
                args = ["--reload", str(root), site, suffix,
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
    print("ISOLATION owned_root_absent=1 child_processes_joined=17")
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--crash"]:
        crash_journal(*sys.argv[2:])
    if sys.argv[1:2] == ["--repair-reload"]:
        sys.exit(reload_repair(*sys.argv[2:]))
    sys.exit(reload_journal(*sys.argv[2:]) if sys.argv[1:2] == ["--reload"] else verify())
