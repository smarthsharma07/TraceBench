import "./Showcase.css"
function Showcase() {
  return (
    <section className="showcase" id="features">

      {/* Section introduction */}
      <div className="showcase-intro">
        <span className="eyebrow">
          THE TRACEBENCH EXPERIENCE
        </span>

        <h2>
          Every request tells
          <br />
          a story.
        </h2>

        <p>
          Go beyond sending requests. Understand
          how your APIs behave under pressure.
        </p>
      </div>

      {/* Slide 01 */}
      <article className="feature-slide" id="configure">

        <div className="feature-content">
          <span className="slide-index">01 — CONFIGURE</span>

          <h3>
            Define the workload.
            <span> Control the pressure.</span>
          </h3>

          <p>
            Choose your endpoint, HTTP method,
            request volume and concurrency.
            Build a controlled experiment before
            putting your API to the test.
          </p>
        </div>

        <div className="feature-preview">
          <span className="preview-label">
            EXPERIMENT CONFIGURATION
          </span>

          <div className="preview-field">
            <label>TARGET ENDPOINT</label>
            <div>https://httpbin.org/get</div>
          </div>

          <div className="preview-stats">
            <div>
              <strong>100</strong>
              <span>REQUESTS</span>
            </div>

            <div>
              <strong>20</strong>
              <span>CONCURRENCY</span>
            </div>

            <div>
              <strong>10s</strong>
              <span>TIMEOUT</span>
            </div>
          </div>

          <span className="preview-footer">
            CONFIGURATION PREVIEW / 01
          </span>
        </div>

      </article>

      {/* Slide 02 */}
      <article className="feature-slide" id="measure">

        <div className="feature-content">
          <span className="slide-index">02 — MEASURE</span>

          <h3>
            Average is not
            <span> the whole story.</span>
          </h3>

          <p>
            Analyse latency distributions, throughput
            and error rates. Understand the behaviour
            hidden behind an average response time.
          </p>
        </div>

        <div className="feature-preview">
          <span className="preview-label">
            PERFORMANCE OVERVIEW / SAMPLE DATA
          </span>

          <div className="preview-stats">
            <div>
              <strong>37.15</strong>
              <span>P50 / MS</span>
            </div>

            <div>
              <strong>280.45</strong>
              <span>P95 / MS</span>
            </div>

            <div>
              <strong>399.61</strong>
              <span>P99 / MS</span>
            </div>
          </div>

          <div className="preview-chart">
            <span>LATENCY DISTRIBUTION</span>

            <div className="chart-bars">
              {[25, 40, 65, 90, 72, 55, 35, 24, 15, 8].map(
                (height, index) => (
                  <div
                    key={index}
                    style={{ height: `${height}%` }}
                  />
                )
              )}
            </div>
          </div>

          <span className="preview-footer">
            METRICS PREVIEW / 02
          </span>
        </div>

      </article>

      {/* Slide 03 */}
      <article className="feature-slide" id="review">

        <div className="feature-content">
          <span className="slide-index">03 — REVIEW</span>

          <h3>
            Your experiments.
            <span> Your insights.</span>
          </h3>

          <p>
            Keep a record of your test runs,
            revisit previous measurements and
            track API performance over time.
          </p>
        </div>

        <div className="feature-preview">
          <span className="preview-label">
            EXPERIMENT HISTORY / ILLUSTRATIVE
          </span>

          {[
            ["Benchmark A", "100 requests"],
            ["Benchmark B", "500 requests"],
            ["Benchmark C", "1,000 requests"],
          ].map(([name, count]) => (
            <div className="history-entry" key={name}>
              <div>
                <strong>{name}</strong>
                <span>{count}</span>
              </div>

              <span className="history-status">
                COMPLETED
              </span>
            </div>
          ))}

          <span className="preview-footer">
            LOCAL EXPERIMENT ARCHIVE / 03
          </span>
        </div>

      </article>

      {/* Security by Design */}
      <div
        id="security"
        style={{
          marginTop: "5rem",
          paddingTop: "4rem",
          borderTop: "1px solid rgba(255, 255, 255, 0.08)",
        }}
      >
        <div className="showcase-intro" style={{ marginBottom: "2.5rem" }}>
          <span className="eyebrow">SECURITY BY DESIGN</span>
          <h2>
            Hardened for
            <br />
            external APIs.
          </h2>
          <p>
            Built-in safeguards protect user identity, internal networks, and target services.
          </p>
        </div>

        <div className="security-grid">
          {[
            [
              "GOOGLE OIDC + PKCE",
              "Passwordless authentication with HttpOnly cookies and server-side session revocation.",
            ],
            [
              "SSRF & DNS PINNING",
              "Blocks private, metadata, .gov/.mil, and financial targets while pinning validated IPs.",
            ],
            [
              "ENCRYPTED PII AT REST",
              "User identities and issue reports are encrypted with Fernet (AES) and blind-indexed.",
            ],
            [
              "ANTI-DDOS GUARDRAILS",
              "Enforces external request/concurrency caps, payload byte limits, and daily user quotas.",
            ],
          ].map(([title, desc]) => (
            <div key={title} className="security-card">
              <span className="security-card__eyebrow">{title}</span>
              <p className="security-card__desc">{desc}</p>
            </div>
          ))}
        </div>
      </div>

    </section>
  );
}

export default Showcase;
