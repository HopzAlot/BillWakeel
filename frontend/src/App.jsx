import { useEffect, useState } from "react";
import { BrowserRouter, Routes, Route, Link } from "react-router-dom";
import HomePage from "./pages/HomePage";
import UploadPage from "./pages/UploadPage";
import HistoryPage from "./pages/HistoryPage";
import "./App.css";

const DEMO_KEY = "billwakeel.demo";

// Redacted demo mode (SCRUM-48): blurs the file name, dates and meter readings
// on screen so a live demo with a real bill does not show them. It changes only
// what is displayed; nothing is stored differently.
function useDemoMode() {
  const [on, setOn] = useState(() => {
    try {
      return window.localStorage.getItem(DEMO_KEY) === "1";
    } catch {
      return false;
    }
  });

  useEffect(() => {
    document.body.classList.toggle("demo-redacted", on);
    try {
      window.localStorage.setItem(DEMO_KEY, on ? "1" : "0");
    } catch {
      // storage unavailable: the toggle still works for this visit
    }
  }, [on]);

  return [on, setOn];
}

function App() {
  const [demo, setDemo] = useDemoMode();

  return (
    <BrowserRouter>
      <header className="app-header">
        <Link to="/" className="brand">
          BillWakeel
        </Link>

        <nav>
          <Link to="/">Home</Link>
          <Link to="/upload">Upload Bill</Link>
          <Link to="/history">History</Link>
        </nav>

        <button
          type="button"
          className="demo-toggle"
          aria-pressed={demo}
          onClick={() => setDemo(!demo)}
        >
          Demo mode: {demo ? "on (details hidden)" : "off"}
        </button>
      </header>

      <Routes>
        <Route path="/" element={<HomePage />} />
        <Route path="/upload" element={<UploadPage />} />
        <Route path="/history" element={<HistoryPage />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;
