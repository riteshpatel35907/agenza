import Markdown from "./Markdown";
import { STAGES, domainOf } from "@/lib/workflow";

const ICON = Object.fromEntries(STAGES.map((s) => [s.id, s.icon]));

function took(seconds) {
  return typeof seconds === "number" ? <span className="took">{seconds.toFixed(1)}s</span> : null;
}

function StateMark({ state }) {
  if (state === "active") return <span className="spinner" aria-label="In progress" />;
  if (state === "done") return <span className="tick" aria-label="Done">✓</span>;
  if (state === "halted") return <span className="halt" aria-label="Stopped">■</span>;
  return <span className="dot" aria-label="Waiting" />;
}

function Stage({ id, title, subtitle, state, children }) {
  return (
    <section className={`stage ${state}`}>
      <div className="stage-rail" aria-hidden="true">
        <span className="stage-icon">{ICON[id]}</span>
      </div>
      <div className="stage-card">
        <header className="stage-head">
          <div>
            <h3>{title}</h3>
            <p>{subtitle}</p>
          </div>
          <StateMark state={state} />
        </header>
        {children}
      </div>
    </section>
  );
}

function Placeholder({ state, working, waiting }) {
  if (state === "active") return <p className="ph shimmer">{working}</p>;
  if (state === "halted") return <p className="ph">Stopped before this finished.</p>;
  return <p className="ph">{waiting}</p>;
}

/* ---------- 1. Planning ---------- */
function PlanBody({ wf, state }) {
  if (!wf.subQuestions.length) return <Placeholder state={state} working="Splitting the question into sub-questions…" waiting="Waiting to start." />;
  return (
    <ol className="plan-list">
      {wf.subQuestions.map((q, i) => (
        <li key={i}>
          <span className="qnum">Q{i + 1}</span>
          <span>{q}</span>
        </li>
      ))}
    </ol>
  );
}

/* ---------- 2. Research (one row per sub-question) ---------- */
function ToolChip({ tool }) {
  const isSearch = tool.name === "web_search";
  const label = isSearch ? tool.arg : domainOf(tool.arg);
  return (
    <span className={`tool ${tool.ok ? "" : "fail"}`} title={tool.arg}>
      <span aria-hidden="true">{isSearch ? "🔎" : "📄"}</span>
      <span className="tool-kind">{isSearch ? "searched" : "read"}</span>
      <span className="tool-arg">{label}</span>
      {!tool.ok && <span className="tool-x">failed</span>}
    </span>
  );
}

function ResearchRow({ item, sourceNumbers }) {
  const { data } = item;
  return (
    <li className={`rrow ${item.state}`}>
      <div className="rrow-head">
        <span className="qnum">Q{item.index + 1}</span>
        <span className="rq">{item.question}</span>
        {took(item.took)}
        <StateMark state={item.state === "queued" ? "pending" : item.state} />
      </div>

      {item.state === "active" && <p className="ph shimmer">Searching and reading sources…</p>}

      {data && (
        <>
          {data.tools?.length > 0 && (
            <div className="tools" aria-label="Actions taken">
              {data.tools.map((t, i) => (
                <ToolChip key={i} tool={t} />
              ))}
            </div>
          )}
          {data.sources?.length > 0 ? (
            <div className="cites" aria-label="Sources cited">
              {data.sources.map((u) => (
                <a key={u} className="cite" href={u} target="_blank" rel="noopener noreferrer" title={u}>
                  <b>[{sourceNumbers[u]}]</b> {domainOf(u)}
                </a>
              ))}
            </div>
          ) : (
            <p className="ph">No verifiable sources found for this one.</p>
          )}
          {data.summary && (
            <details className="finding">
              <summary>Findings</summary>
              <div className="finding-text">
                <Markdown text={data.summary} />
              </div>
            </details>
          )}
        </>
      )}
    </li>
  );
}

function ResearchBody({ wf, state }) {
  if (!wf.research.length) return <Placeholder state={state} working="Waiting for the plan…" waiting="Starts once the plan is ready." />;
  const sourceNumbers = Object.fromEntries(wf.sources.map((s) => [s.url, s.n]));
  return (
    <ul className="research-list">
      {wf.research.map((item) => (
        <ResearchRow key={item.index} item={item} sourceNumbers={sourceNumbers} />
      ))}
    </ul>
  );
}

/* ---------- 3. Writing ---------- */
function WriteBody({ wf, state }) {
  if (!wf.writes.length) return <Placeholder state={state} working="Drafting the report with citations…" waiting="Starts after all sub-questions are researched." />;
  return (
    <>
      <ul className="draft-list">
        {wf.writes.map((w, i) => (
          <li key={i}>
            <span className="badge-pill">{i === 0 ? "Draft 1" : `Revision ${i}`}</span>
            <span>{w.data?.words ? `${w.data.words.toLocaleString()} words` : "Written"}</span>
            {took(w.took)}
          </li>
        ))}
      </ul>
      {state === "active" && <p className="ph shimmer">{wf.writes.length ? "Rewriting with the critic's feedback…" : ""}</p>}
    </>
  );
}

/* ---------- 4. Review ---------- */
function ReviewBody({ wf, state }) {
  if (!wf.reviews.length) return <Placeholder state={state} working="Checking every claim against the research notes…" waiting="Starts after the first draft." />;
  return (
    <ul className="review-list">
      {wf.reviews.map((r, i) => {
        const revise = r.data?.verdict === "revise";
        return (
          <li key={i} className={revise ? "revise" : "approve"}>
            <div className="review-head">
              <span className={`verdict ${revise ? "revise" : "approve"}`}>{revise ? "Changes requested" : "Approved"}</span>
              <span className="review-of">Review of {i === 0 ? "draft 1" : `revision ${i}`}</span>
              {took(r.took)}
            </div>
            {revise && r.data?.feedback && <blockquote>{r.data.feedback}</blockquote>}
            {revise && <p className="loop-hint">↺ Sent back to the Writer</p>}
          </li>
        );
      })}
      {state === "pending" && wf.revisions > 0 && <li className="ph">Waiting for the revised draft…</li>}
    </ul>
  );
}

export default function Stages({ workflow }) {
  const { stage } = workflow;
  return (
    <div className="stages">
      <Stage id="planner" title="1 · Planning" subtitle="Which sub-questions will answer this?" state={stage.planner}>
        <PlanBody wf={workflow} state={stage.planner} />
      </Stage>
      <Stage id="researcher" title="2 · Research" subtitle="Web searches, pages read, and the sources each answer relies on" state={stage.researcher}>
        <ResearchBody wf={workflow} state={stage.researcher} />
      </Stage>
      <Stage id="writer" title="3 · Writing" subtitle="Findings combined into one report, with numbered citations" state={stage.writer}>
        <WriteBody wf={workflow} state={stage.writer} />
      </Stage>
      <Stage id="critic" title="4 · Review" subtitle="A second agent fact-checks the draft and can send it back" state={stage.critic}>
        <ReviewBody wf={workflow} state={stage.critic} />
      </Stage>
    </div>
  );
}