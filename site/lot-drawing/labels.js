import { showValue } from "./format.js";

/**
 * The label pinned to a yard's gap line: "{name} {measured} · {detail} {required}".
 *
 * The required value goes before any trailing ", …" note in the detail. A row with no detail
 * of its own (such as the garage and shed row) says "needs" for a minimum or "at most" for a
 * maximum, so the reader can tell which way the limit runs.
 */
export function yardLabel(row) {
  const required = showValue(row.required, row.unit);
  const detail = row.detail || (row.limit === "max" ? "at most" : row.limit === "min" ? "needs" : "");
  const comma = detail.indexOf(",");
  const rest = comma === -1 ? `${detail} ${required}` : `${detail.slice(0, comma)} ${required}${detail.slice(comma)}`;
  return `${row.name} ${showValue(row.measured, row.unit)} · ${rest.trim()}`;
}
