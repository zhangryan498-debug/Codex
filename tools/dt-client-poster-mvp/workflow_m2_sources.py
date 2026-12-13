"""Profile-local custody for the M2 offline listing workflow.

Callers must hold workbench.gate through any action that consumes active sources.
Intake accepts original JSON bytes from trusted Python code. No HTTP input may
supply those bytes, their provenance, the clock, or the receipt pins.
"""

import errno
import json
import os
from pathlib import Path
import re
import stat
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from workflow_lead_weekly import encode
from workflow_live_rehearsal import stamp
from workflow_m1_draft_route import _json_object
from workflow_m1_seller_mapping import PH, digest
from workflow_m2_context import BindingError, inspect_binding, require_active_binding
from workflow_ph_listing_library import POLICY_FACTS


KINDS = ("seller", "floor", "visual", "policy")
SOURCE_KINDS = {
    "seller": "synthetic_offline_fixture",
    "floor": "synthetic_offline",
    "visual": "synthetic_offline_fixture",
    "policy": "synthetic_offline_shop_ops_fixture",
}
SOURCE_FIELDS = {
    "kind", "revision", "source_kind", "source_ref", "match_class", "seller_identity",
    "site", "currency", "scope", "execution_authorized", "observed_at", "valid_until",
    "m1_source_sha256", "references", "values",
}
HEX = r"[0-9a-f]{64}"
REVISION = r"[1-9][0-9]{0,17}"
SLOT = re.compile(rf"({HEX})\.({'|'.join(KINDS)})\.({REVISION})")
FLOOR_RECEIVER = "tiktok-shop-ops"
FLOOR_BASIS = "buyer_goods_per_unit"


class SourceError(BindingError):
    """A stable custody rejection safe for downstream callers to map."""


def _check_path(path, predicate, *, missing=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if missing:
            return None
        raise SourceError("MISSING_SOURCE_BYTES") from None
    if (not predicate(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or path.resolve(strict=True) != path):
        raise SourceError("INVALID_SOURCE_PATH")
    return info


def _read_regular(path):
    info = _check_path(path, stat.S_ISREG)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if (not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened)
                or not os.path.samestat(opened, _check_path(path, stat.S_ISREG))):
            raise SourceError("INVALID_SOURCE_PATH")
        return stream.read()


def _key(kind, revision):
    if kind not in KINDS or type(revision) is not int or not re.fullmatch(REVISION, str(revision)):
        raise SourceError("INVALID_SOURCE_REVISION")
    return kind, revision


def _ref(ref):
    if not isinstance(ref, dict) or set(ref) != {"kind", "revision", "sha256"}:
        raise SourceError("INVALID_SOURCE_REFERENCE")
    sha = ref["sha256"]
    if not isinstance(sha, str) or not re.fullmatch(HEX, sha):
        raise SourceError("INVALID_SOURCE_REFERENCE")
    return _key(ref["kind"], ref["revision"])


def _contains_browser_facts(value):
    if isinstance(value, dict):
        return any(
            key.casefold().replace("-", "_") in {"browser_facts", "browserfacts"}
            or (key in {"origin", "provenance", "source_kind"}
                and item in ("browser", "browser_supplied"))
            or _contains_browser_facts(item)
            for key, item in value.items()
        )
    return isinstance(value, list) and any(_contains_browser_facts(item) for item in value)


def _price_digest(value):
    # The v1.1 handoff hashes compact JSON, unlike the Workbench receipt envelope.
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"), allow_nan=False).encode("utf-8"))


def _nonblank(value):
    return isinstance(value, str) and bool(value) and value == value.strip()


def _validate_floor(row):
    """Verify the synthetic handoff and its receipt at the recorded observation."""
    values = row["values"]
    authority, packet, source_input, calculation, receipt = (
        values[key] for key in ("authority", "packet", "source_input", "calculation", "receipt")
    )
    if (values["schema_version"] != "1.1" or values["receiver"] != FLOOR_RECEIVER
            or not all(isinstance(record, dict)
                       for record in (authority, packet, source_input, calculation, receipt))):
        raise SourceError("INVALID_SOURCE")

    identity = row["seller_identity"]
    subject = {
        "platform": "tiktok", "country": PH["site"], "currency": PH["currency"],
        "sku": identity["sku_id"], "revision": identity["sku_revision"],
        "floor_scope": "each_sku", "floor_basis": FLOOR_BASIS,
    }
    for record in (authority, source_input, calculation):
        if encode({key: record[key] for key in subject}) != encode(subject):
            raise SourceError("INVALID_SOURCE")

    input_sha = _price_digest(source_input)
    calculation_sha = _price_digest(calculation)
    shared = {
        "input_sha256": input_sha, "lower_bound_basis": FLOOR_BASIS,
        "lower_bound_cents": authority["lower_bound_cents"], "rule_versions": authority["rule_versions"],
        "seller_cost_complete": True, "fees_complete": True, "unknowns": [], "conflicts": [],
    }
    for record in (authority, calculation):
        if encode({key: record[key] for key in shared}) != encode(shared):
            raise SourceError("INVALID_SOURCE")

    lower, floor = authority["lower_bound_cents"], authority["floor_cents"]
    inclusive = authority["floor_inclusive"]
    rules = authority["rule_versions"]
    if (authority["schema_version"] != "1.1" or authority["evidence_scope"] != PH["scope"]
            or authority["calculation_sha256"] != calculation_sha
            or authority["lower_bound_verified"] is not True
            or type(floor) is not int or floor < 0 or type(lower) is not int
            or type(inclusive) is not bool or lower < floor or (lower == floor and not inclusive)
            or not isinstance(rules, dict) or not rules
            or not all(_nonblank(key) and _nonblank(value) for key, value in rules.items())
            or not _nonblank(calculation["producer"])
            or calculation["method"] not in ("deterministic_calculation", "independently_reviewed")):
        raise SourceError("INVALID_SOURCE")

    authority_sha = _price_digest(authority)
    if (packet["receiver_role"] != FLOOR_RECEIVER or not _nonblank(packet["packet_id"])
            or packet["authority_sha256"] != authority_sha or packet["input_sha256"] != input_sha
            or encode(packet["payload"]) != encode(authority)):
        raise SourceError("INVALID_SOURCE")
    evaluation_time = receipt["evaluation_time"]
    expected_receipt = {
        "schema_version": "1.1", "scope": PH["scope"], "release_status": "not_authorized",
        "receiver_role": FLOOR_RECEIVER, "packet_id": packet["packet_id"],
        "authority_sha256": authority_sha, "input_sha256": input_sha,
        "calculation_sha256": calculation_sha, "packet_sha256": _price_digest(packet),
        "evaluation_time": evaluation_time, "field_gate": "pass",
        "system_receipt": "accepted", "errors": [],
    }
    if receipt != expected_receipt:
        raise SourceError("INVALID_SOURCE")

    if not _nonblank(authority["timezone"]):
        raise SourceError("INVALID_SOURCE")
    zone = ZoneInfo(authority["timezone"])
    start, evaluated, end = (
        stamp(value) for value in
        (authority["valid_from_inclusive"], evaluation_time, authority["valid_until_exclusive"])
    )
    if (not start <= evaluated <= stamp(row["observed_at"]) < end
            or any(value.astimezone(zone).utcoffset() != value.utcoffset()
                   for value in (start, evaluated, end))):
        raise SourceError("INVALID_SOURCE")


def _record(raw, binding, m1_values):
    try:
        row = _json_object(raw)
        # Also reject numeric overflow such as 1e999, which the JSON parser
        # converts to infinity even when its constant hook rejects Infinity.
        encode(row)
        if set(row) != SOURCE_FIELDS:
            raise SourceError("INVALID_SOURCE")
        kind, _ = _key(row["kind"], row["revision"])
        if (row["match_class"] != "EXACT_SKU"
                or encode(row["seller_identity"]) != encode(binding["seller_identity"])):
            raise SourceError("FOREIGN_SOURCE")
        if (row["source_kind"] != SOURCE_KINDS[kind]
                or any(row[key] != value for key, value in PH.items())
                or row["execution_authorized"] is not False
                or not isinstance(row["source_ref"], str)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", row["source_ref"])):
            raise SourceError("UNTRUSTED_SOURCE")
        if row["m1_source_sha256"] != binding["seller_source_sha256"]:
            raise SourceError("CATALOGUE_DRIFT")
        if (not isinstance(row["values"], dict) or _contains_browser_facts(row["values"])
                or not isinstance(row["references"], list)
                or stamp(row["observed_at"]) >= stamp(row["valid_until"])):
            raise SourceError("INVALID_SOURCE")
        if kind == "seller":
            if any(key not in row["values"] or encode(row["values"][key]) != encode(value)
                   for key, value in m1_values.items()):
                raise SourceError("CATALOGUE_DRIFT")
            if row["values"].get("policy_facts") != dict.fromkeys(POLICY_FACTS):
                raise SourceError("INVALID_SOURCE")
        elif kind == "floor":
            _validate_floor(row)
        keys = [_ref(ref) for ref in row["references"]]
        if len(set(keys)) != len(keys):
            raise SourceError("AMBIGUOUS_SOURCE_REVISION")
        return row
    except SourceError:
        raise
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError, RecursionError) as error:
        raise SourceError("INVALID_SOURCE") from error


def _source_pin(row, sha):
    return {"kind": row["kind"], "revision": row["revision"], "sha256": sha}


def _active(row, clock):
    if clock < stamp(row["observed_at"]):
        raise SourceError("SOURCE_CLOCK_ROLLBACK")
    expiry = stamp(row["valid_until"])
    if row["kind"] == "floor":
        expiry = min(expiry, stamp(row["values"]["authority"]["valid_until_exclusive"]))
    if clock >= expiry:
        raise SourceError("SOURCE_EXPIRED")


def _verify_references(records, *, active=(), clock=None):
    # Check the complete graph, including records outside the selected revision.
    # Only selected evidence and its dependencies need to be current.
    visited = set()
    visiting = set()

    def visit(key, check_time):
        marker = key, check_time
        if marker in visited:
            return
        if key in visiting:
            raise SourceError("INVALID_SOURCE_REFERENCE")
        visiting.add(key)
        row, _, _ = records[key]
        if check_time:
            _active(row, clock)
        for ref in row["references"]:
            target = _ref(ref)
            if target not in records:
                raise SourceError("MISSING_SOURCE_BYTES")
            if records[target][1] != ref["sha256"]:
                raise SourceError("INVALID_SOURCE_REFERENCE")
            visit(target, check_time)
        visiting.remove(key)
        visited.add(marker)

    try:
        for key in records:
            visit(key, False)
        for key in active:
            visit(key, True)
    except RecursionError as error:
        raise SourceError("INVALID_SOURCE_REFERENCE") from error


class SourceStore:
    """Read and publish immutable source receipts in a single Workbench profile.

    intake returns {binding_sha256, source, created}. active returns
    {binding_sha256, sources, revisions, fingerprint_sha256}. The sources
    map gives the highest revision per kind and fails if it is inactive.
    The fingerprint commits to every stored revision for the binding.
    read_receipt returns exact bytes for a pin, including historical pins.
    Use the same clock and hold the gate when combining active and read_receipt.

    Floor values carry v1.1 authority, packet, source_input, calculation,
    receiver and the accepted handoff receipt. Active use expires at the
    earlier of the source expiry and the price authority's exclusive end.
    """

    def __init__(self, workbench):
        self.workbench = workbench
        self.profile = workbench.tasks_dir.parent.absolute()
        self.root = self.profile / "m2-sources"
        with workbench.gate:
            self._preflight()

    def _preflight(self):
        _check_path(self.profile, stat.S_ISDIR)
        for name in ("m2-sources", "m2-journal"):
            _check_path(self.profile / name, stat.S_ISDIR, missing=True)

    def _m1_values(self, binding):
        values = {}
        origins = set()
        for ref, expected in binding["seller_source_sha256"].items():
            source = self.workbench.m1_draft.load_seller_source(ref)
            if source is None:
                raise SourceError("MISSING_SOURCE_BYTES")
            if digest(encode(source)) != expected:
                raise SourceError("CATALOGUE_DRIFT")
            origins.add(source["origin"])
            values.update(source["values"])
        if origins != {"seller_catalog", "seller_spec_sheet"} or len(binding["seller_source_sha256"]) != 2:
            raise SourceError("CATALOGUE_DRIFT")
        return values

    def _binding(self, screening, decision_id, now, *, historical=False):
        if historical:
            result = inspect_binding(self.workbench, screening, decision_id=decision_id, now=now)
            binding = next((row for row in result["drafts"] if row["decision_id"] == decision_id), None)
            if binding is None:
                raise SourceError("FOREIGN_SOURCE")
        else:
            binding = require_active_binding(self.workbench, screening, decision_id=decision_id, now=now)
        immutable = {key: value for key, value in binding.items()
                     if key not in {"draft_state", "reuse_allowed"}}
        return binding, digest(encode(immutable))

    def _records(self, binding, binding_sha, values):
        records = {}
        if not _check_path(self.root, stat.S_ISDIR, missing=True):
            return records
        for slot in sorted(self.root.iterdir()):
            if not slot.name.lower().startswith(binding_sha):
                continue
            match = SLOT.fullmatch(slot.name)
            if match is None:
                raise SourceError("AMBIGUOUS_SOURCE_REVISION")
            key = match[2], int(match[3])
            _check_path(slot, stat.S_ISDIR)
            entries = list(slot.iterdir())
            if not entries:
                raise SourceError("MISSING_SOURCE_BYTES")
            if len(entries) != 1:
                raise SourceError("AMBIGUOUS_SOURCE_REVISION")
            entry = entries[0]
            stored_binding, separator, raw = _read_regular(entry).partition(b"\n")
            sha = digest(raw)
            if separator != b"\n" or stored_binding != binding_sha.encode("ascii") or entry.name != sha + ".receipt":
                raise SourceError("INVALID_SOURCE_DIGEST")
            row = _record(raw, binding, values)
            if (row["kind"], row["revision"]) != key:
                raise SourceError("INVALID_SOURCE_REVISION")
            records[key] = row, sha, raw
        return records

    def intake(self, screening, raw, *, origin, decision_id=None, now=None):
        """Publish new bytes once after the active binding and all references pass."""
        with self.workbench.gate:
            if origin != "trusted_local_python" or type(raw) is not bytes:
                raise SourceError("UNTRUSTED_SOURCE")
            self._preflight()
            now = self.workbench.m1_clock() if now is None else now
            binding, binding_sha = self._binding(screening, decision_id, now)
            values = self._m1_values(binding)
            records = self._records(binding, binding_sha, values)
            _verify_references(records)
            row = _record(raw, binding, values)
            key = row["kind"], row["revision"]
            sha = digest(raw)
            existing = records.get(key)
            if existing is not None and existing[2] != raw:
                raise SourceError("SOURCE_REVISION_CONFLICT")
            records[key] = row, sha, raw
            _verify_references(records, active=(key,), clock=stamp(now))
            created = existing is None and self._publish(binding_sha, key, sha, raw)
            return {"binding_sha256": binding_sha, "source": _source_pin(row, sha), "created": created}

    def _publish(self, binding_sha, key, sha, raw):
        self._preflight()
        self.root.mkdir(exist_ok=True)
        _check_path(self.root, stat.S_ISDIR)
        slot = self.root / f"{binding_sha}.{key[0]}.{key[1]}"
        stored = binding_sha.encode("ascii") + b"\n" + raw
        with TemporaryDirectory(prefix=".intake-", dir=self.root) as temp:
            stage = Path(temp) / "receipt"
            stage.mkdir()
            name = sha + ".receipt"
            with (stage / name).open("xb") as stream:
                stream.write(stored)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                # One rename publishes both the revision claim and its bytes.
                stage.rename(slot)
            except OSError as error:
                if error.errno not in {errno.EEXIST, errno.ENOTEMPTY}:
                    raise
                _check_path(slot, stat.S_ISDIR)
                entries = list(slot.iterdir())
                if len(entries) == 1 and entries[0].name == name and _read_regular(entries[0]) == stored:
                    return False
                raise SourceError("SOURCE_REVISION_CONFLICT") from error
        return True

    def active(self, screening, *, decision_id=None, now=None):
        """Recheck current binding and evidence, returning deterministic pins."""
        with self.workbench.gate:
            self._preflight()
            now = self.workbench.m1_clock() if now is None else now
            binding, binding_sha = self._binding(screening, decision_id, now)
            records = self._records(binding, binding_sha, self._m1_values(binding))
            latest = {}
            for kind, revision in sorted(records):
                latest[kind] = (kind, revision)
            _verify_references(records, active=latest.values(), clock=stamp(now))
            pins = {
                "binding_sha256": binding_sha,
                "sources": {kind: _source_pin(*records[key][:2]) for kind, key in latest.items()},
                "revisions": [_source_pin(*records[key][:2]) for key in sorted(records)],
            }
            return {**pins, "fingerprint_sha256": digest(encode(pins))}

    def read_receipt(self, screening, decision_id, source, *, now=None):
        """Read exact bytes linked to a verified M2-B draft and explicit pin."""
        with self.workbench.gate:
            self._preflight()
            key = _ref(source)
            now = self.workbench.m1_clock() if now is None else now
            binding, binding_sha = self._binding(screening, decision_id, now, historical=True)
            records = self._records(binding, binding_sha, self._m1_values(binding))
            _verify_references(records)
            if key not in records:
                raise SourceError("MISSING_SOURCE_BYTES")
            _, sha, raw = records[key]
            if sha != source["sha256"]:
                raise SourceError("INVALID_SOURCE_REFERENCE")
            return raw
