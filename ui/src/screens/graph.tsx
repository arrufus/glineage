import cytoscape from "cytoscape";
import { useEffect, useMemo, useRef, useState } from "react";
import { CANDIDATE, COLOURS } from "../colours";
import { Failure, Loading, words } from "../components";
import { Link, query, useNavigate, withQuery } from "../routing";
import { FINDING_CODES } from "../findings";
import { endpointPath } from "./registers";
import { edgeLabel, edgeQuery, reportPath, useReport, type Report, type Row } from "./reports";

type Source = Parameters<typeof useReport>[0];

// Cytoscape adds an inline stylesheet to give its container a position, unless an element with this ID exists. The
// Content Security Policy refuses inline styles, so styles.css sets the position and an empty marker takes the ID.
const CYTOSCAPE_STYLESHEET = "__________cytoscape_stylesheet";
function markCytoscapeStylesheet() {
  if (document.getElementById(CYTOSCAPE_STYLESHEET)) return;
  const marker = document.createElement("meta");
  marker.id = CYTOSCAPE_STYLESHEET;
  document.head.append(marker);
}
// Above this many endpoints, the graph opens on one neighbourhood. ?limit= changes it for a view.
const NEIGHBOURHOOD_ABOVE = 40;

type Link_ = { source: string; target: string; primary: string; rows: number; dashed: boolean };

function rank(code: string | null | undefined) {
  const index = FINDING_CODES.indexOf(code as (typeof FINDING_CODES)[number]);
  return index < 0 ? FINDING_CODES.length : index;
}

/** One drawn link for each provider and consumer pair, coloured by the highest-precedence primary finding among its
 * rows. The table below lists every row as the report gives it. */
function links(report: Report): Link_[] {
  const pairs = new Map<string, Link_>();
  for (const row of report.rows) {
    const key = `${row.edge.providerId}\n${row.edge.consumerId}`;
    const found = pairs.get(key);
    const primary = row.primary ?? "none";
    if (!found) pairs.set(key, { source: row.edge.providerId, target: row.edge.consumerId, primary, rows: 1, dashed: false });
    else pairs.set(key, { ...found, rows: found.rows + 1, primary: rank(primary) < rank(found.primary) ? primary : found.primary });
  }
  const candidates = new Map<string, Link_>();
  for (const item of report.inferredCandidates ?? []) {
    const key = `${item.edge.providerId}\n${item.edge.consumerId}`;
    if (!candidates.has(key)) candidates.set(key, { source: item.edge.providerId, target: item.edge.consumerId, primary: "candidate", rows: 0, dashed: true });
  }
  return [...pairs.values(), ...candidates.values()];
}

export function GraphScreen() {
  const navigate = useNavigate();
  const [reportEnd, setReportEnd] = useState(query("reportEnd") ?? "");
  const [environment, setEnvironment] = useState(query("environment") ?? "");
  const request: Record<string, string> = {};
  if (query("reportEnd")) request.reportEnd = query("reportEnd")!;
  if (query("environment")) request.environment = query("environment")!;
  return (
    <>
      <form className="inline-form" aria-label="Choose what to draw" onSubmit={(event) => {
        event.preventDefault();
        navigate(withQuery("/graph", { reportEnd, environment, limit: query("limit") }));
      }}>
        <label>Report end <input value={reportEnd} onChange={(event) => setReportEnd(event.target.value)} placeholder="now" /></label>
        <label>Environment <input value={environment} onChange={(event) => setEnvironment(event.target.value)} placeholder="production" /></label>
        <button type="submit">Draw</button>
      </form>
      <ReportGraph key={JSON.stringify(request)} source={{ kind: "preview", request }} />
    </>
  );
}

export function ReportGraph({ source }: { source: Source }) {
  const { data, error, pending } = useReport(source);
  if (error) return <Failure message={error} />;
  if (!data) return <Loading what="the report" pending={pending} />;
  return <GraphView report={data} source={source} />;
}

function GraphView({ report, source }: { report: Report; source: Source }) {
  const all = useMemo(() => links(report), [report]);
  const endpoints = useMemo(() => [...new Set(all.flatMap((item) => [item.source, item.target]))].sort(), [all]);
  const limit = Number(query("limit") ?? NEIGHBOURHOOD_ABOVE);
  const busiest = useMemo(() => {
    const counts = new Map<string, number>();
    for (const row of report.rows) {
      if (!row.primary || row.primary === "governed_flow") continue;
      for (const endpoint of [row.edge.providerId, row.edge.consumerId]) counts.set(endpoint, (counts.get(endpoint) ?? 0) + 1);
    }
    return [...endpoints].sort((left, right) => (counts.get(right) ?? 0) - (counts.get(left) ?? 0) || left.localeCompare(right))[0];
  }, [report, endpoints]);
  const [centre, setCentre] = useState<string | null>(endpoints.length > limit ? busiest ?? null : null);
  const [steps, setSteps] = useState(1);
  // A neighbourhood holds the endpoints within some steps of the centre, whichever way the edges point.
  const reached = useMemo(() => {
    if (!centre) return null;
    const found = new Set([centre]);
    for (let step = 0; step < steps; step += 1) {
      for (const item of all) {
        if (found.has(item.source) || found.has(item.target)) {
          found.add(item.source);
          found.add(item.target);
        }
      }
    }
    return found;
  }, [all, centre, steps]);
  const shown = reached ? all.filter((item) => reached.has(item.source) && reached.has(item.target)) : all;
  // Widening helps only while an edge leads out of the neighbourhood.
  const widens = Boolean(reached) && all.some((item) => reached!.has(item.source) !== reached!.has(item.target));
  const nodes = [...new Set(shown.flatMap((item) => [item.source, item.target]))].sort();
  const counted = shown.filter((item) => !item.dashed);
  const candidates = shown.filter((item) => item.dashed).length;
  const container = useRef<HTMLDivElement>(null);
  const drawn = JSON.stringify(shown.map((item) => ({ source: item.source, target: item.target, primary: item.primary,
    colour: item.dashed ? CANDIDATE : COLOURS[item.primary], dashed: item.dashed })));

  useEffect(() => {
    if (!container.current) return;
    markCytoscapeStylesheet();
    const graph = cytoscape({
      container: container.current,
      elements: [
        ...nodes.map((id) => ({ data: { id, label: id } })),
        ...shown.map((item, index) => ({
          data: { id: `link-${index}`, source: item.source, target: item.target, colour: item.dashed ? CANDIDATE : COLOURS[item.primary],
                  label: item.dashed ? "inferred" : item.rows > 1 ? `${item.rows} datasets` : "" },
          classes: item.dashed ? "candidate" : "",
        })),
      ],
      style: [
        { selector: "node", style: { label: "data(label)", "font-size": 11, "background-color": "#344054", color: "#1b1f24",
                                     "text-valign": "bottom", "text-margin-y": 4 } },
        { selector: "edge", style: { width: 3, "line-color": "data(colour)", "target-arrow-color": "data(colour)",
                                     "target-arrow-shape": "triangle", "curve-style": "bezier", label: "data(label)", "font-size": 10 } },
        { selector: "edge.candidate", style: { "line-style": "dashed", width: 2 } },
      ],
      layout: { name: "cose", animate: false },
      userZoomingEnabled: true,
    });
    // The first draw marks when the graph has opened, for the browser tests' timing and any page monitor.
    graph.one("render", () => performance.mark("glineage:graph-drawn"));
    graph.on("tap", "node", (event) => {
      setCentre(event.target.id());
      setSteps(1);
    });
    return () => graph.destroy();
    // The drawn description holds everything the graph shows.
  }, [drawn]); // eslint-disable-line react-hooks/exhaustive-deps

  const present = FINDING_CODES.filter((code) => counted.some((item) => item.primary === code));
  return (
    <>
      <p><Link to={reportPath(source)}>Open the report this graph draws</Link></p>
      <p aria-live="polite" className="summary" data-testid="graph-summary">
        {centre ? `Within ${steps} ${steps === 1 ? "step" : "steps"} of ${centre}: ` : "The whole environment: "}
        {nodes.length} endpoints and {counted.reduce((sum, item) => sum + item.rows, 0)} edges, drawn as {counted.length}{" "}
        {counted.length === 1 ? "line" : "lines"} coloured by primary finding.{" "}
        {candidates === 1 ? "1 inferred candidate is dashed and not counted."
          : candidates ? `${candidates} inferred candidates are dashed and not counted.` : "No inferred candidates."}
      </p>
      <div className="filters">
        <label>
          Centre on{" "}
          <select value={centre ?? ""} onChange={(event) => { setCentre(event.target.value || null); setSteps(1); }}>
            <option value="">The whole environment</option>
            {endpoints.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
        </label>
        {centre && (
          <>
            <button type="button" disabled={!widens} onClick={() => setSteps(steps + 1)}>Widen by one step</button>
            <button type="button" disabled={steps === 1} onClick={() => setSteps(steps - 1)}>Narrow by one step</button>
            <Link to={endpointPath(centre)}>What {centre} provides and consumes</Link>
          </>
        )}
      </div>
      <div ref={container} className="graph" role="img" data-edges={drawn}
        aria-label="Graph of endpoints and edges. The table below lists the same edges." />
      <ul className="legend" aria-label="Colours">
        {present.map((code) => (
          <li key={code}><span className="swatch" aria-hidden="true" style={{ backgroundColor: COLOURS[code] }} />{words(code)}</li>
        ))}
        {candidates > 0 && <li><span className="swatch candidate" aria-hidden="true" />inferred candidate, not counted</li>}
      </ul>
      <EdgeTable rows={report.rows} source={source} />
      {report.inferredCandidates?.length ? (
        <table>
          <caption>Inferred candidates, which are not counted</caption>
          <thead><tr><th scope="col">Edge</th><th scope="col">Dataset</th><th scope="col">Event time</th></tr></thead>
          <tbody>
            {report.inferredCandidates.map((item, index) => (
              <tr key={index} data-candidate="true">
                <td>{edgeLabel(item.edge)}</td>
                <td>{item.edge.dataset.namespace} / {item.edge.dataset.name}</td>
                <td>{item.eventTime}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </>
  );
}

function EdgeTable({ rows, source }: { rows: Row[]; source: Source }) {
  return (
    <table>
      <caption>Every edge in the report, whatever the graph shows</caption>
      <thead><tr><th scope="col">Edge</th><th scope="col">Dataset</th><th scope="col">Primary finding</th></tr></thead>
      <tbody>
        {rows.map((row) => (
          <tr key={`${edgeLabel(row.edge)} ${row.edge.dataset.name}`} data-primary={row.primary ?? "none"}>
            <td><Link to={withQuery(reportPath(source, "/edge").split("?")[0], {
              ...(source.kind === "preview" ? source.request : {}), ...edgeQuery(row.edge) })}>{edgeLabel(row.edge)}</Link></td>
            <td>{row.edge.dataset.namespace} / {row.edge.dataset.name}</td>
            <td>{words(row.primary)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
