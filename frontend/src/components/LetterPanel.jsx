import { useEffect, useRef, useState } from "react";
import { createLetter } from "../services/billApi";

// SCRUM-39: draft a dispute letter in a chosen tone, then let the user edit it.
//
// Props:
//   billId         - the bill the findings belong to
//   findings       - the FindingsResponse; the draft is cleared when it changes,
//                    because a letter must never describe stale findings
//   onLetterChange - called with { subject, body } (or null) so the complaint
//                    panel can copy, print or email the user's edited text
//
// Nothing is sent by the app: the user reviews, edits and sends the letter.

const TONES = [
  { value: "polite", label: "Polite" },
  { value: "firm", label: "Firm" },
  { value: "blunt", label: "No More Mr. Nice Guy" },
];

const GENERIC_DISCLAIMER =
  "A draft from BillWakeel is not legal advice. Check every figure against your bill before you send it. The app sends nothing: you review and send the letter yourself.";

export default function LetterPanel({ billId, findings, onLetterChange }) {
  const [tone, setTone] = useState("polite");
  const [draft, setDraft] = useState(null); // { subject, body, disclaimer, tone }
  const [text, setText] = useState("");
  const [edited, setEdited] = useState(false);
  const [isDrafting, setIsDrafting] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const requestId = useRef(0);

  // New findings: drop the old draft (and any request still in flight).
  const firstRender = useRef(true);
  useEffect(() => {
    if (firstRender.current) {
      firstRender.current = false;
      return;
    }
    requestId.current += 1;
    setDraft((previous) => {
      if (previous) setNotice("Your findings changed, so the earlier draft was cleared.");
      return null;
    });
    setText("");
    setEdited(false);
    setError("");
    setIsDrafting(false);
  }, [findings]);

  useEffect(() => {
    onLetterChange?.(draft ? { subject: draft.subject, body: text } : null);
  }, [draft, text, onLetterChange]);

  async function handleDraft() {
    if (isDrafting) return;
    if (edited && !window.confirm("Drafting again replaces the changes you made to the letter. Continue?")) {
      return;
    }

    const thisRequest = requestId.current + 1;
    requestId.current = thisRequest;
    setIsDrafting(true);
    setError("");
    setNotice("");

    try {
      const letter = await createLetter(billId, tone);
      if (thisRequest !== requestId.current) return;
      setDraft(letter);
      setText(letter.body);
      setEdited(false);
    } catch (err) {
      if (thisRequest !== requestId.current) return;
      setError(
        err.status === 409
          ? "There is nothing verified to dispute here, so no letter was drafted."
          : err.message || "Unable to draft the letter.",
      );
    } finally {
      if (thisRequest === requestId.current) setIsDrafting(false);
    }
  }

  const toneChanged = draft && draft.tone !== tone;

  return (
    <section className="letter-panel" aria-label="Dispute letter">
      <h2>Dispute letter</h2>

      <fieldset disabled={isDrafting}>
        <legend>Tone</legend>
        {TONES.map((option) => (
          <label key={option.value} className="letter-tone">
            <input
              type="radio"
              name="letter-tone"
              value={option.value}
              checked={tone === option.value}
              onChange={() => setTone(option.value)}
            />{" "}
            {option.label}
          </label>
        ))}
      </fieldset>

      <button type="button" onClick={handleDraft} disabled={isDrafting}>
        {isDrafting ? "Drafting..." : draft ? "Draft again" : "Draft letter"}
      </button>
      {toneChanged && (
        <p role="status">Choose “Draft again” to rewrite the letter in this tone.</p>
      )}

      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert">{error}</p>}

      {draft && (
        <>
          <label htmlFor="letter-text">Your letter (you can edit it)</label>
          <textarea
            id="letter-text"
            rows={18}
            value={text}
            onChange={(event) => {
              setText(event.target.value);
              setEdited(true);
            }}
          />
          <p>
            Wording written by {draft.model === "template" ? "BillWakeel's standard text" : "the AI"};
            every amount and clause comes from the checked findings. Changing the figures yourself
            makes the letter your own, not a checked one.
          </p>
        </>
      )}

      {/* Always visible, drafted or not. */}
      <p className="letter-disclaimer">{draft ? draft.disclaimer : GENERIC_DISCLAIMER}</p>
    </section>
  );
}
