import { useState } from "react";
import { Loader2, Play, Sparkles } from "lucide-react";
import { Card, useApp } from "../lib";

const STAGE_WORDS: Record<string, string> = {
  ingest: "loading the data", split: "dividing the data", analysis: "the customer and factor analysis",
  models: "model training", evaluation: "the held-back test", explain: "scoring every customer",
  monitoring: "monitoring and stress tests", robustness: "the fairness and robustness checks",
};

/** Shown instead of a page's content until the stages it needs have run. Returns null when ready. */
export default function NeedsRun({ stages, what }: { stages: string[]; what: string }) {
  const { ds, job, startRun } = useApp();
  const [err, setErr] = useState<string | null>(null);
  if (!ds) return null;
  const missing = stages.filter((s) => !ds.stages?.[s]?.ready);
  if (!missing.length) return null;
  const running = job && job.dataset === ds.key && job.state === "running";
  const pct = running ? Math.round((job.current / job.steps.length) * 100) : 0;
  return (
    <Card>
      <div className="empty" style={{ padding: "44px 24px" }}>
        <div className="ic">{running ? <Loader2 className="spin" size={24} /> : <Sparkles size={24} />}</div>
        <h3>{running ? `Preparing ${what}…` : `${what[0].toUpperCase()}${what.slice(1)} will appear here`}</h3>
        {running ? (
          <div style={{ maxWidth: 460, margin: "12px auto 0", textAlign: "left" }}>
            <div className="progress"><span style={{ width: `${Math.max(pct, 4)}%` }} /></div>
            <div className="steps">
              {job.labels.map((l, i) => (
                <div key={l} className={`s ${i < job.current ? "done" : i === job.current ? "now" : ""}`}>
                  {i < job.current ? "✓" : i === job.current ? <Loader2 size={13} className="spin" /> : "○"} {l}
                </div>
              ))}
            </div>
          </div>
        ) : (
          <>
            <p>This needs {missing.map((m) => STAGE_WORDS[m] || m).join(", ")}, which {missing.length > 1 ? "have" : "has"} not
              run yet for <b>{ds.name}</b>. One click runs every remaining step in order; it takes about a minute.</p>
            <button className="btn primary" style={{ marginTop: 10 }}
              onClick={() => startRun().catch((e) => setErr(e.message))}><Play size={14} />Run all analyses</button>
            {err && <p className="small" style={{ color: "var(--bad)" }}>{err}</p>}
          </>
        )}
      </div>
    </Card>
  );
}
