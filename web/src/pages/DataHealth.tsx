import { AlertTriangle, CheckCircle2, Info, XCircle } from "lucide-react";
import NeedsRun from "../components/NeedsRun";
import { Badge, Card, Kpi, Loading, num, PageHead, pct, useApp, useResult } from "../lib";

const SEV: Record<string, [string, any, string]> = {
  error: ["bad", XCircle, "Problem"], warning: ["warn", AlertTriangle, "Warning"], info: ["info", Info, "Note"], pass: ["good", CheckCircle2, "Passed"],
};

export default function DataHealth() {
  const { ds } = useApp();
  const f = useResult("dq", "findings");
  const prof = useResult("dq", "column_profile");
  const rec = useResult("dq", "load_reconciliation");
  if (!ds) return <Loading />;
  const rows = f.data?.rows || [];
  const n = (s: string) => rows.filter((r: any) => r.severity === s).length;
  const recRows = rec.data?.rows || [];
  const matched = recRows.filter((r: any) => r.matches).length;
  const order = ["error", "warning", "info", "pass"];
  return (
    <>
      <PageHead eyebrow={ds.name} title="Data health" sub="Every check run when the data was loaded, what was found, and how it was treated. Nothing is dropped or changed silently." />
      <NeedsRun stages={["ingest"]} what="data checks" />
      {f.data?.available && (
        <>
          <div className="grid g-4">
            <Kpi label="Checks passed" value={n("pass")} tone="var(--good)" />
            <Kpi label="Warnings" value={n("warning")} tone="var(--warn)" foot="Each has a recorded treatment" />
            <Kpi label="Problems" value={n("error")} tone="var(--bad)" />
            <Kpi label="Load reconciliation" value={recRows.length ? `${matched}/${recRows.length}` : "–"} tone="var(--accent)" foot="File totals matched in PostgreSQL" />
          </div>
          <Card className="mt" title="Findings" flush>
            <div className="table-wrap"><table className="t">
              <thead><tr><th>Result</th><th>Check</th><th>Column</th><th className="r">Rows affected</th><th>Detail and treatment</th></tr></thead>
              <tbody>{rows.slice().sort((a: any, b: any) => order.indexOf(a.severity) - order.indexOf(b.severity)).map((r: any) => {
                const [tone, Icon, word] = SEV[r.severity] || SEV.info;
                return (<tr key={r.check_id + (r.column || "")}>
                  <td><Badge tone={tone}><Icon size={12} />{word}</Badge></td><td className="small strong">{r.title}</td><td className="small muted">{r.column || "–"}</td>
                  <td className="r num small">{r.affected_rows ? `${num(r.affected_rows)} (${pct(r.share)})` : "–"}</td>
                  <td className="small">{r.detail}{r.treatment && <div className="muted">{r.treatment}</div>}</td></tr>);
              })}</tbody>
            </table></div>
          </Card>
          {prof.data?.available && (
            <Card className="mt" title="Columns as loaded" flush>
              <div className="table-wrap">
                <div className="table-wrap"><table className="t">
                  <thead><tr><th>Column</th><th>Source</th><th>Role</th><th>Type</th><th className="r">Missing</th><th className="r">Distinct</th><th className="r">Min</th><th className="r">Median</th><th className="r">Max</th><th className="r">Undocumented codes</th></tr></thead>
                  <tbody>{prof.data.rows.map((r: any) => (
                    <tr key={r.column}><td className="small strong">{r.column}</td><td className="small muted">{r.source_column}</td><td className="small">{r.role}</td><td className="small">{r.type}</td>
                      <td className="r num small">{pct(r.missing_share)}</td><td className="r num small">{num(r.distinct)}</td><td className="r num small">{num(r.min)}</td>
                      <td className="r num small">{num(r.median)}</td><td className="r num small">{num(r.max)}</td><td className="r num small">{r.undocumented ? `${num(r.undocumented)} (${pct(r.undocumented_share)})` : "–"}</td></tr>))}</tbody>
                </table></div>
              </div>
            </Card>
          )}
        </>
      )}
    </>
  );
}
