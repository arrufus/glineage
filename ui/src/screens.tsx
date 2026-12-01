import { useEffect, useState } from "react";
import { api, ApiError, type ReportPage } from "./api/client";

export type Screen = { path: string; title: string; permission: string; render: () => React.JSX.Element };

function ReportList() {
  const [reports, setReports] = useState<ReportPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api<ReportPage>("/api/v1/reports")
      .then(setReports)
      .catch((reason: ApiError) => setError(reason.message));
  }, []);
  if (error) return <p role="alert">The reports couldn't be read: {error}</p>;
  if (!reports) return <p aria-live="polite">Reading issued reports…</p>;
  if (!reports.items.length) return <p>No reports have been issued yet.</p>;
  return (
    <table>
      <caption>Issued reports, newest first, at checkpoint {reports.checkpoint}</caption>
      <thead>
        <tr>
          <th scope="col">Report end</th>
          <th scope="col">Environment</th>
          <th scope="col">Rule version</th>
          <th scope="col">Issued</th>
          <th scope="col">Primary findings</th>
        </tr>
      </thead>
      <tbody>
        {reports.items.map((item) => (
          <tr key={item.reportId}>
            <td>{item.reportEnd}</td>
            <td>{item.environment}</td>
            <td>{item.ruleVersion}</td>
            <td>
              {item.issuedAt} by {item.issuedBy}
            </td>
            <td>
              {Object.entries(item.findingCounts.byPrimary)
                .filter(([, count]) => count)
                .map(([code, count]) => `${count} ${code.replaceAll("_", " ")}`)
                .join(", ") || "None"}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Later() {
  return <p>This screen arrives in a later step of M10.</p>;
}

// Each screen needs one grant. The API checks every request too, so hiding a screen is for clarity, not control.
export const SCREENS: Screen[] = [
  { path: "/reports", title: "Reports", permission: "graph:read", render: () => <ReportList /> },
  { path: "/graph", title: "Graph", permission: "graph:read", render: () => <Later /> },
  { path: "/agreements", title: "Agreements", permission: "graph:read", render: () => <Later /> },
  { path: "/issue", title: "Issue a report", permission: "report:issue", render: () => <Later /> },
  { path: "/operations", title: "Operations", permission: "operator:read", render: () => <Later /> },
  { path: "/diagnostics", title: "Diagnostics", permission: "diagnostics:read", render: () => <Later /> },
];
