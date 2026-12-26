import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useAuth } from "../App";
import squareLogo from "../assets/art_square.png";
import "./Workspace.css";

type HttpMethod =
  | "GET"
  | "POST"
  | "PUT"
  | "PATCH"
  | "DELETE"
  | "HEAD"
  | "OPTIONS";

type RunStatus = "queued" | "running" | "completed" | "failed" | "cancelled";

interface RunConfigPayload {
  target_url: string;
  method: HttpMethod;
  total_requests: number;
  concurrency: number;
  timeout_seconds: number;
  authorized_target: true;
}

interface RunCreateResponse {
  id: string;
  status: "running";
}

interface RunCancelResponse {
  id: string;
  status: "cancelled";
}

interface RunResponse {
  id: string;
  status: RunStatus;
  target_label: string;
  method: HttpMethod;
  total_requests: number;
  concurrency: number;
  timeout_seconds: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  completed_count: number;
  success_count: number;
  failure_count: number;
  timeout_count: number;
  avg_latency_ms: number | null;
  p50_ms: number | null;
  p95_ms: number | null;
  p99_ms: number | null;
  throughput_rps: number | null;
  error_rate: number | null;
}

interface DashboardMetrics {
  totalRuns: number;
  successRatePercent: number | null;
  weightedAvgLatencyMs: number | null;
  latestP95Ms: number | null;
}

const ALLOWED_METHODS: readonly HttpMethod[] = [
  "GET",
  "POST",
  "PUT",
  "PATCH",
  "DELETE",
  "HEAD",
  "OPTIONS",
];

const RUN_STATUSES: readonly RunStatus[] = [
  "queued",
  "running",
  "completed",
  "failed",
  "cancelled",
];

const ACTIVE_RUN_STATUSES: ReadonlySet<RunStatus> = new Set([
  "queued",
  "running",
]);

const TERMINAL_RUN_STATUSES: ReadonlySet<RunStatus> = new Set([
  "completed",
  "failed",
  "cancelled",
]);

const POLL_INTERVAL_MS = 1000;
const RUN_HISTORY_LIMIT = 100;

function isHttpMethod(value: string): value is HttpMethod {
  return ALLOWED_METHODS.includes(value as HttpMethod);
}

function isRunStatus(value: unknown): value is RunStatus {
  return typeof value === "string" && RUN_STATUSES.includes(value as RunStatus);
}

function isNullableNumber(value: unknown): value is number | null {
  return value === null || (typeof value === "number" && Number.isFinite(value));
}

function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === "string";
}

function isRunCreateResponse(value: unknown): value is RunCreateResponse {
  if (typeof value !== "object" || value === null) {
    return false;
  }

  const record = value as Record<string, unknown>;
  return (
    typeof record.id === "string" &&
    record.id.trim().length > 0 &&
    record.status === "running"
  );
}

function isRunCancelResponse(
  value: unknown,
  expectedRunId: string
): value is RunCancelResponse {
  if (typeof value !== "object" || value === null) {
    return false;
  }

  const record = value as Record<string, unknown>;
  return record.id === expectedRunId && record.status === "cancelled";
}

function isRunResponse(value: unknown): value is RunResponse {
  if (typeof value !== "object" || value === null) {
    return false;
  }

  const r = value as Record<string, unknown>;
  return (
    typeof r.id === "string" &&
    r.id.trim().length > 0 &&
    isRunStatus(r.status) &&
    typeof r.target_label === "string" &&
    typeof r.method === "string" &&
    isHttpMethod(r.method) &&
    typeof r.total_requests === "number" &&
    typeof r.concurrency === "number" &&
    typeof r.timeout_seconds === "number" &&
    typeof r.created_at === "string" &&
    isNullableString(r.started_at) &&
    isNullableString(r.finished_at) &&
    isNullableNumber(r.duration_ms) &&
    typeof r.completed_count === "number" &&
    typeof r.success_count === "number" &&
    typeof r.failure_count === "number" &&
    typeof r.timeout_count === "number" &&
    isNullableNumber(r.avg_latency_ms) &&
    isNullableNumber(r.p50_ms) &&
    isNullableNumber(r.p95_ms) &&
    isNullableNumber(r.p99_ms) &&
    isNullableNumber(r.throughput_rps) &&
    isNullableNumber(r.error_rate)
  );
}

function isRunResponseList(value: unknown): value is RunResponse[] {
  return Array.isArray(value) && value.every(isRunResponse);
}

function computeDashboardMetrics(runs: readonly RunResponse[]): DashboardMetrics {
  let totalCompletedRequests = 0;
  let totalSuccessRequests = 0;
  let weightedLatencySum = 0;
  let weightedLatencyCount = 0;

  for (const run of runs) {
    if (run.completed_count <= 0) {
      continue;
    }

    totalCompletedRequests += run.completed_count;
    totalSuccessRequests += run.success_count;

    if (run.avg_latency_ms !== null) {
      weightedLatencySum += run.avg_latency_ms * run.completed_count;
      weightedLatencyCount += run.completed_count;
    }
  }

  const successRatePercent =
    totalCompletedRequests > 0
      ? (totalSuccessRequests / totalCompletedRequests) * 100
      : null;

  const weightedAvgLatencyMs =
    weightedLatencyCount > 0 ? weightedLatencySum / weightedLatencyCount : null;

  const latestCompletedWithP95 = runs.find(
    (run) => run.status === "completed" && run.p95_ms !== null
  );

  return {
    totalRuns: runs.length,
    successRatePercent,
    weightedAvgLatencyMs,
    latestP95Ms: latestCompletedWithP95?.p95_ms ?? null,
  };
}

function formatLatency(valueMs: number | null): string {
  if (valueMs === null) {
    return "—";
  }
  return `${valueMs.toFixed(1)} ms`;
}

function formatPercent(value: number | null): string {
  if (value === null) {
    return "—";
  }
  return `${value.toFixed(1)}%`;
}

function formatDuration(durationMs: number | null): string {
  if (durationMs === null) {
    return "—";
  }
  if (durationMs < 1000) {
    return `${Math.round(durationMs)} ms`;
  }
  return `${(durationMs / 1000).toFixed(2)} s`;
}

function formatTimestamp(isoString: string): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return isoString;
  }
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function getStatusSymbol(status: RunStatus): string {
  switch (status) {
    case "completed":
      return "✓";
    case "failed":
      return "✕";
    case "cancelled":
      return "■";
    case "running":
    case "queued":
      return "●";
  }
}

function extractErrorMessage(body: unknown, fallback: string): string {
  if (typeof body !== "object" || body === null) {
    return fallback;
  }

  const detail = (body as { detail?: unknown }).detail;

  if (typeof detail === "string" && detail.trim().length > 0) {
    return detail;
  }

  if (Array.isArray(detail) && detail.length > 0) {
    const messages = detail
      .map((item) => {
        if (
          typeof item === "object" &&
          item !== null &&
          typeof (item as { msg?: unknown }).msg === "string"
        ) {
          return (item as { msg: string }).msg;
        }
        return null;
      })
      .filter((msg): msg is string => msg !== null);

    if (messages.length > 0) {
      return messages.join(" ");
    }
  }

  return fallback;
}

function validateRunConfig(inputs: {
  targetUrl: string;
  method: string;
  totalRequests: number;
  concurrency: number;
  timeoutSeconds: number;
  authorizedTarget: boolean;
}): { ok: true; payload: RunConfigPayload } | { ok: false; error: string } {
  const trimmedUrl = inputs.targetUrl.trim();
  if (!trimmedUrl) {
    return { ok: false, error: "Please enter a valid target URL." };
  }

  let parsedUrl: URL;
  try {
    parsedUrl = new URL(trimmedUrl);
  } catch {
    return { ok: false, error: "Please enter a valid target URL." };
  }

  if (!["http:", "https:"].includes(parsedUrl.protocol)) {
    return { ok: false, error: "Only HTTP and HTTPS URLs are supported." };
  }

  if (parsedUrl.username !== "" || parsedUrl.password !== "") {
    return { ok: false, error: "Credentials in URLs are not allowed." };
  }

  const normalizedHost = parsedUrl.hostname.replace(/^\[|\]$/g, "").toLowerCase();
  if (!normalizedHost) {
    return {
      ok: false,
      error: "Target URL must include a valid host.",
    };
  }

  if (!isHttpMethod(inputs.method)) {
    return { ok: false, error: "Please select a valid HTTP method." };
  }

  if (
    !Number.isInteger(inputs.totalRequests) ||
    inputs.totalRequests < 1 ||
    inputs.totalRequests > 5000
  ) {
    return {
      ok: false,
      error: "Total requests must be an integer between 1 and 5,000.",
    };
  }

  if (
    !Number.isInteger(inputs.concurrency) ||
    inputs.concurrency < 1 ||
    inputs.concurrency > 50
  ) {
    return {
      ok: false,
      error: "Concurrency must be an integer between 1 and 50.",
    };
  }

  if (inputs.concurrency > inputs.totalRequests) {
    return {
      ok: false,
      error: "Concurrency cannot exceed total requests.",
    };
  }

  if (
    !Number.isFinite(inputs.timeoutSeconds) ||
    inputs.timeoutSeconds <= 0 ||
    inputs.timeoutSeconds > 30
  ) {
    return {
      ok: false,
      error: "Timeout must be greater than 0 and at most 30 seconds.",
    };
  }

  if (!inputs.authorizedTarget) {
    return {
      ok: false,
      error: "Please confirm that you are authorized to test the target URL.",
    };
  }

  return {
    ok: true,
    payload: {
      target_url: parsedUrl.toString(),
      method: inputs.method,
      total_requests: inputs.totalRequests,
      concurrency: inputs.concurrency,
      timeout_seconds: inputs.timeoutSeconds,
      authorized_target: true,
    },
  };
}

function Workspace() {
  const { user, logout, refreshAuth } = useAuth();
  const [allowExternalMode, setAllowExternalMode] = useState(true);
  const [reportNotice, setReportNotice] = useState<string | null>(null);
  const [targetUrl, setTargetUrl] = useState("");
  const [method, setMethod] = useState<HttpMethod>("GET");
  const [totalRequests, setTotalRequests] = useState(100);
  const [concurrency, setConcurrency] = useState(10);
  const [timeoutSeconds, setTimeoutSeconds] = useState(5);
  const [authorizedTarget, setAuthorizedTarget] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [runs, setRuns] = useState<RunResponse[]>([]);
  const [isRunsLoading, setIsRunsLoading] = useState(true);
  const [runsError, setRunsError] = useState<string | null>(null);
  const [backendStatus, setBackendStatus] = useState<
    "checking" | "connected" | "error"
  >("checking");

  const [monitoredRunId, setMonitoredRunId] = useState<string | null>(null);
  const [monitoredInitialStatus, setMonitoredInitialStatus] =
    useState<RunStatus | null>(null);
  const [monitoredRun, setMonitoredRun] = useState<RunResponse | null>(null);
  const [pollError, setPollError] = useState<string | null>(null);
  const [cancelError, setCancelError] = useState<string | null>(null);
  const [isCancellingRun, setIsCancellingRun] = useState(false);

  const activeRunStatus: RunStatus | null =
    monitoredRun?.status ?? monitoredInitialStatus;

  const isRunActive =
    activeRunStatus !== null && ACTIVE_RUN_STATUSES.has(activeRunStatus);

  const fetchRuns = useCallback(async (signal?: AbortSignal) => {
    try {
      const response = await fetch(`/api/v1/runs?limit=${RUN_HISTORY_LIMIT}`, {
        signal,
      });

      let responseData: unknown = null;
      try {
        responseData = await response.json();
      } catch {
        responseData = null;
      }

      if (signal?.aborted) {
        return;
      }

      if (!response.ok) {
        setRunsError(
          extractErrorMessage(
            responseData,
            `Failed to load run history (status ${response.status}).`
          )
        );
        setBackendStatus("error");
        return;
      }

      if (!isRunResponseList(responseData)) {
        setRunsError("Received an invalid run history response from the server.");
        setBackendStatus("error");
        return;
      }

      setRuns(responseData);
      setRunsError(null);
      setBackendStatus("connected");
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") {
        return;
      }
      setRunsError(
        "Unable to reach the TraceBench backend to load run history."
      );
      setBackendStatus("error");
    } finally {
      if (!signal?.aborted) {
        setIsRunsLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.resolve().then(() => {
      if (!controller.signal.aborted) {
        return fetchRuns(controller.signal);
      }
      return undefined;
    });

    return () => {
      controller.abort();
    };
  }, [fetchRuns]);

  useEffect(() => {
    if (!monitoredRunId || !isRunActive) {
      return;
    }

    let isDisposed = false;
    let isRequestInFlight = false;
    let intervalId: number | null = null;
    let inFlightController: AbortController | null = null;

    const stopPolling = () => {
      if (intervalId !== null) {
        window.clearInterval(intervalId);
        intervalId = null;
      }
    };

    const pollRunStatus = async () => {
      if (isDisposed || isRequestInFlight) {
        return;
      }

      isRequestInFlight = true;
      const controller = new AbortController();
      inFlightController = controller;

      try {
        const response = await fetch(
          `/api/v1/runs/${encodeURIComponent(monitoredRunId)}`,
          { signal: controller.signal }
        );

        let responseData: unknown = null;
        try {
          responseData = await response.json();
        } catch {
          responseData = null;
        }

        if (isDisposed || controller.signal.aborted) {
          return;
        }

        if (!response.ok) {
          const message = extractErrorMessage(
            responseData,
            `Failed to fetch run status (status ${response.status}).`
          );
          setPollError(message);

          if (response.status === 404) {
            stopPolling();
          }
          return;
        }

        if (!isRunResponse(responseData)) {
          setPollError("Received an invalid run status response from the server.");
          return;
        }

        setPollError(null);
        setMonitoredRun(responseData);
        setBackendStatus("connected");

        if (TERMINAL_RUN_STATUSES.has(responseData.status)) {
          setCancelError(null);
          stopPolling();
          void fetchRuns();
        }
      } catch (error) {
        if (error instanceof DOMException && error.name === "AbortError") {
          return;
        }
        if (!isDisposed) {
          setPollError(
            "Unable to reach the backend while checking run status. Retrying..."
          );
        }
      } finally {
        isRequestInFlight = false;
        if (inFlightController === controller) {
          inFlightController = null;
        }
      }
    };

    void Promise.resolve().then(() => {
      if (!isDisposed) {
        return pollRunStatus();
      }
      return undefined;
    });
    intervalId = window.setInterval(() => {
      void pollRunStatus();
    }, POLL_INTERVAL_MS);

    return () => {
      isDisposed = true;
      if (intervalId !== null) {
        window.clearInterval(intervalId);
      }
      inFlightController?.abort();
    };
  }, [monitoredRunId, fetchRuns, isRunActive]);

  const metrics = useMemo(() => computeDashboardMetrics(runs), [runs]);

  const isPolling = monitoredRunId !== null && isRunActive;

  const handleRetryLoadRuns = () => {
    setIsRunsLoading(true);
    setRunsError(null);
    setBackendStatus("checking");
    void fetchRuns();
  };

  const handleCancelRun = async () => {
    if (!monitoredRunId || !isRunActive || isCancellingRun) {
      return;
    }

    const runId = monitoredRunId;
    setCancelError(null);
    setIsCancellingRun(true);

    try {
      const response = await fetch(
        `/api/v1/runs/${encodeURIComponent(runId)}/cancel`,
        { method: "POST" }
      );

      let responseData: unknown = null;
      try {
        responseData = await response.json();
      } catch {
        responseData = null;
      }

      if (!response.ok) {
        setCancelError(
          extractErrorMessage(
            responseData,
            `Unable to cancel run (status ${response.status}).`
          )
        );
        return;
      }

      if (!isRunCancelResponse(responseData, runId)) {
        setCancelError("Received an invalid cancellation response from the server.");
        return;
      }

      setMonitoredInitialStatus(responseData.status);
      setMonitoredRun((current) =>
        current?.id === runId
          ? { ...current, status: responseData.status }
          : current
      );
      setPollError(null);
      void fetchRuns();
    } catch {
      setCancelError(
        "Unable to reach the backend while cancelling this run. Try again."
      );
    } finally {
      setIsCancellingRun(false);
    }
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isSubmitting) {
      return;
    }

    setErrorMessage(null);

    const validation = validateRunConfig({
      targetUrl,
      method,
      totalRequests,
      concurrency,
      timeoutSeconds,
      authorizedTarget,
    });

    if (!validation.ok) {
      setErrorMessage(validation.error);
      return;
    }

    if (!allowExternalMode) {
      const host = new URL(validation.payload.target_url).hostname
        .replace(/^\[|\]$/g, "")
        .toLowerCase();
      if (!["127.0.0.1", "localhost", "::1"].includes(host)) {
        setErrorMessage(
          "Local-only mode is active. Switch the topbar slider to LOCAL + EXTERNAL to run external targets."
        );
        return;
      }
    }

    setIsSubmitting(true);

    try {
      const response = await fetch("/api/v1/runs", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify(validation.payload),
      });

      let responseData: unknown = null;
      try {
        responseData = await response.json();
      } catch {
        responseData = null;
      }

      if (!response.ok) {
        if (response.status === 401) {
          setErrorMessage("Session expired — please sign in again.");
          void refreshAuth();
          return;
        }
        if (response.status === 429) {
          setErrorMessage("Daily request quota reached. Please try again tomorrow.");
          return;
        }
        setErrorMessage(
          extractErrorMessage(
            responseData,
            `Request failed with status ${response.status}.`
          )
        );
        return;
      }

      if (!isRunCreateResponse(responseData)) {
        setErrorMessage("Received an invalid response from the server.");
        return;
      }

      setPollError(null);
      setCancelError(null);
      setMonitoredRun(null);
      setMonitoredInitialStatus(responseData.status);
      setMonitoredRunId(responseData.id);
      setBackendStatus("connected");
      void refreshAuth();
      void fetchRuns();
    } catch {
      setErrorMessage(
        "Unable to reach the TraceBench backend. Ensure the API server is running."
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  const chartData = useMemo(() => {
    return runs
      .filter((r) => r.status === "completed")
      .slice(0, 12)
      .reverse()
      .map((r, idx) => ({
        label: `#${idx + 1}`,
        target: r.target_label.replace(/^https?:\/\//, ""),
        p50: r.p50_ms != null ? Number(r.p50_ms.toFixed(1)) : 0,
        p95: r.p95_ms != null ? Number(r.p95_ms.toFixed(1)) : 0,
        avg: r.avg_latency_ms != null ? Number(r.avg_latency_ms.toFixed(1)) : 0,
        throughput: r.throughput_rps != null ? Number(r.throughput_rps.toFixed(1)) : 0,
        errorRate: r.error_rate != null ? Number((r.error_rate * 100).toFixed(1)) : 0,
      }));
  }, [runs]);

  return (
    <div className="workspace-shell">
      {/* Sidebar */}
      <aside className="workspace-sidebar">
        <Link to="/" className="workspace-brand">
        <img className="workspace-brand__mark" src={squareLogo} alt="" />
          <span>TRACEBENCH</span>
        </Link>

        <div className="sidebar-label">WORKSPACE</div>

        <nav className="sidebar-nav" aria-label="Workspace navigation">
          <a href="#overview" className="sidebar-link active">
            <span className="nav-icon">◫</span>
            Overview
          </a>

          <a href="#new-test" className="sidebar-link">
            <span className="nav-icon">＋</span>
            New test
          </a>

          <a href="#recent-runs" className="sidebar-link">
            <span className="nav-icon">↗</span>
            Run history
          </a>
        </nav>

        <div className="sidebar-bottom">
          <div className="sidebar-status">
            <span className="status-indicator" />
            LOCAL ENVIRONMENT
          </div>
          <p>Your experiments stay on your machine.</p>
        </div>
      </aside>

      {/* Main workspace */}
      <main className="workspace-main" id="overview">
        <header className="workspace-topbar">
          <div className="breadcrumb">
            <span>Workspace</span>
            <span className="breadcrumb-divider">/</span>
            <strong>Overview</strong>
          </div>

          <div className="topbar-right" style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
            {user?.daily_request_quota != null && (
              <span className="local-badge" title="Requests used in the last 24 hours">
                {(user.daily_requests_used ?? 0).toLocaleString()} / {user.daily_request_quota.toLocaleString()} REQS
              </span>
            )}
            <button
              type="button"
              className="mode-toggle"
              onClick={() => setAllowExternalMode((prev) => !prev)}
              aria-pressed={allowExternalMode}
              title="Toggle between Local Only and Local + External targets"
            >
              <span className="status-indicator" />
              <span className={`mode-toggle-track ${allowExternalMode ? "is-external" : ""}`}>
                <span className="mode-toggle-thumb" />
              </span>
              <span>{allowExternalMode ? "LOCAL + EXTERNAL" : "LOCAL ONLY"}</span>
            </button>
            {user?.auth_enabled !== false && user && (
              <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", fontSize: "0.82rem" }}>
                {user.picture && (
                  <img
                    src={user.picture}
                    alt=""
                    referrerPolicy="no-referrer"
                    style={{ width: 22, height: 22, borderRadius: "50%" }}
                  />
                )}
                <span style={{ opacity: 0.85 }}>{user.name || user.email}</span>
                <button
                  type="button"
                  onClick={() => void logout()}
                  style={{
                    background: "transparent",
                    border: "1px solid rgba(255,255,255,0.2)",
                    borderRadius: "6px",
                    padding: "0.2rem 0.55rem",
                    color: "inherit",
                    cursor: "pointer",
                    fontSize: "0.75rem",
                  }}
                >
                  Sign out
                </button>
              </div>
            )}
          </div>
        </header>

        <div className="workspace-content">
          {/* Page heading */}
          <section className="dashboard-heading">
            <div>
              <span className="section-eyebrow">YOUR ENGINEERING ENVIRONMENT</span>
              <h1>Performance overview<span>.</span></h1>
              <p>Monitor your experiments and understand how your APIs behave.</p>
            </div>

            <a href="#new-test" className="new-test-button">
              <span>＋</span> New test
            </a>
          </section>

          {/* Metrics */}
          <section className="metrics-grid">
            <div className="metric-card">
              <span className="metric-label">TOTAL RUNS</span>
              <strong>{isRunsLoading && runs.length === 0 ? "…" : metrics.totalRuns}</strong>
              <span className="metric-note">
                {runsError ? "Unable to load runs" : "Experiments executed"}
              </span>
            </div>

            <div className="metric-card">
              <span className="metric-label">SUCCESS RATE</span>
              <strong>
                {isRunsLoading && runs.length === 0
                  ? "…"
                  : formatPercent(metrics.successRatePercent)}
              </strong>
              <span className="metric-note">Successful / completed requests</span>
            </div>

            <div className="metric-card">
              <span className="metric-label">AVERAGE LATENCY</span>
              <strong>
                {isRunsLoading && runs.length === 0
                  ? "…"
                  : formatLatency(metrics.weightedAvgLatencyMs)}
              </strong>
              <span className="metric-note">Weighted by completed requests</span>
            </div>

            <div className="metric-card">
              <span className="metric-label">LATEST P95 LATENCY</span>
              <strong>
                {isRunsLoading && runs.length === 0
                  ? "…"
                  : formatLatency(metrics.latestP95Ms)}
              </strong>
              <span className="metric-note">Latest completed run</span>
            </div>
          </section>

          {chartData.length > 0 && (
            <section
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))",
                gap: "1.25rem",
                marginBottom: "1.5rem",
              }}
            >
              <div className="workspace-panel" style={{ padding: "1.25rem" }}>
                <div className="panel-heading" style={{ marginBottom: "0.75rem" }}>
                  <div>
                    <span className="section-eyebrow">CROSS-RUN TREND</span>
                    <h2 style={{ fontSize: "1.05rem" }}>Latency (ms)</h2>
                  </div>
                  <span className="panel-count">P95 / P50 / AVG</span>
                </div>
                <div style={{ width: "100%", height: 210 }}>
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={chartData}>
                      <CartesianGrid stroke="rgba(255,255,255,0.06)" vertical={false} />
                      <XAxis dataKey="label" stroke="#7a7a7a" fontSize={11} />
                      <YAxis stroke="#7a7a7a" fontSize={11} />
                      <Tooltip
                        contentStyle={{
                          background: "#0f1117",
                          border: "1px solid rgba(255,255,255,0.14)",
                          borderRadius: 8,
                          fontSize: 12,
                        }}
                      />
                      <Line type="monotone" dataKey="p95" name="P95 (ms)" stroke="#ffffff" strokeWidth={2} dot={{ r: 2.5 }} />
                      <Line type="monotone" dataKey="p50" name="P50 (ms)" stroke="#a3a3a3" strokeWidth={1.5} dot={false} />
                      <Line type="monotone" dataKey="avg" name="Avg (ms)" stroke="#666666" strokeDasharray="4 4" strokeWidth={1.5} dot={false} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </div>

              <div className="workspace-panel" style={{ padding: "1.25rem" }}>
                <div className="panel-heading" style={{ marginBottom: "0.75rem" }}>
                  <div>
                    <span className="section-eyebrow">CAPACITY & STABILITY</span>
                    <h2 style={{ fontSize: "1.05rem" }}>Throughput (req/s) & Errors (%)</h2>
                  </div>
                  <span className="panel-count">LAST {chartData.length} RUNS</span>
                </div>
                <div style={{ width: "100%", height: 210 }}>
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chartData}>
                      <CartesianGrid stroke="rgba(255,255,255,0.06)" vertical={false} />
                      <XAxis dataKey="label" stroke="#7a7a7a" fontSize={11} />
                      <YAxis stroke="#7a7a7a" fontSize={11} />
                      <Tooltip
                        contentStyle={{
                          background: "#0f1117",
                          border: "1px solid rgba(255,255,255,0.14)",
                          borderRadius: 8,
                          fontSize: 12,
                        }}
                      />
                      <Bar dataKey="throughput" name="Throughput (req/s)" fill="#e5e5e5" radius={[4, 4, 0, 0]} />
                      <Bar dataKey="errorRate" name="Error Rate (%)" fill="#525252" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            </section>
          )}

          {/* Dashboard panels */}
          <div className="dashboard-grid">
            {/* Recent runs */}
            <section className="workspace-panel recent-panel" id="recent-runs">
              <div className="panel-heading">
                <div>
                  <span className="section-eyebrow">ACTIVITY</span>
                  <h2>Recent runs</h2>
                </div>
                <span className="panel-count">
                  {runs.length} {runs.length === 1 ? "RUN" : "RUNS"}
                </span>
              </div>

              {isRunsLoading && runs.length === 0 ? (
                <div className="panel-state-message" role="status">
                  <span className="status-dot status-running" />
                  <span>Loading run history…</span>
                </div>
              ) : runsError && runs.length === 0 ? (
                <div className="panel-state-error" role="alert">
                  <p>{runsError}</p>
                  <button
                    type="button"
                    className="retry-button"
                    onClick={handleRetryLoadRuns}
                  >
                    Retry
                  </button>
                </div>
              ) : runs.length === 0 ? (
                <div className="empty-state">
                  <div className="empty-icon">↗</div>
                  <h3>No experiments yet</h3>
                  <p>
                    Your completed API performance tests will appear here.
                    Start by configuring your first test.
                  </p>
                  <a href="#new-test">Configure a test <span>→</span></a>
                </div>
              ) : (
                <>
                  {runsError && (
                    <div className="panel-inline-error" role="alert">
                      <span>{runsError}</span>
                      <button
                        type="button"
                        className="retry-button"
                        onClick={handleRetryLoadRuns}
                      >
                        Retry
                      </button>
                    </div>
                  )}
                  <ul className="recent-runs-list">
                    {runs.map((run) => (
                      <li key={run.id} className="recent-run-item">
                        <Link
                          to={`/app/runs/${encodeURIComponent(run.id)}`}
                          className="recent-run-entry"
                          aria-label={`View ${run.method} run for ${run.target_label}`}
                        >
                          <div className="recent-run-primary">
                            <div className="recent-run-target">
                              <span className="run-method-tag">{run.method}</span>
                              <span className="run-target-label" title={run.target_label}>
                                {run.target_label}
                              </span>
                            </div>
                            <span className={`status-badge status-${run.status}`}>
                              <span className="status-badge-symbol" aria-hidden="true">
                                {getStatusSymbol(run.status)}
                              </span>
                              {run.status}
                            </span>
                          </div>

                          <div className="recent-run-meta">
                            <span>{run.completed_count}/{run.total_requests} reqs</span>
                            <span>avg {formatLatency(run.avg_latency_ms)}</span>
                            <span>p95 {formatLatency(run.p95_ms)}</span>
                            <span>{formatDuration(run.duration_ms)}</span>
                            <span className="recent-run-time">
                              {formatTimestamp(run.created_at)}
                            </span>
                          </div>
                          <span className="recent-run-arrow" aria-hidden="true">→</span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </section>

            {/* Environment panel */}
            <section className="workspace-panel environment-panel">
              <div className="panel-heading">
                <div>
                  <span className="section-eyebrow">SYSTEM</span>
                  <h2>Environment</h2>
                </div>
                <span className="environment-mark">TB.</span>
              </div>

              <div className="environment-item">
                <span>Execution mode</span>
                <strong>{allowExternalMode ? "Local + External" : "Local only"}</strong>
              </div>

              <div className="environment-item">
                <span>Data storage</span>
                <strong>SQLite</strong>
              </div>

              <div className="environment-item">
                <span>Backend connection</span>
                <strong
                  className={
                    backendStatus === "connected"
                      ? "connected-status"
                      : backendStatus === "error"
                        ? "error-status"
                        : "pending-status"
                  }
                >
                  {backendStatus === "connected"
                    ? "Connected"
                    : backendStatus === "error"
                      ? "Unavailable"
                      : "Checking…"}
                </strong>
              </div>

              <p className="environment-note">
                {backendStatus === "connected"
                  ? "Connected to the local TraceBench API. Live run polling and SQLite metrics are active."
                  : backendStatus === "error"
                    ? "Unable to reach the TraceBench API. Start the backend server and retry."
                    : "Checking connection to the local TraceBench API."}
              </p>
            </section>
          </div>

          {/* New test configuration */}
          <section className="workspace-panel config-panel" id="new-test">
            <div className="panel-heading config-heading">
              <div>
                <span className="section-eyebrow">EXPERIMENT SETUP</span>
                <h2>Configure a new test</h2>
                <p>Define the endpoint and workload for your next experiment.</p>
              </div>
              <span className="config-number">01 / CONFIGURE</span>
            </div>

            <form className="test-form" onSubmit={handleSubmit}>
              <div className="form-field target-field">
                <label htmlFor="target-url">TARGET URL</label>
                <input
                  id="target-url"
                  type="url"
                  value={targetUrl}
                  onChange={(e) => setTargetUrl(e.target.value)}
                  placeholder="https://httpbin.org/get"
                  required
                />
                <span className="field-hint">
                  Enter an HTTP or HTTPS target URL (private/internal network IPs are blocked).
                </span>
                <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "0.4rem", marginTop: "0.4rem" }}>
                  <span style={{ fontSize: "0.72rem", opacity: 0.65 }}>Try:</span>
                  {[
                    { label: "httpbin.org", url: "https://httpbin.org/get", external: true },
                    { label: "JSONPlaceholder", url: "https://jsonplaceholder.typicode.com/posts/1", external: true },
                    { label: "Local dev target", url: "http://127.0.0.1:9000/api/test", external: false },
                  ].map((preset) => {
                    const isBlocked = preset.external && !allowExternalMode;
                    return (
                      <button
                        key={preset.url}
                        type="button"
                        disabled={isBlocked}
                        title={isBlocked ? "Switch to LOCAL + EXTERNAL to try external APIs" : undefined}
                        onClick={() => setTargetUrl(preset.url)}
                        style={{
                          background: "rgba(255,255,255,0.05)",
                          border: "1px solid rgba(255,255,255,0.12)",
                          borderRadius: "4px",
                          padding: "0.15rem 0.5rem",
                          fontSize: "0.72rem",
                          color: "inherit",
                          opacity: isBlocked ? 0.35 : 1,
                          cursor: isBlocked ? "not-allowed" : "pointer",
                        }}
                      >
                        {preset.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="form-field">
                <label htmlFor="http-method">HTTP METHOD</label>
                <select
                  id="http-method"
                  value={method}
                  onChange={(e) => {
                    if (isHttpMethod(e.target.value)) {
                      setMethod(e.target.value);
                    }
                  }}
                  disabled={isSubmitting}
                >
                  <option value="GET">GET</option>
                  <option value="POST">POST</option>
                  <option value="PUT">PUT</option>
                  <option value="PATCH">PATCH</option>
                  <option value="DELETE">DELETE</option>
                  <option value="HEAD">HEAD</option>
                  <option value="OPTIONS">OPTIONS</option>
                </select>
              </div>

              <div className="form-field">
                <label htmlFor="total-requests">TOTAL REQUESTS</label>
                <input
                  id="total-requests"
                  type="number"
                  min={1}
                  max={5000}
                  value={totalRequests}
                  onChange={(e) => setTotalRequests(Number(e.target.value))}
                  disabled={isSubmitting}
                  required
                />
                <span className="field-hint">Between 1 and 5,000</span>
              </div>

              <div className="form-field">
                <label htmlFor="concurrency">CONCURRENCY</label>
                <input
                  id="concurrency"
                  type="number"
                  min={1}
                  max={50}
                  value={concurrency}
                  onChange={(e) => setConcurrency(Number(e.target.value))}
                  disabled={isSubmitting}
                  required
                />
                <span className="field-hint">Maximum 50 workers</span>
              </div>

              <div className="form-field">
                <label htmlFor="timeout">TIMEOUT (SECONDS)</label>
                <input
                  id="timeout"
                  type="number"
                  min={0.1}
                  max={30}
                  step={0.1}
                  value={timeoutSeconds}
                  onChange={(e) => setTimeoutSeconds(Number(e.target.value))}
                  disabled={isSubmitting}
                  required
                />
                <span className="field-hint">Between 0.1 and 30 seconds</span>
              </div>

              <div className="form-field authorization-field">
                <label className="checkbox-label" htmlFor="authorized-target">
                  <input
                    id="authorized-target"
                    type="checkbox"
                    checked={authorizedTarget}
                    onChange={(e) => setAuthorizedTarget(e.target.checked)}
                    disabled={isSubmitting}
                  />
                  <span>
                    I confirm that I own or have explicit authorization to test this target endpoint.
                  </span>
                </label>
              </div>

              <div className="form-actions">
                <button
                  type="submit"
                  className="validate-button"
                  disabled={isSubmitting}
                >
                  {isSubmitting ? "Starting test..." : "Start test"}{" "}
                  <span>{isSubmitting ? "…" : "↗"}</span>
                </button>
              </div>

              {errorMessage && (
                <div className="form-message form-message-error" role="alert" style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: "0.75rem" }}>
                  <span>{errorMessage}</span>
                  <button
                    type="button"
                    onClick={async () => {
                      setReportNotice(null);
                      try {
                        const res = await fetch("/api/v1/reports", {
                          method: "POST",
                          headers: { "Content-Type": "application/json" },
                          credentials: "include",
                          body: JSON.stringify({
                            run_id: monitoredRunId ?? undefined,
                            message: errorMessage,
                            context: "Workspace form submission",
                          }),
                        });
                        if (res.ok) {
                          const data = await res.json();
                          if (data.mailto_url) {
                            window.open(data.mailto_url, "_blank", "noopener,noreferrer");
                          }
                          setReportNotice(`Report ${data.report_id.slice(0, 8)} prepared for ${data.recipient}.`);
                        }
                      } catch {
                        setReportNotice("Unable to submit report right now.");
                      }
                    }}
                    style={{
                      background: "transparent",
                      border: "1px solid currentColor",
                      borderRadius: "4px",
                      padding: "0.2rem 0.55rem",
                      fontSize: "0.75rem",
                      color: "inherit",
                      cursor: "pointer",
                    }}
                  >
                    Report issue
                  </button>
                </div>
              )}
              {reportNotice && (
                <p className="field-hint" style={{ marginTop: "0.4rem" }}>
                  {reportNotice}
                </p>
              )}

              {monitoredRunId && activeRunStatus && (
                <div className="run-created-banner" role="status" aria-live="polite">
                  <div className="run-created-row">
                    <span className="run-created-label">RUN ID</span>
                    <code className="run-created-value">{monitoredRunId}</code>
                  </div>

                  <div className="run-created-row">
                    <span className="run-created-label">STATUS</span>
                    <span className={`status-badge status-${activeRunStatus}`}>
                      <span className="status-badge-symbol" aria-hidden="true">
                        {getStatusSymbol(activeRunStatus)}
                      </span>
                      {activeRunStatus}
                    </span>
                    {isPolling && isRunActive && (
                      <span className="polling-note">polling</span>
                    )}
                    {isRunActive && (
                      <button
                        type="button"
                        className="cancel-run-button"
                        onClick={() => void handleCancelRun()}
                        disabled={isCancellingRun}
                      >
                        {isCancellingRun ? "Cancelling…" : "Cancel run"}
                      </button>
                    )}
                  </div>

                  {monitoredRun && (
                    <>
                      <div className="run-created-row">
                        <span className="run-created-label">REQUESTS</span>
                        <span className="run-created-value">
                          {monitoredRun.completed_count} / {monitoredRun.total_requests}
                        </span>
                      </div>

                      {monitoredRun.avg_latency_ms !== null && (
                        <div className="run-created-row">
                          <span className="run-created-label">AVG / P95</span>
                          <span className="run-created-value">
                            {formatLatency(monitoredRun.avg_latency_ms)} /{" "}
                            {formatLatency(monitoredRun.p95_ms)}
                          </span>
                        </div>
                      )}
                    </>
                  )}

                  {pollError && (
                    <p className="run-poll-error" role="alert">
                      {pollError}
                    </p>
                  )}
                  {cancelError && (
                    <p className="run-poll-error" role="alert">
                      {cancelError}
                    </p>
                  )}
                </div>
              )}
            </form>

            <div className="config-footer">
              <span>TRACEBENCH / EXPERIMENT CONFIGURATION</span>
              <span>
                {isSubmitting
                  ? "SUBMITTING RUN"
                  : activeRunStatus
                    ? `RUN ${activeRunStatus.toUpperCase()}`
                    : "READY FOR EXECUTION"}
              </span>
            </div>
          </section>

          <footer className="workspace-footer">
            <span>TRACEBENCH © 2026</span>
            <span>BUILT FOR API RELIABILITY.</span>
          </footer>
        </div>
      </main>
    </div>
  );
}

export default Workspace;