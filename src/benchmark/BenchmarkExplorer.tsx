import { lazy, Suspense, useState } from "react";
import published from "../../results/published/index.json";
import config from "../../data/categories.json";
import {
  aggregate,
  filterRuns,
  formatPercent,
  modelKey,
  modelLabel,
  percentage,
  publicCatalog,
  unequalCoverage,
} from "./data";
import type { Catalog, Filters } from "./data";
import { syntheticCatalog } from "./synthetic";
import {
  categoryExplanation,
  categoryLabel,
  categoryWhy,
  claimExplanation,
  completenessExplanation,
  completenessWhy,
  outcomes,
  unscored,
} from "./language";
import "./explorer.css";

const ComparisonChart = lazy(() =>
  import("./ComparisonChart").then((module) => ({
    default: module.ComparisonChart,
  })),
);

const approved = publicCatalog(published as Catalog);
const colors = ["#7353a8", "#39754c", "#a16c18", "#8d426a", "#404b64"];
const categoryLabels: Record<string, string> = {
  quote: "Quotes",
  speaker: "Who said what",
  number: "Numbers and figures",
  decision: "Votes and decisions",
  unsupported: "Not supported*",
};

export default function BenchmarkExplorer() {
  const [preview, setPreview] = useState(false);
  return (
    <section id="benchmark" className="benchmark-explorer">
      <div className="section-heading">
        <div>
          <p className="eyebrow">COMPARE MODELS WITH EVIDENCE</p>
          <h2>Benchmark Explorer</h2>
        </div>
        <span className="pill">No overall model ranking</span>
      </div>
      <div
        className="explorer-modes"
        role="group"
        aria-label="Benchmark data source"
      >
        <button
          className={`button ${!preview ? "primary" : ""}`}
          aria-pressed={!preview}
          onClick={() => setPreview(false)}
        >
          Public benchmark
        </button>
        <button
          className={`button ${preview ? "primary" : ""}`}
          aria-pressed={preview}
          onClick={() => setPreview(true)}
        >
          Preview invented examples (synthetic)
        </button>
      </div>
      {preview ? (
        <div className="demo-banner fixture-warning">
          <strong>SYNTHETIC DEVELOPMENT PREVIEW</strong>
          <span>
            All model names, meetings, evaluation dates, counts and evidence
            below are invented. These are not actual AI model results.
          </span>
        </div>
      ) : null}
      <ExplorerData
        key={preview ? "synthetic" : "public"}
        catalog={preview ? syntheticCatalog : approved}
        synthetic={preview}
      />
    </section>
  );
}

export function ExplorerData({
  catalog,
  synthetic,
}: {
  catalog: Catalog;
  synthetic: boolean;
}) {
  const [filters, setFilters] = useState<Filters>({
    release: catalog.releases[0]?.id ?? "",
    model: "all",
    meeting: "all",
    category: "all",
  });
  const releaseRuns = catalog.runs.filter(
    (run) => run.release === filters.release,
  );
  const models = [
    ...new Map(
      releaseRuns.map((run) => [modelKey(run), modelLabel(run)]),
    ).entries(),
  ];
  const meetings = [...new Set(releaseRuns.map((run) => run.meeting))];
  const runs = filterRuns(catalog.runs, filters);
  const categories = config.categories.filter(
    (c) => filters.category === "all" || c.id === filters.category,
  );
  const groups = aggregate(
    runs,
    categories.map((c) => c.id),
  );
  const series = groups.map((group, i) => ({
    key: `model${i}`,
    label: group.label,
    color: colors[i % colors.length],
  }));
  const categoryData = categories.map((c) => ({
    label: categoryLabels[c.id] ?? c.label,
    ...Object.fromEntries(
      groups.map((g, i) => [
        `model${i}`,
        percentage(
          g.categories[c.id].numerator,
          g.categories[c.id].denominator,
        ),
      ]),
    ),
    ...Object.fromEntries(
      groups.map((g, i) => [
        `model${i}Explanation`,
        categoryExplanation(c.id, g.categories[c.id]),
      ]),
    ),
  }));
  const errors = runs.flatMap((run) =>
    run.errors
      .filter(
        (error) =>
          filters.category === "all" || error.category === filters.category,
      )
      .map((error) => ({ run, error })),
  );
  const mark = synthetic ? "Synthetic · " : "";
  const update = (key: keyof Filters, value: string) =>
    setFilters((previous) =>
      key === "release"
        ? { ...previous, release: value, model: "all", meeting: "all" }
        : { ...previous, [key]: value },
    );

  if (!catalog.runs.length)
    return (
      <div className="benchmark-empty" role="status">
        <p className="eyebrow">AWAITING APPROVED EVALUATIONS</p>
        <h3>No public benchmark results yet.</h3>
        <p>
          No real model results have been evaluated and approved for
          publication. There are no model performance charts or rankings to
          show.
        </p>
        <p>
          Use the separate synthetic preview to explore the interface, or
          continue to the official-record scoring demonstration below.
        </p>
        <a href="#results">View the scoring demonstration</a>
      </div>
    );

  return (
    <>
      <div className="explorer-filters">
        <label>
          Benchmark release
          <select
            value={filters.release}
            onChange={(e) => update("release", e.target.value)}
          >
            {catalog.releases.map((r) => (
              <option key={r.id} value={r.id}>
                {r.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Model and version
          <select
            value={filters.model}
            onChange={(e) => update("model", e.target.value)}
          >
            <option value="all">All models</option>
            {models.map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Meeting
          <select
            value={filters.meeting}
            onChange={(e) => update("meeting", e.target.value)}
          >
            <option value="all">All meetings</option>
            {meetings.map((meeting) => (
              <option key={meeting}>{meeting}</option>
            ))}
          </select>
        </label>
        <label>
          What to check
          <select
            value={filters.category}
            onChange={(e) => update("category", e.target.value)}
          >
            <option value="all">All categories</option>
            {config.categories.map((c) => (
              <option key={c.id} value={c.id}>
                {categoryLabel(c.id, c.label)}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="caption" aria-live="polite" aria-atomic="true">
        {mark}
        {groups.length} model versions ·{" "}
        {new Set(runs.map((r) => r.meeting)).size} meetings · {runs.length}{" "}
        individual tests · {filters.release}. Showing{" "}
        {filters.model === "all"
          ? "all models"
          : models.find(([key]) => key === filters.model)?.[1]}
        , {filters.meeting === "all" ? "all meetings" : filters.meeting},{" "}
        {filters.category === "all"
          ? "all categories"
          : categoryLabel(filters.category)}
        .
      </p>
      <p className="caption">
        Task: writing a council report from a transcript. Changing “What to
        check” updates the category results and error examples. The claim
        breakdown and important facts captured always cover the whole reports
        selected above.
      </p>
      <details className="reading-help">
        <summary>How are the percentages calculated?</summary>
        <p>
          We add up the claims counted and the total claims checked across the
          selected individual tests, then divide. This weights results by how
          many claims were checked, rather than averaging percentages. A claim
          can appear in more than one category, so category totals must not be
          added together. Uncertain claims and claims outside the scoring
          criteria are left out of the percentages.
        </p>
        <p>
          Technical method: summed numerators divided by summed assessable
          denominators. The five evaluation categories remain provisional.
          Important facts captured is the separate key fact recall metric. Model
          versions, sample sizes, evaluation criteria and test conditions are
          available below.
        </p>
      </details>
      <details className="reading-help">
        <summary>What do the different outcomes mean?</summary>
        <dl className="outcome-definitions">
          {Object.entries(outcomes).map(([name, meaning]) => (
            <div key={name}>
              <dt>
                {name === "Excluded"
                  ? "Excluded (not included in scoring)"
                  : name}
              </dt>
              <dd>{meaning}</dd>
            </div>
          ))}
        </dl>
        <p>
          Unsupported does not mean false or fabricated. That conclusion
          requires further evidence.
        </p>
      </details>
      {unequalCoverage(runs) && (
        <p className="demo-banner">
          These models were tested on different meetings or different numbers of
          repeat tests, so the results are not directly comparable. Select a
          shared meeting and check the individual test details.
        </p>
      )}
      {!runs.length ? (
        <p className="empty" role="status">
          No results match these filters. Select another model, meeting or
          release.
        </p>
      ) : (
        <Suspense
          fallback={<p role="status">Loading comparison charts and tables…</p>}
        >
          <div className="chart-panel">
            <ComparisonChart
              title={`${mark}Category comparison`}
              description="For accuracy, a higher percentage means more claims were correct. *For claims not supported by the source, lower is better: this includes both unsupported and contradicted claims. N/A means there were no claims that could be assessed; no bar is shown. Read the explanations below each model."
              data={categoryData}
              series={series}
              percent
            />
            <div className="result-summaries">
              {categories.map((c) => (
                <section className="category-reading" key={c.id}>
                  <h3>{categoryLabel(c.id, c.label)}</h3>
                  <p className="category-why">{categoryWhy(c.id)}</p>
                  {groups.map((g) => {
                    const metric = g.categories[c.id];
                    return (
                      <div className="result-reading" key={g.key}>
                        <h4>
                          {g.label}{" "}
                          <span>
                            {formatPercent(
                              metric.numerator,
                              metric.denominator,
                            )}
                          </span>
                        </h4>
                        <p>{categoryExplanation(c.id, metric)}</p>
                        <p className="caption">
                          {unscored(metric.uncertain, metric.excluded)}
                        </p>
                      </div>
                    );
                  })}
                </section>
              ))}
            </div>
            <details className="reading-help">
              <summary>Show detailed category counts and percentages</summary>
              <div
                className="table-scroll"
                role="region"
                tabIndex={0}
                aria-label="Category comparison data"
              >
                <table>
                  <caption>
                    {mark}Category results and total claims checked
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">Model / version</th>
                      <th scope="col">Category</th>
                      <th scope="col">Claims counted / claims checked</th>
                      <th scope="col">Percentage and meaning</th>
                      <th scope="col">Uncertain</th>
                      <th scope="col">Claims not included in scoring</th>
                    </tr>
                  </thead>
                  <tbody>
                    {groups.flatMap((g) =>
                      categories.map((c) => {
                        const metric = g.categories[c.id];
                        return (
                          <tr key={`${g.key}-${c.id}`}>
                            <th scope="row">{g.label}</th>
                            <td>
                              {categoryLabel(c.id, c.label)}
                              {c.id === "unsupported"
                                ? " (lower is better)"
                                : ""}
                            </td>
                            <td>
                              {metric.numerator} / {metric.denominator}
                              <span className="cell-explanation">
                                {c.id === "unsupported"
                                  ? "Incorrect or unsupported claims / claims checked"
                                  : "Correct claims / claims checked"}
                              </span>
                            </td>
                            <td>
                              {formatPercent(
                                metric.numerator,
                                metric.denominator,
                              )}
                              <span className="cell-explanation">
                                {categoryExplanation(c.id, metric)}
                              </span>
                            </td>
                            <td>{metric.uncertain}</td>
                            <td>{metric.excluded}</td>
                          </tr>
                        );
                      }),
                    )}
                  </tbody>
                </table>
              </div>
            </details>
          </div>
          <div className="chart-panel">
            <ComparisonChart
              title={`${mark}Claims the source does not support`}
              description="Unsupported: the supplied source could not substantiate the claim. Contradicted: the source shows the claim is incorrect. Each claim is counted once here. Counts depend on report length; use the explanations below to see how many claims were checked."
              data={groups.map((g) => ({
                label: g.label,
                unsupported: g.factualClaims.unsupported,
                contradicted: g.factualClaims.contradicted,
                unsupportedExplanation: claimExplanation(
                  g.factualClaims,
                  "unsupported",
                ),
                contradictedExplanation: claimExplanation(
                  g.factualClaims,
                  "contradicted",
                ),
              }))}
              series={[
                { key: "unsupported", label: "Unsupported", color: "#a66b30" },
                {
                  key: "contradicted",
                  label: "Contradicted",
                  color: "#a3372c",
                },
              ]}
              stacked
            />
            <div className="result-summaries">
              {groups.map((g) => {
                const c = g.factualClaims;
                const d = c.supported + c.unsupported + c.contradicted;
                return (
                  <section className="result-reading" key={g.key}>
                    <h3>{g.label}</h3>
                    <p>
                      <strong>
                        Incorrect or unsupported claims:{" "}
                        {formatPercent(c.unsupported + c.contradicted, d)}
                      </strong>{" "}
                      — {claimExplanation(c, "combined")}
                    </p>
                    <p>
                      <strong>
                        Unsupported: {formatPercent(c.unsupported, d)}
                      </strong>{" "}
                      — {claimExplanation(c, "unsupported")}
                    </p>
                    <p>
                      <strong>
                        Contradicted: {formatPercent(c.contradicted, d)}
                      </strong>{" "}
                      — {claimExplanation(c, "contradicted")}
                    </p>
                    <p className="caption">
                      {unscored(c.uncertain, c.excluded)}
                    </p>
                  </section>
                );
              })}
            </div>
            <details className="reading-help">
              <summary>Show detailed claim counts and percentages</summary>
              <div
                className="table-scroll"
                role="region"
                tabIndex={0}
                aria-label="Claim breakdown data"
              >
                <table>
                  <caption>
                    {mark}Whole-report claim breakdown (each claim counted once)
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">Model / version</th>
                      <th scope="col">Supported</th>
                      <th scope="col">Unsupported</th>
                      <th scope="col">Contradicted</th>
                      <th scope="col">Total claims checked</th>
                      <th scope="col">Unsupported percentage</th>
                      <th scope="col">Contradicted percentage</th>
                      <th scope="col">Incorrect or unsupported percentage</th>
                      <th scope="col">Uncertain</th>
                      <th scope="col">Claims not included in scoring</th>
                    </tr>
                  </thead>
                  <tbody>
                    {groups.map((g) => {
                      const c = g.factualClaims;
                      const d = c.supported + c.unsupported + c.contradicted;
                      return (
                        <tr key={g.key}>
                          <th scope="row">{g.label}</th>
                          <td>{c.supported}</td>
                          <td>{c.unsupported}</td>
                          <td>{c.contradicted}</td>
                          <td>{d}</td>
                          <td>
                            {formatPercent(c.unsupported, d)}
                            <span className="cell-explanation">
                              {claimExplanation(c, "unsupported")}
                            </span>
                          </td>
                          <td>
                            {formatPercent(c.contradicted, d)}
                            <span className="cell-explanation">
                              {claimExplanation(c, "contradicted")}
                            </span>
                          </td>
                          <td>
                            {formatPercent(c.unsupported + c.contradicted, d)}
                            <span className="cell-explanation">
                              {claimExplanation(c, "combined")}
                            </span>
                          </td>
                          <td>{c.uncertain}</td>
                          <td>{c.excluded}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </details>
          </div>
          <div className="chart-panel">
            <ComparisonChart
              title={`${mark}Important facts captured`}
              description={`${completenessWhy} The chart shows important facts correctly included and those missed, counted per individual test. A higher percentage captured is better. This is separate from the five error categories.`}
              data={groups.map((g) => ({
                label: g.label,
                captured: g.completeness.captured,
                missed: g.completeness.expected - g.completeness.captured,
                capturedExplanation: completenessExplanation(
                  g.completeness.captured,
                  g.completeness.expected,
                ),
                missedExplanation: completenessExplanation(
                  g.completeness.captured,
                  g.completeness.expected,
                ),
              }))}
              series={[
                { key: "captured", label: "Captured", color: "#1d535e" },
                { key: "missed", label: "Missed", color: "#899ba2" },
              ]}
              stacked
            />
            <div className="result-summaries">
              {groups.map((g) => (
                <section className="result-reading" key={g.key}>
                  <h3>
                    {g.label}{" "}
                    <span>
                      {formatPercent(
                        g.completeness.captured,
                        g.completeness.expected,
                      )}
                    </span>
                  </h3>
                  <p>
                    {completenessExplanation(
                      g.completeness.captured,
                      g.completeness.expected,
                    )}
                  </p>
                  <p className="caption">
                    {unscored(
                      g.completeness.uncertain,
                      g.completeness.excluded,
                      "reference facts",
                    )}
                  </p>
                </section>
              ))}
            </div>
            <details className="reading-help">
              <summary>
                Show detailed important-fact counts and percentages
              </summary>
              <div
                className="table-scroll"
                role="region"
                tabIndex={0}
                aria-label="Completeness comparison data"
              >
                <table>
                  <caption>{mark}Captured versus expected key facts</caption>
                  <thead>
                    <tr>
                      <th scope="col">Model / version</th>
                      <th scope="col">Captured</th>
                      <th scope="col">Missed</th>
                      <th scope="col">
                        Important facts expected (eligible for scoring)
                      </th>
                      <th scope="col">Percentage captured and meaning</th>
                      <th scope="col">Uncertain reference facts</th>
                      <th scope="col">
                        Reference facts not included in scoring
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {groups.map((g) => (
                      <tr key={g.key}>
                        <th scope="row">{g.label}</th>
                        <td>{g.completeness.captured}</td>
                        <td>
                          {g.completeness.expected - g.completeness.captured}
                        </td>
                        <td>{g.completeness.expected}</td>
                        <td>
                          {formatPercent(
                            g.completeness.captured,
                            g.completeness.expected,
                          )}
                          <span className="cell-explanation">
                            {completenessExplanation(
                              g.completeness.captured,
                              g.completeness.expected,
                            )}
                          </span>
                        </td>
                        <td>{g.completeness.uncertain}</td>
                        <td>{g.completeness.excluded}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          </div>
          <div className="run-metadata">
            <h3>How much was tested, and under what conditions?</h3>
            <p className="caption">
              {mark}These results do not establish that one model is more
              reliable overall. Check whether the models received comparable
              source material and evaluation criteria. Small differences or
              small samples should not be treated as definitive.
            </p>
            <div
              className="table-scroll"
              role="region"
              tabIndex={0}
              aria-label="Evaluation metadata"
            >
              <table>
                <caption>{mark}Sample sizes by model</caption>
                <thead>
                  <tr>
                    <th scope="col">Model / version</th>
                    <th scope="col">Meetings</th>
                    <th scope="col">Individual tests</th>
                  </tr>
                </thead>
                <tbody>
                  {groups.map((g) => (
                    <tr key={g.key}>
                      <th scope="row">{g.label}</th>
                      <td>{g.meetings}</td>
                      <td>{g.runs}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <details className="reading-help">
              <summary>
                Show individual test dates, versions and evaluation conditions
              </summary>
              <div
                className="table-scroll"
                role="region"
                tabIndex={0}
                aria-label="Individual test details"
              >
                <table>
                  <caption>{mark}Individual test details</caption>
                  <thead>
                    <tr>
                      <th scope="col">Model / version</th>
                      <th scope="col">Meeting / date</th>
                      <th scope="col">Evaluation date</th>
                      <th scope="col">Release / evaluation criteria</th>
                      <th scope="col">Task / source material supplied</th>
                      <th scope="col">Individual test / review</th>
                    </tr>
                  </thead>
                  <tbody>
                    {runs.map((run) => (
                      <tr key={run.id}>
                        <th scope="row">{modelLabel(run)}</th>
                        <td>
                          {run.meeting}
                          <br />
                          {run.meetingDate}
                        </td>
                        <td>{run.evaluatedAt}</td>
                        <td>
                          {run.release}
                          <br />
                          {run.rubricVersion}
                        </td>
                        <td>
                          {run.task}
                          <br />
                          {run.inputCondition}
                        </td>
                        <td>
                          {run.id}
                          <br />
                          {run.kind} / {run.review}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          </div>
          <section
            className="explorer-errors"
            aria-labelledby="explorer-errors-title"
          >
            <h3 id="explorer-errors-title">
              {mark}Evidence-linked error analysis
            </h3>
            <p className="caption">
              {synthetic
                ? "Illustrative error subset, not an exhaustive listing of fixture counts. All excerpts below are invented, not official records."
                : "Reviewed errors for the selected runs and category. Follow the source and locator to check each assessment."}
            </p>
            {errors.map(({ run, error }, i) => (
              <article className="claim" key={`${run.id}-${error.id}`}>
                <div>
                  <span className="pill red">
                    {synthetic ? "Synthetic · " : ""}
                    {error.status}
                  </span>
                  <p className="caption">
                    {error.status === "unsupported"
                      ? outcomes.Unsupported
                      : outcomes.Contradicted}
                  </p>
                  <h4>{error.claim}</h4>
                  <p>
                    {modelLabel(run)} · {run.meeting} ·{" "}
                    {categoryLabel(error.category)}
                  </p>
                  <p>{error.explanation}</p>
                  <a href={`#explorer-source-${i}`}>
                    Inspect {synthetic ? "synthetic" : "source"} evidence
                  </a>
                </div>
                <div
                  className="evidence"
                  id={`explorer-source-${i}`}
                  tabIndex={-1}
                >
                  <p className="eyebrow">
                    {synthetic
                      ? "INVENTED FIXTURE EVIDENCE"
                      : "REVIEWED SOURCE EVIDENCE"}
                  </p>
                  <blockquote>{error.sourceText}</blockquote>
                  <p>{error.locator}</p>
                  {error.sourceUrl && !synthetic && (
                    <a href={error.sourceUrl} target="_blank" rel="noreferrer">
                      Open original source
                    </a>
                  )}
                </div>
              </article>
            ))}
            {!errors.length && (
              <p className="empty">
                No detailed error records for these filters. This alone does not
                establish that the reports are error-free.
              </p>
            )}
          </section>
        </Suspense>
      )}
    </>
  );
}
