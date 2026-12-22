import { useMemo, useState } from "react";
import { AlertTriangle, ChevronRight, Clock3, FilePlus2, Gauge, Inbox, LoaderCircle, PencilLine, Search, Upload } from "lucide-react";
import { useCapabilities, useClaimDetail, useClaimMetrics, useClaimsList } from "@/api/client";
import { ClaimView } from "@/components/ClaimView";
import { DecisionBadge } from "@/components/DecisionBadge";
import { UploadClaimDialog } from "@/components/UploadClaimDialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { duration, inr } from "@/lib/format";

type Filter = "all" | "attention" | "processing" | "decided";

export default function Workbench() {
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [uploadOpen, setUploadOpen] = useState(false);
  const list = useClaimsList();
  const metrics = useClaimMetrics();
  const capabilities = useCapabilities();
  const claims = useMemo(() => list.data ?? [], [list.data]);

  const activeId = selectedId ?? claims[0]?.id ?? null;

  const filtered = claims.filter((claim) => {
    const matchesSearch = `${claim.claimId} ${claim.patientName} ${claim.policyNumber} ${claim.diagnosis}`.toLowerCase().includes(search.toLowerCase());
    const matchesFilter = filter === "all" || (filter === "attention" && (claim.decision === "query" || claim.status === "failed")) || (filter === "decided" && Boolean(claim.decidedAt)) || (filter === "processing" && ["queued", "processing"].includes(claim.status));
    return matchesSearch && matchesFilter;
  });
  const detail = useClaimDetail(activeId);

  return <main className="workbench-shell">
    <section className="metrics-strip" aria-label="Pilot metrics">
      <div><Inbox size={17} /><span>Awaiting an officer<strong>{metrics.data?.awaitingDecision ?? "—"}</strong></span></div>
      <div><AlertTriangle size={17} /><span>Queries open<strong>{metrics.data?.queries ?? "—"}</strong></span></div>
      <div><Clock3 size={17} /><span>Turnaround, median<strong>{duration(metrics.data?.medianTurnaroundMs)}</strong></span></div>
      <div><Gauge size={17} /><span>Copilot time, median<strong>{duration(metrics.data?.medianProcessingMs)}</strong></span></div>
      <div className="pilot-badge"><PencilLine size={17} /><span>Decided · overridden<strong>{metrics.data ? `${metrics.data.decided} · ${metrics.data.overrides}` : "—"}</strong></span></div>
    </section>
    <div className="workbench-grid">
      <aside className="queue-panel">
        <div className="queue-header"><div><p className="eyebrow">Operations</p><h2>Claims queue</h2></div><Button size="icon" aria-label="Ingest a new claim" onClick={() => setUploadOpen(true)}><FilePlus2 size={18} /></Button></div>
        <div className="queue-search"><Search size={16} /><Input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Claim, patient or policy" aria-label="Search claims" /></div>
        <div className="queue-filters" aria-label="Filter claims">{(["all", "attention", "processing", "decided"] as Filter[]).map((value) => <button key={value} className={filter === value ? "active" : ""} onClick={() => setFilter(value)}>{value === "all" ? "All" : value === "attention" ? "Needs attention" : value === "processing" ? "Processing" : "Decided"}</button>)}</div>
        <div className="queue-list">{list.isLoading ? <div className="queue-loading"><LoaderCircle className="animate-spin" />Loading claims</div> : filtered.length ? filtered.map((claim) => <button key={claim.id} className={claim.id === activeId ? "queue-item active" : "queue-item"} onClick={() => setSelectedId(claim.id)}>
          <div className="queue-item-top"><strong>{claim.claimId}</strong>{claim.status === "ready" ? <DecisionBadge decision={claim.decision} /> : <span className={`queue-status status-${claim.status}`}>{claim.status}</span>}</div>
          <span className="queue-patient">{claim.patientName || "Extracting patient…"}</span>
          <div className="queue-item-bottom"><span>{claim.diagnosis || claim.stage}</span><strong>{claim.payableAmount !== null ? inr(claim.payableAmount) : `${claim.progress}%`}</strong></div>
          {claim.fraudFlags.length > 0 && <span className="queue-flags"><AlertTriangle size={12} />{claim.fraudFlags.length} fraud signal{claim.fraudFlags.length > 1 ? "s" : ""}</span>}
        </button>) : <div className="queue-empty"><Search size={24} /><p>{claims.length ? "No claims match this view." : "No claims yet. Upload a claim pack to start."}</p>{claims.length > 0 && <button onClick={() => { setSearch(""); setFilter("all"); }}>Clear filters</button>}</div>}</div>
        <Button className="upload-main" variant="outline" onClick={() => setUploadOpen(true)}><Upload size={16} />Upload claim pack</Button>
      </aside>
      <section className="claim-panel">
        {detail.isLoading && activeId !== null ? <div className="center-state"><LoaderCircle className="animate-spin" /><p>Loading claim evidence…</p></div> : detail.error ? <div className="center-state"><AlertTriangle /><p>{detail.error.message}</p><Button onClick={() => void detail.refetch()}>Retry</Button></div> : detail.data ? <ClaimView key={detail.data.id} claim={detail.data} capabilities={capabilities.data ?? { coreConfigured: false, foundryConfigured: false, azureOcrConfigured: false }} /> : <div className="center-state"><ChevronRight /><p>Select a claim to review its evidence.</p></div>}
      </section>
    </div>
    <UploadClaimDialog open={uploadOpen} onOpenChange={setUploadOpen} onUploaded={(claimId) => {
      void list.refetch().then((refreshed) => {
        const uploaded = refreshed.data?.find((claim) => claim.claimId === claimId);
        if (uploaded) setSelectedId(uploaded.id);
      });
    }} />
  </main>;
}
