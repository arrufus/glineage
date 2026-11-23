"""Quantitative agreement checks with event-time and evidence references."""

from collections import Counter
from decimal import Decimal

from .coverage import Interval, historical_support
from .models import Instant


def cadence_window(revision, settings):
    if revision is None or "cadenceSeconds" not in revision.data:
        return Decimal(settings["defaultLookbackSeconds"])
    tolerance = Decimal(str(revision.data.get("cadenceTolerance", settings["cadenceTolerance"])))
    return Decimal(revision.data["cadenceSeconds"]) * (1 + tolerance)


def _number(value):
    return int(value) if value == int(value) else float(value)


def _cadence_check(revision, at, prior, edge, scopes, settings):
    result = {
        "agreement": revision.reference(), "eventTime": at.isoformat(), "basis": "successive_deliveries",
        "expectedSeconds": revision.data["cadenceSeconds"],
        "maximumSeconds": _number(cadence_window(revision, settings)),
    }
    if prior is None:
        return {**result, "status": "unknown", "reasonCode": "no_previous_delivery"}
    before, previous = prior
    interval = Interval(before, at)
    elapsed = at.seconds_since(before)
    result.update(interval=interval.document, elapsedSeconds=_number(elapsed), previousEvidenceReceipts=previous["receipts"])
    support = historical_support(scopes, edge, interval)
    if support is None:
        return {**result, "status": "unknown", "reasonCode": "incomplete_historical_coverage"}
    return {**result, "status": "drift" if elapsed > cadence_window(revision, settings) else "within_tolerance",
            "coverage": support}


def _period_key(revision, data):
    period = data.get("volumeMeasurement", {}).get("period")
    return (revision.identity, period["start"], period["end"]) if period else None


def _volume_check(revision, data, duplicate, settings):
    limits = revision.data["volumeLimits"]
    basis, unit = limits["basis"], limits["unit"]
    tolerance = limits.get("tolerance", settings["volumeTolerance"])
    lower = max(0, limits["min"] - tolerance)
    upper = limits["max"] + tolerance
    result = {
        "agreement": revision.reference(), "eventTime": data["eventTime"], "basis": basis, "unit": unit,
        "min": limits["min"], "max": limits["max"], "tolerance": tolerance,
        "effectiveMin": lower, "effectiveMax": upper,
    }
    measure = data.get("volumeMeasurement")
    reason = None
    if measure is None:
        reason = "missing_or_unattributable_statistics"
    else:
        result["measurementReceiptId"] = measure["receiptId"]
        if period := measure.get("period"):
            result["period"] = period
        if measure["basis"] == "cumulative":
            reason = "cumulative_statistics"
        elif measure["basis"] != basis or (basis == "interval" and not measure.get("period")):
            reason = "incompatible_measurement_basis"
        elif unit not in measure["quantities"]:
            reason = "incompatible_measurement_unit"
        elif basis == "interval" and duplicate:
            reason = "multiple_measurements_for_interval"
        elif basis == "interval":
            interval = Interval.parse(measure["period"])
            starts, ends = revision.interval
            if interval.start < starts or (ends is not None and interval.end > ends):
                reason = "interval_crosses_authority"
    if reason:
        return {**result, "status": "unknown", "reasonCode": reason}
    measured = measure["quantities"][unit]
    return {**result, "measured": measured, "status": "within_tolerance" if lower <= measured <= upper else "drift"}


def evaluate_checks(qualified, start, current, edge, scopes, settings):
    """Return checks paired with the assessed later observation, if one exists."""
    cadence, volume = [], []
    previous = {}
    intervals = Counter(key for _, row, revision, _ in qualified if (key := _period_key(revision, row)))
    period_checks = set()
    for at, data, revision, assessed in qualified:
        prior = previous.get(revision.identity)
        new_instant = prior is None or prior[0] != at
        if new_instant:
            previous[revision.identity] = (at, data)
        if at < start:
            continue
        if "cadenceSeconds" in revision.data and new_instant:
            cadence.append((_cadence_check(revision, at, prior, edge, scopes, settings), assessed))
        if "volumeLimits" in revision.data:
            interval_key = _period_key(revision, data) if revision.data["volumeLimits"]["basis"] == "interval" else None
            if interval_key and interval_key in period_checks:
                continue
            if interval_key:
                period_checks.add(interval_key)
            volume.append((_volume_check(revision, data, intervals[interval_key] > 1, settings), assessed))
    if current and "cadenceSeconds" in current.data and not any(check["agreement"] == current.reference() for check, _ in cadence):
        cadence.append(({"status": "unknown", "reasonCode": "no_deliveries_in_window", "basis": "successive_deliveries",
                         "expectedSeconds": current.data["cadenceSeconds"],
                         "maximumSeconds": _number(cadence_window(current, settings)), "agreement": current.reference()}, None))
    if current and "volumeLimits" in current.data and not any(check["agreement"] == current.reference() for check, _ in volume):
        limits = current.data["volumeLimits"]
        volume.append(({"status": "unknown", "reasonCode": "no_deliveries_in_window", "agreement": current.reference(),
                        "basis": limits["basis"], "unit": limits["unit"], "min": limits["min"], "max": limits["max"],
                        "tolerance": limits.get("tolerance", settings["volumeTolerance"])}, None))
    return cadence, volume
