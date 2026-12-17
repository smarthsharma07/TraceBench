import { lazy, Suspense } from "react";
import './App.css';
import Showcase from "./components/Showcase";
import ClosingSection from "./components/ClosingSection";
import { Link, Route, Routes } from "react-router-dom";
import Workspace from "./pages/Workspace";

const RunDetails = lazy(() => import("./pages/RunDetails"));

function LandingPage() {
  return (
    <>
      <main className="landing">
        <nav className="navbar">
          <div className="brand">
            <span className="brand-icon">T.</span>
            TRACEBENCH
          </div>

          <span className="nav-label">
            API PERFORMANCE LABORATORY
          </span>
        </nav>

        <section className="hero">
          <span className="eyebrow">
            ENGINEERED FOR RELIABILITY
          </span>

          <h1>
            Your APIs deserve
            <br />
            a <span>stress test.</span>
          </h1>

          <p>
            Benchmark your APIs. Understand latency.
            Discover performance bottlenecks.
          </p>

          <Link to="/app" className="launch-button">
            Explore TraceBench <span>↗</span>
          </Link>
        </section>
      </main>
      <Showcase />
      <ClosingSection />
    </>
  );
}



function App() {
  return (
    <Routes>
      <Route path="/" element={<LandingPage />} />

      <Route path="/app" element={<Workspace />} />
      <Route
        path="/app/runs/:runId"
        element={
          <Suspense fallback={<div className="route-loading">Loading run analysis…</div>}>
            <RunDetails />
          </Suspense>
        }
      />
    </Routes>
  );
}

export default App;

