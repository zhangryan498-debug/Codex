"""Local-only M1 draft request validation, evidence custody, and safe projection."""

import json
import os
from pathlib import Path
import re
from time import monotonic
from urllib.parse import parse_qs

import workflow_ph_listing_library as listing
from workflow_lead_weekly import encode
from workflow_live_rehearsal import amount, check, identify, stamp, task_id
from workflow_m1_decision import DecisionConflict, SELLER_ID, STOP
from workflow_m1_seller_draft import MISSING_TERMS, TERMS, SellerDraftStore
from workflow_m1_seller_mapping import PH, digest, publish, read_bytes, text


HISTORICAL = "DRAFT_BLOCKED_HISTORICAL"
INELIGIBLE = "DRAFT_BLOCKED_INELIGIBLE_DECISION"
INTERNAL_MESSAGE = "本机程序未完成请求。"


class RouteError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code


def _unique_object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("Duplicate JSON key.")
    return value


def _invalid_constant(_):
    raise ValueError("Non-finite JSON number.")


def _json_object(raw):
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
    if not isinstance(value, dict):
        raise ValueError("A JSON object is required.")
    return value


def _read_body(handler, length):
    # Bound the entire upload while the handler holds the shared Workbench lock.
    deadline = monotonic() + 2
    connection = handler.connection
    previous_timeout = connection.gettimeout()
    body = bytearray()
    try:
        while len(body) < length:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            connection.settimeout(remaining)
            chunk = handler.rfile.read1(length - len(body))
            if not chunk:
                raise ValueError("Incomplete request body.")
            body.extend(chunk)
    finally:
        connection.settimeout(previous_timeout)
    return body


def request_ids(handler, query, *, write):
    if handler.client_address[0] != "127.0.0.1":
        raise RouteError(403, "m1_loopback_required", "M1 requires the local workbench.")
    headers = handler.headers
    expected = f"127.0.0.1:{handler.server.server_port}"
    if headers.get_all("Host", []) != [expected]:
        raise RouteError(403, "invalid_host", "请使用启动器给出的本机地址。")
    origins = headers.get_all("Origin", [])
    if write and not origins:
        raise RouteError(403, "m1_same_origin_required", "Submit the draft from the local workbench.")
    if origins and origins != ["http://" + expected]:
        raise RouteError(403, "invalid_origin", "请求必须来自本机工作台。")

    lengths = headers.get_all("Content-Length", [])
    transfer = headers.get_all("Transfer-Encoding", [])
    payload = None
    if write:
        if (headers.get_all("X-DT-Local", []) != ["1"]
                or len(headers.get_all("Content-Type", [])) != 1
                or headers.get_content_type() != "application/json"):
            raise RouteError(403, "invalid_request", "请求必须由本机工作台提交。")
        try:
            if transfer or len(lengths) != 1 or not re.fullmatch(r"[0-9]+", lengths[0]):
                raise ValueError
            length = int(lengths[0].lstrip("0") or "0")
            if not 2 <= length <= 12288:
                raise ValueError
            payload = _json_object(_read_body(handler, length))
        except (ValueError, RecursionError, TimeoutError):
            raise RouteError(400, "invalid_payload", "请求数据格式无效或超出长度限制。") from None
    elif transfer or lengths not in ([], ["0"]):
        raise RouteError(400, "invalid_payload", "请求数据格式无效或超出长度限制。")

    params = parse_qs(query, keep_blank_values=True)
    if "now" in params:
        raise RouteError(422, "m1_invalid_evidence", "The now query parameter is forbidden.")
    try:
        if write:
            if params or payload.keys() != {"screening", "decision_id"}:
                raise ValueError
            task_id(payload["screening"], "Screening")
            task_id(payload["decision_id"], "Customer decision")
            return payload["screening"], payload["decision_id"]
        if params.keys() != {"screening"} or len(params["screening"]) != 1:
            raise ValueError
        screening = params["screening"][0]
        task_id(screening, "Screening")
        return screening, None
    except ValueError:
        raise RouteError(422, "m1_invalid_evidence", "Invalid draft request parameters.") from None


def _entry(result):
    draft = result["draft"]
    draft_state = result["state"]
    facts = draft["sourced_product_facts"]
    dimensions = facts["dimensions_cm"]
    fields = ("decision_id decision_revision decision_sha256 state seller_identity seller_source_sha256 "
              "dossier_task_id dossier_version dossier_result_sha256 mapping_revision mapping_task_id "
              "mapping_result_sha256 policy_facts search_volume search_volume_status listing_publish_allowed "
              "execution_authorized native_review_verified platform_policy_verified model_called provider_called")
    return {
        **{key: draft[key] for key in fields.split()},
        **{key: draft["copy"][key] for key in ("title", "description", "search_terms", "hashtags")},
        "draft_task_id": draft["task_id"], "draft_state": draft_state, "reuse_allowed": draft_state == "CURRENT",
        "dimensions_cm": dimensions, "dimensions_unit": "cm" if dimensions is not None else None,
        "spec_source_ref": facts["source_ref"], "recorded_at": draft["as_of"],
    }


class DraftRoute:
    def __init__(self, profile, mapping, bind):
        self.profile = Path(profile).resolve(strict=True)
        self.sources = self.profile / "m1-seller-sources"
        self.bind = bind
        self._check_sources()
        self.mapping = mapping
        self.store = (SellerDraftStore(mapping.decisions, load_seller_source=self.load_seller_source)
                      if mapping is not None else None)

    def _check_sources(self):
        if os.path.lexists(self.sources) and (self.sources.is_symlink() or not self.sources.is_dir()
                or self.sources.resolve(strict=True) != self.sources):
            raise ValueError("Invalid local seller source storage.")

    def _source_path(self, ref):
        return self.sources / (digest(encode(["m1-seller-source", text(ref)])) + ".json")

    def _validate_source(self, source):
        check(source, "source_ref kind origin seller_identity observed_at valid_until values", "Seller source")
        text(source["source_ref"])
        seller = source["seller_identity"]
        check(seller, " ".join(SELLER_ID), "Seller identity")
        if (source["kind"] != "synthetic_offline_fixture"
                or (seller["workspace_id"], seller["seller_shop"], seller["site"]) != (
                    self.mapping.decisions.workspace_id, self.mapping.decisions.seller_shop, "PH")
                or stamp(source["observed_at"]) >= stamp(source["valid_until"])):
            raise ValueError("Invalid local seller source binding.")
        for key in ("product_id", "sku_id"):
            identify(seller[key], key)
        amount(seller["sku_revision"], "Seller SKU revision", 1, 10**6, False)

        values = source["values"]
        if source["origin"] == "seller_catalog":
            check(values, " ".join(TERMS), "Seller terms")
            for group in values.values():
                if not isinstance(group, list):
                    raise ValueError("Invalid local seller term group.")
                for term in group:
                    text(term)
        elif source["origin"] == "seller_spec_sheet":
            check(values, "dimensions_cm", "Seller dimensions")
            dimensions = values["dimensions_cm"]
            if dimensions is not None:
                if not isinstance(dimensions, list) or len(dimensions) != 3:
                    raise ValueError("Invalid local seller dimensions.")
                for value in dimensions:
                    amount(value, "Seller dimension", 1, 10000, False)
        else:
            raise ValueError("Invalid local seller source origin.")

    def load_seller_source(self, ref):
        self._check_sources()
        path = self._source_path(ref)
        if not os.path.lexists(path):
            return None
        if path.is_symlink() or path.resolve(strict=True) != path or self.bind(self.profile, path) != path:
            raise ValueError("Invalid local seller source file.")
        raw = read_bytes(path)
        source = _json_object(raw)
        self._validate_source(source)
        if source["source_ref"] != ref or encode(source) != raw:
            raise ValueError("Invalid local seller source bytes.")
        return source

    def register_seller_source(self, source):
        self._check_sources()
        self._validate_source(source)
        ref = source["source_ref"]
        raw = encode(source)
        existing = self.load_seller_source(ref)
        if existing is None:
            publish(self._source_path(ref), raw)
        elif encode(existing) != raw:
            raise DecisionConflict("Local seller source already has different bytes.")

    def intake_seller_dossier(self, ident, request, *, now):
        seller = {key: getattr(self.mapping.decisions, key) for key in ("workspace_id", "seller_shop")}
        seller.update({key: request[key] for key in ("site", "product_id", "sku_id", "sku_revision")})
        return self.store.save_dossier(ident, request, seller, mode="offline", now=now)

    def _verify_historical_receipts(self, screening, history):
        links = {}
        for record in history:
            previous = record["source_task_ids"]["screening"]
            if previous == screening:
                continue  # The active mapping read verified these receipt pins.
            if previous not in links:
                link, _ = self.mapping._read_link(previous)
                self.mapping._mapping_receipt(link)
                dossier = link["dossier"]
                if dossier is not None and self.mapping._artifact_pin(
                        dossier["task_id"], listing.FILES["json"], listing.FILES["receipt"]) != dossier:
                    raise ValueError("Historical dossier receipt changed.")
                links[previous] = self.mapping._request(link, record["actor_choice"])
            pinned = links[previous]
            keys = ("loop_product_id", "cutoff", "source_task_ids", "result_sha256")
            if any(record[key] != pinned[key] for key in keys):
                raise ValueError("Historical decision does not match its screening link.")

    def run(self, screening, decision_id, *, now):
        try:
            try:
                view = self.mapping.read(screening, now=now)
            except DecisionConflict:
                raise RouteError(409, "m1_conflict", "The screening is not the active link in this workspace.") from None
            self._verify_historical_receipts(screening, view["history"])
            case = view["loop_product_id"]
            inspected = [self.store.inspect(case, record["decision_id"], mode="offline", now=now, screening=screening)
                         for record in view["history"]]
        except (ValueError, OSError, RuntimeError, KeyError, TypeError, AttributeError):
            raise RouteError(422, "m1_invalid_evidence", "Local draft evidence is invalid or unavailable.") from None
        if decision_id is None:
            return self._read(screening, view, inspected)
        return self._save(screening, decision_id, view, now=now)

    @staticmethod
    def _read(screening, view, inspected):
        drafts, history = [], []
        current = view["current"]
        system_block = view["system_block"] or (current and current["system_block"])
        for record, result in zip(reversed(view["history"]), reversed(inspected)):
            entry = _entry(result) if result["draft"] is not None else None
            if entry:
                drafts.append(entry)
            keys = ("decision_id decision_revision parent_decision_id actor_choice system_block recorded_at "
                    "reason mapping_revision sku_revision")
            history.append({
                **{key: record[key] for key in keys.split()},
                "screening_task_id": record["source_task_ids"]["screening"], "has_draft": entry is not None,
                "draft_task_id": entry["draft_task_id"] if entry else None,
                "draft_state": entry["draft_state"] if entry else None,
                "reuse_allowed": entry["reuse_allowed"] if entry else False,
            })

        current_draft = None
        if system_block:
            state, blocked = INELIGIBLE, STOP
        elif current is None:
            state, blocked = INELIGIBLE, "NO_DECISION"
        elif current["source_task_ids"]["screening"] != screening:
            state, blocked = HISTORICAL, "RENEWAL_PENDING"
        elif current["actor_choice"] != "prepare":
            state = blocked = INELIGIBLE
        elif inspected[-1]["state"] == "CURRENT":
            current_draft = drafts[0]
            state, blocked = current_draft["state"], None
        else:
            state = inspected[-1]["state"]
            blocked = MISSING_TERMS if state == MISSING_TERMS else None

        return {
            "screening": screening, "loop_product_id": view["loop_product_id"], **PH,
            "seller_identity": view["seller_identity"], "screening_state": view["screening_state"],
            "system_block": system_block, "current_decision_id": current and current["decision_id"],
            "current_decision_revision": current and current["decision_revision"],
            "current_actor_choice": current and current["actor_choice"], "state": state,
            "can_prepare": state == "READY_TO_PREPARE", "can_reuse": current_draft is not None,
            "blocked_reason": blocked, "current_draft": current_draft, "drafts": drafts, "revision_history": history,
        }

    def _save(self, screening, decision_id, view, *, now):
        current = view["current"]
        if not any(record["decision_id"] == decision_id for record in view["history"]):
            raise RouteError(422, "m1_invalid_evidence", "The decision does not belong to this case.")
        if current["decision_id"] != decision_id:
            raise RouteError(409, HISTORICAL, "The decision was superseded.")
        if view["system_block"] or current["system_block"]:
            raise RouteError(422, INELIGIBLE, "The case has a system stop.")
        if current["source_task_ids"]["screening"] != screening:
            raise RouteError(409, HISTORICAL, "The successor screening requires a new decision.")
        if current["actor_choice"] != "prepare":
            raise RouteError(422, INELIGIBLE, "The current decision does not allow preparation.")

        case = view["loop_product_id"]
        try:
            folder = self.store.decisions.tasks_dir / self.store.draft_task_id(decision_id)
            existed = os.path.lexists(folder)
            saved = self.store.save(case, decision_id, mode="offline", now=now)
            if saved["state"] != MISSING_TERMS:
                entry = _entry({"state": "CURRENT", "draft": saved["draft"]})
                revision = current["decision_revision"]
                return {
                    "screening": screening, "loop_product_id": case, "decision_id": decision_id,
                    "decision_revision": revision, "current_decision_id": decision_id,
                    "current_decision_revision": revision, "state": saved["state"], "blocked_reason": None,
                    "created": not existed, "can_prepare": False, "can_reuse": True, "draft": entry,
                }
        except Exception:
            # A verified preflight has already run. A published draft remains for a later re-read.
            raise RouteError(500, "internal_error", INTERNAL_MESSAGE) from None
        raise RouteError(422, MISSING_TERMS, "Required seller terms are unavailable.")
