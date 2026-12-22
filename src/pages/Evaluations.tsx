import { useQuery } from "@tanstack/react-query";
import { Download, LoaderCircle, Target } from "lucide-react";
import type { EvalReport } from "@contracts/types";
import { duration, friendlyFlag, inr } from "@/lib/format";
import { DecisionBadge } from "@/components/DecisionBadge";

const percent = (value: number) => `${(value * 100).toFixed(value === 1 ? 0 : 1)}%`;
const label = (value: string) => value.replaceAll("_", " ");

export default function Evaluations() {
  const { data: report, error } = useQuery({
    queryKey: ["eval-report"],
    queryFn: async () => {
      const response = await fetch("/eval-report.json", { cache: "no-store" });
      if (!response.ok) throw new Error("The evaluation report is not available.");
      return await response.json() as EvalReport;
    },
  });
  if (!report) return <main className="page-container"><div className="center-state">{error ? <p>{error.message}</p> : <LoaderCircle className="animate-spin" />}</div></main>;
  return <main className="page-container">
    <section className="page-intro"><div><p className="eyebrow">Evaluation</p><h1>{report.passed} of {report.claims} gold claims fully correct</h1><p>Fully correct means the decision, the payable amount, all five fields and the fraud flags match. Rules {report.rulesVersion}, {new Date(report.generatedAt).toLocaleDateString("en-IN", { dateStyle: "long" })}.</p></div></section>
    <section className="eval-metrics">
      <div><Target /><span>Decision accuracy<strong>{percent(report.decisionAccuracy)}</strong></span></div>
      <div><Target /><span>Exact payable amount<strong>{percent(report.exactAmountRate)}</strong><small>Mean error {inr(report.meanAbsoluteAmountError)}</small></span></div>
      <div><Target /><span>Field F1<strong>{report.fieldF1.toFixed(3)}</strong><small>Name, dates, diagnosis, total</small></span></div>
      <div><Target /><span>OCR cost per claim<strong>₹{report.estimatedCostPerClaimInr.toFixed(2)}</strong><small>{report.pagesPerClaim} pages at an assumed ₹{report.ocrCostPerPageInr} each</small></span></div>
    </section>
    <p className="method-note">{report.originalFilesRead ? `The original files were read again with ${report.source}.` : "This run used the stored OCR text of the gold files, so it measures extraction and rules, not OCR quality. Run it with the claims pack to include OCR."}</p>

    <section className="eval-table-section"><div className="section-heading"><span>Stress test: {report.stress.passed} of {report.stress.claims} fully correct</span><small>Gold claims with a changed layout, OCR damage or a planted fault</small></div>
      <div className="stress-grid">{Object.entries(report.stress.groups).map(([name, [passed, total]]) => <div key={name}><strong>{passed}/{total}</strong>{name}</div>)}</div>
      <div className="table-scroll"><table className="eval-table"><thead><tr><th>Fraud signal</th><th className="numeric">Caught</th><th className="numeric">Missed</th><th className="numeric">False alarms</th></tr></thead><tbody>{Object.entries(report.stress.fraudByFlag).map(([flag, count]) => <tr key={flag}><td>{friendlyFlag(flag)}</td><td className="numeric">{count.caught}</td><td className="numeric">{count.missed}</td><td className="numeric">{count.falseAlarms}</td></tr>)}</tbody></table></div>
    </section>

    <section className="eval-table-section"><div className="section-heading"><span>Gold claims</span><a href="/eval-report.json" download="starr-eval-report.json"><Download size={15} />Download JSON</a></div><div className="table-scroll"><table className="eval-table"><thead><tr><th>Claim</th><th>Expected</th><th>Actual</th><th className="numeric">Expected payable</th><th className="numeric">Actual payable</th><th className="numeric">Error</th><th>Fields</th></tr></thead><tbody>{report.results.map((row) => <tr key={row.claimId}><td><strong>{row.claimId}</strong></td><td><DecisionBadge decision={row.expectedDecision} /></td><td><DecisionBadge decision={row.actualDecision} /></td><td className="numeric">{inr(row.expectedAmount)}</td><td className="numeric">{inr(row.actualAmount)}</td><td className={row.amountError ? "numeric error-text" : "numeric success-text"}>{inr(row.amountError)}</td><td>{row.fieldsCorrect}/{row.fieldsTotal}</td></tr>)}</tbody></table></div></section>

    <section className="eval-table-section"><div className="section-heading"><span>Median time per step in this run</span></div><ul className="latency-list" style={{ padding: "0 16px" }}>{Object.entries(report.stepLatencyMs).map(([name, value]) => <li key={name}><span>{label(name)}</span><strong>{value < 1 ? "under 1 ms" : duration(value)}</strong></li>)}</ul></section>
    <p className="method-note">Reproduce with <code>npm run eval</code>. No keys, database or claims pack are needed.</p>
  </main>;
}
