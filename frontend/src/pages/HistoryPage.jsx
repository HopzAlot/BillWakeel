import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import FindingsView from "../components/FindingsView";
import { deleteAllMyData, deleteBill, getHistory, getHistoryBill } from "../services/billApi";
import { resetSession } from "../services/session";
import PrivacyNote from "../components/PrivacyNote";
import HistoryChart from "../components/HistoryChart";

function formatPkr(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return null;
  }
  return `Rs ${Number(value).toLocaleString("en-PK", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

// A bill shows as checked only once it has an extraction; before that the
// detail endpoint 404s, so we say "not checked yet" rather than imply a
// clean bill (Brief E1 / 9.2 item 3).
function isExtracted(bill) {
  return bill.provider !== null || bill.billing_month !== null;
}

function HistoryPage() {
  const [bills, setBills] = useState(null);
  const [error, setError] = useState("");
  const [selectedId, setSelectedId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [detailError, setDetailError] = useState("");
  const [isDetailLoading, setIsDetailLoading] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [notice, setNotice] = useState("");

  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    getHistory()
      .then((rows) => {
        if (!cancelled) setBills(rows);
      })
      .catch((err) => {
        if (!cancelled) setError(err.message || "Could not load your history.");
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  function openBill(bill) {
    if (!bill || !isExtracted(bill)) return;
    setIsDetailLoading(true);
    setDetail(null);
    setDetailError("");
    getHistoryBill(bill.bill_id)
      .then(setDetail)
      .catch((err) => setDetailError(err.message || "Could not load this bill."))
      .finally(() => setIsDetailLoading(false));
    // Expand in place; keep the list so the user can pick another bill.
    setSelectedId(bill.bill_id);
  }

  function closeBill() {
    setSelectedId(null);
    setDetail(null);
    setDetailError("");
  }

  async function handleDeleteBill(bill) {
    if (isDeleting) return;
    if (!window.confirm("Delete this bill and everything saved about it? This cannot be undone.")) return;
    setIsDeleting(true);
    setError("");
    try {
      await deleteBill(bill.bill_id);
      setBills((rows) => rows.filter((row) => row.bill_id !== bill.bill_id));
      if (selectedId === bill.bill_id) closeBill();
      setNotice("That bill was deleted.");
    } catch (err) {
      setError(err.message || "Could not delete this bill.");
    } finally {
      setIsDeleting(false);
    }
  }

  async function handleDeleteAll() {
    if (isDeleting) return;
    if (!window.confirm("Delete all the bills saved in this browser, with their findings? This cannot be undone.")) return;
    setIsDeleting(true);
    setError("");
    try {
      const result = await deleteAllMyData();
      resetSession();
      setBills([]);
      closeBill();
      setNotice(`Deleted ${result.deleted} bill${result.deleted === 1 ? "" : "s"} and everything saved about them.`);
    } catch (err) {
      setError(err.message || "Could not delete your data.");
    } finally {
      setIsDeleting(false);
    }
  }

  return (
    <main className="history-page">
      <h1>Your bill history</h1>
      <p>
        The bills you have uploaded and checked in this browser. Clearing your
        browser data starts a fresh history.
      </p>

      <PrivacyNote />

      {notice && <p role="status">{notice}</p>}
      {error && (
        <div role="alert" className="history-error">
          <p>{error}</p>
          <button
            type="button"
            onClick={() => {
              setError("");
              setReloadKey((k) => k + 1);
            }}
          >
            Try again
          </button>
        </div>
      )}

      {!bills && !error && (
        <p role="status" className="history-loading">
          Loading your bills…
        </p>
      )}

      {bills && bills.length > 0 && <HistoryChart bills={bills} />}

      {bills && bills.length === 0 && !error && (
        <div className="history-empty" role="status">
          <p>No bills yet.</p>
          <Link to="/upload" className="primary-button">
            Upload your first bill <span aria-hidden="true">↗</span>
          </Link>
        </div>
      )}

      {bills && bills.length > 0 && (
        <ul className="history-list">
          {bills.map((bill) => {
            const total = formatPkr(bill.total_payable_by_due_date);
            const extracted = isExtracted(bill);
            const open = bill.bill_id === selectedId;
            return (
              <li key={bill.bill_id} className="history-row">
                <div className="history-row-main">
                  <div className="history-row-top">
                    <strong>
                      {bill.provider || bill.filename || "Unknown provider"}
                    </strong>
                    <span className="history-month">
                      {bill.billing_month || "Month not read"}
                    </span>
                  </div>

                  <dl className="history-row-meta">
                    <div>
                      <dt>Units</dt>
                      <dd>
                        {bill.units_consumed ?? "—"}
                      </dd>
                    </div>
                    <div>
                      <dt>Payable</dt>
                      <dd>{total ?? "—"}</dd>
                    </div>
                    <div>
                      <dt>Findings</dt>
                      <dd>
                        {extracted
                          ? bill.findings_count
                          : "not checked"}
                      </dd>
                    </div>
                  </dl>
                </div>

                <button
                  type="button"
                  className="history-toggle"
                  disabled={!extracted}
                  onClick={() => (open ? closeBill() : openBill(bill))}
                  aria-expanded={open}
                >
                  {extracted ? (open ? "Hide details" : "View details") : "Check on the upload page"}
                </button>
                <button
                  type="button"
                  className="history-delete"
                  disabled={isDeleting}
                  onClick={() => handleDeleteBill(bill)}
                >
                  Delete this bill
                </button>

                {open && (
                  <div className="history-detail">
                    {isDetailLoading && (
                      <p role="status">Loading this bill…</p>
                    )}
                    {detailError && <p role="alert" className="history-error">{detailError}</p>}
                    {detail && (
                      <FindingsView
                        findings={{
                          findings: detail.findings,
                          warnings: detail.warnings,
                          recalculated_total_pkr: undefined,
                        }}
                      />
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}

      {bills && bills.length > 0 && (
        <p>
          <button
            type="button"
            className="history-delete-all"
            disabled={isDeleting}
            onClick={handleDeleteAll}
          >
            Delete all my data
          </button>
        </p>
      )}
    </main>
  );
}

export default HistoryPage;
