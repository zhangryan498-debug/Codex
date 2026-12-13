"""Trusted floor intake and read-only assessment of synthetic PH variants."""

import json
from zoneinfo import ZoneInfo

from workflow_lead_weekly import encode
from workflow_live_rehearsal import stamp
from workflow_m1_seller_mapping import digest
from workflow_m2_context import BindingError, require_active_binding
from workflow_m2_fields import _dimensions_error
from workflow_m2_sources import SourceError, SourceStore, _record, _source_pin, _validate_floor


def _normalized(value):
    if not isinstance(value, str) or not value.strip():
        raise BindingError("VARIANT_INVALID_LABEL")
    return " ".join(value.split()).casefold()


def _unique(labels):
    names = {}
    for label in labels:
        key = _normalized(label)
        if key in names:
            raise BindingError("VARIANT_DUPLICATE_LABEL")
        names[key] = label
    return names


def _tuple(values, options):
    if not isinstance(values, list) or len(values) != len(options):
        raise BindingError("VARIANT_INVALID_TUPLE")
    keys = tuple(_normalized(value) for value in values)
    if any(key not in axis for key, axis in zip(keys, options)):
        raise BindingError("VARIANT_INVALID_TUPLE")
    return keys


def _matrix(seller, selected):
    values = seller["values"]
    matrix = values.get("variant_matrix")
    if not isinstance(matrix, dict):
        raise BindingError("VARIANT_MISSING_MATRIX")
    axes, allowed, rows = (matrix.get(key) for key in ("axes", "allowed_tuples", "rows"))
    if not isinstance(axes, list) or not 1 <= len(axes) <= 2:
        raise BindingError("VARIANT_AXIS_COUNT")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 50:
        raise BindingError("VARIANT_ROW_COUNT")
    if not isinstance(allowed, list) or len(allowed) != len(rows):
        raise BindingError("VARIANT_TUPLE_COVERAGE")

    options = []
    axis_names = []
    for axis in axes:
        if not isinstance(axis, dict) or not isinstance(axis.get("values"), list) or not axis["values"]:
            raise BindingError("VARIANT_INVALID_AXIS")
        axis_names.append(axis.get("name"))
        options.append(_unique(axis["values"]))
    _unique(axis_names)
    ordered = [_tuple(combination, options) for combination in allowed]
    if len(set(ordered)) != len(ordered):
        raise BindingError("VARIANT_DUPLICATE_TUPLE")

    by_tuple = {}
    sku_ids = set()
    selected_count = 0
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("seller_identity"), dict):
            raise BindingError("VARIANT_INVALID_IDENTITY")
        identity = row["seller_identity"]
        sku, revision = identity.get("sku_id"), identity.get("sku_revision")
        sku_key = _normalized(sku)
        if sku != sku.strip() or type(revision) is not int or revision < 0:
            raise BindingError("VARIANT_INVALID_IDENTITY")
        if identity != {**selected, "sku_id": sku, "sku_revision": revision}:
            raise BindingError("VARIANT_FOREIGN_SELLER")
        if sku_key in sku_ids:
            raise BindingError("VARIANT_DUPLICATE_SKU")
        sku_ids.add(sku_key)
        is_selected = identity == selected
        selected_count += is_selected
        if sku_key == _normalized(selected["sku_id"]) and not is_selected:
            raise BindingError("VARIANT_INVALID_IDENTITY")

        combination = _tuple(row.get("axis_values"), options)
        if combination in by_tuple:
            raise BindingError("VARIANT_DUPLICATE_TUPLE")
        grams = row.get("package_weight_g")
        if type(grams) is not int or grams <= 0:
            raise BindingError("VARIANT_INVALID_PACKAGE_WEIGHT")
        if is_selected and (type(values.get("package_weight_g")) is not int
                            or grams != values["package_weight_g"]):
            raise BindingError("VARIANT_INVALID_PACKAGE_WEIGHT")
        dimensions = {key: row.get(key) for key in ("dimensions_cm", "packaged_dimensions_cm")}
        if any(_dimensions_error(value) for value in dimensions.values()):
            raise BindingError("VARIANT_INVALID_DIMENSIONS")
        stock = row.get("stock")
        if type(stock) is not int or stock < 0:
            raise BindingError("VARIANT_INVALID_STOCK")
        price = row.get("price_cents")
        if type(price) is not int or price <= 0:
            raise BindingError("VARIANT_INVALID_PRICE")
        by_tuple[combination] = {
            "seller_identity": identity,
            "axis_values": [axis[key] for axis, key in zip(options, combination)],
            "package_weight_g": grams, **dimensions,
            "stock": stock, "price_cents": price,
            "selected_m1_sku": is_selected, "simulation_only_sibling": not is_selected,
        }

    if set(by_tuple) != set(ordered):
        raise BindingError("VARIANT_TUPLE_COVERAGE")
    if selected_count != 1:
        raise BindingError("VARIANT_SELECTED_SKU_REQUIRED")
    if not any(row["stock"] for row in by_tuple.values()):
        raise BindingError("VARIANT_NO_SELLABLE_STOCK")

    return [{"name": axis["name"], "values": axis["values"]} for axis in axes], [
        by_tuple[key] for key in ordered
    ]


def _check_offer(source, offer, identity, clock):
    # Reuse the v1.1 structural and hash contract from custody. Recompute the
    # synthetic buyer-goods lower bound here against the exact offered price.
    _validate_floor({**source, "seller_identity": identity, "values": offer})
    authority, inputs, receipt = (offer[key] for key in ("authority", "source_input", "receipt"))
    if not (stamp(source["observed_at"]) <= clock < stamp(source["valid_until"])
            and stamp(authority["valid_from_inclusive"]) <= clock
            < stamp(authority["valid_until_exclusive"])):
        raise BindingError("VARIANT_FLOOR_EXPIRED")
    if clock.astimezone(ZoneInfo(authority["timezone"])).utcoffset() != clock.utcoffset():
        raise BindingError("VARIANT_INVALID_FLOOR")
    price, discount = inputs.get("price_cents"), inputs.get("discount_cents")
    if type(price) is not int or price <= 0 or type(discount) is not int or not 0 <= discount <= price:
        raise BindingError("VARIANT_INVALID_FLOOR_INPUT")
    lower = price - discount
    if lower != authority["lower_bound_cents"]:
        raise BindingError("VARIANT_INVALID_FLOOR_CALCULATION")
    return price, {
        "floor_cents": authority["floor_cents"], "floor_inclusive": authority["floor_inclusive"],
        "lower_bound_cents": lower,
        "floor_evidence_sha256": {key: receipt[key] for key in (
            "authority_sha256", "packet_sha256", "input_sha256", "calculation_sha256")},
    }


def _offers(source, identities, clock):
    values = source["values"]
    additional = values.get("variant_offers", [])
    if not isinstance(additional, list):
        raise BindingError("VARIANT_INVALID_FLOOR")
    by_sku = {sku: {} for sku in identities}
    for offer in (values, *additional):
        try:
            sku = offer["authority"]["sku"]
            identity = identities[sku]
            inputs = offer["source_input"]
            has_identity_pin = "seller_identity" in inputs
            if offer is not values or has_identity_pin:
                if encode(inputs.get("seller_identity")) != encode(identity):
                    raise BindingError("VARIANT_FOREIGN_FLOOR")
            price, floor = _check_offer(source, offer, identity, clock)
        except BindingError:
            raise
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as error:
            raise BindingError("VARIANT_INVALID_FLOOR") from error
        if price in by_sku[sku]:
            raise BindingError("VARIANT_DUPLICATE_PRICE_EVIDENCE")
        by_sku[sku][price] = floor
    return by_sku


def _require_floor_seller(floor, seller_pin):
    seller_refs = [ref for ref in floor["references"] if ref["kind"] == "seller"]
    if seller_refs != [seller_pin]:
        raise BindingError("VARIANT_FLOOR_SELLER_MISMATCH")


def _matrix_offers(floor, rows, now):
    identities = {row["seller_identity"]["sku_id"]: row["seller_identity"] for row in rows}
    return _offers(floor, identities, stamp(now))


def intake_variant_floor(workbench, screening, raw, *, origin, decision_id=None, now=None):
    """Publish a K floor for the current seller matrix from trusted Python.

    Accept the SourceStore floor bytes with exactly one seller reference, pinned
    to the current seller revision. Return the SourceStore intake receipt.
    Custody or variant failures raise BindingError before the floor is written.
    """
    with workbench.gate:
        if origin != "trusted_local_python" or type(raw) is not bytes:
            raise SourceError("UNTRUSTED_SOURCE")
        sampled = workbench.m1_clock() if now is None else now
        store = SourceStore(workbench)
        binding, binding_sha = store._binding(screening, decision_id, sampled)
        values = store._m1_values(binding)
        floor = _record(raw, binding, values)
        if floor["kind"] != "floor":
            raise BindingError("VARIANT_INVALID_FLOOR")

        # An expired floor must not prevent intake of its replacement.
        records = store._records(binding, binding_sha, values)
        seller_key = max((key for key in records if key[0] == "seller"), default=None)
        if seller_key is None:
            raise BindingError("VARIANT_MISSING_SOURCE")
        seller, seller_sha, _ = records[seller_key]
        _require_floor_seller(floor, _source_pin(seller, seller_sha))
        _, rows = _matrix(seller, binding["seller_identity"])
        _matrix_offers(floor, rows, sampled)
        return store.intake(screening, raw, origin=origin, decision_id=binding["decision_id"],
                            now=sampled)


def evaluate_variants(workbench, screening, *, decision_id=None, price_edits=None, now=None):
    """Return ordered 2.3 rows and exact active PHP price choices.

    Trusted seller values contain variant_matrix with axes, ordered
    allowed_tuples and explicit rows. Each row names its full seller_identity,
    ordered axis_values, package_weight_g, optional dimensions in cm, stock
    and default price_cents. The active floor receipt contains the selected
    SKU's v1.1 offer plus optional variant_offers with the same v1.1 shape,
    under the enclosing custody observation window. Each supplemental offer's
    source_input also pins the full seller_identity. Every offer binds the
    gross price and discount in integer PHP centavos through source_input.

    price_edits maps returned 64-hex row references to exact evidenced prices.
    References are scoped to the binding and active evidence fingerprint.
    Invalid evidence or edits raise BindingError codes. Trusted Python may
    pass a shared sampled now while holding the gate. Evaluation writes zero
    profile bytes.
    """
    with workbench.gate:
        sampled = workbench.m1_clock() if now is None else now
        try:
            binding = require_active_binding(workbench, screening, decision_id=decision_id, now=sampled)
            decision_id = binding["decision_id"]
            store = SourceStore(workbench)
            active = store.active(screening, decision_id=decision_id, now=sampled)
            seller_pin = active["sources"].get("seller")
            floor_pin = active["sources"].get("floor")
            if seller_pin is None or floor_pin is None:
                raise BindingError("VARIANT_MISSING_SOURCE")
            seller = json.loads(store.read_receipt(screening, decision_id, seller_pin, now=sampled))
            floor = json.loads(store.read_receipt(screening, decision_id, floor_pin, now=sampled))
            axes, rows = _matrix(seller, binding["seller_identity"])
            _require_floor_seller(floor, seller_pin)
            offers = _matrix_offers(floor, rows, sampled)
        except BindingError:
            raise
        except (OSError, ValueError) as error:
            raise BindingError("VARIANT_INVALID_EVIDENCE") from error

        if price_edits is None:
            price_edits = {}
        if not isinstance(price_edits, dict) or len(price_edits) > len(rows):
            raise BindingError("VARIANT_INVALID_PRICE_EDITS")
        refs = {digest(encode([active["fingerprint_sha256"], row["seller_identity"]])): row
                for row in rows}
        if price_edits.keys() - refs.keys():
            raise BindingError("VARIANT_UNKNOWN_ROW_REFERENCE")

        for ref, row in refs.items():
            choices = offers[row["seller_identity"]["sku_id"]]
            default = row["price_cents"]
            if default not in choices:
                raise BindingError("VARIANT_MISSING_PRICE_EVIDENCE")
            price = price_edits.get(ref, default)
            if type(price) is not int or price <= 0:
                raise BindingError("VARIANT_INVALID_PRICE")
            if price not in choices:
                raise BindingError("VARIANT_UNSUPPORTED_PRICE")
            row.update(choices[price], row_ref=ref, price_cents=price, currency="PHP",
                       price_choices_cents=sorted(choices), status="VALID",
                       seller_source_sha256=seller_pin["sha256"],
                       floor_source_sha256=floor_pin["sha256"])

        return {
            "status": "VALID",
            "binding_sha256": active["binding_sha256"],
            "source_fingerprint_sha256": active["fingerprint_sha256"],
            "seller_source": seller_pin, "floor_source": floor_pin,
            "axes": axes, "rows": rows,
        }
