"""Offline PH readback, eligibility and OPTION_A verification."""

import ast
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import tokenize
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import verify_m3_key as option
from m2_case import CASE, EXPIRES, FIRST, SELLER, M2Case
from verify_m2_context import block_egress
from verify_m2_journal import JournalTest
from verify_m2_simulation import SimulationTest
from workflow_m2_journal import JournalStore
import workflow_m2_simulation as simulation


MODULE = "workflow_m3_ph"
SOURCE = option.PRODUCTION / (MODULE + ".py")
PRODUCTION = SOURCE.parent.relative_to(option.ROOT)
QA = "bava-tokenplan-new-test-design-qa-ph-"
ACTIVE = False
ATTRIBUTION = True
HITS = []
CALLS = set()
ROOT = None
ph = None


def static_scan(git, root):
    source = root / PRODUCTION / SOURCE.name
    tracked = subprocess.check_output(
        [git, "ls-files", "-z", "--", PRODUCTION.as_posix()], cwd=root,
    ).decode("utf-8").split("\0")
    files = {root / name for name in tracked if name.endswith(".py")}
    assert source in files, "PH production module must be tracked"
    for path in sorted(files):
        data = path.read_bytes()
        for node in ast.walk(ast.parse(data, filename=str(path))):
            for module, member in option.imports(node):
                root = module.split(".")[0]
                assert root not in {"tests", "scripts"}, (path, node.lineno)
                assert module or member not in {"tests", "scripts"}, (path, node.lineno)
                if path == source:
                    assert not getattr(node, "level", 0), node.lineno
                    assert (root in option.PURE and root != "workflow_live" and member in option.PURE[root]
                            or root.startswith(("workflow_m1_", "workflow_m2_", "workflow_m3_"))
                            or root in sys.stdlib_module_names and root not in option.BLOCKED_MODULES), (
                                path, node.lineno, root)
        if path == source:
            banned = option.BLOCKED_NAMES | {"__loader__", "sys", "insert", "run_path", "run_module"}
            for token in tokenize.tokenize(io.BytesIO(data).readline):
                if token.type == tokenize.NAME:
                    assert token.string not in banned, token
                if token.type == tokenize.STRING:
                    assert not set(token.string.replace("\\", "/").strip("'\"").split("/")) & {
                        "tests", "scripts", "fixtures"}, token
    return files


def verify_static_inventory():
    git = str(option.SYS_GIT) if option.SYS_GIT.is_file() else shutil.which("git")
    if git is None:
        raise RuntimeError("Local Git executable is unavailable")
    files = static_scan(git, option.ROOT)
    print(f"OPTION_A static_files={len(files)} static_hits=0")
    with TemporaryDirectory(prefix="a4-", dir="C:/tmp") as temp:
        root = Path(temp).resolve(strict=True)
        print(f"DISPOSABLE_ROOT {root}", flush=True)
        subprocess.run([git, "init", "--quiet"], cwd=root, check=True)
        for path in files:
            copy = root / path.relative_to(option.ROOT)
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(path.read_bytes())
        additional = root / PRODUCTION / "option_a_inventory_probe.py"
        assert not additional.exists(), additional
        additional.write_text("import pathlib\n", encoding="utf-8")
        subprocess.run([git, "-c", "core.autocrlf=false", "add", "--force", "--",
                        PRODUCTION.as_posix()], cwd=root, check=True)
        expanded = static_scan(git, root)
        assert expanded == {root / path.relative_to(option.ROOT) for path in files} | {additional}
        print(f"OPTION_A expanded_static_files={len(expanded)} expanded_static_hits=0")
        additional.write_text("import tests\n", encoding="utf-8")
        with unittest.TestCase().assertRaises(AssertionError) as caught:
            static_scan(git, root)
        assert caught.exception.args == ((additional, 1),), caught.exception
        print("OPTION_A expanded_prohibited_import_denied=1")


def attributed(frame):
    while ATTRIBUTION and frame is not None:
        if frame.f_globals.get("__name__") == MODULE:
            return True
        frame = frame.f_back
    return False


def deny(reason):
    HITS.append(reason)
    raise AssertionError(reason)


def profile(frame, event, _arg):
    if event == "call":
        name = frame.f_globals.get("__name__")
        call = frame.f_code.co_name
        if name == MODULE:
            CALLS.add(call)
        if name in option.EXCLUDED and call not in option.PURE.get(name, ()) and attributed(frame.f_back):
            deny(f"forbidden delegated call {name}.{call}")


WATCHED = {
    "open", "exec", "os.listdir", "os.scandir", "os.system", "os.exec", "os.spawn",
    "os.startfile", "ctypes.dlopen", "os.mkdir", "os.remove", "os.rmdir", "os.rename",
    "os.link", "os.symlink", "os.chmod", "os.utime", "os.truncate",
}


def audit(event, args):
    if not ACTIVE or not (event in WATCHED or event.startswith(("subprocess.", "socket."))):
        return
    if not attributed(sys._getframe(1)):
        return
    if event == "open":
        if type(args[0]) is int and args[1] in ("r", "rb"):
            return
        path = Path(os.fsdecode(args[0])) if type(args[0]) in (str, bytes) else None
        if path is not None and (path.is_relative_to(ROOT) or path == SOURCE and "<module>" in CALLS):
            if path != SOURCE and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
                deny("write during PH readback")
            if path != SOURCE:
                return
        deny("forbidden indirect open")
    if event == "exec":
        if Path(args[0].co_filename) == SOURCE:
            return
        deny("forbidden dynamic execution")
    if event in {"os.listdir", "os.scandir"} and not Path(args[0]).is_relative_to(ROOT):
        deny("forbidden directory read")
    if event.startswith(("socket.", "subprocess.")) or event in {
        "os.system", "os.exec", "os.spawn", "os.startfile", "ctypes.dlopen",
        "os.mkdir", "os.remove", "os.rmdir", "os.rename", "os.link", "os.symlink",
        "os.chmod", "os.utime", "os.truncate",
    }:
        deny(f"forbidden operation {event}")


@contextmanager
def monitor(root):
    global ACTIVE, ROOT, ph
    ROOT = root
    sys.addaudithook(audit)
    # Keep the time zone object alive so no system data lookup is needed during readback.
    zone = ZoneInfo("Asia/Manila")
    import workflow_m3_sources
    assert zone.key == "Asia/Manila"
    sys.setprofile(profile)
    ACTIVE = True
    try:
        import workflow_m3_ph as subject
        ph = subject
    finally:
        ACTIVE = False
        sys.setprofile(None)
    yield


@contextmanager
def traced_read():
    global ACTIVE
    sys.setprofile(profile)
    ACTIVE = True
    try:
        yield
    finally:
        ACTIVE = False
        sys.setprofile(None)


class VerifyPH(unittest.TestCase):
    configure = SimulationTest.configure
    intake = SimulationTest.intake
    policy = SimulationTest.policy
    ready = SimulationTest.ready
    request = SimulationTest.request
    reservation = JournalTest.reservation
    records = JournalTest.records

    def setup_case(self, *, prepare=True, draft=True, profile_prefix=QA):
        profile = ROOT / (profile_prefix + sha256(self._testMethodName.encode()).hexdigest()[:8])
        profile.mkdir()
        self.case = M2Case(profile)
        self.addCleanup(self.case.close)
        self.app = self.case.app
        self.screening = self.case.first
        if prepare:
            self.decision = self.case.decide(self.screening)
            self.decision_id = self.decision["decision_id"]
            if draft:
                self.case.save_draft(self.screening, self.decision)
        from workflow_m2_sources import SourceStore
        self.store = SourceStore(self.app)
        self.journal = JournalStore(self.app)
        research = self.case.crosswalk["research_identity"]
        self.identity = {
            "scope": "synthetic_offline", "site_profile": "TK/PH", "site": "PH",
            "platform": "tiktok", "currency": "PHP", "timezone": "Asia/Manila",
            "profile": profile.name, "workspace_id": SELLER["workspace_id"],
            "case_id": "a" * 32, "loop_product_id": CASE, "observed_shop": research["observed_shop"],
            "competitor_product_id": research["product_id"], "competitor_sku_id": research["sku_id"],
            "seller_shop": SELLER["seller_shop"], "product_id": SELLER["product_id"],
            "sku_id": SELLER["sku_id"], "sku_revision": str(SELLER["sku_revision"]),
        }
        self.case_bindings = {self.screening: self.identity.copy()}

    def successor(self, **options):
        screening = self.case.successor(**options)
        self.identity = {**self.identity, "case_id": "b" * 32}
        self.case_bindings = {screening: self.identity.copy()}
        return screening

    def read(self, **changes):
        arguments = {"workspace_root": ROOT, "identity": self.identity,
                     "case_bindings": self.case_bindings,
                     "request_envelope_sha256": getattr(self, "request_pin", None), **changes}
        screening = arguments.pop("screening", self.screening)
        before = self.case.artifact_hashes()
        try:
            with traced_read():
                return ph.read_ph(self.app, screening, **arguments)
        finally:
            self.assertEqual(self.case.artifact_hashes(), before)

    def deny(self, code, **changes):
        with self.assertRaises(ph.PHError) as caught:
            self.read(**changes)
        self.assertEqual(caught.exception.code, code)

    def accept(self):
        self.setup_case()
        self.ready()
        request = self.request()
        issued = simulation.build_envelope(self.app, request)
        self.request_pin = sha256(simulation.encode(issued)).hexdigest()
        return self.journal.submit(request)

    def test_accept_exact_projection_and_both_digests(self):
        accepted = self.accept()
        result = self.read(envelope_id=accepted["envelope_id"], operation=4, phase="validate")
        self.assertEqual((result["state"], result["reuse_allowed"]), ("accepted_listing", True))
        listing = result["listing"]
        receipt = accepted["receipt"]
        self.assertEqual(listing["receipt"], receipt)
        self.assertEqual(listing["seller_identity"], SELLER)
        identity_field = next(row for row in receipt["fields"]
                              if row["path"].endswith(".seller_identity") and row["returned"] == SELLER)
        row = identity_field["path"].removesuffix(".seller_identity")
        fields = {field["path"]: field["returned"] for field in receipt["fields"]}
        for key in ("price_cents", "stock", "currency"):
            self.assertEqual(listing[key], fields[f"{row}.{key}"])
        self.assertEqual(listing["receipt_raw_sha256"], sha256(simulation.encode(receipt)).hexdigest())
        self.assertNotEqual(listing["receipt_raw_sha256"], result["sha256"])
        for key, value in ph.FLAGS.items():
            self.assertIs(result[key], value) if isinstance(value, bool) else self.assertEqual(result[key], value)
        for op in range(3, 8):
            for phase in ("validate", "commit"):
                with self.subTest(op=op, phase=phase):
                    self.assertTrue(self.read(operation=op, phase=phase)["ads_evaluation_eligible"])

    def test_absence_and_draft_only(self):
        self.setup_case()
        self.assertEqual(self.read()["reason"], ph.ABSENT)
        for op in range(3, 8):
            for phase in ("validate", "commit"):
                with self.subTest(op=op, phase=phase):
                    if op in (3, 7) and phase == "validate":
                        result = self.read(operation=op, phase=phase)
                        self.assertTrue(result["draft_only"])
                        self.assertFalse(result["ads_evaluation_eligible"])
                        self.assertFalse(result["reuse_allowed"])
                    else:
                        self.deny(ph.ABSENT, operation=op, phase=phase)

    def test_screened_unbound_and_ordinary(self):
        self.setup_case(prepare=False)
        self.assertEqual(self.read()["state"], "screened")
        self.assertEqual(self.read(screening="f" * 32)["state"], "unbound")
        self.deny(ph.ABSENT, operation=3, phase="validate")
        self.assertIsNone(ph.read_ph(self.app, self.screening))
        self.assertFalse((self.case.profile / "m3-journal").exists())
        self.assertFalse((self.case.profile / "m3-sources").exists())
        self.deny("PH_WORKSPACE_REQUIRED", workspace_root=ROOT / "ordinary")

    def test_matching_non_qa_profile_denied_before_link_or_claim_reads(self):
        self.setup_case(prepare=False, profile_prefix="disposable-non-qa-")
        mapping = self.app.m1
        self.assertEqual(mapping.tasks, ROOT / self.identity["profile"] / "tasks")
        self.assertEqual((mapping.decisions.workspace_id, mapping.decisions.seller_shop),
                         (self.identity["workspace_id"], self.identity["seller_shop"]))
        self.assertTrue((mapping.tasks / self.screening / ph.LINK).is_file())
        with (patch.object(ph, "_file_bytes", wraps=ph._file_bytes) as read_file,
              patch.object(mapping, "_read_link", wraps=mapping._read_link) as read_link,
              patch.object(mapping, "_claim", wraps=mapping._claim) as locate_claim):
            self.deny("PH_WORKSPACE_REQUIRED")
        read_file.assert_not_called()
        read_link.assert_not_called()
        locate_claim.assert_not_called()

    def test_uncertain_then_proven_resolution(self):
        self.setup_case()
        self.ready()
        envelope = self.reservation(self.request())
        self.deny(ph.UNCERTAIN, operation=7, phase="validate")
        self.journal = JournalStore(self.app, read_local_proof=lambda _: simulation.encode(
            simulation.simulate(envelope)))
        self.request_pin = sha256(simulation.encode(envelope)).hexdigest()
        resolved = self.journal.reconcile(self.screening, envelope["envelope_id"])
        self.assertEqual(self.read()["listing"]["receipt"], resolved["receipt"])

    def test_terminal(self):
        self.setup_case()
        self.ready()
        with patch.object(simulation, "simulate", side_effect=lambda envelope:
                          simulation.finish_simulation(envelope, {}, completion="terminal")):
            self.journal.submit(self.request())
        self.deny(ph.TERMINAL, operation=3, phase="validate")

    def test_readback_field_sku_revision_price_stock(self):
        self.setup_case()
        self.ready()
        request = self.request()
        for index, changed in enumerate(("title", "sku_id", "sku_revision", "price_cents", "stock")):
            def divergent(envelope):
                actual = {row["path"]: deepcopy(row["proposed"]) for row in envelope["payload"]["fields"]}
                if changed == "title":
                    actual["2.1.title"] += " divergent"
                else:
                    path = next(path for path, value in actual.items()
                                if path.endswith(".seller_identity") and value == SELLER)
                    if changed == "sku_id":
                        actual[path][changed] += "-other"
                    elif changed == "sku_revision":
                        actual[path][changed] += 1
                    else:
                        suffix = path.removesuffix(".seller_identity") + "." + changed
                        actual[suffix] += 1
                return simulation.finish_simulation(envelope, actual, completion="complete")
            with self.subTest(changed=changed):
                with patch.object(simulation, "simulate", side_effect=divergent):
                    self.journal.submit({**request, "idempotency_key": f"readback-{index}"})
                self.deny("PH_READBACK_MISMATCH", operation=4, phase="commit")

    def test_stale_graph_and_exact_envelope(self):
        self.accept()
        original = simulation._active_preview
        with patch.object(simulation, "_active_preview", side_effect=lambda *args: (
                {**original(*args)[0], "source_pins": {}}, original(*args)[1])):
            self.deny(ph.STALE, operation=4, phase="commit")
        self.deny("PH_ENVELOPE_MISMATCH", request_envelope_sha256="0" * 64,
                  operation=4, phase="commit")
        self.deny("PH_REQUEST_PIN_REQUIRED", request_envelope_sha256=None,
                  operation=4, phase="commit")

    def test_swapped_and_ambiguous(self):
        accepted = self.accept()
        self.deny(ph.SWAPPED, identity={**self.identity, "competitor_sku_id": "different"})
        self.deny(ph.SWAPPED, identity={**self.identity, "seller_shop": "different"})
        self.deny(ph.SWAPPED, identity={**self.identity, "sku_revision": "01"})
        self.deny(ph.SWAPPED, envelope_id="f" * 32, operation=4, phase="validate")
        search = ph._ReadbackJournal._preflight
        def ambiguous(*args):
            inspected, folder, (attempts, sequence, previous) = search(*args)
            return inspected, folder, ({**attempts, "b" * 32: attempts[accepted["envelope_id"]]},
                                       sequence, previous)
        with patch.object(ph._ReadbackJournal, "_preflight", ambiguous):
            self.deny(ph.AMBIGUOUS, operation=5, phase="commit")

    def test_latest_screening_history_and_withdrawal(self):
        accepted = self.accept()
        newer = self.successor()
        historic = self.read()
        self.assertEqual(historic, self.read(screening=newer))
        self.assertEqual(historic["reason"], ph.HISTORICAL)
        self.assertEqual(historic["history"][0]["receipt"], accepted["receipt"])
        self.assertFalse(historic["history"][0]["reuse_allowed"])
        self.deny(ph.HISTORICAL, operation=6, phase="validate")
        self.deny(ph.ROLLBACK, now=FIRST)
        self.case.decide(newer, choice="defer", parent=self.decision_id, key="withdraw")
        self.deny(ph.WITHDRAWN, operation=3, phase="validate")
        self.assertEqual(self.read()["history"], historic["history"])

    def test_independent_case_id_binding(self):
        accepted = self.accept()
        retired = self.identity.copy()
        request_pin = self.request_pin
        self.assertFalse((self.case.profile / "m3-sources").exists())
        self.assertTrue(self.read(operation=4, phase="commit")["ads_evaluation_eligible"])
        self.deny(ph.SWAPPED, case_bindings={})
        swapped = {**retired, "case_id": "c" * 32}
        self.deny(ph.SWAPPED, identity=swapped)
        self.deny(ph.SWAPPED, identity=swapped, operation=4, phase="commit")
        newer = self.successor()
        self.assertNotEqual(self.identity["case_id"], retired["case_id"])
        self.assertEqual({**self.identity, "case_id": retired["case_id"]}, retired)
        self.assertEqual(self.request_pin, request_pin)
        for anchor in (self.screening, newer):
            with self.subTest(anchor=anchor):
                historic = self.read(screening=anchor)
                self.assertEqual(historic["identity"], self.identity)
                self.assertEqual(historic["reason"], ph.HISTORICAL)
                self.assertFalse(historic["reuse_allowed"])
                self.assertFalse(historic["ads_evaluation_eligible"])
                history, = historic["history"]
                self.assertEqual(history["envelope_id"], accepted["envelope_id"])
                self.assertEqual(history["receipt"], accepted["receipt"])
                self.assertFalse(history["reuse_allowed"])
                missing_current = {self.screening: retired}
                for inputs in ({"identity": retired}, {"case_bindings": missing_current}):
                    self.deny(ph.SWAPPED, screening=anchor, **inputs)
                    self.deny(ph.SWAPPED, screening=anchor, operation=4, phase="commit", **inputs)

    def deny_hard_link(self, path):
        original = path.read_bytes()
        self.assertEqual(path.stat().st_nlink, 1)
        self.assertTrue(self.read(operation=4, phase="commit")["ads_evaluation_eligible"])
        alias = self.case.profile / "proof-alias"
        os.link(path, alias)
        self.assertEqual(path.stat().st_nlink, 2)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(alias.read_bytes(), original)
        self.deny(ph.INVALID)
        self.deny(ph.INVALID, operation=4, phase="commit")

    def test_hard_linked_result_event(self):
        accepted = self.accept()
        path = self.records()[-1]
        event = ph._decode(path.read_bytes())
        self.assertEqual((event["kind"], event["envelope_id"]), ("result", accepted["envelope_id"]))
        self.deny_hard_link(path)

    def test_hard_linked_active_source_receipt(self):
        self.accept()
        visual = self.store.active(self.screening)["sources"]["visual"]
        path, = self.store.root.rglob(f'{visual["sha256"]}.receipt')
        self.deny_hard_link(path)

    def test_source_stop_and_journal_flag_spoof(self):
        self.accept()
        self.successor(stop=True)
        with patch.object(JournalStore, "inspect", side_effect=AssertionError("Flag used as proof")):
            self.deny(ph.WITHDRAWN, operation=7, phase="validate")
        self.assertFalse(self.read()["reuse_allowed"])

    def test_clock_expiry_and_rollback(self):
        self.accept()
        for clock in (EXPIRES, "2026-12-15T08:00:00+08:00"):
            self.deny(ph.EXPIRED, now=clock, operation=4, phase="validate")
            self.assertEqual(len(self.read(now=clock)["history"]), 1)
        self.deny(ph.ROLLBACK, now="2026-12-12T00:00:00+08:00")
        self.deny("PH_INVALID_CLOCK", now="2026-12-13T00:00:00Z")
        self.deny("PH_INVALID_CLOCK", now=FIRST.replace("T", " "))

    def test_contradictory_flags(self):
        self.accept()
        first = self.records()[0]
        event = ph._decode(first.read_bytes())
        event["value"]["envelope"]["provider_called"] = True
        event.pop("sha256")
        event["sha256"] = sha256(simulation.encode(event)).hexdigest()
        first.write_bytes(simulation.encode(event))
        self.deny("PH_CONTRADICTORY_FLAGS")

    def test_pending_successor_claim_fails_closed(self):
        self.accept()
        newer = self.successor()
        path = self.app.tasks_dir / newer / ph.LINK
        path.unlink()
        self.deny(ph.AMBIGUOUS, operation=4, phase="validate")


def run(mode):
    global ATTRIBUTION
    ATTRIBUTION = mode != "attribution-disabled"
    assert sys.flags.utf8_mode and sys.dont_write_bytecode
    assert os.environ.get("PYTHONDONTWRITEBYTECODE") == "1"
    with TemporaryDirectory(prefix="a4-", dir="C:/tmp") as temp:
        root = Path(temp).resolve(strict=True)
        assert len(str(root)) <= 25
        print(f"DISPOSABLE_ROOT {root}", flush=True)
        with monitor(root):
            if mode == "normal":
                result = unittest.TextTestRunner(verbosity=2).run(
                    unittest.defaultTestLoader.loadTestsFromTestCase(VerifyPH))
                if not result.wasSuccessful() or result.skipped:
                    return 1
                expected = {"<module>", "read_ph", "_latest", "_read", "_listing", "_event", "_windows"}
                assert expected <= CALLS, CALLS
                assert not HITS, HITS
                print(f"OPTION_A runtime_entrypoints={len(expected)} runtime_hits=0")
            else:
                case = VerifyPH()
                try:
                    case.accept()
                    check = ph._windows

                    def delegated_read(*args, **kwargs):
                        Path(__file__).read_bytes()
                        return check(*args, **kwargs)

                    with patch.object(ph, "_windows", delegated_read):
                        try:
                            case.read()
                        except AssertionError as error:
                            assert str(error) == "forbidden indirect open" and HITS == [str(error)]
                            print("OPTION_A seeded_indirect_open_denied=1")
                            return 0
                    print("Indirect read missed when attribution was disabled", file=sys.stderr)
                    return 1
                finally:
                    case.doCleanups()
    assert not root.exists()
    print("ISOLATION owned_root_absent=1")
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 2:
        sys.addaudithook(block_egress)
        sys.exit(run(sys.argv[1]))
    verify_static_inventory()
    for mode, expected_exit in (("normal", 0), ("seed", 0), ("attribution-disabled", 1)):
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", __file__, mode], check=False,
                                capture_output=True, text=True, encoding="utf-8", timeout=220)
        print(result.stdout, end="")
        print(result.stderr, end="", file=sys.stderr)
        if result.returncode != expected_exit:
            sys.exit(1)
        if mode == "attribution-disabled":
            assert "Indirect read missed" in result.stderr
            print("OPTION_A attribution_disabled_exit=1")
