import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis, Bar, BarChart, ReferenceLine } from "recharts";
import NeedsRun from "../components/NeedsRun";
import { axis, Badge, Card, ChartTip, dec, Kpi, Loading, MODEL_COLOR, MODEL_NAME, PageHead, pct, useApp, useResult, legendOrder } from "../lib";

const MODELS = ["lightgbm", "logistic", "scorecard"];

export default function Models() {
  const { ds } = useApp();
  const cv = useResult("models", "cv_summary");
  const test = useResult("evaluation", "test_metrics");
  const curves = useResult("evaluation", "curves");
  const rel = useResult("evaluation", "reliability");
  const paired = useResult("evaluation", "paired_differences");
  const calib = useResult("models", "calibration_choice");
  const imp = useResult("explain", "importance");
  if (!ds) return <Loading />;
  const primary = ds.model?.primary;
  const t = (m: string, k: string) => (test.data?.rows || []).find((r: any) => r.model === m && r.metric === k);
  const c = (m: string) => (cv.data?.rows || []).find((r: any) => r.model === m);
  const chosen = (m: string) => (calib.data?.rows || []).find((r: any) => r.model === m && r.chosen)?.method;
  const curve = (kind: string) => MODELS.map((m) => ({ m, rows: (curves.data?.rows || []).filter((r: any) => r.model === m && r.curve === kind) }));
  const relRows = MODELS.map((m) => ({ m, rows: (rel.data?.rows || []).filter((r: any) => r.model === m) }));
  const impRows = (imp.data?.rows || []).slice().sort((a: any, b: any) => b.share - a.share).slice(0, 12);

  return (
    <>
      <PageHead eyebrow={ds.name} title="Model comparison"
        sub="Three models trained on the Train partition, calibrated on Calibration, limit set on Limit check, and scored once on Test. Intervals are 2,000-sample bootstraps." />
      <NeedsRun stages={["models", "evaluation"]} what="model comparison" />
      {test.data?.available && (
        <>
          <div className="grid g-3">
            {MODELS.map((m) => {
              const auc = t(m, "roc_auc"), br = t(m, "brier");
              return (
                <Kpi key={m} tone={MODEL_COLOR[m]} label={<>{MODEL_NAME[m][1]}{m === primary && <Badge tone="info">Primary</Badge>}</>}
                  value={dec(auc?.value)} unit="Test AUC"
                  foot={<>95% CI {dec(auc?.ci_low)} – {dec(auc?.ci_high)} · CV {dec(c(m)?.roc_auc_mean)} ± {dec(c(m)?.roc_auc_std)} · Brier {dec(br?.value, 4)}</>} />
              );
            })}
          </div>

          <Card className="mt" title="Side by side" flush>
            <div className="table-wrap">
              <div className="table-wrap"><table className="t">
                <thead><tr><th>Model</th><th className="r">CV AUC</th><th className="r">Test AUC</th><th className="r">Test Brier</th>
                  <th className="r">Calibration slope</th><th className="r">Calibration intercept</th><th className="r">Mean predicted</th><th className="r">Observed</th><th>Calibrator</th></tr></thead>
                <tbody>{MODELS.map((m) => (
                  <tr key={m}><td className="strong"><span className="dot" style={{ background: MODEL_COLOR[m], marginRight: 8 }} />{MODEL_NAME[m][1]}</td>
                    <td className="r num">{dec(c(m)?.roc_auc_mean)}</td><td className="r num strong">{dec(t(m, "roc_auc")?.value)}</td>
                    <td className="r num">{dec(t(m, "brier")?.value, 4)}</td><td className="r num">{dec(t(m, "calibration_slope")?.value, 2)}</td>
                    <td className="r num">{dec(t(m, "calibration_intercept")?.value, 2)}</td><td className="r num">{pct(t(m, "mean_pd")?.value)}</td>
                    <td className="r num">{pct(t(m, "observed_rate")?.value)}</td><td>{chosen(m) || "–"}</td></tr>))}
                </tbody>
              </table></div>
            </div>
          </Card>

          <div className="grid g-2 mt">
            {[["roc", "ROC curve (Test)", "False positive rate", "True positive rate"], ["pr", "Precision–recall (Test)", "Recall", "Precision"]].map(([k, title, xl, yl]) => (
              <Card key={k} title={title} sub={`${xl} across, ${yl.toLowerCase()} up`}>
                <div style={{ height: 300 }}>
                  <ResponsiveContainer>
                    <LineChart margin={{ right: 12, bottom: 4 }}>
                      <CartesianGrid stroke="var(--grid)" />
                      <XAxis type="number" dataKey="x" domain={[0, 1]} {...axis} tickFormatter={(v) => dec(v, 2)} ticks={[0, 0.25, 0.5, 0.75, 1]} />
                      <YAxis type="number" dataKey="y" domain={[0, 1]} {...axis} width={40} tickFormatter={(v) => dec(v, 2)} ticks={[0, 0.25, 0.5, 0.75, 1]} />
                      <Tooltip content={<ChartTip title={(r: any) => `${xl} ${dec(r.x, 2)}`} fmt={(v: number) => dec(v, 3)} />} />
                      <Legend iconType="plainline" {...legendOrder([MODEL_NAME.lightgbm[1], MODEL_NAME.logistic[1], MODEL_NAME.scorecard[1]])} />
                      {k === "roc" && <ReferenceLine segment={[{ x: 0, y: 0 }, { x: 1, y: 1 }]} stroke="var(--border-strong)" strokeDasharray="4 4" />}
                      {curve(k).map(({ m, rows }) => <Line key={m} data={rows} dataKey="y" name={MODEL_NAME[m][1]} stroke={MODEL_COLOR[m]} strokeWidth={2} dot={false} />)}
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </Card>
            ))}
          </div>

          <div className="grid g-2 mt">
            <Card title="Calibration on Test" sub="Mean predicted vs observed default rate in ten equal-size groups; on the diagonal is perfect">
              <div style={{ height: 300 }}>
                <ResponsiveContainer>
                  <ScatterChart margin={{ right: 12, bottom: 12 }}>
                    <CartesianGrid stroke="var(--grid)" />
                    <XAxis type="number" dataKey="mean_predicted" name="Predicted" domain={[0, 1]} {...axis} tickFormatter={(v) => pct(v, 0)} />
                    <YAxis type="number" dataKey="observed" name="Observed" domain={[0, 1]} {...axis} width={44} tickFormatter={(v) => pct(v, 0)} />
                    <ZAxis range={[50, 50]} />
                    <ReferenceLine segment={[{ x: 0, y: 0 }, { x: 1, y: 1 }]} stroke="var(--border-strong)" strokeDasharray="4 4" />
                    <Tooltip content={<ChartTip title={(r: any) => `${MODEL_NAME[r.model][1]}, group ${r.bin}`} fmt={(v: number) => pct(v)} />} />
                    <Legend {...legendOrder([MODEL_NAME.lightgbm[1], MODEL_NAME.logistic[1], MODEL_NAME.scorecard[1]])} />
                    {relRows.map(({ m, rows }) => <Scatter key={m} data={rows} name={MODEL_NAME[m][1]} fill={MODEL_COLOR[m]} line={{ stroke: MODEL_COLOR[m], strokeWidth: 1.5 }} />)}
                  </ScatterChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card title="What the primary model relies on" sub="Share of mean absolute contribution across all customers">
              <div style={{ height: 300 }}>
                <ResponsiveContainer>
                  <BarChart data={impRows} layout="vertical" margin={{ left: 4, right: 24 }}>
                    <XAxis type="number" {...axis} tickFormatter={(v) => pct(v, 0)} />
                    <YAxis type="category" dataKey="label" width={250} {...axis} tick={{ fontSize: 11.5 }} />
                    <Tooltip cursor={{ fill: "var(--surface-3)" }} content={<ChartTip fmt={(v: number) => pct(v)} />} />
                    <Bar dataKey="share" name="Share" fill="var(--m-lightgbm)" radius={4} barSize={14} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
          </div>

          <Card className="mt" title="Are the differences real?" sub="Paired bootstrap on Test: a difference is clear only when its 95% interval excludes zero" flush>
            <div className="table-wrap"><table className="t">
              <thead><tr><th>Comparison</th><th>Metric</th><th className="r">Difference</th><th className="r">95% interval</th><th>Verdict</th></tr></thead>
              <tbody>{(paired.data?.rows || []).map((r: any, i: number) => {
                const clear = r.ci_low > 0 || r.ci_high < 0;
                return (<tr key={i}><td>{MODEL_NAME[r.model_a]?.[1]} vs {MODEL_NAME[r.model_b]?.[1]}</td><td>{r.metric === "roc_auc" ? "AUC" : r.metric === "brier" ? "Brier" : r.metric === "cost_per_1000" ? "Cost per 1,000" : r.metric}</td>
                  <td className="r num">{dec(r.difference, 4)}</td><td className="r num small">{dec(r.ci_low, 4)} to {dec(r.ci_high, 4)}</td>
                  <td>{clear ? <Badge tone="info">Clear difference</Badge> : <Badge>Not distinguishable</Badge>}</td></tr>);
              })}</tbody>
            </table></div>
          </Card>
        </>
      )}
    </>
  );
}
