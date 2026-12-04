export default function RunSummary({ totals, revisions, elapsed, status }) {
  const items = [
    { label: status === "running" ? "Elapsed" : "Time", value: `${elapsed}s` },
    { label: "Sub-questions", value: totals.subQuestions ? `${totals.researched}/${totals.subQuestions}` : "–" },
    { label: "Searches", value: totals.searches },
    { label: "Pages read", value: totals.pagesRead },
    { label: "Sources", value: totals.sources },
    { label: "Revisions", value: revisions },
  ];
  return (
    <dl className="summary">
      {items.map((it) => (
        <div key={it.label}>
          <dt>{it.label}</dt>
          <dd>{it.value}</dd>
        </div>
      ))}
    </dl>
  );
}