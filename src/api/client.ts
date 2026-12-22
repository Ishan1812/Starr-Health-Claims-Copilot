import { useQuery } from "@tanstack/react-query";
import type { ClaimDetail, ClaimSummary, Decision, Metrics } from "@contracts/types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: init?.body instanceof FormData ? init.headers : { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : body.detail?.[0]?.msg || body.error || `Request failed (${response.status})`);
  return body as T;
}

export function useClaimsList() {
  return useQuery({ queryKey: ["claims"], queryFn: () => request<ClaimSummary[]>("/api/workbench/claims"), refetchInterval: 5_000 });
}

export function useClaimMetrics() {
  return useQuery({
    queryKey: ["claims", "metrics"],
    queryFn: () => request<Metrics>("/api/workbench/metrics"),
    refetchInterval: 15_000,
  });
}

export function useCapabilities() {
  return useQuery({ queryKey: ["capabilities"], queryFn: () => request<{ coreConfigured: boolean; foundryConfigured: boolean; azureOcrConfigured: boolean; rulesVersion: string }>("/api/workbench/capabilities") });
}

export function useClaimDetail(id: number | null) {
  return useQuery({
    queryKey: ["claim", id],
    queryFn: () => request<ClaimDetail>(`/api/workbench/claims/${id}`),
    enabled: id !== null,
    refetchInterval: (query) => ["queued", "processing"].includes(query.state.data?.status ?? "") ? 2_000 : false,
  });
}

export function overrideClaim(input: { id: number; decision: Decision; payableAmount: number; reason: string; officer: string }) {
  const { id, ...body } = input;
  return request<ClaimDetail>(`/api/workbench/claims/${id}/override`, { method: "POST", body: JSON.stringify({ decision: body.decision, payable_amount: body.payableAmount, reason: body.reason, officer: body.officer }) });
}

export function submitCore(input: { id: number; officer: string; remarks?: string }) {
  return request<{ status: string; referenceNumber: string; coreConfigured: boolean }>(`/api/workbench/claims/${input.id}/submit-core`, { method: "POST", body: JSON.stringify({ officer: input.officer, remarks: input.remarks || "Reviewed in Starr Claims Copilot" }) });
}

export function reconcileClaim(input: { id: number; officer: string }) {
  return request<{ status: string; referenceNumber: string; payableAmount: number; matched: boolean; differences: string[] }>(`/api/workbench/claims/${input.id}/reconcile`, { method: "POST", body: JSON.stringify({ officer: input.officer, remarks: "Core reconciliation" }) });
}

export function claimChat(input: { id: number; question: string }) {
  return request<{ answer: string; mode: "foundry" | "extractive" }>(`/api/workbench/claims/${input.id}/chat`, { method: "POST", body: JSON.stringify({ question: input.question }) });
}

export function retryClaim(id: number) {
  return request<{ status: string }>(`/api/workbench/claims/${id}/retry`, { method: "POST" });
}

const PART_BYTES = 500 * 1024;

/** Send files in small parts, because serverless hosts reject large request bodies. */
export async function uploadClaim(input: { policyNumber: string; claimId: string; network: boolean; files: File[] }, onProgress: (fraction: number) => void) {
  const total = input.files.reduce((sum, file) => sum + file.size, 0);
  let sent = 0;
  const files = [];
  for (const file of input.files) {
    const uploadId = crypto.randomUUID().replaceAll("-", "");
    for (let start = 0, position = 0; start < file.size; start += PART_BYTES, position += 1) {
      const part = file.slice(start, start + PART_BYTES);
      await request(`/api/uploads/${uploadId}/${position}`, { method: "PUT", body: part, headers: { "Content-Type": "application/octet-stream" } });
      sent += part.size;
      onProgress(sent / total);
    }
    files.push({ upload_id: uploadId, file_name: file.name, content_type: file.type || "application/octet-stream" });
  }
  return request<{ claimId: string }>("/api/claims", {
    method: "POST",
    body: JSON.stringify({ policy_number: input.policyNumber.trim(), claim_id: input.claimId.trim(), network: input.network, files }),
  });
}
