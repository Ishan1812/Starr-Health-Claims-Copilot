import { useState, type FormEvent } from "react";
import { BookOpenCheck, Bot, CheckCircle2, ChevronRight, CircleAlert, Clock3, FileSearch, Landmark, LoaderCircle, MessageSquareText, PencilLine, RotateCcw, Send, ShieldAlert } from "lucide-react";
import { toast } from "sonner";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { claimChat, overrideClaim, reconcileClaim, retryClaim, submitCore } from "@/api/client";
import { useOfficer } from "@/lib/officer";
import { ApproveDialog } from "./ApproveDialog";
import type { ClaimDetail, SourceRef } from "@contracts/types";
import { dateTime, decisionLabel, duration, friendlyFlag, inr } from "@/lib/format";
import { DecisionBadge } from "./DecisionBadge";
import { EvidenceViewer } from "./EvidenceViewer";
import { LineItemsTable } from "./LineItemsTable";
import { OverrideDialog } from "./OverrideDialog";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Textarea } from "@/components/ui/textarea";

interface Capabilities { coreConfigured: boolean; foundryConfigured: boolean; azureOcrConfigured: boolean }
type Tab = "review" | "calculation" | "audit" | "chat";
type ChatMessage = { role: "user" | "assistant"; text: string; mode?: string };

export function ClaimView({ claim, capabilities }: { claim: ClaimDetail; capabilities: Capabilities }) {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<Tab>("review");
  const [documentId, setDocumentId] = useState<number | null>(claim.documents.find((document) => document.documentType === "bill")?.id ?? claim.documents[0]?.id ?? null);
  const [source, setSource] = useState<SourceRef | null>(null);
  const { officer } = useOfficer();
  const [overrideOpen, setOverrideOpen] = useState(false);
  const [approveOpen, setApproveOpen] = useState(false);
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const result = claim.result;
  const interpretation = result?.clause_interpretation;

  const refresh = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["claim", claim.id] }),
      queryClient.invalidateQueries({ queryKey: ["claims"] }),
      queryClient.invalidateQueries({ queryKey: ["claims", "metrics"] }),
    ]);
  };
  const overrideMutation = useMutation({
    mutationFn: overrideClaim,
    onSuccess: async () => { toast.success("Override recorded in the audit trail"); setOverrideOpen(false); await refresh(); },
    onError: (error) => toast.error(error.message),
  });
  const submitMutation = useMutation({
    mutationFn: submitCore,
    onSuccess: async (response) => {
      setApproveOpen(false);
      if (response.coreConfigured) toast.success(`Decision submitted${response.referenceNumber ? ` · ${response.referenceNumber}` : ""}`);
      else toast.success("Decision recorded. The core system is not connected.");
      await refresh();
    },
    onError: async (error) => { toast.error(error.message); await refresh(); },
  });
  const retryMutation = useMutation({ mutationFn: retryClaim, onSuccess: refresh, onError: (error) => toast.error(error.message) });
  const reconcileMutation = useMutation({
    mutationFn: reconcileClaim,
    onSuccess: async (response) => {
      if (response.matched) toast.success(`Core matches: ${response.status}, ${inr(response.payableAmount)}`);
      else toast.error(`Core does not match: ${response.differences.join("; ")}`);
      await refresh();
    },
    onError: (error) => toast.error(error.message),
  });
  const chatMutation = useMutation({
    mutationFn: claimChat,
    onSuccess: (response, variables) => setMessages((current) => [...current.filter((message) => !(message.role === "assistant" && message.text === "Reading claim evidence…")), { role: "user", text: variables.question }, { role: "assistant", text: response.answer, mode: response.mode }]),
    onError: (error, variables) => setMessages((current) => [...current.filter((message) => message.text !== "Reading claim evidence…"), { role: "user", text: variables.question }, { role: "assistant", text: `I couldn't answer: ${error.message}` }]),
  });

  function selectSource(next: SourceRef) {
    setSource(next);
    const match = claim.documents.find((document) => document.fileName === next.fileName && document.pageNumber === next.pageNumber);
    if (match) setDocumentId(match.id);
  }

  function ask(value: string) {
    const clean = value.trim();
    if (clean.length < 3 || chatMutation.isPending) return;
    setMessages((current) => [...current, { role: "assistant", text: "Reading claim evidence…" }]);
    setQuestion("");
    chatMutation.mutate({ id: claim.id, question: clean });
  }

  function submitChat(event: FormEvent) { event.preventDefault(); ask(question); }
  const flags = [...(result?.fraud_flags ?? []), ...(result?.review_flags ?? [])];
  const selectedDocument = claim.documents.find((document) => document.id === documentId) ?? claim.documents[0];
  const fieldLabels: Array<{ key: "patient_name" | "admission_date" | "discharge_date" | "diagnosis" | "total_billed"; label: string }> = [
    { key: "patient_name", label: "Patient name" }, { key: "admission_date", label: "Admission" },
    { key: "discharge_date", label: "Discharge" }, { key: "diagnosis", label: "Diagnosis" }, { key: "total_billed", label: "Total billed" },
  ];

  if (!result) return <section className="claim-processing">
    <div className="processing-icon">{claim.status === "failed" ? <CircleAlert size={30} /> : <FileSearch size={30} />}</div>
    <p className="eyebrow">{claim.claimId}</p><h1>{claim.status === "failed" ? "This claim could not be processed" : "Reading this claim"}</h1>
    <p>{claim.status === "failed" ? claim.error : claim.stage}</p>
    {claim.status === "failed" && <Button onClick={() => retryMutation.mutate(claim.id)} disabled={retryMutation.isPending}><RotateCcw />Try again</Button>}
    {claim.status !== "failed" && <><Progress value={claim.progress} className="w-full max-w-md" /><span>{claim.progress}% · You can review another claim while this runs.</span></>}
  </section>;

  return <>
    <section className="claim-header">
      <div className="claim-title"><div className="claim-id-line"><span>{claim.claimId}</span><DecisionBadge decision={claim.decision} />{result.officer_override && <span className="override-badge">Officer overridden</span>}</div><h1>{claim.patientName}</h1><p>{claim.diagnosis} <span>·</span> {claim.policyNumber} <span>·</span> {claim.plan}</p></div>
      <div className="claim-payable"><span>{claim.coreReference ? `In core · ${claim.coreReference}` : claim.decidedAt ? "Confirmed payable" : "Recommended payable"}</span><strong>{inr(claim.payableAmount)}</strong><small>of {inr(claim.totalBilled)} billed</small></div>
      <div className="claim-actions">
        <Button variant="outline" onClick={() => setOverrideOpen(true)}><PencilLine />Override</Button>
        {claim.coreReference
          ? <Button variant="outline" onClick={() => reconcileMutation.mutate({ id: claim.id, officer })} disabled={reconcileMutation.isPending}><RotateCcw className={reconcileMutation.isPending ? "animate-spin" : ""} />Check against core</Button>
          : claim.decidedAt && !capabilities.coreConfigured
            ? <Button variant="outline" disabled><CheckCircle2 />Confirmed by {claim.decidedBy}</Button>
            : <Button onClick={() => setApproveOpen(true)}>{capabilities.coreConfigured ? <Landmark /> : <CheckCircle2 />}{claim.decidedAt ? "Send to core again" : "Confirm decision"}</Button>}
      </div>
    </section>
    {result.officer_override && <div className="override-banner"><PencilLine size={17} /><span><strong>{result.officer_override.officer}</strong> changed {decisionLabel(result.officer_override.previousDecision)} / {inr(result.officer_override.previousAmount)} to {decisionLabel(result.decision)} / {inr(result.payable_amount)}. {result.officer_override.reason}</span></div>}
    <div className="claim-tabs" role="tablist" aria-label="Claim detail">
      <button role="tab" aria-selected={tab === "review"} className={tab === "review" ? "active" : ""} onClick={() => setTab("review")}><FileSearch size={16} />Evidence review</button>
      <button role="tab" aria-selected={tab === "calculation"} className={tab === "calculation" ? "active" : ""} onClick={() => setTab("calculation")}><BookOpenCheck size={16} />Policy & calculation</button>
      <button role="tab" aria-selected={tab === "audit"} className={tab === "audit" ? "active" : ""} onClick={() => setTab("audit")}><Clock3 size={16} />Audit <span>{claim.audit.length}</span></button>
      <button role="tab" aria-selected={tab === "chat"} className={tab === "chat" ? "active" : ""} onClick={() => setTab("chat")}><MessageSquareText size={16} />Officer chat</button>
    </div>

    {tab === "review" && <section className="review-tab">
      <div className="review-grid">
        <EvidenceViewer documents={claim.documents} selectedDocument={selectedDocument} source={source} onSelect={(id) => { setDocumentId(id); setSource(null); }} />
        <aside className="extracted-panel">
          <div className="section-heading"><span>Extracted fields</span><small>Select to see the source <ChevronRight size={12} /></small></div>
          <dl className="field-list">{fieldLabels.map(({ key, label }) => {
            const fieldSource = result.field_sources[key];
            return <div key={key}><dt>{label}</dt><dd>{fieldSource ? <button className={source === fieldSource ? "field-value selected" : "field-value"} onClick={() => selectSource(fieldSource)}>{key === "total_billed" ? inr(result.fields[key]) : result.fields[key] || "Not extracted"}<FileSearch size={13} /></button> : <span>{result.fields[key] || "Not extracted"}</span>}</dd></div>;
          })}</dl>
          <div className="fraud-section"><div className="section-heading"><span>Fraud and quality</span><small>{flags.length} open</small></div>
            {flags.length ? <ul className="fraud-list">{flags.map((flag) => <li key={flag} className={result.fraud_flags.includes(flag) ? "" : "review-flag"}><ShieldAlert size={16} /><span><strong>{friendlyFlag(flag)}</strong></span></li>)}</ul> : <div className="no-signals"><CheckCircle2 size={18} /><span>No signals on this claim.</span></div>}
            {result.extraction_warnings.length > 0 && <ul className="fraud-list">{result.extraction_warnings.map((warning) => <li key={warning} className="review-flag"><CircleAlert size={15} /><span>{warning}</span></li>)}</ul>}
          </div>
          <div className="processing-facts"><div><span>Pipeline</span><strong>{duration(claim.processingMs)}</strong></div><div><span>OCR provider</span><strong>{result.telemetry.ocrProvider === "azure-document-intelligence" ? "Azure DI" : "Local OCR"}</strong></div><div><span>Est. cost</span><strong>₹{result.telemetry.estimatedCostInr.toFixed(2)}</strong></div></div>
        </aside>
      </div>
      <div className="line-section"><div className="section-heading"><span>Charges</span><small>Select a charge to see it on the bill</small></div><LineItemsTable lines={result.line_items} onSource={selectSource} /></div>
    </section>}

    {tab === "calculation" && <section className="calculation-tab">
      <div className="calculation-summary"><div><span>How this figure was reached</span><h2>{inr(result.payable_amount)} of {inr(claim.totalBilled)}</h2><p>Policy rules in code calculate every amount. The language model only explains clauses and cannot change a figure.</p></div><dl><div><dt>Rules version</dt><dd>{result.rules_version}</dd></div><div><dt>Claim type</dt><dd>{result.claim_type || "Not determined"}</dd></div><div><dt>Evaluated</dt><dd>{dateTime(result.evaluated_at)}</dd></div></dl></div>
      {result.calculation && <div className="reason-block"><h3>Step by step</h3><ol className="waterfall">{result.calculation.map((step, index) => <li key={index}><span>{step.label}</span><small>{step.clause && `Clause ${step.clause}`}</small><strong className="numeric">{inr(step.amount)}</strong></li>)}</ol></div>}
      <div className="reason-block"><h3>Decision reasons</h3><ol>{result.reasons.map((reason, index) => <li key={`${reason}-${index}`}>{reason}</li>)}</ol></div>
      <div className="line-section"><div className="section-heading"><span>Every charge</span><small>With its reason and clause</small></div><LineItemsTable lines={result.line_items} detailed onSource={selectSource} /></div>
      <div className="policy-grid"><div><h3>Policy wording citations</h3>{result.citations.length ? result.citations.map((citation) => <article className="clause" key={citation.clauseId}><span>Clause {citation.clauseId}</span><h4>{citation.title}</h4><p>{citation.text}</p></article>) : <p>No limiting clause applied; standard in-patient coverage applies.</p>}</div><div><h3>How the clauses apply</h3>{interpretation?.clauses.length ? <>{interpretation.clauses.map((item) => <article className="clause" key={item.clauseId + item.quote}><span>Clause {item.clauseId}</span><p>“{item.quote}”</p><p>{item.interpretation}</p></article>)}
          {interpretation.unlisted_items.map((item) => <p className="llm-reasoning" key={item.description}><strong>{item.description}:</strong> {item.opinion}</p>)}
          {interpretation.uncertainties.length > 0 && <p className="llm-reasoning">To check: {interpretation.uncertainties.join(" ")}</p>}
          <p className="small-note">Written by the language model. Each quote was checked against the policy text{interpretation.rejected_quotes > 0 ? `, and ${interpretation.rejected_quotes} that did not match were removed` : ""}.</p></>
          : <div className="integration-note"><Bot size={20} /><p>{capabilities.foundryConfigured ? "No clause needed interpreting on this claim." : "The language model is not connected. The calculation above does not depend on it."}</p></div>}<h3 className="telemetry-title">Step latency</h3><ul className="latency-list">{result.telemetry.steps.map((step) => <li key={step.name}><span>{step.name.replaceAll("_", " ")}</span><strong>{duration(step.durationMs)}</strong></li>)}</ul></div></div>
    </section>}

    {tab === "audit" && <section className="audit-tab"><div className="section-heading"><span>Audit trail</span><small className={claim.auditIntact ? "audit-status" : "audit-status broken"}>{claim.auditIntact ? <CheckCircle2 size={14} /> : <ShieldAlert size={14} />}{claim.auditIntact ? `${claim.audit.length} events, chain verified` : "An event was changed after it was recorded"}</small></div>{claim.audit.length ? <ol className="audit-timeline">{claim.audit.map((event) => <li key={event.id}><span className="audit-node" /><div><div className="audit-meta"><strong>{event.action}</strong><time>{dateTime(event.createdAt)}</time></div><p>{event.reason}</p><span className="audit-actor">{event.actor}{event.hash && ` · ${event.hash}`}</span>{Object.keys(event.payload).length > 0 && <details><summary>Event metadata</summary><pre>{JSON.stringify(event.payload, null, 2)}</pre></details>}</div></li>)}</ol> : <div className="empty-state">No audit events recorded.</div>}</section>}

    {tab === "chat" && <section className="chat-tab"><div className="chat-intro"><Bot size={24} /><div><h2>Ask about this claim</h2><p>Answers use only this claim’s documents, its policy clauses and its calculation, with page references.</p></div><span className={capabilities.foundryConfigured ? "mode-live" : "mode-fallback"}>{capabilities.foundryConfigured ? "Language model connected" : "Rule-based answers"}</span></div>
      <div className="chat-messages">{messages.length === 0 && <div className="chat-empty"><MessageSquareText size={26} /><p>Try one of these, or type your own question.</p><div>{["Why is this the payable amount?", "Are there any fraud signals?", "What is the diagnosis, and where is it written?"].map((suggestion) => <button key={suggestion} onClick={() => ask(suggestion)}>{suggestion}</button>)}</div></div>}{messages.map((message, index) => <div key={index} className={`chat-message ${message.role}`}><span>{message.role === "user" ? "You" : message.mode === "foundry" ? "Copilot" : "Copilot (rule-based)"}</span><p>{message.text}</p></div>)}</div>
      <form className="chat-form" onSubmit={submitChat}><Textarea value={question} onChange={(event) => setQuestion(event.target.value)} placeholder="Ask about a field, clause, deduction or signal…" rows={2} aria-label="Question about this claim" /><Button type="submit" disabled={question.trim().length < 3 || chatMutation.isPending}>{chatMutation.isPending ? <LoaderCircle className="animate-spin" /> : <Send />}Ask claim</Button></form>
    </section>}
    {approveOpen && <ApproveDialog claim={claim} officer={officer} coreConfigured={capabilities.coreConfigured} onOpenChange={setApproveOpen} busy={submitMutation.isPending} onSubmit={(remarks) => submitMutation.mutate({ id: claim.id, officer, remarks })} />}
    {overrideOpen && <OverrideDialog claim={claim} officer={officer} open onOpenChange={setOverrideOpen} busy={overrideMutation.isPending} onSubmit={(input) => overrideMutation.mutate({ id: claim.id, ...input })} />}
  </>;
}
