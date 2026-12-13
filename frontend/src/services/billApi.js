
import { API_BASE_URL, USE_MOCK_FINDINGS } from "../config";
import { getMockFindings } from "./mockFindings";
import { sessionHeaders } from "./session";

// A fetch that fails before any response (server down, no connection, blocked by
// the browser) throws a bare TypeError ("Failed to fetch"); say what it means.
export async function apiFetch(url, options) {
  try {
    return await fetch(url, options);
  } catch {
    throw new Error(
      "Could not reach the BillWakeel server. Check your connection and try again in a moment.",
    );
  }
}

async function handleResponse(response) {
  const contentType = response.headers.get("content-type");

  const data = contentType?.includes("application/json")
    ? await response.json()
    : await response.text();

  if (!response.ok) {
    const message =
      typeof data === "string"
        ? data
        : data.detail || data.message || `Request failed (${response.status})`;

    throw new Error(message);
  }

  return data;
}

// Every request carries the caller's X-Session-Id, so the backend only
// ever returns data for this browser's session (SCRUM-42, section 6.6).

// 1. Upload the bill file.
export async function uploadBill(file) {
  const formData = new FormData();
  formData.append("file", file);

  const response = await apiFetch(`${API_BASE_URL}/bills`, {
    method: "POST",
    headers: sessionHeaders(),
    body: formData,
  });

  return handleResponse(response);
}

// 2. Extract fields from an uploaded bill.
export async function extractBill(billId) {
  const response = await apiFetch(
    `${API_BASE_URL}/bills/${encodeURIComponent(billId)}/extract`,
    { method: "POST", headers: sessionHeaders() },
  );

  return handleResponse(response);
}

// 3. Save the user's corrected extraction.
export async function saveExtraction(billId, extraction) {
  const response = await apiFetch(
    `${API_BASE_URL}/bills/${encodeURIComponent(billId)}/extraction`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json", ...sessionHeaders() },
      body: JSON.stringify(extraction),
    },
  );

  return handleResponse(response);
}

// 4. Get the tariff findings (discrepancies with cited clauses) for a bill.
// Returns a FindingsResponse:
// { bill_id, findings[], recalculated_total_pkr, model, warnings[] }.
// Each finding includes an `explanation` string. See backend/models/finding.py.
export async function getFindings(billId) {
  if (USE_MOCK_FINDINGS) {
    return getMockFindings(billId);
  }

  const response = await apiFetch(
    `${API_BASE_URL}/bills/${encodeURIComponent(billId)}/findings`,
    { headers: sessionHeaders() },
  );

  return handleResponse(response);
}

// 4c. Draft a dispute letter from the bill's verified findings (SCRUM-38/39).
// tone is "polite", "firm" or "blunt". Returns { subject, body,
// cited_clause_ids, disclaimer, tone, prompt_version, model }. A 409 means
// there is nothing verified to dispute: the thrown error carries `status`.
export async function createLetter(billId, tone) {
  const response = await apiFetch(
    `${API_BASE_URL}/bills/${encodeURIComponent(billId)}/letter`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json", ...sessionHeaders() },
      body: JSON.stringify({ tone }),
    },
  );

  if (response.status === 409) {
    const error = new Error("nothing-to-dispute");
    error.status = 409;
    throw error;
  }

  return handleResponse(response);
}

// 4b. Run the whole pipeline once (SCRUM-41): extraction if missing, tariff
// check, citation verification and the comparison with earlier bills. Returns
// a PipelineResponse: { bill_id, steps[{name, status, detail}], extraction,
// findings (null when the bill could not be checked), anomalies[] }.
// Call it after the user's corrections are saved. See backend/models/pipeline.py.
export async function analyseBillPipeline(billId) {
  if (USE_MOCK_FINDINGS) {
    const findings = await getMockFindings(billId);
    return { bill_id: billId, steps: [], extraction: null, findings, anomalies: [] };
  }

  const response = await apiFetch(
    `${API_BASE_URL}/bills/${encodeURIComponent(billId)}/analyse`,
    { method: "POST", headers: sessionHeaders() },
  );

  return handleResponse(response);
}

// 5. List this session's past bills (newest first). Each row has
// bill_id, filename, utility, provider, billing_month, units_consumed,
// total_payable_by_due_date and findings_count.
export async function getHistory(utility) {
  const url =
    `${API_BASE_URL}/history` +
    (utility ? `?utility=${encodeURIComponent(utility)}` : "");
  const response = await apiFetch(url, { headers: sessionHeaders() });
  return handleResponse(response);
}

// 6. One bill's saved extraction, findings and warnings for the detail view.
export async function getHistoryBill(billId) {
  const response = await apiFetch(
    `${API_BASE_URL}/history/${encodeURIComponent(billId)}`,
    { headers: sessionHeaders() },
  );
  return handleResponse(response);
}

// 7. Delete one bill and everything saved about it (SCRUM-48). 404 if it is
// not in this session.
export async function deleteBill(billId) {
  const response = await apiFetch(
    `${API_BASE_URL}/history/${encodeURIComponent(billId)}`,
    { method: "DELETE", headers: sessionHeaders() },
  );
  return handleResponse(response);
}

// 8. Delete everything saved for this browser session (SCRUM-48). Returns
// { deleted: <number of bills> }.
export async function deleteAllMyData() {
  const response = await apiFetch(`${API_BASE_URL}/history`, {
    method: "DELETE",
    headers: sessionHeaders(),
  });
  return handleResponse(response);
}
