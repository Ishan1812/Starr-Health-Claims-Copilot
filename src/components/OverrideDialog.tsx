import { useState, type FormEvent } from "react";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { ClaimDetail, Decision } from "@contracts/types";

interface OverrideInput { decision: Decision; payableAmount: number; reason: string; officer: string }

export function OverrideDialog({ claim, officer, open, onOpenChange, onSubmit, busy }: {
  claim: ClaimDetail;
  officer: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSubmit: (input: OverrideInput) => void;
  busy: boolean;
}) {
  const [decision, setDecision] = useState<Decision>(claim.decision ?? "query");
  const [amount, setAmount] = useState(String(claim.payableAmount ?? 0));
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  function submit(event: FormEvent) {
    event.preventDefault();
    if (reason.trim().length < 10) {
      setError("Give a specific reason of at least 10 characters for the audit trail.");
      return;
    }
    onSubmit({ decision, payableAmount: Number(amount), reason, officer });
  }

  return <Dialog open={open} onOpenChange={onOpenChange}>
    <DialogContent>
      <DialogHeader><DialogTitle>Override automated recommendation</DialogTitle><DialogDescription>{officer} is changing this result. The original, the change and the reason are added to the audit trail.</DialogDescription></DialogHeader>
      <form onSubmit={submit} className="space-y-4">
        <div className="grid grid-cols-2 gap-4">
          <div className="space-y-2"><Label>Decision</Label><Select value={decision} onValueChange={(value) => setDecision(value as Decision)}><SelectTrigger><SelectValue /></SelectTrigger><SelectContent><SelectItem value="approve">Approve</SelectItem><SelectItem value="partial">Partial</SelectItem><SelectItem value="reject">Reject</SelectItem><SelectItem value="query">Query</SelectItem></SelectContent></Select></div>
          <div className="space-y-2"><Label htmlFor="override-amount">Payable amount (₹)</Label><Input id="override-amount" type="number" min="0" step="1" value={amount} onChange={(event) => setAmount(event.target.value)} required /></div>
        </div>
        <div className="space-y-2"><Label htmlFor="override-reason">Reason</Label><Textarea id="override-reason" value={reason} onChange={(event) => setReason(event.target.value)} placeholder="e.g. Discharge correction verified with hospital on call; invoice reference…" rows={4} required /></div>
        {error && <p role="alert" className="form-error">{error}</p>}
        <DialogFooter><Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button><Button type="submit" disabled={busy}>{busy ? "Recording…" : "Record override"}</Button></DialogFooter>
      </form>
    </DialogContent>
  </Dialog>;
}
