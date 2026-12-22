import type { Decision } from "@contracts/types";

export function inr(value: number | null | undefined): string {
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(value ?? 0);
}

export function number(value: number): string {
  return new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 }).format(value);
}

export function duration(ms: number | null | undefined): string {
  if (!ms) return "—";
  if (ms < 1_000) return `${ms} ms`;
  if (ms < 60_000) return `${(ms / 1_000).toFixed(1)} s`;
  if (ms < 3_600_000) return `${Math.floor(ms / 60_000)}m ${Math.round(ms % 60_000 / 1_000)}s`;
  if (ms < 86_400_000) return `${(ms / 3_600_000).toFixed(1)} h`;
  return `${(ms / 86_400_000).toFixed(1)} days`;
}

export function dateTime(value: Date | string): string {
  return new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

export function decisionLabel(decision: Decision | null): string {
  return decision ? decision.charAt(0).toUpperCase() + decision.slice(1) : "Pending";
}

const FLAG_LABELS: Record<string, string> = {
  duplicate_bill: "Bill already used on another claim",
  impossible_dates: "Impossible dates",
  total_mismatch: "Total does not match the lines",
  name_age_mismatch: "Name or age differs between documents",
  missing_fields: "Missing information",
  date_mismatch: "Dates differ between documents",
  multiple_bills: "More than one bill",
  core_unavailable: "Core system could not confirm the policy",
  waiting_period_unverified: "Waiting periods not checked",
  sum_insured_missing: "Sum insured unknown",
  policy_unresolved: "Policy plan not confirmed",
  assisted_extraction: "A field was located by the language model",
};

export function friendlyFlag(value: string): string {
  return FLAG_LABELS[value] ?? value.replaceAll("_", " ");
}
