import { ShieldCheck, Scale, Layers } from "lucide-react";
import { Link } from "react-router-dom";
import NeedsRun from "../components/NeedsRun";
import { Card, dec, Kpi, PageHead, pct, Skeleton, useApp, useResult } from "../lib";
import { CheckList, GroupChart } from "./Fairness";

export default function Trust() {
  const { ds, setMode } = useApp();
  const fair = useResult("robustness", "fairness");
  const comp = useResult("robustness", "comparison");
  const checks = useResult("robustness", "checks");
  if (!ds) return <Skeleton rows={3} />;
  const frows: any[] = fair.data?.rows || [];
  const judged = frows.filter((r) => r.status !== "Too few to judge");
  const review = frows.filter((r) => r.status === "Review");
  const crows: any[] = comp.data?.rows || [];
  const best = (v: string) => Math.max(...crows.filter((r) => r.variant === v).map((r) => r.cv_auc_mean));
  const lift = crows.some((r) => r.variant === "S0") ? best("S1") - best("S0") : null;
  const a1 = crows.filter((r) => r.variant === "A1");
  const a1diff = a1.length ? Math.max(...a1.map((r) => Math.abs(r.cv_auc_mean - (crows.find((x) => x.variant === "S1" && x.model === r.model)?.cv_auc_mean ?? r.cv_auc_mean)))) : null;
  const attrs = [...new Set(frows.map((r) => r.attribute))];
  return (
    <>
      <PageHead eyebrow={ds.name} title="Can we trust the scores?"
        sub={`A plain check that the risk scores treat customer groups alike and do not hinge on one data assumption. Measured on ${ds.entity_plural} the models never learned from.`} />
      <NeedsRun stages={["robustness"]} what="the trust checks" />
      {checks.loading && !checks.data && <Skeleton rows={4} />}
      {checks.data?.available && (
        <>
          <div className="grid g-3">
            <Kpi icon={<Scale size={14} />} label="Groups treated alike" tone={!judged.length ? "var(--faint)" : review.length ? "var(--warn)" : "var(--good)"}
              value={judged.length ? `${judged.length - review.length} of ${judged.length}` : "–"}
              foot={judged.length ? (review.length ? `${review.length} group(s) to review` : "Within every fairness guideline") : "No group large enough, or none marked sensitive"} />
            <Kpi icon={<Layers size={14} />} label="Value of repayment history" tone={lift === null ? "var(--faint)" : "var(--accent)"}
              value={lift === null ? "–" : `+${dec(lift, 3)}`} unit={lift === null ? undefined : "AUC"}
              foot={lift === null ? "Not measured for this dataset" : "Ranking gain over profile data alone"} />
            <Kpi icon={<ShieldCheck size={14} />} label="Sensitive to data assumption" tone={a1diff === null ? "var(--faint)" : a1diff >= 0.005 ? "var(--warn)" : "var(--good)"}
              value={a1diff === null ? "–" : a1diff < 0.005 ? "No" : "Yes"}
              foot={a1diff === null ? "No assumption to test here" : `AUC moves by at most ${dec(a1diff, 3)}`} />
          </div>
          <div className="grid g-21 mt">
            <Card title="What we checked"><CheckList rows={checks.data.rows} /></Card>
            <Card title="How to read this">
              <p className="small" style={{ marginTop: 0 }}>The model never sees sex or age. We still check its decisions for each group, because other factors can stand in for them.</p>
              <p className="small">For each group we compare who actually defaulted, what the model predicted, and how many it flags at the {pct(ds.model?.risk_limit)} risk limit. Higher flag rates are expected where more customers default; the concern is when the model is wrong more often for one group.</p>
              <Link className="btn sm" to="/analyst/fairness" onClick={() => setMode("analyst")}>Open the full audit</Link>
            </Card>
          </div>
          {attrs.map((a) => {
            const rows = frows.filter((r) => r.attribute === a);
            return (
              <Card key={a} className="mt" title={`Predicted vs actual, by ${rows[0].attribute_label.toLowerCase()}`}
                sub="Bars close together mean the scores are equally reliable for that group">
                <GroupChart rows={rows} height={240} />
              </Card>
            );
          })}
        </>
      )}
    </>
  );
}
