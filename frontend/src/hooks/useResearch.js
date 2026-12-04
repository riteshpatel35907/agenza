"use client";

import { useCallback, useEffect, useRef, useState } from "react";

// Where the FastAPI backend lives. Override in frontend/.env.local if it differs.
const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

/**
 * Owns everything about one research run: opens the event stream, collects
 * progress steps, and ends up with either a report or an error.
 *
 * status: "idle" | "running" | "done" | "error" | "stopped"
 */
export function useResearch() {
  const [status, setStatus] = useState("idle");
  const [steps, setSteps] = useState([]);
  const [report, setReport] = useState("");
  const [error, setError] = useState("");
  const [elapsed, setElapsed] = useState(0);
  const [question, setQuestion] = useState("");
  const sourceRef = useRef(null);

  const close = useCallback(() => {
    sourceRef.current?.close();
    sourceRef.current = null;
  }, []);

  // Never leave a stream open after the page goes away.
  useEffect(() => close, [close]);

  // Elapsed-seconds counter, only ticking while a run is in progress.
  useEffect(() => {
    if (status !== "running") return;
    const startedAt = Date.now();
    const id = setInterval(() => setElapsed(Math.floor((Date.now() - startedAt) / 1000)), 1000);
    return () => clearInterval(id);
  }, [status]);

  const start = useCallback(
    (q) => {
      if (sourceRef.current) return; // a run is already going
      setQuestion(q);
      setSteps([]);
      setReport("");
      setError("");
      setElapsed(0);
      setStatus("running");

      const es = new EventSource(`${API_URL}/api/research?question=${encodeURIComponent(q)}`);
      sourceRef.current = es;
      // Ignore anything from a stream that is no longer the current one.
      const isCurrent = () => sourceRef.current === es;

      es.onmessage = (event) => {
        if (!isCurrent()) return;
        let msg;
        try {
          msg = JSON.parse(event.data);
        } catch {
          return; // ignore malformed events instead of breaking the run
        }

        if (msg.type === "step") {
          setSteps((prev) => [...prev, { node: msg.node, detail: msg.detail, data: msg.data, t: msg.t }]);
        } else if (msg.type === "report") {
          setReport(msg.text);
          setStatus("done");
          close();
        } else if (msg.type === "error") {
          setError(msg.message);
          setStatus("error");
          close();
        }
      };

      // EventSource silently reconnects after a drop, which would restart the
      // whole research job. We stop it and tell the user instead.
      es.onerror = () => {
        if (!isCurrent()) return;
        setError(
          `Lost connection to the backend at ${API_URL}. It may be down, still waking up, or blocking this site (check CORS / FRONTEND_ORIGINS).`
        );
        setStatus("error");
        close();
      };
    },
    [close]
  );

  const stop = useCallback(() => {
    close();
    setStatus("stopped");
  }, [close]);

  return { status, steps, report, error, elapsed, question, start, stop };
}