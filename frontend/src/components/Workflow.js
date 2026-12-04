// Turns the raw stream of "step" events into a picture of the multi-agent run.
// Pure functions only: no React in here, so it is easy to reason about.

export const MAX_REVISIONS = 1; // keep in sync with MAX_REVISIONS in agent.py

export const STAGES = [
  { id: "planner", icon: "🧭", title: "Planner", role: "Breaks the question into sub-questions" },
  { id: "researcher", icon: "🔎", title: "Researcher", role: "Searches and reads the web, one sub-question at a time" },
  { id: "writer", icon: "✍️", title: "Writer", role: "Turns the findings into a cited report" },
  { id: "critic", icon: "🧐", title: "Critic", role: "Checks the draft against the findings" },
];

export function domainOf(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

// Same numbering the backend uses for the report: each distinct URL gets
// [1], [2], ... in order of first appearance across all findings.
export function numberSources(findings) {
  const urls = [];
  const perFinding = findings.map((f) =>
    (f.sources || []).map((u) => {
      if (!urls.includes(u)) urls.push(u);
      return urls.indexOf(u) + 1;
    })
  );
  return { urls, perFinding };
}

/**
 * steps:  [{ node, detail, data, t }]   (t = seconds since the run started)
 * status: "idle" | "running" | "done" | "error" | "stopped"
 */
export function deriveWorkflow(steps, status) {
  // How long each step took = gap since the previous step finished.
  const timed = steps.map((s, i) => ({
    ...s,
    took: typeof s.t === "number" ? Math.max(0, s.t - (i > 0 && typeof steps[i - 1].t === "number" ? steps[i - 1].t : 0)) : null,
  }));
  const of = (node) => timed.filter((s) => s.node === node);

  const planStep = of("planner")[0];
  const subQuestions = planStep?.data?.sub_questions ?? [];
  const researchSteps = of("researcher");
  const writeSteps = of("writer");
  const reviewSteps = of("critic");

  const lastReview = reviewSteps[reviewSteps.length - 1];
  // The last review only ends the run if it reviewed the newest draft, and it either
  // approved it or there are no revisions left (mirrors route_after_critic in agent.py).
  const reviewIsFinal =
    !!lastReview &&
    reviewSteps.length >= writeSteps.length &&
    (lastReview.data?.verdict !== "revise" || writeSteps.length > MAX_REVISIONS);
  const researchDone = subQuestions.length > 0 && researchSteps.length >= subQuestions.length;
  const finished = status === "done";

  // Which stage is the run in right now (or was in when it stopped)?
  let current = null;
  if (!finished) {
    if (!planStep) current = "planner";
    else if (!researchDone) current = "researcher";
    else if (reviewIsFinal) current = null; // only the final report is left
    else if (writeSteps.length > reviewSteps.length) current = "critic";
    else current = "writer";
  }

  const done = {
    planner: finished || !!planStep,
    researcher: finished || researchDone,
    writer: finished || (writeSteps.length > 0 && current !== "writer"),
    critic: finished || (reviewSteps.length > 0 && reviewIsFinal),
  };

  const stage = {};
  for (const { id } of STAGES) {
    if (current === id && status === "running") stage[id] = "active";
    else if (current === id && (status === "error" || status === "stopped")) stage[id] = "halted";
    else if (done[id]) stage[id] = "done";
    else stage[id] = "pending";
  }

  // One row per sub-question, in plan order.
  const research = subQuestions.map((question, i) => {
    const step = researchSteps[i];
    let state = "queued";
    if (step) state = "done";
    else if (i === researchSteps.length && current === "researcher") state = status === "running" ? "active" : "halted";
    return { index: i, question, state, took: step?.took ?? null, data: step?.data ?? null };
  });

  const findings = researchSteps.map((s) => s.data || { sources: [] });
  const { urls, perFinding } = numberSources(findings);
  const toolCalls = findings.flatMap((f) => f.tools || []);

  // For each source, which sub-questions relied on it.
  const sources = urls.map((url, i) => ({
    n: i + 1,
    url,
    domain: domainOf(url),
    usedBy: perFinding.reduce((acc, nums, qi) => (nums.includes(i + 1) ? [...acc, qi + 1] : acc), []),
  }));

  return {
    stage,
    current,
    subQuestions,
    research,
    writes: writeSteps,
    reviews: reviewSteps,
    revisions: Math.max(0, writeSteps.length - 1),
    sources,
    urls,
    totals: {
      subQuestions: subQuestions.length,
      researched: researchSteps.length,
      searches: toolCalls.filter((t) => t.name === "web_search").length,
      pagesRead: toolCalls.filter((t) => t.name === "read_webpage").length,
      sources: urls.length,
    },
  };
}