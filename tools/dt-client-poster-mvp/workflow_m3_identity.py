"""Identity and evidence primitives for the synthetic offline M3 workflow."""

from datetime import datetime, timedelta
from hashlib import sha256
import json
import re
from types import MappingProxyType
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


SITE_PROFILES = MappingProxyType({
    "TK/PH": MappingProxyType({
        "site": "PH", "platform": "tiktok", "currency": "PHP",
        "minor_unit": "centavos", "timezone": "Asia/Manila",
        "seller_locale": "en-PH", "pending_review_locale": "fil-PH",
        "product_channels": ("product_gmv_max",),
        "short_video_channels": ("tiktok_purchase_ads",),
        "live_channels": ("live_gmv_max_target_roi", "live_gmv_max_max_delivery"),
        "rate_gate": "cod_terminal_loss",
        "settlement_fields": ("confirmed_collected", "pending_order_value"),
    }),
    "CN/Douyin": MappingProxyType({
        "site": "CN", "platform": "douyin", "currency": "CNY",
        "minor_unit": "fen", "timezone": "Asia/Shanghai",
        "seller_locale": "zh-CN", "pending_review_locale": None,
        "product_channels": ("qianchuan_product",),
        "short_video_channels": ("qianchuan_multiplication",),
        "live_channels": ("qianchuan_live",),
        "rate_gate": "refund_profit_erosion",
        "settlement_fields": ("settled_net",),
    }),
})

_SCOPE = "synthetic_offline"
_SITE_FIELDS = ("site", "platform", "currency", "timezone")
_IDENTITY_KEYS = (
    "profile", "workspace_id", "loop_product_id", "observed_shop",
    "competitor_product_id", "competitor_sku_id", "seller_shop", "product_id",
    "sku_id", "sku_revision",
)
_IDENTITY_FIELDS = frozenset(("scope", "site_profile", "case_id", *_SITE_FIELDS, *_IDENTITY_KEYS))
_CHANNEL_KINDS = ("product", "short_video", "live")
_ID = re.compile(r"[0-9a-f]{32}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_KEY = re.compile(r"[A-Za-z0-9_-]{1,64}")
_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?\+08:00")
_BASE_FLAGS = {
    "scope": _SCOPE,
    "simulated_only": True,
    "execution_authorized": False,
    "commercial_signoff": False,
    "native_language_hs08_signoff": False,
}
_FALSE_FLAGS = frozenset({
    "provider_called", "model_called", "media_generated", "generation_verified",
    "ffmpeg_called", "gflow_called", "asr_executed", "source_media_copied",
    "publication_authorized", "live_performance_verified", "causal_roi_proven",
    "registration_submitted", "coupon_written", "inventory_locked",
    "price_written_to_store", "live_stream_captured", "alert_dispatched_externally",
    "intervention_executed", "account_mutated", "campaign_created", "bid_written",
    "spend_executed",
})


class IdentityError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _require_match(pattern, value, error):
    if type(value) is not str or pattern.fullmatch(value) is None:
        raise IdentityError(error)
    return value


def validate_case_id(value):
    return _require_match(_ID, value, "invalid_case_id")


def validate_decision_id(value, *, site_profile, initial_cn_choice=False):
    validate_site_profile(site_profile)
    if type(initial_cn_choice) is not bool:
        raise IdentityError("invalid_decision_id")
    if value is None and site_profile == "CN/Douyin" and initial_cn_choice is True:
        return None
    return _require_match(_ID, value, "invalid_decision_id")


def validate_attempt_id(value):
    return _require_match(_ID, value, "invalid_attempt_id")


def validate_expected_revision(value):
    if type(value) is not int or not 0 <= value <= 2**53 - 1:
        raise IdentityError("invalid_expected_revision")
    return value


def validate_preview_sha256(value):
    return _require_match(_DIGEST, value, "invalid_preview_sha256")


def validate_key(value):
    return _require_match(_KEY, value, "invalid_key")


def validate_site_profile(value):
    if type(value) is not str or value not in SITE_PROFILES:
        raise IdentityError("invalid_site_profile")
    return SITE_PROFILES[value]


def validate_channel(site_profile, kind, channel_id):
    site = validate_site_profile(site_profile)
    validate_key(channel_id)
    if kind not in _CHANNEL_KINDS or channel_id not in site[f"{kind}_channels"]:
        raise IdentityError("channel_mismatch")
    return channel_id


def _validate_identity(identity):
    if type(identity) is not dict or identity.keys() != _IDENTITY_FIELDS:
        raise IdentityError("invalid_identity_fields")
    if type(identity["scope"]) is not str or identity["scope"] != _SCOPE:
        raise IdentityError("invalid_scope")
    site = validate_site_profile(identity["site_profile"])
    if any(type(identity[field]) is not str or identity[field] != site[field] for field in _SITE_FIELDS):
        raise IdentityError("site_tuple_mismatch")
    validate_case_id(identity["case_id"])
    for field in _IDENTITY_KEYS:
        validate_key(identity[field])


def bind_identity(identity, *, expected):
    """Match every identity field to a complete trusted, explicit mapping."""
    _validate_identity(expected)
    _validate_identity(identity)
    if identity != expected:
        raise IdentityError("identity_mismatch")
    return identity.copy()


def raw_sha256(stored_bytes):
    if type(stored_bytes) is not bytes:
        raise IdentityError("invalid_stored_bytes")
    return sha256(stored_bytes).hexdigest()


def _validate_json(value):
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise IdentityError("invalid_json_key")
            _validate_json(item)
    elif type(value) is list:
        for item in value:
            _validate_json(item)
    elif value is not None and type(value) not in (str, int, bool):
        raise IdentityError("invalid_json_value")


def semantic_json_bytes(value, *, self_digest_field="sha256"):
    """Encode an M3 object with its own digest kept outside the payload."""
    validate_key(self_digest_field)
    if type(value) is not dict:
        raise IdentityError("invalid_json_object")
    if any(field in value for field in ("sha256", "semantic_sha256", self_digest_field)):
        raise IdentityError("self_digest_present")
    try:
        _validate_json(value)
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                          allow_nan=False).encode("utf-8")
    except (UnicodeEncodeError, RecursionError) as error:
        raise IdentityError("invalid_json_value") from error


def semantic_sha256(value, *, self_digest_field="sha256"):
    return raw_sha256(semantic_json_bytes(value, self_digest_field=self_digest_field))


def require_canonical_json(stored_bytes, value, *, self_digest_field="sha256"):
    """Verify exact canonical bytes against an already decoded M3 object."""
    if type(stored_bytes) is not bytes:
        raise IdentityError("invalid_stored_bytes")
    if stored_bytes != semantic_json_bytes(value, self_digest_field=self_digest_field):
        raise IdentityError("noncanonical_json")
    return stored_bytes


def site_timestamp(value, *, site_profile):
    site = validate_site_profile(site_profile)
    _require_match(_TIMESTAMP, value, "invalid_site_timestamp")
    try:
        timestamp = datetime.fromisoformat(value)
        local = timestamp.astimezone(ZoneInfo(site["timezone"]))
    except (ValueError, OverflowError, ZoneInfoNotFoundError) as error:
        raise IdentityError("invalid_site_timestamp") from error
    if local.utcoffset() != timedelta(hours=8):
        raise IdentityError("site_timezone_mismatch")
    return timestamp


def _evidence_window(site_profile, observed_at, cutoff, received_at, valid_until,
                     evaluation_time, linked_cutoffs, latest_recorded_at):
    observed, cut, received, expiry, now = (
        site_timestamp(value, site_profile=site_profile)
        for value in (observed_at, cutoff, received_at, valid_until, evaluation_time)
    )
    floors = tuple(linked_cutoffs)
    if latest_recorded_at is not None:
        floors += (latest_recorded_at,)
    if cut > now or any(site_timestamp(floor, site_profile=site_profile) > now for floor in floors):
        raise IdentityError("clock_rollback")
    if not observed <= cut or received > now or now >= expiry:
        raise IdentityError("invalid_evidence_window")
    return now


def validate_active_evidence(*, site_profile, observed_at, cutoff, received_at, valid_until,
                             now, linked_cutoffs=(), latest_recorded_at=None):
    return _evidence_window(site_profile, observed_at, cutoff, received_at, valid_until,
                            now, linked_cutoffs, latest_recorded_at)


def validate_recorded_evidence(*, site_profile, observed_at, cutoff, received_at, valid_until,
                               recorded_at, linked_cutoffs=(), latest_recorded_at=None):
    """Verify the window at its original clock using historical lineage pins."""
    return _evidence_window(site_profile, observed_at, cutoff, received_at, valid_until,
                            recorded_at, linked_cutoffs, latest_recorded_at)


def offline_flags(*applicable):
    if any(flag not in _FALSE_FLAGS for flag in applicable):
        raise IdentityError("unknown_offline_flag")
    return {**_BASE_FLAGS, **dict.fromkeys(applicable, False)}


def validate_offline_flags(result, *applicable):
    expected = offline_flags(*applicable)
    if type(result) is not dict or result.get("scope") != _SCOPE:
        raise IdentityError("contradictory_offline_flags")
    for key in expected.keys() - {"scope"}:
        actual = result.get(key)
        if actual is not expected[key]:
            raise IdentityError("contradictory_offline_flags")
    if any(result[key] is not False for key in _FALSE_FLAGS.intersection(result)):
        raise IdentityError("contradictory_offline_flags")
