export default function SourcesPanel({ sources }) {
  if (!sources.length) return null;
  return (
    <section className="sources-panel">
      <h3>
        Citations <span className="count">{sources.length}</span>
      </h3>
      <ol>
        {sources.map((s) => (
          <li key={s.url}>
            <span className="src-n">[{s.n}]</span>
            <div className="src-main">
              <a href={s.url} target="_blank" rel="noopener noreferrer">
                {s.domain}
              </a>
              <span className="src-url">{s.url}</span>
            </div>
            <div className="src-used" title="Sub-questions that used this source">
              {s.usedBy.map((q) => (
                <span key={q} className="qnum small">Q{q}</span>
              ))}
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}