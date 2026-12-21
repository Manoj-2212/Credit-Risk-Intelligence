import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import NeedsRun from "../components/NeedsRun";
import { axis, Badge, BAND_COLOR, Card, ChartTip, dec, Loading, money, MODEL_COLOR, MODEL_NAME, num, PageHead, PARTITION_NAME, pct, useApp, useResult, legendOrder } from "../lib";

export default function Monitoring() {
  const { ds } = useApp();
  const perf = useResult("monitoring", "performance");
  const psi = useResult("monitoring", "psi_partitions");
  const stress = useResult("monitoring", "stress");
  const shocks = useResult("monitoring", "factor_shocks");
  const monthly = useResult("monitoring", "monthly_behaviour");
  if (!ds) return <Loading />;
  const parts = ["train_cv", "calibration", "threshold", "test"];
  const aucRows = parts.map((p) => {
    const o: any = { partition: PARTITION_NAME[p] };
    (perf.data?.rows || []).filter((r: any) => r.partition === p && r.metric === "roc_auc").forEach((r: any) => { o[r.model] = r.value; });
    return o;
  });
  const psiRows = (psi.data?.rows || []).slice().sort((a: any, b: any) => b.psi - a.psi);
  const worst = new Map<string, any>();
  psiRows.forEach((r: any) => { if (!worst.has(r.feature)) worst.set(r.feature, r); });
  const tone = (s: string) => (s === "Stable" ? "good" : s.startsWith("Moderate") ? "warn" : "bad");
  return (
    <>
      <PageHead eyebrow={ds.name} title="Monitoring and stress"
        sub="Is the model still accurate, have customers changed, and what happens if risk rises? On this dataset all groups come from the same period, so the stability check is a baseline, not real drift." />
      <NeedsRun stages={["monitoring"]} what="monitoring" />
      {perf.data?.available && (
        <>
          <div className="grid g-2">
            <Card title="Accuracy by data group (AUC)" sub="Large drops between groups would signal overfitting or drift">
              <div style={{ height: 270 }}>
                <ResponsiveContainer>
                  <BarChart data={aucRows} margin={{ right: 8 }} barGap={3}>
                    <CartesianGrid vertical={false} stroke="var(--grid)" />
                    <XAxis dataKey="partition" {...axis} />
                    <YAxis domain={[0.5, 1]} ticks={[0.5, 0.6, 0.7, 0.8, 0.9, 1]} {...axis} width={40} tickFormatter={(v) => dec(v, 1)} />
                    <Tooltip cursor={{ fill: "var(--surface-3)" }} content={<ChartTip fmt={(v: number) => dec(v, 3)} />} />
                    <Legend {...legendOrder([MODEL_NAME.lightgbm[1], MODEL_NAME.logistic[1], MODEL_NAME.scorecard[1]])} />
                    {["lightgbm", "logistic", "scorecard"].map((m) => <Bar key={m} dataKey={m} name={MODEL_NAME[m][1]} fill={MODEL_COLOR[m]} radius={[4, 4, 0, 0]} />)}
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card title="Stress scenarios" sub="Every predicted chance of default multiplied; shows how many would cross the risk limit">
              <div style={{ height: 270 }}>
                <ResponsiveContainer>
                  <BarChart data={stress.data?.rows || []} margin={{ right: 8 }}>
                    <CartesianGrid vertical={false} stroke="var(--grid)" />
                    <XAxis dataKey="scenario" {...axis} tick={{ fontSize: 11 }} />
                    <YAxis {...axis} width={56} tickFormatter={(v) => num(v)} />
                    <Tooltip cursor={{ fill: "var(--surface-3)" }} content={<ChartTip fmt={(v: number) => num(v)} />} />
                    <Legend {...legendOrder(["Low", "Moderate", "High", "Very high"])} />
                    {["Low", "Moderate", "High", "Very high"].map((b) => <Bar key={b} dataKey={`band_${b}`} name={b} stackId="a" fill={BAND_COLOR[b]} />)}
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
          </div>
          <Card className="mt" title="Scenario results" flush>
            <div className="table-wrap"><table className="t">
              <thead><tr><th>Scenario</th><th className="r">Expected defaults</th><th className="r">Expected rate</th><th className="r">Over risk limit</th><th className="r">Limit × chance</th></tr></thead>
              <tbody>{(stress.data?.rows || []).map((r: any) => (
                <tr key={r.scenario}><td className="strong">{r.scenario}</td><td className="r num">{num(r.expected_defaults)}</td><td className="r num">{pct(r.expected_default_rate)}</td>
                  <td className="r num">{num(r.accounts_over_limit)} ({pct(r.share_over_limit, 0)})</td><td className="r num">{money(r.amount_at_risk, ds.currency)}</td></tr>))}</tbody>
            </table></div>
          </Card>
          <div className="grid g-2 mt">
            <Card title="Customer stability" sub="Population stability index per factor vs the analysis sample: under 0.10 stable, 0.10–0.25 moderate, 0.25+ significant" flush>
              <div style={{ maxHeight: 380, overflowY: "auto" }}>
                <div className="table-wrap"><table className="t">
                  <thead><tr><th>Factor</th><th>Largest shift in</th><th className="r">Index</th><th>Status</th></tr></thead>
                  <tbody>{[...worst.values()].map((r: any) => (
                    <tr key={r.feature}><td className="small strong">{r.label}</td><td className="small muted">{PARTITION_NAME[r.compared] || r.compared}</td>
                      <td className="r num small">{dec(r.psi, 3)}</td><td><Badge tone={tone(r.status)}>{r.status}</Badge></td></tr>))}</tbody>
                </table></div>
              </div>
            </Card>
            <Card title="If key factors worsen" sub="Each factor shifted for every customer, everything else unchanged" flush>
              <div className="table-wrap"><table className="t">
                <thead><tr><th>Change</th><th className="r">Mean chance</th><th className="r">Over limit</th></tr></thead>
                <tbody>{(shocks.data?.rows || []).map((r: any) => (
                  <tr key={r.feature}><td className="small"><div className="strong">{r.label}</div><div className="muted">{r.change}</div></td>
                    <td className="r num small">{pct(r.baseline_mean_pd)} → <b>{pct(r.shocked_mean_pd)}</b></td>
                    <td className="r num small">{num(r.baseline_over_limit)} → <b>{num(r.shocked_over_limit)}</b></td></tr>))}</tbody>
              </table></div>
            </Card>
          </div>
          {monthly.data?.rows?.length > 0 && (
            <Card className="mt" title="Monthly repayment behaviour" sub="Share of accounts late in each observed month">
              <div style={{ height: 240 }}>
                <ResponsiveContainer>
                  <LineChart data={monthly.data!.rows.map((r: any) => ({ ...r, month: String(r.period_month).slice(0, 7) }))} margin={{ right: 12 }}>
                    <CartesianGrid stroke="var(--grid)" vertical={false} />
                    <XAxis dataKey="month" {...axis} />
                    <YAxis {...axis} width={44} tickFormatter={(v) => pct(v, 0)} />
                    <Tooltip content={<ChartTip fmt={(v: number) => pct(v)} />} />
                    <Legend iconType="plainline" {...legendOrder(["Any delay", "Average share of bill repaid"])} />
                    <Line dataKey="share_late" name="Any delay" stroke="var(--band-high)" strokeWidth={2} />
                    <Line dataKey="mean_paid_ratio" name="Average share of bill repaid" stroke="var(--accent)" strokeWidth={2} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </Card>
          )}
        </>
      )}
    </>
  );
}
