# M10 browser interface · Read and trace GLineage's findings in a browser

From M10, people read GLineage in a browser. They sign in through the enterprise's identity provider, open a report, follow a finding to its evidence and history, and see the graph coloured by finding. The interface also shows M8's contract checks, M9's classification, and the adoption view. The service serves it under `/ui`, from the same container and origin as the API, and every figure it shows comes from the API.

The interface reads, previews and issues reports. Registry commands, events and coverage still come through the CLI and the API, as before.

The [M10 plan](m10-browser-interface-plan.md) records the design and its decisions. The [stakeholder demonstration](stakeholder-demo.md) walks through the interface with the quickstart.

## Run the end-to-end check

The check needs Docker, for a test identity provider, and Node 26.14.0, the version in `ui/.nvmrc`, with the interface built. Start the disposable PostgreSQL service from [development setup](../README.md#development-setup).

```sh
npm --prefix ui ci
npm --prefix ui run build
(cd ui && npx playwright install chromium)
export GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage
uv run --locked --extra server python tools/check_m10.py
```

Add `--pause` to wait for **Enter** before each scene when you show the check to someone. To run it against an image instead of the installed package, set `GLINEAGE_TEST_IMAGE`. The image's containers then join the Docker network in `GLINEAGE_TEST_NETWORK`, which must hold the database `GLINEAGE_TEST_DSN` names. CI runs it this way against the quickstart image and its Compose project.

The check starts a test identity provider, [navikt's mock-oauth2-server](https://github.com/navikt/mock-oauth2-server), and the services it needs, each on its own disposable schema. It seeds them and runs the browser suites in six scenes, then removes everything.

1. **Sign in (AC-24).** A reader, an issuer, an operator and a producer sign in through the identity provider. Each sees only the screens its grants allow. Local sign-in works only with development tokens.
2. **Reports (AC-25, AC-26).** An issued report's figures equal the API's, and its filters change the rows and leave coverage alone. A finding leads to its observations, evidence, agreement revision, coverage interruptions and history. A reissue after a withdrawal leaves the first report as issued.
3. **The graph (AC-27).** Lines are coloured by primary finding, inferred candidates are dashed and uncounted, and a large environment opens as a neighbourhood. The graph is timed on the local reference workload.
4. **Contract views.** The M8 and M9 conformance cases are shown in the browser: schema drift, out-of-scope attributes, classification and adoption.
5. **The demonstration (AC-28).** The stakeholder demonstration's five scenes run in order on a service seeded as the quickstart seeds itself.
6. **The API contract.** Every API exchange the pages made is checked against the OpenAPI contract: a documented operation, declared query parameters and status, and request and response bodies that validate.

Every browser test also fails if a page breaks the Content Security Policy. Each one runs axe's WCAG 2.2 AA rules on every screen it opens and moves by keyboard alone.

## Open the interface

**With the quickstart**, open `http://127.0.0.1:8088/ui/` once `./quickstart` has finished. The **Development sign-in** lists the quickstart's roles. Choose one to sign in as it.

**In a deployment**, open `https://<your GLineage host>/ui/`. People sign in through an identity provider that the auth file trusts, as the next section describes.

The sign-in lasts as long as the page. Tokens stay in memory, never in browser storage, so reloading a page or opening a link in a new tab signs in again and then returns to that page. With the identity provider's session still open, signing in again takes no typing.

## Sign people in through your identity provider

GLineage can trust several token issuers. A deployment keeps the issuer its producers and monitors use, and adds an OpenID Connect provider for people. Each issuer lists its own principals, and people's grants can come from the groups in their tokens.

### The auth file

The issuers form replaces the top-level `issuer`, `audience`, `jwks` and `principals` of the [pilot auth template](../examples/pilot-auth.example.json) with an `issuers` list. A file uses one form or the other.

```json
{
  "mode": "jwt",
  "issuers": [
    {
      "issuer": "https://tokens.pilot.example",
      "audience": "glineage",
      "jwks": {"keys": ["…the pilot issuer's public keys…"]},
      "principals": {
        "pilot-producer": {"permissions": ["ingest:write"], "sourceId": "pilot-source"},
        "pilot-monitor": {"permissions": ["coverage:write"], "sourceId": "pilot-source"}
      }
    },
    {
      "issuer": "https://login.example.com/realms/data",
      "audience": "glineage",
      "jwks": {"keys": ["…the provider's public keys…"]},
      "groupClaim": "groups",
      "groups": {
        "glineage-readers": {"permissions": ["graph:read"]},
        "glineage-issuers": {"permissions": ["report:issue"]},
        "glineage-operators": {"permissions": ["operator:read", "diagnostics:read"]},
        "crm-stewards": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]}
      },
      "principals": {
        "alice@example.com": {"permissions": ["classification:write"]}
      },
      "signIn": {
        "clientId": "glineage-ui",
        "label": "Example sign-in",
        "scope": "openid groups",
        "parameters": {"audience": "glineage"}
      }
    }
  ]
}
```

| Field | Meaning |
| --- | --- |
| `issuer` | The issuer exactly as tokens carry it in `iss`, and the base of its OpenID Connect discovery document. Each issuer may appear once. |
| `audience` | The `aud` a token must carry. |
| `jwks` | The issuer's public signing keys, as a JSON Web Key Set. GLineage reads them at startup. |
| `principals` | Grants by subject. They belong to this issuer: the same subject from another issuer never takes them. |
| `groupClaim` | The claim that holds a token's groups, as a list of names or a single name. Required when `groups` is set. |
| `groups` | Grants by group. A group grant can't name a `sourceId`, because sources bind to a client's subject. |
| `signIn` | Offers this issuer on the sign-in page. `clientId` is the interface's client at the provider. `label` names the button. `scope` defaults to `openid`. `parameters` adds authorization request parameters, such as the `audience` some providers need before they issue a token for GLineage. |

A person's grants are the union of their subject's grants and those of every group they belong to. No group takes grants away. Groups without grants are ignored, and a token left with no grants is refused. GLineage picks the issuer by the token's `iss`, then checks the signature, audience and expiry against that issuer.

### The identity provider

Register the interface with the provider as follows:

- **A public client** with the authorization code flow and PKCE (`S256`), and no client secret. The browser can't keep a secret.
- **The redirect URI** `https://<your GLineage host>/ui/callback`.
- **The web origin** `https://<your GLineage host>`, so the browser may read the provider's discovery document and token endpoint across origins.
- **The access token's audience** must be the `audience` above, and its `groupClaim` must hold the person's groups. Some providers need a scope, a mapper or the `audience` parameter for each.

The browser hashes the PKCE verifier with Web Crypto, which browsers allow only over HTTPS or on a loopback address. Serve GLineage over HTTPS.

Check the auth file before you restart the service. The command prints `auth file OK`, or the field it rejects. The database address isn't used.

```sh
GLINEAGE_DSN=postgresql://unused GLINEAGE_AUTH_FILE=/path/to/auth.json \
  uv run --locked --extra server python -c 'from glineage.api import from_env; from_env(); print("auth file OK")'
```

### Local sign-in

The role picker works only on a development service: with `"mode": "development"` and `GLINEAGE_ENABLE_DEV_TOKENS=1`, and only when the browser addressed the service as `127.0.0.1`, `localhost` or `::1`. It lists the auth file's principals and signs in as the one chosen. A service with development tokens must never be reachable from other machines.

## What each screen shows

Each screen needs one grant, and the navigation shows only the screens a person's grants allow. The API also checks every request, so hiding a screen is for clarity, not control.

| Screen | Grant | Shows |
| --- | --- | --- |
| Reports | `graph:read` | Issued reports, newest first, with their primary findings. A form previews a report for any report end, environment and lookback. |
| Report | `graph:read` | Coverage of endpoints and edges, the low-coverage label, finding counts by code, and the classification list. The rows, filtered by environment and by finding, with each row's primary finding, reason, coverage and classification. Claims that differ are flagged. |
| Edge and findings | `graph:read` | Each finding with its reason, evidence and history. The agreement revision, coverage and its interruptions, observations, cadence and volume checks, schema and attribute checks, classification and claims. Every receipt opens its normalized evidence. |
| Finding history | `graph:read` | Each revision of a finding, with the report that issued or withdrew it |
| Graph | `graph:read` | One environment's endpoints, with one line for each provider and consumer, coloured by its highest-precedence primary finding. Inferred candidates are dashed and uncounted. A table lists every edge. |
| Agreements | `graph:read` | Agreements and their status at a time, and each agreement's revisions with who proposed, activated and closed them |
| Contracts | `graph:read` | Registered contract versions. Each opens the adoption view: the consumers that pin each version at a time, and the changes over a period. |
| Classification | `graph:read` | A dataset's classification, the contracts that give it, every override and the classification list |
| Issue a report | `report:issue` | Issues a report, waiting while projection catches up. An issuer without `graph:read` gets the report's ID. |
| Operations | `operator:read` | Version, projection lag, projector health, ingest counts and each monitor's freshness and invalidations |
| Diagnostics | `diagnostics:read` | A rejected or quarantined submission, with its reason and raw payload, found by its receipt |

Every page has an address, so a link can be shared. Lists load 100 items at a time, with **Show more**.

### The graph

The graph draws one report's environment. Above 40 endpoints, it opens on the endpoint with the most findings. **Widen by one step** and **Narrow by one step** change how far the neighbourhood reaches, and choosing an endpoint centres on it. Add `?limit=` to the address to change the threshold for one view.

On the local reference workload, the graph opens in under 80 ms at p95, against the pilot profile's 2,000 ms report budget. That workload's environments have two or three endpoints. The pilot's workload can be timed the same way with [e2e/timing.spec.ts](../ui/e2e/timing.spec.ts) once the pilot owner agrees it.

## How the interface keeps to the API

- **Figures.** The interface never counts or derives a finding. Reports carry their finding counts, and every screen shows the documents the CLI and API return. The browser tests compare every figure on a screen with the API document it came from.
- **Types.** The interface's API types are generated from the [OpenAPI contract](../contracts/openapi.yaml). The build fails when they are stale.
- **Exchanges.** The browser tests record every API exchange the pages make, and the check holds each one to the contract.

## Security

- **One origin.** The interface and the API share an origin, so the API needs no cross-origin access.
- **Content Security Policy.** Every response under `/ui` carries one. It allows scripts, styles and fonts only from GLineage's origin, images also from `data:`, and connections to GLineage and the trusted issuers' origins. It forbids framing, base changes and posting forms elsewhere. The responses also send `nosniff`, no referrer, and a same-origin opener policy.
- **Tokens in memory.** A script injected into the page couldn't read a token from storage, and closing the tab ends the sign-in. During a redirect, session storage holds only the PKCE verifier's state, never a token.
- **Grants.** The API authorizes every request as it always has.

## Develop the interface

The interface is TypeScript and React in [ui/](../ui), built by Vite. Node is needed only to build it. The runtime is the Python service.

```sh
npm --prefix ui ci            # the exact versions in the lockfile
npm --prefix ui run api-types # after changing contracts/openapi.yaml
npm --prefix ui run build     # checks the API types, type-checks, and builds into src/glineage/ui
```

The built files go to `src/glineage/ui`, which Git ignores. The wheel and the image carry them, and the image's build stage builds them itself. A development install without them serves a page at `/ui` that says how to build them.

To run some of the browser suites, pass their files to the runner, which starts and seeds the same services as the check:

```sh
uv run --locked --extra server python tools/interface_tests.py graph.spec.ts timing.spec.ts
```

## Upgrade

M10 adds no migration and doesn't rebuild the projection. Report reads and previews gain `findingCounts`, which are computed when a report is served, so reports issued earlier have them too. Otherwise the existing paths and documents don't change, and the new reads are additions.

To give people the interface, add an OpenID Connect provider to the auth file as above and restart the service. Until then, the sign-in page says the service has no browser sign-in configured, and the CLI and API work as before.

## Limits and what later milestones add

- **Expired tokens.** The interface doesn't renew a token. When it expires, reads fail until you reload the page, which signs in again.
- **Writes.** From M13, stewards and operators make agreement, contract, classification and discovery writes in the browser, each checked before it is sent, as the [M13 guide](m13-stewardship.md) describes. Events, coverage, corrections, retention and writes that carry a document stay in the CLI and the API.
- **M11** runs the pilot. It measures the interface's page loads against the pilot's targets, has an operator explain a contract finding in the browser, and gathers stewards' feedback to scope later views.
