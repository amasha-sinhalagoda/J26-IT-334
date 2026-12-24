import type { LandslideAssessment, LandslideAssessmentInput } from "../types/assessment";

export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");

export class AssessmentApiError extends Error {
  constructor(message: string, public readonly status?: number) {
    super(message);
    this.name = "AssessmentApiError";
  }
}

export async function createLandslideAssessment(input: LandslideAssessmentInput): Promise<LandslideAssessment> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/api/v1/landslide/assess`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    });
  } catch {
    throw new AssessmentApiError(`Cannot reach the backend at ${API_BASE_URL}. Start the API and try again.`);
  }

  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body?.detail;
    const message = typeof detail === "string"
      ? detail
      : Array.isArray(detail)
        ? detail.map((item) => item.msg).join("; ")
        : `Assessment failed (${response.status}).`;
    throw new AssessmentApiError(message, response.status);
  }
  return body as LandslideAssessment;
}
