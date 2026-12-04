"use client";

import { useMemo } from "react";
import Report from "@/components/Report";
import RunSummary from "@/components/RunSummary";
import SearchForm from "@/components/SearchForm";
import SourcesPanel from "@/components/SourcesPanel";
import Stages from "@/components/Stages";
import WorkflowGraph from "@/components/WorkflowGraph";
import { useResearch } from "@/hooks/useResearch";
import { deriveWorkflow } from "@/lib/workflow";

const PILL = {
  running: { text: "Running", cls: "running" },
  done: { text: "Completed", cls: "done" },
  error: { text: "Failed", cls: "error" },
  stopped: { text: "Stopped", cls: "stopped" },
};

export default function Home() {
  const { status, steps, report, error, elapsed, question, start, stop } = useResearch();
  const workflow = useMemo(() => deriveWorkflow(steps, status), [steps, status]);
  const pill = PILL[status];

  return (
    <main className="container">
      <header className="hero">
        <h1>
          <span className="logo" aria-hidden="true">◈</span> Research Agent
        </h1>
        <p className="sub">
          Ask a broad question. A team of agents plans it, researches the web, writes a cited report, and reviews its own work.
        </p>
      </header>

      <SearchForm running={status === "running"} onSubmit={start} onStop={stop} />

      {status !== "idle" && (
        <section className="run" aria-label="Research run">
          <div className="run-head">
            <div className="run-question">
              <span className="run-label">Question</span>
              <span>{question}</span>
            </div>
            <span className={`pill ${pill.cls}`}>
              {status === "running" && <span className="spinner small" />}
              {pill.text}
            </span>
          </div>

          <RunSummary totals={workflow.totals} revisions={workflow.revisions} elapsed={elapsed} status={status} />
          <WorkflowGraph workflow={workflow} />

          {error && (
            <div className="error" role="alert">
              {error}
            </div>
          )}

          <Stages workflow={workflow} />
          <SourcesPanel sources={workflow.sources} />
        </section>
      )}

      {report && <Report markdown={report} question={question} citations={workflow.urls} />}
    </main>
  );
}