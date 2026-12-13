// Shows what each pipeline step did (SCRUM-41), so a bill that was not
// checked says so and why, instead of looking like "no problems found".
// Status is written in words, not only colour.

const STEP_LABELS = {
  extraction: "Reading your bill",
  grounding: "Checking against the published tariff",
  guardrails: "Verifying each cited clause",
  anomaly: "Comparing with your earlier bills",
};

const STATUS_LABELS = {
  ok: "Done",
  skipped: "Not run",
  failed: "Failed",
};

// Extraction is "skipped" when the bill was already read, which is a good
// thing, not a step that did not happen: "Not run" read like a problem.
function statusLabel(step) {
  if (step.name === "extraction" && step.status === "skipped") return "Already done";
  return STATUS_LABELS[step.status] || step.status;
}

const ANOMALY_LABELS = {
  consumption_spike: "Unusual electricity use",
  amount_spike: "Unusual bill amount",
  estimated_reading: "Estimated meter reading",
  low_bill: "Bill is low for the units used",
  consumption_drop: "Electricity use has dropped",
};

export default function PipelineSteps({ steps = [], anomalies = [] }) {
  if (steps.length === 0 && anomalies.length === 0) return null;

  return (
    <section className="pipeline-steps" aria-label="What was checked">
      {steps.length > 0 && (
        <>
          <h2>What was checked</h2>
          <ol>
            {steps.map((step) => (
              <li key={step.name} className={`pipeline-step pipeline-step-${step.name === "extraction" && step.status === "skipped" ? "ok" : step.status}`}>
                <strong>{STEP_LABELS[step.name] || step.name}</strong>
                {": "}
                <span>{statusLabel(step)}</span>
                {step.detail && <p>{step.detail}</p>}
              </li>
            ))}
          </ol>
        </>
      )}

      {anomalies.length > 0 && (
        <>
          <h2>Worth a look</h2>
          <ul>
            {anomalies.map((flag, index) => (
              <li key={`${flag.kind}-${index}`} className="anomaly-flag">
                <strong>{ANOMALY_LABELS[flag.kind] || flag.kind}</strong>
                <p>{flag.explanation}</p>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
