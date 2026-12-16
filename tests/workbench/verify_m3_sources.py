"""Offline custody regression and OPTION_A audit for both M3 site profiles."""

import ast
import base64
from contextlib import contextmanager
from hashlib import sha256
from importlib.util import find_spec
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zoneinfo import TZPATH, ZoneInfo

import verify_m3_key as key_tests


ROOT = key_tests.ROOT
PRODUCTION = key_tests.PRODUCTION
MODULE = "workflow_m3_sources"
SOURCE = PRODUCTION / f"{MODULE}.py"
QA = "bava-tokenplan-new-test-design-qa-"
SITES = ("TK/PH", "CN/Douyin")
HITS = []
CALLS = set()
ZONE_FILES = set()
ACTIVE = False
STARTING = False
TEST_ROOT = None
m3 = identity = None


def static_scan():
    git = str(key_tests.SYS_GIT) if key_tests.SYS_GIT.is_file() else shutil.which("git")
    names = subprocess.check_output(
        [git, "ls-files", "-z", "--", str(PRODUCTION.relative_to(ROOT))], cwd=ROOT,
    ).decode("utf-8").split("\0")
    paths = {ROOT / name for name in names if name.endswith(".py")}
    if SOURCE not in paths:
        raise AssertionError("Stage the new production file before running the verifier")
    violations = []
    blocked = {
        "__import__", "eval", "exec", "compile", "load_module", "exec_module",
        "spec_from_file_location", "SourceFileLoader", "Popen", "system", "__loader__",
    }
    for path in sorted(paths):
        for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
            for module, member in key_tests.imports(node):
                root = module.split(".")[0]
                if root in {"tests", "scripts"} or (not module and member in {"tests", "scripts"}):
                    violations.append((path.name, node.lineno, "tests/scripts import"))
                if path == SOURCE:
                    allowed = (root == "workflow_m3_identity" or
                               root in sys.stdlib_module_names and root not in key_tests.BLOCKED_MODULES)
                    if not allowed or getattr(node, "level", 0):
                        violations.append((path.name, node.lineno, f"import {module} {member}"))
            if path == SOURCE:
                symbol = getattr(node, "id", getattr(node, "attr", ""))
                if symbol in blocked or symbol == "path" and isinstance(node, ast.Attribute) and (
                    isinstance(node.value, ast.Name) and node.value.id == "sys"
                ):
                    violations.append((path.name, node.lineno, symbol))
                if isinstance(node, ast.Constant) and type(node.value) is str and (
                    set(node.value.replace("\\", "/").split("/")) & {"tests", "scripts", "fixtures"}
                ):
                    violations.append((path.name, node.lineno, "fixture path"))
    if violations:
        raise AssertionError(violations)
    print(f"OPTION_A static_files={len(paths)} static_hits=0", flush=True)


def block(reason):
    HITS.append(reason)
    raise AssertionError(reason)


def profile(frame, event, _arg):
    if event != "call":
        return
    module = frame.f_globals.get("__name__", "")
    if module in {MODULE, "workflow_m3_identity"}:
        CALLS.add((module, frame.f_code.co_name))
    if module in key_tests.EXCLUDED:
        block(f"excluded call: {module}.{frame.f_code.co_name}")


def has_production_frame(frame):
    while frame is not None:
        if frame.f_globals.get("__name__") in {MODULE, "workflow_m3_identity"}:
            return True
        frame = frame.f_back
    return False


def allowed_path(arg):
    if type(arg) is int:
        return True
    path = Path(os.fsdecode(arg))
    under_test = TEST_ROOT is not None and path.is_relative_to(TEST_ROOT) and ".." not in path.parts
    return under_test and (
        path.name.startswith(".m3-source-") or
        path.parent.name == "m3-sources" and path.suffix == ".source"
    )


def runtime_audit(event, args):
    process_call = event.startswith(("socket.", "subprocess.")) or event in {
        "os.system", "os.startfile", "os.exec", "os.spawn", "ctypes.dlopen",
    }
    path_mutation = event in {"os.mkdir", "os.remove", "os.rmdir", "os.rename", "os.link"}
    if not ACTIVE or not (process_call or path_mutation or event in {"open", "exec"}):
        return
    if not has_production_frame(sys._getframe(1)):
        return
    if process_call:
        block(f"forbidden network/process operation: {event}")
    if path_mutation:
        paths = args[:2] if event in {"os.rename", "os.link"} else args[:1]
        for arg in paths:
            path = Path(os.fsdecode(arg))
            if event == "os.mkdir" and path.name == "m3-sources" and path.is_relative_to(TEST_ROOT):
                continue
            if not allowed_path(arg):
                block(f"forbidden indirect operation: {event}")
    if event == "open":
        path = Path(os.fsdecode(args[0])) if type(args[0]) in (str, bytes) else None
        if path in ZONE_FILES and args[1] in {"r", "rb"}:
            return
        if STARTING and path is not None and path.parent in {PRODUCTION, PRODUCTION / "__pycache__"}:
            if path.name == "workflow_m3_identity.py" or path.name.startswith("workflow_m3_identity.cpython-"):
                return
        if not allowed_path(args[0]):
            block("forbidden indirect operation: open")
    if event == "exec":
        if not STARTING or Path(args[0].co_filename) != PRODUCTION / "workflow_m3_identity.py":
            block("forbidden indirect operation: exec")


def stamp(day):
    return f"2026-12-{day:02}T08:00:00+08:00"


def mapping(site, suffix):
    return {
        "scope": "synthetic_offline", "site_profile": site, "profile": QA + suffix,
        "workspace_id": "a2-qa-" + suffix, "case_id": "a" * 32, "loop_product_id": "loop",
        **{k: identity.SITE_PROFILES[site][k] for k in ("site", "platform", "currency", "timezone")},
        "observed_shop": "observed", "competitor_product_id": "competitor-product",
        "competitor_sku_id": "competitor-sku", "seller_shop": "seller",
        "product_id": "seller-product", "sku_id": "seller-sku", "sku_revision": "r1",
    }


def row(pins, revision=1, **changes):
    return {
        "identity": pins, "flags": identity.offline_flags(),
        "source_type": "observation", "source_id": "source-1", "revision": revision,
        "event_id": f"{revision:032x}", "rule_version": "r1", "receipt_id": "receipt-1",
        "receipt_sha256": "b" * 64, "decision_id": "d" * 32, "parent_decision_id": "c" * 32,
        "previous_source_byte_sha256": None, "linked_cutoffs": [stamp(10)],
        "observed_at": stamp(9), "cutoff": stamp(10), "received_at": stamp(11), "valid_until": stamp(15),
        "data": {"amount": 118, "description": "商品" if pins["site"] == "CN" else "Piñata"},
        **changes,
    }


def packet(value, encoding="utf-8"):
    raw = (" \n" + json.dumps(value, ensure_ascii=False, indent=1) + "\r\n").encode(encoding)
    expected = {key: val for key, val in value.items() if key != "data"} | {
        "source_byte_sha256": sha256(raw).hexdigest(),
        "source_semantic_sha256": identity.semantic_sha256(value),
    }
    return raw, expected


class VerifySources(unittest.TestCase):
    def workspace(self, site, suffix=""):
        temp = self.enterContext(TemporaryDirectory(prefix="ws-", dir=TEST_ROOT))
        pins = mapping(site, ("ph" if site == "TK/PH" else "cn") + suffix)
        root = Path(temp).resolve()
        print(f"DISPOSABLE_ROOT {root}", flush=True)
        profile_path = root / pins["profile"]
        profile_path.mkdir()
        (profile_path / "tasks").mkdir()
        return root, pins, profile_path / "m3-sources"

    def reject(self, code, callback, *args, **kwargs):
        with self.assertRaises(identity.IdentityError) as caught:
            callback(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def test_revisions_and_reload(self):
        for site in SITES:
            with self.subTest(site=site):
                root, pins, directory = self.workspace(site)
                store = m3.open_sources(root, identity=pins, checkpoint=None, now=stamp(11))
                self.assertFalse(directory.exists())
                first = row(pins)
                first["data"].update(currency=pins["currency"], product_id=pins["product_id"],
                                     seller_sku_id=pins["sku_id"], seller_shop=pins["seller_shop"],
                                     site=pins["site"], platform=pins["platform"],
                                     observed_shop=pins["observed_shop"],
                                     competitor_product_id=pins["competitor_product_id"],
                                     competitor_sku_id=pins["competitor_sku_id"])
                encoding = "utf-16" if site == "CN/Douyin" else "utf-8"
                raw, expected = packet(first, encoding)
                receipt = store.put(raw, expected=expected, now=stamp(11))
                path = directory / "0000000000000001.source"
                envelope = path.read_bytes()
                external, header, preserved = envelope.split(b"\n", 2)
                self.assertEqual(preserved, raw)
                self.assertEqual(external.decode(), sha256(header + b"\n" + raw).hexdigest())
                meta = json.loads(header)
                self.assertEqual(meta["event_id"], first["event_id"])
                self.assertEqual(meta["scope"], "synthetic_offline")
                self.assertIsNone(meta["previous_byte_sha256"])
                self.assertEqual(receipt["source_byte_sha256"], sha256(raw).hexdigest())
                canonical = json.dumps(first, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
                self.assertEqual(receipt["source_semantic_sha256"], sha256(canonical).hexdigest())
                self.assertNotEqual(receipt["source_byte_sha256"], receipt["source_semantic_sha256"])
                self.assertEqual(store.checkpoint, receipt["event_byte_sha256"])
                before = path.stat()
                self.assertEqual(store.put(raw, expected=expected, now=stamp(12)), receipt)
                self.assertEqual(path.stat().st_mtime_ns, before.st_mtime_ns)
                self.assertEqual(path.read_bytes(), envelope)
                whitespace = "  ".encode("utf-16-le" if encoding == "utf-16" else encoding)
                self.reject("source_revision_conflict", store.put, raw + whitespace,
                            expected=expected, now=stamp(12))

                revision = row(pins, 2, previous_source_byte_sha256=receipt["source_byte_sha256"],
                               cutoff=stamp(12), received_at=stamp(12))
                for bad, code in (
                    (revision | {"revision": 3}, "source_revision_unlinked"),
                    (revision | {"previous_source_byte_sha256": "9" * 64}, "source_revision_unlinked"),
                    (revision | {"event_id": first["event_id"]}, "duplicate_source_event"),
                    (revision | {"cutoff": stamp(9)}, "source_cutoff_unlinked"),
                    (revision | {"cutoff": stamp(10)}, "source_cutoff_unlinked"),
                ):
                    invalid, bad_pins = packet(bad)
                    self.reject(code, store.put, invalid, expected=bad_pins, now=stamp(12))
                invalid, bad_pins = packet(row(pins, 1, source_id="other",
                                               event_id="f"*32, cutoff=stamp(12), observed_at=stamp(13)))
                self.reject("invalid_evidence_window", store.put, invalid, expected=bad_pins, now=stamp(13))
                raw2, pins2 = packet(revision, encoding)
                second = store.put(raw2, expected=pins2, now=stamp(12))
                link = (directory / "0000000000000002.source").read_bytes().split(b"\n", 2)[1]
                self.assertEqual(json.loads(link)["previous_byte_sha256"], receipt["event_byte_sha256"])
                opened = m3.open_sources(root, identity=pins, checkpoint=store.checkpoint, now=stamp(12))
                self.assertEqual(opened.get(expected=expected, now=stamp(12)), receipt)
                self.assertEqual(opened.get(expected=pins2, now=stamp(12)), second)
                reload_command = [
                    sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()),
                    "--reload", str(root), opened.checkpoint,
                    json.dumps([expected, pins2], ensure_ascii=True),
                ]
                restart = subprocess.run(reload_command, capture_output=True, text=True, encoding="utf-8")
                if restart.returncode:
                    self.fail(restart.stderr)
                coverage = (f"OPTION_A restart site={site} startup=2 reopen=1 reads=2 hits=0")
                self.assertEqual(restart.stdout.splitlines(), [
                    coverage, f"{receipt['source_byte_sha256']} {second['source_byte_sha256']}",
                ])
                print(coverage, flush=True)

                seeded = subprocess.run(reload_command + ["--seed-indirect-open"],
                                        capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(seeded.returncode, 0, seeded.stderr)
                detection = (f"OPTION_A restart site={site} seeded_indirect_open_blocked=1 "
                             "after_reopen=1 after_first_read=1 hits=1")
                self.assertEqual(seeded.stdout.splitlines(), [detection])
                print(detection, flush=True)
                self.assertEqual(opened.put(raw2, expected=pins2, now=stamp(15)), second)
                self.assertEqual(opened.get(expected=expected, now=stamp(15), historical=True), receipt)
                self.reject("invalid_evidence_window", opened.get, expected=expected, now=stamp(15))
                self.reject("clock_rollback", opened.get, expected=pins2, now=stamp(11))
                self.reject("clock_rollback", opened.put, raw2, expected=pins2, now=stamp(11))
                self.reject("clock_rollback", m3.open_sources, root, identity=pins,
                            checkpoint=opened.checkpoint, now=stamp(11))
                self.reject("invalid_site_timestamp", opened.get, expected=pins2,
                            now=stamp(12).replace("+08:00", "+09:00"))
                self.assertEqual(list((directory.parent / "tasks").iterdir()), [])
                self.assertEqual(len(list(directory.iterdir())), 2)
                spec = {"site": site, "encoding": encoding, "pins": expected,
                        "raw_base64": base64.b64encode(raw).decode("ascii")}
                print("FIXTURE " + json.dumps(spec, ensure_ascii=False), flush=True)

    def test_scope_and_provenance(self):
        for site in SITES:
            with self.subTest(site=site):
                root, pins, directory = self.workspace(site)
                profile_path = directory.parent
                initial = sorted(profile_path.iterdir())
                self.assertIsNone(m3.open_sources(identity={"profile": "ordinary"}))
                self.reject("source_configuration_missing", m3.open_sources, checkpoint="a"*64)
                ordinary = pins | {"profile": "bava-tokenplan-new-customer-test"}
                reserved = root / ordinary["profile"]
                root_entries = sorted(root.iterdir())
                self.assertFalse(os.path.lexists(reserved))
                self.reject("source_profile_not_disposable", m3.open_sources, root,
                            identity=ordinary, checkpoint=None, now=stamp(11))
                self.assertEqual(sorted(root.iterdir()), root_entries)
                self.assertFalse(os.path.lexists(reserved))
                print(f"ISOLATION site={site} refusal=source_profile_not_disposable "
                      "reserved_absent_before=1 reserved_absent_after=1 qa_entries_unchanged=1", flush=True)
                store = m3.open_sources(root, identity=pins, checkpoint=None, now=stamp(11))
                value = row(pins)
                raw, expected = packet(value)
                other = SITES[1 - SITES.index(site)]
                for field in ("site", "platform", "currency", "timezone"):
                    changed = pins | {field: identity.SITE_PROFILES[other][field]}
                    bad, bad_pins = packet(value | {"identity": changed})
                    self.reject("site_tuple_mismatch", store.put, bad, expected=bad_pins, now=stamp(11))
                for field, alias in (
                    ("case_id", "b"*32), ("loop_product_id", "alias"), ("workspace_id", "alias"),
                    ("profile", QA + "other"), ("observed_shop", "alias"),
                    ("competitor_product_id", "alias"), ("competitor_sku_id", "alias"),
                    ("seller_shop", pins["observed_shop"]), ("product_id", pins["competitor_product_id"]),
                    ("sku_id", pins["competitor_sku_id"]), ("sku_revision", "alias"),
                ):
                    bad, bad_pins = packet(value | {"identity": pins | {field: alias}})
                    self.reject("identity_mismatch", store.put, bad, expected=bad_pins, now=stamp(11))
                for field in ("decision_id", "parent_decision_id", "event_id", "rule_version",
                              "receipt_id", "receipt_sha256", "source_id", "source_type",
                              "source_byte_sha256", "source_semantic_sha256", "cutoff", "valid_until",
                              "received_at", "observed_at", "linked_cutoffs", "revision"):
                    self.reject("source_pin_mismatch", store.put, raw,
                                expected=expected | {field: "different"}, now=stamp(11))
                bad, bad_pins = packet(value | {"linked_cutoffs": [stamp(12)]})
                self.reject("clock_rollback", store.put, bad, expected=bad_pins, now=stamp(11))
                bad, bad_pins = packet(value | {"flags": identity.offline_flags() | {"commercial_signoff": True}})
                self.reject("contradictory_offline_flags", store.put, bad, expected=bad_pins, now=stamp(11))
                self.reject("duplicate_json_key", store.put, b'{"x":0,"x":1}', expected=expected, now=stamp(11))
                bad = raw.replace(b'"amount": 118', b'"amount": 1.5')
                self.assertNotEqual(bad, raw)
                self.reject("invalid_json_value", store.put, bad, expected=expected, now=stamp(11))
                self.assertEqual(sorted(profile_path.iterdir()), initial)
                record = store.put(raw, expected=expected, now=stamp(11))
                self.reject("source_revision_missing", store.get, expected=expected | {"source_id": "alias"},
                            now=stamp(11))
                self.reject("identity_mismatch", store.get, expected=expected | {"identity": pins | {
                    **{key: identity.SITE_PROFILES[other][key] for key in ("site", "platform", "currency", "timezone")},
                    "site_profile": other,
                }}, now=stamp(11))

                second_root, second_pins, second_dir = self.workspace(site, "x")
                foreign = m3.open_sources(second_root, identity=second_pins, checkpoint=None, now=stamp(11))
                self.reject("identity_mismatch", foreign.put, raw, expected=expected, now=stamp(11))
                raw2, expected2 = packet(row(second_pins))
                second = foreign.put(raw2, expected=expected2, now=stamp(11))
                self.assertNotEqual(record["event_byte_sha256"], second["event_byte_sha256"])
                (second_dir / "0000000000000001.source").write_bytes(
                    (directory / "0000000000000001.source").read_bytes())
                self.reject("identity_mismatch", foreign.get, expected=expected2, now=stamp(11))

    def test_conflicting_payload_facts(self):
        for site in SITES:
            with self.subTest(site=site):
                root, pins, directory = self.workspace(site)
                encoding = "utf-16" if site == "CN/Douyin" else "utf-8"
                store = m3.open_sources(root, identity=pins, checkpoint=None, now=stamp(11))
                other = SITES[1 - SITES.index(site)]
                conflicts = {
                    "currency": identity.SITE_PROFILES[other]["currency"],
                    "product_id": pins["competitor_product_id"],
                    "seller_product_id": "wrong-product",
                    "seller_sku_id": "wrong-sku",
                    "seller_shop": pins["observed_shop"],
                    "site": identity.SITE_PROFILES[other]["site"],
                    "platform": identity.SITE_PROFILES[other]["platform"],
                    "nested_currency": [{"currency": identity.SITE_PROFILES[other]["currency"]}],
                }
                for field, fact in conflicts.items():
                    with self.subTest(field=field):
                        value = row(pins)
                        value["data"][field] = fact
                        raw, expected = packet(value, encoding)
                        self.assertEqual(expected["identity"], pins)
                        self.reject("source_payload_identity_mismatch", store.put,
                                    raw, expected=expected, now=stamp(11))
                        self.assertIsNone(store.checkpoint)
                        self.assertFalse(directory.exists())
                        self.assertEqual(list(root.glob(".m3-source-*")), [])

                        # Model a correctly sealed record from the old writer.
                        header = json.dumps({
                            "scope": pins["scope"], "sequence": 1, "event_id": value["event_id"],
                            "previous_byte_sha256": None, "recorded_at": stamp(11),
                            "source_byte_sha256": expected["source_byte_sha256"],
                            "source_semantic_sha256": expected["source_semantic_sha256"],
                        }, sort_keys=True, separators=(",", ":")).encode()
                        body = header + b"\n" + raw
                        checkpoint = sha256(body).hexdigest()
                        directory.mkdir()
                        event = directory / "0000000000000001.source"
                        event.write_bytes(checkpoint.encode("ascii") + b"\n" + body)
                        try:
                            self.reject("source_payload_identity_mismatch", m3.open_sources, root,
                                        identity=pins, checkpoint=checkpoint, now=stamp(11))
                        finally:
                            event.unlink()
                            directory.rmdir()
                        print(f"PAYLOAD_CONFLICT site={site} field={field} encoding={encoding} "
                              f"raw_sha256={expected['source_byte_sha256']} "
                              f"semantic_sha256={expected['source_semantic_sha256']} "
                              "outer_identity_valid=1 put_refused=1 reopen_refused=1 "
                              "code=source_payload_identity_mismatch", flush=True)

    def test_corruption_and_link_defenses(self):
        for site in SITES:
            with self.subTest(site=site):
                root, pins, directory = self.workspace(site)
                raw, expected = packet(row(pins))
                store = m3.open_sources(root, identity=pins, checkpoint=None, now=stamp(11))
                receipt = store.put(raw, expected=expected, now=stamp(11))
                raw2, expected2 = packet(row(pins, 2, previous_source_byte_sha256=receipt["source_byte_sha256"],
                                             cutoff=stamp(12), received_at=stamp(12)))
                second = store.put(raw2, expected=expected2, now=stamp(12))
                path = directory / "0000000000000002.source"
                saved = path.read_bytes()

                def reject_all(code):
                    self.reject(code, m3.open_sources, root, identity=pins,
                                checkpoint=second["event_byte_sha256"], now=stamp(12))
                    self.reject(code, store.get, expected=expected, now=stamp(12))
                    self.reject(code, store.put, raw, expected=expected, now=stamp(12))

                for corrupt in (b"", saved[:80], saved[:-3], saved[:-1] + b"x"):
                    path.write_bytes(corrupt)
                    reject_all("event_byte_hash_mismatch")
                _, header, source_bytes = saved.split(b"\n", 2)
                metadata = json.loads(header)
                for field, value, code in (
                    ("source_semantic_sha256", "e"*64, "source_semantic_sha256_mismatch"),
                    ("source_byte_sha256", "e"*64, "source_byte_sha256_mismatch"),
                    ("previous_byte_sha256", "e"*64, "invalid_custody_link"),
                    ("sequence", 3, "invalid_custody_link"),
                    ("recorded_at", stamp(10), "clock_rollback"),
                ):
                    body = identity.semantic_json_bytes(metadata | {field: value}) + b"\n" + source_bytes
                    path.write_bytes(sha256(body).hexdigest().encode() + b"\n" + body)
                    reject_all(code)
                body = header + b"\n" + source_bytes + b" "
                path.write_bytes(sha256(body).hexdigest().encode() + b"\n" + body)
                reject_all("source_byte_sha256_mismatch")
                path.unlink()
                reject_all("custody_checkpoint_mismatch")
                self.reject("custody_checkpoint_mismatch", m3.open_sources, root, identity=pins,
                            checkpoint=None, now=stamp(12))
                path.write_bytes(saved)
                first = directory / "0000000000000001.source"
                first.rename(directory / "rogue")
                reject_all("invalid_source_directory_contents")
                (directory / "rogue").rename(first)
                extra = directory / "rogue"
                extra.touch()
                reject_all("invalid_source_directory_contents")
                extra.unlink()
                path.unlink()
                path.mkdir()
                reject_all("invalid_source_path")
                path.rmdir()
                if os.name == "nt":
                    target = root / "junction-target"
                    target.mkdir()
                    subprocess.run([os.environ["ComSpec"], "/d", "/c", "mklink", "/J", str(path),
                                    str(target)], check=True, capture_output=True)
                    try:
                        self.assertTrue(path.lstat().st_file_attributes & 0x400)
                        reject_all("invalid_source_path")
                    finally:
                        path.rmdir()
                actual = root / "file-target"
                actual.write_bytes(saved)
                os.link(actual, path)
                reject_all("invalid_source_path")
                path.unlink()
                try:
                    path.symlink_to(actual)
                except OSError as error:
                    if os.name != "nt" or error.winerror != 1314:
                        raise
                    # The junction above exercises the real Windows reparse path.
                    print("WINDOWS_FILE_SYMLINK_UNAVAILABLE winerror=1314", flush=True)
                else:
                    reject_all("invalid_source_path")
                    path.unlink()
                path.write_bytes(saved)
                moved = root / "moved-store"
                directory.rename(moved)
                reject_all("custody_checkpoint_mismatch")
                directory.touch()
                reject_all("invalid_source_path")
                directory.unlink()
                moved.rename(directory)
                self.reject("invalid_workspace_root", m3.open_sources, root / ".." / root.name,
                            identity=pins, checkpoint=second["event_byte_sha256"], now=stamp(12))
                escaped = pins | {"profile": QA + "../escape"}
                self.reject("invalid_key", m3.open_sources, root, identity=escaped,
                            checkpoint=None, now=stamp(12))

    def test_exclusive_publish_and_retry(self):
        for site in SITES:
            with self.subTest(site=site):
                root, pins, directory = self.workspace(site)
                raw, expected = packet(row(pins))
                store = m3.open_sources(root, identity=pins, checkpoint=None, now=stamp(11))
                writer = m3.open_sources(root, identity=pins, checkpoint=None, now=stamp(11))
                with patch.object(os, "fsync", side_effect=OSError("seeded sync failure")):
                    self.reject("source_io_error", store.put, raw, expected=expected, now=stamp(11))
                self.assertFalse(directory.exists())
                self.assertIsNone(store.checkpoint)
                self.assertEqual(list(root.glob(".m3-source-*")), [])

                operation = "rename" if os.name == "nt" else "link"
                publish = getattr(os, operation)

                def lose_race(stage, target):
                    with patch.object(os, operation, publish):
                        writer.put(raw, expected=expected, now=stamp(11))
                    publish(stage, target)

                with patch.object(os, operation, side_effect=lose_race):
                    self.reject("source_slot_occupied", store.put, raw, expected=expected, now=stamp(11))
                reload = m3.open_sources(root, identity=pins, checkpoint=writer.checkpoint, now=stamp(11))
                self.assertEqual(reload.put(raw, expected=expected, now=stamp(11)),
                                 writer.get(expected=expected, now=stamp(11)))
                self.assertEqual(len(list(directory.iterdir())), 1)
                self.assertEqual(list(root.glob(".m3-source-*")), [])


def probe():
    pins = mapping("TK/PH", "probe")
    (TEST_ROOT / pins["profile"]).mkdir()
    store = m3.open_sources(TEST_ROOT, identity=pins, checkpoint=None, now=stamp(11))
    raw, expected = packet(row(pins))
    try:
        with seed_indirect_read("validate_recorded_evidence"):
            store.put(raw, expected=expected, now=stamp(11))
    except AssertionError as error:
        intended = "forbidden indirect operation: open"
        if str(error) != intended or HITS != [intended]:
            raise
        print("OPTION_A production_indirect_open_blocked=1", flush=True)
        return 0
    print("Indirect fixture access was missed", file=sys.stderr)
    return 1


@contextmanager
def seed_indirect_read(function):
    original = getattr(m3, function)

    def injected(*args, **kwargs):
        Path(__file__).with_name("m2-view.fixture.json").read_bytes()
        return original(*args, **kwargs)

    with patch.object(m3, function, side_effect=injected):
        yield


@contextmanager
def audited_sources(root):
    global ACTIVE, STARTING, TEST_ROOT, m3, identity
    TEST_ROOT = Path(root).resolve(strict=True)
    if MODULE in sys.modules or "workflow_m3_identity" in sys.modules:
        raise AssertionError("Production modules must start under audit")
    tzdata = find_spec("tzdata")
    zone_roots = [Path(path) for path in TZPATH]
    if tzdata is not None:
        zone_roots.extend(Path(path) / "zoneinfo" for path in tzdata.submodule_search_locations)
    for zone in ("Asia/Manila", "Asia/Shanghai"):
        ZoneInfo(zone)
        ZONE_FILES.update(root / zone for root in zone_roots)
    ZoneInfo.clear_cache()
    sys.path.insert(0, str(PRODUCTION))
    sys.addaudithook(runtime_audit)
    ACTIVE = STARTING = True
    sys.setprofile(profile)
    try:
        import workflow_m3_sources as sources
        import workflow_m3_identity as key
        STARTING = False
        m3, identity = sources, key
        yield
    finally:
        ACTIVE = STARTING = False
        sys.setprofile(None)


def verify():
    static_scan()
    with TemporaryDirectory(prefix="a2-", dir="C:/tmp") as run_root:
        root = Path(run_root).resolve()
        print(f"DISPOSABLE_ROOT {root}", flush=True)
        if len(str(root)) > 25:
            raise AssertionError("Disposable root exceeds 25 characters")
        with audited_sources(root):
            suite = unittest.defaultTestLoader.loadTestsFromTestCase(VerifySources)
            result = unittest.TextTestRunner(verbosity=2).run(suite)
            if not result.wasSuccessful() or result.skipped or HITS:
                return 1
            required = {"<module>", "__init__", "open_sources", "_preflight", "_publish", "put", "get", "checkpoint"}
            if not required <= {name for module, name in CALLS if module == MODULE}:
                raise AssertionError("Missing production frame coverage")
            print(f"OPTION_A runtime_entrypoints={len(required)} runtime_hits=0", flush=True)
            print(f"PARITY profiles={len(SITES)} test_groups={result.testsRun} failures=0", flush=True)
            return probe()


def main():
    if verify():
        return 1
    mutation = (
        "import os, runpy, sys\n"
        "sys.path.insert(0, os.path.dirname(sys.argv[1]))\n"
        "verify = runpy.run_path(sys.argv[1])['verify']\n"
        "verify.__globals__['has_production_frame'] = lambda frame: False\n"
        "sys.exit(verify())\n"
    )
    child = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-c", mutation, str(Path(__file__).resolve())],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )
    if (child.returncode != 1 or "runtime_hits=0" not in child.stdout
            or "Indirect fixture access was missed" not in child.stderr.splitlines()):
        raise AssertionError((child.returncode, child.stdout, child.stderr))
    isolation = [line for line in child.stdout.splitlines() if line.startswith("ISOLATION ")]
    if len(isolation) != len(SITES) or any(
        sum(line.startswith(f"ISOLATION site={site} ") for line in isolation) != 1 for site in SITES
    ):
        raise AssertionError(isolation)
    for line in child.stdout.splitlines():
        if line.startswith("DISPOSABLE_ROOT "):
            print(line, flush=True)
    for line in isolation:
        print(line + " attribution_disabled=1", flush=True)
    print("OPTION_A attribution_disabled_exit=1 - Indirect fixture access was missed", flush=True)
    return 0


def require_restart_coverage(*required):
    if not set(required) <= CALLS or HITS:
        raise AssertionError(f"Incomplete restart coverage: {required}; hits={HITS}")
    CALLS.clear()


def reload_process(root, checkpoint, pins_json, mode=None):
    expected = json.loads(pins_json)
    pins = expected[0]["identity"]
    site = pins["site_profile"]
    with audited_sources(root):
        require_restart_coverage((MODULE, "<module>"), ("workflow_m3_identity", "<module>"))
        reopened = m3.open_sources(root, identity=pins, checkpoint=checkpoint, now=stamp(12))
        require_restart_coverage((MODULE, "open_sources"), (MODULE, "_verify_event"))
        first = reopened.get(expected=expected[0], now=stamp(12))
        require_restart_coverage((MODULE, "get"), (MODULE, "_verify_event"),
                                 ("workflow_m3_identity", "validate_active_evidence"))
        if mode == "--seed-indirect-open":
            try:
                with seed_indirect_read("validate_active_evidence"):
                    reopened.get(expected=expected[1], now=stamp(12))
            except AssertionError as error:
                intended = "forbidden indirect operation: open"
                if (str(error) != intended or HITS != [intended]
                        or not {(MODULE, "get"), (MODULE, "_verify_event")} <= CALLS):
                    raise
                print(f"OPTION_A restart site={site} seeded_indirect_open_blocked=1 "
                      "after_reopen=1 after_first_read=1 hits=1", flush=True)
                return 0
            raise AssertionError("Restart missed the seeded indirect fixture read")
        second = reopened.get(expected=expected[1], now=stamp(12))
        require_restart_coverage((MODULE, "get"), (MODULE, "_verify_event"),
                                 ("workflow_m3_identity", "validate_active_evidence"))
        print(f"OPTION_A restart site={site} startup=2 reopen=1 reads=2 hits=0", flush=True)
        print(first["source_byte_sha256"], second["source_byte_sha256"], flush=True)
        return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--reload"]:
        sys.exit(reload_process(*sys.argv[2:]))
    sys.exit(main())
