import { apiFetch } from "./billApi";
import { API_BASE_URL } from "../config";

// Many e-mail clients (and the mailto scheme) truncate subject/body at a few
// thousand characters. Longer than this, we hide mailto and fall back to copy.
const MAILTO_LIMIT = 1800;

// GET /complaint-destinations/{provider}. The provider may be the full
// company name the bill printed; the backend normalises it.
export async function getComplaintDestination(provider) {
  const response = await apiFetch(
    `${API_BASE_URL}/complaint-destinations/${encodeURIComponent(provider)}`,
  );
  if (response.status === 404) {
    // No verified contact for this provider. Return null so the UI can say
    // so instead of throwing.
    return null;
  }
  if (!response.ok) {
    throw new Error(`Could not load complaint details (${response.status}).`);
  }
  return response.json();
}

// Build a mailto: link that is safe for & , % and new lines (Brief B8).
// Every component is percent-encoded, so a subject or body containing "&",
// "%" or line breaks can never split the link or inject extra parameters.
//
// Returns { href, tooLong }:
//   href    - "mailto:..." ready for an <a href>, or null when there is no
//             verified email address.
//   tooLong - true when the encoded link would exceed the practical mailto
//             size limit; the UI should then offer copy instead.
export function buildMailtoLink(destination, letter) {
  if (!destination || !destination.email) {
    return { href: null, tooLong: false };
  }

  const subject = letter?.subject || "Dispute of utility bill charges";
  const body = letter?.body || "";

  // Encode each part on its own so "&" and "%" in the text become %26 / %25,
  // and new lines become %0A, none of which can break out of the value.
  const href =
    `mailto:${encodeURIComponent(destination.email)}` +
    `?subject=${encodeURIComponent(subject)}` +
    `&body=${encodeURIComponent(body)}`;

  return { href, tooLong: href.length > MAILTO_LIMIT };
}
