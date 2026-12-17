import { lazy, Suspense } from "react";
import './App.css';
import Showcase from "./components/Showcase";
import ClosingSection from "./components/ClosingSection";
import { Link, Route, Routes } from "react-router-dom";
import Workspace from "./pages/Workspace";
import horizontalLogo from "./assets/art_full.png";

const PREVIEW_ACTIVITY_BARS = [
  34, 48, 41, 58, 52, 74, 62, 45, 68, 82, 61, 76,
  54, 88, 70, 57, 78, 64, 92, 73, 60, 84, 66, 96,
];

const RunDetails = lazy(() => import("./pages/RunDetails"));

function LandingPage() {
  return (
    <>
      <main className="landing">
        <nav className="navbar">
          <div className="brand">
            <img className="brand-logo" src={horizontalLogo} alt="TraceBench" />
          </div>

          <span className="nav-label">
            API PERFORMANCE LABORATORY
          </span>
        </nav>

        <section className="hero">
          <div className="hero-copy">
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
          </div>

          <aside
            className="hero-visual"
            aria-label="Illustrative API analytics product preview, not a live experiment"
          >
            <div className="hero-dashboard">
              <div className="hero-dashboard__topbar">
                <span>TRACEBENCH / ANALYTICS</span>
                <span className="hero-dashboard__preview">STATIC PREVIEW</span>
              </div>
              <p className="hero-dashboard__disclaimer">
                Illustrative data · not a live experiment
              </p>

              <div className="hero-dashboard__heading">
                <div>
                  <span>LATENCY / OVER TIME</span>
                  <h2>Request performance</h2>
                </div>
                <span className="hero-dashboard__range">LAST 60 SEC</span>
              </div>

              <div className="hero-chart">
                <div className="hero-chart__y-axis" aria-hidden="true">
                  <span>240</span>
                  <span>160</span>
                  <span>80</span>
                  <span>0</span>
                </div>
                <svg
                  className="hero-chart__plot"
                  viewBox="0 0 440 190"
                  preserveAspectRatio="none"
                  aria-hidden="true"
                  focusable="false"
                >
                  <defs>
                    <linearGradient id="latency-area" x1="0" x2="0" y1="0" y2="1">
                      <stop offset="0%" stopColor="#f1f1f1" stopOpacity="0.22" />
                      <stop offset="100%" stopColor="#f1f1f1" stopOpacity="0" />
                    </linearGradient>
                  </defs>
                  <path
                    className="hero-chart__grid"
                    d="M0 18H440 M0 64H440 M0 110H440 M0 156H440 M88 0V174 M176 0V174 M264 0V174 M352 0V174"
                  />
                  <path
                    className="hero-chart__area"
                    d="M0 143 C24 138 38 119 62 124 S99 131 120 100 S157 111 178 82 S216 96 236 68 S271 77 298 52 S328 66 350 37 S389 51 420 24 L440 33 V174 H0 Z"
                  />
                  <path
                    className="hero-chart__line"
                    d="M0 143 C24 138 38 119 62 124 S99 131 120 100 S157 111 178 82 S216 96 236 68 S271 77 298 52 S328 66 350 37 S389 51 420 24 L440 33"
                  />
                  <circle className="hero-chart__point" cx="350" cy="37" r="4" />
                </svg>
              </div>
              <div className="hero-chart__x-axis" aria-hidden="true">
                <span>0s</span>
                <span>15s</span>
                <span>30s</span>
                <span>45s</span>
                <span>60s</span>
              </div>

              <div className="hero-activity">
                <div className="hero-activity__heading">
                  <span>REQUEST ACTIVITY</span>
                  <span>LAST 60 SEC</span>
                </div>
                <div className="hero-activity__bars" aria-hidden="true">
                  {PREVIEW_ACTIVITY_BARS.map((height, index) => (
                    <span key={index} style={{ height: `${height}%` }} />
                  ))}
                </div>
              </div>
            </div>

            <div className="hero-metric hero-metric--p95">
              <span>P95 LATENCY</span>
              <strong>184 <small>ms</small></strong>
              <span className="hero-metric__caption">ILLUSTRATIVE</span>
            </div>

            <div className="hero-metric hero-metric--throughput">
              <span>THROUGHPUT</span>
              <strong>2.4k <small>req/s</small></strong>
              <span className="hero-metric__caption">REQUEST RATE</span>
            </div>
          </aside>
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

