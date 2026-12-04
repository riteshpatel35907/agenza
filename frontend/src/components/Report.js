"use client";

import { useEffect, useRef, useState } from "react";
import Markdown from "./Markdown";

function slugify(text) {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 50) || "report";
}

export default function Report({ markdown, question, citations }) {
  const ref = useRef(null);
  const [copyLabel, setCopyLabel] = useState("Copy Markdown");

  // Bring the finished report into view.
  useEffect(() => {
    ref.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, []);

  async function copy() {
    try {
      await navigator.clipboard.writeText(markdown);
      setCopyLabel("Copied!");
    } catch {
      setCopyLabel("Copy failed");
    }
    setTimeout(() => setCopyLabel("Copy Markdown"), 1500);
  }

  function download() {
    const url = URL.createObjectURL(new Blob([markdown], { type: "text/markdown" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `${slugify(question)}.md`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <section className="result" ref={ref}>
      <div className="toolbar">
        <span className="toolbar-title">📄 Final report</span>
        <span className="toolbar-spacer" />
        <button type="button" onClick={copy}>
          {copyLabel}
        </button>
        <button type="button" onClick={download}>
          Download .md
        </button>
      </div>
      <article className="report">
        <Markdown text={markdown} citations={citations} />
      </article>
    </section>
  );
}