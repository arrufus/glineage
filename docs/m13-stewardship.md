# M13 stewardship in the browser · Propose, activate and register from what GLineage shows

From M13, stewards and operators can make registry writes in the browser, from the page that shows the evidence. A steward drafts an agreement from a report's undeclared flow, and the provider's party activates it from the same agreement page. Stewards also revise, amend, suspend and terminate agreements, supersede contract versions and override classifications. Operators accept discovery's suggestions. Every write is checked before it is sent, and offers its command files, so CI can send the same commands from version control. The registry checks each command's grants and parties, as it does for the CLI.

The [M13 plan](m13-stewardship-browser-plan.md) records the design and its decisions. The [M10 guide](m10-browser-interface.md) covers sign-in and the screens that read.

## Run the end-to-end check

The check needs what [the M10 check](m10-browser-interface.md#run-the-end-to-end-check) needs: Docker, Node 26.14.0 and the interface built. Start the disposable PostgreSQL service from [development setup](../README.md#development-setup).

```sh
npm --prefix ui ci
npm --prefix ui run build
(cd ui && npx playwright install chromium)
export GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage
uv run --locked --extra server python tools/check_m13.py
```

Add `--pause` to wait for **Enter** before each scene when you show the check to someone. `GLINEAGE_TEST_IMAGE` runs it against an image, as for the M10 check. The check starts the same services as `check_m10`, and the stewards' writes run on a service of their own. Each run uses disposable schemas and short-lived local credentials, and removes them on exit. CI runs the check against the installed package, and against the quickstart image. Four scenes follow.

1. **AC-32.** The consumer's steward opens an undeclared flow from an issued report and drafts an agreement. They leave out a drafted term, which needs a new revision ID, write the purpose, check and send. The agreement page says that only the provider's party can activate it. The check route and the registry both refuse the consumer's activation with `agreement_party_forbidden`. The provider's steward finds the proposal on the awaiting screen and activates it from when the flow began. The next report finds the flow governed.
2. **The other writes.** The provider's steward proposes a revision, amends the active one with it, and terminates it in ten days, which the awaiting screen then lists as lapsing. They supersede a contract version. A classifier overrides a dataset's classification and clears the override. A registrar accepts a discovered endpoint group, whose ZIP holds its four command files, and a scope that admits a refused job. Readers and producers see no write action.
3. **The files replay.** The CLI sends every file the browser offered again, as the principal who sent it, and each returns the receipt the browser got.
4. **The contract.** Every API exchange the pages made matches OpenAPI.

Every browser test moves by keyboard alone, runs axe's WCAG 2.2 AA rules on each new screen and state, and fails on a breach of the Content Security Policy. Each downloaded file equals the document sent, byte for byte.

## How a write works

Every write follows the same four steps:

1. **A form**, filled in from what the page shows: a draft, a revision, a contract version, a classification or a suggestion.
2. **Check.** The service runs the form's commands through the registry's own checks, in one transaction that it then rolls back. It shows each command document, its outcome and its effect. A refusal shows the registry's code. Nothing is recorded.
3. **Send.** It appears only after a check that accepted every command, and only while the form is unchanged since the check. It sends the documents the check returned, unchanged and in order, and stops at the first refusal.
4. **The receipt.** The page shows each receipt, and reads again at the receipt's checkpoint. While projection catches up, it shows a pending state.

**What an effect shows.** Each effect is read at one checkpoint:

- An agreement command shows the revision it concerns and the revisions it would close. It also shows the edges from the provider to the consumer whose dataset a selector matches, each with its current findings.
- A supersession shows the revisions in force or awaiting activation that pin the version. Reports then show them with `version_lag`.
- An override shows the dataset's override now and after, and the classification of each edge that carries the dataset.
- An endpoint group shows the unregistered endpoints it maps or relinks, and a scope shows the refused jobs it admits.

An edge's current findings come from the newest issued report that holds it, or from the report the write started from. They are the findings before the write. The registry's rules say what changes: an activated agreement governs the edges it matches, from its effective time. Effects need `graph:read`, and a scope's admitted jobs also need `diagnostics:read`. A person who lacks them sees the outcomes without the effects.

**Command IDs.** The service gives each command the ID the CLI would give the same kind, data and basis. A second press of Send, a reload and a send, or the same write from the CLI's flags, returns the first command's receipt.

## Who sees which action

An action appears only when the person's grants and parties allow it. A person who has the grant but not the party sees which party can act, such as "Only crm-team, the provider's party, can activate this revision." Readers and producers see no write action. The API checks every check and every send, so hiding an action is for clarity, not control.

| Where | Write | Shown to |
| --- | --- | --- |
| An issued report's row with an undeclared flow | **Draft an agreement**, from the M12 draft | `agreement:write`, and either endpoint's party |
| An agreement | **Propose a revision**, filled in from the active revision, or the newest proposal | `agreement:write`, and either endpoint's party |
| A proposed revision | **Activate**, or **Amend** when a revision is already active | `agreement:write`, and the provider's party |
| An active revision | **Suspend** or **Terminate**, with an effective time | `agreement:write`, and the provider's party |
| A contract's adoption view | **Supersede a version**, with an effective time | `contract:write`, and the provider's party |
| A dataset's classification | **Override** with a label, or **clear** the override, with a reason | `classification:write` |
| Discovery | **Accept** an endpoint group or a scope suggestion | `registry:write` |

The header shows the parties a person acts for, beside their name. A person's parties are the union of their subject's and their groups', as the [M10 guide](m10-browser-interface.md#the-auth-file) describes. Give a team's stewards a group with the team's party:

```json
"groups": {
  "crm-stewards": {"permissions": ["agreement:write", "contract:write", "graph:read"], "partyIds": ["crm-team"]},
  "billing-stewards": {"permissions": ["agreement:write", "graph:read"], "partyIds": ["billing-team"]}
}
```

A steward needs `graph:read` to see the pages they write from. Each activation records the subject that sent it.

## Agreements

**Draft from a report.** An issued report's edge page offers **Draft an agreement** for an undeclared flow. It shows the draft and each term's basis, as `glineage discover agreements` does. The steward writes the purpose, which a draft never has. They may leave out a drafted cadence, volume range, attribute list or contract, or change the cadence. A changed term needs a new revision ID, because a draft's revision ID names the drafted terms. The proposal cites the draft as its origin, and the registry keeps its own copy of the draft. So the agreement page says which terms the proposal left out, changed or added.

**Revise, activate and amend.** An agreement page offers a new revision to either endpoint's party, filled in from the active revision. The provider's party activates a proposed revision. When a revision is already active, the page offers **Amend** instead, naming the revision it replaces. The effective time defaults to the time of receipt. It may be in the past, to record an agreement that already existed.

**Suspend or terminate.** An active revision can be suspended or terminated, now or at a later time. Nothing resumes a suspended revision. A new revision takes its place.

## What awaits your parties

The **Awaiting** screen appears for people who act for a party. It reads the registry at a checkpoint, for the person's parties, and lists three things:

- **To activate.** Proposed revisions whose provider belongs to one of the parties, oldest first, each with who proposed it, when and for whom.
- **Awaiting the provider.** Revisions the parties proposed whose provider belongs to another party, oldest first.
- **Lapsing.** Active revisions whose validity ends, or whose suspension or termination takes effect, within 30 days, soonest first.

Each revision links to its agreement, where its actions are. The screen assigns nothing, sends no reminders and keeps no state of its own. The CLI prints the same lists, for any parties:

```sh
glineage agreement awaiting --party crm-team --party billing-team --lapsing-within 14
```

## Contracts and classification

**Supersede a version.** A contract's adoption view offers **Supersede a version** to the provider's party. It defaults to the oldest version still in force. Agreements that pin a superseded version then show `version_lag` in reports, and nothing else changes.

**Override a classification.** A dataset's classification page offers an override to anyone with `classification:write`. The label comes from the classification list when one is set. A reason is required, and the registry records it. An override applies to the dataset under every provider, ahead of what contracts say. Once an override is recorded, the same form can clear it.

## Discovery

The **Discovery** screen, for `registry:write`, shows what `glineage discover endpoints` and `glineage discover scopes` list:

- **Endpoint groups** need `graph:read`. Accepting a suggested group registers its endpoint, under the party you name, with a mapping for its names and an alias for each member. You may change the suggested endpoint's ID and type, or map the group to an endpoint that is already registered. A flagged group needs its environment chosen. An `aliases_only` group takes no options.
- **Scope suggestions** need `diagnostics:read`, and are read for the source you name. Accepting one registers the source again, with the scope added. Runs already refused stay refused.

**Split** divides groups at the next name segments, as the CLI's `--split` does. A check takes at most 50 commands, so a group that needs more, such as a suggested group of more than 48 members, can't be accepted in the browser. Split it, or accept it with `glineage discover accept`. The commands carry the checkpoint the suggestions were read at, as the CLI's do, so the CLI would give them the same IDs.

## Command files and CI

The check and the receipt both offer each command as a file, named as the CLI's `--save` names its files: the UTC time to the microsecond, its place in the write, and its command ID. A write of several commands also offers a ZIP of them, in order. Each file comes with the CLI commands that send it. So a team that sends registrations only from CI can prepare files in the browser, review them in a pull request, and let CI send them.

`glineage registry send` sends command files of any kind, or every `.json` file in a folder, in name order:

```sh
glineage registry send registry/ --check
glineage registry send registry/
```

- **Sending.** The CLI reads every file before it sends any. It stops at the first refusal, says how many files it sent, and prints each receipt. A file sent before returns its original receipt. A contract registration needs its document, so it still goes through `glineage contract register FILE --document`.
- **Checking.** `--check` sends the files to the check route instead, as one sequence, and records nothing. It takes at most 50 files, and exits 1 unless each would be accepted or was already recorded. A CI job can run it on a pull request's files without changing the registry.

**The check route.** `POST /api/v1/registry/checks` takes `{"commands": [...], "reportId": ...}`, with up to 50 commands. Each is a command document, or a kind, its data and an optional basis, which the route builds with the CLI's ID. `reportId` names the report whose findings the effects show. The route needs a registry write grant, and each command needs the grant sending it would. A refusal, including a missing grant or party, is an outcome in a `200` response.

## Upgrade

M13 adds no migration, rebuilds nothing and keeps rule version `phase2-draft-2`. Reports issued before the upgrade don't change. Agreement reads, drafts and the contract adoption view gain the endpoints' parties.

The quickstart's `steward` gains `graph:read`, so it can act in the browser, and a new `billing-steward` acts for the consumer's party, `quickstart-billing`. The quickstart keeps the credentials it made when it first started. To get the new roles, remove the sample's data, as [Part 1 of the getting-started guide](getting-started.md#stop-restart-or-remove-the-sample) describes, and start it again.

## Timings

`tools/long_ledger.py --hours 672 --discovery 2000 --checks 5 --skip-catch-up` builds the pilot profile's 28 days and times five checks of each kind of write, and five awaiting reads. It holds each check to the profile's report budget of 2,000 ms at p95, and exits 1 if one misses it. On 21 December 2026, on 360,375 ledger entries, the checks took:

| Check | Commands | Edges shown | p95 |
| --- | ---: | ---: | ---: |
| A proposal for the busiest edge's dataset | 1 | 1 | 21 ms |
| A proposal for every dataset in its namespace, with `*` | 1 | 60 | 1,477 ms |
| A proposal and its activation or amendment | 2 | 1 | 22 ms |
| A classification override | 1 | 1 | 105 ms |
| A contract version's supersession | 1 | 0 | 7 ms |
| An endpoint group from discovery | 27 | 1 | 648 ms |
| A scope suggestion | 1 | 0 | 7 ms |

The awaiting read took 2 ms.

A selector that names a dataset is looked up edge by edge, through the observations' index on edges. A selector that ends in `*` can match any dataset in its namespace, so its check reads that namespace's observations, and it is the slowest check. An endpoint group's mapping and aliases share one read of their edges and their findings.

## What later milestones add

- **Writes that carry a document.** Contract registration and agreement import stay in the CLI, because their documents come from repositories, where CI keeps them.
- **A blank proposal form.** Proposals start from a draft or an existing revision. A proposal for a flow that hasn't been observed yet is written as a command file.
- **Approvals.** The awaiting screen only reads the registry. Assignment, reminders and notifications aren't planned.
- **M17** validates the browser writes with stewards, in the task sessions the Phase 3 plan sets out.
