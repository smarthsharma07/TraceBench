import { createContext, lazy, Suspense, useContext, useEffect, useState, type ReactNode } from "react";
import './App.css';
import Showcase from "./components/Showcase";
import ClosingSection from "./components/ClosingSection";
import Lightfall from "./components/Lightfall";
import { Link, Route, Routes } from "react-router-dom";
import Workspace from "./pages/Workspace";
import horizontalLogo from "./assets/art_full.png";

const PREVIEW_ACTIVITY_BARS = [
  34, 48, 41, 58, 52, 74, 62, 45, 68, 82, 61, 76,
  54, 88, 70, 57, 78, 64, 92, 73, 60, 84, 66, 96,
];

const RunDetails = lazy(() => import("./pages/RunDetails"));

function LandingPage() {
  const [isAuthenticated, setIsAuthenticated] = useState(false);

  useEffect(() => {
    let active = true;
    fetch("/api/auth/me", { credentials: "include" })
      .then((res) => {
        if (active && res.ok) setIsAuthenticated(true);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  return (
    <>
      <div
        style={{
          position: "fixed",
          inset: 0,
          width: "100%",
          height: "100vh",
          zIndex: 0,
          pointerEvents: "none",
        }}
      >
        <Lightfall
          colors={["#ffffff"]}
          backgroundColor="#94a3b8"
          speed={0.3}
          streakCount={2}
          streakWidth={0.8}
          twinkle={0.3}
          backgroundGlow={0.1}
          headGlow={0.3}
          bloom={0.35}
          mouseInteraction
          holdToWarp
          intro
          streakLength={1}
          density={0.6}
          glow={1}
          depth={1.4}
          zoom={3}
          mouseStrength={0.4}
          mouseRadius={0.45}
          lens={0.5}
          fade={0}
          lightMode={false}
        />
      </div>
      <main className="landing" style={{ position: "relative", zIndex: 1 }}>
        <div>
        <nav className="navbar">
          <div className="brand">
            <img className="brand-logo" src={horizontalLogo} alt="TraceBench" />
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: "1.5rem" }}>
            <a
              href="#features"
              style={{ color: "inherit", textDecoration: "none", fontSize: "0.82rem", opacity: 0.75 }}
            >
              Features
            </a>
            <a
              href="#security"
              style={{ color: "inherit", textDecoration: "none", fontSize: "0.82rem", opacity: 0.75 }}
            >
              Security
            </a>
            <span className="nav-label">
              API PERFORMANCE LABORATORY
            </span>
          </div>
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
              {isAuthenticated ? "Open Workspace" : "Explore TraceBench"} <span>↗</span>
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
            <p
              style={{
                marginTop: "0.9rem",
                fontSize: "0.88rem",
                opacity: 0.72,
                textAlign: "center",
              }}
            >
              Illustrative data · not a live experiment
            </p>
          </aside>
        </section>
        </div>
      </main>
      <div style={{ position: "relative", zIndex: 1 }}>
        <Showcase />
        <ClosingSection />
      </div>
    </>
  );
}



export interface AuthUser {
  id: string;
  email: string;
  name?: string | null;
  picture?: string | null;
  auth_enabled?: boolean;
  daily_requests_used?: number;
  daily_request_quota?: number;
}

interface AuthContextValue {
  user: AuthUser | null;
  logout: () => Promise<void>;
  refreshAuth: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue>({
  user: null,
  logout: async () => {},
  refreshAuth: async () => {},
});

export function useAuth() {
  return useContext(AuthContext);
}

function AuthGuard({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [checking, setChecking] = useState(true);

  const refreshAuth = async () => {
    try {
      const res = await fetch("/api/auth/me", { credentials: "include" });
      setUser(res.ok ? await res.json() : null);
    } catch {
      setUser(null);
    } finally {
      setChecking(false);
    }
  };

  useEffect(() => {
    void refreshAuth();
  }, []);

  if (checking) {
    return <div className="route-loading">Checking session…</div>;
  }

  if (!user) {
    return (
      <main
        className="landing"
        style={{
          minHeight: "100vh",
          display: "grid",
          placeItems: "center",
          padding: "1.5rem",
        }}
      >
        <div
          style={{
            textAlign: "center",
            maxWidth: 440,
            width: "100%",
            padding: "2.5rem 2rem",
            borderRadius: "16px",
            background: "rgba(18, 22, 31, 0.85)",
            border: "1px solid rgba(255, 255, 255, 0.1)",
            boxShadow: "0 20px 50px rgba(0, 0, 0, 0.45)",
          }}
        >
          <img
            src={horizontalLogo}
            alt="TraceBench"
            style={{ height: 32, marginBottom: "1.5rem" }}
          />
          <h2 style={{ margin: "0 0 0.5rem", fontSize: "1.4rem" }}>
            Sign in to TraceBench
          </h2>
          <p style={{ opacity: 0.75, margin: "0 0 1.75rem", fontSize: "0.95rem", lineHeight: 1.5 }}>
            Authenticate with Google to benchmark external or local APIs in your
            isolated workspace.
          </p>
          <a
            href="/api/auth/login"
            className="launch-button"
            style={{ width: "100%", justifyContent: "center" }}
          >
            Sign in with Google <span>↗</span>
          </a>
        </div>
      </main>
    );
  }

  const logout = async () => {
    await fetch("/api/auth/logout", { method: "POST", credentials: "include" });
    setUser(null);
  };

  return (
    <AuthContext.Provider value={{ user, logout, refreshAuth }}>
      {children}
    </AuthContext.Provider>
  );
}


function App() {
  return (
    <Routes>
      <Route path="/" element={<LandingPage />} />

      <Route
        path="/app"
        element={
          <AuthGuard>
            <Workspace />
          </AuthGuard>
        }
      />
      <Route
        path="/app/runs/:runId"
        element={
          <AuthGuard>
            <Suspense fallback={<div className="route-loading">Loading run analysis…</div>}>
              <RunDetails />
            </Suspense>
          </AuthGuard>
        }
      />
    </Routes>
  );
}

export default App;

