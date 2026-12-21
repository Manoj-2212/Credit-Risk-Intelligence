import { CheckCircle2, Lock, ShieldCheck } from "lucide-react";
import NeedsRun from "../components/NeedsRun";
import { Badge, Card, dec, Loading, MODEL_NAME, num, PageHead, PARTITION_NAME, pct, useApp, useDs, useResult } from "../lib";

const ORDER = ["train_cv", "calibration", "threshold", "test"];
const SHORT: Record<string, string> = { train_cv: "Train (CV)", calibration: "Calibration", threshold: "Limit check", test: "Test" };

export default function Validation() {
  const { ds } = useApp();
  const man = useDs<any>("/manifest");
  const parts = useResult("split", "partition_summary");
  const folds = useResult("split", "fold_summary");
  const perf = useResult("monitoring", "performance");
  const tcheck = useResult("models", "threshold_check");
  const cat = useResult("features", "feature_catalog");
  const sel = useResult("models", "scorecard_selection");
  if (!ds) return <Loading />;
  const split = man.data?.stages?.split;
  const models = man.data?.stages?.models;
  const auc = (m: string, p: string) => (perf.data?.rows || []).find((r: any) => r.model === m && r.partition === p && r.metric === "roc_auc")?.value;
  const guarantees = [
    ["Fixed, reproducible split", split ? `60/10/10/20 stratified, seed ${split.seed}. Fingerprint ${String(split.sha256).slice(0, 16)}…` : "Not run"],
    ["Everything is learned on Train only", "Binning, scaling, imputation, factor selection and model fitting are fitted inside each training fold."],
    ["Calibration and limit use separate data", "The calibrator is chosen on Calibration; the risk limit is checked on Limit check."],
    ["Test is read once", "The Test partition is opened a single time for the frozen models. A second read is refused and every read is logged in PostgreSQL."],
    ["Frozen model bundle", models ? `SHA-256 ${String(models.bundle_sha256).slice(0, 16)}…, rebuilt identically on rerun.` : "Not trained"],
    ["After-the-fact fields excluded", "Fields recorded after the outcome are excluded or flagged; on upload, a column that predicts the outcome almost perfectly is blocked."],
  ];
  return (
    <>
      <PageHead eyebrow={ds.name} title="Validation and leakage"
        sub="How the evidence is protected from optimistic bias: data partitions, where each figure was measured, and which fields the models may use." />
      <NeedsRun stages={["split"]} what="validation evidence" />
      <div className="grid g-3">
        {guarantees.map(([t, d]) => (
          <div key={t} className="card row" style={{ alignItems: "flex-start" }}>
            <ShieldCheck size={18} style={{ color: "var(--good)", flex: "none", marginTop: 2 }} />
            <div><div className="strong">{t}</div><div className="small muted" style={{ marginTop: 3 }}>{d}</div></div>
          </div>
        ))}
      </div>
      <div className="grid g-2 mt">
        <Card title="Partitions" sub="Stratified on the outcome, so default rates match" flush>
          <div className="table-wrap"><table className="t">
            <thead><tr><th>Partition</th><th>Used for</th><th className="r">Rows</th><th className="r">Defaults</th><th className="r">Default rate</th></tr></thead>
            <tbody>{(parts.data?.rows || []).map((r: any) => (
              <tr key={r.partition}><td className="strong">{PARTITION_NAME[r.partition] || r.partition}{r.partition === "test" && <Lock size={12} style={{ marginLeft: 6 }} />}</td>
                <td className="small muted">{{ train: "Learning, 5-fold CV", calibration: "Choosing the calibrator", threshold: "Checking the risk limit", test: "Final, single evaluation" }[r.partition as string]}</td>
                <td className="r num">{num(r.rows)}</td><td className="r num">{num(r.bads)}</td><td className="r num">{pct(r.bad_rate, 2)}</td></tr>))}</tbody>
          </table></div>
          {folds.data?.rows?.length > 0 && <div className="small muted" style={{ padding: "10px 16px" }}>Cross-validation folds: {folds.data!.rows.map((f: any) => pct(f.bad_rate, 1)).join(", ")} default rate each.</div>}
        </Card>
        <Card title="Accuracy on each partition (AUC)" sub="Similar values mean the models did not overfit the data they learned from" flush>
          <div className="table-wrap"><table className="t">
            <thead><tr><th>Model</th>{ORDER.map((p) => <th key={p} className="r">{SHORT[p]}</th>)}</tr></thead>
            <tbody>{["lightgbm", "logistic", "scorecard"].map((m) => (
              <tr key={m}><td className="strong">{MODEL_NAME[m][1]}</td>{ORDER.map((p) => <td key={p} className="r num">{dec(auc(m, p))}</td>)}</tr>))}</tbody>
          </table></div>
        </Card>
      </div>
      <Card className="mt" title="Risk limit check" sub="The frozen limit compared with the best limit found on the Limit-check partition" flush>
        <div className="table-wrap"><table className="t">
          <thead><tr><th>Model</th><th className="r">Frozen limit</th><th className="r">Cost at limit</th><th className="r">Best limit here</th><th className="r">Best cost</th><th className="r">Flagged</th><th className="r">Defaults caught</th></tr></thead>
          <tbody>{(tcheck.data?.rows || []).map((r: any) => (
            <tr key={r.model}><td className="strong">{MODEL_NAME[r.model]?.[1]}</td><td className="r num">{pct(r.risk_limit)}</td><td className="r num">{dec(r.cost_at_limit, 1)}</td>
              <td className="r num">{pct(r.best_limit_on_partition)}</td><td className="r num">{dec(r.best_cost, 1)}</td><td className="r num">{pct(r.flagged_share)}</td><td className="r num">{pct(r.defaults_caught_share)}</td></tr>))}</tbody>
        </table></div>
      </Card>
      <div className="grid g-2 mt">
        <Card title="Fields available to the models" sub="S0 = application profile only; S1 = primary set used by the models" flush>
          <div style={{ maxHeight: 420, overflowY: "auto" }}>
            <div className="table-wrap"><table className="t">
              <thead><tr><th>Field</th><th>Family</th><th>S0</th><th>S1</th></tr></thead>
              <tbody>{(cat.data?.rows || []).map((r: any) => (
                <tr key={r.feature}><td className="small strong">{r.label}</td><td className="small muted">{r.family}</td>
                  <td>{r.in_s0 ? <CheckCircle2 size={14} color="var(--good)" /> : ""}</td><td>{r.in_s1 ? <CheckCircle2 size={14} color="var(--good)" /> : ""}</td></tr>))}</tbody>
            </table></div>
          </div>
        </Card>
        <Card title="Scorecard factor selection" sub="Information value ≥ 0.02, strongest 15, all coefficients must point the expected way" flush>
          <div style={{ maxHeight: 420, overflowY: "auto" }}>
            <div className="table-wrap"><table className="t">
              <thead><tr><th>Factor</th><th className="r">IV</th><th>Used</th></tr></thead>
              <tbody>{(sel.data?.rows || []).slice().sort((a: any, b: any) => b.information_value - a.information_value).map((r: any) => (
                <tr key={r.feature}><td className="small strong">{r.label}</td><td className="r num small">{dec(r.information_value, 3)}</td>
                  <td>{r.used ? <Badge tone="good">Used</Badge> : <span className="small muted">{r.reason}</span>}</td></tr>))}</tbody>
            </table></div>
          </div>
        </Card>
      </div>
    </>
  );
}
