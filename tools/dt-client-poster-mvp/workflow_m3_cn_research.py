"""Read-only synthetic CN research from verified M3 source and journal custody."""

from datetime import timedelta
from pathlib import Path
import stat

from workflow_m3_identity import (
    IdentityError, _FALSE_FLAGS, bind_identity, offline_flags, semantic_sha256,
    site_timestamp, validate_active_evidence, validate_key, validate_offline_flags,
    validate_preview_sha256,
)
from workflow_m3_journal import open_journal
from workflow_m3_sources import _QA_PREFIXES, _decode, _path_info, _window, open_sources


SITE = "CN/Douyin"
DIMENSIONS = ("hook", "qianchuan", "price_fit", "refund_risk", "review_risk")
GATES = ("unsupported_claim", "forced_bundle_or_review", "unstable_supply", "ad_eligibility")
MAPPING = ("observed_shop", "competitor_product_id", "competitor_sku_id",
           "seller_shop", "product_id", "sku_id", "sku_revision")
FIELDS = {
    "cn_market": ("start", "end", "full_window", "settled_units", "promotion"),
    "cn_quote": ("grade", "currency", "unit", "pieces_per_unit", "amount_minor",
                 "moq", "moq_unit", "ordered_quantity", "order_unit"),
    # The parent source helper binds the canonical sku_revision field as text.
    "cn_mapping": (*MAPPING[:-1], "mapped_sku_revision", "unit", "pieces_per_unit"),
    "cn_rubric": ("score_floor", "window_end"),
    "cn_rating": ("dimension", "rating"),
    "cn_gate": ("gate", "hit"),
    "cn_counter": ("against",),
    "cn_resolution": ("against", "counter_byte_sha256", "assessment_byte_sha256", "cleared"),
}


class CNResearchError(IdentityError):
    """Malformed input or failed custody, with a stable machine-readable code."""


def _require(condition, code="cn_invalid_evidence"):
    if not condition:
        raise CNResearchError(code)


def _time(value):
    return site_timestamp(value, site_profile=SITE)


def _number(value, minimum=0, maximum=2**53 - 1):
    return type(value) is int and minimum <= value <= maximum


def _workspace(workbench, root, identity, expected):
    _require(root.is_absolute() and not root.drive.startswith("\\") and all(
        part != ".." and not part.endswith((" ", ".")) and ":" not in part
        for part in root.parts[1:]
    ), "cn_invalid_workspace")
    for value in (identity, expected):
        _require(type(value) is dict and value.get("site_profile") == SITE
                 and _number(value.get("sku_revision"), 1), "cn_invalid_identity")
    scope = bind_identity(
        {**identity, "sku_revision": str(identity["sku_revision"])},
        expected={**expected, "sku_revision": str(expected["sku_revision"])},
    )
    name = scope["profile"]
    _require(any(name.startswith(prefix) and len(name) > len(prefix) for prefix in _QA_PREFIXES),
             "cn_workspace_required")
    tasks = root / name / "tasks"
    _require(workbench.tasks_dir == tasks, "cn_workspace_required")
    for path in (*reversed(root.parents), root, tasks.parent, tasks):
        _path_info(path, stat.S_ISDIR)
    return scope


def _payload(kind, record, identity):
    source = _decode(record["raw_bytes"])
    validate_offline_flags(source["flags"])
    fields = source["data"]
    _require(fields.keys() == {*FIELDS[kind], "source_ref"}, "cn_invalid_fields")
    validate_key(fields["source_ref"])
    if kind == "cn_market":
        _require(type(fields["full_window"]) is bool and _number(fields["settled_units"])
                 and (fields["promotion"] is None or type(fields["promotion"]) is bool))
        _time(fields["start"])
        _time(fields["end"])
    elif kind == "cn_quote":
        for key in ("grade", "unit", "moq_unit", "order_unit"):
            validate_key(fields[key])
        _require(fields["currency"] == "CNY"
                 and _number(fields["pieces_per_unit"], 1) and _number(fields["moq"], 1)
                 and _number(fields["ordered_quantity"]) and _number(fields["amount_minor"]))
    elif kind == "cn_mapping":
        _require(all(fields[key] == identity[key] for key in MAPPING[:-1])
                 and _number(fields["mapped_sku_revision"], 1)
                 and fields["mapped_sku_revision"] == identity["sku_revision"], "cn_mapping_mismatch")
        validate_key(fields["unit"])
        _require(_number(fields["pieces_per_unit"], 1))
    elif kind == "cn_rubric":
        _require(_number(fields["score_floor"], 5, 25))
        _time(fields["window_end"])
    elif kind == "cn_rating":
        _require(fields["dimension"] in DIMENSIONS and _number(fields["rating"], 1, 5))
    elif kind == "cn_gate":
        _require(fields["gate"] in GATES and type(fields["hit"]) is bool)
    else:
        _require(fields["against"] in DIMENSIONS + GATES)
        if kind == "cn_resolution":
            _require(type(fields["cleared"]) is bool)
            validate_preview_sha256(fields["counter_byte_sha256"])
            validate_preview_sha256(fields["assessment_byte_sha256"])
    return fields


def _decision_key(pins):
    return pins["rule_version"], pins["decision_id"]


def _inventory(store, identity, now, cutoff):
    # Read the complete checkpoint-verified chain so a caller cannot omit a
    # competing match or select a retired revision using a hand-picked pin.
    chain = store._preflight(now)
    selected = {}
    current = {}
    parents = {}
    current_parents = {}
    late = []
    superseded = False
    for pins, record in chain.records.values():
        kind = pins["source_type"]
        if kind not in FIELDS:
            continue
        fields = _payload(kind, record, identity)
        observed, received, source_cutoff = (
            _time(pins[key]) for key in ("observed_at", "received_at", "cutoff")
        )
        if kind == "cn_market" and max(observed, received) > min(cutoff, source_cutoff):
            late.append(record["source_byte_sha256"])
        # Custody defines a source stream by type and ID. A linked revision
        # supersedes that stream even when its decision or rule pins change.
        key = kind, pins["source_id"]
        decision = _decision_key(pins)
        # Preflight verifies each revision was in custody by now, with its
        # observation, receipt and source cutoff no later than custody.
        cutoff_pinned = received <= source_cutoff
        current[key] = (fields, pins, record, cutoff_pinned)
        # A later source revision does not erase a recorded parent binding.
        if cutoff_pinned:
            current_parents.setdefault(decision, set()).add(pins["parent_decision_id"])
        if _time(record["recorded_at"]) > cutoff:
            superseded |= key in selected
            continue
        if max(observed, received) > cutoff:
            continue
        cutoff_valid = cutoff_pinned and source_cutoff <= cutoff
        if cutoff_valid:
            parents.setdefault(decision, set()).add(pins["parent_decision_id"])
        # Once visible, a successor supersedes its predecessor even while its
        # own cutoff is unusable. An earlier screening can still see the predecessor.
        selected[key] = (fields, pins, record, cutoff_valid)

    result = {kind: [] for kind in FIELDS}
    repin_required = False
    rubric_scopes = set()
    for (kind, _), (fields, pins, record, cutoff_valid) in selected.items():
        repin_required |= not cutoff_valid
        row = (fields, pins, record, cutoff_valid and _active(pins, now))
        result[kind].append(row)
        if kind == "cn_rubric" and cutoff_valid:
            rubric_scopes.add((*_decision_key(pins), pins["parent_decision_id"]))
    # Cutoff-valid rubrics can agree on diagnostic scope even after expiry.
    # Scoring still requires a single active rubric.
    rubric_scope = next(iter(rubric_scopes)) if len(rubric_scopes) == 1 else None
    return result, late, parents, repin_required, superseded, current, current_parents, rubric_scope


def _active(pins, now):
    try:
        validate_active_evidence(**_window(pins), now=now)
    except IdentityError as error:
        if error.code != "invalid_evidence_window":
            raise
        return False
    return True


def _decision_lineage(scope, parents):
    lineage = {}
    rule, decision, _ = scope
    while decision is not None:
        key = rule, decision
        candidates = parents.get(key, ())
        if len(candidates) != 1 or key in lineage:
            return None
        (parent,) = candidates
        lineage[key] = parent
        decision = parent
    return lineage


def _reachable_decisions(scope, parents):
    rule, decision, parent = scope
    pending = {decision, parent} - {None}
    reachable = set()
    while pending:
        decision = pending.pop()
        key = rule, decision
        if key in reachable:
            continue
        reachable.add(key)
        pending.update(parent for parent in parents.get(key, ()) if parent is not None)
    return reachable


def _in_lineage(pins, lineage):
    key = _decision_key(pins)
    return key in lineage and lineage[key] == pins["parent_decision_id"]


def _current_stop(current, current_parents, lineage, now, clock):
    if any(current_parents.get(key) != {parent} for key, parent in lineage.items()):
        return True
    # A recorded successor still supersedes history after its source is revised.
    if any(key not in lineage and any((key[0], parent) in lineage for parent in parents)
           for key, parents in current_parents.items()):
        return True
    if sum(kind == "cn_rubric" for kind, _ in current) != 1:
        return True

    rows = {kind: [] for kind in FIELDS}
    for (kind, _), (fields, pins, record, cutoff_valid) in current.items():
        if _decision_key(pins) not in lineage:
            # An unrepinned successor may appear only in the latest source rows.
            if kind == "cn_rubric" or (pins["rule_version"], pins["parent_decision_id"]) in lineage:
                return True
            continue
        if not _in_lineage(pins, lineage) or not cutoff_valid:
            return True
        rows[kind].append((fields, pins, record, _active(pins, now)))

    reasons = []
    current_rubric = _single(rows["cn_rubric"], "rubric", reasons)
    _market(rows["cn_market"], current_rubric, clock, reasons)
    _supplier(rows, reasons)
    _, _, hits, _, _, _ = _screen(rows, current_rubric, reasons)
    return bool(hits or reasons)


def _single(rows, label, reasons):
    if not rows:
        reasons.append(label + "_missing")
    elif len(rows) != 1:
        reasons.append(label + "_conflict")
    elif not rows[0][3]:
        reasons.append(label + "_stale")
    else:
        return rows[0]
    return None


def _market(rows, rubric, cutoff, reasons):
    if rubric is None:
        return [], [], []
    end = _time(rubric[0]["window_end"])
    if end > cutoff or (end.hour, end.minute, end.second, end.microsecond) != (0, 0, 0, 0):
        reasons.append("market_invalid_window_end")
        return [], [], []
    starts = [end - timedelta(days=days) for days in (21, 14, 7)]
    if any(_time(row[0]["start"]) not in starts and _time(row[0]["start"]) < end
           and _time(row[0]["end"]) > starts[0] for row in rows):
        reasons.append("market_overlapping_week")
    weeks = []
    for start in starts:
        week = _single([row for row in rows if _time(row[0]["start"]) == start],
                       "market_week", reasons)
        if week is None:
            continue
        fields, pins, _, _ = week
        if (not fields["full_window"] or _time(fields["end"]) != start + timedelta(days=7)
                or _time(pins["observed_at"]) < _time(fields["end"])):
            reasons.append("market_invalid_week")
        else:
            weeks.append(week)
    ambiguous = [week[2]["source_byte_sha256"] for week in weeks if week[0]["promotion"] is None]
    if ambiguous:
        reasons.append("market_ambiguous_promotion")
    if any(week[0]["promotion"] is True for week in weeks):
        reasons.append("market_promotion_present")
    if len(weeks) != 3:
        return [], ambiguous, weeks
    units = [week[0]["settled_units"] for week in weeks]
    deltas = [units[1] - units[0], units[2] - units[1]]
    if min(deltas) <= 0:
        reasons.append("market_not_rising")
    return deltas, ambiguous, weeks


def _supplier(rows, reasons):
    initial_reasons = len(reasons)
    quote = _single(rows["cn_quote"], "quote", reasons)
    mapping = _single(rows["cn_mapping"], "mapping", reasons)
    if quote is not None:
        data = quote[0]
        if data["grade"] != "A_SYNTHETIC_EXACT_SKU":
            reasons.append("quote_near")
        if data["ordered_quantity"] < data["moq"]:
            reasons.append("quote_insufficient_quantity")
        if (data["unit"] != data["moq_unit"] or data["unit"] != data["order_unit"]
                or mapping is not None and any(
                    data[key] != mapping[0][key] for key in ("unit", "pieces_per_unit")
                )):
            reasons.append("quote_unit_mismatch")
    if len(reasons) == initial_reasons:
        return quote[0], mapping[0]
    return None, None


def _screen(rows, rubric, reasons):
    ratings, gates = {}, {}
    used_sources = set()
    for dimension in DIMENSIONS:
        row = _single([row for row in rows["cn_rating"] if row[0]["dimension"] == dimension],
                      dimension, reasons)
        if row is not None:
            source = row[0]["source_ref"]
            if source in used_sources:
                reasons.append("rating_source_reused")
            used_sources.add(source)
            ratings[dimension] = row
    hits = []
    for gate in GATES:
        candidates = [row for row in rows["cn_gate"] if row[0]["gate"] == gate]
        if any(row[3] and row[0]["hit"] for row in candidates):
            hits.append(gate)
        row = _single(candidates, gate, reasons)
        if row is not None:
            gates[gate] = row
    assessments = ratings | gates
    unresolved = []
    for counter in rows["cn_counter"]:
        fields, pins, record, active = counter
        against = fields["against"]
        assessment = assessments.get(against)
        resolutions = [row for row in rows["cn_resolution"]
                       if row[0]["counter_byte_sha256"] == record["source_byte_sha256"]]
        resolved = (active and assessment is not None and len(resolutions) == 1
                    and resolutions[0][3])
        if resolved:
            resolution, provenance, _, _ = resolutions[0]
            resolved = (resolution["cleared"] and resolution["against"] == against
                        and resolution["assessment_byte_sha256"] == assessment[2]["source_byte_sha256"]
                        and resolution["source_ref"] not in (fields["source_ref"], assessment[0]["source_ref"])
                        and _time(provenance["observed_at"]) >= max(
                            _time(pins["observed_at"]), _time(assessment[1]["observed_at"])
                        ))
        if not resolved:
            unresolved.append(counter)
            reasons.append("counterevidence_unresolved")
    score = sum(row[0]["rating"] for row in ratings.values()) if len(ratings) == len(DIMENSIONS) else None
    floor = rubric[0]["score_floor"] if rubric is not None else None
    if score is not None and floor is not None and score < floor:
        reasons.append("score_below_floor")
    return score, floor, hits, ratings, gates, unresolved


def read_cn_research(workbench, *, workspace_root=None, identity=None, context=None,
                     source_checkpoint=None, journal_checkpoint=None, cutoff=None, now=None):
    """Evaluate a disposable CN workspace using trusted local context and pins.

    The caller supplies the complete independently configured identity in context,
    integer SKU revisions, a screening cutoff and the current +08:00 clock.
    Checkpoints are trusted last-byte digests (None only at genesis). Results
    carry both pins, the source graph and eligibility. A superseded historical
    view retains its evidence and cannot authorize preparation. Malformed inputs and
    failed custody raise CNResearchError.code. Ordinary opt-out returns None.
    No HTTP contract or profile migration is introduced.
    """
    if workspace_root is None:
        _require(all(value is None for value in (
            identity, context, source_checkpoint, journal_checkpoint, cutoff, now
        )), "cn_workspace_required")
        return None
    try:
        with workbench.gate:
            root = Path(workspace_root)
            scope = _workspace(workbench, root, identity, context)
            clock = _time(now)
            at = _time(cutoff)
            _require(at <= clock, "clock_rollback")
            store = open_sources(root, identity=scope, checkpoint=source_checkpoint, now=now)
            journal = open_journal(root, identity=scope, checkpoint=journal_checkpoint,
                                   gate=workbench.gate, clock=lambda: now)
            with journal._operation() as (history, _, _):
                pending = history.pending is not None
            (rows, late, parents, repin_required, superseded, current, current_parents,
             rubric_scope) = _inventory(store, identity, now, at)
            reasons = ["journal_unresolved"] if pending else []
            if superseded:
                reasons.append("historical_evidence_superseded")
            if repin_required:
                reasons.append("evidence_cutoff_repin_required")
            rubric = _single(rows["cn_rubric"], "rubric", reasons)
            lineage = None
            if rubric_scope is not None:
                lineage = _decision_lineage(rubric_scope, parents)
                if lineage is None or any(
                    not _in_lineage(pins, lineage) for group in rows.values()
                    for _, pins, _, _ in group
                ):
                    reasons.append("decision_lineage_mismatch")
                if (rubric is not None and not superseded and lineage is not None and at < clock
                        and _current_stop(current, current_parents, lineage, now, clock)):
                    reasons.append("historical_evidence_superseded")
            if lineage is None:
                # Invalid lineage blocks preparation. Hits on reachable decisions
                # still take priority, including hits whose parent pins conflict.
                reachable = (_reachable_decisions(rubric_scope, parents)
                             if rubric_scope is not None else set())
                screen_rows = {
                    kind: [row for row in group if _decision_key(row[1]) in reachable]
                    for kind, group in rows.items()
                }
            else:
                screen_rows = {
                    kind: [row for row in group if _in_lineage(row[1], lineage)]
                    for kind, group in rows.items()
                }
            market_reasons = []
            deltas, ambiguous, weeks = _market(screen_rows["cn_market"], rubric, at, market_reasons)
            reasons.extend(market_reasons)
            quote, mapping = _supplier(screen_rows, reasons)
            if rubric_scope is not None and any(
                pins["rule_version"] != rubric_scope[0]
                for group in rows.values() for _, pins, _, _ in group
            ):
                reasons.append("rule_version_mismatch")
            score, floor, hits, ratings, gates, _ = _screen(screen_rows, rubric, reasons)
            ready = not (hits or reasons)
            graph = {
                "identity": identity.copy(), "cutoff": cutoff,
                "source_checkpoint": source_checkpoint, "journal_checkpoint": journal_checkpoint,
                "sources": [
                    {**{key: row[2][key] for key in ("source_byte_sha256", "source_semantic_sha256",
                                                     "event_byte_sha256", "recorded_at")},
                     **{key: row[1][key] for key in ("source_type", "source_id", "revision",
                                                     "rule_version", "receipt_id", "receipt_sha256",
                                                     "decision_id", "parent_decision_id")}}
                    for group in rows.values() for row in group
                ],
            }
            return {
                **offline_flags(*sorted(_FALSE_FLAGS)),
                "state": ("ELIMINATE_RED_LINE" if hits else
                          "READY_FOR_OFFLINE_TRIAL_REVIEW" if ready else "BLOCKED"),
                "preparation_eligible": ready, "reason_codes": list(dict.fromkeys(reasons)),
                "hit_gates": hits, "score": score, "score_floor": floor,
                "market_state": ("MATCHED_RISING_SAMPLE" if deltas and not market_reasons
                                 else "BLOCKED"),
                "market_windows": [row[0] for row in weeks],
                "supplier_quote": quote, "seller_mapping": mapping,
                "dimension_ratings": {key: row[0] for key, row in ratings.items()},
                "red_line_gates": {key: row[0] for key, row in gates.items()},
                "settled_unit_deltas": deltas, "ambiguous_promotion_rows": ambiguous,
                "late_market_rows": late, "business_trend_confirmed": False,
                "promotion_causation_established": False,
                "source_graph_sha256": semantic_sha256(graph), "source_graph": graph,
            }
    except CNResearchError:
        raise
    except IdentityError as error:
        raise CNResearchError(error.code) from error
    except (OSError, RuntimeError, ValueError, TypeError) as error:
        raise CNResearchError("cn_invalid_custody") from error
