// BillWakeel lightweight sessions (SCRUM-42, section 6.6).
//
// The app has no accounts or passwords: a random UUID is created on first
// visit, kept in localStorage, and sent as the X-Session-Id header on every
// request. The backend scopes all bill data to that session. If the user
// clears localStorage the next visit simply starts a new, empty session.

const KEY = "billwakeel.session";

function randomUuid() {
  // crypto.randomUUID exists in every modern browser; the fallback covers
  // older Safari where it was missing.
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  const bytes = new Uint8Array(16);
  if (typeof crypto !== "undefined" && crypto.getRandomValues) {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < 16; i += 1) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  // RFC 4122 version 4 bits.
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return [
    hex.slice(0, 8),
    hex.slice(8, 12),
    hex.slice(12, 16),
    hex.slice(16, 20),
    hex.slice(20),
  ].join("-");
}

export function getSessionId() {
  try {
    const existing = window.localStorage.getItem(KEY);
    if (existing) {
      return existing;
    }
    const fresh = randomUuid();
    window.localStorage.setItem(KEY, fresh);
    return fresh;
  } catch {
    // localStorage can be unavailable (private-mode edge cases, or a
    // browser with storage disabled). Return an empty id: the backend
    // treats it as "no session" and returns an empty history rather than
    // leaking another user's bills.
    return "";
  }
}

export function sessionHeaders() {
  return { "X-Session-Id": getSessionId() };
}

// Start a new session id (used after "delete all my data", so the old id is
// not reused). Returns the new id, or "" when storage is unavailable.
export function resetSession() {
  try {
    const fresh = randomUuid();
    window.localStorage.setItem(KEY, fresh);
    return fresh;
  } catch {
    return "";
  }
}
