"""Write-once M3 source custody for explicitly configured synthetic QA profiles.

Only trusted local callers supply configuration, expected pins, and the clock.
Keep the last returned checkpoint separately from this store and present it
on reopen. A digest kept only alongside the chain cannot detect tail loss.
"""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import stat
from tempfile import mkstemp
from threading import RLock
from types import MappingProxyType

from workflow_m3_identity import (
    IdentityError, bind_identity, raw_sha256, require_canonical_json,
    semantic_json_bytes, semantic_sha256, site_timestamp, validate_active_evidence,
    validate_attempt_id, validate_decision_id, validate_expected_revision, validate_key,
    validate_offline_flags, validate_preview_sha256, validate_recorded_evidence,
)

_QA_PREFIXES = ("bava-tokenplan-new-test-design-qa-", "bava-tokenplan-new-test-customer-qa-")
_WINDOW = ("observed_at", "received_at", "cutoff", "valid_until")
_DIGEST_FIELDS = ("source_byte_sha256", "source_semantic_sha256")
_PINS = frozenset((
    "identity", "flags", "event_id", "source_type", "source_id", "revision", "rule_version",
    "decision_id", "parent_decision_id", "previous_source_byte_sha256", "receipt_id",
    "receipt_sha256", "linked_cutoffs", *_WINDOW,
))
_EXPECTED = _PINS | set(_DIGEST_FIELDS)
_EVENT = frozenset(("scope", "sequence", "event_id", "previous_byte_sha256",
                    "recorded_at", *_DIGEST_FIELDS))


class SourceError(IdentityError):
    """Custody failure with a stable code; identity errors use the same contract."""


@contextmanager
def _filesystem():
    try:
        yield
    except OSError as error:
        raise SourceError("source_io_error") from error


def _path_info(path, kind, *, absent=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if absent:
            return None
        raise SourceError("missing_source_path") from None
    if (not kind(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or path.resolve(strict=True) != path
            or (kind is stat.S_ISREG and info.st_nlink != 1)):
        raise SourceError("invalid_source_path")
    return info


def _check_same(before, after):
    if not os.path.samestat(before, after):
        raise SourceError("source_path_changed")


def _file_bytes(path):
    info = _path_info(path, stat.S_ISREG)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode):
            raise SourceError("invalid_source_path")
        _check_same(info, opened)
        data = stream.read()
        current = os.fstat(stream.fileno())
        _check_same(current, _path_info(path, stat.S_ISREG))
        if (opened.st_size, opened.st_mtime_ns) != (current.st_size, current.st_mtime_ns):
            raise SourceError("source_path_changed")
    return data


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SourceError("duplicate_json_key")
        result[key] = value
    return result


def _decode(data):
    try:
        obj = json.loads(data, object_pairs_hook=_unique_object)
    except SourceError:
        raise
    except (ValueError, RecursionError) as error:
        raise SourceError("invalid_source_json") from error
    if type(obj) is not dict:
        raise SourceError("invalid_source_json")
    return obj


def _key(pins):
    return pins["source_type"], pins["source_id"], pins["revision"]


def _require_payload_identity(payload, identity):
    # Canonical identity field names retain their roles inside payload objects.
    roles = {field: field for field in identity}
    roles.update({
        "seller_product_id": "product_id", "seller_sku_id": "sku_id",
        "seller_shop_id": "seller_shop", "observed_shop_id": "observed_shop",
    })
    pending = [payload]
    while pending:
        value = pending.pop()
        if type(value) is dict:
            for field, fact in value.items():
                if field in roles and fact != identity[roles[field]]:
                    raise SourceError("source_payload_identity_mismatch")
            pending.extend(value.values())
        elif type(value) is list:
            pending.extend(value)


def _source(data, identity):
    byte_sha = raw_sha256(data)
    value = _decode(data)
    if value.keys() != _PINS | {"data"} or type(value["data"]) is not dict:
        raise SourceError("invalid_source_fields")
    semantic_sha = semantic_sha256(value)
    bind_identity(value["identity"], expected=identity)
    _require_payload_identity(value["data"], identity)
    validate_offline_flags(value["flags"])
    for field in ("source_type", "source_id", "rule_version", "receipt_id"):
        validate_key(value[field])
    validate_attempt_id(value["event_id"])
    validate_preview_sha256(value["receipt_sha256"])
    site = identity["site_profile"]
    validate_decision_id(value["decision_id"], site_profile=site)
    if value["parent_decision_id"] is not None:
        validate_decision_id(value["parent_decision_id"], site_profile=site)
        if value["parent_decision_id"] == value["decision_id"]:
            raise SourceError("invalid_parent_decision")
    if validate_expected_revision(value["revision"]) < 1:
        raise SourceError("invalid_source_revision")
    previous = value["previous_source_byte_sha256"]
    if previous is not None:
        validate_preview_sha256(previous)
    cutoffs = value["linked_cutoffs"]
    if type(cutoffs) is not list:
        raise SourceError("invalid_linked_cutoffs")
    for cutoff in cutoffs:
        site_timestamp(cutoff, site_profile=site)
    actual = {field: value[field] for field in _PINS}
    actual.update(source_byte_sha256=byte_sha, source_semantic_sha256=semantic_sha)
    return actual


def _match_pins(actual, expected):
    # Canonical bytes make equality type-strict, including bool versus int.
    if semantic_json_bytes(actual) != semantic_json_bytes(expected):
        raise SourceError("source_pin_mismatch")


def _window(pins):
    return {field: pins[field] for field in _WINDOW} | {
        "site_profile": pins["identity"]["site_profile"],
        "linked_cutoffs": pins["linked_cutoffs"],
    }


class _Chain:
    def __init__(self):
        self.records = {}
        self.revisions = {}
        self.event_ids = set()
        self.last = None

    def require_next(self, pins, recorded_at):
        kind, source_id, revision = _key(pins)
        prior = self.revisions.get((kind, source_id))
        prior_number = prior[0]["revision"] if prior else 0
        prior_sha = prior[1]["source_byte_sha256"] if prior else None
        if revision != prior_number + 1 or pins["previous_source_byte_sha256"] != prior_sha:
            raise SourceError("source_revision_unlinked")
        if pins["event_id"] in self.event_ids:
            raise SourceError("duplicate_source_event")
        site = pins["identity"]["site_profile"]
        if prior:
            previous = site_timestamp(prior[0]["cutoff"], site_profile=site)
            current = site_timestamp(pins["cutoff"], site_profile=site)
            received = site_timestamp(pins["received_at"], site_profile=site)
            if current < previous or (current == previous and received > previous):
                raise SourceError("source_cutoff_unlinked")
        validate_recorded_evidence(
            **_window(pins), recorded_at=recorded_at,
            latest_recorded_at=self.last["recorded_at"] if self.last else None,
        )

    def add(self, pins, record):
        key = _key(pins)
        self.records[key] = (pins, record)
        self.revisions[key[:2]] = (pins, record)
        self.event_ids.add(pins["event_id"])
        self.last = record

    def checkpoint(self):
        return self.last["event_byte_sha256"] if self.last else None


def _filename(number):
    return f"{number:016d}.source"


def _record_bytes(chain, pins, data, recorded_at):
    header = semantic_json_bytes({
        "scope": pins["identity"]["scope"],
        "sequence": len(chain.records) + 1,
        "event_id": pins["event_id"],
        "previous_byte_sha256": chain.checkpoint(),
        "recorded_at": recorded_at,
        **{field: pins[field] for field in _DIGEST_FIELDS},
    })
    body = header + b"\n" + data
    digest = raw_sha256(body)
    return digest, digest.encode("ascii") + b"\n" + body


def _verify_event(content, chain, identity):
    external, _, body = content.partition(b"\n")
    digest = raw_sha256(body)
    if external != digest.encode("ascii"):
        raise SourceError("event_byte_hash_mismatch")
    header, _, data = body.partition(b"\n")
    event = _decode(header)
    require_canonical_json(header, event)
    if (event.keys() != _EVENT or event["scope"] != identity["scope"]
            or type(event["sequence"]) is not int or event["sequence"] != len(chain.records) + 1
            or event["previous_byte_sha256"] != chain.checkpoint()):
        raise SourceError("invalid_custody_link")
    pins = _source(data, identity)
    if event["event_id"] != pins["event_id"]:
        raise SourceError("source_event_mismatch")
    for field in _DIGEST_FIELDS:
        if event[field] != pins[field]:
            raise SourceError(field + "_mismatch")
    chain.require_next(pins, event["recorded_at"])
    chain.add(pins, MappingProxyType({
        "raw_bytes": data,
        "source_byte_sha256": pins["source_byte_sha256"],
        "source_semantic_sha256": pins["source_semantic_sha256"],
        "recorded_at": event["recorded_at"],
        "event_byte_sha256": digest,
    }))


class SourceStore:
    """Profile-scoped custody. Checkpoint is the last event SHA-256 or None at genesis."""

    def __init__(self, workspace_root, *, identity, checkpoint, now):
        root = Path(workspace_root)
        if (not root.is_absolute() or root.drive.startswith("\\\\")
                or any(part in (".", "..") or part.endswith((" ", ".")) or ":" in part
                       for part in root.parts[1:])):
            raise SourceError("invalid_workspace_root")
        self._identity = bind_identity(identity, expected=identity)
        profile = self._identity["profile"]
        if not any(profile.startswith(prefix) and len(profile) > len(prefix) for prefix in _QA_PREFIXES):
            raise SourceError("source_profile_not_disposable")
        if checkpoint is not None:
            validate_preview_sha256(checkpoint)
        self._root = root
        self._profile = root / profile
        self._directory = self._profile / "m3-sources"
        self._checkpoint = checkpoint
        self._lock = RLock()
        with _filesystem():
            self._preflight(now)

    @property
    def checkpoint(self):
        return self._checkpoint

    def _parents(self):
        for path in (*reversed(self._root.parents), self._root, self._profile):
            _path_info(path, stat.S_ISDIR)

    def _preflight(self, now):
        self._parents()
        site = self._identity["site_profile"]
        now_value = site_timestamp(now, site_profile=site)
        directory = _path_info(self._directory, stat.S_ISDIR, absent=True)
        chain = _Chain()
        if directory is not None:
            entries = sorted(self._directory.iterdir())
            for number, path in enumerate(entries, 1):
                if path.name != _filename(number):
                    raise SourceError("invalid_source_directory_contents")
                _verify_event(_file_bytes(path), chain, self._identity)
            self._parents()
            _check_same(directory, _path_info(self._directory, stat.S_ISDIR))
            if sorted(self._directory.iterdir()) != entries:
                raise SourceError("source_directory_changed")
        if chain.checkpoint() != self._checkpoint:
            raise SourceError("custody_checkpoint_mismatch")
        if chain.last and now_value < site_timestamp(chain.last["recorded_at"], site_profile=site):
            raise SourceError("clock_rollback")
        return chain

    def put(self, raw_bytes, *, expected, now):
        """Validate original JSON and trusted pins, then return its immutable receipt."""
        with self._lock, _filesystem():
            chain = self._preflight(now)
            pins = _source(raw_bytes, self._identity)
            key = _key(pins)
            prior = chain.records.get(key)
            if prior and prior[1]["raw_bytes"] != raw_bytes:
                raise SourceError("source_revision_conflict")
            _match_pins(pins, expected)
            if prior:
                return prior[1]
            chain.require_next(pins, now)
            digest, content = _record_bytes(chain, pins, raw_bytes, now)
            self._publish(content, _filename(len(chain.records) + 1), now)
            self._checkpoint = digest
            return self._preflight(now).records[key][1]

    def get(self, *, expected, now, historical=False):
        """Read by exact scoped pins. Historical reads verify the original clock."""
        with self._lock, _filesystem():
            chain = self._preflight(now)
            if (type(historical) is not bool or type(expected) is not dict
                    or expected.keys() != _EXPECTED):
                raise SourceError("invalid_source_lookup")
            bind_identity(expected["identity"], expected=self._identity)
            validate_key(expected["source_type"])
            validate_key(expected["source_id"])
            validate_expected_revision(expected["revision"])
            pins, record = chain.records.get(_key(expected), (None, None))
            if record is None:
                raise SourceError("source_revision_missing")
            _match_pins(pins, expected)
            if not historical:
                validate_active_evidence(**_window(pins), now=now,
                                         latest_recorded_at=chain.last["recorded_at"])
            return record

    def _publish(self, content, name, now):
        self._parents()
        descriptor, path = mkstemp(prefix=".m3-source-", dir=self._root)
        stage = Path(path)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            self._preflight(now)
            self._directory.mkdir(exist_ok=True)
            _path_info(self._directory, stat.S_ISDIR)
            target = self._directory / name
            try:
                if os.name == "nt":
                    os.rename(stage, target)
                else:
                    os.link(stage, target)
            except FileExistsError:
                raise SourceError("source_slot_occupied") from None
        finally:
            stage.unlink(missing_ok=True)


def open_sources(workspace_root=None, *, identity=None, checkpoint=None, now=None):
    """Return None for an ordinary profile or open an explicitly configured QA store.

    Pins are the source fields other than data, plus both external source
    digests. Explicit identity facts in payload objects must match the scope
    bound by those pins. Put/get return read-only mappings with original bytes,
    both source digests, recorded_at, and the event byte SHA-256. Keep the latest
    store.checkpoint separately for subsequent opens. Rejections carry a
    stable IdentityError.code and have no HTTP or profile migration contract.
    """
    if workspace_root is None:
        if checkpoint is not None:
            raise SourceError("source_configuration_missing")
        return None
    return SourceStore(workspace_root, identity=identity, checkpoint=checkpoint, now=now)
