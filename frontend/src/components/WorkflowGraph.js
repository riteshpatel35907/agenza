import { STAGES } from "@/lib/workflow";

const STATE_LABEL = { pending: "Waiting", active: "Working", done: "Done", halted: "Stopped" };

function meta(id, wf) {
  const { totals, writes, reviews } = wf;
  if (id === "planner") return totals.subQuestions ? `${totals.subQuestions} sub-questions` : null;
  if (id === "researcher") return totals.subQuestions ? `${totals.researched}/${totals.subQuestions} researched` : null;
  if (id === "writer") return writes.length ? `Draft ${writes.length}` : null;
  if (id === "critic") {
    const last = reviews[reviews.length - 1];
    if (!last) return null;
    return last.data?.verdict === "revise" ? "Changes requested" : "Approved";
  }
  return null;
}

export default function WorkflowGraph({ workflow }) {
  const { stage, totals, revisions } = workflow;
  const progress = totals.subQuestions ? (totals.researched / totals.subQuestions) * 100 : 0;

  return (
    <div className="graph-wrap">
      <ol className="graph" aria-label="Agent workflow">
        {STAGES.map((s, i) => (
          <li key={s.id} className="graph-item">
            {i > 0 && <span className={`link ${stage[STAGES[i - 1].id] === "done" ? "on" : ""}`} aria-hidden="true" />}
            <div className={`node ${stage[s.id]}`}>
              <span className="node-icon" aria-hidden="true">{s.icon}</span>
              <div className="node-body">
                <div className="node-title">{s.title}</div>
                <div className="node-state">{meta(s.id, workflow) || STATE_LABEL[stage[s.id]]}</div>
                {s.id === "researcher" && totals.subQuestions > 0 && (
                  <div className="mini-bar" aria-hidden="true">
                    <span style={{ width: `${progress}%` }} />
                  </div>
                )}
              </div>
            </div>
          </li>
        ))}
      </ol>
      {revisions > 0 && (
        <div className="loop-note">
          <span aria-hidden="true">↺</span> The Critic sent the draft back to the Writer ({revisions}{" "}
          {revisions === 1 ? "revision" : "revisions"})
        </div>
      )}
    </div>
  );
}