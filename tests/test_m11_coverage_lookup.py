"""M11 step 1: historical support reads only the checkpoints that can cover an interval, so a report's cost doesn't grow
with every checkpoint since its scope began. It must decide exactly as reading every checkpoint does."""

import random

from glineage.coverage import Interval, Record, Scope
from glineage.models import Instant


BASE = 1_800_000_000
EDGE = ("provider", "consumer", "warehouse", "orders")


def at(offset):
    return Instant(BASE + offset, "")


def iso(offset):
    return at(offset).isoformat()


def scope(chance):
    starts = chance.randrange(0, 600)
    data = {"scopeId": "scope", "sourceId": "monitor", "endpointId": "provider", "effectiveFrom": iso(starts),
            "heartbeatSeconds": 600, "direction": "outbound", "dataset": {"namespace": "warehouse", "name": "*"},
            "allCounterparties": True}
    if chance.random() < 0.4:
        data["effectiveTo"] = iso(chance.randrange(2_000, 4_000))
    covered = Scope.from_data(data, {})
    cursor = chance.randrange(-1_200, 300)
    for position in range(chance.randrange(0, 40)):
        # Mostly contiguous checkpoints, with overlaps, gaps, long spans and ones out of order.
        start = cursor + chance.choice((0, 0, 0, -60, 30, 300))
        length = chance.choice((60, 120, 120, 120, 900))
        cursor = start + length
        if chance.random() < 0.1:
            start, length = chance.randrange(-1_200, 4_000), chance.randrange(10, 2_000)
        covered.assertions.append(Record(position, f"receipt-{position}", {
            "kind": "checkpoint", "scopeId": "scope", "sourceId": "monitor",
            "interval": {"start": iso(start), "end": iso(start + length)}}, at(start + length), {}))
    chance.shuffle(covered.assertions)
    return covered


def test_covering_decides_as_every_clipped_checkpoint_does():
    decided = []
    for seed in range(300):
        chance = random.Random(seed)
        covered = scope(chance)
        for _ in range(40):
            start = chance.randrange(-1_500, 4_500)
            interval = Interval(at(start), at(start + chance.randrange(1, 1_500)))
            result = covered.cover(interval, EDGE, covered.covering(interval))
            assert result == covered.cover(interval, EDGE, covered.clipped(interval.end)), f"seed {seed}, {interval}"
            decided.append(result[0])
    # Both outcomes occur, about a fifth of the intervals being covered.
    assert 0.1 < sum(decided) / len(decided) < 0.9
