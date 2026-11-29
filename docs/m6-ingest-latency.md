# M6 · Why pilot ingest misses its latency budget

Investigated 26 to 28 November 2026 at commit `f10614f`, on an Apple silicon laptop with OrbStack. The investigation changed no service code. It explains the result of [part 2 of the pilot runbook](m6-pilot-readiness.md#part-2--rehearse-the-pilot-workload), where every finished run of the pilot profile missed its ingest budget of 1,000 ms at the 95th percentile. File references are relative to the repository root.

## Summary

The service runs as one Python process, and the pilot's report readers use nearly all of that process's one core. Ingest commits one event at a time under the ledger head lock. The thread holding that lock therefore sets the pace for every writer, but it gets only a share of the core. PostgreSQL is not the bottleneck. Each event's statements under the lock take about 0.4 ms of database time, while each event's lock time in the rehearsal was 40 ms.

The rehearsal also understated the problem. It used the quickstart's pool of 10 connections, which limits how many reports run at once. At the pilot's pool of 20 connections, ingest p95 rose to between 6.0 and 6.6 s. Part 2 now measures with 20.

With four Uvicorn worker processes, the full pilot workload met every budget, and part 5 of the runbook now deploys the pilot with four. Runs 8 to 10 repeated part 2 with every pilot setting and four workers. Their ingest p95 ranged from 195 ms to 763 ms, so the margin under the 1,000 ms budget varies widely. More workers do not make transit projection faster. Confirming the transit handoffs still took 45 s from the first send. Before choosing a fix, confirm the report load with the pilot owner. The measured readers each request a full report every 50 ms.

## How the workload meets the service

**Ingest is serialized.** [`Store.ingest`](../src/glineage/storage.py#L453) runs `SELECT position FROM ledger_head WHERE singleton FOR UPDATE` and holds that row lock until the transaction commits. Under the lock, the transaction runs about 17 statements, each a round trip, and then commits. They cover admission, the duplicate check, the append, and the run and dataset indexes. Only one event holds the lock at a time, so throughput is one event per lock hold, and each writer waits for the events queued ahead of it.

**The service is one process.** The [Dockerfile](../Dockerfile#L20) and the quickstart's `serve` command start Uvicorn without `--workers`. The event loop, the threadpool that runs request handlers and the projector thread share one interpreter. Its global interpreter lock (GIL) lets only one thread run Python at a time, so the process has at most one core for Python work.

**A report preview is large.** The preview handler computes the report in the threadpool ([api.py:346](../src/glineage/api.py#L346)). FastAPI then converts the returned dictionary with `jsonable_encoder` and renders it as JSON, both on the event loop. Each report row lists every observation in its window, and reports have no paging.

**The measurement keeps four previews in flight.** In [`tools/measure_m5.py`](../tools/measure_m5.py#L185), 16 writers send two events per run, 4,800 events for the pilot's 2,400 runs. Meanwhile, 4 readers each request a preview, wait 50 ms and request again, until the writers finish.

## Findings

### PostgreSQL spends little of the lock time

Every variant ran with `pg_stat_statements` enabled. In run F1, at full scale, the statements an event runs while it holds the lock took about 0.4 ms in total. The largest were the mapping rule lookups, about four per event and 0.065 ms together, and the `accepted_event` insert at 0.042 ms. The lock statement itself averaged 67 ms, almost all of it spent waiting for the lock.

The table below measures lock time per event as the elapsed ingest time divided by the events accepted. It ranged from 5.7 ms to 136 ms. In every single-process run, writers were waiting for the lock in at least 96% of the lock samples. The lock was almost never free, so this figure is close to how long each event held it. The gap between that and 0.4 ms is time in the service: the lock holder's Python work between statements, and its waits for the GIL.

### The service process is CPU-bound

In every single-process run, `docker stats` showed the service container at a mean of 81 to 114% CPU, about one core. PostgreSQL averaged 13 to 43%. Neither the database nor the host was saturated.

### A pilot-scale preview costs about 250 ms of CPU

A probe in the service container timed a preview on an idle stack after a full-scale run, and took the median of five. The report had 60 rows and 2,400 observations, and its JSON was 4.1 MB.

| Step | Where it runs | Median |
| --- | --- | ---: |
| Compute the report | Threadpool | 126 ms |
| Convert it with `jsonable_encoder` | Event loop | 108 ms |
| Render the JSON | Event loop | 15 ms |

On an empty ledger the same preview took 9 ms and returned 775 bytes. The cost grows with the observations in the report window, so it rises through a run as the ledger fills. Each reader waits only 50 ms between previews. At full scale, four readers would need more than three cores to keep that pace, since each spends about 250 ms of CPU per 300 ms cycle. The process has one core.

### Report readers drive the slowdown

Runs V1 to V6 used 600 runs, a quarter of the pilot. F1 to F3 used the full 2,400. Each changed only the columns shown from the pilot profile and the service settings, and sent 24 transit handoffs rather than 240. Runs 6 and 7 are part 2 rehearsals with every pilot setting. Run 6 used the quickstart's pool of 10 connections, and run 7 used the pilot's 20. Runs 8 to 10 repeated run 7 with four Uvicorn workers.

| Run | Runs | Writers | Readers | Pool | Processes | Ingest p50 | Ingest p95 | Events/s | Lock time per event | Report p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| V1 | 600 | 16 | 4 | 10 | 1 | 190 ms | 449 ms | 66 | 15 ms | 210 ms |
| V2 | 600 | 16 | 1 | 10 | 1 | 90 ms | 137 ms | 177 | 5.7 ms | 96 ms |
| V3 | 600 | 8 | 4 | 10 | 1 | 239 ms | 934 ms | 23 | 44 ms | 187 ms |
| V4 | 600 | 16 | 4 | 20 | 1 | 265 ms | 2,152 ms | 23 | 43 ms | 190 ms |
| V5 | 600 | 16 | 4 | 10 each | 4 | 92 ms | 325 ms | 118 | 8.5 ms | 85 ms |
| V6 | 600 | 16 | 4 | 10 | 1 | 192 ms | 439 ms | 67 | 15 ms | 222 ms |
| Run 6 | 2,400 | 16 | 4 | 10 | 1 | 586 ms | 1,198 ms | 25 | 40 ms | 800 ms |
| Run 7 | 2,400 | 16 | 4 | 20 | 1 | 846 ms | 6,007 ms | 8 | 123 ms | 722 ms |
| Run 8 | 2,400 | 16 | 4 | 20 each | 4 | 185 ms | 574 ms | 50 | 20 ms | 540 ms |
| Run 9 | 2,400 | 16 | 4 | 20 each | 4 | 257 ms | 763 ms | 48 | 21 ms | 306 ms |
| Run 10 | 2,400 | 16 | 4 | 20 each | 4 | 60 ms | 195 ms | 149 | 6.7 ms | 472 ms |
| F1 | 2,400 | 16 | 1 | 10 | 1 | 113 ms | 258 ms | 121 | 8.3 ms | 253 ms |
| F2 | 2,400 | 16 | 4 | 20 | 1 | 945 ms | 6,610 ms | 7 | 136 ms | 748 ms |
| F3 | 2,400 | 16 | 4 | 10 each | 4 | 125 ms | 558 ms | 51 | 20 ms | 573 ms |

V6 also shortened the GIL switch interval, as described below.

Cutting the readers from 4 to 1 cut lock time per event from 15 ms to 5.7 ms at 600 runs. At full scale it cut lock time per event from 40 ms to 8.3 ms, and ingest p95 from 1,198 ms to 258 ms. Halving the writers did not help. V3, with 8 writers, had a longer lock time per event than V1. With fewer writers holding connections, more reports ran at once, as the next finding explains.

Full scale is slower than 600 runs because each preview grows with the ledger, so the same four readers take more of the core.

### A larger pool lets reports take more of the core

A writer takes a pool connection before it waits for the ledger lock, and keeps it while it waits. With 10 connections and 16 writers, waiting writers hold most of the connections. Readers then wait for a connection, so fewer previews run at once. With 20 connections, every writer and every reader has one, so all four previews compete with the lock holder for the GIL. At 600 runs, the larger pool nearly tripled lock time per event and raised ingest p95 from 449 ms to 2,152 ms. At full scale, ingest p95 reached 6,610 ms in F2 and 6,007 ms in run 7, at 7 to 8 events/s.

The pilot runs with `GLINEAGE_DB_POOL_SIZE=20`, as part 5 sets it, so rehearsing at 10 connections understated the pilot's ingest latency. The pool is not the cause. It changes how the one core is shared.

### The GIL switch interval is not the mechanism

V6 set Python's switch interval to 0.5 ms instead of its default of 5 ms. A thread returning from a database call then waits less for the GIL. The results matched V1 within noise. The lock holder is not losing time to GIL handovers. It gets a fair share of a core that the readers keep busy.

### More processes remove the starvation

V5 and F3 ran Uvicorn with `--workers 4`, and each process had its own pool of 10 connections. Runs 8 to 10 instead set `WEB_CONCURRENCY=4` in the service's environment, and kept the image and its start command unchanged. Each of their processes had a pool of 20 connections. Uvicorn reads that variable when it starts without `--workers`, and every run's log shows four server processes starting.

At full scale, every budget was met:

- Ingest p95 was 558 ms in F3, and 574 ms, 763 ms and 195 ms in runs 8 to 10.
- Report p95 was 573 ms in F3, and 540 ms, 306 ms and 472 ms in runs 8 to 10.
- Projection caught up in 0.01 s in all four.

The service container's CPU averaged 121 to 187%, peaking at 277%, so the work spread beyond one core. In runs 8 to 10, the database never had more than 26 connections open, because each pool opens connections only as it needs them.

Runs 8 to 10 had the same settings, yet their ingest p95 varied almost fourfold.

- **Runs 8 and 9.** Throughput and lock time per event hardly differed: 50 and 48 events/s, and 20 and 21 ms. So run 9's writes were not slower on average, but their latency was more spread out, which lifted its 95th percentile.
- **Run 10** was three times faster than either, at 149 events/s and 6.7 ms of lock time per event. That is close to the single-reader runs. Yet its readers completed about as many previews per second, 18 against 14 and 21. The service also used less CPU, a mean of 121%.

One explanation, not tested, is where connections land. Each writer and reader in the measurement keeps one HTTP connection for the whole run, and each connection goes to whichever worker accepts it. Where the four readers land would then decide how many writers share a core with them. Load from other containers on the laptop could also have differed between runs.

Several processes are safe for the parts of the service that assume one:

- Migrations take a PostgreSQL advisory lock ([db.py:23](../src/glineage/db.py#L23)).
- Each process runs a projector. Each batch locks the projection checkpoint with `FOR UPDATE SKIP LOCKED` ([projection.py:358](../src/glineage/projection.py#L358)), so only one projector works at a time.

All five stacks started cleanly on a fresh database, and the service logs of runs 8 to 10 have no errors.

### Transit projection is not faster with more processes

Run 8 also sent the pilot's 240 transit handoffs. Its transit catch-up was 23 s, against 42 s in run 7, but the work itself was no faster. The catch-up clock starts only after the last handoff is sent ([measure_m5.py:256](../tools/measure_m5.py#L256)). Sending the 480 transit events took 22 s in run 8 and 3 s in run 7. Both runs took 45 s from the first send to the last confirmation. Run 9 was much the same: 23 s to send, 24 s to catch up and 47 s in all. Run 10 took 24 s to send, 25 s to catch up and 49 s in all. Only one projector works at a time. With four processes, more of its work happened while the events were still being sent, before the clock started.

## What this means for the pilot

- At the pilot's settings, this build misses the ingest budget on this laptop by six times. Those settings are one process and 20 connections. [Part 2](m6-pilot-readiness.md#part-2--rehearse-the-pilot-workload) now measures at 20 connections. Its run 7, on 27 November, had an ingest p95 of 6,007 ms. Report p95 was 722 ms, projection caught up in 0.02 s and transit in 42 s.
- With four Uvicorn workers, the same rehearsal met every budget in runs 8 to 10. [Part 5](m6-pilot-readiness.md#part-5--deploy-the-service) now deploys with four, and part 3 rehearses that deployment. Ingest p95 used between 20% and 76% of its budget. Transit catch-up used 38 to 42% of its budget, but the projection work still took 45 to 49 s from the first send.
- More cores do not help a single process. A faster core helps only in proportion to its speed.
- With one report reader, every budget held. Whether the pilot's report load matches the measured one is a question for the pilot owner.

## Options

I recommend these in this order.

1. **Confirm the report load with the pilot owner.** Part 1 proposes 4 report readers, but not how often they read. The measurement treats each one as a client that requests a full report every 50 ms. People opening reports, or a dashboard that refreshes every minute, put far less load on the service. If the agreed load is lighter, add a reader interval to the profile so that part 2 measures it. That needs a change to `tools/measure_m5.py`. This still matters with four workers: in run 9, the measured readers left ingest p95 at 763 ms, against a budget of 1,000 ms.
2. **Run several Uvicorn workers.** Part 5 now does this. The image and its start command stay as they are, because Uvicorn 0.38 reads the worker count from `WEB_CONCURRENCY`. Part 5 sets `WEB_CONCURRENCY=4` on both routes, and part 3 rehearses it. Runs 8 to 10 set the same variable through Compose and met every budget. Part 5's on-this-machine route started four workers with it, answered operator calls, and became ready again after a restart.
   - Each worker opens its own pool, so the service can use up to the number of workers times `GLINEAGE_DB_POOL_SIZE` connections. That is 80 at the pilot's 20, though runs 8 to 10 never opened more than 26. PostgreSQL's default `max_connections` is 100, so check the pilot database's limit.
   - Transit projection does not get faster. A heavier transit load than proposed would take longer to confirm, however many workers run.
   - A bad setting no longer stops the container. Each worker logs its one-line error, and Uvicorn starts it again, so the container keeps running without answering requests. Part 5 explains how to recognise this.
3. **Make previews cheaper.** These changes increase in scope.
   - Skip `jsonable_encoder` by returning a response built directly from JSON-ready data. In the probe, `jsonable_encoder` took 108 ms of the 123 ms spent on the event loop.
   - Build the JSON body in the threadpool, so that encoding a large report no longer blocks the event loop and delays every other response.
   - Summarize or page the observations in report rows. This changes the API contract and the report format, so it is a product decision.
4. **Shorten the locked section.** Fewer round trips under the lock, for example by combining the inserts, would cut the work each event does while holding it. Readers would still take the core, so this helps less than options 2 and 3.

Option 2 is now in the runbook. Do 1 before the pilot starts. Do 3 if the agreed report load is close to what part 2 measures.

## Not established

- **Why four-worker results vary.** Three runs with the same settings gave an ingest p95 of 574 ms, 763 ms and 195 ms. Recording which worker each connection reaches would show whether connection placement explains the spread. If it does, the spread comes from how the measurement connects rather than from the service.
- **Where transit projection's time goes.** In runs 6 to 10, the time from the first transit send to the last confirmation was 45 to 51 s, with one process or four. This investigation did not look at why.
- **Projection on a long ledger.** Part 2 records that projection missed its budget when the local reference ran on a stack that had already carried the pilot workload. That was not tested here, and it may be the same CPU starvation.
- **The event loop's share of ingest latency.** Encoding a preview blocks the event loop for about 123 ms. That delays every response waiting to be sent, including ingest receipts. This was not measured separately from lock time.
- **Other hardware.** Every run used the same laptop. A server's single-core speed would change the figures but not the pattern.

## How to reproduce

Each variant ran on a fresh quickstart stack, started with `docker compose up --build --detach --wait` rather than `./quickstart`, so the stack had no demo data. The profile was a copy of `conformance/reference-workload.json` in which only the pilot profile's `writers`, `reportReaders`, `runs` and `transitHandoffs` changed. `GLINEAGE_QUICKSTART_DB_POOL_SIZE` set the pool. A Compose override file enabled `pg_stat_statements`:

```yaml
services:
  postgres:
    command: ["postgres", "-c", "shared_preload_libraries=pg_stat_statements", "-c", "pg_stat_statements.track=all"]
```

For several processes, the override also replaced the service's command. The replacement writes the quickstart credentials, then starts Uvicorn with four workers:

```yaml
  glineage:
    command: ["sh", "-c", "python -c 'import os; from pathlib import Path; from glineage.quickstart import _private_file, _credentials; _private_file(Path(os.environ[\"GLINEAGE_AUTH_FILE\"]), _credentials)' && exec python -m uvicorn glineage.api:from_env --factory --host 0.0.0.0 --port 8000 --no-access-log --workers 4"]
```

After the stack started, `CREATE EXTENSION pg_stat_statements` ran in the database. The measurement then ran as in part 2, with `--profile` naming the copy and `--profile-name pilot`. `docker stats` sampled both containers' CPU throughout. Before the stack was removed, the top statements by total time were read from `pg_stat_statements`. The preview timings came from a script run in the service container on an idle stack. It calls `glineage.reconciliation.preview`, FastAPI's `jsonable_encoder` and Starlette's `JSONResponse` directly.

Runs 8 to 10 followed part 2 as written, with one addition: a Compose override that sets `WEB_CONCURRENCY` for the service. `./quickstart` names only `compose.quickstart.yaml`, so step 1 runs the quickstart's two commands with the override added:

```sh
WORKERS_FILE="$(mktemp -d)/workers.yaml"
printf 'services:\n  glineage:\n    environment:\n      WEB_CONCURRENCY: "4"\n' > "$WORKERS_FILE"
export GLINEAGE_QUICKSTART_DB_POOL_SIZE=20
docker compose -f compose.quickstart.yaml -f "$WORKERS_FILE" -p glineage-pilot-rehearsal up --build --detach --wait
docker compose -f compose.quickstart.yaml -f "$WORKERS_FILE" -p glineage-pilot-rehearsal exec -T glineage python -m glineage.quickstart demo
```

Steps 2 and 3 then run as written. Each run passed a different path to `--results`, so `pilot-rehearsal.json` kept run 7. `docker stats` and a count of `pg_stat_activity` rows sampled CPU and database connections throughout each run.
