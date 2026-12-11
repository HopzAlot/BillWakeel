// What the app keeps and what it does not (SCRUM-48). Written to be accurate:
// the numbers read from a bill ARE saved; the photo is not; the photo is sent
// to Google's Gemini service to be read.
export default function PrivacyNote() {
  return (
    <aside className="privacy-note" aria-label="Your data">
      <strong>Your data</strong>
      <ul>
        <li>
          The photo or PDF is sent to Google&rsquo;s Gemini service to be read, and
          is deleted from our server as soon as it has been read.
        </li>
        <li>
          The values read from your bill (amounts, units, dates, meter readings)
          and the results are saved in this browser&rsquo;s history so you can come
          back to them.
        </li>
        <li>
          You can delete any bill, or everything, from the History page at any time.
        </li>
      </ul>
    </aside>
  );
}
