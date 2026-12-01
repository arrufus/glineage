// The graph's colours, apart from the graph so the browser tests can check them without loading Cytoscape.
// Each, the candidate grey included, has at least 3:1 contrast with white, as WCAG asks of lines that carry meaning.
// The text and the table say the same, so colour is never the only way to tell.
export const COLOURS: Record<string, string> = {
  claim_mismatch: "#b42318", expired_but_flowing: "#c4320a", undeclared_flow: "#a15c07",
  out_of_scope_attributes: "#6941c6", drift: "#175cd3", version_lag: "#026aa2", dormant_agreement: "#4e5ba6",
  unverified_agreement: "#667085", governed_flow: "#067647", none: "#344054",
};
export const CANDIDATE = "#868fa0";
