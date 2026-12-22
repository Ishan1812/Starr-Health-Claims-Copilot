import { useState, type FormEvent } from "react";
import { FileText, LoaderCircle, UploadCloud, X } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { uploadClaim } from "@/api/client";

export function UploadClaimDialog({ open, onOpenChange, onUploaded }: { open: boolean; onOpenChange: (open: boolean) => void; onUploaded: (claimId: string) => void }) {
  const [files, setFiles] = useState<File[]>([]);
  const [policyNumber, setPolicyNumber] = useState("");
  const [claimId, setClaimId] = useState("");
  const [busy, setBusy] = useState(false);
  const [network, setNetwork] = useState(true);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    if (!policyNumber.trim() || !files.length) {
      setError("Add a policy number and at least one document.");
      return;
    }
    setBusy(true);
    try {
      const result = await uploadClaim({ policyNumber, claimId, network, files }, setProgress);
      onUploaded(result.claimId);
      onOpenChange(false);
      setFiles([]);
      setClaimId("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Upload failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Ingest a new claim</DialogTitle>
          <DialogDescription>Upload the complete claim pack. OCR and adjudication run asynchronously; you can keep reviewing other claims.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-5">
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2"><Label htmlFor="policy-number">Policy number</Label><Input id="policy-number" value={policyNumber} onChange={(event) => setPolicyNumber(event.target.value)} placeholder="STH2400074" required /></div>
            <div className="space-y-2"><Label htmlFor="claim-id">Claim ID <span className="font-normal text-muted-foreground">(optional)</span></Label><Input id="claim-id" value={claimId} onChange={(event) => setClaimId(event.target.value)} placeholder="Auto-generated" /></div>
          </div>
          <label className="upload-drop" htmlFor="claim-files">
            <UploadCloud size={26} aria-hidden="true" />
            <strong>Choose claim documents</strong>
            <span>PDF, JPG, PNG or TIFF · up to 40 files · 25 MB each</span>
            <input id="claim-files" className="sr-only" type="file" multiple accept=".pdf,.jpg,.jpeg,.png,.tif,.tiff" onChange={(event) => { setFiles([...files, ...event.target.files ?? []]); event.target.value = ""; }} />
          </label>
          {files.length > 0 && <ul className="upload-files">{files.map((file, index) => <li key={`${file.name}-${index}`}><FileText size={16} /><span>{file.name}<small>{(file.size / 1024 / 1024).toFixed(2)} MB</small></span><button type="button" aria-label={`Remove ${file.name}`} onClick={() => setFiles(files.filter((_, position) => position !== index))}><X size={16} /></button></li>)}</ul>}
          <label className="check-row"><input type="checkbox" checked={network} onChange={(event) => setNetwork(event.target.checked)} />Treated at a network hospital</label>
          {error && <p role="alert" className="form-error">{error}</p>}
          <DialogFooter><Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={busy}>Cancel</Button><Button type="submit" disabled={busy || !files.length || !policyNumber.trim()}>{busy ? <LoaderCircle className="animate-spin" /> : <UploadCloud />}{busy ? `Uploading ${Math.round(progress * 100)}%` : "Queue claim"}</Button></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
