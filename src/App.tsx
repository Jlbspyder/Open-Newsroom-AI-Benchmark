import { useEffect, useRef, useState } from "react";
import type { AnchorHTMLAttributes } from "react";
import { ScrollLink, scrollSpy } from "react-scroll";
import demo from "../results/mock/demo.json";
import dataset from "../data/fixtures/council-demo.json";
import "./App.css";
import BenchmarkExplorer from "./benchmark/BenchmarkExplorer";

const download = `${import.meta.env.BASE_URL}downloads/mock-results.pdf`;
const navigation = [
  { id: "benchmark", label: "Benchmark Explorer" },
  { id: "results", label: "Scoring" },
  { id: "guidance", label: "Verification Guide" },
  { id: "methodology", label: "Methodology" },
];

function NativeNavAnchor(props: AnchorHTMLAttributes<HTMLAnchorElement>) {
  // Keep react-scroll's tracking, but let the browser follow the real href.
  // Its default Link handler prevents native anchor navigation.
  return <a {...props} onClick={undefined} />;
}
const NavLink = ScrollLink(NativeNavAnchor);

function App() {
  const [activeSection, setActiveSection] = useState("");
  const [headerOffset, setHeaderOffset] = useState(0);
  const [atPageEnd, setAtPageEnd] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const headerRef = useRef<HTMLElement>(null);
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const mediumScreen = window.matchMedia("(max-width: 1024px)");
    const resetMenu = () => setMenuOpen(false);
    mediumScreen.addEventListener("change", resetMenu);
    return () => mediumScreen.removeEventListener("change", resetMenu);
  }, []);
  useEffect(() => {
    if (!menuOpen) return;
    const closeOutside = (event: PointerEvent) => {
      if (event.target instanceof Node && !headerRef.current?.contains(event.target)) {
        setMenuOpen(false);
      }
    };
    document.addEventListener("pointerdown", closeOutside);
    return () => document.removeEventListener("pointerdown", closeOutside);
  }, [menuOpen]);
  useEffect(() => {
    const header = headerRef.current;
    if (!header) return;
    const observer = new ResizeObserver(() => {
      const anchorOffset = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop);
      setHeaderOffset(-(anchorOffset || header.offsetHeight + 16));
    });
    observer.observe(header);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    scrollSpy.update();
  }, [headerOffset]);
  useEffect(() => {
    // A short final section cannot always reach the scrollspy activation line.
    const updatePageEnd = () => {
      const methodology = document.getElementById("methodology");
      const remaining = document.documentElement.scrollHeight - window.scrollY - window.innerHeight;
      setAtPageEnd(remaining <= 2 && !!methodology && methodology.getBoundingClientRect().top < window.innerHeight);
    };
    window.addEventListener("scroll", updatePageEnd, { passive: true });
    window.addEventListener("resize", updatePageEnd);
    const observer = new ResizeObserver(() => {
      updatePageEnd();
      scrollSpy.update();
    });
    observer.observe(document.body);
    return () => {
      window.removeEventListener("scroll", updatePageEnd);
      window.removeEventListener("resize", updatePageEnd);
      observer.disconnect();
    };
  }, []);
  const currentSection = atPageEnd ? "methodology" : activeSection;
  const [category, setCategory] = useState("all");
  const [errorsOnly, setErrorsOnly] = useState(false);
  const claims = demo.claims.filter(
    (claim) =>
      (category === "all" || claim.category === category) &&
      (!errorsOnly || claim.status === "contradicted"),
  );
  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="masthead" ref={headerRef} onKeyDown={event => {
        if (event.key === "Escape" && menuOpen) {
          setMenuOpen(false);
          menuButtonRef.current?.focus();
        }
      }}>
        <a className="brand" href="#main">
          <span className="brand-mark" aria-hidden="true">
            N
          </span>{" "}
          OPEN NEWSROOM <span className="brand-sub">AI BENCHMARK</span>
        </a>
        <button
          className="nav-toggle"
          type="button"
          ref={menuButtonRef}
          aria-label={menuOpen ? "Close navigation menu" : "Open navigation menu"}
          aria-expanded={menuOpen}
          aria-controls="main-navigation"
          onClick={() => setMenuOpen(open => !open)}
        >
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
            <path d={menuOpen ? "M6 6l12 12M18 6L6 18" : "M4 6h16M4 12h16M4 18h16"} />
          </svg>
        </button>
        <nav id="main-navigation" aria-label="Main navigation" data-open={menuOpen} onClick={event => {
          if (event.target instanceof Element && event.target.closest("a")) setMenuOpen(false);
        }}>
          {navigation.map(({ id, label }) => (
            <NavLink
              key={id}
              to={id}
              href={`#${id}`}
              spy
              activeClass="scrollspy-current"
              offset={headerOffset}
              isDynamic
              aria-current={currentSection === id ? "location" : undefined}
              onSetActive={() => setActiveSection(id)}
              onSetInactive={() => setActiveSection(current => current === id ? "" : current)}
            >
              {label}
            </NavLink>
          ))}
        </nav>
      </header>
      <main id="main">
        <div className="demo-banner">
          <strong>DEMONSTRATION ONLY</strong>
        </div>
        <section className="intro">
          <div>
            <p className="eyebrow">INDEPENDENT EVIDENCE FOR LOCAL JOURNALISM</p>
            <h1>
              Before you trust the summary,{" "}
              <br />
              <span className="headline-highlight">check the facts.</span>
            </h1>
            <p className="lede">
              Explore how a council meeting report can get consequential details
              wrong, and follow each claim back to the official record.
            </p>
            <a className="button primary" href="#results">
              Explore the scoring demo
            </a>
          </div>
          <aside className="pilot-status">
            <span className="eyebrow">REAL MODEL BENCHMARK</span>
            <h2>Not published yet</h2>
            <p>
              We’re building a reproducible pilot. This demo explains the
              checks; it cannot tell you which AI tool to choose.
            </p>
            <span className="pill">0 models evaluated</span>
          </aside>
        </section>
        <BenchmarkExplorer />
        <section id="results" className="results-section">
          <div className="section-heading">
            <div>
              <p className="eyebrow">THE SCORING DEMONSTRATION</p>
              <h2>A real record. An intentionally flawed summary.</h2>
            </div>
            <a
              className="button"
              href={download}
              download="mock-results.pdf"
            >
              Download mock results (PDF)
            </a>
          </div>
          <div className="record-meta">
            <strong>Seattle City Council</strong>
            <span>November 21, 2023</span>
            <span>CB 120708 · 2024 budget</span>
            <a href={dataset.sources[1]} target="_blank" rel="noreferrer">
              Official meeting record
            </a>
          </div>
          <div className="summary-panel">
            <div>
              <span className="pill amber">
                MOCK SUMMARY · INTENTIONAL ERRORS
              </span>
              <p className="summary">
                {demo.summary.replace(
                  "MOCK SUMMARY WITH INTENTIONAL ERRORS: ",
                  "",
                )}
              </p>
            </div>
            <p className="summary-note">
              Written by hand to demonstrate scoring. Claims and reference
              mappings are also hand-authored. No generation or AI judging was
              performed.
            </p>
          </div>
          <div className="metrics" aria-label="Provisional category results">
            {demo.metrics.map((metric) => (
              <article key={metric.id} className="metric">
                <h3>{metric.label}</h3>
                <strong>
                  {metric.rate === null
                    ? "N/A"
                    : `${Math.round(metric.rate * 100)}%`}
                </strong>
                <p>
                  {metric.denominator
                    ? `${metric.numerator} of ${metric.denominator} assessable claims correct`
                    : "No assessable claims in this demo"}
                </p>
                <small>
                  {metric.uncertain} uncertain · {metric.excluded} excluded
                </small>
              </article>
            ))}
          </div>
          <p className="caption">
            Five provisional categories · rubric {demo.category_version} · No
            composite score. N/A does not mean an error-free report.
          </p>
          <div className="claim-heading">
            <h3>Inspect the claims</h3>
            <div className="filters">
              <label>
                Category{" "}
                <select
                  value={category}
                  onChange={(event) => setCategory(event.target.value)}
                >
                  <option value="all">All categories</option>
                  {demo.metrics.map((metric) => (
                    <option key={metric.id} value={metric.id}>
                      {metric.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="checkbox">
                <input
                  type="checkbox"
                  checked={errorsOnly}
                  onChange={(event) => setErrorsOnly(event.target.checked)}
                />{" "}
                Errors only
              </label>
            </div>
          </div>
          <p className="caption" aria-live="polite">
            Showing {claims.length} of {demo.claims.length} claims
          </p>
          <div className="claims">
            {claims.map((claim) => {
              const fact = dataset.facts.find(
                (item) => item.id === claim.fact_id,
              );
              return (
                <article className="claim" key={claim.id}>
                  <div>
                    <span
                      className={`pill ${claim.status === "correct" ? "green" : "red"}`}
                    >
                      {claim.status === "correct" ? "Correct" : "Contradicted"}
                    </span>
                    <h4>{claim.text}</h4>
                    <p>{fact?.subject}</p>
                  </div>
                  <div className="evidence">
                    <span className="eyebrow">OFFICIAL RECORD</span>
                    <p>
                      <strong>Expected: {String(fact?.expected)}</strong>
                    </p>
                    <p>{claim.evidence?.locator}</p>
                    <a
                      href={claim.evidence?.source_url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Check the legislative record
                    </a>
                    <small>
                      Source-checked by coding agent · human review pending
                    </small>
                  </div>
                </article>
              );
            })}
            {!claims.length && (
              <p className="empty">
                No claims match these filters. Try another category or turn off
                “Errors only.”
              </p>
            )}
          </div>
        </section>
        <section id="guidance" className="guidance">
          <div>
            <p className="eyebrow">USE AI MORE SAFELY</p>
            <h2>Keep the source in the loop.</h2>
            <p>General verification guidance, not findings about any model.</p>
            <a className="button" href={`${import.meta.env.BASE_URL}verification-guide.html`} target="_blank" rel="noreferrer">
              Print verification guide
            </a>
          </div>
          <ul>
            <li>
              <strong>Decisions and votes</strong> Check the final action,
              amendments and vote against official minutes. A proposal is not a
              passed motion.
            </li>
            <li>
              <strong>Numbers and context</strong> Verify the amount, year,
              units and subject together.
            </li>
            <li>
              <strong>Quotes and speakers</strong> Check wording and identity
              against the original recording where available.
            </li>
            <li>
              <strong>Unsupported claims</strong> Search the supplied source.
              Absence from a reference key alone does not prove fabrication.
            </li>
          </ul>
        </section>
        <section id="methodology" className="methodology">
          <div>
            <p className="eyebrow">TRANSPARENT BY DESIGN</p>
            <h2>What this demo can tell you</h2>
            <ul>
              {demo.limitations.map((limitation) => (
                <li key={limitation}>{limitation}</li>
              ))}
            </ul>
            <p>
              Unmatched claims remain uncertain. These results replay saved,
              structured checks; they are not independent judgments of arbitrary
              prose.
            </p>
          </div>
          <div>
            <h3>What comes next</h3>
            <p>
              MeetingBank remains a candidate for the real pilot. Its
              transcripts will not be bundled until the Zenodo and Hugging Face
              licensing discrepancy is resolved.
            </p>
            <p>
              The five categories are provisional and can be refined with
              journalist feedback. Real model results will be published
              separately with versions, sample sizes and limitations.
            </p>
            <h3>Test your own tool</h3>
            <p>
              The local prototype accepts a structured saved mock report without
              API keys. Run <code>python -m backend.app.scoring</code> from the
              project folder. See the README for setup and current limits.
            </p>
          </div>
        </section>
      </main>
      <footer>
        <span className="brand-mark foot" aria-hidden="true">
            N
          </span>
        <span>
         &copy; {new Date().getFullYear()} Open Newsroom AI Benchmark
        </span>
      </footer>
    </>
  );
}

export default App;
