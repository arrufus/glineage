import { AdoptionView, ClassificationView, ContractList } from "./screens/contracts";
import { AgreementHistory, AgreementList, Diagnostics, IssueReport, Operations } from "./screens/operations";
import { Discovery } from "./screens/discovery";
import { Datasets, Endpoints, ImpactView, Transfers } from "./screens/registers";
import { ScheduleRuns } from "./screens/policies";
import { Awaiting } from "./screens/stewardship";
import { lazy, Suspense } from "react";
import { Loading } from "./components";
import {
  EdgeDetail, EvidenceView, FindingHistory, previewSource, ReportList, ReportOverview,
} from "./screens/reports";

export type Route = {
  /** A fixed path, or a pattern whose groups are the parameters. */
  path: string | RegExp;
  title: string;
  permission: string;
  /** The navigation entry this page belongs to, and its label if the entry is this page. */
  section: string;
  nav?: string;
  /** Whether the navigation entry is only for people who act for a party. The page itself still opens for anyone. */
  forParties?: boolean;
  render: (params: string[]) => React.JSX.Element;
};

// The graph brings Cytoscape, so it loads only when a graph page opens.
const load = () => import("./screens/graph");
const LazyGraphScreen = lazy(() => load().then((module) => ({ default: module.GraphScreen })));
const LazyReportGraph = lazy(() => load().then((module) => ({ default: module.ReportGraph })));
const GraphScreen = () => <Suspense fallback={<Loading what="the graph" />}><LazyGraphScreen /></Suspense>;
const ReportGraph = (props: React.ComponentProps<typeof LazyReportGraph>) => (
  <Suspense fallback={<Loading what="the graph" />}><LazyReportGraph {...props} /></Suspense>
);

const ID = "([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})";
const issued = (id: string) => ({ kind: "issued" as const, reportId: id });

// Each page needs one grant. The API checks every request too, so hiding a page is for clarity, not control.
export const ROUTES: Route[] = [
  { path: "/reports", title: "Reports", permission: "graph:read", section: "/reports", nav: "Reports", render: () => <ReportList /> },
  { path: new RegExp(`^/reports/${ID}$`), title: "Report", permission: "graph:read", section: "/reports",
    render: ([id]) => <ReportOverview key={id} source={issued(id)} /> },
  { path: new RegExp(`^/reports/${ID}/edge$`), title: "Edge and findings", permission: "graph:read", section: "/reports",
    render: ([id]) => <EdgeDetail source={issued(id)} /> },
  { path: new RegExp(`^/reports/${ID}/graph$`), title: "Report graph", permission: "graph:read", section: "/graph",
    render: ([id]) => <ReportGraph key={id} source={issued(id)} /> },
  { path: "/preview", title: "Report preview", permission: "graph:read", section: "/reports",
    render: () => <ReportOverview key={window.location.search} source={previewSource()} /> },
  { path: "/preview/edge", title: "Edge and findings", permission: "graph:read", section: "/reports",
    render: () => <EdgeDetail source={previewSource()} /> },
  { path: "/preview/graph", title: "Report graph", permission: "graph:read", section: "/graph",
    render: () => <ReportGraph key={window.location.search} source={previewSource()} /> },
  { path: "/graph", title: "Graph", permission: "graph:read", section: "/graph", nav: "Graph",
    render: () => <GraphScreen key={window.location.search} /> },
  { path: new RegExp(`^/findings/${ID}$`), title: "Finding history", permission: "graph:read", section: "/reports",
    render: ([id]) => <FindingHistory key={id} findingId={id} /> },
  { path: new RegExp(`^/evidence/${ID}$`), title: "Evidence", permission: "graph:read", section: "/reports",
    render: ([id]) => <EvidenceView key={id} receiptId={id} /> },
  { path: "/agreements", title: "Agreements", permission: "graph:read", section: "/agreements", nav: "Agreements",
    render: () => <AgreementList /> },
  { path: /^\/agreements\/(.+)$/, title: "Agreement", permission: "graph:read", section: "/agreements",
    render: ([id]) => <AgreementHistory key={id} agreementId={decodeURIComponent(id)} /> },
  { path: "/awaiting", title: "Awaiting your parties", permission: "graph:read", section: "/awaiting", nav: "Awaiting",
    forParties: true, render: () => <Awaiting /> },
  { path: "/contracts", title: "Contracts", permission: "graph:read", section: "/contracts", nav: "Contracts",
    render: () => <ContractList /> },
  { path: "/contracts/adoption", title: "Contract adoption", permission: "graph:read", section: "/contracts",
    render: () => <AdoptionView key={window.location.search} /> },
  { path: "/datasets", title: "Datasets", permission: "graph:read", section: "/datasets", nav: "Datasets",
    render: () => <Datasets key={window.location.search} /> },
  { path: "/endpoints", title: "Endpoint", permission: "graph:read", section: "/datasets",
    render: () => <Endpoints key={window.location.search} /> },
  { path: "/impact", title: "Impact of a change", permission: "graph:read", section: "/datasets",
    render: () => <ImpactView key={window.location.search} /> },
  { path: "/transfers", title: "External transfers", permission: "graph:read", section: "/transfers", nav: "Transfers",
    render: () => <Transfers key={window.location.search} /> },
  { path: "/classification", title: "Classification", permission: "graph:read", section: "/reports",
    render: () => <ClassificationView key={window.location.search} /> },
  { path: "/issue", title: "Issue a report", permission: "report:issue", section: "/issue", nav: "Issue a report",
    render: () => <IssueReport /> },
  { path: "/operations", title: "Operations", permission: "operator:read", section: "/operations", nav: "Operations",
    render: () => <Operations /> },
  { path: /^\/schedules\/([^/]+)$/, title: "Schedule runs", permission: "graph:read", section: "/operations",
    render: ([id]) => <ScheduleRuns key={id} scheduleId={decodeURIComponent(id)} /> },
  { path: "/discovery", title: "Discovery", permission: "registry:write", section: "/discovery", nav: "Discovery",
    render: () => <Discovery /> },
  { path: "/diagnostics", title: "Diagnostics", permission: "diagnostics:read", section: "/diagnostics", nav: "Diagnostics",
    render: () => <Diagnostics /> },
];

export function match(path: string): { route: Route; params: string[] } | null {
  for (const route of ROUTES) {
    if (typeof route.path === "string") {
      if (route.path === path) return { route, params: [] };
    } else {
      const found = route.path.exec(path);
      if (found) return { route, params: found.slice(1) };
    }
  }
  return null;
}
