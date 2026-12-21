import { useEffect, useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, ErrorBar, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import NeedsRun from "../components/NeedsRun";
import { axis, Badge, Card, ChartTip, Loading, num, PageHead, pct, useApp, useDs, useResult } from "../lib";

export function compareTone(r: any, avg: number) {
  if (r.ci_low > avg) return ["bad", "Higher than average"];
  if (r.ci_high < avg) return ["good", "Lower than average"];
  return ["neutral", "About average"];
}

export default function Groups() {
  const { ds, mode } = useApp();
  const segs = useResult("eda", "segment_rates");
  const kpi = useResult("eda", "portfolio_kpis");
  const list = useMemo(() => {
    const seen = new Map<string, any>();
    (segs.data?.rows || []).forEach((r: any) => { if (!seen.has(r.segment)) seen.set(r.segment, r); });
    return [...seen.values()];
  }, [segs.data]);
  const [sel, setSel] = useState<string | null>(null);
  useEffect(() => { if (list.length && !list.some((l) => l.segment === sel)) setSel(list[0].segment); }, [list, sel]);
  if (!ds) return <Loading />;
  const avg = kpi.data?.rows?.[0]?.default_rate ?? 0;
  const rows = (segs.data?.rows || []).filter((r: any) => r.segment === sel)
    .sort((a: any, b: any) => a.level_order - b.level_order)
    .map((r: any) => ({ ...r, err: [r.default_rate - r.ci_low, r.ci_high - r.default_rate] }));
  const head = list.find((l) => l.segment === sel);
  const worst = rows.length ? rows.reduce((a: any, b: any) => (b.default_rate > a.default_rate ? b : a)) : null;
  return (
    <>
      <PageHead eyebrow={ds.name} title="Customer groups"
        sub={`How the default rate differs between groups of ${ds.entity_plural}. Measured on the analysis sample only, so the held-back test stays untouched.`} />
      <NeedsRun stages={["split"]} what="customer groups" />
      {segs.loading && !segs.data ? <Loading /> : segs.data?.available && (
        <div className="grid g-12">
          <Card title="Group by" flush>
            <ul className="list-plain" style={{ padding: "0 8px 8px" }}>
              {list.map((l) => {
                const rs = (segs.data!.rows || []).filter((r: any) => r.segment === l.segment);
                const spread = Math.max(...rs.map((r: any) => r.default_rate)) - Math.min(...rs.map((r: any) => r.default_rate));
                return (
                  <li key={l.segment} onClick={() => setSel(l.segment)} style={{ cursor: "pointer", padding: "10px 12px", borderRadius: 9, background: sel === l.segment ? "var(--accent-soft)" : undefined, borderBottom: 0 }}>
                    <div style={{ flex: 1 }}><div className="strong">{l.segment_title}</div><div className="small muted">{rs.length} groups</div></div>
                    <span className="small muted num">spread {pct(spread, 0)}</span>
                  </li>
                );
              })}
            </ul>
          </Card>
          <Card title={head?.segment_title} sub={head?.segment_description}>
            {worst && <p style={{ marginTop: 0 }}><b>{worst.level}</b> has the highest default rate at <b>{pct(worst.default_rate)}</b>, against an average of {pct(avg)}.</p>}
            <div style={{ height: Math.max(240, rows.length * 44) }}>
              <ResponsiveContainer>
                <BarChart data={rows} layout="vertical" margin={{ left: 4, right: 30 }}>
                  <CartesianGrid horizontal={false} stroke="var(--grid)" />
                  <XAxis type="number" {...axis} tickFormatter={(v) => pct(v, 0)} domain={[0, "auto"]} />
                  <YAxis type="category" dataKey="level" {...axis} width={170} tick={{ fontSize: 12 }} />
                  <ReferenceLine x={avg} stroke="var(--text-2)" strokeDasharray="4 4" label={{ value: `Average ${pct(avg, 0)}`, position: "top", fill: "var(--muted)", fontSize: 11 }} />
                  <Tooltip cursor={{ fill: "var(--surface-3)" }} content={<ChartTip fmt={(v: number) => pct(v)} title={(r: any) => `${r.level}: ${num(r.accounts)} ${ds.entity_plural}`} />} />
                  <Bar dataKey="default_rate" name="Default rate" radius={4} barSize={20}>
                    {rows.map((r: any) => <Cell key={r.level} fill={r.ci_low > avg ? "var(--band-veryhigh)" : r.ci_high < avg ? "var(--band-low)" : "var(--faint)"} />)}
                    <ErrorBar dataKey="err" width={5} stroke="var(--text-2)" direction="x" />
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="table-wrap mt"><table className="t">
              <thead><tr><th>Group</th><th className="r">{ds.entity_plural}</th><th className="r">Share</th><th className="r">Default rate</th>{mode === "analyst" && <th className="r">95% range</th>}<th>Compared with average</th></tr></thead>
              <tbody>
                {rows.map((r: any) => { const [t, w] = compareTone(r, avg); return (
                  <tr key={r.level}><td className="strong">{r.level}{r.small_sample && <span className="small muted"> (small group)</span>}</td>
                    <td className="r num">{num(r.accounts)}</td><td className="r num">{pct(r.share_of_accounts, 0)}</td>
                    <td className="r num strong">{pct(r.default_rate)}</td>
                    {mode === "analyst" && <td className="r num small muted">{pct(r.ci_low)} – {pct(r.ci_high)}</td>}
                    <td><Badge tone={t}>{w}</Badge></td></tr>); })}
              </tbody>
            </table></div>
          </Card>
        </div>
      )}
    </>
  );
}
