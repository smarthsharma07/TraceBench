
import "./ClosingSection.css";
import horizontalLogo from "../assets/art_full.png";

function ClosingSection() {
  return (
    <footer className="closing-section">

      <section className="closing-cta">

        <span className="eyebrow">
          READY WHEN YOU ARE
        </span>

        <h2>
          Know what happens
          <br />
          when your API is
          <span> under pressure.</span>
        </h2>

        <p>
          Configure controlled workloads, measure
          performance and understand how your
          APIs behave.
        </p>

        <a href="#features" className="closing-button">
          Explore the workflow
          <span>↗</span>
        </a>

      </section>

      <div className="footer-bottom">

        <div className="footer-brand">
          <img className="footer-brand__logo" src={horizontalLogo} alt="TraceBench" />
        </div>

        <span className="footer-caption">
          © 2026 Smarth Sharma · API RELIABILITY &amp; PERFORMANCE LABORATORY
        </span>

        <a href="#top" className="back-to-top">
          BACK TO TOP ↑
        </a>

      </div>

    </footer>
  );
}

export default ClosingSection;
