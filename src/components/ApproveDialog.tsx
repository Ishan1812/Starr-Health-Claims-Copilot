import { useState, type FormEvent } from "react";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import type { ClaimDetail } from "@contracts/types";
import { decisionLabel, friendlyFlag, inr } from "@/lib/format";

export function ApproveDialog({ claim, officer, coreConfigured, onOpenChange, onSubmit, busy }: {
  claim: ClaimDetail; officer: string; coreConfigured: boolean; onOpenChange: (open: boolean) => void; onSubmit: (remarks: string) => void; busy: boolean;
}) {
  const [remarks, setRemarks] = useState("");
  const flags = [...claim.fraudFlags, ...claim.reviewFlags];
  const needsReason = flags.length > 0;
  function submit(event: FormEvent) {
    event.preventDefault();
    onSubmit(remarks.trim());
  }
  return <Dialog open onOpenChange={onOpenChange}><DialogContent>
    <DialogHeader>
      <DialogTitle>Confirm {decisionLabel(claim.decision).toLowerCase()} · {inr(claim.payableAmount)}</DialogTitle>
      <DialogDescription>{officer} confirms this decision. {coreConfigured ? "It is recorded in the audit trail and sent to the core system." : "It is recorded in the audit trail. The core system is not connected."}</DialogDescription>
    </DialogHeader>
    <form onSubmit={submit} className="space-y-4">
      {needsReason && <p className="form-error">Open signals: {flags.map(friendlyFlag).join(", ")}.</p>}
      <div className="space-y-2"><Label htmlFor="approve-remarks">Remarks {needsReason ? "" : <span className="font-normal text-muted-foreground">(optional)</span>}</Label>
        <Textarea id="approve-remarks" value={remarks} onChange={(event) => setRemarks(event.target.value)} rows={3} required={needsReason} minLength={needsReason ? 10 : undefined} placeholder={needsReason ? "What did you check about these signals?" : "Anything the core record should carry"} /></div>
      <DialogFooter><Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button><Button type="submit" disabled={busy}>{busy ? "Sending…" : coreConfigured ? "Confirm and send" : "Confirm"}</Button></DialogFooter>
    </form>
  </DialogContent></Dialog>;
}
