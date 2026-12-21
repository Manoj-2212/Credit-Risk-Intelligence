import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { CheckCircle2, Info, TriangleAlert } from "lucide-react";
import NeedsRun from "../components/NeedsRun";
import { axis, Badge, Card, ChartTip, dec, Empty, MODEL_COLOR, MODEL_NAME, num, PageHead, pct, Skeleton, useApp, useResult, legendOrder } from "../lib";

const STATUS_TONE: Record<string, string> = { "Within guideline": "good", Review: "warn", "Too few to judge": "neutral" };
const VARIANT_NAME: Record<string, string> = {
  S0: "Profile only (S0)", S1: "All factors (S1)", A1: "Same-month payments (A1)",
};
const signed = (v: number | null | undefined) => (v === null || v === undefined ? "–" : `${v >= 0 ? "+" : "−"}${Math.abs(v * 100).toFixed(1)} pts`);

export function CheckList({ rows }: { rows: any[] }) {
  return (
    <ul className="list-plain">
      {rows.map((r, i) => (
        <li key={i} style={{ alignItems: "flex-start" }}>
          <span className={`check-ic ${r.severity}`}>
            {r.severity === "pass" ? <CheckCircle2 size={16} /> : r.severity === "info" ? <Info size={16} /> : <TriangleAlert size={16} />}
          </span>
          <div><div className="strong">{r.title}</div><div className="small muted">{r.area} · {r.detail}</div></div>
        </li>
      ))}
    </ul>
  );
}

export function GroupChart({ rows, height = 250 }: { rows: any[]; height?: number }) {
  return (
    <div style={{ height }}>
      <ResponsiveContainer>
        <BarChart data={rows} margin={{ right: 8 }} barGap={3}>
          <CartesianGrid vertical={false} stroke="var(--grid)" />
          <XAxis dataKey="group" {...axis} />
          <YAxis {...axis} width={44} tickFormatter={(v) => pct(v, 0)} />
          <Tooltip cursor={{ fill: "var(--surface-3)" }} content={<ChartTip fmt={(v: number) => pct(v)} />} />
          <Legend {...legendOrder(["Actually defaulted", "Predicted", "Flagged by the limit"])} />
          <Bar dataKey="observed_rate" name="Actually defaulted" fill="var(--m-logistic)" radius={[4, 4, 0, 0]} />
          <Bar dataKey="mean_pd" name="Predicted" fill="var(--m-lightgbm)" radius={[4, 4, 0, 0]} />
          <Bar dataKey="flagged_share" name="Flagged by the limit" fill="var(--band-high)" radius={[4, 4, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export default function Fairness() {
  const { ds } = useApp();
  const fair = useResult("robustness", "fairness");
  const comp = useResult("robustness", "comparison");
  const checks = useResult("robustness", "checks");
  const [tab, setTab] = useState<"fair" | "sets" | "a1">("fair");
  if (!ds) return <Skeleton rows={3} />;
  const frows: any[] = fair.data?.rows || [];
  const attrs = [...new Set(frows.map((r) => r.attribute))];
  const crows: any[] = comp.data?.rows || [];
  const byVariant = (v: string) => crows.filter((r) => r.variant === v);
  const setRows = ["lightgbm", "logistic", "scorecard"].map((m) => {
    const o: any = { model: MODEL_NAME[m][1] };
    crows.filter((r) => r.model === m).forEach((r) => { o[r.variant] = r.cv_auc_mean; });
    return o;
  });
  const a1 = byVariant("A1");
  return (
    <>
      <PageHead eyebrow={ds.name} title="Fairness and robustness"
        sub="Does the frozen model treat customer groups alike, and do its results survive changes to the inputs and to our data assumptions? Fairness uses the Calibration and Limit-check accounts only; the Test accounts are not read again." />
      <NeedsRun stages={["robustness"]} what="the fairness and robustness checks" />
      {checks.loading && !checks.data && <Skeleton rows={4} />}
      {checks.data?.available && (
        <>
          <Card title="Summary of checks"><CheckList rows={checks.data.rows} /></Card>
          <div className="tabs mt-l">
            <button className={tab === "fair" ? "on" : ""} onClick={() => setTab("fair")}>Fairness audit</button>
            <button className={tab === "sets" ? "on" : ""} onClick={() => setTab("sets")}>Feature sets</button>
            <button className={tab === "a1" ? "on" : ""} onClick={() => setTab("a1")}>Payment alignment</button>
          </div>
          {tab === "fair" && (!attrs.length
            ? <Card><Empty title="No sensitive attributes">Mark columns such as sex or age as <b>sensitive</b> when uploading a dataset. Sensitive columns are never model inputs; they are used only for this audit.</Empty></Card>
            : attrs.map((a) => {
              const rows = frows.filter((r) => r.attribute === a);
              return (
                <div key={a} className="stack" style={{ marginBottom: 20 }}>
                  <Card title={`By ${rows[0].attribute_label.toLowerCase()}`}
                    sub={`Reference group: ${rows[0].reference_group} (the largest). Guidelines: not-flagged rate at least 80% of the reference group's (four-fifths rule), good customers flagged within 5 points, defaults caught within 10 points, predicted rate within 3 points of the actual rate. Groups under 100 accounts are shown but not judged.`}>
                    <GroupChart rows={rows} />
                  </Card>
                  <Card flush>
                    <div className="table-wrap">
                      <table className="t">
                        <thead><tr><th>Group</th><th className="r">Accounts</th><th className="r">Actual</th><th className="r">Predicted</th>
                          <th className="r">Flagged</th><th className="r">Not-flagged ratio</th><th className="r">Defaults caught</th>
                          <th className="r">Good flagged</th><th className="r">AUC</th><th>Status</th></tr></thead>
                        <tbody>
                          {rows.map((r) => (
                            <tr key={r.group} title={r.notes || ""}>
                              <td className="strong">{r.group}</td><td className="r num">{num(r.n)}</td>
                              <td className="r num">{pct(r.observed_rate)}</td>
                              <td className="r num">{pct(r.mean_pd)} <span className="small muted">({signed(r.calibration_gap)})</span></td>
                              <td className="r num">{pct(r.flagged_share)}</td>
                              <td className="r num">{dec(r.not_flagged_ratio, 2)}</td>
                              <td className="r num">{pct(r.defaults_caught)}</td>
                              <td className="r num">{pct(r.good_flagged)}</td>
                              <td className="r num">{dec(r.auc, 3)}</td>
                              <td><Badge tone={STATUS_TONE[r.status]}>{r.status}</Badge></td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </Card>
                </div>
              );
            }))}
          {tab === "sets" && (byVariant("S0").length ? (
            <div className="grid g-21">
              <Card title="Cross-validated AUC by feature set" sub="Same Train folds, same model settings; only the inputs differ">
                <div style={{ height: 280 }}>
                  <ResponsiveContainer>
                    <BarChart data={setRows} margin={{ right: 8 }} barGap={3}>
                      <CartesianGrid vertical={false} stroke="var(--grid)" />
                      <XAxis dataKey="model" {...axis} />
                      <YAxis domain={[0.5, 0.85]} {...axis} width={40} tickFormatter={(v) => dec(v, 2)} />
                      <Tooltip cursor={{ fill: "var(--surface-3)" }} content={<ChartTip fmt={(v: number) => dec(v, 3)} />} />
                      <Legend {...legendOrder([VARIANT_NAME.S0, VARIANT_NAME.S1])} />
                      <Bar dataKey="S0" name={VARIANT_NAME.S0} fill="var(--faint)" radius={[4, 4, 0, 0]} />
                      <Bar dataKey="S1" name={VARIANT_NAME.S1} fill="var(--accent)" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </Card>
              <Card title="What this shows">
                <p className="small" style={{ marginTop: 0 }}>The profile-only set uses what is known at application time (credit limit, education, marital status and similar). The full set adds six months of repayment behaviour.</p>
                <p className="small">The S1 figures reproduce the frozen models' own cross-validation exactly, which confirms the comparison uses the same pipeline.</p>
                <p className="small muted">Sex and age are never inputs in either set.</p>
              </Card>
            </div>
          ) : <Card><Empty title="Not available for this dataset">The comparison needs a profile-only feature set, which uploaded datasets do not define.</Empty></Card>)}
          {(tab === "sets" || tab === "a1") && crows.length > 0 && (tab === "sets" ? byVariant("S0").length > 0 : a1.length > 0) && (
            <Card className="mt" flush>
              <div className="table-wrap">
                <table className="t">
                  <thead><tr><th>Variant</th><th>Model</th><th className="r">Inputs</th><th className="r">CV AUC</th><th className="r">CV sd</th>
                    <th className="r">CV Brier</th><th className="r">Calibration AUC</th>{tab === "a1" && <th className="r">AUC change</th>}</tr></thead>
                  <tbody>
                    {crows.filter((r) => (tab === "sets" ? r.variant !== "A1" : r.variant !== "S0")).map((r) => {
                      const base = crows.find((x) => x.variant === "S1" && x.model === r.model);
                      return (
                        <tr key={r.variant + r.model}>
                          <td>{VARIANT_NAME[r.variant]}</td>
                          <td><span className="dot" style={{ background: MODEL_COLOR[r.model], marginRight: 6 }} />{MODEL_NAME[r.model][1]}</td>
                          <td className="r num">{r.features}</td><td className="r num strong">{dec(r.cv_auc_mean, 4)}</td>
                          <td className="r num">{dec(r.cv_auc_sd, 4)}</td><td className="r num">{dec(r.cv_brier_mean, 4)}</td>
                          <td className="r num">{dec(r.calibration_auc, 4)}</td>
                          {tab === "a1" && <td className="r num">{r.variant === "A1" && base ? (r.cv_auc_mean - base.cv_auc_mean >= 0 ? "+" : "") + dec(r.cv_auc_mean - base.cv_auc_mean, 4) : "–"}</td>}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </Card>
          )}
          {tab === "a1" && (a1.length ? (
            <div className="callout accent mt">
              <div className="ic"><Info size={18} /></div>
              <div><h4>Assumption A1: which bill does a payment settle?</h4>
                <p>The source file does not say. The main build assumes a payment settles the previous month's bill. This check rebuilt the features assuming the same month's bill instead ({a1[0].changed_features} payment features change), retrained all three models on the same folds, then removed the temporary views. The largest AUC change is {dec(Math.max(...a1.map((r) => Math.abs(r.cv_auc_mean - (crows.find((x) => x.variant === "S1" && x.model === r.model)?.cv_auc_mean ?? r.cv_auc_mean)))), 4)}.</p></div>
            </div>
          ) : <Card><Empty title="Not applicable">This dataset has no monthly payment history, so there is no payment-alignment assumption to test.</Empty></Card>)}
        </>
      )}
    </>
  );
}
