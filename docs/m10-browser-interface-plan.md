# M10 · Browser interface · Plan

**Status** Complete. All seven steps are done · 1 December 2026

M10 gives stakeholders a browser interface to GLineage. A steward signs in, opens a report, follows a finding to its evidence and history, and sees the graph coloured by finding. The interface reads and explains reconciliation, and it never computes a finding of its own: every screen shows documents the API returns, which are the documents the CLI prints. Registry writes stay in the CLI and API, where CI files keep them repeatable. The [Phase 2 plan](../GLineage%20Phase%202%20Plan.md#m10--browser-interface) defines the milestone, and its exit is:

> A stakeholder signs in, opens a report, moves from a finding to its evidence and history, and sees the graph coloured by finding. The stakeholder demonstration runs in the browser.

The Phase 2 plan splits the interface into two increments: one on the MVP's findings, and one on the contract views from M8 and M9. Both have landed, so M10 builds both. Code links point at the lines as they stand at commit `99633bf`.

## Decisions

The product owner confirmed the five M10 decisions on 1 December 2026. Four are the decisions the [Phase 2 plan](../GLineage%20Phase%202%20Plan.md#decisions-made) listed for M10. The fifth arises from M6's choice of a pilot token issuer.

| Decision | Choice | Why |
| --- | --- | --- |
| Interface technology and packaging | TypeScript with React, built by Vite into static files in CI. Cytoscape.js draws the graph, oidc-client-ts signs people in, and openapi-typescript generates API types from the OpenAPI contract. The build pins the current Node LTS release and a lockfile. The wheel and the image carry the built files, and the existing container serves them under `/ui`. | React and TypeScript have the widest choice of tested accessibility and testing tools. Cytoscape.js handles thousands of elements, layouts and neighbourhoods. Types generated from OpenAPI keep the interface in step with the API. Node is needed only to build, so the deployment stays one Python container. |
| Browser sign-in and role mapping | The OpenID Connect authorization code flow with PKCE. The provider must issue RS256 JWT access tokens for GLineage's audience. A configured group claim maps groups to grants, so stakeholders need no individual entries. Entries by subject still work. | The IETF's practice for browser applications, [RFC 10017](https://www.rfc-editor.org/rfc/rfc10017), allows a browser client that uses this flow. It rates a backend-for-frontend, which keeps tokens on the server, as stronger. In GLineage that would need server sessions and cookie protection. This plan keeps the browser client the Phase 2 plan chose, with tokens in memory and a strict Content Security Policy. GLineage already verifies RS256 tokens from a configured issuer ([auth.py:95](../src/glineage/auth.py#L95)), so the API changes little. |
| Who signs people in to the pilot | GLineage trusts more than one issuer. The pilot keeps its token issuer for producers and monitors, and adds an OpenID Connect provider for people: the enterprise identity provider if one is available, or a self-hosted open-source provider if not. | The pilot's token issuer ([token_issuer.py](../tools/token_issuer.py)) mints tokens from the command line. It has no sign-in page, so it can't sign a person in through a browser, and AC-24 needs that. Trusting two issuers keeps the machine credentials the pilot already rehearsed. |
| Interface scope | Read-first, plus report preview and issuance for issuers. Registry writes stay in the CLI and API. | The Phase 2 plan already keeps registry writes out of the browser. Preview and issuance are the only actions a reader of reports needs. |
| Accessibility standard | WCAG 2.2 AA for core screens, usable with a keyboard alone. The graph has a table that lists the same edges. | A drawn graph can't be read by a screen reader, so the table is the accessible way to the same facts. |

The product owner also confirmed the plan's eight [design choices](#design-choices) on the same day.

## Scope

**In M10**

- Read APIs for the interface: the signed-in principal, issued reports by environment and report end, agreements with their current status, endpoint detail with neighbours, and finding counts by code
- Sign-in through OpenID Connect with PKCE, group claims mapped to grants, more than one trusted issuer, and a local role picker for the quickstart
- The interface under `/ui`, built in CI, carried by the wheel and the image, and served with a Content Security Policy
- First increment: report overview, graph, edge and finding detail, history, agreements, operations, and preview and issue
- Second increment: schema and attribute checks, classification and its ranking, classification claims, and the contract adoption view
- Browser end-to-end tests and accessibility checks against the packaged image, in CI
- The [stakeholder demonstration](stakeholder-demo.md), rewritten from the [MVP's](mvp-stakeholder-demo.md) so its scenes are viewed in the browser
- An end-to-end check, `tools/check_m10.py`, and a guide

**Not in M10**

- Registry writes in the browser. They stay in the CLI and API.
- Catalogue features such as search, a glossary or asset documentation. The concept definition keeps them as non-goals.
- Fine-grained read controls and read auditing. These are Phase 5. The interface shows what a principal's grants already allow.
- Impact analysis and consumer register views. These are Phase 4.
- Translations, and a mobile layout beyond a usable narrow screen.

## How it works

### Read APIs

Every new read takes `minCheckpoint`, reads one consistent checkpoint as the existing reads do, and needs the permission its data needs. OpenAPI documents each one, and the CLI gains a command for each list.

| Read | Gives | Permission |
| --- | --- | --- |
| `GET /api/v1/session` | The signed-in principal's subject, grants, parties and source, and whether development sign-in is on | Any signed-in principal |
| `GET /api/v1/reports` | Issued reports, newest first, filtered by environment and report end, with each one's finding counts | `graph:read` |
| `GET /api/v1/agreements` | Agreements with their current revision and status at a time, filtered by provider, consumer and status | `graph:read` |
| `GET /api/v1/neighbourhood?endpointId=` | One endpoint, with the confirmed edges in and out of it, as neighbours for the graph | `graph:read` |

A report read and preview gain `findingCounts`: the number of rows and agreement-level results for each finding code, and for each primary code. The API computes them from the report document when it serves it, and doesn't store them. Reports issued before M10 have them too, and the interface never counts for itself ([design choice 1](#design-choices)).

### Sign-in

- **Issuer sign-in.** The interface runs the authorization code flow with PKCE through oidc-client-ts and sends the access token as a bearer token, as the CLI does. The auth file gains a list of trusted issuers, each with its audience, key set and, optionally, a group claim and group grants. The single-issuer fields keep working. GLineage picks the issuer by the token's `iss`, then finds grants by subject, then by group, and joins a principal's grants across its groups.
- **Local sign-in.** The quickstart offers a role picker. It works only in development mode with `GLINEAGE_ENABLE_DEV_TOKENS` set, and only when the browser addressed the service by a loopback name such as `127.0.0.1` or `localhost` ([design choice 3](#design-choices)). It lists the principals in the auth file and gives the browser the token of the one chosen.
- **Tokens.** Tokens stay in memory, never in browser storage ([design choice 4](#design-choices)). Reloading the page signs in again, which is immediate while the provider's session lasts.
- **What appears.** The interface asks `GET /api/v1/session` which grants the principal has, and shows only the screens and actions they allow. A producer or monitor sees no graph, raw payloads stay with operators, and only issuers see the issue action. The API still checks every permission, so hiding a screen is a convenience, not the control.

### Serving the interface

The API serves the built files under `/ui` from the same origin, so the interface needs no cross-origin access to the API. Every interface response carries a Content Security Policy. It allows scripts, styles and connections only from GLineage's own origin, allows connections to the trusted issuers, forbids framing, and permits no inline script ([design choice 5](#design-choices)). `/` keeps returning the service identity that health checks read today.

### First increment: the MVP's findings

| Screen | Shows | Criteria |
| --- | --- | --- |
| Report overview | Endpoint and edge coverage, the low-coverage label, finding counts by code, and the rows. Filters by environment and finding change the rows shown, and leave the coverage counts as the report states them. | AC-25 |
| Graph | One environment's endpoints and confirmed edges, coloured by primary finding. Inferred candidates are dashed and uncounted. A large environment opens as the neighbourhood of one endpoint ([design choice 6](#design-choices)). A table lists the same edges. | AC-27 |
| Edge and finding detail | Observations, the agreement revision, coverage through and pending, interruptions, cadence and volume checks, and evidence receipts linked to their normalized evidence | AC-26 |
| History | The issued reports for one report end, and each finding's issued, superseding and withdrawn revisions | AC-26 |
| Agreements | Each agreement's revisions, with proposal, activation and closure provenance | — |
| Operations | Projection lag, projector health, ingest counts and monitor freshness, from operator status. Operators only. | AC-24 |
| Preview and issue | A report preview for any reader, and issuance for issuers, with the pending state while projection catches up | AC-24 |

### Second increment: contract views

- **Schema and attribute checks** on edge and finding detail, as M8's checks give them: what is missing, retyped, added or out of scope, with each check's contract version, adapter and evidence
- **Classification** on report rows and edge detail, with its source. Rows keep the API's ranking. Claims that differ or can't be checked are flagged, and attribute classifications sit beside the attribute checks.
- **Contract adoption**: for a contract, the consumers at a time and the changes over a period, from `/api/v1/contracts/adoption`

## Packaging and build

- **Toolchain.** The interface lives in `ui/` with a `package.json`, a lockfile and a pinned Node version. Built files go to the package's static data and aren't committed ([design choice 7](#design-choices)).
- **CI.** CI builds the interface before the wheel and the image, and the image's build stage does the same, so the runtime image has no Node.
- **Development.** A development install without built files serves a page at `/ui` that says how to build them.
- **API types.** The build regenerates the API types from the OpenAPI contract. A test fails when the committed types are stale, so the interface can't drift from the API without a failing build.

## Tests

- **Browser end-to-end tests.** Playwright runs against the packaged image with seeded data and a test OpenID Connect provider in a container. They cover AC-24 to AC-27 and the demonstration's scenes.
- **Accessibility.** axe-core runs on every core screen in those tests. Keyboard-only paths cover each criterion's journey.
- **Contract tests.** Every interface request is checked against the OpenAPI contract. The figures a screen shows are compared with the API document for the same report ID.
- **API tests.** The new reads and sign-in paths get pytest tests like the existing ones.

## Work plan

Each step ends with its tests passing against PostgreSQL 16.14.

| Step | Work | Tests | Done when |
| --- | --- | --- | --- |
| 1 · Read APIs | The session, report list, agreement list and endpoint detail reads, finding counts, their OpenAPI and their CLI commands | Permissions for each read. One checkpoint per read. Cursors and filters. Counts equal to the report document's, including for a report issued before M10. | The interface can read everything it shows through documented APIs. |
| 2 · Sign-in on the server | Several trusted issuers, group claims mapped to grants, local sign-in, and serving `/ui` with its Content Security Policy | Issuer chosen by `iss`. Grants by subject and by group, joined. An unknown group is refused. Local sign-in off without development tokens and refused from other hosts. Headers on every interface response. | A browser can sign in and reach `/ui` safely. |
| 3 · Interface foundation | The toolchain, the build into the package, the wheel and image, sign-in, session-driven navigation, the API client from OpenAPI, and the accessibility baseline | Playwright and axe against the packaged image with the test provider. AC-24 for each role and for local sign-in. Stale API types fail the build. | A signed-in principal sees only the screens its grants allow. |
| 4 · First increment | Report overview, graph and its table, edge and finding detail, history, agreements, operations, and preview and issue | AC-25, AC-26 and AC-27. axe on each screen. Keyboard-only journeys. Figures equal to the API's. | The MVP's findings can be read and traced in the browser. |
| 5 · Second increment | Schema and attribute checks, classification and claims, and the adoption view | The M8 and M9 conformance cases shown in the browser, with figures equal to the API's. axe on each screen. | Contract findings, classification and adoption can be read in the browser. |
| 6 · Demonstration | The stakeholder demonstration rewritten for the browser, its scenes run by Playwright, and the graph timed on the reference workload | AC-28. The reference workload's graph opens within the time the pilot targets allow. | The demonstration runs in the browser. |
| 7 · End-to-end check and guide | `tools/check_m10.py`, a `docs/m10-browser-interface.md` guide, the README link, CI, and Phase 2 plan progress | `check_m10` runs the browser suites against the quickstart image. | `check_m10` and every earlier check pass, and CI is green. |

Steps 1 and 2 can run in parallel. Step 3 needs both. Steps 4 and 5 follow step 3, and step 6 follows them.

**Progress, 1 December 2026.**

- **Step 1 is done.** The API serves four new reads, each with its OpenAPI and a CLI command:
    - `GET /api/v1/session`, which is `glineage session show`
    - `GET /api/v1/reports`, which is `glineage report list`
    - `GET /api/v1/agreements`, which is `glineage agreement list`
    - `GET /api/v1/neighbourhood`, which is `glineage graph neighbourhood`

  Report reads, previews and the report list give `findingCounts`.
- **Choices made in the build of step 1.**
    - **The neighbourhood takes the endpoint as a query parameter**, not in the path as the plan first said. Endpoint IDs contain `://`, and proxies often merge or decode slashes in paths. It lists every confirmed edge into and out of the endpoint, whatever the other endpoint's environment, a page at a time.
    - **Finding counts give every finding code, in precedence order, including zeros,** so their shape doesn't depend on the report. They count rows, agreement-level results and results without a finding. They are computed when a report is served and never stored, and they describe the whole report whatever finding filter a read applies. An M2 upgrade test now checks that a report stored before counts existed has them when read.
    - **The report list is newest issued first,** by issuance time and then ID. Its filters match environment and report end exactly. Each item names the principal that issued it. Its counts come from the findings the database extracts, not whole documents.
    - **An agreement's status comes from its deciding revision:** the one active at `at`, or else the one proposed last. Endpoints and the provider and consumer filters follow aliases, as reports do.
    - **Any signed-in principal can read its own session.** The OpenAPI entry has no `x-permission`, because an M6 test allows only permission names there. `developmentSignIn` is true when the service runs with development tokens, which it allows only with `GLINEAGE_ENABLE_DEV_TOKENS=1`.
- **Step 2 is done.**
    - **Issuers.** The auth file can list several trusted issuers, each with its audience, key set, principals, and optionally a group claim and group grants. [auth.py](../src/glineage/auth.py) checks each token against the issuer it names.
    - **Local sign-in.** `GET` and `POST /api/v1/local-sign-in` give the quickstart's role picker its principals and tokens.
    - **The interface.** The API serves `/ui`, with security headers on every response. OpenAPI documents local sign-in.
- **Choices made in the build of step 2.**
    - **Subjects and groups belong to their issuer.** A subject from one issuer never takes the grants of the same subject under another, so a person can't take a machine client's grants by having its name. The original single-issuer fields still work, with the top-level principals as that issuer's. The two forms can't be mixed, so with an issuers list the top-level principals stay empty.
    - A token's `iss` chooses which issuer's keys, audience and grants apply. A token naming an issuer that isn't trusted is refused as invalid.
    - **A group grant can't name a source.** Sources bind to a client's subject, because people don't send events.
    - The group claim may hold a list of names or a single name. Other values give no groups, and names without grants are ignored. A principal left with no grants is refused.
    - **Local sign-in needs development tokens and a loopback name.** It is unavailable (404) without development tokens. It is refused (403) unless the browser addressed the service as `127.0.0.1`, `localhost` or `::1`. That also refuses a page that reaches the service through a domain name of its own pointing at it, as a DNS rebinding attack would. The API sends no cross-origin headers, so other sites can't read the tokens.
    - **Serving `/ui`.** `/ui` redirects to `/ui/`.
        - Files are served as built. Any other path inside the interface returns its page, which resolves the route. A missing file that looks like an asset is not found, and so are paths with dot segments and hidden files.
        - Assets are cached as immutable, because their names carry a content hash. The page itself is revalidated.
        - An installation without the built interface serves a page that says so.
    - **The headers on every `/ui` response:**
        - A Content Security Policy that allows scripts, styles and fonts only from GLineage's own origin, and images also from `data:`. It allows connections to GLineage and the trusted issuers' origins, and forbids framing, base changes and posting forms elsewhere.
        - `nosniff`, no referrer and a same-origin opener policy.

      API responses don't change.
    - The guide in step 7 documents the issuers form of the auth file. The pilot template keeps the single-issuer form.
- **Step 3 is done.**
    - **The interface.** It lives in [ui/](../ui): TypeScript and React built by Vite, with oidc-client-ts for sign-in and API types generated from the OpenAPI contract.
    - **Signing in.** A person signs in through a trusted issuer or, on a development service, the role picker. The navigation then shows only the screens the session's grants allow. The report list already reads `/api/v1/reports`. The other screens are placeholders until steps 4 and 5.
    - **Packaging.** The wheel and the image carry the built files, and the runtime image has no Node.
    - **Tests.** CI builds the interface, checks the wheel holds it, and runs the browser tests against the local service and the quickstart image. [tools/interface_tests.py](../tools/interface_tests.py) starts a test identity provider and the services for those tests.
- **Choices made in the build of step 3.**
    - **Versions.** Node is pinned to 26.14.0, the current LTS release, in `ui/.nvmrc` and the package's `engines`. The image's build stage uses that Node image by digest, and CI reads `.nvmrc`. Every dependency is pinned exactly, and the lockfile is committed.
    - **TypeScript is 5.9.3, not 7.0.2.** openapi-typescript 7.13.0 needs TypeScript 5.
    - `@types/node` is a declared dependency. A clean install doesn't provide it, and the type check needs it.
    - **Built files.** They go to `src/glineage/ui`, which Git ignores. Package data puts them in the wheel, and the Dockerfile's build stage puts them in the image.
    - **`npm run build` checks before it builds.** It checks that the API types match the contract, type-checks, and then builds. Stale types stop it with a message saying how to regenerate them.
    - **A sign-in options read, which the plan didn't list.** `GET /api/v1/sign-in` needs no token. It lists the issuers configured for browser sign-in and says whether local sign-in is available. The interface needs it before anyone has signed in. Each issuer in the auth file can carry a `signIn` block with its client ID, label, scope and any extra authorization parameters.
    - **Tokens stay in memory.** oidc-client-ts keeps the state of one redirect, which holds the PKCE verifier and no token, in session storage until the redirect returns. It needs that state to finish signing in.
    - **Browser sign-in needs a secure context:** HTTPS, or a loopback address. PKCE hashes with the browser's Web Crypto, which browsers allow only there.
    - **The accessibility baseline:**
        - a skip link and landmarks
        - one heading per page, which takes focus when the page changes
        - page titles, visible focus and colours with AA contrast

      Every browser test runs axe with the WCAG 2.2 AA rules.
    - **Every browser test fails if the page breaks the Content Security Policy.**
    - **The test identity provider** is navikt's mock-oauth2-server 7.0.2, pinned by digest. The runner gives the service an auth file that trusts it:
        - groups for readers, issuers and operators
        - a producer that is granted by its subject

      It also starts a second service with development tokens for local sign-in. It runs against the installed package, or against an image with `GLINEAGE_TEST_IMAGE`.
    - **Local sign-in works through the image's published port.** Run against the image, the role picker still sees the browser's loopback address, which confirms [design choice 3](#design-choices).
- **Step 4 is done.** The first increment's screens read and trace the MVP's findings in the browser:
    - **Reports.** The issued reports, a preview form, and each report's overview: coverage, finding counts, filters and rows.
    - **Edge detail.** Each finding with its reason, evidence and history. The agreement revision, coverage and its interruptions, observations, and cadence and volume checks with their figures. Every receipt opens its normalized evidence.
    - **Finding history.** Each revision links to the report that issued or withdrew it.
    - **The graph,** with the table of every edge and candidate.
    - **Agreements,** listed by status, each with its revisions and their provenance.
    - **Operations, diagnostics and issue,** for those granted them.
- **Choices made in the build of step 4.**
    - **Addresses.** Each page has an address, so a link can be shared. Each page also has the one grant it needs.
        - An edge is addressed by query parameters, as the neighbourhood read is, because endpoint IDs contain `://`.
        - Opening an address signs in first and then returns to it, query included.
        - An address the grants don't allow says so, and an unknown one says it isn't found.
    - **Filters.** Coverage and finding counts always describe the whole report, so the filters change only the rows shown.
        - The finding filter is the API's own `?finding=`, so its rows are the API's.
        - The environment filter runs in the browser and keeps the rows whose provider or consumer is in the chosen environment. A report's own environment chooses the report, so the API has no row filter for it.
        - While a filter reads, the page stays in place, so the keyboard focus isn't lost.
    - **The overview shows each row's primary reason,** because AC-25 compares reasons as well as counts.
    - **The graph draws one line for each provider and consumer.**
        - Each line takes the highest-precedence primary finding among its rows.
        - The summary counts edges as the report does, one per dataset, and says how many lines draw them.
        - Inferred candidates are dashed in a lighter grey and not counted.
    - **Every colour has at least 3:1 contrast with white,** the candidate grey included. The legend, the summary and the table say the same in words.
    - **The neighbourhood comes from the report the graph shows, not from the neighbourhood read.**
        - That keeps every line coloured by that report's findings. The neighbourhood read spans environments and carries no findings.
        - The read stays for the CLI and for later screens.
    - **How a large graph opens.** Above 40 endpoints, the graph opens on the endpoint with the most rows that have a finding other than *Governed flow*. A tie goes to the first name.
        - "Widen by one step" adds the next ring of endpoints, which is how paging moves outward ([design choice 6](#design-choices)). "Narrow by one step" removes it.
        - Choosing an endpoint, or selecting one in the graph, centres on it.
        - `?limit=` sets the threshold for one view, which the tests use.
    - **Cytoscape loads only with a graph page.** Its 448 kB bundle stays out of the other pages, which load 320 kB.
    - **The Content Security Policy is unchanged.** Cytoscape adds an inline stylesheet to give its container a position, unless an element with its stylesheet's ID exists. The interface adds an empty marker with that ID and sets the position in its own stylesheet.
    - **The preview and issue forms take a lookback,** as the CLI's `--lookback-seconds` does. A reissue needs the same request as the report it follows, lookback included, to continue its series.
    - **Two contract corrections.**
        - Agreement closures always carried their `status` and, for a supersession, `successorRevisionId`, but the contract didn't say so. OpenAPI now documents them as `AgreementClosure`, and the agreement list's test checks a termination's.
        - A finding revision's `anyOf`, which says it names an edge or an agreement, generates as `unknown`. The client gives it a hand-written type, as it does the report list's page.
    - **Operations shows each scope's coverage invalidations** beside its freshness, from operator status.
    - **The browser tests seed their own records.** [interface_scenario.py](../tools/interface_scenario.py) seeds the development service over HTTP, so the tests run the same against an image. It follows the M4 coverage check and adds:
        - an undeclared flow into a staging environment
        - a second hop from billing to a ledger
        - a transit hand-off without a delivery ID, which leaves an inferred candidate
        - a late delivery and the withdrawal of a run, after the first report is issued

      The browser test then reissues the report through the issue screen.
    - **Keyboard-only journeys.** The tests move by pressing Tab until the target has focus, and act with Enter and typing. They choose an option in a select by typing its label.
- **Step 5 is done.** The second increment shows contract findings, classification and adoption:
    - **Edge detail** shows each schema check with the contract version it compared, the joined dataset, the adapter and the evidence. It lists what is missing, retyped or added, and what couldn't be checked. Each attribute check lists the attributes that moved, with whether each is permitted, its classification, its transformations and its evidence.
    - **Classification.** Edge detail also gives the dataset's classification with its source: the override and who set it, or the contracts and the properties that carry the label. Claims are listed with their check, and a claim that differs or can't be checked is flagged. A classification page adds every override recorded for the dataset and the classification list.
    - **The report overview** names the classification list and any labels off it. A row flags its claims that differ or can't be checked.
    - **Contracts.** A new screen lists the registered contract versions. Each opens the adoption view, which gives the consumers at a time and the changes over a period.
- **Choices made in the build of step 5.**
    - **The checks sit on edge detail,** where step 4 already shows the edge's findings. One page then holds a finding, the checks that explain it and its evidence.
    - **The adoption view opens from the contracts list, or from the contract a schema check compared.** It takes the edge's provider as the contract's provider.
    - **The wording follows the CLI's.** Attribute paths read `address.city` and `tags[]`. Pins, ranges and changes read as `report show` and `contract adoption` print them.
    - **Attribute classifications sit in the attribute table,** beside whether each attribute is permitted, so an out-of-scope sensitive attribute shows at a glance.
    - **Long lists load a page at a time.** The report, agreement and contract lists show their first 100 and a "Show more" button. Step 4 showed only the first page.
    - **An agreement list's cursor carries its page's time.** Before, a later page with no `at` was read at the new time, and its cursor was refused. So the CLI's "More with --cursor" hint failed unless `--at` was repeated. A later page now takes the time from the cursor, and a different `at` is still refused. OpenAPI says so, and the list's test reads a second page after the clock moves.
    - **A contract correction.** Two descriptions in `ClassificationClaim` held an unquoted comma, so YAML read part of each as a property with no value. A new test fails if any value in the contract is empty.
    - **The browser tests replay the M8 and M9 conformance cases:** schema drift, out-of-scope attributes, classification and contract adoption.
        - Each case runs over HTTP on a development service of its own, because each starts from an empty ledger and they register the same endpoints.
        - The services keep their real clocks. Only receipt times differ from the cases, and every checkpoint and row matches.
        - The tests read the case files for each preview's request and expected findings. They check the API still gives them, then compare every screen with the API.
    - **The main scenario adds 98 proposed agreements,** so the agreement list runs past one page.
- **Step 6 is done.**
    - **The demonstration.** [stakeholder-demo.md](stakeholder-demo.md) runs the MVP demonstration's five scenes with stakeholders watching the browser. Pipelines, the monitor and the steward still act from the terminal.
    - **Its tests.** [e2e/demonstration.spec.ts](../ui/e2e/demonstration.spec.ts) runs the five scenes in order. They run on a service seeded by the quickstart's own seeding, sending through the API what the guide sends through the CLI, and opening in the browser what the guide shows there.
    - **Graph timing.** The graph is timed on the local reference workload against the pilot profile's report budget.
- **Choices made in the build of step 6.**
    - **The browser demonstration is a new guide.** The [MVP demonstration](mvp-stakeholder-demo.md) stays as the record of the terminal demonstration rehearsed on `0.1.0rc1`, with a note pointing to the new one.
    - **Issuing happens in the browser, and reading in another role.** The quickstart's `issuer` can issue reports but not read them, as before.
        - The issue screen now shows an issued report's ID when the principal can't read it, instead of opening a page it would refuse.
        - The demonstration signs in as a reader to open the report, which also shows that the grants are separate.
    - **The scripts wait for projection.** The guide's `caught_up` helper runs a preview at the checkpoint a command returned. What the presenter shows next then includes it, and the issue screen needs no checkpoint field.
    - **The quickstart's seeding takes a service address.** `quickstart.demo` keeps its in-container default, and it now returns the sample report's ID. The browser tests seed a service through it with the quickstart's own credentials, so the demonstration starts where the quickstart leaves it. The quickstart also prints the interface's address.
    - **The graph must open within the pilot profile's report budget,** 2,000 ms at p95. No profile sets a budget for the graph, and opening it reads a report and draws it.
    - **How the graph is timed.** The graph marks its first draw with `performance.mark("glineage:graph-drawn")`. [e2e/timing.spec.ts](../ui/e2e/timing.spec.ts) times 20 opens of each of the workload's two environments, from the change of address to that mark. The first open includes loading the graph's code. The runner sends the workload as `measure_m5.py` does, one request at a time.
    - **Timings on a laptop,** for the local package and for an image built from this tree:

      | Environment | Rows | Run | First open | p50 | p95 |
      | --- | --- | --- | --- | --- | --- |
      | Reference | 12 | Local | 372 ms | 43 ms | 76 ms |
      | Reference | 12 | Image | 356 ms | 44 ms | 64 ms |
      | Reference transit | 1 | Local | 15 ms | 27 ms | 28 ms |
      | Reference transit | 1 | Image | 16 ms | 11 ms | 13 ms |

    - **What the timing doesn't show.** The reference workload's environments have two and three endpoints, so the timing measures reading a report and drawing it, not laying out a large graph. The test takes any service and environment, so the pilot owner's workload can be timed the same way once it is agreed.
- **Step 7 is done.**
    - **Check.** [check_m10.py](../tools/check_m10.py) runs the browser suites in five scenes, then checks every API exchange the pages made against the OpenAPI contract. It takes `--pause` for a demonstration.
    - **CI.** Both jobs run `check_m10` in place of the browser runner: the service job against the installed package, and the compatibility job against the quickstart image.
    - **Guide.** The [M10 browser interface guide](m10-browser-interface.md) covers:
        - the end-to-end check
        - opening the interface
        - the issuers form of the auth file, and registering the interface with an identity provider
        - what each screen shows and which grant it needs
        - how the interface keeps to the API
        - security, development and upgrade
        - limits

      The README links to it and to the [stakeholder demonstration](stakeholder-demo.md).
- **Choices made in the build of step 7.**
    - **The API contract test is a check on recorded exchanges.** The plan's contract tests check every interface request against the OpenAPI contract.
        - The browser suites record each `/api/v1/` exchange a page makes: method, path, query, status, and the request and response bodies.
        - [interface_contract.py](../tools/interface_contract.py) then checks each one against the contract with the JSON Schema validator the API tests use. The operation must be documented, and its query parameters and status declared. The request and response bodies must validate, formats included.
        - It checked 320 exchanges across 17 operations and found no departure. [test_m10_interface_contract.py](../tests/test_m10_interface_contract.py) shows it reports each kind of departure.
    - **The browser runner is split** so that `check_m10` seeds once and runs the suites scene by scene. `interface_tests.py` still runs all or some of the suites for development.
    - **The README's quickstart names the interface's address.**
    - **A slip from M9 is repaired.** M9's step 7 edit dropped the [M9 plan](m9-classification-adoption-plan.md)'s Acceptance, Design choices, Risks and References sections, which other documents link to. They are restored as they were.
- **Tests.**
    - [test_m10_read_apis.py](../tests/test_m10_read_apis.py) has 8 tests, [test_m10_sign_in.py](../tests/test_m10_sign_in.py) has 16 and [test_m10_interface_contract.py](../tests/test_m10_interface_contract.py) has 2. All 639 tests pass against PostgreSQL 16.14, and so do `check_m1` to `check_m4` and `check_m7` to `check_m9`.
    - `check_m10` passes against a local service and against a quickstart image built from this tree. It runs the browser's 25 tests:
        - [e2e/sign-in.spec.ts](../ui/e2e/sign-in.spec.ts): 6 tests for AC-24
        - [e2e/reports.spec.ts](../ui/e2e/reports.spec.ts): AC-25 and AC-26
        - [e2e/graph.spec.ts](../ui/e2e/graph.spec.ts): 2 tests for AC-27
        - [e2e/contracts.spec.ts](../ui/e2e/contracts.spec.ts): 4 tests for the M8 and M9 conformance cases, AC-17 to AC-20
        - [e2e/screens.spec.ts](../ui/e2e/screens.spec.ts): 5 tests for agreements, preview, the graph screen, operations and diagnostics
        - [e2e/demonstration.spec.ts](../ui/e2e/demonstration.spec.ts): the demonstration's 5 scenes, for AC-28
        - [e2e/timing.spec.ts](../ui/e2e/timing.spec.ts): the graph on the reference workload

      Each journey runs by keyboard alone. axe checks every screen, and every figure is compared with the API document it came from.

## Acceptance

| Criterion | What M10 closes |
| --- | --- |
| AC-24 · Sign in as a reader, an issuer, an operator and a producer, and through local sign-in | All of it |
| AC-25 · Open an issued report and filter it by environment and by finding | All of it |
| AC-26 · Follow a finding to its evidence, agreement revision, coverage interruptions and history, and reissue | All of it |
| AC-27 · Open the reference workload's environment in the graph | All of it |
| AC-28 · Run the browser and accessibility suites against the packaged image | All of it |

**Quality gates.** All existing tests pass, along with the new API, browser and accessibility tests. `check_m1` to `check_m4`, `check_m7` to `check_m9` and `check_m10` pass, and CI is green on the merge to main. Every figure a screen shows equals the API document it came from.

## Design choices

These choices come from this plan, not from the Phase 2 plan. The product owner confirmed all eight on 1 December 2026.

1. **Finding counts come from the API, computed when a report is served.** The interface never counts or derives findings. Computing counts at read time, rather than storing them, gives reports issued before M10 the same counts.
2. **The session read decides which screens appear, and the API still decides access.** Hiding a screen is for clarity. Every request is authorized as it is today.
3. **Local sign-in works only in development mode with development tokens enabled, and only when the browser addressed the service by a loopback name.** Inside the quickstart's container, requests arrive from Docker's network rather than from loopback, so the service checks the address the browser used, which the quickstart publishes only on 127.0.0.1. That guards against reaching a development service by another name by accident. It is not a network control: a service with development tokens must never be reachable from other machines, as the CLI already assumes.
4. **Tokens stay in memory.** A reload signs in again through the provider's session. Browser storage would outlive the tab and could be read by a script injected into the page.
5. **One origin and a strict Content Security Policy.** Serving the interface from the API's origin removes cross-origin access altogether. The policy permits no inline script, so the build emits only external script files.
6. **The graph opens one environment, and a large one as a neighbourhood.** Above a threshold the build sets, the graph opens on the endpoint with the most findings, and its neighbours. Paging moves outward. The table lists every edge whatever the graph shows.
7. **Built files aren't committed.** CI and the image build them from the lockfile, so what ships is always built from the reviewed source.
8. **Grants join across a principal's groups, and a subject entry adds to them.** A principal in two groups has the union of their grants. No group takes grants away. Phase 5's read controls can narrow access later.

## Risks

| Risk | Effect | Mitigation |
| --- | --- | --- |
| A second toolchain in a Python project | Slower builds and more to maintain | Pin Node and the lockfile, build only in CI and the image, and generate API types from OpenAPI. The runtime stays Python. |
| Identity providers differ | Opaque access tokens or the wrong audience break sign-in | The guide states what the provider must issue. The test provider exercises the flow in CI. Step 2 tests the token shapes GLineage accepts. |
| The pilot has no provider that can sign people in | AC-24 can't be shown on the pilot | The [third decision](#decisions): GLineage trusts a second issuer for people. The interface works with any standards-compliant provider. |
| The interface shows figures that differ from the API's | Two answers to one question | The interface shows only API documents. Tests compare every figure with the API document for the same report. |
| Script injection | Token theft | One origin, a strict Content Security Policy, tokens in memory, and no tokens in URLs |
| Large graphs | Slow or unreadable views | One environment, neighbourhoods and paging, and the table. Step 6 times the reference workload. |
| Projection slows as the ledger grows, as M6 and M8 measured | Reads that wait for a checkpoint feel slow in the browser | The interface shows the pending state. The slowdown itself needs investigating before the pilot, separately from M10. |
| End-to-end tests are flaky | CI can't be trusted | Seeded data, a fixed clock where the API allows one, and no fixed waits. Tests wait for the states the API reports. |
| The interface grows into a catalogue | GLineage seen as another catalogue | The screen list above is the scope. New screens need a decision. |

## References

- [RFC 10017 · OAuth 2.0 for Browser-Based Applications](https://www.rfc-editor.org/rfc/rfc10017)
- [oidc-client-ts](https://www.npmjs.com/package/oidc-client-ts)
- [WCAG 2.2](https://www.w3.org/TR/WCAG22/)
- [Phase 2 plan · M10](../GLineage%20Phase%202%20Plan.md#m10--browser-interface), its acceptance criteria and its risks
- [M6 pilot readiness runbook](m6-pilot-readiness.md), for the pilot token issuer and the auth file
- [Stakeholder demonstration in the browser](stakeholder-demo.md) and the [MVP stakeholder demonstration](mvp-stakeholder-demo.md)
