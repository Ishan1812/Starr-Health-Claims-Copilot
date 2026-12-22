import { Check, CircleAlert, CircleDollarSign, CircleHelp } from "lucide-react";
import type { Decision } from "@contracts/types";
import { decisionLabel } from "@/lib/format";

export function DecisionBadge({ decision }: { decision: Decision | null }) {
  const Icon = decision === "approve" ? Check : decision === "partial" ? CircleDollarSign : decision === "reject" ? CircleAlert : CircleHelp;
  return <span className={`decision-badge decision-${decision ?? "pending"}`}><Icon size={13} aria-hidden="true" />{decisionLabel(decision)}</span>;
}
