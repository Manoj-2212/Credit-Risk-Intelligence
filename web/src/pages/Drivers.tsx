import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import NeedsRun from "../components/NeedsRun";
import { axis, Badge, Card, ChartTip, dec, Loading, Meter, num, PageHead, pct, useApp, useResult } from "../lib";

const STRENGTH_TONE: Record<string, string> = { "Very strong": "bad", Strong: "serious", Medium: "warn", Weak: "neutral", "Not useful": "neutral" };

/** "for accounts with <label> 0" for numeric groups; "for <group>" when the group is already words. */
function group(label: string, bin: string) {
  return /^[-−<>≤≥\d]/.test(String(bin))
    ? <>when <b>{label.toLowerCase()}</b> is <b>{bin}</b></>
    : <>for <b>{bin}</b></>;
}

/** Axis label split over up to two lines, so long group names are never cut off. */
function WrapTick({ x, y, payload }: any) {
  const words = String(payload.value).split(" ");
  const lines: string[] = [];
  let line = "";
  for (const w of words) {
    if ((line + " " + w).trim().length > 14 && line) { lines.push(line); line = w; } else line = (line + " " + w).trim();
  }
  lines.push(line);
  const shown = lines.length > 3 ? [...lines.slice(0, 2), lines.slice(2).join(" ").slice(0, 13) + "…"] : lines;
  return (
    <text x={x} y={y + 12} textAnchor="middle" className="recharts-cartesian-axis-tick-value" style={{ fontSize: 11 }}>
      {shown.map((l, i) => <tspan key={i} x={x} dy={i ? 13 : 0}>{l}</tspan>)}
      <title>{payload.value}</title>
    </text>
  );
}

export default function Drivers() {
  const { ds, mode } = useApp();
  const factors = useResult("analysis", "factors");
  const bins = useResult("analysis", "factor_bins");
  const kpi = useResult("eda", "portfolio_kpis");
  const rows = (factors.data?.rows || []).slice().sort((a: any, b: any) => a.rank - b.rank);
  const [sel, setSel] = useState<string | null>(null);
  useEffect(() => { if (rows.length && !rows.some((r: any) => r.feature === sel)) setSel(rows[0].feature); }, [rows.length, sel]);
  if (!ds) return <Loading />;
  const analyst = mode === "analyst";
  const f = rows.find((r: any) => r.feature === sel);
  const avg = kpi.data?.rows?.[0]?.default_rate ?? null;
  const b = (bins.data?.rows || []).filter((r: any) => r.feature === sel).sort((x: any, y: any) => x.order - y.order);
  const maxIv = Math.max(0.01, ...rows.map((r: any) => r.information_value || 0));
  return (
    <>
      <PageHead eyebrow={ds.name} title="Risk drivers"
        sub={analyst ? "Univariate strength of every factor on the Train partition: information value, oriented AUC and a rank test."
          : "Which customer characteristics separate those who default from those who repay, strongest first."} />
      <NeedsRun stages={["analysis"]} what="risk drivers" />
      {factors.data?.available && (
        <div className="grid g-12">
          <Card title="All factors" sub={`${rows.length} factors, ranked`} flush>
            <div style={{ maxHeight: 640, overflowY: "auto" }}>
              <div className="table-wrap"><table className="t">
                <tbody>
                  {rows.map((r: any) => (
                    <tr key={r.feature} className="clickable" onClick={() => setSel(r.feature)} style={sel === r.feature ? { background: "var(--accent-soft)" } : undefined}>
                      <td style={{ width: 30 }} className="muted num">{r.rank}</td>
                      <td><div className="strong small">{r.label}</div>
                        <div style={{ marginTop: 5, maxWidth: 160 }}><Meter value={r.information_value} max={maxIv} /></div></td>
                      <td className="r">{analyst ? <span className="num small">IV {dec(r.information_value, 2)}</span> : <Badge tone={STRENGTH_TONE[r.strength]}>{r.strength}</Badge>}</td>
                    </tr>
                  ))}
                </tbody>
              </table></div>
            </div>
          </Card>
          {f && (
            <Card title={f.label} sub={f.direction}
              right={<Badge tone={STRENGTH_TONE[f.strength]}>{f.strength}</Badge>}>
              <p style={{ marginTop: 0 }}>
                Default rate is highest {group(f.label, f.highest_bin)} ({pct(f.highest_rate)}) and lowest {group(f.label, f.lowest_bin)} ({pct(f.lowest_rate)}),
                a difference of {dec(f.lift, 1)} times.
              </p>
              <div style={{ height: 360 }}>
                <ResponsiveContainer>
                  <BarChart data={b} margin={{ top: 16, right: 12, left: 0, bottom: 4 }}>
                    <CartesianGrid vertical={false} stroke="var(--grid)" />
                    <XAxis dataKey="bin" {...axis} tick={<WrapTick />} interval={0} height={56} />
                    <YAxis {...axis} tickFormatter={(v) => pct(v, 0)} width={44} />
                    {avg !== null && <ReferenceLine y={avg} stroke="var(--text-2)" strokeDasharray="4 4" label={{ value: "Average", position: "insideTopRight", fill: "var(--muted)", fontSize: 11 }} />}
                    <Tooltip cursor={{ fill: "var(--surface-3)" }} content={<ChartTip fmt={(v: number) => pct(v)} title={(r: any) => `${r.bin}: ${num(r.accounts)} ${ds.entity_plural}`} />} />
                    <Bar dataKey="default_rate" name="Default rate" radius={[5, 5, 0, 0]} barSize={34}>
                      {b.map((r: any) => <Cell key={r.bin} fill={avg !== null && r.ci_low > avg ? "var(--band-veryhigh)" : avg !== null && r.ci_high < avg ? "var(--band-low)" : "var(--accent)"} />)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
              {analyst && (
                <dl className="kv mt">
                  <dt>Information value</dt><dd className="num">{dec(f.information_value, 3)}</dd>
                  <dt>Oriented AUC (alone)</dt><dd className="num">{dec(f.univariate_auc, 3)}</dd>
                  <dt>Spearman ρ</dt><dd className="num">{dec(f.spearman_rho, 3)}</dd>
                  <dt>{f.test}</dt><dd className="num">p = {f.p_value < 1e-4 ? f.p_value.toExponential(1) : dec(f.p_value, 4)}</dd>
                  <dt>Missing</dt><dd className="num">{pct(f.missing_share)} of rows (default rate {pct(f.missing_rate)})</dd>
                </dl>
              )}
              {!analyst && <p className="small muted">Bars in red are clearly above the average default rate, green clearly below (their 95% range does not cross the average).</p>}
            </Card>
          )}
        </div>
      )}
    </>
  );
}
