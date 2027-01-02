/** Transport only. Confirmation is always a separate explicit request. */
import { fetcher, postJSON } from "./api";
import type {
  RunPrescriptionConfirmRequest,
  RunPrescriptionIntervals,
  RunPrescriptionPreviewRequest,
  RunPrescriptionPreviewResponse,
  RunPrescriptionVersion,
} from "@/lib/types";

export function previewRunPrescription(request: RunPrescriptionPreviewRequest) {
  return postJSON<RunPrescriptionPreviewResponse>("/api/run-prescriptions/preview", request);
}

export function confirmRunPrescription(request: RunPrescriptionConfirmRequest) {
  return postJSON<RunPrescriptionVersion>("/api/run-prescriptions/confirm", request);
}

export function readRunPrescription(id: string, revision: number) {
  return fetcher<RunPrescriptionVersion>(
    `/api/run-prescriptions/${encodeURIComponent(id)}/versions/${revision}`,
  );
}

export function exportRunIntervals(id: string, revision: number) {
  return fetcher<RunPrescriptionIntervals>(
    `/api/run-prescriptions/${encodeURIComponent(id)}/versions/${revision}/intervals`,
  );
}
