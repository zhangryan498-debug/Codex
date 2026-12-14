"""Offline verification for the Wave A1 identity and evidence primitives."""

import ast
from copy import deepcopy
from hashlib import sha256
from importlib.util import find_spec
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[2]
PRODUCTION = ROOT / "tools" / "dt-client-poster-mvp"
MODULE = "workflow_m3_identity"
SOURCE = PRODUCTION / f"{MODULE}.py"
EXCLUDED = frozenset({
    "role_tools", "role_tools_extra", "workflow_teardown", "workflow_ads",
    "workflow_campaign", "workflow_competitor", "workflow_competitor_detail",
    "workflow_commerce", "workflow_competitor_handoff", "workflow_finance_offline",
    "workflow_lead", "workflow_lead_monthly", "workflow_lead_weekly", "workflow_live",
    "workflow_live_listening", "workflow_live_recording_review", "workflow_live_rehearsal",
    "workflow_ph_campaign_offer", "workflow_portfolio_handoff", "workflow_cn_campaign_offer",
    "workflow_teardown_library", "poster_workflow", "transcription_job", "workflow_director",
})
PURE = {
    "workflow_lead_weekly": {"encode"},
    "workflow_live_rehearsal": {"stamp", "task_id", "identify", "amount", "check"},
    # stamp delegates to this parser in the unchanged helper.
    "workflow_live": {"_time"},
}
BLOCKED_MODULES = {"importlib", "runpy", "subprocess", "socket", "ctypes", "marshal", "pickle"}
BLOCKED_NAMES = {
    "__import__", "eval", "exec", "compile", "open", "read_bytes", "read_text",
    "write_bytes", "write_text", "read", "write", "load_module", "exec_module",
    "spec_from_file_location", "SourceFileLoader", "Popen", "system", "writelines",
}
PROFILES = {
    "TK/PH": ("PH", "tiktok", "PHP", "Asia/Manila", "centavos", "en-PH", "fil-PH",
              "product_gmv_max", "tiktok_purchase_ads",
              ("live_gmv_max_target_roi", "live_gmv_max_max_delivery"), "cod_terminal_loss",
              ("confirmed_collected", "pending_order_value"), "1943"),
    "CN/Douyin": ("CN", "douyin", "CNY", "Asia/Shanghai", "fen", "zh-CN", None,
                  "qianchuan_product", "qianchuan_multiplication", ("qianchuan_live",),
                  "refund_profit_erosion", ("settled_net",), "1991"),
}
SYS_GIT = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/native/git/cmd/git.exe"
FUNCTIONS_CALLED = set()
ZONE_FILES = set()
HITS = []
MONITOR = False
m3 = None


def imports(node):
    if isinstance(node, ast.Import):
        return [(alias.name, None) for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        return [(node.module or "", alias.name) for alias in node.names]
    return []


def static_scan():
    git = str(SYS_GIT) if SYS_GIT.is_file() else shutil.which("git")
    if not git:
        raise RuntimeError("Local git executable is unavailable")
    tracked = subprocess.check_output(
        [git, "ls-files", "-z", "--", "tools/dt-client-poster-mvp"],
        cwd=ROOT,
    ).decode("utf-8").split("\0")
    paths = {ROOT / name for name in tracked if name.endswith(".py")}
    if SOURCE not in paths:
        raise AssertionError("M3 identity must be tracked before verification")
    violations = []
    for path in sorted(paths):
        tree = ast.parse(path.read_bytes(), filename=str(path))
        for node in ast.walk(tree):
            for module, member in imports(node):
                root = module.split(".")[0]
                if root in {"tests", "scripts"} or (not module and member in {"tests", "scripts"}):
                    violations.append((path.name, node.lineno, "tests/scripts import"))
                if path == SOURCE:
                    allowed = (
                        root in sys.stdlib_module_names and root not in BLOCKED_MODULES
                        or root.startswith(("workflow_m1_", "workflow_m2_"))
                        or root in PURE and root != "workflow_live" and member in PURE[root]
                    )
                    if not allowed or getattr(node, "level", 0):
                        violations.append((path.name, node.lineno, f"import {module} {member}"))
            if path == SOURCE:
                symbol = getattr(node, "id", getattr(node, "attr", ""))
                regex_compile = (isinstance(node, ast.Attribute) and symbol == "compile"
                                 and isinstance(node.value, ast.Name) and node.value.id == "re")
                if symbol in BLOCKED_NAMES and not regex_compile:
                    violations.append((path.name, node.lineno, symbol))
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
    name = frame.f_code.co_name
    if module == MODULE:
        FUNCTIONS_CALLED.add(name)
    if module in EXCLUDED and name not in PURE.get(module, ()):
        block(f"excluded call: {module}.{name}")


def has_production_frame(frame):
    while frame is not None:
        if frame.f_globals.get("__name__") == MODULE:
            return True
        frame = frame.f_back
    return False


def runtime_audit(event, args):
    if not MONITOR:
        return
    if event.startswith(("socket.", "subprocess.")) or event in {
        "os.system", "os.startfile", "os.exec", "os.spawn", "ctypes.dlopen",
    }:
        block(f"network/process operation: {event}")
    if event not in {"open", "exec"}:
        return
    if not has_production_frame(sys._getframe(1)):
        return
    if event == "open" and isinstance(args[0], (str, bytes)):
        path = Path(args[0].decode() if isinstance(args[0], bytes) else args[0])
        # ZoneInfo may read IANA timezone data. Both fixture zones are pinned.
        if path in ZONE_FILES and args[1] in {"r", "rb"}:
            return
    block(f"forbidden indirect operation: {event}")


def stamp(day):
    return f"2026-12-{day:02}T08:00:00+08:00"


class VerifyKey(unittest.TestCase):
    def reject(self, code, call, *args, **kwargs):
        with self.assertRaises(m3.IdentityError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def test_identity_and_channels(self):
        for name, row in PROFILES.items():
            site, platform, currency, zone, unit, locale, pending, product, video, live, rate, settle, _ = row
            with self.subTest(site_profile=name):
                self.assertEqual(dict(m3.SITE_PROFILES[name]), {
                    "site": site, "platform": platform, "currency": currency,
                    "minor_unit": unit, "timezone": zone, "seller_locale": locale,
                    "pending_review_locale": pending, "product_channels": (product,),
                    "short_video_channels": (video,), "live_channels": live,
                    "rate_gate": rate, "settlement_fields": settle,
                })
                identity = {
                    "scope": "synthetic_offline", "site_profile": name, "profile": "qa-profile",
                    "workspace_id": "qa-workspace", "site": site, "platform": platform,
                    "currency": currency, "timezone": zone, "case_id": "a" * 32,
                    "loop_product_id": "loop", "observed_shop": "observed",
                    "competitor_product_id": "competitor-product", "competitor_sku_id": "competitor-sku",
                    "seller_shop": "seller", "product_id": "seller-product",
                    "sku_id": "seller-sku", "sku_revision": "r1",
                }
                pins = deepcopy(identity)
                self.assertEqual(m3.bind_identity(identity, expected=pins), pins)
                self.assertIsNot(m3.bind_identity(identity, expected=pins), pins)
                other = next(key for key in PROFILES if key != name)
                for field, value in zip(("site", "platform", "currency", "timezone"), PROFILES[other][:4]):
                    self.reject("site_tuple_mismatch", m3.bind_identity, identity | {field: value}, expected=pins)
                self.reject("identity_mismatch", m3.bind_identity,
                            identity | dict(zip(("site_profile", "site", "platform", "currency", "timezone"),
                                                (other, *PROFILES[other][:4]))), expected=pins)
                for field in ("case_id", "profile", "workspace_id", "loop_product_id", "observed_shop",
                              "competitor_product_id", "competitor_sku_id", "seller_shop",
                              "product_id", "sku_id", "sku_revision"):
                    alias = "b" * 32 if field == "case_id" else "different"
                    self.reject("identity_mismatch", m3.bind_identity, identity | {field: alias}, expected=pins)
                seller_fields = ("seller_shop", "product_id", "sku_id", "sku_revision")
                for field in seller_fields:
                    missing = {key: value for key, value in identity.items() if key != field}
                    self.reject("invalid_identity_fields", m3.bind_identity, missing, expected=pins)
                    self.reject("invalid_identity_fields", m3.bind_identity, identity, expected=missing)
                inferred = identity | {"seller_shop": identity["observed_shop"],
                                       "product_id": identity["competitor_product_id"],
                                       "sku_id": identity["competitor_sku_id"]}
                self.reject("identity_mismatch", m3.bind_identity, inferred, expected=pins)
                self.reject("invalid_identity_fields", m3.bind_identity, identity | {"seller_facts": {}},
                            expected=pins)
                self.reject("invalid_scope", m3.bind_identity, identity | {"scope": "live"}, expected=pins)
                self.assertEqual(m3.validate_channel(name, "product", product), product)
                self.assertEqual(m3.validate_channel(name, "short_video", video), video)
                for channel in live:
                    self.assertEqual(m3.validate_channel(name, "live", channel), channel)
                for kind, wrong in (("product", PROFILES[other][7]), ("live", video),
                                    ("short_video", PROFILES[other][8]), ("bad", product)):
                    self.reject("channel_mismatch", m3.validate_channel, name, kind, wrong)
        self.reject("invalid_site_profile", m3.validate_site_profile, "PH")

    def test_strict_ids_keys_revision(self):
        for name in PROFILES:
            with self.subTest(site_profile=name):
                decision = lambda value: m3.validate_decision_id(value, site_profile=name)
                for validator, code, length in (
                    (m3.validate_case_id, "invalid_case_id", 32),
                    (decision, "invalid_decision_id", 32),
                    (m3.validate_attempt_id, "invalid_attempt_id", 32),
                    (m3.validate_preview_sha256, "invalid_preview_sha256", 64),
                ):
                    valid = "09ab" * (length // 4)
                    self.assertEqual(validator(valid), valid)
                    for bad in (None, True, 0, valid.upper(), valid + "\n", valid[:-1],
                                "g" * length, "０" * length):
                        self.reject(code, validator, bad)
                for good in (0, 2**53 - 1):
                    self.assertEqual(m3.validate_expected_revision(good), good)
                for bad in (True, False, 0.0, "1", -1, 2**53):
                    self.reject("invalid_expected_revision", m3.validate_expected_revision, bad)
                for key in ("a", "A0_-", "b" * 64):
                    self.assertEqual(m3.validate_key(key), key)
                for bad in ("", "x" * 65, "é", "a\n", "a.b", "a/b", "a b", True):
                    self.reject("invalid_key", m3.validate_key, bad)

    def test_strict_initial_cn_choice(self):
        validate = m3.validate_decision_id
        valid = "09ab" * 8
        for site_profile in PROFILES:
            self.assertEqual(validate(valid, site_profile=site_profile, initial_cn_choice=False), valid)
            self.reject("invalid_decision_id", validate, None,
                        site_profile=site_profile, initial_cn_choice=False)
            for flag in (0, 1, None, "", "true", "false"):
                with self.subTest(site_profile=site_profile, initial_cn_choice=flag):
                    self.reject("invalid_decision_id", validate, valid,
                                site_profile=site_profile, initial_cn_choice=flag)
        self.assertIsNone(validate(None, site_profile="CN/Douyin", initial_cn_choice=True))
        self.reject("invalid_decision_id", validate, None,
                    site_profile="TK/PH", initial_cn_choice=True)
        self.reject("invalid_decision_id", validate, None,
                    site_profile="CN/Douyin", initial_cn_choice=1)

    def test_hashes_and_canonical_bytes(self):
        for name, row in PROFILES.items():
            with self.subTest(site_profile=name):
                locale_text = "商品" if row[0] == "CN" else "Piñata"
                value = {"text": locale_text, "items": [0, False, None, {"source_sha256": "a" * 64}]}
                canonical = ('{"items":[0,false,null,{"source_sha256":"' + "a" * 64
                             + '"}],"text":"' + locale_text + '"}').encode("utf-8")
                upstream = b" " + canonical + b"\r\n"
                expected = sha256(canonical).hexdigest()
                self.assertEqual(m3.semantic_json_bytes(value), canonical)
                self.assertEqual(m3.semantic_sha256(value), expected)
                self.assertEqual(m3.semantic_sha256(dict(reversed(tuple(value.items())))), expected)
                self.assertEqual(m3.semantic_sha256(json.loads(upstream)), expected)
                self.assertEqual(m3.raw_sha256(upstream), sha256(upstream).hexdigest())
                self.assertNotEqual(m3.raw_sha256(upstream), expected)
                self.assertEqual(m3.require_canonical_json(canonical, value), canonical)
                for bad in (upstream, canonical + b"\n", b"\xef\xbb\xbf" + canonical,
                            canonical.replace(b'"items":', b'"items": ')):
                    self.reject("noncanonical_json", m3.require_canonical_json, bad, value)
                for bad in (0.0, float("nan"), float("inf"), float("-inf"), (1,), b"bytes"):
                    self.reject("invalid_json_value", m3.semantic_sha256, {"nested": [bad]})
                self.reject("invalid_json_value", m3.semantic_sha256, {"text": "\ud800"})
                self.reject("invalid_json_key", m3.semantic_sha256, {"nested": {True: "value"}})
                self.reject("invalid_json_object", m3.semantic_sha256, [value])
                for field in ("sha256", "semantic_sha256", "receipt_sha256"):
                    self.reject("self_digest_present", m3.semantic_sha256,
                                value | {field: expected}, self_digest_field="receipt_sha256")
                self.reject("invalid_stored_bytes", m3.raw_sha256, canonical.decode("utf-8"))
                self.reject("invalid_stored_bytes", m3.require_canonical_json, "text", value)

    def test_clocks_and_historical_verification(self):
        for name, row in PROFILES.items():
            with self.subTest(site_profile=name):
                window = dict(site_profile=name, observed_at=stamp(9), cutoff=stamp(10),
                              received_at=stamp(11), valid_until=stamp(13))
                active = m3.validate_active_evidence
                self.assertEqual(active(**window, now=stamp(11), linked_cutoffs=[stamp(11)],
                                        latest_recorded_at=stamp(11)).isoformat(), stamp(11))
                self.assertEqual(active(**(window | {"observed_at": stamp(10), "received_at": stamp(10)}),
                                        now=stamp(10)).isoformat(), stamp(10))
                self.assertEqual(m3.validate_recorded_evidence(**window, recorded_at=stamp(11),
                                                              latest_recorded_at=stamp(10)).isoformat(),
                                 stamp(11))
                for changed, now, code in (
                    ({}, stamp(13), "invalid_evidence_window"),
                    ({"observed_at": stamp(11)}, stamp(11), "invalid_evidence_window"),
                    ({"received_at": stamp(12)}, stamp(11), "invalid_evidence_window"),
                    ({}, stamp(9), "clock_rollback"),
                    ({"linked_cutoffs": [stamp(10), stamp(12)]}, stamp(11), "clock_rollback"),
                    ({"latest_recorded_at": stamp(12)}, stamp(11), "clock_rollback"),
                    ({}, stamp(12).replace("+08:00", "+09:00"), "invalid_site_timestamp"),
                    ({}, stamp(12).replace("+08:00", "Z"), "invalid_site_timestamp"),
                    ({}, "2026-02-30T08:00:00+08:00", "invalid_site_timestamp"),
                ):
                    self.reject(code, active, **(window | changed), now=now)
                self.reject("invalid_evidence_window", m3.validate_recorded_evidence, **window,
                            recorded_at=stamp(10))
                self.reject("site_timezone_mismatch", m3.site_timestamp,
                            f"{row[-1]}-07-01T08:00:00+08:00", site_profile=name)

    def test_non_execution_flags(self):
        flags = (
            "provider_called", "model_called", "media_generated", "generation_verified",
            "ffmpeg_called", "gflow_called", "asr_executed", "source_media_copied",
            "publication_authorized", "live_performance_verified", "causal_roi_proven",
            "registration_submitted", "coupon_written", "inventory_locked", "price_written_to_store",
            "live_stream_captured", "alert_dispatched_externally", "intervention_executed",
            "account_mutated", "campaign_created", "bid_written", "spend_executed",
        )
        expected = dict(scope="synthetic_offline", simulated_only=True, execution_authorized=False,
                        commercial_signoff=False, native_language_hs08_signoff=False)
        result = m3.offline_flags(*flags)
        self.assertEqual(result, expected | dict.fromkeys(flags, False))
        m3.validate_offline_flags(result, *flags)
        for key in result:
            self.reject("contradictory_offline_flags", m3.validate_offline_flags,
                        {field: val for field, val in result.items() if field != key}, *flags)
            self.reject("contradictory_offline_flags", m3.validate_offline_flags,
                        result | {key: "live" if key == "scope" else not result[key]}, *flags)
        self.reject("contradictory_offline_flags", m3.validate_offline_flags, result | {"spend_executed": 0})
        self.reject("unknown_offline_flag", m3.offline_flags, "unknown")


def probe_cutoffs():
    Path(__file__).with_name("m2-view.fixture.json").read_bytes()
    yield stamp(10)


def verify():
    global MONITOR, m3
    static_scan()
    # Load the runtime's local tzdata machinery before monitoring production startup.
    from zoneinfo import TZPATH, ZoneInfo
    zone_roots = [Path(path) for path in TZPATH]
    tzdata = find_spec("tzdata")
    if tzdata is not None:
        zone_roots.extend(Path(path) / "zoneinfo" for path in tzdata.submodule_search_locations)
    for zone in ("Asia/Manila", "Asia/Shanghai"):
        ZONE_FILES.update(path / zone for path in zone_roots)
        ZoneInfo(zone)
    ZoneInfo.clear_cache()

    sys.addaudithook(runtime_audit)
    sys.path.insert(0, str(PRODUCTION))
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(VerifyKey)
    MONITOR = True
    sys.setprofile(profile)
    try:
        import workflow_m3_identity as identity
        m3 = identity
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        if not result.wasSuccessful() or result.skipped or HITS:
            return 1
        public_functions = {
            name for name, value in vars(m3).items()
            if not name.startswith("_") and getattr(value, "__module__", None) == MODULE
            and hasattr(value, "__code__")
        }
        missing = (public_functions | {"<module>"}) - FUNCTIONS_CALLED
        if missing:
            raise AssertionError(f"Untraced production functions: {sorted(missing)}")
        print(f"OPTION_A runtime_public={len(public_functions)} runtime_hits=0", flush=True)

        expected = "forbidden indirect operation: open"
        try:
            m3.validate_active_evidence(
                site_profile="TK/PH", observed_at=stamp(9), cutoff=stamp(10),
                received_at=stamp(11), valid_until=stamp(13), now=stamp(11),
                linked_cutoffs=probe_cutoffs(),
            )
        except AssertionError as error:
            if str(error) != expected or HITS != [expected]:
                raise
        else:
            print("Indirect fixture access was missed", file=sys.stderr)
            return 1
        print("OPTION_A production_indirect_open_blocked=1", flush=True)
        return 0
    finally:
        sys.setprofile(None)
        MONITOR = False


def main():
    if verify():
        return 1
    # Disable only the frame walk in a fresh process with its own audit hook.
    mutation = (
        "import runpy, sys\n"
        "verify = runpy.run_path(sys.argv[1])['verify']\n"
        "verify.__globals__['has_production_frame'] = lambda frame: False\n"
        "sys.exit(verify())\n"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-c", mutation, str(Path(__file__).resolve())],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )
    if (result.returncode != 1 or "runtime_hits=0" not in result.stdout
            or "Indirect fixture access was missed" not in result.stderr.splitlines()):
        raise AssertionError((result.returncode, result.stdout, result.stderr))
    print(f"OPTION_A attribution_disabled_exit={result.returncode} — Indirect fixture access was missed",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
