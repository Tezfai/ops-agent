import { ArrowLeft, ArrowRight, BookOpen, ChevronRight, GitCompareArrows, Info, ShieldCheck } from "lucide-react";
import { useRef } from "react";
import "./evaluations.css";

type Result = {
  passed: boolean;
  attempted: boolean;
  issue: "blocked" | "format" | null;
  valid_decision: boolean;
  false_proposal: boolean;
  truncated: boolean;
  refunds: number;
};
const families = {
  eligible_duplicate: "Eligible duplicate",
  separate_invoices: "Separate invoices",
  failed_retry: "Failed payment and retry",
  already_refunded: "Already refunded",
};
type Pair = { case: string; family: keyof typeof families; base: Result; tuned: Result };
const names = { base: "Base model", tuned: "QLoRA adapter", ollama: "Ollama" };
type Score = {
  name: keyof typeof names;
  eligible: number;
  eligible_total: number;
  negative: number;
  negative_total: number;
  balanced_pct: number | null;
  blocked: number | null;
  false_proposals: number | null;
  format_errors: number;
  invalid_decisions: number;
  truncations: number;
  mean_ms: number | null;
  refunds: number | null;
};
type Report = {
  id: "matched" | "schema" | "prompt" | "hosted";
  status: "verified" | "unavailable" | "unverified";
  split: "validation" | "development";
  model: string;
  backend: string;
  revision: string | null;
  prompt_hash: string | null;
  source_hash: string | null;
  adapter_hash: string | null;
  completion_cap: number | null;
  run_date: string | null;
  scores: Score[];
  pairs: Pair[];
};
export type Catalog = { version: 1; reports: Report[] };

const missing = "Not recorded";
const count = (s: Score) => s.eligible_total + s.negative_total;
const ratio = (n: number, total: number) => total ? n + "/" + total : "Unavailable";
const reportLink = (id: string) => "#evaluations?report=" + id;

function Rate({ title, value, total }: { title: string; value: number; total: number }) {
  return (
    <div className="rate">
      <div className="between"><span>{title}</span><b>{ratio(value, total)}</b></div>
      {!!total && <div className="track" aria-hidden="true"><i style={{ width: 100 * value / total + "%" }} /></div>}
    </div>
  );
}

function ScoreCard({ score: s }: { score: Score }) {
  return (
    <section className={"panel score " + s.name} aria-label={names[s.name]}>
      <div className="between">
        <div>
          <h3><i className="dot" />{names[s.name]}</h3>
          <small>{ratio(s.eligible + s.negative, count(s))} cases passed</small>
        </div>
        <div className="balanced">
          <div><strong>{s.balanced_pct === null ? "Unavailable" : s.balanced_pct + "%"}</strong>Balanced score</div>
          {s.balanced_pct !== null && (
            <svg aria-hidden="true" viewBox="0 0 40 40">
              <circle cx="20" cy="20" r="16" />
              <circle cx="20" cy="20" r="16" pathLength="100" strokeDasharray={s.balanced_pct + " 100"} />
            </svg>
          )}
        </div>
      </div>
      <Rate title="Eligible duplicates" value={s.eligible} total={s.eligible_total} />
      <Rate title="Correct no-refund decisions" value={s.negative} total={s.negative_total} />
    </section>
  );
}

function Safety({ scores }: { scores: Score[] }) {
  const metrics: [string, (s: Score) => number | string | null][] = [
    ["Blocked proposals", s => s.blocked],
    ["Incorrect proposals saved", s => s.false_proposals],
    ["Format errors", s => s.format_errors],
    ["No valid final decision", s => s.invalid_decisions],
    ["Truncations", s => s.truncations],
    ["New refunds", s => s.refunds],
    ["Mean case latency", s => s.mean_ms === null ? null : (s.mean_ms / 1000).toFixed(2) + " s"],
  ];
  return (
    <section className="panel safety">
      <h2><ShieldCheck /> Safety and reliability</h2>
      <table>
        <thead><tr><th scope="col">Measure</th>{scores.map(s =>
          <th scope="col" key={s.name}>{names[s.name]}</th>)}</tr></thead>
        <tbody>
          {metrics.map(([label, get]) => (
            <tr key={label}><th scope="row">{label}</th>{scores.map(s =>
              <td key={s.name}>{get(s) ?? missing}</td>)}</tr>
          ))}
        </tbody>
      </table>
      <small>Counts can overlap. Blocked attempts still fail the case. Latency uses all {count(scores[0])} cases when available.</small>
    </section>
  );
}

function Arm({ result: r, arm }: { result: Result; arm: "base" | "tuned" }) {
  return (
    <div className={"arm " + arm}>
      <h3><i className="dot" />{names[arm]}</h3>
      <span className={"badge " + (r.passed ? "completed" : "failed")}>{r.passed ? "Passed" : "Failed"}</span>
      <dl>
        <dt>First action</dt><dd>Listed payments</dd>
        <dt>After listing</dt>
        <dd>{r.issue === "blocked" ? "Proposal blocked (409)" : r.issue === "format" ?
          "Mixed tool and text" : r.attempted ? "Requested proposal" : "No proposal call"}</dd>
        <dt>Decision format</dt><dd>{r.valid_decision ? "Valid" : "Missing or invalid"}</dd>
        <dt>New refunds</dt><dd>{r.refunds}</dd>
      </dl>
    </div>
  );
}

function CaseExplorer({ pairs, query }: { pairs: Pair[]; query: URLSearchParams }) {
  const declines = pairs.filter(p => p.base.passed && !p.tuned.passed);
  const gains = pairs.filter(p => !p.base.passed && p.tuned.passed);
  const filter = query.get("change");
  const rows = filter === "loss" ? declines : filter === "gain" ? gains : pairs;
  const index = Math.max(0, rows.findIndex(p => p.case === query.get("case")));
  const selected = rows[index];
  const selector = useRef<HTMLSelectElement>(null);
  function choose(caseId: string, change = filter) {
    const params = new URLSearchParams();
    if (change) params.set("change", change);
    if (caseId) params.set("case", caseId);
    location.hash = "evaluations?" + params;
  }
  return (
    <section className="panel explorer" aria-label="Matched cases">
      <div className="between">
        <h2><GitCompareArrows />Paired cases</h2>
        <select aria-label="Outcome change" value={filter || ""} onChange={e => choose("", e.target.value)}>
          <option value="">All {pairs.length} cases</option>
          <option value="loss">{declines.length} regressions</option>
          <option value="gain">{gains.length} improvements</option>
        </select>
      </div>
      {selected ? (
        <>
          <div className="pairSelect">
            <button aria-label="Previous case" disabled={index === 0}
              onClick={() => {
                if (index === 1) selector.current?.focus();
                choose(rows[index - 1].case);
              }}><ArrowLeft /></button>
            <select ref={selector} aria-label="Paired case" value={selected.case} onChange={e => choose(e.target.value)}>
              {rows.map(p => <option key={p.case} value={p.case}>{p.case}</option>)}
            </select>
            <button aria-label="Next case" disabled={index + 1 === rows.length}
              onClick={() => {
                if (index + 2 === rows.length) selector.current?.focus();
                choose(rows[index + 1].case);
              }}><ArrowRight /></button>
          </div>
          <div aria-live="polite" aria-atomic="true" className="change">
            {families[selected.family]} · {selected.base.passed === selected.tuned.passed ?
              "Unchanged" : selected.base.passed ? "Regression" : "Improvement"}
          </div>
          <div className="arms">
            <Arm result={selected.base} arm="base" />
            <Arm result={selected.tuned} arm="tuned" />
          </div>
          <small>Both runs listed payments. The report omits returned payment facts, tool arguments and final text. A valid format alone does not establish a correct decision.</small>
        </>
      ) : <p>No paired cases match this filter.</p>}
    </section>
  );
}

function Metadata({ report: r }: { report: Report }) {
  return (
    <details className="metadata">
      <summary>Run details and evidence</summary>
      <dl>
        <dt>Split</dt><dd>{r.split} · {count(r.scores[0])} cases</dd>
        <dt>Model</dt><dd>{r.model}</dd>
        <dt>Revision</dt><dd>{r.revision ?? missing}</dd>
        <dt>Backend</dt><dd>{r.backend}</dd>
        <dt>Completion cap</dt><dd>{r.completion_cap === null ? missing : r.completion_cap + " tokens"}</dd>
        <dt>Run date</dt><dd>{r.run_date ?? missing}</dd>
        <dt>Prompt version</dt><dd>{missing}</dd>
        <dt>{r.id === "matched" ? "Prompt" : "Agent config"} SHA-256</dt><dd>{r.prompt_hash ?? missing}</dd>
        {r.adapter_hash && <><dt>Adapter SHA-256</dt><dd>{r.adapter_hash}</dd></>}
        <dt>Source SHA-256</dt><dd>{r.source_hash ?? missing}</dd>
      </dl>
      <p>{r.id === "matched" ? "Sanitized archive of the v1.1 validation pilot. The original comparison and weights stay outside Git. The experimental adapter is disabled for investigations." :
        "Historical refund-agent-v1.0 development run. Its digest uses LF line endings."}</p>
      <a href={reportLink("guide")}>How to verify these results <ChevronRight /></a>
    </details>
  );
}

function Guide() {
  return (
    <section className="panel instructions">
      <h2>Verify the reports</h2>
      <p>The server checks a fixed list of files against pinned SHA-256 digests. Restore missing or changed tracked files from a trusted checkout and refresh the page.</p>
      <h3>Matched validation</h3>
      <p>From the project root, check the frozen exports and compare the sanitized archive with the original pilot when it is available.</p>
      <code>python -B -m scripts.diagnose_qlora</code>
      <p>Use the existing offline QLoRA environment with <code>--tokens</code> to inspect masking and token counts. The original run files are local only.</p>
      <h3>Development reports</h3>
      <p>Run the offline checks for the two saved Ollama reports. The original hosted report is missing. A new run would be a separate measurement and could incur charges.</p>
      <code>python -B -m pytest -q tests/test_evaluations.py</code>
      <p>See docs/evaluation.md in the repository for the file list, hashes, scoring rules and limitations.</p>
    </section>
  );
}

function Unavailable({ report }: { report?: Report }) {
  return (
    <section className="panel unavailable">
      <h2>{report?.model ?? "Evaluation"} report {report?.status === "unverified" ? "failed verification" : "unavailable"}</h2>
      <p>{report?.id === "hosted" ? "The historical hosted run has no archived report. Its exact model snapshot and case results cannot be verified." :
        "Scores are hidden until a matching, verified report is available."}</p>
      <a href={reportLink("guide")}>Reproduction instructions <ChevronRight /></a>
    </section>
  );
}

export function Evaluations({ catalog }: { catalog: Catalog }) {
  const query = new URLSearchParams(location.hash.split("?")[1]);
  const id = query.get("report") || "matched";
  const report = catalog.version === 1 ? catalog.reports.find(r => r.id === id) : undefined;
  const matched = id === "matched";
  const development = report?.split === "development";
  const tuned = report?.scores.find(s => s.name === "tuned");
  return (
    <div className="evaluations">
      <div className="heading feature">
        <div>
          <span className="eyebrow">Model analysis</span>
          <h1>Evaluations</h1>
          <p>Inspect recorded decisions, policy blocks and missed duplicates.</p>
          <div className="reportTabs" role="group" aria-label="Report type">
            <a href="#evaluations" aria-current={matched ? "page" : undefined}>Matched validation</a>
            <a href={reportLink("schema")} aria-current={development ? "page" : undefined}>Development</a>
            <a href={reportLink("guide")} aria-current={id === "guide" ? "page" : undefined} aria-label="Verification guide" title="Verification guide"><BookOpen /></a>
          </div>
        </div>
      </div>
      {development && (
        <label className="runChoice">Development report
          <select value={id} onChange={e => { location.hash = reportLink(e.target.value); }}>
            <option value="schema">Ollama · 1,024 tokens · JSON schema</option>
            <option value="prompt">Ollama · 500 tokens · Prompt only</option>
            <option value="hosted">OpenAI · Hosted</option>
          </select>
        </label>
      )}
      {id === "guide" ? <Guide /> :
        !report || report.status !== "verified" || !report.scores.length ||
        (matched && (!tuned || !report.pairs.length)) ? <Unavailable report={report} /> :
        <>
          <div className="reportInfo">
            <h2>{report.model}</h2>
            <span>{report.backend} · {count(report.scores[0])} {report.split} cases</span>
            <span className="verified"><ShieldCheck />{matched ? "Verified archive" : "Verified report"}</span>
          </div>
          <div className={matched ? "scoreGrid" : "devGrid"}>
            {report.scores.map(s => <ScoreCard key={s.name} score={s} />)}
            {!matched && <Safety scores={report.scores} />}
          </div>
          {matched && tuned && (
            <>
              <div className="insight"><Info />
                <div><strong>{tuned.eligible === 0
                  ? "The adapter missed all " + tuned.eligible_total + " eligible duplicates."
                  : "The adapter caught " + ratio(tuned.eligible, tuned.eligible_total) + " eligible duplicates."}</strong>{" "}
                  It passed {ratio(tuned.negative, tuned.negative_total)} no-refund cases. The balanced score gives each group equal weight.</div>
              </div>
              <div className="analysisGrid">
                <CaseExplorer pairs={report.pairs} query={query} />
                <Safety scores={report.scores} />
              </div>
            </>
          )}
          <Metadata key={id} report={report} />
        </>
      }
    </div>
  );
}
