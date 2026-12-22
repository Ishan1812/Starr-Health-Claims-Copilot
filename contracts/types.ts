
export const DECISIONS = ["approve", "partial", "reject", "query"] as const;
export type Decision = (typeof DECISIONS)[number];
export type ClaimStatus = "queued" | "processing" | "ready" | "failed";
export type DocumentType = "bill" | "discharge" | "prescription" | "id" | "lab" | "other";

export interface SourceRef {
  fileName: string;
  pageNumber: number;
  excerpt: string;
  /** Position on the page as fractions of its width and height: left, top, right, bottom. */
  box?: [number, number, number, number];
}

export interface ClaimFields {
  patient_name: string;
  admission_date: string;
  discharge_date: string;
  diagnosis: string;
  total_billed: number;
}

export interface LineItem {
  id: string;
  description: string;
  category: string;
  billedAmount: number;
  allowedAmount: number;
  payableAmount: number;
  reason: string;
  clauseIds: string[];
  source: SourceRef;
}

export interface PolicyDetails {
  policyNumber: string;
  plan: string;
  memberName: string;
  age: number;
  gender: string;
  dateOfBirth: string;
  sumInsured: number;
  firstPolicyStartDate: string;
}

export interface PolicyCitation {
  clauseId: string;
  title: string;
  text: string;
  plan?: string;
}

export interface AdjudicationResult {
  decision: Decision;
  payable_amount: number;
  fields: ClaimFields;
  fraud_flags: string[];
  review_flags?: string[];
  claim_type?: string;
  network?: boolean;
  calculation?: Array<{ label: string; amount: number; clause: string }>;
  reasons: string[];
  line_items: LineItem[];
  citations: PolicyCitation[];
  field_sources: Partial<Record<keyof ClaimFields, SourceRef>>;
  policy?: PolicyDetails;
  bill_number?: string;
  printed_total?: number;
  calculated_total?: number;
  applied_rules: string[];
  extraction_warnings: string[];
}

export interface ClaimResult extends AdjudicationResult {
  evaluated_at: string;
  rules_version: string;
  clause_interpretation?: {
    clauses: Array<{ clauseId: string; quote: string; interpretation: string }>;
    rejected_quotes: number;
    unlisted_items: Array<{ description: string; opinion: string }>;
    uncertainties: string[];
  } | null;
  officer_override?: {
    officer: string;
    reason: string;
    at: string;
    previousDecision: Decision;
    previousAmount: number;
  };
  telemetry: {
    steps: Array<{ name: string; durationMs: number }>;
    pages: number;
    ocrProvider: string;
    inputTokens: number;
    outputTokens: number;
    estimatedCostInr: number;
  };
}

export interface ClaimSummary {
  id: number;
  claimId: string;
  policyNumber: string;
  status: ClaimStatus;
  progress: number;
  stage: string;
  decision: Decision | null;
  payableAmount: number | null;
  patientName: string;
  diagnosis: string;
  totalBilled: number;
  fraudFlags: string[];
  reviewFlags: string[];
  plan: string;
  createdAt: Date | string;
  updatedAt: Date | string;
  processingMs: number | null;
  decidedBy: string | null;
  decidedAt: string | null;
}

export interface ClaimDocumentView {
  id: number;
  fileName: string;
  documentType: DocumentType;
  pageNumber: number;
  text: string;
  confidence: number;
  url: string | null;
  imageUrl: string | null;
}

export interface AuditEventView {
  id: number;
  actor: string;
  action: string;
  reason: string;
  payload: Record<string, unknown>;
  createdAt: Date | string;
  hash: string;
}

export interface ClaimDetail extends ClaimSummary {
  result: ClaimResult | null;
  error: string | null;
  documents: ClaimDocumentView[];
  audit: AuditEventView[];
  auditIntact: boolean;
  coreReference: string | null;
  coreStatus: string | null;
}

export interface EvalRow {
  claimId: string;
  case: string;
  group: string;
  expectedDecision: Decision;
  actualDecision: Decision;
  expectedAmount: number;
  actualAmount: number;
  amountError: number;
  fieldsCorrect: number;
  fieldsTotal: number;
  expectedFlags: string[];
  actualFlags: string[];
  passed: boolean;
}

export interface EvalScore {
  claims: number;
  passed: number;
  decisionAccuracy: number;
  exactAmountRate: number;
  meanAbsoluteAmountError: number;
  fieldF1: number;
  fieldF1ByField: Record<string, number>;
  fraudPrecision: number;
  fraudRecall: number;
  fraudByFlag: Record<string, { caught: number; falseAlarms: number; missed: number }>;
}

export interface EvalReport extends EvalScore {
  generatedAt: string;
  rulesVersion: string;
  source: string;
  originalFilesRead: boolean;
  estimatedCostPerClaimInr: number;
  pagesPerClaim: number;
  ocrCostPerPageInr: number;
  stepLatencyMs: Record<string, number>;
  stress: EvalScore & { groups: Record<string, [number, number]>; failures: EvalRow[] };
  results: EvalRow[];
}

export interface Metrics {
  total: number;
  ready: number;
  awaitingDecision: number;
  decided: number;
  processing: number;
  failed: number;
  queries: number;
  medianProcessingMs: number;
  medianTurnaroundMs: number;
  oldestWaitingMs: number;
  overrides: number;
  overrideRate: number;
  estimatedCostInr: number;
  stepLatencyMs: Record<string, number>;
}
