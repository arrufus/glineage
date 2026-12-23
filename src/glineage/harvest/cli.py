"""glineage harvest: run a harvester, or show the events it would send for one period without sending them."""

from datetime import datetime, timedelta, timezone
import json
import sys
import time

from . import Config, Harvester, HarvestError, HistoryUnavailable, Unavailable, events, period_start, platform_for
from .kit import text, utc


def _log(message):
    print(f"{text(datetime.now(timezone.utc))}  {message}", flush=True)


def run(args, call):
    config = Config.load(args.config)
    platform = platform_for(config)
    harvester = Harvester(config, platform, call, log=_log)
    _log(f"Harvesting {config.kind} for scope {config.scope_id}, {config.period_seconds} s periods, polling every "
         f"{config.poll_seconds} s. The scope's heartbeat must exceed {harvester.minimum_heartbeat_seconds} s.")
    try:
        # A missing grant or edition would fail every period, so it stops the harvester before any becomes a gap.
        platform.verify()
        while True:
            try:
                state = harvester.poll()
                _log(f"Checkpointed through {text(state.cursor)}, {len(state.gaps)} open gaps")
            except Unavailable as error:
                # Nothing was checkpointed, so coverage waits. The scope turns silent if this lasts past its heartbeat.
                _log(f"{error}. Trying again next poll.")
                if args.once:
                    return 1
            if args.once:
                return 0
            time.sleep(config.poll_seconds)
    except HarvestError as error:
        print(f"glineage: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        platform.close()


def check(args):
    """Read one period and print the events the harvester would send, one per line. Nothing is sent."""
    try:
        config = Config.load(args.config)
        platform = platform_for(config)
        start = utc(args.period)
        if period_start(start, config.period_seconds) != start:
            raise ValueError(f"A period starts on a multiple of {config.period_seconds} s, such as "
                             f"{text(period_start(start, config.period_seconds))}")
        end = start + timedelta(seconds=config.period_seconds)
        try:
            documents = events(config, platform, start, end, platform.reads(start, end))
        finally:
            platform.close()
    except (OSError, ValueError, HarvestError, HistoryUnavailable) as error:
        print(f"glineage: {error}", file=sys.stderr)
        return 1
    for document in documents:
        print(json.dumps(document, ensure_ascii=False, separators=(",", ":")))
    print(f"{len(documents)} events for {text(start)}", file=sys.stderr)
    return 0


def add_parsers(groups, path_type):
    group = groups.add_parser("harvest", help="Run a harvester, which reads a platform's access history")
    actions = group.add_subparsers(dest="action", required=True)
    running = actions.add_parser("run", help="Read each final period, send its events and checkpoint it")
    running.add_argument("--config", type=path_type, required=True, help="The harvester's JSON configuration")
    running.add_argument("--once", action="store_true", help="Poll once, then stop")
    running.set_defaults(run=run)
    checking = actions.add_parser("check", help="Print the events one period would give, without sending them")
    checking.add_argument("--config", type=path_type, required=True, help="The harvester's JSON configuration")
    checking.add_argument("--period", required=True, help="The period's RFC 3339 start")
    checking.set_defaults(offline=check)
