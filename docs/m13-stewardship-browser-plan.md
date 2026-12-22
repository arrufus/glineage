# M13 · Stewardship in the browser · Plan

**Status** Complete. On 21 December 2026 the product owner made [Phase 3 decision 4](#decisions) and confirmed the fourteen [design choices](#design-choices). All seven steps are done, every check meets the report budget on the 28-day ledger, and CI passed on the merge to main · 22 December 2026

M13 lets stewards and operators make their most frequent registry writes without leaving the browser. A steward drafts an agreement from an undeclared flow in a report, sees the edges it would cover and their current findings, and proposes it. The provider's party sees what awaits it and activates the agreement. Operators accept what discovery suggests. Each write is the registry command the CLI would send, with the same command ID. It is checked before it is sent, and offered as a file for CI. The [Phase 3 plan](../GLineage%20Phase%203%20Plan.md#m13--stewardship-in-the-browser) defines the milestone, and its exit is:

> In the browser, a steward drafts an agreement from an undeclared finding and the provider's party activates it. The next report shows the flow as governed. The command file the browser offers, replayed through the CLI, returns the same receipt.

M13 builds on [M10](m10-browser-interface-plan.md)'s interface and sign-in, and on [M12](m12-discovery-onboarding-plan.md)'s drafts and discovery. Code links point at the lines as they stand at commit `97511fe`.

## Decisions

The product owner made Phase 3 decision 4, which governs M13, on 21 December 2026.

| Decision | Choice | Why |
| --- | --- | --- |
| Registry writes in the browser (Phase 3 decision 4) | Allow them, reversing M10's read-first scope. Each write is the registry command the CLI sends, under the person's own grants. It is offered as a file for CI. | The feedback that GLineage is too light names acting on a report as a gap. To record a missing agreement today, a person leaves the browser and writes two command files. The registry already checks every grant and party on each command, so the browser needs no authority of its own. Offering each write as a file keeps the record that CI files give. |

The Phase 3 plan sets a short task session after M12. It hasn't run, because [decision 10](../GLineage%20Phase%203%20Plan.md#decisions-needed) on task sessions is open. Steps 1 to 3 don't depend on it. If it runs before step 4, its findings shape the screens.

## Where M13 starts

| Input | State at `97511fe` |
| --- | --- |
| Writes in the browser | Issuing a report is the only one ([operations.tsx:143](../ui/src/screens/operations.tsx#L143)). Every other screen reads. M10 kept registry writes in the CLI and API ([M10 decisions](m10-browser-interface-plan.md#decisions)). |
| Sign-in | OpenID Connect with PKCE, or local sign-in for the quickstart. The access token stays in the page's memory. It goes to the API as a bearer token ([client.ts:29](../ui/src/api/client.ts#L29)), so the browser sends no cookie that another site could use. The Content Security Policy allows scripts and connections only from GLineage's origin and its trusted issuers ([api.py:74](../src/glineage/api.py#L74)). No screen renders HTML from data. |
| Grants and parties | `GET /api/v1/session` returns the principal's permissions and party IDs ([api.py:442](../src/glineage/api.py#L442)). Parties are joined across the person's identity provider groups ([auth.py:116](../src/glineage/auth.py#L116)). The interface shows the person's name, not their parties. The registry checks the party on every agreement and contract command ([agreements.py:231](../src/glineage/agreements.py#L231)). Either endpoint's party may propose. Only the provider's party activates, amends, suspends, terminates or supersedes. No read says which party an endpoint belongs to. |
| The registry API | One route takes every command, checks the grant for its kind and appends it ([api.py:292](../src/glineage/api.py#L292)). Nothing checks a command without appending it. |
| Command IDs and files | The CLI derives each command ID from the command's kind, data and basis ([cli_onboarding.py:21](../src/glineage/cli_onboarding.py#L21)). `--save` names each file by time, position and command ID ([cli_onboarding.py:35](../src/glineage/cli_onboarding.py#L35)). Every kind has its own file form, such as `glineage agreement activate FILE` ([cli.py:274](../src/glineage/cli.py#L274)). Nothing sends a folder of files of mixed kinds. |
| Drafts and discovery | M12's reads return each undeclared flow's draft, and the commands for each endpoint group and scope suggestion. Only the CLI sends them. A draft's revision ID comes from its terms ([drafts.py:176](../src/glineage/drafts.py#L176)). The registry keeps its own draft beside the terms a proposal sends ([drafts.py:239](../src/glineage/drafts.py#L239)). |
| Agreement lifecycle | Activation is refused once a revision is active. Later revisions are amendments that name their predecessor ([agreements.py:415](../src/glineage/agreements.py#L415)). Nothing resumes a suspended revision. Superseding a contract version gives the agreements that pin it a `version_lag` finding ([reconciliation.py:251](../src/glineage/reconciliation.py#L251)). |
| What awaits a party | The agreement list filters by provider, consumer, status and time ([query.py:280](../src/glineage/query.py#L280)). It shows each agreement's deciding revision, so a proposed revision of an active agreement doesn't appear. Report rows list the proposals that await each undeclared flow. |
| Interface tests | Playwright journeys by keyboard, and axe with the WCAG 2.2 AA tags on each screen ([fixtures.ts:84](../ui/e2e/fixtures.ts#L84)). Every API exchange is checked against OpenAPI ([fixtures.ts:42](../ui/e2e/fixtures.ts#L42)). |
| The quickstart | Its one steward holds the provider's party, `quickstart-crm` ([quickstart.py:48](../src/glineage/quickstart.py#L48)). No local principal acts for the consumer. |

## Scope

**In M13**

- A check route that runs registry commands through the registry's checks without appending them, and shows the effect of each
- Agreement reads that name each endpoint's party, and a read of what awaits a set of parties
- Writes in the browser:
    - propose an agreement from a report's draft, or propose a new revision of an agreement
    - activate, amend, suspend and terminate an agreement
    - supersede a contract version
    - override a dataset's classification, or clear the override
    - accept discovery's endpoint groups and scope suggestions
- For every write, its command files and the CLI command that sends them, offered at the check and on the receipt
- `glineage registry send`, which sends command files of any kind, and checks them with `--check`
- An awaiting screen for people who hold a party, and the person's parties in the interface's header
- A consumer's steward in the quickstart's local sign-in
- OpenAPI, CLI and interface tests, an end-to-end check, `tools/check_m13.py`, and a guide

**Not in M13**

- **Writes that carry a document.** Contract registration and agreement import send a document from the provider's repository, where CI already keeps it. They stay in the CLI ([design choice 12](#design-choices)).
- **A blank proposal form.** Proposals start from a draft or an existing revision ([design choice 7](#design-choices)). A proposal for a flow that hasn't been observed yet is written as a command file.
- **Other operator writes.** These stay in the CLI, because operators make them rarely and usually from files:
    - registering endpoints, mappings and sources outside discovery
    - monitoring scopes and the classification scale
    - corrections, retention and rebuilds
- **Approvals.** No assignment, reminders, comments or notifications. The awaiting screen only reads registry state.
- **What a report would find after a write.** The check shows the edges a write concerns and their current findings ([design choice 4](#design-choices)).
- **Resuming a suspended agreement.** The registry has no such command, and M13 adds none.
- **Server sessions.** Tokens stay in the page's memory, as M10 decided.

## How it works

### Checking a write

`POST /api/v1/registry/checks` takes up to 50 commands. Each command has a kind, its data and, for a discovery suggestion, its basis. The route needs the same grants that sending the commands would.

- **Checks.** The service runs the commands in order, through the same code that sends them, inside one database transaction. Then it rolls the transaction back ([design choice 1](#design-choices)).
    - Each command is checked as if the ones before it had been accepted. So a group's mapping can name the endpoint the group registers first ([design choice 2](#design-choices)).
    - A check appends nothing and reserves nothing. Sending runs the checks again.
- **What it returns.** For each command:
    - the command document, with the command ID the CLI would give it ([design choice 3](#design-choices))
    - its outcome: `accepted`; `already_recorded`, with the original receipt; or `refused`, with the status, code and message that sending would return
    - its effect

  A refusal ends the check, and later commands are marked `not_checked`, just as the CLI stops at its first refusal.
- **Effects.** Each effect is read at one checkpoint, which the response names. What it shows depends on the command:
    - **An agreement command:** the edges from the provider to the consumer whose dataset a selector matches, after aliases, each with its current findings. It also shows the revisions the command would replace or close. An overlap the registry would refuse names the agreement it overlaps.
    - **A contract supersession:** the active and proposed revisions that pin the version. Reports would then show these with `version_lag`.
    - **A classification override:** the dataset's classification now and after, and the edges that carry the dataset, with their current findings.
    - **A discovery suggestion:** the unregistered endpoints it resolves and the edges that involve them. For a scope, it shows the refused jobs it admits.
- **Current findings.** An edge's current findings come from the newest issued report that holds it, named with its ID and report end. A write started from a report uses that report ([design choice 5](#design-choices)). An edge that is in no issued report says so.
- **Locking.** The registry checks run under the ledger lock, as sending does, so a check sees the state a send would see. The effects are read from the projection after the lock is released.

### Command IDs

The CLI's command ID function moves into a module that the service and the CLI share. The check route gives each command the ID the CLI would give the same kind, data and basis. So a write in the browser and the CLI's flag form of the same write share an ID. Whichever is sent second returns the receipt of the first. The same happens when someone presses Send twice, or reloads the page and sends again.

### Writes in the browser

Every write follows one pattern:

1. **A form**, filled in from what the page shows: a draft, a revision, a contract version, a classification or a suggestion.
2. **Check**, which shows the command document, its effect and any refusal, with the registry's code.
3. **Send**, offered only after an accepted check. It sends the documents the check returned, unchanged.
4. **The receipt**, with the command files and the CLI command that sends them. Later reads ask for the receipt's checkpoint. They show a pending state until projection reaches it, as issuing a report does.

| Where | Write | Shown to |
| --- | --- | --- |
| A report row or edge with an undeclared flow | **Draft an agreement.** The page shows the M12 draft, with each term's basis. The steward writes the purpose. The page sends `propose_agreement`, with the draft as its origin. | `agreement:write`, and either endpoint's party |
| An agreement | **Propose a revision**, filled in from the deciding revision | `agreement:write`, and either endpoint's party |
| A proposed revision | **Activate**, or **Amend** when a revision is already active. Amend names the revision it replaces. The effective time defaults to the time of receipt. | `agreement:write`, and the provider's party |
| An active revision | **Suspend** or **Terminate**, with an effective time | `agreement:write`, and the provider's party |
| A contract version | **Supersede**, with an effective time | `contract:write`, and the provider's party |
| A dataset's classification | **Override**, with a label from the scale and a reason, or **Clear** the override | `classification:write` |
| Discovery, a new operator screen | **Accept** an endpoint group, with its endpoint ID, type and party, or with an existing endpoint. **Accept** a scope suggestion. | `registry:write`. The scope suggestions also need `diagnostics:read` to be read. |

- **Drafted terms.** A steward may leave out a drafted term or change its value ([design choice 6](#design-choices)).
    - The agreement ID and revision ID default to the draft's. Once a term changes, the steward must give a revision ID, because the draft's revision ID names the drafted terms.
    - The registry keeps its own draft beside the terms sent, so the agreement page shows what changed.
- **What isn't shown.** An action appears only when the session's grants and parties allow it ([design choice 8](#design-choices)).
    - A person with `agreement:write` but not the provider's party sees which party can act instead, such as "Only crm-team, the provider's party, can activate this revision."
    - Readers and producers see no write action.
    - The API checks every check and every send, so hiding an action is for clarity, not control.
- **Parties.** Agreement reads gain `providerPartyId` and `consumerPartyId`, each endpoint's party at the read's checkpoint. So the page knows whose action each one is. The header shows the person's parties beside their name.

### Command files and the CLI

- **Files.** The check and the receipt both offer each command as a file, named as `--save` names it. When a write has more than one command, they also offer a ZIP of all of them ([design choice 9](#design-choices)). Each file is the document the check returned. So a team that sends registrations only from CI can download the files without sending them, review them, and let CI send them.
- **The CLI command.** Each file comes with the command that sends it: the kind's file form, such as `glineage agreement activate FILE`, and `glineage registry send FILE`.
- **`glineage registry send`.** It takes files of any kind, or a folder whose files it sends in name order ([design choice 10](#design-choices)).
    - It stops at the first refusal and prints each receipt.
    - `--check` sends the files to the check route instead, so CI can check a pull request's files without changing the registry.

### What awaits each party

`GET /api/v1/awaiting` reads registry state at a checkpoint, under `graph:read`, for the party IDs it is given. The browser gives the session's. It returns three lists ([design choice 11](#design-choices)):

- **To activate.** Proposed revisions whose provider belongs to one of the parties, oldest first. Each shows who proposed it, when, and its origin.
- **Awaiting the provider.** Revisions the parties proposed whose provider belongs to another party, oldest first.
- **Lapsing.** Active revisions whose validity ends, or whose suspension or termination takes effect, within a window, soonest first. The window defaults to 30 days, and `lapsingWithin` sets it from 1 to 366 days.

The awaiting screen shows the three lists, and links each revision to its agreement, where the actions are. It assigns nothing, sends no reminders and keeps no state of its own. `glineage agreement awaiting --party ID` prints the same lists.

## Storage, projection and replay

- **No migration.** The check route appends nothing. The awaiting read and the party fields read the registry tables. Step 2 times the awaiting read on M11's 28-day ledger, and adds an index if it needs one.
- **No new ledger kind.** Browser writes are ordinary registry commands. The ledger records the subject that sent each one, as it does for the CLI, but not which client sent it ([design choice 13](#design-choices)).
- **No rebuild.** Nothing projected changes.
- **Rule version.** No rule changes, so reports keep `phase2-draft-2` ([design choice 14](#design-choices)).

## Interfaces

- **Registry.** `POST /api/v1/registry/checks` needs at least one registry write permission. Each command also needs the permission that sending it would.
    - A refusal is an outcome in a `200` response, including a missing permission.
    - A malformed request gets `422`, and a principal with no registry write permission gets `403`.
- **Reads.**
    - `GET /api/v1/awaiting`, under `graph:read`, takes `partyId` (repeatable), `lapsingWithin` and `minCheckpoint`.
    - The agreement list and the agreement reads gain `providerPartyId` and `consumerPartyId`.
- **OpenAPI.** It gains:
    - the two routes
    - the check's request, outcomes and effects
    - the awaiting lists and the party fields

  The interface tests then check every write the browser sends against it.
- **CLI.** `registry send`, with `--check`, and `agreement awaiting`.
- **Interface.** The writes in [the table above](#writes-in-the-browser), and the discovery and awaiting screens.
- **Quickstart.** A `billing-steward` local principal, with `agreement:write` for `quickstart-billing`, the consumer's party. Local sign-in then shows a consumer's proposal, its refused activation and the provider's activation.
- **Conformance.** Case format 1 can't express a check, so the runner tests the check route itself, as M8's and M9's runners test what the format can't express.

## Work plan

Each step ends with its tests passing against PostgreSQL 16.14.

| Step | Work | Tests | Done when |
| --- | --- | --- | --- |
| 1 · Checks | The check route and its effects, and the shared command ID function | A check gives the outcome sending gives, for each command kind and each refusal the registry's tests cover. A check leaves the ledger head and the registry tables unchanged. A group's commands are checked as a sequence. `already_recorded` repeats. Permissions are checked per command. Each kind's effect. IDs equal the CLI's. Checks are timed on the 28-day ledger against the 2,000 ms report budget. | Any write can be checked without appending it. |
| 2 · Party reads | Party IDs on agreement reads, the awaiting read and `agreement awaiting` | Proposed successors of active agreements appear under To activate. Proposals awaiting another party's provider. The ends of the lapse window, and future closures. Each endpoint's party, after aliases. The read is timed on the 28-day ledger. | A person's parties can see what awaits them. |
| 3 · Sending files | `registry send` and `--check` | Files of mixed kinds, sent in name order. Sending stops at the first refusal. Replays return the original receipts. `--check` changes nothing. | CI can send and check any folder of command files. |
| 4 · Agreement writes | The write pattern; drafting, revisions, activation, amendment, suspension and termination; the parties in the header and on agreements; and the awaiting screen | AC-32's journeys by keyboard alone. axe on every new screen and state. Every exchange checked against OpenAPI. Each action is hidden, or names the party that can act. Readers and producers see no action. Downloaded files equal the documents sent. No screen sets HTML from data. | A steward and the provider's party bring an undeclared flow under an agreement in the browser. |
| 5 · Other writes | Contract supersession, classification overrides, and the discovery screen | The same tests, for each write | Every write in scope works in the browser. |
| 6 · Interfaces | OpenAPI, CLI output, the quickstart's consumer steward and the conformance runner | The OpenAPI test, CLI output tests and the runner's check tests | The interfaces are documented and tested. |
| 7 · Guide and end-to-end check | `tools/check_m13.py`; a `docs/m13-stewardship.md` guide; pointers to the browser writes in the M10 guide and the getting-started guide; CI; and progress in the Phase 3 plan | `check_m13` runs AC-32 and the exit in the browser, against the installed package and against the image. The consumer's steward drafts and proposes. The consumer-only activation is refused. The provider's party activates. The next report shows the flow as governed. The CLI replays the downloaded files to the original receipts. | `check_m13` and the earlier checks pass, and CI is green. |

Steps 1, 2 and 3 can start together, though `--check` needs step 1. Step 4 follows steps 1 and 2. Step 5 follows step 4, whose write pattern it uses. Steps 6 and 7 come last.

**Progress, 21 December 2026.**

- **Step 1's route and effects are built.** [checks.py](../src/glineage/checks.py) serves `POST /api/v1/registry/checks`. The command ID function moved into [commands.py](../src/glineage/commands.py), which the CLI and the service share. Sending and checking run the same `_register` in [storage.py](../src/glineage/storage.py), and a check rolls its transaction back. OpenAPI documents the route, its outcomes and its effects.
- **Checks on the 28-day ledger.** On 360,375 entries, every check met the pilot's report budget of 2,000 ms at p95, as the [M13 guide's timings](m13-stewardship.md#timings) list. The slowest was a proposal for every dataset in the busiest edge's namespace, at 1,477 ms for 60 edges. A proposal and its amendment took 22 ms, and an endpoint group's 27 commands 648 ms.
    - The first run on the final code missed the budget. A revision took 2,504 ms and an endpoint group 2,379 ms, because each effect scanned every confirmed observation for its endpoints. There is no index on an observation's provider or consumer, and the plan promises no migration.
    - So an exact selector's edges are now looked up by their keys, through the index on edges, for at most 5,000 candidate edges. A selector that ends in `*` still scans, but only its namespace.
    - An endpoint group's mapping and aliases now read their edges in one pass and their findings in one query, and a check reads each agreement's edges once.
    - `long_ledger.py --checks` gained a principal of its own. It times the busiest registered edge, because an earlier run picked a discovery edge that no agreement can name.
- **Choices made in the build of step 1.**
    - **An effect needs `graph:read`**, because it shows edges and their findings. A source's admitted jobs also need `diagnostics:read`. A principal with only write grants gets each outcome without its effect.
    - An `already_recorded` command has no effect, because sending it changes nothing.
    - Registering an endpoint, a scope or a contract, closing a scope, setting the classification list and importing agreements have no effect beyond their outcome.
    - Current findings come from the newest of the 20 newest issued reports of an edge's environments, or from the report the write started from. Each list stops at 200 items and gives its full count.
    - A document that carries a `commandId` is checked as it stands. Any other is built with the CLI's ID from its kind, data and basis.
    - A check's body may be 8 times the event size limit, and each command keeps the event limit, as sending does.
    - IDs are computed from JSON numbers read as floats, as the CLI reads them, so the two give the same IDs.
- **Step 2 is done.** [awaiting.py](../src/glineage/awaiting.py) serves `GET /api/v1/awaiting`, and `glineage agreement awaiting --party ID` prints the same lists. The agreement list and reads name `providerPartyId` and `consumerPartyId`. On the 28-day ledger, the awaiting read took 2 ms at p95, so it needs no index.
- **Choices made in the build of step 2.**
    - **The party fields are the parties of the agreement's own endpoints**, which authorize its commands. The endpoint IDs beside them follow aliases, as reports show them. So an alias moves an agreement's evidence to another endpoint, but not its authority to another party.
    - Agreement drafts name both parties too, so a draft's form knows who may propose it and who activates it.
    - The lapsing list leaves out a revision whose closure is a supersession, because its successor carries the agreement on.
- **Step 3 is done.** [cli_registry.py](../src/glineage/cli_registry.py) adds `glineage registry send FILE_OR_FOLDER... [--check]`. It reads every file before it sends any.
- **Choices made in the build of step 3.**
    - `--check` takes at most 50 files, the check route's limit. It exits 1 unless every file would be accepted or was already recorded.
    - A `register_contract` file without its document is refused before anything is sent, with a pointer to `glineage contract register FILE --document`.
- **Step 4 is done.** [writes.tsx](../ui/src/writes.tsx) holds the write pattern, with the command files and the ZIP. [stewardship.tsx](../ui/src/screens/stewardship.tsx) holds the agreement writes and the awaiting screen. The header names the person's parties. [stewardship.spec.ts](../ui/e2e/stewardship.spec.ts) runs AC-32 by keyboard, with axe on each screen and state:
    - the consumer's steward drafts and proposes
    - the check route and the registry refuse their activation
    - the provider's party finds the proposal awaiting it and activates it
    - a preview then shows the flow governed

  The same file tests revisions, amendment and termination, and that readers and producers see no action. It checks that each downloaded file equals the document sent, and that no source file sets HTML.
- **Choices made in the build of step 4.**
    - **The Awaiting link appears only for people who act for a party.** The page opens for any reader, and says that no agreement awaits a sign-in without a party. A reader's navigation keeps its M10 entries.
    - A write form gives its own message for what is missing. The browser's validation is off, because it can't say why a changed term needs a new revision ID.
    - The agreement page says which drafted terms a proposal left out, changed or added, against the registry's copy of the draft. An empty list counts as left out, because the registry stores one for a list term that a proposal leaves out.
    - Links from a write and from the awaiting screen carry the checkpoint they read at, so the agreement page waits for projection rather than missing a new agreement.
    - The browser tests run on a service of their own, seeded by `seed_stewardship` in [interface_scenario.py](../tools/interface_scenario.py), because their writes would change what the other suites read.
- **Step 5 is done.** The contract adoption page offers supersession, the classification page offers an override or its clearing, and a Discovery screen for `registry:write` accepts endpoint groups and scope suggestions. The stewardship suite tests each one by keyboard, and checks that a group's ZIP holds the files sent, in order.
- **Choices made in the build of step 5.**
    - **The adoption read names the provider's party** as `contract.providerPartyId`, so the page shows supersession only to that party.
    - **A group that needs more than 50 commands isn't checked in parts.** Parts would break the sequence the registry needs, so the page points to Split and to `glineage discover accept` instead.
    - The Discovery screen needs `registry:write`. Its lists need `graph:read` and `diagnostics:read`, and the page names the grant a sign-in lacks.
    - Scope suggestions are read for a source the person names, because no read lists sources.
    - An override's label comes from the classification list when one is set, and is typed when none is.
- **Step 6 is done.** OpenAPI documents both routes, the check's outcomes and effects, the awaiting lists and the party fields, and the interface tests check every exchange against it. The quickstart's `steward` gains `graph:read`, so it can act in the browser, and a `billing-steward` acts for `quickstart-billing`, the consumer's party. [test_m13_conformance.py](../tests/test_m13_conformance.py) checks each registry step of five conformance cases before sending it. Each check gives the outcome sending then gives, including a replay and a refusal, and leaves the ledger head where it was.
- **Choices made in the build of step 6.**
    - The quickstart keeps the credentials it made when it first started, so an existing sample gets the new roles only once its data is removed. The [M13 guide](m13-stewardship.md#upgrade) says so.
    - The conformance check tests run as their own test file, not inside the M8, M9 and M12 runners, so those runners still test only what each case states.
- **Step 7 is done.** [check_m13](../tools/check_m13.py) runs AC-32 and the other writes in the browser, issues the next report, which finds the flow governed, and replays the browser's 13 files through the CLI to their original receipts. It passes locally. CI runs it after `check_m10`, against the installed package and against the quickstart image. On the merge to main, CI passed, with `check_m13` in both jobs, each checking 110 API exchanges against OpenAPI. The [M13 guide](m13-stewardship.md) covers each write, and the M10 guide, the getting-started guide and the README point to it.
- **Choices made in the build of step 7.**
    - The browser suite keeps each file it sends, with its receipt, when `check_m13` asks. The check replays each principal's files as that principal, because a replay needs the grants the first send had.

## Acceptance

| Criterion | What M13 closes |
| --- | --- |
| AC-32 · In the browser, a steward proposes an agreement, a consumer-only party tries to activate it, and the provider's party activates it. Replay the browser's command file through the CLI. | All of it |

**Quality gates.**
- All existing tests pass, along with the new M13 tests.
- `check_m1` to `check_m4`, `check_m7` to `check_m10`, `check_m12`, `check_m13` and `check_marquez` pass, and CI is green on the merge to main.
- Every new screen meets WCAG 2.2 AA under axe, using a keyboard alone.
- Reports issued before the upgrade don't change.

## Design choices

These choices come from this plan, not from the Phase 3 plan. The product owner confirmed all fourteen on 21 December 2026.

1. **A check runs the registry's own code, then rolls back.** A separate validator would drift from what the registry accepts. When the same code runs in a transaction that is rolled back, a check and a send can't disagree about the same state. A check reserves nothing, so a command can still be refused if the state changes before it is sent.
2. **A write's commands are checked as one sequence.** Accepting an endpoint group sends an endpoint, then a mapping that names it, then aliases that resolve to it. Checked one by one, every command after the first would be refused.
3. **The service gives commands the CLI's IDs.** The browser could make its own IDs, random or derived in TypeScript. A TypeScript copy of the CLI's JSON encoding could differ from Python's for some numbers, and a random ID would let a second press of Send record a second command. One function, in Python, keeps the browser and the CLI's flag forms on the same IDs.
4. **The effect shows current findings, not the findings a report would compute after the write.** Computing those would need a preview against a registry that doesn't exist yet. On the 28-day ledger, a preview takes about 1.5 seconds, and people could read its result as a promise. The registry's own rules say what changes: an activated agreement governs the edges it matches, from its effective time.
5. **Current findings come from the newest issued report that holds the edge, or from the report the write started from.** An issued report is a fixed record that the page can name. A preview at the head would be fresher, but slower. It would also be a different document from the one the steward was reading.
6. **A steward may change drafted terms before proposing.** A draft is evidence, not an agreement. A steward who sees a volume range that is too narrow should be able to widen it before proposing.
    - The proposal keeps the draft as its origin, and the registry keeps its own draft, so the change shows.
    - The steward must then give a revision ID, because a draft's revision ID names the drafted terms.
    - The CLI's `--draft` still sends the drafted terms unchanged.
7. **Proposals start from a draft or an existing revision.** These are the two ways a steward reaches a proposal from what GLineage shows. A blank form would need pickers for endpoints and datasets, which drift toward a catalogue. A proposal for a flow that hasn't been observed yet is written as a command file.
8. **Actions the session can't take are hidden, and the page names the party that can act.** A disabled button with no reason fails people who use a screen reader. A refusal after someone has filled in a form wastes their time. AC-32's refused activation is tested against the API and the check route, through which a person could still send it.
9. **Files are offered at the check and on the receipt, one per command, named as `--save` names them.** CI already reads files in that form. Offering them at the check lets a team that sends only from CI prepare its files in the browser. A ZIP holds them when a write has more than one command, so a group's commands stay together and in order.
10. **`glineage registry send` takes any kind of command.** A folder of files from the browser and from `--save` mixes kinds, and CI shouldn't need to know which command each file needs. The file forms for each kind stay.
11. **The awaiting read takes party IDs as parameters, and its window defaults to 30 days.** This keeps the read a plain registry query, the same for every reader, and lets an operator see what awaits any party.
    - It also lists the parties' own proposals that await another party's provider, so a consumer's steward can follow what they proposed.
    - It records nothing about who has seen what.
12. **Writes that carry a document stay in the CLI.** Contract documents and agreement files come from repositories, where CI keeps them. A browser upload would add a second route for the same document, with no record in the repository.
13. **The ledger doesn't record which client sent a command.** Authority rests on the subject, and a client can say anything about itself. A command sent from the browser and the same command sent from its file are one command.
14. **No rule change.** M13 adds writes and reads, not findings, so reports keep rule version `phase2-draft-2`.

## Risks

| Risk | Effect | Mitigation |
| --- | --- | --- |
| A script injected into the page could now change the registry, not just read it | Agreements activated or ended without anyone deciding to | The Content Security Policy allows no inline script and no other origin. The interface renders registry text as text, never as HTML, and a test keeps it so. Tokens stay in memory, and the interface never renews them silently. |
| People send without reading the effect | Writes nobody meant | Send appears only after a check, and the effect comes first. A person writes the purpose. Only the provider's party activates. |
| The browser and the CLI build different commands | A file replays to a different receipt | There is one ID function. The browser sends what the check returned. `check_m13` replays the browser's files through the CLI. |
| The state changes between check and send | A checked write is refused | The registry checks again when the write is sent. The page shows the refusal with its code. |
| Groups in the identity provider give the wrong people a party | The wrong people can activate agreements | The M13 guide shows how groups carry parties. The header lists the person's parties. Each activation records its subject. |
| The awaiting screen drifts into a workflow tool | GLineage takes on approvals, which are a non-goal | It only reads registry state. It has no assignment, reminders or seen state ([design choice 11](#design-choices)). |
| Browser writes weaken the record that CI files give | Registrations can't be reproduced from a repository | Every write offers its files, before and after sending. `registry send` replays a folder. |
| Checks hold the ledger lock | Ingest waits | Only the registry checks hold it, as sending does. Effects are read afterwards. Step 1 times checks on the 28-day ledger. |
| The task session after M12 hasn't run | The screens may not match what stewards need | Steps 1 to 3 come first, and don't depend on it. If the session runs before step 4, its findings shape the screens. |

## References

- [Phase 3 plan](../GLineage%20Phase%203%20Plan.md#m13--stewardship-in-the-browser), and AC-32 in its [acceptance criteria](../GLineage%20Phase%203%20Plan.md#acceptance-criteria)
- [M10 plan](m10-browser-interface-plan.md), and the [M10 guide](m10-browser-interface.md#security)'s security notes
- [M12 plan](m12-discovery-onboarding-plan.md) and [M12 guide](m12-discovery-onboarding.md)
- [WCAG 2.2](https://www.w3.org/TR/WCAG22/), and [axe-core's rule tags](https://github.com/dequelabs/axe-core/blob/develop/doc/API.md#axe-core-tags)
