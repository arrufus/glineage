// Generated from contracts/openapi.yaml by `npm run api-types`. Don't edit by hand.

export interface paths {
    "/healthz": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["serviceLiveness"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/readyz": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["serviceReadiness"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/spec/facets/0-3-0/GLineageFacets.json": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["readFacetSchema"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/spec/facets/0-2-0/GLineageFacets.json": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["readCompatibleFacetSchema"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/spec/facets/0-1-0/GLineageFacets.json": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["readDraftFacetSchema"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/spec/2-0-2/OpenLineage.json": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["readOpenLineageSchema"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/operator/status": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["readOperatorStatus"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/lineage": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** @description Submit an OpenLineage run event. Identical replays return the original receipt. */
        post: operations["ingestRunEvent"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/registry/commands": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["applyRegistryCommand"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/registry/checks": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** @description Check up to 50 registry commands without recording them. The registry runs them in order, through the code that sends them, as if each one before was accepted, inside one transaction that it then rolls back. A check appends nothing and reserves nothing, so a command can still be refused when it is sent. The first refusal ends the check. The route needs a registry write permission, and each command the permission sending it needs. A refusal, including a missing permission, is an outcome in the 200 response. Each command, as it would be sent, keeps the size limit sending has, and the request may be up to eight times that. An accepted command's effect needs graph:read, and a source registration's also needs diagnostics:read. Without them, the outcomes come alone. */
        post: operations["checkRegistryCommands"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/coverage/commands": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["recordCoverageCommand"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/operator/event-corrections": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["correctEvent"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/operator/projection/rebuild": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["rebuildProjection"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/operator/evidence/reduce-raw": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["reduceRawEvidence"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/endpoints": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["listEndpoints"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/edges": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description Confirmed edges in edge order. Filters combine with the environment and with each other. A cursor continues only the query it was issued for. */
        get: operations["listEdges"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/observations": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description Confirmed and inferred observations in event-time order. Filters combine with the environment and with each other, as for edges. */
        get: operations["listObservations"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/projection-diagnostics": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["listProjectionDiagnostics"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/sign-in": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description How a browser can sign in, read before anyone has. It lists each trusted issuer configured for browser sign-in, with what the authorization code flow with PKCE needs, and says whether local sign-in is available. */
        get: operations["readSignInOptions"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/local-sign-in": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description The principals a development service can sign a browser in as. Available only with development tokens, and only when the browser addresses the service as 127.0.0.1, localhost or ::1. */
        get: operations["listLocalPrincipals"];
        put?: never;
        /** @description The local token of one principal, for the quickstart's role picker. The same conditions apply as for the list. The token is the one in the development auth file. */
        post: operations["signInLocally"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/session": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description The signed-in principal and its grants, so an interface can show only what they allow. Any signed-in principal may read its own. Every other request is still authorized on its own. */
        get: operations["readSession"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/agreements": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description Agreements in ID order, each with the revision that decides its status at a time: the one active then, or else the one proposed last. Endpoints follow aliases, as reports show them. */
        get: operations["listAgreements"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/awaiting": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description What awaits the parties named: proposed revisions whose provider belongs to one of them, which only they can activate; revisions they proposed whose provider belongs to another party; and active revisions of their agreements whose validity ends, or whose suspension or termination takes effect, within the window. A revision that a successor supersedes doesn't lapse. The read records nothing. */
        get: operations["readAwaiting"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/neighbourhood": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description One endpoint and the confirmed edges into and out of it, in edge order, for the graph's neighbourhood view. The endpoint follows aliases. */
        get: operations["readNeighbourhood"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/agreements/{agreementId}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["readAgreementHistory"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/evidence/{receiptId}": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                receiptId: components["parameters"]["ReceiptId"];
            };
            cookie?: never;
        };
        get: operations["readNormalizedEvidence"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/contracts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description Registered contract versions with the parsed record their adapter produced at registration. The document itself is readable only by operators. Each filter is exact and optional. */
        get: operations["listContracts"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/consumers": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description The consumer register for one subject: a dataset, with an optional provider; an endpoint, as provider or as consumer; or a contract. Each row is one edge, a provider, a consumer and a dataset, with the agreement that decides it at at, its contract pins, its movement in the period from since to at, the attributes its column evidence shows were read, its classification and its coverage. The rows are the subject's confirmed edges, and the edges an agreement active at at names. Inferred edges come apart, on the first page. Endpoints follow aliases. Rows are in edge order, 100 a page, and count gives them all. A cursor carries its page's at and since. */
        get: operations["readConsumerRegister"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/transfers": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description The external transfer register: every confirmed edge whose provider or consumer is a boundary endpoint, across environments. Each row gives the direction and counterparty, the internal endpoint on the other side, the dataset's classification, the authority for the transfer at at, its movement in the period, and the primary finding from the newest issued report that holds the edge. Outbound rows come first, then the most sensitive, then those with no active agreement, then the most recent movement. 100 a page, and count gives them all. */
        get: operations["readTransferRegister"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/exports/consumers": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description The consumer register for one subject, whole, as a CSV or JSON file, read at one checkpoint. It takes the register's subjects and period. A register of more than 10,000 rows, inferred edges included, is refused with export_too_large. The JSON file is the register's document, unpaged, stamped with the service version and the time it was made. The CSV file lists the inferred edges after the register's rows, with evidence inferred. */
        get: operations["exportConsumerRegister"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/exports/transfers": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description The external transfer register, whole, as a CSV or JSON file, read at one checkpoint. A register of more than 10,000 rows is refused with export_too_large. The JSON file is the register's document, unpaged, stamped with the service version and the time it was made. */
        get: operations["exportTransferRegister"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/impact": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description Who a change to a provider's data would break. The change is some attributes of one dataset, or the difference between two registered versions of a contract: dropped properties and changed physical types break readers, and added properties, newly required ones and changed classifications are listed only. The consumers are the provider's edges for each dataset the old version describes, as the consumer register finds them. A consumer is affected when the period's column evidence shows it read a changed attribute, and unaffected only when every confirmed observation in the period has complete column evidence, none shows a changed attribute and, for a contract change, every name read matches a property of the old version. Otherwise it is unknown, with the reason. Names compare in both directions, so a read of address.city is broken when address is dropped. Consumers list affected first, then unknown, then unaffected, 100 a page. Inferred consumers come apart, on the first page, each unknown. */
        get: operations["readImpact"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/contracts/adoption": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description Who pins which version of one contract at a time, and what changed over a period, read at the checkpoint. A pin is superseded exactly when a report ending at the same time gives that agreement version_lag. The provider follows aliases. */
        get: operations["readContractAdoption"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/classifications": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description One dataset's classification at the checkpoint, with the contracts that describe it, every override recorded for it, and the classification list. Contracts count only from the dataset's provider, which follows aliases. */
        get: operations["readClassification"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/discovery/endpoints": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description Groups of the unregistered endpoints that no alias relinks yet, at the checkpoint, each with the registry commands that would register it, in the order they must be sent. A group holds one kind and one namespace. Names that a registered rule already resolves, because their runs began before it, form an aliases_only group for that rule. Discovery only reads, and its commands carry no command ID and no party. */
        get: operations["discoverEndpoints"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/discovery/scopes": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description Job scopes suggested for a source from the jobs it was refused for with job_out_of_scope, which its registration at the checkpoint still doesn't admit. Each suggestion carries the source's registration with one scope added, because registering a source again replaces its binding. Runs already refused stay refused. */
        get: operations["discoverScopes"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/discovery/agreements": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** @description Drafts a proposal for each undeclared flow of an issued report, given its ID, or of a preview, given the preview's settings. A draft covers one row: one provider, one consumer and one dataset. It reads the confirmed observations the row cites as undeclared, and names the basis of each term it drafts or leaves out. It drafts no purpose. Drafting stores nothing, and only an issued report's drafts can be proposed. */
        post: operations["draftAgreements"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/operator/contract-documents": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description One registered contract document, exactly as registered. Raw reduction does not remove it. */
        get: operations["readContractDocument"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/operator/diagnostics/{receiptId}": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                receiptId: components["parameters"]["ReceiptId"];
            };
            cookie?: never;
        };
        get: operations["readDiagnostic"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/reports/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["previewReport"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/reports": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description Issued reports, newest issued first, each with the finding counts of its stored document. */
        get: operations["listIssuedReports"];
        put?: never;
        post: operations["issueReport"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/reports/{id}": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                id: components["parameters"]["Id"];
            };
            cookie?: never;
        };
        get: operations["readIssuedReport"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/findings/{id}": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                id: components["parameters"]["Id"];
            };
            cookie?: never;
        };
        get: operations["readFindingHistory"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/policies": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description Each registered policy at its newest version, with its registration and every version. With policyId, that policy alone, at policyVersion when given. With environment, the policies that apply to its reports. */
        get: operations["listPolicies"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/policy-checks": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** @description Check a policy against a report, and record nothing. A failing policy is a 200 result. A policy that doesn't apply to the report's environment is refused with 422 policy_not_applicable. Each rule reads the report, and the registrations of the boundary endpoints its rows name, so a check of the same report gives the same result whenever it runs. A preview may be pending until the projection reaches its minimum checkpoint. */
        post: operations["checkPolicy"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/reports/{id}/policies": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                id: components["parameters"]["Id"];
            };
            cookie?: never;
        };
        /** @description An issued report's policy results. For a report a schedule issued, the results its run stored and sent. For any other issued report, the results of every policy that applies to its environment, each at its newest version, checked now. */
        get: operations["readReportPolicies"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/schedules": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description Every schedule at its newest revision, with its next run, its last run, and how many of its runs were missed, failed or late. */
        get: operations["listSchedules"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/schedules/{scheduleId}/runs": {
        parameters: {
            query?: never;
            header?: never;
            path: {
                scheduleId: string;
            };
            cookie?: never;
        };
        /** @description A schedule's runs, newest first, 100 a page. The cursor is the run time the next page starts before. Each issued run summarises its policy results and changes. The report's policies give them in full. */
        get: operations["listScheduleRuns"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/operator/deliveries": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** @description Webhook deliveries, newest first, 100 a page. Each names its target, never the target's URL or secret, and lists its attempts. A pending delivery gives its next attempt. A delivery is delivered on a 2xx response, gone on a 410, and failed once its retries, about three days of them, run out, or when its target isn't configured. */
        get: operations["listWebhookDeliveries"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        OperatorStatus: {
            /** @constant */
            service: "GLineage";
            version: string;
            /** Format: date-time */
            observedAt: string;
            ledgerCheckpoint: components["schemas"]["CheckpointPosition"];
            projectedCheckpoint: components["schemas"]["CheckpointPosition"];
            projectionLag: number;
            projectionGeneration: number;
            projector?: {
                /** @enum {unknown} */
                state: "running" | "failing" | "disabled";
                consecutiveFailures: number;
                lastError: string | null;
                /** Format: date-time */
                failingSince: string | null;
                /** Format: date-time */
                lastSuccess: string | null;
            };
            ingest: {
                accepted: number;
                rejected: number;
            };
            monitoring: {
                scopeId: string;
                sourceId: string;
                endpointId: string;
                /**
                 * @description The coverage the scope's monitor gives while live, as its registration declares it.
                 * @enum {unknown}
                 */
                level: "instrumented" | "harvested";
                /** @enum {unknown} */
                status: "live" | "silent" | "inactive";
                /** Format: date-time */
                latestSignal: string | null;
                /** @description Projected coverage invalidations for the scope, counted by code. A late_delivery names the checkpoint it contradicts, so a monitor that attests only after durable receipts has none. */
                invalidations: {
                    [key: string]: number;
                };
            }[];
        };
        CheckpointPosition: number;
        Receipt: {
            /** Format: uuid */
            receiptId: string;
            checkpoint: components["schemas"]["CheckpointPosition"];
            /** Format: date-time */
            receivedAt: string;
            resourceId?: string;
            revisionId?: string;
        };
        Error: {
            code: string;
            message: string;
            /** Format: uuid */
            receiptId?: string;
            checkpoint?: components["schemas"]["CheckpointPosition"];
            /** @description JSON Pointer for input validation failures. */
            path?: string;
            conflictingAgreementId?: string;
            conflictingRevisionId?: string;
            /**
             * Format: uuid
             * @description The current receipt to correct instead of a stale one.
             */
            currentReceiptId?: string;
        };
        Pending: {
            /** @constant */
            status: "pending";
            checkpoint: components["schemas"]["CheckpointPosition"];
            minCheckpoint: components["schemas"]["CheckpointPosition"];
        };
        RegistryCommand: {
            /** @constant */
            version: 1;
            commandId: string;
            /** @enum {unknown} */
            kind: "register_endpoint" | "register_mapping" | "register_source" | "register_scope" | "close_scope" | "set_alias" | "propose_agreement" | "activate_agreement" | "amend_agreement" | "suspend_agreement" | "terminate_agreement" | "supersede_contract_version" | "register_contract" | "set_classification_scale" | "set_dataset_classification" | "import_agreements" | "register_policy" | "register_schedule" | "close_schedule";
            /** @description Command-specific fields in the M0 contract guide. */
            data: Record<string, never>;
        } & (unknown & unknown & unknown & unknown & unknown & unknown & unknown & unknown & unknown & unknown & unknown & unknown & unknown & unknown & unknown & unknown & unknown);
        /** @description Register an endpoint. The same ID with the same attributes returns a new receipt, and different attributes return endpoint_conflict. Only a boundary has a direction and a counterparty, and it must have both. */
        EndpointRegistration: {
            endpointId: string;
            /** @enum {unknown} */
            endpointType: "application" | "data_store" | "api" | "report" | "model" | "agent" | "boundary";
            environment: string;
            partyId: string;
            /** @default false */
            transit: boolean;
            /** @enum {unknown} */
            direction?: "inbound" | "outbound";
            counterparty?: {
                name: string;
                type: string;
            };
        };
        /** @description Map job or dataset names in one namespace to a registered endpoint. The name is exact, or a prefix ending in *. The latest rule for a namespace and name replaces earlier ones, and the most specific rule resolves a name: an exact name, then the longest prefix. A run keeps the rules it started with, so a rule changes later runs only. */
        MappingRule: {
            /** @enum {unknown} */
            entityKind: "job" | "dataset";
            namespace: string;
            name: string;
            endpointId: string;
            /** @enum {unknown} */
            processingType?: "batch" | "streaming" | "long_running";
            requireDeliveryMarker?: boolean;
        };
        /** @description Relink an endpoint's evidence to a registered endpoint. The source may be an unregistered endpoint that evidence named. An endpoint has at most one alias, and an alias may not create a cycle. */
        EndpointAlias: {
            fromEndpointId: string;
            toEndpointId: string;
        };
        /** @description A registry command's kind and data, without a command ID. The person who sends it adds one. */
        SuggestedCommand: {
            /** @enum {unknown} */
            kind: "register_endpoint" | "register_mapping" | "set_alias" | "register_source";
            data: Record<string, never>;
        };
        RegistryCheck: {
            commands: (components["schemas"]["RegistryCommand"] | components["schemas"]["RegistryCheckBuild"])[];
            /**
             * Format: uuid
             * @description The issued report the write started from. An edge it holds takes its findings from it. Other edges take theirs from the newest issued report that holds them.
             */
            reportId?: string;
        };
        RegistryCheckBuild: {
            kind: string;
            data: Record<string, never>;
            /** @description For a discovery suggestion, the checkpoint it was read at. For a source registration the CLI builds, the time it was built. */
            basis?: components["schemas"]["CheckpointPosition"] | string;
        };
        RegistryCheckResult: {
            /** @description The materialized checkpoint the effects were read at. */
            checkpoint: components["schemas"]["CheckpointPosition"];
            /** @description The ledger position the commands were checked after. */
            ledgerHead: components["schemas"]["CheckpointPosition"];
            outcomes: components["schemas"]["RegistryCheckOutcome"][];
        };
        RegistryCheckOutcome: {
            /** @description The command document to send, unchanged: the one given, or the one built. Built commands carry the ID the CLI gives them, so sending the document twice, or sending the CLI's flag form of the same write, returns the first receipt. */
            command: Record<string, never>;
            /**
             * @description not_checked follows a refusal, which ends the check.
             * @enum {unknown}
             */
            outcome: "accepted" | "already_recorded" | "refused" | "not_checked";
            /** @description For already_recorded, the receipt sending the command returned. */
            receipt?: components["schemas"]["Receipt"];
            /** @description For refused, the status and error sending the command would return. */
            refusal?: components["schemas"]["Error"] & {
                status: number;
            };
            effect?: components["schemas"]["RegistryCheckEffect"];
        };
        /** @description What an accepted command would change. An agreement command shows the revision it concerns, the revisions it closes and the edges from its provider to its consumer that a selector matches, after aliases. A supersession shows the revisions in force or awaiting activation that pin the version, which reports then show with version_lag. A classification override shows the dataset's override and the edges that carry the dataset. A mapping or an alias shows the unregistered endpoints it resolves, and a source registration the refused jobs it admits that the registration before it did not. Lists stop at 200 items, and each list's count gives its full length. Commands with nothing more to show than the registry records carry no effect. */
        RegistryCheckEffect: {
            revision?: {
                agreementId: string;
                revisionId: string;
                /** @enum {unknown} */
                status: "proposed" | "scheduled" | "active" | "suspended" | "terminated" | "superseded" | "expired";
                /** Format: date-time */
                effectiveFrom?: string;
                /** Format: date-time */
                effectiveTo?: string;
            };
            closes?: {
                agreementId: string;
                revisionId: string;
                /** @enum {unknown} */
                status: "superseded" | "suspended" | "terminated";
                /** Format: date-time */
                effectiveAt: string;
            }[];
            pinnedBy?: {
                agreementId: string;
                revisionId: string;
                /** @enum {unknown} */
                status: "proposed" | "scheduled" | "active";
            }[];
            dataset?: components["schemas"]["Dataset"];
            override?: {
                before: string | null;
                after: string | null;
            };
            endpoints?: {
                endpointId: string;
                /**
                 * @description mapped: the endpoint's later runs resolve to toEndpointId. relinked: its evidence resolves to toEndpointId from now on.
                 * @enum {unknown}
                 */
                change: "mapped" | "relinked";
                toEndpointId: string;
            }[];
            endpointCount?: number;
            edges?: components["schemas"]["RegistryCheckEdge"][];
            edgeCount?: number;
            admits?: {
                namespace: string;
                name: string;
                refused: number;
                /** Format: date-time */
                firstRefusedAt: string;
                /** Format: date-time */
                lastRefusedAt: string;
            }[];
            admitCount?: number;
        };
        /** @description An edge with its current findings, from the newest of the 20 newest issued reports of its environments that holds it, or from the report the write started from. An edge none of them holds has a null report. */
        RegistryCheckEdge: {
            edge: components["schemas"]["Edge"];
            report: {
                /** Format: uuid */
                reportId: string;
                /** Format: date-time */
                reportEnd: string;
                /** Format: date-time */
                issuedAt: string;
            } | null;
            primary?: components["schemas"]["FindingCode"] | null;
            findings?: components["schemas"]["FindingCode"][];
            activeAgreement?: components["schemas"]["AgreementReference"] | null;
            pendingProposals?: components["schemas"]["PendingProposal"][];
            /** @description For a classification override, the dataset's classification under the edge's provider. */
            classification?: {
                before: components["schemas"]["CheckClassification"];
                after: components["schemas"]["CheckClassification"];
            };
        };
        CheckClassification: {
            label?: string;
            rank: number;
            onList?: boolean;
            /** @enum {unknown} */
            source: "override" | "contract" | "none";
        };
        EndpointGroups: {
            checkpoint: components["schemas"]["CheckpointPosition"];
            split: number;
            groups: components["schemas"]["EndpointGroup"][];
        };
        /** @description One kind and namespace of unregistered endpoints. A suggested group proposes an endpoint, a mapping and an alias for each member. An aliases_only group proposes only aliases, to the endpoint of the registered rule that resolves its names now. A flagged group needs a decision first: several_environments means sources in more than one environment saw its names, so the endpoint's environment must be chosen. */
        EndpointGroup: {
            /** @description Stable while the group's kind, namespace and selector are. */
            groupId: string;
            /** @enum {unknown} */
            status: "suggested" | "aliases_only" | "flagged";
            reason?: {
                /** @enum {unknown} */
                code: "several_environments";
                message: string;
            };
            /** @enum {unknown} */
            entityKind: "job" | "dataset";
            namespace: string;
            selector: string;
            environments: string[];
            /** @description The suggested endpoint, or for aliases_only the registered one. A flagged group has no environment. */
            endpoint: {
                endpointId: string;
                endpointType?: string;
                environment?: string;
                partyId?: string;
                registered: boolean;
            };
            members: {
                endpointId: string;
                name: string;
                environment: string;
                edges: number;
                observations: number;
                /** Format: date-time */
                firstEventTime?: string;
                /** Format: date-time */
                lastEventTime?: string;
            }[];
            commands: components["schemas"]["SuggestedCommand"][];
        };
        ScopeSuggestions: {
            checkpoint: components["schemas"]["CheckpointPosition"];
            sourceId: string;
            split: number;
            registration: {
                data: components["schemas"]["SourceRegistration"];
                receipt: components["schemas"]["Receipt"];
            };
            suggestions: {
                groupId: string;
                /** @constant */
                status: "suggested";
                namespace: string;
                selector: string;
                jobs: {
                    name: string;
                    refused: number;
                    /** Format: date-time */
                    firstRefusedAt: string;
                    /** Format: date-time */
                    lastRefusedAt: string;
                }[];
                commands: components["schemas"]["SuggestedCommand"][];
            }[];
        };
        /** @description Give either reportId or preview. */
        DraftRequest: {
            /** Format: uuid */
            reportId?: string;
            preview?: components["schemas"]["ReportRequest"];
            draftIds?: string[];
            /** @description For a preview that gives none of its own, the preview's minimum checkpoint too. */
            minCheckpoint?: components["schemas"]["CheckpointPosition"];
        };
        AgreementDrafts: {
            checkpoint: components["schemas"]["CheckpointPosition"];
            /**
             * Format: uuid
             * @description The issued report drafted from.
             */
            reportId?: string;
            /** @description The preview's request, when drafted from a preview. */
            request?: Record<string, never>;
            /** Format: date-time */
            reportEnd: string;
            reportCheckpoint: components["schemas"]["CheckpointPosition"];
            ruleVersion: string;
            /** @description Whether a proposal can cite these drafts as its origin, which only an issued report's can. */
            proposable: boolean;
            drafts: components["schemas"]["AgreementDraft"][];
        };
        AgreementDraft: {
            /** @description Derived from the row's edge, so every report gives one edge the same ID. */
            draftId: string;
            edge: components["schemas"]["Edge"];
            /** @description The provider endpoint's party, which alone can activate the proposal. Null when unregistered. */
            providerPartyId: components["schemas"]["AgreementParty"];
            /** @description The consumer endpoint's party. Either party may propose. Null when unregistered. */
            consumerPartyId: components["schemas"]["AgreementParty"];
            /** @description The observations the row cites as undeclared. */
            observations: number;
            /** @description The drafted terms of a propose_agreement command, without a purpose, which a person writes. The agreement ID comes from the edge and the revision ID from the terms. */
            proposal: Record<string, never>;
            /** @description The basis of each term, drafted or left out. */
            terms: {
                [key: string]: components["schemas"]["DraftTerm"];
            };
        };
        DraftTerm: {
            /** @enum {unknown} */
            status: "drafted" | "left_out";
            /** @enum {unknown} */
            basis?: "edge" | "earliest_observation" | "median_gap" | "delivery_measurements" | "describing_contracts";
            /** @enum {unknown} */
            reasonCode?: "too_few_deliveries" | "too_few_measurements" | "no_column_evidence" | "no_describing_contract" | "written_by_a_person";
            /** @description How many deliveries or measurements a term needs. */
            minimum?: number;
            deliveries?: number;
            gaps?: number;
            medianSeconds?: number;
            maximumSeconds?: number;
            /** @description The report's default tolerance, which applies when it is checked. */
            tolerance?: number;
            gapsOutsideTolerance?: {
                interval: components["schemas"]["Interval"];
                elapsedSeconds: number;
            }[];
            measurements?: number;
            /** @description Measurements on an interval or cumulative basis, which don't count. */
            otherBases?: number;
            measurementReceipts?: string[];
            bases?: ("columnLineage" | "inputSchema")[];
            /** @description Observations without column evidence. */
            observationsWithout?: number;
            lineageIncomplete?: boolean;
            attributes?: {
                name: string;
                evidenceReceipts: string[];
            }[];
            /** @description The contracts that describe the dataset, as the row's classification lists them. */
            contracts?: Record<string, never>[];
            evidenceReceipts?: string[];
        };
        /** @description Where a proposal came from. A client sends only an evidence origin, which cites an issued report's draft. Agreement reads add draft, the registry's own draft for the origin, and report rows leave it out. An import origin names the document's format, identity, digest and item, the status the document gave, and whether the document or GLineage chose the contract version. */
        AgreementOrigin: {
            /** @enum {unknown} */
            kind: "evidence" | "import";
            /** Format: uuid */
            reportId?: string;
            draftId?: string;
            draft?: {
                proposal: Record<string, never>;
                terms: Record<string, never>;
            };
            /** @enum {unknown} */
            format?: "DUAS" | "ODPS";
            formatVersion?: string;
            document?: {
                id: string;
                version?: string;
            };
            digest?: string;
            item?: components["schemas"]["ImportItem"];
            /** @description The status the document gave. It activates nothing. */
            status?: string;
            /**
             * @description document when the item named a registered version, newest_registered when GLineage pinned the newest registered version that the provider registered under the item's contract ID.
             * @enum {unknown}
             */
            contractPin?: "document" | "newest_registered";
            /** Format: uuid */
            importReceiptId?: string;
        };
        /** @description A Data Usage Agreement Specification 0.0.1 document, or an Open Data Product Standard v1.0.0 or v1.1.0 document, to propose as agreements for one consumer. The document is validated against the vendored schema of the version it names. A usage agreement whose consumer is a person, and a data product that lists team members, are refused before anything is stored. */
        AgreementImport: {
            /** @enum {unknown} */
            format: "DUAS" | "ODPS";
            consumerId: string;
            /** @enum {unknown} */
            mediaType: "application/json" | "application/yaml";
            document: string;
            digest?: string;
            /** @description For items whose document gives none. */
            purpose?: string;
            /** @description With selectors, for a usage agreement that cites no registered contract. */
            providerId?: string;
            selectors?: components["schemas"]["Dataset"][];
        };
        /** @description A usage agreement, by its ID, or a data product's input port, by its name. */
        ImportItem: {
            agreement?: string;
            inputPort?: string;
        };
        /** @description The import's receipt, a receipt for each proposal, and the items that propose nothing, each with its reason. Importing the same document again, under any command ID, returns this result unchanged. */
        ImportReceipt: components["schemas"]["Receipt"] & {
            proposals: (components["schemas"]["Receipt"] & {
                item: components["schemas"]["ImportItem"];
            })[];
            notProposed: {
                item: components["schemas"]["ImportItem"];
                /** @enum {unknown} */
                reasonCode: "rejected" | "deprecated_port" | "no_contract_cited" | "contract_not_registered" | "several_providers" | "several_contract_types" | "no_matchable_dataset" | "no_purpose";
                reason: string;
            }[];
        };
        /** @description A proposed revision, never activated, whose selectors cover an undeclared row's dataset. */
        PendingProposal: {
            agreementId: string;
            revisionId: string;
            /** Format: uuid */
            proposalReceiptId: string;
            /** Format: date-time */
            proposedAt: string;
            partyIds: string[];
            origin?: components["schemas"]["AgreementOrigin"];
        };
        /** @description Bind a producer source to the jobs it may report. Registering a source again replaces its binding. */
        SourceRegistration: {
            sourceId: string;
            environment: string;
            jobScopes: components["schemas"]["Dataset"][];
            jobEndpointIds?: string[];
            delegatedEndpointIds?: string[];
            /**
             * @description Set only for an integration whose input schema facets list just the columns a job read. Its input schemas then count as the attributes read where a run has no column lineage, and they can't show a missing attribute. Reports read the registration as of their checkpoint, so a change applies to later reports.
             * @default false
             */
            inputSchemaShowsColumnsRead: boolean;
        };
        /** @description A classification label. Labels compare case-insensitively after trimming, and are shown as written. */
        ClassificationLabel: string;
        /** @description The classification labels, lowest first, which reports rank datasets by. Needs classification:write. A later list replaces this one, and reports read the list as of their checkpoint. */
        ClassificationScale: {
            /** @description Each label may appear once, ignoring case and surrounding spaces. */
            labels: components["schemas"]["ClassificationLabel"][];
            reason: string;
        };
        /** @description Override one dataset's classification, whatever its contracts say. Needs classification:write. A later override for the same dataset replaces this one. A null classification clears the override, and clearing a dataset without one is refused with classification_override_not_found. */
        DatasetClassification: {
            namespace: string;
            name: string;
            classification: components["schemas"]["ClassificationLabel"] | null;
            reason: string;
        };
        ContractPin: {
            version?: string;
            versionRange?: {
                min: string;
                max: string;
            };
        };
        ContractAdoption: {
            checkpoint: components["schemas"]["CheckpointPosition"];
            contract: {
                providerId: string;
                /** @description The provider endpoint's party, which alone can supersede a version. Null when unregistered. */
                providerPartyId: components["schemas"]["AgreementParty"];
                type: string;
                id: string;
            };
            /** Format: date-time */
            at: string;
            /** Format: date-time */
            since: string;
            /** @description Newest first, by Semantic Versioning precedence when every version is one and otherwise by registration. */
            registeredVersions: string[];
            /** @description The supersessions effective by at. */
            supersededVersions: {
                version: string;
                /** Format: date-time */
                effectiveAt: string;
                /** Format: uuid */
                receiptId: string;
            }[];
            /** @description Each contract reference on an agreement revision active at at. */
            consumers: {
                consumerId: string;
                agreement: components["schemas"]["AgreementReference"];
                pin: components["schemas"]["ContractPin"];
                /** @description The registered versions the pin covers. */
                registeredVersions: string[];
                /**
                 * @description superseded when a literal pin's version is superseded by at, unregistered when it is not registered, current otherwise, and range for a version range.
                 * @enum {unknown}
                 */
                status: "current" | "superseded" | "unregistered" | "range";
                supersession?: {
                    /** Format: date-time */
                    effectiveAt: string;
                    /** Format: uuid */
                    receiptId: string;
                };
                /** @description The versions a range covers that are superseded by at. */
                supersededVersions?: string[];
                versionLag: boolean;
                /** @description Confirmed observations the revision covered in the period. */
                movement: {
                    observations: number;
                    /** Format: date-time */
                    latestEventTime?: string;
                    /** @description The versions of this contract that emitters claimed. */
                    claimedVersions: string[];
                };
            }[];
            /** @description Changes after since and up to at, in time order. An amendment that keeps the pin is not a change. */
            changes: {
                /** Format: date-time */
                at: string;
                /** @enum {unknown} */
                change: "started" | "amended" | "ended" | "superseded";
                consumerId?: string;
                agreement?: components["schemas"]["AgreementReference"];
                pins?: components["schemas"]["ContractPin"][];
                previous?: {
                    revisionId: string;
                    pins: components["schemas"]["ContractPin"][];
                };
                version?: string;
                /** Format: uuid */
                receiptId?: string;
            }[];
        };
        ClassificationProvenance: {
            /** Format: uuid */
            receiptId: string;
            checkpoint: components["schemas"]["CheckpointPosition"];
            /** Format: date-time */
            receivedAt: string;
            /** @description The principal that sent the command. */
            subject: string;
            reason: string;
        };
        ClassificationOverride: components["schemas"]["ClassificationProvenance"] & {
            /** @description The label the override set, or null where it cleared the override. */
            classification: string | null;
        };
        /** @description A dataset's classification at a checkpoint. An override comes first. Otherwise the label is the highest-ranked one among the provider's contracts that describe the dataset, each at its newest version that does. A contract dataset's label is the highest-ranked label among its properties. */
        Classification: {
            /** @description Absent when the dataset is unclassified. */
            label?: string;
            /** @description The label's position on the classification list, counting from 1. A label off the list ranks one above the list. An unclassified dataset ranks 0. */
            rank: number;
            onList?: boolean;
            /** @enum {unknown} */
            source: "override" | "contract" | "none";
            override?: components["schemas"]["ClassificationOverride"];
            contracts?: {
                type: string;
                id: string;
                version: string;
                /** Format: uuid */
                receiptId: string;
                dataset: string;
                /** @enum {unknown} */
                join: "mapping" | "derived";
                /** @description Absent when no property of the contract dataset is classified. */
                label?: string;
                /** @description The properties that carry the label. */
                properties?: components["schemas"]["AttributePath"][];
            }[];
        };
        /** @description The classification list, lowest first, and the command that set it. */
        ClassificationScaleRecord: components["schemas"]["ClassificationProvenance"] & {
            labels: string[];
        };
        /** @description A classification that an observation's event claimed for the dataset, checked against the dataset's classification. A claim never changes the classification. */
        ClassificationClaim: {
            /** Format: date-time */
            eventTime: string;
            /** Format: uuid */
            runId: string;
            /** @description The claimed label, as the tag gave it. */
            label: string;
            /** Format: uuid */
            receiptId: string;
            /** @description The tag's source, such as USER or INTEGRATION. */
            source?: string;
            /**
             * @description unverifiable when the dataset is unclassified.
             * @enum {unknown}
             */
            status: "matches" | "differs" | "unverifiable";
            /** @description The label the claim was checked against. */
            classification?: string;
        };
        ClassificationRead: {
            checkpoint: components["schemas"]["CheckpointPosition"];
            providerId: string;
            dataset: components["schemas"]["Dataset"];
            classification: components["schemas"]["Classification"];
            /** @description Every override and clearing recorded for the dataset by the checkpoint, oldest first. */
            overrides: components["schemas"]["ClassificationOverride"][];
            scale?: components["schemas"]["ClassificationScaleRecord"];
        };
        AgreementProposal: {
            agreementId: string;
            revisionId: string;
            providerId: string;
            consumerId: string;
            purpose: string;
            selectors: components["schemas"]["Dataset"][];
            /** Format: date-time */
            validFrom: string;
            /** Format: date-time */
            validTo?: string | null;
            cadenceSeconds?: number | null;
            cadenceTolerance?: number | null;
            permittedAttributes?: string[];
            volumeLimits?: {
                /** @enum {unknown} */
                unit: "rows" | "bytes";
                /** @enum {unknown} */
                basis: "delivery" | "interval";
                min: number;
                max: number;
                tolerance?: number | null;
            } | null;
            contractRefs?: ({
                type: string;
                id: string;
                version?: string;
                /** @description Closed interval using Semantic Versioning precedence. */
                versionRange?: {
                    min: string;
                    max: string;
                };
                location?: string;
                digest?: string;
                /** @description Join a contract dataset to the OpenLineage dataset producers emit, where the contract does not say it or says it differently. Each mapping must name a dataset the agreement's selectors cover, and each contract dataset can be mapped once. When a version the reference covers is registered, the contract dataset must exist in one of them. */
                datasets?: {
                    contractDataset: string;
                    namespace: string;
                    name: string;
                }[];
            } & (unknown | unknown))[];
            /** @description The issued report's draft this proposal came from. The registry drafts again, refuses with 422 draft_not_found when the report has no undeclared flow for the draft, and keeps its own draft. */
            origin?: {
                /** @enum {unknown} */
                kind: "evidence";
                reportId: string;
                draftId: string;
            };
        };
        AgreementTransition: {
            agreementId: string;
            revisionId: string;
            /** Format: date-time */
            effectiveAt?: string | null;
        };
        CoverageCommand: {
            commandId: string;
            /** @enum {unknown} */
            kind: "heartbeat" | "checkpoint" | "gap" | "repair";
            scopeId: string;
            /**
             * Format: date-time
             * @description Heartbeat event time. Defaults to receipt time.
             */
            observedAt?: string;
            interval?: components["schemas"]["Interval"];
            /** Format: uuid */
            supersedesReceiptId?: string;
            reason?: string;
        } & (unknown & unknown & unknown & unknown & unknown);
        MonitoringScope: {
            scopeId: string;
            sourceId: string;
            endpointId: string;
            /** @enum {unknown} */
            direction: "inbound" | "outbound";
            dataset: components["schemas"]["Dataset"];
            counterpartyEndpointIds?: string[];
            /** @constant */
            allCounterparties?: true;
            /** Format: date-time */
            effectiveFrom: string;
            /** Format: date-time */
            effectiveTo?: string;
            heartbeatSeconds?: number;
            /**
             * @description The level the scope's checkpoints attest. A harvester's scope is harvested. Omitted means instrumented.
             * @enum {unknown}
             */
            coverageLevel?: "instrumented" | "harvested";
        } & (unknown | unknown);
        EventCorrection: {
            commandId: string;
            /** Format: uuid */
            supersedesReceiptId: string;
            reason: string;
            /** @enum {unknown} */
            action: "replace" | "withdraw";
            replacement?: components["schemas"]["RunEvent"];
        };
        Interval: {
            /** Format: date-time */
            start: string;
            /** Format: date-time */
            end: string;
        };
        Dataset: {
            namespace: string;
            name: string;
        };
        Endpoint: {
            endpointId: string;
            environment: string;
            registered: boolean;
        };
        Edge: {
            providerId: string;
            consumerId: string;
            dataset: components["schemas"]["Dataset"];
            providerEnvironment?: string;
            consumerEnvironment?: string;
        };
        Observation: {
            edge: components["schemas"]["Edge"];
            /** Format: date-time */
            eventTime: string;
            /** Format: date-time */
            receivedAt: string;
            /** @enum {unknown} */
            strength: "confirmed" | "inferred";
            receipts: string[];
            deliveredForms?: Record<string, never>[];
            /** @description The provenance of each dataset the observation shares. A dataset whose event carried a tag with the key classification, for the whole dataset, lists it in classificationClaims with its receipt. */
            originDatasets?: Record<string, never>[];
            transitPaths?: Record<string, never>[];
            reportedPeriods?: components["schemas"]["Interval"][];
            rowCount?: number;
            /** @description The reads a summary of its reported period counts, from a harvester or an application's read summary. The share facet carries it, from facet schema 0-3-0. */
            readCount?: number;
            columnEvidence?: components["schemas"]["ColumnEvidence"];
            /** @description On a report's inferred candidates, the classification of the candidate's dataset. */
            classification?: components["schemas"]["Classification"];
        };
        /** @description The attributes of the provider's dataset that the run's column lineage shows moved: read by the consumer's job, written by the provider's job, or traced back through each transit leg. Absent when the run reports no column lineage. Each dataset in originDatasets that kept a schema facet names it in schemaReceiptId. */
        ColumnEvidence: {
            attributes: {
                name: string;
                /** @description The lineage transformation types, such as DIRECT and INDIRECT. */
                transformations: string[];
                receipts: string[];
            }[];
            /**
             * @description The run reports column lineage, but none of it names the dataset.
             * @constant
             */
            lineageOmitsDataset?: true;
            /**
             * @description A transit leg has no field-level lineage for a field it delivered.
             * @constant
             */
            lineageIncomplete?: true;
        };
        ProjectionDiagnostic: {
            /** @description run_projection_failed marks a run excluded from the graph until its evidence is corrected. */
            code: string;
            error?: string;
            sourceId: string;
            /** Format: uuid */
            runId: string;
            jobEndpointId: string;
            /** Format: date-time */
            eventTime: string;
            receipts: string[];
        };
        ContractIdentity: {
            providerId: string;
            type: string;
            id: string;
            version: string;
            /** @enum {unknown} */
            mediaType: "application/json" | "application/yaml";
            digest: string;
            receipt: components["schemas"]["Receipt"];
        };
        RegisteredContract: components["schemas"]["ContractIdentity"] & {
            parsed: components["schemas"]["ParsedContract"];
        };
        /** @description What the contract's adapter produced at registration. Projection and replay never parse again. */
        ParsedContract: {
            adapter: {
                name: string;
                version: string;
            };
            format: {
                type: string;
                version: string;
            };
            contract: {
                id: string;
                version: string;
            };
            datasets: {
                name: string;
                physicalName?: string;
                identities: {
                    server?: string;
                    namespace: string;
                    name: string;
                }[];
                unjoined: {
                    server: string;
                    reason: string;
                }[];
                properties: {
                    path: string[];
                    name: string;
                    logicalType?: string;
                    physicalType?: string;
                    required: boolean;
                    classification?: string;
                }[];
            }[];
        };
        Session: {
            subject: string;
            /** @description What the token calls the person, from its name or preferred_username claim, for display. Absent when the token gives neither, as for machine clients. */
            name?: string;
            permissions: string[];
            partyIds: string[];
            sourceId?: string;
            /** @description Whether the service runs with local development tokens. */
            developmentSignIn: boolean;
        };
        /** @description How many rows and agreement-level results list each finding code, and how many have it as their primary. Computed when a report is served, never stored, and for the whole report whatever finding filter applies. */
        FindingCounts: {
            rows: number;
            agreementResults: number;
            withoutFinding: number;
            byCode: {
                [key: string]: number;
            };
            byPrimary: {
                [key: string]: number;
            };
        };
        IssuedReportSummary: {
            /** Format: uuid */
            reportId: string;
            /** Format: date-time */
            reportEnd: string;
            environment: string;
            request: components["schemas"]["ReportRequest"];
            ruleVersion: string;
            checkpoint: components["schemas"]["CheckpointPosition"];
            /** Format: date-time */
            issuedAt: string;
            /** @description The principal that issued the report. */
            issuedBy: string;
            findingCounts: components["schemas"]["FindingCounts"];
        };
        Page: {
            checkpoint: components["schemas"]["CheckpointPosition"];
            items: unknown[];
            cursor?: string;
        };
        /** @description An endpoint's record in the graph, with its party. */
        RegisterEndpoint: {
            endpointId: string;
            environment: string | null;
            registered: boolean;
            endpointType?: string;
            partyId?: string;
            transit?: boolean;
            /** @enum {unknown} */
            direction?: "inbound" | "outbound";
            counterparty?: {
                name: string;
                type: string;
            };
        };
        /** @description The revision that decides an edge at a time: the one active then, else the one that lapsed last, else the next scheduled. A proposal that awaits activation decides nothing. */
        RegisterAgreement: {
            agreementId: string;
            revisionId: string;
            /** @enum {unknown} */
            status: "proposed" | "scheduled" | "active" | "suspended" | "terminated" | "expired" | "superseded";
            purpose: string;
            /** Format: date-time */
            validFrom: string;
            /** Format: date-time */
            validTo?: string;
            /** Format: date-time */
            effectiveFrom?: string;
            /** Format: date-time */
            effectiveTo?: string;
            /** Format: uuid */
            proposalReceiptId: string;
            /** Format: uuid */
            activationReceiptId?: string;
            permittedAttributes?: string[];
            origin?: components["schemas"]["AgreementOrigin"];
        };
        /** @description A contract reference on the deciding revision. A literal pin is current, superseded by at, or names a version nobody registered. A range lists the registered versions it covers. A reference to a contract with no registered version, such as a data sharing agreement, is cited by reference. */
        RegisterContractPin: {
            type: string;
            id: string;
            version?: string;
            versionRange?: {
                min: string;
                max: string;
            };
            location?: string;
            digest?: string;
            /** @enum {unknown} */
            status: "current" | "superseded" | "unregistered" | "range" | "by_reference";
            /** @description The registered versions the pin covers, newest first. */
            registeredVersions: string[];
            supersession?: {
                /** Format: date-time */
                effectiveAt: string;
                /** Format: uuid */
                receiptId: string;
            };
            supersededVersions?: string[];
        };
        /** @description Confirmed movement. The first and last observation come from all retained history before at, and the rest from the period. Cadence is the median gap between distinct delivery times and volume the range of delivery measurements, as drafts measure them, shown with the counts they rest on however few. */
        RegisterMovement: {
            /** Format: date-time */
            firstEventTime?: string;
            /** Format: date-time */
            lastEventTime?: string;
            observations: number;
            cadence: {
                deliveries: number;
                gaps: number;
                medianSeconds?: number;
            };
            volume: {
                measurements: number;
                otherBases: number;
                /** @enum {unknown} */
                unit?: "rows" | "bytes";
                min?: number;
                max?: number;
            };
        };
        /** @description The attributes the period's column evidence shows were read, each with its last read and its bases, and how many of the period's observations had complete evidence, evidence that may not show every attribute, or none. */
        AttributesRead: {
            read: {
                name: string;
                /** Format: date-time */
                lastRead: string;
                bases: ("columnLineage" | "inputSchema")[];
            }[];
            observations: {
                total: number;
                complete: number;
                lineageIncomplete: number;
                lineageOmitsDataset: number;
                noColumnEvidence: number;
            };
        };
        RegisterRow: {
            edge: components["schemas"]["Edge"];
            provider: components["schemas"]["RegisterEndpoint"] | null;
            consumer: components["schemas"]["RegisterEndpoint"] | null;
            agreement: components["schemas"]["RegisterAgreement"] | null;
            /** @description Proposals that await activation, listed when no revision is active at at. */
            pendingProposals?: components["schemas"]["PendingProposal"][];
            contractPins: components["schemas"]["RegisterContractPin"][];
            movement: components["schemas"]["RegisterMovement"];
            attributes: components["schemas"]["AttributesRead"];
            classification: components["schemas"]["Classification"];
            coverage: components["schemas"]["EdgeCoverage"];
            /** @description The transit endpoints the edge's paths passed through. */
            transitEndpointIds?: string[];
            /**
             * @description Confirmed when the edge moved before at, and declared when only an active agreement names it.
             * @enum {unknown}
             */
            evidence: "confirmed" | "declared";
        };
        /** @description An edge that inferred observations alone show, listed apart because a hand-off only could have reached it. */
        InferredEdge: {
            edge: components["schemas"]["Edge"];
            /** @description Inferred observations in the period. */
            observations: number;
            /** Format: date-time */
            lastEventTime: string;
            reasons: string[];
            classification: components["schemas"]["Classification"];
            transitEndpointIds?: string[];
        };
        /** @description The change to one contract dataset from fromVersion to toVersion, and the datasets it describes. */
        ContractChange: {
            contractDataset: string;
            datasets: components["schemas"]["Dataset"][];
            /** @constant */
            addedInToVersion?: true;
            /** @constant */
            droppedInToVersion?: true;
            breaking: {
                /** @description The outermost of each dropped structure. */
                dropped?: components["schemas"]["AttributePath"][];
                retyped?: {
                    path: components["schemas"]["AttributePath"];
                    from: string;
                    to: string;
                }[];
            };
            listed: {
                added?: components["schemas"]["AttributePath"][];
                newlyRequired?: components["schemas"]["AttributePath"][];
                classificationChanged?: {
                    path: components["schemas"]["AttributePath"];
                    from: string | null;
                    to: string | null;
                }[];
                /** @description Properties only one version gives a physical type, which can't be compared. */
                typeUnchecked?: components["schemas"]["AttributePath"][];
            };
        };
        /**
         * @description Whether the active agreement permits reading the attribute: it lists it or a structure above it, it lists other attributes, it lists none and so restricts none, or no agreement is active.
         * @enum {unknown}
         */
        AttributePermission: "permitted" | "not_permitted" | "unrestricted" | "no_agreement";
        ImpactedConsumer: {
            edge: components["schemas"]["Edge"];
            /** @enum {unknown} */
            evidence: "confirmed" | "declared";
            /** @enum {unknown} */
            status: "affected" | "unknown" | "unaffected";
            /**
             * @description Why the consumer is unknown.
             * @enum {unknown}
             */
            reasonCode?: "no_observations" | "no_column_evidence" | "lineage_omits_dataset" | "lineage_incomplete" | "unmatched_names";
            /** @description Names read that match no property of fromVersion. */
            unmatchedNames?: string[];
            /** @description Every attribute name the period's column evidence shows the consumer read. */
            readNames: string[];
            affectedAttributes?: {
                attribute: string;
                reads: string[];
                /** Format: date-time */
                lastRead: string;
                permission: components["schemas"]["AttributePermission"];
            }[];
            /** @description For an unknown consumer, whether its agreement permits reading each changed attribute. */
            permissions?: {
                attribute: string;
                permission: components["schemas"]["AttributePermission"];
            }[];
            agreement: components["schemas"]["RegisterAgreement"] | null;
            /** @description For a contract change, whether the active agreement's pins to the contract admit toVersion. */
            pin?: {
                /** @enum {unknown} */
                admits: "pinned" | "in_range" | "not_admitted" | "no_pin";
                pins: {
                    version?: string;
                    versionRange?: {
                        min: string;
                        max: string;
                    };
                    /** @enum {unknown} */
                    admits: "pinned" | "in_range" | "not_admitted";
                }[];
            };
            observations: components["schemas"]["AttributesRead"]["observations"];
            transitEndpointIds?: string[];
        };
        Impact: {
            checkpoint: components["schemas"]["CheckpointPosition"];
            /** Format: date-time */
            at: string;
            /** Format: date-time */
            since: string;
            change: {
                /** @enum {unknown} */
                kind: "attributes" | "contract";
                providerId: string;
                dataset?: components["schemas"]["Dataset"];
                attributes?: string[];
                type?: string;
                id?: string;
                fromVersion?: string;
                toVersion?: string;
                datasets?: components["schemas"]["ContractChange"][];
            };
            counts: {
                affected: number;
                unaffected: number;
                unknown: number;
                inferred: number;
            };
            count: number;
            consumers: components["schemas"]["ImpactedConsumer"][];
            cursor?: string;
            inferred?: (components["schemas"]["InferredEdge"] & {
                /** @constant */
                status: "unknown";
                /** @constant */
                reasonCode: "inferred";
            })[];
        };
        Transfer: {
            /** @enum {unknown} */
            direction: "inbound" | "outbound";
            counterparty: {
                name: string;
                type: string;
            };
            boundary: components["schemas"]["RegisterEndpoint"];
            internal: components["schemas"]["RegisterEndpoint"] | null;
            edge: components["schemas"]["Edge"];
            classification: components["schemas"]["Classification"];
            authority: {
                agreement: components["schemas"]["RegisterAgreement"] | null;
                /** @description Each contract the deciding revision cites: a registered contract with its versions, or a document cited by reference, such as a data sharing agreement, with its location and digest. */
                contractReferences: components["schemas"]["RegisterContractPin"][];
                pendingProposals?: components["schemas"]["PendingProposal"][];
            };
            movement: components["schemas"]["RegisterMovement"];
            finding: {
                /** @description The newest issued report that holds the edge, or null when none does. */
                report: {
                    /** Format: uuid */
                    reportId: string;
                    /** Format: date-time */
                    reportEnd: string;
                    /** Format: date-time */
                    issuedAt: string;
                } | null;
                primary?: components["schemas"]["FindingCode"] | null;
                findings?: components["schemas"]["FindingCode"][];
            };
            transitEndpointIds?: string[];
        };
        TransferRegister: {
            checkpoint: components["schemas"]["CheckpointPosition"];
            /** Format: date-time */
            at: string;
            /** Format: date-time */
            since: string;
            /** @enum {unknown} */
            direction?: "inbound" | "outbound";
            count: number;
            items: components["schemas"]["Transfer"][];
            cursor?: string;
        };
        ExportStamp: {
            /** @enum {unknown} */
            register: "consumers" | "transfers";
            serviceVersion: string;
            /** Format: date-time */
            exportedAt: string;
        };
        ConsumerRegisterExport: components["schemas"]["ConsumerRegister"] & components["schemas"]["ExportStamp"] & unknown;
        TransferRegisterExport: components["schemas"]["TransferRegister"] & components["schemas"]["ExportStamp"] & unknown;
        ConsumerRegister: {
            checkpoint: components["schemas"]["CheckpointPosition"];
            /** Format: date-time */
            at: string;
            /** Format: date-time */
            since: string;
            subject: {
                /** @enum {unknown} */
                kind: "dataset" | "endpoint" | "contract";
                dataset?: components["schemas"]["Dataset"];
                providerId?: string;
                /** @description Each provider of the dataset, with the dataset's classification from that provider. */
                providers?: {
                    providerId: string;
                    classification: components["schemas"]["Classification"];
                }[];
                endpointId?: string;
                /** @enum {unknown} */
                role?: "provider" | "consumer";
                endpoint?: components["schemas"]["RegisterEndpoint"];
                type?: string;
                id?: string;
                registeredVersions?: string[];
                /** @description Each dataset a registered version of the contract describes. */
                datasets?: {
                    dataset: components["schemas"]["Dataset"];
                    contractDatasets: {
                        version: string;
                        contractDataset: string;
                        /** @enum {unknown} */
                        join: "derived" | "mapping";
                    }[];
                }[];
            };
            count: number;
            items: components["schemas"]["RegisterRow"][];
            cursor?: string;
            inferred?: components["schemas"]["InferredEdge"][];
        };
        Evidence: {
            receipt: components["schemas"]["Receipt"];
            sourceId: string;
            /** @description For run events and corrections, the fields the supported rules read. Facets the rules do not read are kept only in the raw submission. */
            normalized: Record<string, never> | null;
            /** @description The submitted run event, including every facet, until raw retention removes it. */
            original?: Record<string, never>;
            admission?: Record<string, never> | null;
            correction?: {
                /** @enum {unknown} */
                action: "replace" | "withdraw";
                reason: string;
                subject: string;
                /** Format: uuid */
                originalReceiptId: string;
                /** Format: uuid */
                supersedesReceiptId: string;
            };
        };
        Diagnostic: {
            receipt: components["schemas"]["Receipt"];
            reason: string;
            code?: string;
            path?: string;
            rawPayload?: string;
            /** @constant */
            rawPayloadEncoding?: "base64";
        };
        AgreementRevision: {
            revisionId: string;
            providerId: string;
            consumerId: string;
            /**
             * @description Status at the request time. A scheduled revision is activated but its validity starts later. A revision closed before its validity started reports an empty interval, with effectiveTo equal to effectiveFrom.
             * @enum {unknown}
             */
            status: "proposed" | "scheduled" | "active" | "suspended" | "expired" | "terminated" | "superseded";
            /** Format: date-time */
            receivedAt: string;
            /** Format: date-time */
            effectiveFrom?: string;
            /** Format: date-time */
            effectiveTo?: string;
            selectors?: components["schemas"]["Dataset"][];
            purpose?: string;
            proposal?: components["schemas"]["AgreementProvenance"];
            origin?: components["schemas"]["AgreementOrigin"];
            activation?: components["schemas"]["AgreementProvenance"];
            closures?: components["schemas"]["AgreementClosure"][];
        };
        /** @description A suspension, termination or supersession, with the command that recorded it. */
        AgreementClosure: components["schemas"]["AgreementProvenance"] & {
            /** @enum {unknown} */
            status: "suspended" | "terminated" | "superseded";
            /** @description The revision that superseded this one. */
            successorRevisionId?: string;
        };
        AgreementProvenance: {
            /** Format: uuid */
            receiptId: string;
            checkpoint: components["schemas"]["CheckpointPosition"];
            /** Format: date-time */
            receivedAt: string;
            /** Format: date-time */
            effectiveAt?: string;
            subject: string;
            partyIds: string[];
        };
        ReportRequest: {
            /** Format: date-time */
            reportEnd?: string;
            lookbackSeconds?: number;
            environment?: string;
            minCheckpoint?: components["schemas"]["CheckpointPosition"];
        };
        /** @enum {string} */
        FindingCode: "claim_mismatch" | "expired_but_flowing" | "undeclared_flow" | "out_of_scope_attributes" | "drift" | "version_lag" | "dormant_agreement" | "unverified_agreement" | "governed_flow";
        /** @description Reports issued before M16 have no harvested count, which means none was harvested. */
        CoverageCounts: {
            total: number;
            instrumented: number;
            harvested?: number;
            silent: number;
            unobserved: number;
            /** @description Counts divided by total, or all null for an empty denominator. */
            fractions: {
                instrumented: number | null;
                harvested?: number | null;
                silent: number | null;
                unobserved: number | null;
            };
        };
        EdgeCoverage: {
            /** @enum {unknown} */
            level: "instrumented" | "harvested" | "silent" | "unobserved";
            reason: string;
            reasonCode?: string;
            /** Format: date-time */
            through?: string;
            /** Format: date-time */
            latestSignal?: string;
            /** Format: uuid */
            latestSignalReceiptId?: string;
            pending?: components["schemas"]["Interval"];
            /** Format: uuid */
            checkpointReceiptId?: string;
            scopeId?: string;
            evidenceReceipts?: string[];
            interruptions?: {
                /** Format: uuid */
                receiptId: string;
                scopeId: string;
                code: string;
                interval?: components["schemas"]["Interval"];
                /** Format: date-time */
                eventTime?: string;
            }[];
        };
        MovementCheck: {
            /** @enum {unknown} */
            status: "within_tolerance" | "drift" | "unknown";
            /** @enum {unknown} */
            basis: "successive_deliveries" | "delivery" | "interval";
            agreement: components["schemas"]["AgreementReference"];
            /** Format: date-time */
            eventTime?: string;
            reasonCode?: string;
            interval?: components["schemas"]["Interval"];
            period?: components["schemas"]["Interval"];
            expectedSeconds?: number;
            maximumSeconds?: number;
            elapsedSeconds?: number;
            /** @enum {unknown} */
            unit?: "rows" | "bytes";
            min?: number;
            max?: number;
            tolerance?: number;
            effectiveMin?: number;
            effectiveMax?: number;
            measured?: number;
            /** Format: uuid */
            measurementReceiptId?: string;
            previousEvidenceReceipts?: string[];
            coverage?: {
                scopeId: string;
                evidenceReceipts: string[];
            };
        };
        /** @description Physical names from the top of a dataset, with [] for an array's items. */
        AttributePath: string[];
        /** @description The registered contract version a check compared, and the contract dataset it joined. */
        ContractVersion: {
            type: string;
            id: string;
            version: string;
            digest: string;
            /** Format: uuid */
            receiptId: string;
            adapter: {
                name: string;
                version: string;
            };
            dataset: string;
            /**
             * @description Whether an agreement mapping or the contract's derived identity joined the observed dataset.
             * @enum {unknown}
             */
            join: "mapping" | "derived";
        };
        /** @description One observation's schema compared with a contract reference on the agreement revision that covers it. Missing and retyped attributes are drift. Added attributes are a warning. Under a version range, the observation conforms if it matches any registered version in the range, and otherwise drift is reported against the highest. */
        SchemaCheck: {
            /** @enum {unknown} */
            status: "conforms" | "drift" | "unknown";
            agreement: components["schemas"]["AgreementReference"];
            /** Format: date-time */
            eventTime: string;
            /** @description The contract reference as the agreement declares it, without its dataset mappings. */
            contractRef: {
                type: string;
                id: string;
                version?: string;
                versionRange?: {
                    min: string;
                    max: string;
                };
                digest?: string;
            };
            contract?: components["schemas"]["ContractVersion"];
            /** @enum {unknown} */
            reasonCode?: "contract_not_registered" | "dataset_not_joined" | "join_ambiguous" | "contract_digest_mismatch" | "no_schema_evidence";
            missing?: components["schemas"]["AttributePath"][];
            retyped?: {
                path: components["schemas"]["AttributePath"];
                /** @description The contract's physicalType. */
                expected: string;
                observed: string;
            }[];
            added?: components["schemas"]["AttributePath"][];
            presenceUnchecked?: {
                path: components["schemas"]["AttributePath"];
                /** @enum {unknown} */
                reason: "fields_not_listed" | "fields_truncated" | "schema_shows_columns_read";
            }[];
            /** @description Attributes present on both sides where the contract gives no physicalType or the schema no type. */
            typeUnchecked?: components["schemas"]["AttributePath"][];
            /** @description A missing and an added attribute whose names differ only in case. */
            caseHints?: {
                contract: components["schemas"]["AttributePath"];
                observed: components["schemas"]["AttributePath"];
            }[];
            /** Format: uuid */
            schemaReceiptId?: string;
            /** @description The mapped contract dataset no covered version defines. */
            contractDataset?: string;
            /** @description The covered versions in which two contract datasets claim the observed dataset. */
            versions?: {
                version: string;
                contractDatasets: string[];
            }[];
            declaredDigest?: string;
            /** @description Each covered version's digest, when none matches the declared one. */
            registered?: {
                version: string;
                digest: string;
            }[];
        };
        /** @description The attributes one observation shows moved, compared with the permittedAttributes of the agreement revision that covers it. A permitted name also permits the names beneath it. Without column evidence the check is unknown, never permitted. */
        AttributeCheck: {
            /** @enum {unknown} */
            status: "permitted" | "out_of_scope" | "unknown";
            agreement: components["schemas"]["AgreementReference"];
            /** Format: date-time */
            eventTime: string;
            /**
             * @description columnLineage uses the observation's column evidence. inputSchema uses the input schema from a source registered as showing only the columns read.
             * @enum {unknown}
             */
            basis?: "columnLineage" | "inputSchema";
            attributes?: {
                name: string;
                transformations?: string[];
                receipts?: string[];
            }[];
            outOfScope?: string[];
            /** @constant */
            lineageOmitsDataset?: true;
            /** @constant */
            lineageIncomplete?: true;
            /** @enum {unknown} */
            reasonCode?: "no_column_evidence" | "lineage_omits_dataset" | "lineage_incomplete";
            /** Format: uuid */
            schemaReceiptId?: string;
        };
        FindingRevision: {
            /** Format: uuid */
            id: string;
            /** Format: uuid */
            reportId: string;
            edge?: components["schemas"]["Edge"];
            agreement?: components["schemas"]["AgreementReference"];
            code: components["schemas"]["FindingCode"];
            /** @enum {unknown} */
            status: "issued" | "withdrawn";
            /** Format: uuid */
            supersedesId?: string;
            reason?: string;
        } | unknown | unknown;
        /** @description The party of the agreement's own endpoint, which authorizes its commands: either endpoint's party may propose, and only the provider's party activates, amends, suspends or terminates. The endpoint IDs beside it follow aliases, as reports show them. */
        AgreementParty: string | null;
        Awaiting: {
            checkpoint: components["schemas"]["CheckpointPosition"];
            /** Format: date-time */
            at: string;
            partyIds: string[];
            lapsingWithin: number;
            /** @description Proposed revisions whose provider belongs to one of the parties, oldest first. */
            toActivate: components["schemas"]["AwaitingRevision"][];
            /** @description Revisions the parties proposed whose provider belongs to another party, oldest first. */
            awaitingProvider: components["schemas"]["AwaitingRevision"][];
            /** @description Active revisions of the parties' agreements that end within the window, soonest first. */
            lapsing: (components["schemas"]["AwaitingRevision"] & {
                /** Format: date-time */
                endsAt: string;
                /** @enum {unknown} */
                reason: "expired" | "suspended" | "terminated";
                /** Format: uuid */
                closureReceiptId?: string;
            })[];
        };
        AwaitingRevision: {
            agreementId: string;
            revisionId: string;
            providerId: string;
            consumerId: string;
            providerPartyId: components["schemas"]["AgreementParty"];
            consumerPartyId: components["schemas"]["AgreementParty"];
            purpose: string;
            /** Format: date-time */
            proposedAt: string;
            /** @description The subject that proposed the revision. */
            proposedBy: string;
            /** @description The parties the proposer acted for. */
            proposalPartyIds: string[];
            /** Format: uuid */
            proposalReceiptId: string;
            origin?: components["schemas"]["AgreementOrigin"];
        };
        AgreementReference: {
            agreementId: string;
            revisionId: string;
            /** Format: uuid */
            activationReceiptId: string;
            /** Format: date-time */
            lapsedAt?: string;
            /** @enum {unknown} */
            lapseReason?: "expired" | "suspended" | "terminated" | "superseded";
            /** Format: uuid */
            lapseReceiptId?: string;
            /** @description On a row's activeAgreement only, where the active revision came from, without the registry's draft. */
            origin?: components["schemas"]["AgreementOrigin"];
        };
        ObservationAssessment: {
            /** Format: date-time */
            eventTime: string;
            /** Format: date-time */
            receivedAt: string;
            /** Format: uuid */
            runId: string;
            sourceId: string;
            /** @enum {unknown} */
            authority: "covered" | "lapsed" | "undeclared";
            /** @enum {unknown} */
            claimStatus: "absent" | "matched" | "mismatch";
            agreement?: components["schemas"]["AgreementReference"];
            claim?: Record<string, never>;
            evidenceReceipts: string[];
            reportedPeriods?: components["schemas"]["Interval"][];
            rowCount?: number;
            /** @description The reads a summary of its reported period counts, as the observation carries it. */
            readCount?: number;
        };
        Report: {
            /**
             * @description Present on a preview whose report end is later than the request time. Evidence for that interval can still arrive, so such a report cannot be issued.
             * @constant
             */
            provisional?: true;
            /** Format: uuid */
            reportId?: string;
            /** Format: date-time */
            issuedAt?: string;
            /** Format: date-time */
            reportEnd: string;
            checkpoint: components["schemas"]["CheckpointPosition"];
            ruleVersion: string;
            findingCounts?: components["schemas"]["FindingCounts"];
            classificationScale?: components["schemas"]["ClassificationScaleRecord"];
            /** @description The classification labels on the report's rows and inferred candidates that the list doesn't hold, each once as first written. They rank above the whole list. */
            offListLabels?: string[];
            request: components["schemas"]["ReportRequest"];
            settings: Record<string, never>;
            coverage: {
                endpoints: components["schemas"]["CoverageCounts"];
                edges: components["schemas"]["CoverageCounts"];
                lowEdgeCoverage: boolean | null;
            };
            rows: {
                edge: components["schemas"]["Edge"];
                window: components["schemas"]["Interval"];
                primary: components["schemas"]["FindingCode"] | null;
                findings: components["schemas"]["FindingCode"][];
                coverage: components["schemas"]["EdgeCoverage"];
                inactivityWindow?: components["schemas"]["Interval"];
                cadenceChecks?: components["schemas"]["MovementCheck"][];
                volumeChecks?: components["schemas"]["MovementCheck"][];
                schemaChecks?: components["schemas"]["SchemaCheck"][];
                attributeChecks?: components["schemas"]["AttributeCheck"][];
                /** @description The classification of the row's dataset. Rows rank by its rank, highest first, then by edge. It sits on the row, not in findings, so a classification change never revises a finding. */
                classification?: components["schemas"]["Classification"];
                /** @description The classification that a contract property gives each attribute the row's checks name. */
                attributeClassifications?: {
                    name: string;
                    classification: string;
                }[];
                classificationClaims?: components["schemas"]["ClassificationClaim"][];
                inferredObservations?: components["schemas"]["Observation"][];
                activeRevisionId?: string | null;
                /** @description On a row with an undeclared flow, the proposals that would cover it and await the provider's party. A proposal changes no finding. */
                pendingProposals?: components["schemas"]["PendingProposal"][];
                declaredPurpose?: string;
                activeAgreement?: components["schemas"]["AgreementReference"] | null;
                observations?: components["schemas"]["ObservationAssessment"][];
                activityOutsideWindow?: components["schemas"]["ObservationAssessment"][];
                findingDetails?: {
                    /** Format: uuid */
                    id?: string;
                    code: components["schemas"]["FindingCode"];
                    reason: string;
                    reasonCode?: string;
                    observations?: components["schemas"]["ObservationAssessment"][];
                    /** @description The cadence and volume checks in drift, on a drift finding. */
                    checks?: components["schemas"]["MovementCheck"][];
                    /** @description The schema checks in drift, on a drift finding. */
                    schemaChecks?: components["schemas"]["SchemaCheck"][];
                    /** @description The attribute checks out of scope, on an out_of_scope_attributes finding. */
                    attributeChecks?: components["schemas"]["AttributeCheck"][];
                    evidenceReceipts: string[];
                }[];
                evidenceReceipts?: string[];
                reason?: string;
            }[];
            inferredCandidates?: components["schemas"]["Observation"][];
            /** @description Results for active agreements that no edge row represents, such as version lag. */
            agreementFindings?: {
                agreement: components["schemas"]["AgreementReference"];
                providerId: string;
                consumerId: string;
                reason?: string;
                primary: components["schemas"]["FindingCode"];
                findings: components["schemas"]["FindingCode"][];
                findingDetails: {
                    /** Format: uuid */
                    id?: string;
                    code: components["schemas"]["FindingCode"];
                    reason: string;
                    evidenceReceipts: string[];
                }[];
            }[];
            unmatchedSelectors?: (components["schemas"]["AgreementReference"] & {
                providerId: string;
                consumerId: string;
                selector: components["schemas"]["Dataset"];
            })[];
        };
        /** @description A policy's rules over one report. A policy file is the data of a register_policy registry command. A check reports whether a report meets the policy, and never blocks a data flow. Rule IDs and environments each appear once, and each rule's codes once, which the registry also checks. */
        PolicyDocument: {
            policyId: components["schemas"]["PolicyIdentifier"];
            /** @description A version means one document. The newest version is the policy, and a new version follows every registered one. */
            policyVersion: number;
            title: components["schemas"]["PolicyText"];
            description?: components["schemas"]["PolicyText"];
            /** @description The environments whose reports the policy applies to. Without it, the policy applies to every environment. */
            environments?: components["schemas"]["PolicyIdentifier"][];
            /**
             * @description What a rule the evidence can't decide counts as. With fail, an unknown rule fails the policy. With pass, the policy passes and lists its unknown rules.
             * @enum {unknown}
             */
            unknown: "fail" | "pass";
            rules: components["schemas"]["PolicyRule"][];
        };
        PolicyText: string;
        PolicyIdentifier: components["schemas"]["PolicyText"];
        /** @description A label on the report's classification list, compared ignoring case and surrounding spaces. A label the list doesn't hold fails the rule. */
        PolicyLabel: components["schemas"]["PolicyText"];
        /** @enum {unknown} */
        PolicyFindingCode: "claim_mismatch" | "expired_but_flowing" | "undeclared_flow" | "out_of_scope_attributes" | "drift" | "version_lag" | "dormant_agreement" | "unverified_agreement" | "governed_flow";
        PolicyRule: {
            ruleId: components["schemas"]["PolicyIdentifier"];
            /** @enum {unknown} */
            kind: "no_findings" | "edge_coverage" | "current_pins" | "outbound_authority";
        } & (unknown & unknown & unknown & unknown);
        /** @description Fails when a selected row has one of the codes. Rows can be selected by classification, and by a boundary endpoint of the direction at either end. Agreement-level findings count only when the rule selects by neither. Unknown when no selected row fails and a selected row's coverage is neither instrumented nor harvested. */
        PolicyNoFindings: {
            ruleId?: unknown;
            kind?: unknown;
            codes: components["schemas"]["PolicyFindingCode"][];
            minimumClassification?: components["schemas"]["PolicyLabel"];
            /** @enum {unknown} */
            boundary?: "outbound" | "inbound";
        };
        /** @description Fails when the share of the report's edges whose coverage has one of the levels is below the minimum. Without levels, instrumented and harvested edges both count. Unknown when the report has no edges. */
        PolicyEdgeCoverage: {
            ruleId?: unknown;
            kind?: unknown;
            minimum: number;
            levels?: ("instrumented" | "harvested")[];
        };
        /** @description Fails when an agreement in the report pins a contract version superseded more than maxDays before the report end. Never unknown. */
        PolicyCurrentPins: {
            ruleId?: unknown;
            kind?: unknown;
            maxDays: number;
        };
        /** @description Fails when a row whose consumer is an outbound boundary endpoint has no active agreement at the report end. Rows can also be selected by classification. Unknown when no selected row fails and a selected row's coverage is neither instrumented nor harvested. */
        PolicyOutboundAuthority: {
            ruleId?: unknown;
            kind?: unknown;
            minimumClassification?: components["schemas"]["PolicyLabel"];
        };
        /** @description The receipt that recorded a registry command, and the principal that sent it. */
        RegistrationRecord: {
            /** Format: uuid */
            receiptId: string;
            checkpoint: components["schemas"]["CheckpointPosition"];
            /** Format: date-time */
            receivedAt: string;
            subject: string;
        };
        PolicyList: {
            checkpoint: components["schemas"]["CheckpointPosition"];
            items: {
                document: components["schemas"]["PolicyDocument"];
                registration: components["schemas"]["RegistrationRecord"];
                /** @description Every registered version, oldest first. */
                versions: number[];
            }[];
        };
        /** @description A registered policy, at its newest version or the one named, or a whole policy document, which is validated as register_policy validates it. And one report: an issued report, a schedule's newest report, or a preview's request. */
        PolicyCheckRequest: {
            policyId?: string;
            policyVersion?: number;
            policy?: components["schemas"]["PolicyDocument"];
            /** Format: uuid */
            reportId?: string;
            scheduleId?: string;
            preview?: components["schemas"]["ReportRequest"];
        } & ((unknown | unknown) & (unknown | unknown | unknown) & unknown);
        /** @description A policy's result against one report. The policy fails when a rule fails, or when a rule is unknown and the policy counts unknown as a failure. */
        PolicyCheckResult: {
            policy: {
                policyId: string;
                policyVersion: number;
                title: string;
                /** @enum {unknown} */
                unknown: "fail" | "pass";
                /** @enum {unknown} */
                source: "registered" | "inline";
                registration?: components["schemas"]["RegistrationRecord"];
            };
            report: components["schemas"]["PolicyReportSummary"];
            /** @enum {unknown} */
            outcome: "pass" | "fail";
            counts: {
                pass: number;
                fail: number;
                unknown: number;
            };
            rules: components["schemas"]["PolicyRuleResult"][];
        };
        /** @description The report a result read. A preview has no report ID. A schedule's report names the schedule as its issuer. */
        PolicyReportSummary: {
            /** Format: uuid */
            reportId?: string;
            /** Format: date-time */
            issuedAt?: string;
            issuedBy?: string;
            checkpoint: components["schemas"]["CheckpointPosition"];
            /** Format: date-time */
            reportEnd: string;
            ruleVersion: string;
            environment: string;
            /** @constant */
            provisional?: true;
        };
        /** @description One rule's result, with the rows, agreements or pins behind it: at most 100, and itemCount gives them all. A rule that reads rows says how many it selected. */
        PolicyRuleResult: {
            ruleId: string;
            /** @enum {unknown} */
            kind: "no_findings" | "edge_coverage" | "current_pins" | "outbound_authority";
            rule: components["schemas"]["PolicyRule"];
            /** @enum {unknown} */
            result: "pass" | "fail" | "unknown";
            /** @enum {unknown} */
            reasonCode: "finding_present" | "incomplete_coverage" | "no_finding" | "coverage_below_minimum" | "no_edges" | "coverage_met" | "superseded_pin" | "pins_current" | "outbound_without_agreement" | "outbound_authorized" | "unknown_label";
            reason: string;
            items: components["schemas"]["PolicyResultItem"][];
            itemCount: number;
            selectedRows?: number;
            supersededPins?: number;
            coverage?: {
                total: number;
                instrumented: number;
                harvested?: number;
                silent: number;
                unobserved: number;
                share?: number;
            };
        };
        /** @description A report row, an agreement-level result or an agreement's pin of a superseded contract version. */
        PolicyResultItem: {
            edge: {
                providerId: string;
                consumerId: string;
                dataset: components["schemas"]["Dataset"];
            };
            primary: components["schemas"]["FindingCode"] | null;
            coverage: {
                /** @enum {unknown} */
                level: "instrumented" | "harvested" | "silent" | "unobserved";
                reasonCode?: string;
            };
            classification?: string;
            codes?: components["schemas"]["FindingCode"][];
            /** @description The findings' IDs in an issued report. A preview's findings have none. */
            findingIds?: string[];
        } | {
            agreement: components["schemas"]["AgreementReference"];
            codes: components["schemas"]["FindingCode"][];
            findingIds?: string[];
        } | {
            agreement: components["schemas"]["AgreementReference"];
            contract: {
                providerId: string;
                type: string;
                id: string;
                version: string;
            };
            /** Format: date-time */
            supersededAt: string;
            daysSuperseded: number;
        };
        /** @description A schedule runs at startsAt, a whole UTC second, and every intervalSeconds after. Each run issues the report whose end is the run's time, once settleSeconds have passed, checks the named policies at their newest versions, and notifies the named targets, which the service's configuration sets. A new revision replaces the old from its registration. Policies and targets each appear once. */
        ScheduleDocument: {
            scheduleId: string;
            revision: number;
            environment: string;
            lookbackSeconds?: number;
            /** Format: date-time */
            startsAt: string;
            intervalSeconds: number;
            /** @description Below intervalSeconds. 900 when absent. */
            settleSeconds?: number;
            policies?: string[];
            notify?: string[];
        };
        /** @description Ends a schedule at effectiveAt, or when received. Runs at or after it don't happen. */
        ScheduleClosure: {
            scheduleId: string;
            /** Format: date-time */
            effectiveAt?: string;
            reason?: string;
        };
        ScheduleList: {
            items: {
                schedule: components["schemas"]["ScheduleDocument"];
                registration: components["schemas"]["RegistrationRecord"];
                revisions: number[];
                /** @description The closure, as registered with its effective time, and its registration. */
                closed: null | {
                    scheduleId: string;
                    /** Format: date-time */
                    effectiveAt: string;
                    reason?: string;
                    registration: components["schemas"]["RegistrationRecord"];
                };
                /** @description Null once the schedule is closed before its next run. */
                nextRunAt: string | null;
                lastRun: components["schemas"]["ScheduleRun"] | null;
                runCounts: {
                    missed: number;
                    failed: number;
                    late: number;
                };
            }[];
        };
        /** @description One run. A claimed run is being issued under a lease. An issued run names its report, its delay after it fell due, and whether it was late: issued more than another settle time after it fell due. A missed run was due when a newer run was, or its worker stopped. A failed run is tried again while it is the newest due. */
        ScheduleRun: {
            scheduleId: string;
            /** Format: date-time */
            runAt: string;
            revision: number;
            /** Format: date-time */
            dueAt: string;
            /** @enum {unknown} */
            status: "claimed" | "issued" | "missed" | "failed";
            /** Format: date-time */
            recordedAt: string;
            attempts: number;
            /** Format: date-time */
            leaseUntil?: string;
            /** Format: date-time */
            issuedAt?: string;
            /** Format: uuid */
            reportId?: string;
            previousReportId?: string | null;
            delaySeconds?: number;
            late?: boolean;
            error?: {
                code: string;
                message: string;
            };
            policies?: {
                policyId: string;
                policyVersion?: number;
                /** @enum {unknown} */
                outcome?: "pass" | "fail";
                counts?: {
                    pass: number;
                    fail: number;
                    unknown: number;
                };
                error?: components["schemas"]["ServiceProblem"];
            }[];
            changes?: {
                new: number;
                changed: number;
                withdrawn: number;
            };
            missedRuns?: number;
            lateRuns?: number;
        };
        ScheduleRunPage: {
            items: components["schemas"]["ScheduleRun"][];
            /** Format: date-time */
            cursor?: string;
        };
        ServiceProblem: {
            code: string;
            message: string;
        };
        ReportPolicyResults: {
            /** @enum {unknown} */
            source: "schedule" | "checked";
            scheduleId?: string;
            /** Format: date-time */
            runAt?: string;
            /** @description For checked results, the ledger position the policies were read at. */
            checkpoint?: components["schemas"]["CheckpointPosition"];
            results: (components["schemas"]["PolicyCheckResult"] | {
                policyId: string;
                policyVersion?: number;
                error: components["schemas"]["ServiceProblem"];
            })[];
        };
        WebhookDeliveryPage: {
            items: components["schemas"]["WebhookDelivery"][];
            cursor?: string;
        };
        WebhookDelivery: {
            /**
             * Format: uuid
             * @description The webhook-id header, the same on every attempt.
             */
            deliveryId: string;
            scheduleId: string;
            /** Format: date-time */
            runAt: string;
            target: string;
            /** @enum {unknown} */
            status: "pending" | "delivered" | "failed" | "gone";
            /** Format: date-time */
            createdAt: string;
            /** Format: date-time */
            nextAttemptAt?: string;
            /** Format: date-time */
            completedAt?: string;
            attempts: {
                /** Format: date-time */
                at: string;
                durationMs?: number;
                status?: number;
                error?: components["schemas"]["ServiceProblem"];
            }[];
        };
        /** @description The body of the webhook a scheduled run sends, signed as Standard Webhooks 1.0.0 specifies: the webhook-id, webhook-timestamp and webhook-signature headers, the signature being v1 and the Base64 HMAC-SHA256 of the ID, the timestamp and this body, joined by full stops. During a secret's rotation, it carries two signatures. The body links to the report rather than copying its evidence, and lists at most 20 of each kind of item. */
        WebhookScheduleRun: {
            /** @constant */
            type: "glineage.schedule.run";
            /**
             * Format: date-time
             * @description When the run's report was issued.
             */
            timestamp: string;
            data: {
                scheduleId: string;
                revision: number;
                environment: string;
                /** Format: date-time */
                runAt: string;
                report: {
                    /** Format: uuid */
                    reportId: string;
                    /** Format: date-time */
                    reportEnd: string;
                    checkpoint: components["schemas"]["CheckpointPosition"];
                    /** Format: date-time */
                    issuedAt: string;
                    /** @description The report's page, relative to the service's address. */
                    path: string;
                    apiPath: string;
                };
                previousReportId: string | null;
                missedRuns: {
                    count: number;
                    items: {
                        /** Format: date-time */
                        runAt: string;
                        /** @enum {unknown} */
                        status: "missed" | "failed";
                    }[];
                };
                lateRuns: {
                    count: number;
                    items: {
                        /** Format: date-time */
                        runAt: string;
                        delaySeconds: number;
                    }[];
                };
                policies: ({
                    policyId: string;
                    policyVersion: number;
                    title: string;
                    /** @enum {unknown} */
                    unknown: "fail" | "pass";
                    /** @enum {unknown} */
                    outcome: "pass" | "fail";
                    counts: {
                        pass: number;
                        fail: number;
                        unknown: number;
                    };
                    /** @description The failed and unknown rules. */
                    rules: {
                        ruleId: string;
                        /** @enum {unknown} */
                        kind: "no_findings" | "edge_coverage" | "current_pins" | "outbound_authority";
                        /** @enum {unknown} */
                        result: "fail" | "unknown";
                        reasonCode: string;
                        reason: string;
                        itemCount: number;
                        items: components["schemas"]["PolicyResultItem"][];
                    }[];
                } | {
                    policyId: string;
                    policyVersion?: number;
                    error: components["schemas"]["ServiceProblem"];
                })[];
                findings: {
                    new: components["schemas"]["FindingChanges"];
                    changed: components["schemas"]["FindingChanges"];
                    withdrawn: components["schemas"]["FindingChanges"];
                };
                summary: string[];
            };
        };
        FindingChanges: {
            count: number;
            items: components["schemas"]["FindingChange"][];
        };
        /** @description A finding by its subject, an edge or an agreement, and its code. A changed finding gives its previous reason and agreement. A withdrawn edge finding says whether its edge is still in the report. */
        FindingChange: {
            edge?: {
                providerId: string;
                consumerId: string;
                dataset: components["schemas"]["Dataset"];
            };
            agreement?: {
                agreementId: string;
                revisionId: string;
            };
            code: components["schemas"]["FindingCode"];
            reason: string;
            reasonCode?: string;
            /** Format: uuid */
            findingId?: string;
            edgeInReport?: boolean;
            previous?: {
                reason?: string;
                reasonCode?: string;
                agreement?: {
                    agreementId: string;
                    revisionId: string;
                };
            };
        };
        BaseEvent: {
            /**
             * Format: date-time
             * @description the time the event occurred at
             */
            eventTime: string;
            /**
             * Format: uri
             * @description URI identifying the producer of this metadata. For example this could be a git url with a given tag or sha
             * @example https://github.com/OpenLineage/OpenLineage/blob/v1-0-0/client
             */
            producer: string;
            /**
             * Format: uri
             * @description The JSON Pointer (https://tools.ietf.org/html/rfc6901) URL to the corresponding version of the schema definition for this RunEvent
             * @example https://openlineage.io/spec/0-0-1/OpenLineage.json
             */
            schemaURL: string;
        };
        /** @description all fields of the base facet are prefixed with _ to avoid name conflicts in facets */
        BaseFacet: {
            /**
             * Format: uri
             * @description URI identifying the producer of this metadata. For example this could be a git url with a given tag or sha
             * @example https://github.com/OpenLineage/OpenLineage/blob/v1-0-0/client
             */
            _producer: string;
            /**
             * Format: uri
             * @description The JSON Pointer (https://tools.ietf.org/html/rfc6901) URL to the corresponding version of the schema definition for this facet
             * @example https://openlineage.io/spec/1-0-2/OpenLineage.json#/$defs/BaseFacet
             */
            _schemaURL: string;
        } & {
            [key: string]: unknown;
        };
        /** @description A Run Facet */
        RunFacet: components["schemas"]["BaseFacet"];
        Run: {
            /**
             * Format: uuid
             * @description The globally unique ID of the run associated with the job.
             */
            runId: string;
            /** @description The run facets. */
            facets?: {
                [key: string]: components["schemas"]["RunFacet"];
            };
        };
        /** @description A Job Facet */
        JobFacet: components["schemas"]["BaseFacet"] & {
            /** @description set to true to delete a facet */
            _deleted?: boolean;
        };
        Job: {
            /**
             * @description The namespace containing that job
             * @example my-scheduler-namespace
             */
            namespace: string;
            /**
             * @description The unique name for that job within that namespace
             * @example myjob.mytask
             */
            name: string;
            /** @description The job facets. */
            facets?: {
                [key: string]: components["schemas"]["JobFacet"];
            };
        };
        /** @description A Dataset Facet */
        DatasetFacet: components["schemas"]["BaseFacet"] & {
            /** @description set to true to delete a facet */
            _deleted?: boolean;
        };
        "$defs-Dataset": {
            /**
             * @description The namespace containing that dataset
             * @example my-datasource-namespace
             */
            namespace: string;
            /**
             * @description The unique name for that dataset within that namespace
             * @example instance.schema.table
             */
            name: string;
            /** @description The facets for this dataset */
            facets?: {
                [key: string]: components["schemas"]["DatasetFacet"];
            };
        };
        /** @description An Input Dataset Facet */
        InputDatasetFacet: components["schemas"]["BaseFacet"];
        /** @description An input dataset */
        InputDataset: components["schemas"]["$defs-Dataset"] & {
            /** @description The input facets for this dataset. */
            inputFacets?: {
                [key: string]: components["schemas"]["InputDatasetFacet"];
            };
        };
        /** @description An Output Dataset Facet */
        OutputDatasetFacet: components["schemas"]["BaseFacet"];
        /** @description An output dataset */
        OutputDataset: components["schemas"]["$defs-Dataset"] & {
            /** @description The output facets for this dataset */
            outputFacets?: {
                [key: string]: components["schemas"]["OutputDatasetFacet"];
            };
        };
        RunEvent: components["schemas"]["BaseEvent"] & {
            /**
             * @description the current transition of the run state. It is required to issue 1 START event and 1 of [ COMPLETE, ABORT, FAIL ] event per run. Additional events with OTHER eventType can be added to the same run. For example to send additional metadata after the run is complete
             * @example START|RUNNING|COMPLETE|ABORT|FAIL|OTHER
             * @enum {string}
             */
            eventType?: "START" | "RUNNING" | "COMPLETE" | "ABORT" | "FAIL" | "OTHER";
            run: components["schemas"]["Run"];
            job: components["schemas"]["Job"];
            /** @description The set of **input** datasets. */
            inputs?: components["schemas"]["InputDataset"][];
            /** @description The set of **output** datasets. */
            outputs?: components["schemas"]["OutputDataset"][];
        };
    };
    responses: {
        /** @description A committed write or the original result on identical replay. */
        Receipt: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["Receipt"];
            };
        };
        /** @description Machine-readable error, with a receipt ID when durably recorded. An unexpected failure returns 500 with the code internal_error, on any route. */
        Error: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["Error"];
            };
        };
        /** @description Projection has not reached the requested minimum checkpoint. */
        Pending: {
            headers: {
                /** @description Suggested delay before the caller polls again, in seconds. */
                "Retry-After"?: number;
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["Pending"];
            };
        };
        /** @description Reconciliation at one report end and materialized checkpoint. */
        Report: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["Report"];
            };
        };
        /** @description Reference to an immutable report. Report contents require a reader grant. */
        IssuedReport: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": {
                    /** Format: uuid */
                    reportId: string;
                    checkpoint: components["schemas"]["CheckpointPosition"];
                };
            };
        };
    };
    parameters: {
        MinimumCheckpoint: components["schemas"]["CheckpointPosition"];
        Environment: string;
        /** @description Continuation after the last item of the previous page of the same query, with the same environment and filters. Sort keys derive from content, so a cursor remains valid while the projection advances. Each page reports the checkpoint it read. */
        Cursor: string;
        ExportFormat: "csv" | "json";
        /** @description Only edges from this provider, after aliases. */
        ProviderFilter: string;
        /** @description Only edges to this consumer, after aliases. */
        ConsumerFilter: string;
        /** @description With name, only edges for this dataset. */
        NamespaceFilter: string;
        /** @description With namespace, only edges for this dataset. */
        NameFilter: string;
        /** @description With contractType and contractId, only the contract provider's edges, after aliases, for a dataset that a registered version of the contract describes: by an identity its adapter derived, or by an activated agreement's mapping to one of its contract datasets. */
        ContractProviderFilter: string;
        ContractTypeFilter: string;
        ContractIdFilter: string;
        ReceiptId: string;
        Id: string;
    };
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    serviceLiveness: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The process is running. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
        };
    };
    serviceReadiness: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description PostgreSQL is accessible, the projection is initialized and the projector is making progress. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Startup is in progress, storage is unavailable, or the projector has failed three consecutive batches. */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        /** @enum {unknown} */
                        status: "starting" | "projection_failing";
                        lastError?: string;
                        /** Format: date-time */
                        failingSince?: string;
                    };
                };
            };
        };
    };
    readFacetSchema: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The current GLineage facet schema. Its canonical identity is https://arrufus.github.io/glineage/spec/facets/0-3-0/GLineageFacets.json and its content is immutable. It adds the share facet's readCount to 0-2-0. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
        };
    };
    readCompatibleFacetSchema: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The GLineage facet schema the SDK writes unless a facet needs 0-3-0, so that 0.2.x services accept it. Its canonical identity is https://arrufus.github.io/glineage/spec/facets/0-2-0/GLineageFacets.json and its content is immutable. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
        };
    };
    readDraftFacetSchema: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The immutable draft facet schema, under the placeholder identity schemas.glineage.example. Ingest accepts it through the 0.2.x releases because events already in ledgers carry it. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
        };
    };
    readOpenLineageSchema: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The vendored OpenLineage schema used for ingest validation. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
        };
    };
    readOperatorStatus: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Committed ingest counts, projection lag, and monitoring freshness. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OperatorStatus"];
                };
            };
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            503: components["responses"]["Error"];
        };
    };
    ingestRunEvent: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RunEvent"];
            };
        };
        responses: {
            200: components["responses"]["Receipt"];
            201: components["responses"]["Receipt"];
            400: components["responses"]["Error"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            409: components["responses"]["Error"];
            413: components["responses"]["Error"];
            422: components["responses"]["Error"];
            503: components["responses"]["Error"];
        };
    };
    applyRegistryCommand: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RegistryCommand"];
            };
        };
        responses: {
            200: components["responses"]["Receipt"];
            201: components["responses"]["Receipt"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            409: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    checkRegistryCommands: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RegistryCheck"];
            };
        };
        responses: {
            /** @description The outcome of each command, with the effect of each accepted command. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RegistryCheckResult"];
                };
            };
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
            413: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    recordCoverageCommand: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CoverageCommand"];
            };
        };
        responses: {
            200: components["responses"]["Receipt"];
            201: components["responses"]["Receipt"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
            409: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    correctEvent: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["EventCorrection"];
            };
        };
        responses: {
            200: components["responses"]["Receipt"];
            201: components["responses"]["Receipt"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
            409: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    rebuildProjection: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Replay comparison and atomically published projection generation. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        checkpoint: components["schemas"]["CheckpointPosition"];
                        generation: number;
                        matchesActive: boolean;
                    };
                };
            };
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
        };
    };
    reduceRawEvidence: {
        parameters: {
            query: {
                before: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Number of raw request bodies removed before the receipt-time cutoff. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        removed: number;
                    };
                };
            };
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    listEndpoints: {
        parameters: {
            query?: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                environment?: components["parameters"]["Environment"];
                /** @description Continuation after the last item of the previous page of the same query, with the same environment and filters. Sort keys derive from content, so a cursor remains valid while the projection advances. Each page reports the checkpoint it read. */
                cursor?: components["parameters"]["Cursor"];
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Endpoints with the materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page"] & {
                        items?: unknown;
                    };
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    listEdges: {
        parameters: {
            query?: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                environment?: components["parameters"]["Environment"];
                /** @description Continuation after the last item of the previous page of the same query, with the same environment and filters. Sort keys derive from content, so a cursor remains valid while the projection advances. Each page reports the checkpoint it read. */
                cursor?: components["parameters"]["Cursor"];
                /** @description Only edges from this provider, after aliases. */
                providerId?: components["parameters"]["ProviderFilter"];
                /** @description Only edges to this consumer, after aliases. */
                consumerId?: components["parameters"]["ConsumerFilter"];
                /** @description With name, only edges for this dataset. */
                namespace?: components["parameters"]["NamespaceFilter"];
                /** @description With namespace, only edges for this dataset. */
                name?: components["parameters"]["NameFilter"];
                /** @description With contractType and contractId, only the contract provider's edges, after aliases, for a dataset that a registered version of the contract describes: by an identity its adapter derived, or by an activated agreement's mapping to one of its contract datasets. */
                contractProviderId?: components["parameters"]["ContractProviderFilter"];
                contractType?: components["parameters"]["ContractTypeFilter"];
                contractId?: components["parameters"]["ContractIdFilter"];
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Edges with the materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page"] & {
                        items?: unknown;
                    };
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    listObservations: {
        parameters: {
            query?: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                environment?: components["parameters"]["Environment"];
                /** @description Continuation after the last item of the previous page of the same query, with the same environment and filters. Sort keys derive from content, so a cursor remains valid while the projection advances. Each page reports the checkpoint it read. */
                cursor?: components["parameters"]["Cursor"];
                /** @description Only edges from this provider, after aliases. */
                providerId?: components["parameters"]["ProviderFilter"];
                /** @description Only edges to this consumer, after aliases. */
                consumerId?: components["parameters"]["ConsumerFilter"];
                /** @description With name, only edges for this dataset. */
                namespace?: components["parameters"]["NamespaceFilter"];
                /** @description With namespace, only edges for this dataset. */
                name?: components["parameters"]["NameFilter"];
                /** @description With contractType and contractId, only the contract provider's edges, after aliases, for a dataset that a registered version of the contract describes: by an identity its adapter derived, or by an activated agreement's mapping to one of its contract datasets. */
                contractProviderId?: components["parameters"]["ContractProviderFilter"];
                contractType?: components["parameters"]["ContractTypeFilter"];
                contractId?: components["parameters"]["ContractIdFilter"];
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Observations with the materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page"] & {
                        items?: unknown;
                    };
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    listProjectionDiagnostics: {
        parameters: {
            query?: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                environment?: components["parameters"]["Environment"];
                /** @description Continuation after the last item of the previous page of the same query, with the same environment and filters. Sort keys derive from content, so a cursor remains valid while the projection advances. Each page reports the checkpoint it read. */
                cursor?: components["parameters"]["Cursor"];
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Incomplete transit, stream delivery, and terminal diagnostics at the materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page"] & {
                        items?: unknown;
                    };
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    readSignInOptions: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The sign-in options. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        issuers: {
                            issuer: string;
                            label: string;
                            clientId: string;
                            scope: string;
                            parameters: {
                                [key: string]: string;
                            };
                        }[];
                        localSignIn: boolean;
                    };
                };
            };
        };
    };
    listLocalPrincipals: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The principals that have a local token. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        principals: {
                            subject: string;
                            permissions: string[];
                            partyIds: string[];
                        }[];
                    };
                };
            };
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
        };
    };
    signInLocally: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": {
                    subject: string;
                };
            };
        };
        responses: {
            /** @description The principal's token. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        subject: string;
                        token: string;
                    };
                };
            };
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    readSession: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The principal. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Session"];
                };
            };
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
        };
    };
    listAgreements: {
        parameters: {
            query?: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                /** @description The time for each status. Defaults to now. */
                at?: string;
                providerId?: string;
                consumerId?: string;
                status?: "proposed" | "scheduled" | "active" | "suspended" | "terminated" | "expired" | "superseded";
                /** @description Continuation after the last item of the previous page with the same filters. It carries the page's time, so at may be left out. A different at is refused. */
                cursor?: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Agreements with the materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page"] & {
                        /** Format: date-time */
                        at: string;
                        items?: unknown;
                    };
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    readAwaiting: {
        parameters: {
            query: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                /** @description A party ID. Repeat for more. The browser gives the session's. */
                partyId: string[];
                /** @description Days ahead to list lapsing revisions. */
                lapsingWithin?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The three lists, with the materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Awaiting"];
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    readNeighbourhood: {
        parameters: {
            query: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                endpointId: string;
                /** @description Continuation after the last edge of the previous page for the same endpoint. */
                cursor?: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The endpoint and its edges, with the materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        checkpoint: components["schemas"]["CheckpointPosition"];
                        endpoint: components["schemas"]["Endpoint"];
                        edges: (components["schemas"]["Edge"] & {
                            /** @enum {unknown} */
                            direction: "incoming" | "outgoing";
                        })[];
                        cursor?: string;
                    };
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
        };
    };
    readAgreementHistory: {
        parameters: {
            query?: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
            };
            header?: never;
            path: {
                agreementId: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Agreement and recorded revisions at one materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        checkpoint: components["schemas"]["CheckpointPosition"];
                        agreementId: string;
                        providerPartyId: components["schemas"]["AgreementParty"];
                        consumerPartyId: components["schemas"]["AgreementParty"];
                        revisions: components["schemas"]["AgreementRevision"][];
                    };
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
        };
    };
    readNormalizedEvidence: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                receiptId: components["parameters"]["ReceiptId"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Normalized run or coverage evidence with its recorded provenance. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Evidence"];
                };
            };
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
        };
    };
    listContracts: {
        parameters: {
            query?: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                providerId?: string;
                type?: string;
                id?: string;
                version?: string;
                /** @description Continuation after the last item of the previous page with the same filters. */
                cursor?: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Contract versions in provider, type, ID and version order, with the materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page"] & {
                        items?: unknown;
                    };
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    readConsumerRegister: {
        parameters: {
            query?: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                /** @description Continuation after the last item of the previous page of the same query, with the same environment and filters. Sort keys derive from content, so a cursor remains valid while the projection advances. Each page reports the checkpoint it read. */
                cursor?: components["parameters"]["Cursor"];
                /** @description With name, a dataset subject. */
                namespace?: string;
                name?: string;
                /** @description A contract subject's provider, or an optional provider for a dataset subject. */
                providerId?: string;
                /** @description With role, an endpoint subject. */
                endpointId?: string;
                role?: "provider" | "consumer";
                /** @description With providerId and id, a contract subject. */
                type?: string;
                id?: string;
                /** @description The time to read. Defaults to now. */
                at?: string;
                /** @description The start of the period measured. Defaults to seven days before at. */
                since?: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The register, with the materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConsumerRegister"];
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    readTransferRegister: {
        parameters: {
            query?: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                /** @description Continuation after the last item of the previous page of the same query, with the same environment and filters. Sort keys derive from content, so a cursor remains valid while the projection advances. Each page reports the checkpoint it read. */
                cursor?: components["parameters"]["Cursor"];
                direction?: "inbound" | "outbound";
                /** @description The time to read. Defaults to now. */
                at?: string;
                /** @description The start of the period measured. Defaults to seven days before at. */
                since?: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The register, with the materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TransferRegister"];
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    exportConsumerRegister: {
        parameters: {
            query: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                format: components["parameters"]["ExportFormat"];
                /** @description With name, a dataset subject. */
                namespace?: string;
                name?: string;
                /** @description A contract subject's provider, or an optional provider for a dataset subject. */
                providerId?: string;
                /** @description With role, an endpoint subject. */
                endpointId?: string;
                role?: "provider" | "consumer";
                /** @description With providerId and id, a contract subject. */
                type?: string;
                id?: string;
                /** @description The time to read. Defaults to now. */
                at?: string;
                /** @description The start of the period measured. Defaults to seven days before at. */
                since?: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The whole register as a file, named in Content-Disposition for the register, its subject and checkpoint. */
            200: {
                headers: {
                    "Content-Disposition"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConsumerRegisterExport"];
                    "text/csv": string;
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    exportTransferRegister: {
        parameters: {
            query: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                format: components["parameters"]["ExportFormat"];
                direction?: "inbound" | "outbound";
                /** @description The time to read. Defaults to now. */
                at?: string;
                /** @description The start of the period measured. Defaults to seven days before at. */
                since?: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The whole register as a file, named in Content-Disposition for the register, its subject and checkpoint. */
            200: {
                headers: {
                    "Content-Disposition"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TransferRegisterExport"];
                    "text/csv": string;
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    readImpact: {
        parameters: {
            query: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                /** @description Continuation after the last item of the previous page of the same query, with the same environment and filters. Sort keys derive from content, so a cursor remains valid while the projection advances. Each page reports the checkpoint it read. */
                cursor?: components["parameters"]["Cursor"];
                providerId: string;
                /** @description With name and attribute, an attribute change. */
                namespace?: string;
                name?: string;
                /** @description A changed attribute. Repeat for up to 50. */
                attribute?: string[];
                /** @description With id, fromVersion and toVersion, a contract change. */
                type?: string;
                id?: string;
                fromVersion?: string;
                toVersion?: string;
                /** @description The time to read. Defaults to now. */
                at?: string;
                /** @description The start of the period whose evidence is read. Defaults to seven days before at. */
                since?: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The impact of the change, with the materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Impact"];
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    readContractAdoption: {
        parameters: {
            query: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                providerId: string;
                type: string;
                id: string;
                /** @description The time to show. Defaults to now. */
                at?: string;
                /** @description The start of the period of changes. Defaults to seven days before at. */
                since?: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The adoption view, with the materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ContractAdoption"];
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    readClassification: {
        parameters: {
            query: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                providerId: string;
                namespace: string;
                name: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The classification and its sources, with the materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ClassificationRead"];
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    discoverEndpoints: {
        parameters: {
            query?: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                /** @description Only groups with a member seen from a source in this environment. All groups by default. */
                environment?: string;
                /** @description Divide each namespace's names at the next split name segments after the prefix they all share. */
                split?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The groups, with the materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EndpointGroups"];
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    discoverScopes: {
        parameters: {
            query: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                sourceId: string;
                /** @description Divide each namespace's job names at the next split name segments after the prefix they share. */
                split?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The source's registration and the suggested scopes, with the materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ScopeSuggestions"];
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    draftAgreements: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DraftRequest"];
            };
        };
        responses: {
            /** @description The drafts, with the materialized checkpoint they read. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AgreementDrafts"];
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    readContractDocument: {
        parameters: {
            query: {
                providerId: string;
                type: string;
                id: string;
                version: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The document with its identity, media type, digest and registration receipt. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ContractIdentity"] & {
                        document: string;
                    };
                };
            };
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    readDiagnostic: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                receiptId: components["parameters"]["ReceiptId"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Diagnostic and raw payload if retained. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Diagnostic"];
                };
            };
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
        };
    };
    previewReport: {
        parameters: {
            query?: {
                finding?: components["schemas"]["FindingCode"];
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReportRequest"];
            };
        };
        responses: {
            200: components["responses"]["Report"];
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    listIssuedReports: {
        parameters: {
            query?: {
                minCheckpoint?: components["parameters"]["MinimumCheckpoint"];
                environment?: string;
                /** @description Only reports with this report end. */
                reportEnd?: string;
                /** @description Continuation after the last item of the previous page with the same filters. */
                cursor?: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Issued reports with the materialized checkpoint. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page"] & {
                        items?: unknown;
                    };
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    issueReport: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReportRequest"];
            };
        };
        responses: {
            200: components["responses"]["IssuedReport"];
            201: components["responses"]["IssuedReport"];
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            409: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    readIssuedReport: {
        parameters: {
            query?: {
                finding?: components["schemas"]["FindingCode"];
            };
            header?: never;
            path: {
                id: components["parameters"]["Id"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: components["responses"]["Report"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
        };
    };
    readFindingHistory: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                id: components["parameters"]["Id"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Finding and its issuance history. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FindingRevision"][];
                };
            };
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
        };
    };
    listPolicies: {
        parameters: {
            query?: {
                policyId?: string;
                policyVersion?: number;
                environment?: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The policies. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PolicyList"];
                };
            };
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    checkPolicy: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PolicyCheckRequest"];
            };
        };
        responses: {
            /** @description The policy's result. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PolicyCheckResult"];
                };
            };
            202: components["responses"]["Pending"];
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
            413: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    readReportPolicies: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                id: components["parameters"]["Id"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The report's policy results. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReportPolicyResults"];
                };
            };
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
        };
    };
    listSchedules: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The schedules. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ScheduleList"];
                };
            };
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
        };
    };
    listScheduleRuns: {
        parameters: {
            query?: {
                cursor?: string;
            };
            header?: never;
            path: {
                scheduleId: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description A page of runs. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ScheduleRunPage"];
                };
            };
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            404: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
    listWebhookDeliveries: {
        parameters: {
            query?: {
                status?: "pending" | "delivered" | "failed" | "gone";
                scheduleId?: string;
                cursor?: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description A page of deliveries. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WebhookDeliveryPage"];
                };
            };
            401: components["responses"]["Error"];
            403: components["responses"]["Error"];
            422: components["responses"]["Error"];
        };
    };
}
