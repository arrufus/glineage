"""Write the finance dashboard's access log for the last 8 days, and the file harvester's configuration for it.

The dashboard reads id and segment of crm.public.customers twice in each hour. A report reads an edge with no cadence
over 7 days, so its coverage is harvested only once the harvester has checkpointed every hour of them. The log says it is final through the
start of the current hour, so the harvester reads each earlier hour and checkpoints it. Run it again later to add the
hours since.
"""

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path


def stamp(moment):
    return moment.isoformat().replace("+00:00", "Z")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--hours", type=int, default=192)
    parser.add_argument("--folder", type=Path, default=Path("harvest"))
    args = parser.parse_args()
    hour = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    first = hour - timedelta(hours=args.hours)
    args.folder.mkdir(exist_ok=True)
    lines = []
    for number in range(args.hours):
        start = first + timedelta(hours=number)
        for minute in (10, 40):
            lines.append({"queryId": f"dashboard-{start:%Y%m%d%H}-{minute}", "at": stamp(start + timedelta(minutes=minute)),
                          "user": "LOOKER_SVC", "tag": "finance-dashboard",
                          "objects": [{"namespace": "postgresql://crm-db:5432", "name": "crm.public.customers",
                                       "columns": ["id", "segment"]}]})
    lines.append({"finalThrough": stamp(hour)})
    (args.folder / "access-log.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
    config = args.folder / "harvester.json"
    if not config.exists():
        config.write_text(json.dumps({
            "kind": "file", "scopeId": "dashboard-reads", "namespace": "harvest://crm-db", "start": stamp(first),
            "state": "harvester-state.json", "marginSeconds": 0, "maxPeriodsPerPoll": 500,
            "platform": {"path": "access-log.jsonl"},
        }, indent=2) + "\n")
    print(f"Wrote {len(lines) - 1} dashboard queries from {stamp(first)}, final through {stamp(hour)}, to {args.folder}")


if __name__ == "__main__":
    main()
