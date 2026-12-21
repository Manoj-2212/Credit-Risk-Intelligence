import { useEffect, useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import NeedsRun from "../components/NeedsRun";
import { axis, Card, ChartTip, Kpi, Loading, money, num, PageHead, pct, useApp, useDs, legendOrder } from "../lib";

export default function Simulator() {
  const { ds, mode } = useApp();
  const [loss, setLoss] = useState(5);
  const [margin, setMargin] = useState(1);
  const [dq, setDq] = useState({ loss: 5, margin: 1 });
  useEffect(() => { if (ds?.model) { setLoss(ds.model.loss); setMargin(ds.model.margin); } }, [ds?.key, ds?.model?.loss]);
  useEffect(() => { const t = setTimeout(() => setDq({ loss, margin }), 200); return () => clearTimeout(t); }, [loss, margin]);
  const saved = ds?.model && dq.loss === ds.model.loss && dq.margin === ds.model.margin;
  const { data: s } = useDs<any>(ds?.stages.explain?.ready
    ? (saved ? `/simulate?limit=${ds!.model!.risk_limit}` : `/simulate?loss=${dq.loss}&margin=${dq.margin}`) : null);
  const curve = useDs<any>(ds?.stages.models?.ready ? "/limit-curve" : null);
  if (!ds) return <Loading />;
  const limit = margin / (loss + margin);
  const ent = ds.entity_plural;
  const o = s?.observed;
  const L0 = ds.model?.loss || 5, M0 = ds.model?.margin || 1;
  // Re-price the saved curve with the chosen loss and margin (the counts do not change).
  const rows = (curve.data?.rows || []).map((r: any) => {
    const base = L0 * r.missed_defaults + M0 * r.good_flagged;
    return { ...r, cost: base > 0 ? (r.cost_per_1000 * (loss * r.missed_defaults + margin * r.good_flagged)) / base : 0 };
  });
  const caughtExpected = s ? s.expected_defaults_flagged / s.expected_defaults_total : null;

  return (
    <>
      <PageHead eyebrow={ds.name} title={mode === "analyst" ? "Risk limit" : "Risk limit simulator"}
        sub="Set what a default costs compared with what a good customer earns. The platform turns that into a lending limit and shows who it would flag." />
      <NeedsRun stages={["models", "explain"]} what="the risk limit simulator" />
      {ds.stages.explain?.ready && (
        <>
          <div className="grid g-12">
            <Card title="Your assumptions">
              <div className="field"><label>Loss when a customer defaults: <span className="num">{loss.toFixed(1)}</span> units</label>
                <input type="range" min={1} max={20} step={0.5} value={loss} onChange={(e) => setLoss(+e.target.value)} /></div>
              <div className="field" style={{ marginTop: 14 }}><label>Margin from a customer who repays: <span className="num">{margin.toFixed(1)}</span> units</label>
                <input type="range" min={0.5} max={5} step={0.5} value={margin} onChange={(e) => setMargin(+e.target.value)} /></div>
              <div className="callout accent" style={{ marginTop: 18 }}>
                <div>
                  <h4>Risk limit: {pct(limit)}</h4>
                  <p className="small">Lending is worth it only when the chance of default is below margin ÷ (loss + margin) = {margin} ÷ {loss + margin}.
                    The saved models use {pct(ds.model?.risk_limit)} (loss {ds.model?.loss} : margin {ds.model?.margin}).</p>
                </div>
              </div>
              <button className="btn sm" style={{ marginTop: 12 }} onClick={() => { setLoss(ds.model?.loss || 5); setMargin(ds.model?.margin || 1); }}>Reset to saved values</button>
            </Card>
            <div>
              <div className="grid g-2">
                <Kpi hero label="Would be flagged for review" value={num(s?.flagged)} foot={<>{pct(s?.flagged_share)} of all {ent}</>} />
                <Kpi label="Expected defaults caught" value={pct(caughtExpected, 0)} tone="var(--band-low)"
                  foot={<>{num(s?.expected_defaults_flagged)} of {num(s?.expected_defaults_total)} predicted defaults are in the flagged group</>} />
                <Kpi label="Credit in the flagged group" value={money(s?.exposure_flagged, ds.currency)} tone="var(--band-high)"
                  foot="Total limits of flagged customers" />
                <Kpi label="Checked on held-back customers" value={o ? pct(o.defaults_caught_share, 0) : "–"} tone="var(--accent)"
                  foot={o ? <>Of real defaults caught at {pct(o.limit, 0)}; {pct(o.flagged_share, 0)} of customers flagged; {num(o.missed_defaults)} defaults missed</> : "Not available"} />
              </div>
            </div>
          </div>
          {rows.length > 0 && (
            <Card className="mt" title="How the limit trades off" sub="Measured on the limit-check group, which the models did not learn from">
              <div className="grid g-2">
                <div>
                  <div className="small strong" style={{ marginBottom: 6 }}>Cost per 1,000 customers (lower is better)</div>
                  <div style={{ height: 260 }}>
                  <ResponsiveContainer>
                    <LineChart data={rows} margin={{ top: 18, right: 12, left: 0 }}>
                      <CartesianGrid stroke="var(--grid)" vertical={false} />
                      <XAxis dataKey="limit" type="number" domain={[0, 1]} ticks={[0, 0.25, 0.5, 0.75, 1]} {...axis} tickFormatter={(v) => pct(v, 0)} />
                      <YAxis {...axis} width={50} />
                      <Tooltip content={<ChartTip title={(r: any) => `Limit ${pct(r.limit, 0)}`} fmt={(v: number) => num(v)} />} />
                      <ReferenceLine x={limit} stroke="var(--accent)" strokeDasharray="4 4" label={{ value: "Your limit", position: "top", fill: "var(--accent-text)", fontSize: 11 }} />
                      <Line dataKey="cost" name="Cost" stroke="var(--band-high)" strokeWidth={2} dot={false} />
                    </LineChart>
                  </ResponsiveContainer>
                  </div>
                </div>
                <div>
                  <div className="small strong" style={{ marginBottom: 6 }}>Defaults caught vs customers flagged</div>
                  <div style={{ height: 260 }}>
                  <ResponsiveContainer>
                    <LineChart data={rows} margin={{ top: 18, right: 12, left: 0 }}>
                      <CartesianGrid stroke="var(--grid)" vertical={false} />
                      <XAxis dataKey="limit" type="number" domain={[0, 1]} ticks={[0, 0.25, 0.5, 0.75, 1]} {...axis} tickFormatter={(v) => pct(v, 0)} />
                      <YAxis {...axis} width={44} tickFormatter={(v) => pct(v, 0)} domain={[0, 1]} />
                      <Tooltip content={<ChartTip title={(r: any) => `Limit ${pct(r.limit, 0)}`} fmt={(v: number) => pct(v)} />} />
                      <Legend iconType="plainline" {...legendOrder(["Defaults caught", "Customers flagged"])} />
                      <ReferenceLine x={limit} stroke="var(--accent)" strokeDasharray="4 4" />
                      <Line dataKey="defaults_caught_share" name="Defaults caught" stroke="var(--band-low)" strokeWidth={2} dot={false} />
                      <Line dataKey="flagged_share" name="Customers flagged" stroke="var(--band-veryhigh)" strokeWidth={2} dot={false} />
                    </LineChart>
                  </ResponsiveContainer>
                  </div>
                </div>
              </div>
              <p className="small muted" style={{ marginTop: 16 }}>Cost counts each missed default as {loss} and each good customer turned away as {margin}, per 1,000 customers. Predicted figures above use every scored customer; the held-back check uses real outcomes.</p>
            </Card>
          )}
        </>
      )}
    </>
  );
}
