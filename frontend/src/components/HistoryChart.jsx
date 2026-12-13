import { useEffect, useRef, useState } from "react";

// A bar chart of the session's bills over time (SCRUM-46): units used, or the
// amount payable by the due date. Plain SVG, no chart library, so it adds
// nothing to the bundle and scales with its container.
//
// Bills are placed by billing month (oldest first). A bill with no month, or
// with no value for the chosen measure, is left out and counted in a note, so
// the chart never implies data the bill did not have.
//
// Electricity units (kWh) and gas units (HM3) are different measures, so each
// has its own chart and they never share an axis.

const MEASURES = {
  units: {
    label: "Electricity units",
    field: "units_consumed",
    utility: "electricity",
    format: (v) => String(Math.round(v * 100) / 100),
  },
  gas: {
    label: "Gas used (HM3)",
    field: "units_consumed",
    utility: "gas",
    // Gas use is often below 1 HM3, so keep three decimals.
    format: (v) => String(Math.round(v * 1000) / 1000),
  },
  payable: {
    label: "Amount payable (Rs)",
    field: "total_payable_by_due_date",
    format: (v) => Number(v).toLocaleString("en-PK", { maximumFractionDigits: 0 }),
  },
};

const DEFAULT_WIDTH = 640;
const HEIGHT = 260;
const PAD = { top: 24, right: 12, bottom: 44, left: 52 };

const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// "2026-04" -> ["Apr", "2026"]: two short lines fit under a narrow bar where the
// seven-character form overlaps its neighbours.
function monthLabel(month) {
  const [year, number] = month.split("-");
  return [MONTH_NAMES[Number(number) - 1] ?? number, year];
}

function niceMax(value) {
  if (value <= 0) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  const scaled = value / power;
  const nice = scaled <= 1 ? 1 : scaled <= 2 ? 2 : scaled <= 5 ? 5 : 10;
  return nice * power;
}

function chartPoints(bills, measure) {
  const { field, utility } = MEASURES[measure];
  return bills
    .filter((bill) => !utility || bill.utility === utility)
    .filter((bill) => bill.billing_month && bill[field] !== null && bill[field] !== undefined && !Number.isNaN(Number(bill[field])))
    .map((bill) => ({ id: bill.bill_id, month: bill.billing_month, value: Number(bill[field]), provider: bill.provider }))
    .sort((a, b) => a.month.localeCompare(b.month));
}

// The chart is drawn at the width it is shown at, so its text stays a readable
// size on a phone instead of shrinking with the picture.
function useWidth() {
  const ref = useRef(null);
  const [width, setWidth] = useState(DEFAULT_WIDTH);

  useEffect(() => {
    const element = ref.current;
    if (!element || typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(([entry]) => {
      setWidth(Math.max(260, Math.floor(entry.contentRect.width)));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return [ref, width];
}

export default function HistoryChart({ bills }) {
  const [chosen, setMeasure] = useState(null);
  const [frameRef, WIDTH] = useWidth();
  // Offer only the measures that have enough bills to make a chart.
  const available = Object.keys(MEASURES).filter((key) => chartPoints(bills, key).length >= 2);
  const measure = available.includes(chosen) ? chosen : (available[0] ?? "units");
  const config = MEASURES[measure];
  const points = chartPoints(bills, measure);
  // A gas bill is not "missing" from the electricity chart, and the reverse.
  const relevant = config.utility
    ? bills.filter((bill) => !bill.utility || bill.utility === config.utility || bill.utility === "unknown")
    : bills;
  const left_out = relevant.length - points.length;

  if (points.length < 2) {
    return (
      <section ref={frameRef} className="history-chart" aria-label="Bills over time">
        <h2>Over time</h2>
        <p className="history-chart-empty" role="status">
          Add at least two bills of the same type with a billing month to see how they change.
        </p>
      </section>
    );
  }

  const max = niceMax(Math.max(...points.map((p) => p.value)));
  const innerW = WIDTH - PAD.left - PAD.right;
  const innerH = HEIGHT - PAD.top - PAD.bottom;
  const slot = innerW / points.length;
  const barW = Math.min(48, slot * 0.6);
  const ticks = [0, 0.5, 1].map((fraction) => ({ y: PAD.top + innerH * (1 - fraction), value: max * fraction }));
  const summary = points.map((p) => `${p.month}: ${config.format(p.value)}`).join("; ");

  return (
    <section ref={frameRef} className="history-chart" aria-label="Bills over time">
      <h2>Over time</h2>

      <div className="history-chart-measure" role="group" aria-label="What to chart">
        {available.map((key) => (
          <button
            key={key}
            type="button"
            aria-pressed={measure === key}
            className={measure === key ? "is-active" : ""}
            onClick={() => setMeasure(key)}
          >
            {MEASURES[key].label}
          </button>
        ))}
      </div>

      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img"
        aria-label={`${config.label} by billing month. ${summary}.`}
        className="history-chart-svg"
      >
        {ticks.map((tick) => (
          <g key={tick.y}>
            <line x1={PAD.left} x2={WIDTH - PAD.right} y1={tick.y} y2={tick.y} className="chart-grid" />
            <text x={PAD.left - 8} y={tick.y + 4} textAnchor="end" className="chart-axis">
              {config.format(tick.value)}
            </text>
          </g>
        ))}

        {points.map((p, i) => {
          const h = (p.value / max) * innerH;
          const x = PAD.left + slot * i + (slot - barW) / 2;
          const y = PAD.top + innerH - h;
          return (
            <g key={p.id}>
              <rect x={x} y={y} width={barW} height={Math.max(h, 1)} className="chart-bar" rx="3">
                <title>{`${p.month}${p.provider ? `, ${p.provider}` : ""}: ${config.format(p.value)}`}</title>
              </rect>
              <text x={x + barW / 2} y={y - 6} textAnchor="middle" className="chart-value">
                {config.format(p.value)}
              </text>
              <text x={x + barW / 2} y={HEIGHT - PAD.bottom + 16} textAnchor="middle" className="chart-axis">
                <tspan x={x + barW / 2}>{monthLabel(p.month)[0]}</tspan>
                <tspan x={x + barW / 2} dy="14">{monthLabel(p.month)[1]}</tspan>
              </text>
            </g>
          );
        })}
      </svg>

      {left_out > 0 && (
        <p className="history-chart-note">
          {left_out} bill{left_out === 1 ? "" : "s"} left out: no billing month or no {config.label.toLowerCase()} was read.
        </p>
      )}
    </section>
  );
}
