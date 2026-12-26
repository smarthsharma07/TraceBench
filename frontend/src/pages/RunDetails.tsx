import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Link, useParams } from "react-router-dom";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Label,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import "./RunDetails.css";

type RunStatus = "queued" | "running" | "completed" | "failed" | "cancelled";
type RequestOutcome = "success" | "http_error" | "timeout" | "network_error";

interface RunDetailsResponse {
  id: string;
  status: RunStatus;
  target_label: string;
  method: string;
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

const ERROR_TYPE_LABELS: Record<string, string> = {
  ResponseTooLargeError: "Response exceeded 10 MB safety limit",
  ConnectError: "Connection or TLS handshake failed",
  ConnectTimeout: "TCP/TLS connection timed out",
  ReadTimeout: "Target response timed out",
  RemoteProtocolError: "Malformed HTTP response from target",
};

interface RequestSample {
  sequence_number: number;
  started_offset_ms: number;
  latency_ms: number;
  status_code: number | null;
  outcome: RequestOutcome;
  error_type: string | null;
}

interface HistogramBucket {
  range: string;
  count: number;
}

interface OutcomeCount {
  outcome: string;
  count: number;
}

interface ThroughputPoint {
  second: number;
  requests: number;
}

const SAMPLE_PAGE_SIZE = 50;
const SAMPLE_FETCH_LIMIT = 1000;
const POLL_INTERVAL_MS = 1000;
const RUN_STATUSES: readonly RunStatus[] = [
  "queued",
  "running",
  "completed",
  "failed",
  "cancelled",
];
const REQUEST_OUTCOMES: readonly RequestOutcome[] = [
  "success",
  "http_error",
  "timeout",
  "network_error",
];
const TERMINAL_STATUSES: ReadonlySet<RunStatus> = new Set([
  "completed",
  "failed",
  "cancelled",
]);
const CHART_TOOLTIP_STYLE = {
  backgroundColor: "#111",
  border: "1px solid rgba(255,255,255,0.18)",
  borderRadius: 5,
  color: "#f2f2f2",
  fontSize: 11,
};
const AXIS_TICK = { fill: "#777", fontSize: 10 };
const CHART_STROKE = "#d8d8d8";
const EMPTY_REQUEST_SAMPLES: RequestSample[] = [];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function isNullableNumber(value: unknown): value is number | null {
  return value === null || isFiniteNumber(value);
}

function isRunDetails(value: unknown): value is RunDetailsResponse {
  if (!isRecord(value)) {
    return false;
  }

  return (
    typeof value.id === "string" &&
    typeof value.status === "string" &&
    RUN_STATUSES.includes(value.status as RunStatus) &&
    typeof value.target_label === "string" &&
    typeof value.method === "string" &&
    isFiniteNumber(value.total_requests) &&
    isFiniteNumber(value.concurrency) &&
    isFiniteNumber(value.timeout_seconds) &&
    typeof value.created_at === "string" &&
    (typeof value.started_at === "string" || value.started_at === null) &&
    (typeof value.finished_at === "string" || value.finished_at === null) &&
    isNullableNumber(value.duration_ms) &&
    isFiniteNumber(value.completed_count) &&
    isFiniteNumber(value.success_count) &&
    isFiniteNumber(value.failure_count) &&
    isFiniteNumber(value.timeout_count) &&
    isNullableNumber(value.avg_latency_ms) &&
    isNullableNumber(value.p50_ms) &&
    isNullableNumber(value.p95_ms) &&
    isNullableNumber(value.p99_ms) &&
    isNullableNumber(value.throughput_rps) &&
    isNullableNumber(value.error_rate)
  );
}

function isRequestOutcome(value: unknown): value is RequestOutcome {
  return (
    typeof value === "string" &&
    REQUEST_OUTCOMES.includes(value as RequestOutcome)
  );
}

function isRequestSample(value: unknown): value is RequestSample {
  return (
    isRecord(value) &&
    isFiniteNumber(value.sequence_number) &&
    isFiniteNumber(value.started_offset_ms) &&
    isFiniteNumber(value.latency_ms) &&
    (isFiniteNumber(value.status_code) || value.status_code === null) &&
    isRequestOutcome(value.outcome) &&
    (typeof value.error_type === "string" || value.error_type === null)
  );
}

function isRequestSampleList(value: unknown): value is RequestSample[] {
  return Array.isArray(value) && value.every(isRequestSample);
}

function getErrorMessage(body: unknown, fallback: string): string {
  if (!isRecord(body)) {
    return fallback;
  }

  if (typeof body.detail === "string" && body.detail.trim()) {
    return body.detail;
  }

  return fallback;
}

async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

function formatLatency(value: number | null): string {
  return value === null ? "—" : `${value.toFixed(2)} ms`;
}

function formatTimestamp(value: string | null): string {
  if (value === null) {
    return "—";
  }
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function formatDuration(value: number | null): string {
  if (value === null) {
    return "—";
  }
  return value < 1000
    ? `${Math.round(value)} ms`
    : `${(value / 1000).toFixed(2)} s`;
}

function formatNumber(value: number | null, digits = 2): string {
  return value === null ? "—" : value.toFixed(digits);
}

function formatOutcome(outcome: string): string {
  return outcome.replaceAll("_", " ");
}

function getNiceBucketWidth(maxValue: number, bucketCount: number): number {
  if (maxValue <= 0) {
    return 1;
  }
  const rawWidth = maxValue / bucketCount;
  const magnitude = 10 ** Math.floor(Math.log10(rawWidth));
  const normalized = rawWidth / magnitude;
  const multiplier = normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 5 ? 5 : 10;
  return multiplier * magnitude;
}

function createHistogram(samples: readonly RequestSample[]): HistogramBucket[] {
  if (samples.length === 0) {
    return [];
  }
  const maxLatency = Math.max(...samples.map((sample) => sample.latency_ms));
  const targetBuckets = Math.min(20, Math.max(1, Math.ceil(Math.sqrt(samples.length))));
  const width = getNiceBucketWidth(maxLatency, targetBuckets);
  const bucketCount = Math.max(1, Math.ceil(maxLatency / width));
  const counts = Array.from({ length: bucketCount }, () => 0);

  for (const sample of samples) {
    const index = Math.min(
      bucketCount - 1,
      Math.floor(sample.latency_ms / width)
    );
    counts[index] += 1;
  }

  const precision = width < 10 ? 1 : 0;
  return counts.map((count, index) => {
    const start = index * width;
    const end = (index + 1) * width;
    return {
      range: `${start.toFixed(precision)}–${end.toFixed(precision)}`,
      count,
    };
  });
}

function createOutcomeCounts(samples: readonly RequestSample[]): OutcomeCount[] {
  const counts = new Map<RequestOutcome, number>(
    REQUEST_OUTCOMES.map((outcome) => [outcome, 0])
  );
  for (const sample of samples) {
    counts.set(sample.outcome, (counts.get(sample.outcome) ?? 0) + 1);
  }
  return REQUEST_OUTCOMES.map((outcome) => ({
    outcome: formatOutcome(outcome),
    count: counts.get(outcome) ?? 0,
  }));
}

function createThroughputSeries(
  samples: readonly RequestSample[]
): ThroughputPoint[] {
  const counts = new Map<number, number>();
  for (const sample of samples) {
    const second = Math.floor(sample.started_offset_ms / 1000);
    counts.set(second, (counts.get(second) ?? 0) + 1);
  }
  return [...counts.entries()]
    .sort(([first], [second]) => first - second)
    .map(([second, requests]) => ({ second, requests }));
}

function StatusBadge({ status }: { status: RunStatus }) {
  return (
    <span className={`run-details-status status-${status}`}>
      <span className="status-badge-symbol" aria-hidden="true">
        {status === "completed" ? "✓" : status === "failed" ? "✕" : status === "cancelled" ? "■" : "●"}
      </span>
      {status}
    </span>
  );
}

function RunDetails() {
  const { runId = "" } = useParams();
  const [runState, setRunState] = useState<{
    runId: string;
    data: RunDetailsResponse;
  } | null>(null);
  const runRef = useRef<RunDetailsResponse | null>(null);
  const [detailsErrorState, setDetailsErrorState] = useState<{
    runId: string;
    message: string;
  } | null>(null);
  const [pollErrorState, setPollErrorState] = useState<{
    runId: string;
    message: string;
  } | null>(null);
  const [runLoadState, setRunLoadState] = useState<{
    runId: string;
    retry: number;
    loading: boolean;
  } | null>(null);
  const [detailRetry, setDetailRetry] = useState(0);
  const [chartResult, setChartResult] = useState<{
    runId: string;
    retry: number;
    samples: RequestSample[];
    error: string | null;
  } | null>(null);
  const [chartRetry, setChartRetry] = useState(0);
  const [samplePageState, setSamplePageState] = useState<{
    runId: string;
    page: number;
  }>({ runId: "", page: 0 });
  const samplePage = samplePageState.runId === runId ? samplePageState.page : 0;
  const [pageRetry, setPageRetry] = useState(0);
  const [pageResult, setPageResult] = useState<{
    runId: string;
    page: number;
    retry: number;
    samples: RequestSample[];
    error: string | null;
  } | null>(null);

  const run = runState?.runId === runId ? runState.data : null;
  const detailsError =
    detailsErrorState?.runId === runId ? detailsErrorState.message : null;
  const pollError = pollErrorState?.runId === runId ? pollErrorState.message : null;
  const isLoadingRun =
    runLoadState?.runId !== runId ||
    runLoadState.retry !== detailRetry ||
    runLoadState.loading;
  const chartResultMatches =
    chartResult?.runId === runId && chartResult.retry === chartRetry;
  const chartSamples =
    chartResultMatches && chartResult
      ? chartResult.samples
      : EMPTY_REQUEST_SAMPLES;
  const chartError = chartResultMatches ? chartResult.error : null;
  const isLoadingCharts =
    run?.status === "completed" &&
    run.completed_count > 0 &&
    !chartResultMatches;
  const pageResultMatches =
    pageResult?.runId === runId &&
    pageResult.page === samplePage &&
    pageResult.retry === pageRetry;
  const pageSamples = pageResultMatches ? pageResult.samples : [];
  const pageError = pageResultMatches ? pageResult.error : null;
  const isLoadingPage =
    run?.status === "completed" &&
    run.completed_count > 0 &&
    !pageResultMatches;

  useEffect(() => {
    runRef.current = null;

    if (!runId.trim()) {
      return;
    }

    let disposed = false;
    let inFlight = false;
    let intervalId: number | null = null;
    let controller: AbortController | null = null;

    const stopPolling = () => {
      if (intervalId !== null) {
        window.clearInterval(intervalId);
        intervalId = null;
      }
    };

    const pollRun = async () => {
      if (disposed || inFlight) {
        return;
      }
      inFlight = true;
      controller = new AbortController();

      try {
        const response = await fetch(
          `/api/v1/runs/${encodeURIComponent(runId)}`,
          { signal: controller.signal }
        );
        const body = await readJson(response);
        if (disposed || controller.signal.aborted) {
          return;
        }
        if (!response.ok) {
          const message = getErrorMessage(
            body,
            `Unable to load this run (status ${response.status}).`
          );
          if (response.status === 404) {
            setDetailsErrorState({ runId, message });
            stopPolling();
          } else if (runRef.current === null) {
            setDetailsErrorState({ runId, message });
          } else {
            setPollErrorState({ runId, message: `${message} Retrying...` });
          }
          return;
        }
        if (!isRunDetails(body)) {
          const message = "The backend returned an invalid run details response.";
          if (runRef.current === null) {
            setDetailsErrorState({ runId, message });
          } else {
            setPollErrorState({ runId, message });
          }
          return;
        }

        runRef.current = body;
        setRunState({ runId, data: body });
        setDetailsErrorState(null);
        setPollErrorState(null);
        if (TERMINAL_STATUSES.has(body.status)) {
          stopPolling();
        }
      } catch (error) {
        if (error instanceof DOMException && error.name === "AbortError") {
          return;
        }
        if (!disposed) {
          if (runRef.current === null) {
            setDetailsErrorState({
              runId,
              message: "Unable to reach the backend. Retrying...",
            });
          } else {
            setPollErrorState({
              runId,
              message: "Unable to refresh run status. Retrying...",
            });
          }
        }
      } finally {
        inFlight = false;
        controller = null;
        if (!disposed) {
          setRunLoadState({ runId, retry: detailRetry, loading: false });
        }
      }
    };

    void pollRun();
    intervalId = window.setInterval(() => {
      void pollRun();
    }, POLL_INTERVAL_MS);

    return () => {
      disposed = true;
      stopPolling();
      controller?.abort();
    };
  }, [runId, detailRetry]);

  useEffect(() => {
    if (!run || run.status !== "completed" || run.completed_count === 0) {
      return;
    }

    let disposed = false;
    const controller = new AbortController();

    const loadChartSamples = async () => {
      const allSamples: RequestSample[] = [];
      try {
        for (let offset = 0; offset < run.completed_count; offset += SAMPLE_FETCH_LIMIT) {
          const limit = Math.min(SAMPLE_FETCH_LIMIT, run.completed_count - offset);
          const response = await fetch(
            `/api/v1/runs/${encodeURIComponent(runId)}/samples?limit=${limit}&offset=${offset}`,
            { signal: controller.signal }
          );
          const body = await readJson(response);
          if (!response.ok) {
            throw new Error(
              getErrorMessage(body, `Unable to load request samples (status ${response.status}).`)
            );
          }
          if (!isRequestSampleList(body)) {
            throw new Error("The backend returned an invalid request samples response.");
          }
          allSamples.push(...body);
          if (body.length < limit) {
            break;
          }
        }
        if (!disposed) {
          setChartResult({
            runId,
            retry: chartRetry,
            samples: allSamples,
            error: null,
          });
        }
      } catch (error) {
        if (error instanceof DOMException && error.name === "AbortError") {
          return;
        }
        if (!disposed) {
          setChartResult({
            runId,
            retry: chartRetry,
            samples: [],
            error: error instanceof Error ? error.message : "Unable to load request samples.",
          });
        }
      }
    };

    void loadChartSamples();
    return () => {
      disposed = true;
      controller.abort();
    };
  }, [run, runId, chartRetry]);

  useEffect(() => {
    if (!run || run.status !== "completed" || run.completed_count === 0) {
      return;
    }
    let disposed = false;
    const controller = new AbortController();

    const loadPage = async () => {
      try {
        const offset = samplePage * SAMPLE_PAGE_SIZE;
        const response = await fetch(
          `/api/v1/runs/${encodeURIComponent(runId)}/samples?limit=${SAMPLE_PAGE_SIZE}&offset=${offset}`,
          { signal: controller.signal }
        );
        const body = await readJson(response);
        if (!response.ok) {
          throw new Error(
            getErrorMessage(body, `Unable to load this sample page (status ${response.status}).`)
          );
        }
        if (!isRequestSampleList(body)) {
          throw new Error("The backend returned an invalid request samples response.");
        }
        if (!disposed) {
          setPageResult({
            runId,
            page: samplePage,
            retry: pageRetry,
            samples: body,
            error: null,
          });
        }
      } catch (error) {
        if (error instanceof DOMException && error.name === "AbortError") {
          return;
        }
        if (!disposed) {
          setPageResult({
            runId,
            page: samplePage,
            retry: pageRetry,
            samples: [],
            error: error instanceof Error ? error.message : "Unable to load request samples.",
          });
        }
      }
    };

    void loadPage();
    return () => {
      disposed = true;
      controller.abort();
    };
  }, [run, runId, samplePage, pageRetry]);

  const histogram = useMemo(() => createHistogram(chartSamples), [chartSamples]);
  const outcomeCounts = useMemo(
    () => createOutcomeCounts(chartSamples),
    [chartSamples]
  );
  const statusCounts = useMemo(() => {
    const counts = new Map<number, number>();
    for (const sample of chartSamples) {
      if (sample.status_code !== null) {
        counts.set(
          sample.status_code,
          (counts.get(sample.status_code) ?? 0) + 1
        );
      }
    }
    return [...counts.entries()]
      .sort(([first], [second]) => first - second)
      .map(([statusCode, count]) => ({ statusCode, count }));
  }, [chartSamples]);
  const throughputSeries = useMemo(
    () => createThroughputSeries(chartSamples),
    [chartSamples]
  );
  const successRate =
    run && run.completed_count > 0
      ? (run.success_count / run.completed_count) * 100
      : null;
  const pageCount = run
    ? Math.ceil(run.completed_count / SAMPLE_PAGE_SIZE)
    : 0;
  const hasCompletedSamples = run?.status === "completed";

  const retryChartSamples = useCallback(() => {
    setChartRetry((value) => value + 1);
  }, []);

  if (!runId.trim()) {
    return (
      <main className="run-details-page">
        <Link to="/app" className="run-details-back">← Back to workspace</Link>
        <div className="run-details-message" role="alert">
          A run ID is required to load run details.
        </div>
      </main>
    );
  }

  if (!run && (isLoadingRun || detailsError)) {
    return (
      <main className="run-details-page">
        <Link to="/app" className="run-details-back">← Back to workspace</Link>
        {detailsError ? (
          <div className="run-details-message run-details-error" role="alert">
            <h1>Run unavailable</h1>
            <p>{detailsError}</p>
            {!detailsError.includes("404") && (
              <button
                type="button"
                className="run-details-button"
                onClick={() => setDetailRetry((value) => value + 1)}
              >
                Retry
              </button>
            )}
          </div>
        ) : (
          <div className="run-details-message" role="status">Loading run details…</div>
        )}
      </main>
    );
  }

  if (!run) {
    return null;
  }

  return (
    <main className="run-details-page">
      <header className="run-details-topbar">
        <Link to="/app" className="run-details-back">← Workspace</Link>
        <span className="run-details-topbar-label">API PERFORMANCE LABORATORY</span>
      </header>

      <div className="run-details-content">
        <div className="run-details-breadcrumb">
          <Link to="/app">Workspace</Link>
          <span>/</span>
          <strong>Run details</strong>
        </div>

        <section className="run-details-heading">
          <div className="run-details-title">
            <span className="run-details-eyebrow">EXPERIMENT ANALYSIS</span>
            <h1>{run.target_label}</h1>
            <div className="run-details-id">
              <span>{run.method}</span>
              <code title={run.id}>{run.id}</code>
            </div>
          </div>
          <StatusBadge status={run.status} />
        </section>

        {pollError && (
          <div className="run-details-notice" role="status">{pollError}</div>
        )}
        {run.status === "queued" || run.status === "running" ? (
          <div className="run-details-notice" role="status">
            {run.status === "queued" ? "Run queued." : "Experiment is running."}
            {" "}Run status is refreshed automatically.
          </div>
        ) : null}

        <section className="run-overview-grid" aria-label="Run configuration and timing">
          <div className="run-overview-item">
            <span>Total requests</span><strong>{run.total_requests.toLocaleString()}</strong>
          </div>
          <div className="run-overview-item">
            <span>Concurrency</span><strong>{run.concurrency}</strong>
          </div>
          <div className="run-overview-item">
            <span>Timeout</span><strong>{run.timeout_seconds} s</strong>
          </div>
          <div className="run-overview-item">
            <span>Duration</span><strong>{formatDuration(run.duration_ms)}</strong>
          </div>
          <div className="run-overview-item">
            <span>Created</span><strong>{formatTimestamp(run.created_at)}</strong>
          </div>
          <div className="run-overview-item">
            <span>Started</span><strong>{formatTimestamp(run.started_at)}</strong>
          </div>
          <div className="run-overview-item">
            <span>Finished</span><strong>{formatTimestamp(run.finished_at)}</strong>
          </div>
        </section>

        <section className="run-metrics-grid" aria-label="Run performance metrics">
          <Metric label="AVERAGE LATENCY" value={formatLatency(run.avg_latency_ms)} />
          <Metric label="P50 LATENCY" value={formatLatency(run.p50_ms)} />
          <Metric label="P95 LATENCY" value={formatLatency(run.p95_ms)} />
          <Metric label="P99 LATENCY" value={formatLatency(run.p99_ms)} />
          <Metric
            label="THROUGHPUT"
            value={run.throughput_rps === null ? "—" : `${formatNumber(run.throughput_rps)} req/s`}
          />
          <Metric
            label="SUCCESS RATE"
            value={successRate === null ? "—" : `${successRate.toFixed(1)}%`}
          />
          <Metric label="COMPLETED" value={run.completed_count.toLocaleString()} />
          <Metric label="FAILED" value={run.failure_count.toLocaleString()} />
          <Metric label="TIMEOUTS" value={run.timeout_count.toLocaleString()} />
        </section>

        <section className="run-charts-grid" aria-label="Run analytics charts">
          <ChartPanel
            className="run-chart-wide"
            eyebrow="REQUEST TIMELINE"
            title="Latency per request"
            subtitle="One point per persisted request sample."
          >
            {renderChartState({
              run,
              hasCompletedSamples,
              isLoading: isLoadingCharts,
              error: chartError,
              sampleCount: chartSamples.length,
              onRetry: retryChartSamples,
              content: (
                <ResponsiveContainer width="100%" height={280}>
                  <LineChart data={chartSamples}>
                    <CartesianGrid stroke="rgba(255,255,255,0.07)" vertical={false} />
                    <XAxis dataKey="sequence_number" tick={AXIS_TICK} minTickGap={32}>
                      <Label value="Request sequence" position="insideBottom" offset={-2} fill="#777" fontSize={10} />
                    </XAxis>
                    <YAxis tick={AXIS_TICK} width={54}>
                      <Label value="Latency (ms)" angle={-90} position="insideLeft" fill="#777" fontSize={10} />
                    </YAxis>
                    <Tooltip contentStyle={CHART_TOOLTIP_STYLE} labelFormatter={(label) => `Request ${label}`} />
                    <Line
                      type="monotone"
                      dataKey="latency_ms"
                      name="Latency"
                      stroke={CHART_STROKE}
                      strokeWidth={1.5}
                      dot={chartSamples.length <= 120 ? { r: 2, fill: CHART_STROKE } : false}
                      activeDot={{ r: 4 }}
                    />
                  </LineChart>
                </ResponsiveContainer>
              ),
            })}
          </ChartPanel>

          <ChartPanel eyebrow="LATENCY DISTRIBUTION" title="Sample histogram">
            {renderChartState({
              run,
              hasCompletedSamples,
              isLoading: isLoadingCharts,
              error: chartError,
              sampleCount: chartSamples.length,
              onRetry: retryChartSamples,
              content: (
                <ResponsiveContainer width="100%" height={260}>
                  <BarChart data={histogram}>
                    <CartesianGrid stroke="rgba(255,255,255,0.07)" vertical={false} />
                    <XAxis dataKey="range" tick={AXIS_TICK} interval="preserveStartEnd">
                      <Label value="Latency range (ms)" position="insideBottom" offset={-2} fill="#777" fontSize={10} />
                    </XAxis>
                    <YAxis allowDecimals={false} tick={AXIS_TICK} width={40}>
                      <Label value="Requests" angle={-90} position="insideLeft" fill="#777" fontSize={10} />
                    </YAxis>
                    <Tooltip contentStyle={CHART_TOOLTIP_STYLE} />
                    <Bar dataKey="count" name="Requests" fill={CHART_STROKE} />
                  </BarChart>
                </ResponsiveContainer>
              ),
            })}
          </ChartPanel>

          <ChartPanel eyebrow="REQUEST OUTCOMES" title="Outcome breakdown">
            {renderChartState({
              run,
              hasCompletedSamples,
              isLoading: isLoadingCharts,
              error: chartError,
              sampleCount: chartSamples.length,
              onRetry: retryChartSamples,
              content: (
                <>
                  <ResponsiveContainer width="100%" height={230}>
                    <BarChart data={outcomeCounts} layout="vertical" margin={{ left: 15 }}>
                      <CartesianGrid stroke="rgba(255,255,255,0.07)" horizontal={false} />
                      <XAxis type="number" allowDecimals={false} tick={AXIS_TICK}>
                        <Label value="Requests" position="insideBottom" offset={-2} fill="#777" fontSize={10} />
                      </XAxis>
                      <YAxis type="category" dataKey="outcome" tick={AXIS_TICK} width={112} />
                      <Tooltip contentStyle={CHART_TOOLTIP_STYLE} />
                      <Bar dataKey="count" name="Requests" fill={CHART_STROKE} />
                    </BarChart>
                  </ResponsiveContainer>
                  <div className="status-code-breakdown">
                    <h3>HTTP status codes</h3>
                    {statusCounts.length > 0 ? (
                      <ul>
                        {statusCounts.map(({ statusCode, count }) => (
                          <li key={statusCode}>
                            <span>{statusCode}</span><strong>{count}</strong>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p>No HTTP status codes in the available samples.</p>
                    )}
                  </div>
                </>
              ),
            })}
          </ChartPanel>

          <ChartPanel
            eyebrow="REQUEST-START THROUGHPUT"
            title="Requests initiated over time"
            subtitle="Requests started per one-second interval; not server-side processing throughput."
          >
            {renderChartState({
              run,
              hasCompletedSamples,
              isLoading: isLoadingCharts,
              error: chartError,
              sampleCount: chartSamples.length,
              onRetry: retryChartSamples,
              content: (
                <ResponsiveContainer width="100%" height={260}>
                  <LineChart data={throughputSeries}>
                    <CartesianGrid stroke="rgba(255,255,255,0.07)" vertical={false} />
                    <XAxis dataKey="second" type="number" tick={AXIS_TICK} domain={["dataMin", "dataMax"]}>
                      <Label value="Seconds from run start" position="insideBottom" offset={-2} fill="#777" fontSize={10} />
                    </XAxis>
                    <YAxis allowDecimals={false} tick={AXIS_TICK} width={45}>
                      <Label value="Requests / second" angle={-90} position="insideLeft" fill="#777" fontSize={10} />
                    </YAxis>
                    <Tooltip
                      contentStyle={CHART_TOOLTIP_STYLE}
                      labelFormatter={(label) => `Second ${label}`}
                    />
                    <Line
                      type="monotone"
                      dataKey="requests"
                      name="Requests started"
                      stroke={CHART_STROKE}
                      strokeWidth={1.5}
                      dot={{ r: 2, fill: CHART_STROKE }}
                      activeDot={{ r: 4 }}
                    />
                  </LineChart>
                </ResponsiveContainer>
              ),
            })}
          </ChartPanel>
        </section>

        <section className="run-samples-panel">
          <div className="run-samples-heading">
            <div>
              <span className="run-details-eyebrow">PERSISTED REQUESTS</span>
              <h2>Request samples</h2>
            </div>
            <span className="run-samples-count">
              {hasCompletedSamples ? `${run.completed_count.toLocaleString()} samples` : "NOT AVAILABLE"}
            </span>
          </div>

          {!hasCompletedSamples ? (
            <div className="run-samples-state">
              {run.status === "queued" || run.status === "running"
                ? "Request samples are persisted after the experiment finishes. They are not streamed while the run is active."
                : `No persisted request samples are available for this ${run.status} run.`}
            </div>
          ) : isLoadingPage ? (
            <div className="run-samples-state" role="status">Loading request samples…</div>
          ) : pageError ? (
            <div className="run-samples-state run-details-error" role="alert">
              <p>{pageError}</p>
              <button
                type="button"
                className="run-details-button"
                onClick={() => setPageRetry((value) => value + 1)}
              >
                Retry page
              </button>
            </div>
          ) : run.completed_count === 0 || pageSamples.length === 0 ? (
            <div className="run-samples-state">This completed run has no request samples.</div>
          ) : (
            <>
              <div className="run-samples-table-wrap">
                <table className="run-samples-table">
                  <thead>
                    <tr>
                      <th>Sequence</th>
                      <th>Start offset</th>
                      <th>Latency</th>
                      <th>HTTP status</th>
                      <th>Outcome</th>
                      <th>Error type</th>
                    </tr>
                  </thead>
                  <tbody>
                    {pageSamples.map((sample) => (
                      <tr key={sample.sequence_number}>
                        <td>{sample.sequence_number}</td>
                        <td>{formatNumber(sample.started_offset_ms)} ms</td>
                        <td>{formatNumber(sample.latency_ms)} ms</td>
                        <td>{sample.status_code ?? "—"}</td>
                        <td><span className={`sample-outcome sample-outcome-${sample.outcome}`}>{formatOutcome(sample.outcome)}</span></td>
                        <td title={sample.error_type ? ERROR_TYPE_LABELS[sample.error_type] ?? sample.error_type : undefined}>
                          {sample.error_type
                            ? ERROR_TYPE_LABELS[sample.error_type]
                              ? `${sample.error_type} (${ERROR_TYPE_LABELS[sample.error_type]})`
                              : sample.error_type
                            : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="run-samples-pagination">
                <span>
                  Page {samplePage + 1} of {Math.max(1, pageCount)}
                </span>
                <div>
                  <button
                    type="button"
                    className="run-details-button"
                    disabled={samplePage === 0}
                    onClick={() =>
                      setSamplePageState({
                        runId,
                        page: Math.max(0, samplePage - 1),
                      })
                    }
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    className="run-details-button"
                    disabled={samplePage + 1 >= pageCount}
                    onClick={() =>
                      setSamplePageState({
                        runId,
                        page: Math.min(pageCount - 1, samplePage + 1),
                      })
                    }
                  >
                    Next
                  </button>
                </div>
              </div>
            </>
          )}
        </section>

        <footer className="run-details-footer">
          <Link to="/app">← Return to workspace</Link>
          {run.status === "queued" || run.status === "running" ? (
            <span>{isLoadingRun ? "Refreshing…" : "LIVE STATUS"}</span>
          ) : null}
        </footer>
      </div>
    </main>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="run-metric-card">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function ChartPanel({
  className = "",
  eyebrow,
  title,
  subtitle,
  children,
}: {
  className?: string;
  eyebrow: string;
  title: string;
  subtitle?: string;
  children: ReactNode;
}) {
  return (
    <section className={`run-chart-panel ${className}`}>
      <div className="run-chart-heading">
        <span className="run-details-eyebrow">{eyebrow}</span>
        <h2>{title}</h2>
        {subtitle ? <p>{subtitle}</p> : null}
      </div>
      <div className="run-chart-body">{children}</div>
    </section>
  );
}

function renderChartState({
  run,
  hasCompletedSamples,
  isLoading,
  error,
  sampleCount,
  onRetry,
  content,
}: {
  run: RunDetailsResponse;
  hasCompletedSamples: boolean;
  isLoading: boolean;
  error: string | null;
  sampleCount: number;
  onRetry: () => void;
  content: ReactNode;
}) {
  if (!hasCompletedSamples) {
    return (
      <div className="run-chart-state">
        {run.status === "queued" || run.status === "running"
          ? "Charts will be available when persisted request samples are ready."
          : `No request samples are available for this ${run.status} run.`}
      </div>
    );
  }
  if (isLoading) {
    return <div className="run-chart-state" role="status">Loading persisted samples…</div>;
  }
  if (error) {
    return (
      <div className="run-chart-state run-details-error" role="alert">
        <p>{error}</p>
        <button type="button" className="run-details-button" onClick={onRetry}>Retry</button>
      </div>
    );
  }
  if (sampleCount === 0) {
    return <div className="run-chart-state">No request samples were returned by the backend.</div>;
  }
  return content;
}

export default RunDetails;
