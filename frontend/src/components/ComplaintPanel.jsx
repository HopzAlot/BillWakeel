import { useEffect, useState } from "react";
import { getComplaintDestination, buildMailtoLink } from "../services/complaintApi";

// SCRUM-40: where a verified complaint can be sent for a bill's provider.
//
// Props:
//   provider - the bill's provider (full company name OK); the backend
//              normalises it to K-Electric / IESCO / LESCO / SNGPL / SSGC.
//   letter   - optional { subject, body } to attach to the mailto / copy /
//              print actions. When omitted (e.g. before the letter screen in
//              SCRUM-39 lands) the actions work on the contact block alone.
//
// Actions (Brief B3.4): copy to clipboard, download as PDF via the browser's
// print-to-PDF on a print-only layout, and a mailto with subject + body.
// Nothing is ever sent by the app.
export default function ComplaintPanel({ provider, letter }) {
  // null/"" = nothing settled yet for this provider.
  const [result, setResult] = useState({ provider: "", settled: false });
  const [copiedProvider, setCopiedProvider] = useState(null);

  useEffect(() => {
    let cancelled = false;
    getComplaintDestination(provider)
      .then((dest) => {
        if (!cancelled) setResult({ provider, settled: true, destination: dest });
      })
      .catch(() => {
        if (!cancelled)
          setResult({ provider, settled: true, destination: null, error: true });
      });
    return () => {
      cancelled = true;
    };
  }, [provider]);

  // While a new provider's fetch is in flight the result is stale, so the
  // panel shows its loading line again until it settles.
  const stale = !result.settled || result.provider !== provider;
  const destination = stale ? null : result.destination;
  const loading = stale || (!destination && !result.error);
  const copied = copiedProvider === provider;

  // What "copy" puts on the clipboard: the letter when present, otherwise
  // the verified contact block so there is always something useful.
  const copyText = () => {
    if (letter?.body) {
      return [letter.subject, letter.body].filter(Boolean).join("\n\n");
    }
    const lines = [
      `Complaint destination for ${provider}`,
      destination?.office_name,
      destination?.email,
      destination?.phone,
      destination?.postal_address,
    ].filter(Boolean);
    return lines.join("\n");
  };

  async function handleCopy() {
    const text = copyText();
    try {
      await navigator.clipboard.writeText(text);
      setCopiedProvider(provider);
      setTimeout(() => setCopiedProvider(null), 1600);
    } catch {
      // Clipboard API blocked (insecure context, etc): leave the text shown
      // so the user can select it manually.
    }
  }

  function handlePrint() {
    // The print stylesheet (App.css) shows only .print-only.
    window.print();
  }

  const mailto = buildMailtoLink(destination, letter);
  const canMailto = Boolean(mailto.href) && !mailto.tooLong;

  return (
    <section className="complaint-panel" aria-label="File a complaint">
      <h2>Where to file a complaint</h2>

      {loading ? (
        <p role="status">Loading the verified contact…</p>
      ) : destination ? (
        <>
          <dl className="complaint-details">
            {destination.office_name && (
              <div>
                <dt>Office</dt>
                <dd>{destination.office_name}</dd>
              </div>
            )}
            {destination.email && (
              <div>
                <dt>Email</dt>
                <dd>{destination.email}</dd>
              </div>
            )}
            {destination.phone && (
              <div>
                <dt>Phone</dt>
                <dd>{destination.phone}</dd>
              </div>
            )}
            {destination.postal_address && (
              <div>
                <dt>Address</dt>
                <dd>{destination.postal_address}</dd>
              </div>
            )}
          </dl>

          <div className="complaint-actions">
            <button type="button" className="complaint-button" onClick={handleCopy}>
              {copied ? "Copied ✓" : "Copy"}
            </button>
            <button type="button" className="complaint-button" onClick={handlePrint}>
              Download as PDF
            </button>
            {canMailto ? (
              <a className="complaint-button" href={mailto.href}>
                Email {destination.email}
              </a>
            ) : (
              <span className="complaint-note">
                {mailto.href
                  ? "The letter is too long for an e-mail link — use Copy, then paste it into your mail client."
                  : "No verified email address, so use Copy to send the details yourself."}
              </span>
            )}
          </div>

          {destination.source_url && (
            <p className="complaint-source">
              Details recorded from{" "}
              <a href={destination.source_url} target="_blank" rel="noopener noreferrer">
                {destination.source_url.replace(/^https?:\/\//, "")}
              </a>
              {destination.verified_on ? ` on ${destination.verified_on}` : ""}.
            </p>
          )}
        </>
      ) : (
        <p role="status" className="complaint-none">
          No verified complaint details for{" "}
          <strong>{provider || "this provider"}</strong> yet. We only show a
          contact that has been recorded from the company&rsquo;s own official
          page, and none is recorded for this one.
        </p>
      )}

      <p className="complaint-disclaimer">
        Nothing on this page is sent for you — copy, print or open your e-mail
        app and review before you send anything.
      </p>

      {/* Print-only copy: the print stylesheet hides everything else, so the
          browser's "Save as PDF" produces just this block. */}
      <div className="print-only">
        <h1>Complaint details — {provider}</h1>
        {destination && (
          <ul>
            {destination.office_name && <li>Office: {destination.office_name}</li>}
            {destination.email && <li>Email: {destination.email}</li>}
            {destination.phone && <li>Phone: {destination.phone}</li>}
            {destination.postal_address && (
              <li>Address: {destination.postal_address}</li>
            )}
          </ul>
        )}
        {letter?.body && (
          <>
            <h2>Letter</h2>
            {letter.subject && <p><strong>Subject:</strong> {letter.subject}</p>}
            <pre className="print-letter">{letter.body}</pre>
          </>
        )}
      </div>
    </section>
  );
}
