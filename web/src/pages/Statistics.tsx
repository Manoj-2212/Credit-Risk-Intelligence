import { useMemo, useState } from "react";
import NeedsRun from "../components/NeedsRun";
import { Badge, Card, dec, Loading, num, PageHead, pct, useApp, useDs, useResult } from "../lib";

const COLS: [string, string, (r: any) => any][] = [
  ["rank", "#", (r) => r.rank], ["label", "Factor", (r) => r.label], ["family", "Family", (r) => r.family],
  ["information_value", "IV", (r) => dec(r.information_value, 3)], ["univariate_auc", "AUC", (r) => dec(r.univariate_auc, 3)],
  ["spearman_rho", "Spearman ρ", (r) => dec(r.spearman_rho, 3)], ["test", "Test", (r) => r.test],
  ["p_value", "p-value", (r) => (r.p_value < 1e-4 ? r.p_value.toExponential(1) : dec(r.p_value, 4))],
  ["missing_share", "Missing", (r) => pct(r.missing_share, 1)], ["lift", "Lift", (r) => dec(r.lift, 2)],
];

export default function Statistics() {
  const { ds } = useApp();
  const f = useResult("analysis", "factors");
  const corr = useResult("analysis", "correlations");
  const out = useResult("analysis", "outliers");
  const lab = useDs<any>("/labels");
  const L = (k: string) => lab.data?.features?.[k]?.label || k;
  const [sort, setSort] = useState("rank");
  const [desc, setDesc] = useState(false);
  const rows = useMemo(() => (f.data?.rows || []).slice().sort((a: any, b: any) => {
    const x = a[sort], y = b[sort];
    const c = typeof x === "number" ? x - y : String(x).localeCompare(String(y));
    return desc ? -c : c;
  }), [f.data, sort, desc]);
  const pairs = useMemo(() => {
    const seen = new Set<string>();
    return (corr.data?.rows || []).filter((r: any) => r.a !== r.b).filter((r: any) => {
      const k = [r.a, r.b].sort().join("|"); if (seen.has(k)) return false; seen.add(k); return true;
    }).sort((a: any, b: any) => Math.abs(b.rho) - Math.abs(a.rho)).slice(0, 12);
  }, [corr.data]);
  if (!ds) return <Loading />;
  return (
    <>
      <PageHead eyebrow={ds.name} title="Factor statistics" sub="Univariate tests on the Train partition only. p-values are not adjusted for multiple testing; IV is the primary ranking." />
      <NeedsRun stages={["analysis"]} what="factor statistics" />
      {f.data?.available && (
        <>
          <Card title="All factors" flush>
            <div className="table-wrap">
              <div className="table-wrap"><table className="t">
                <thead><tr>{COLS.map(([k, l]) => <th key={k} className="sortable" onClick={() => { if (sort === k) setDesc(!desc); else { setSort(k); setDesc(k !== "rank" && k !== "label"); } }}>{l}{sort === k ? (desc ? " ↓" : " ↑") : ""}</th>)}<th>Strength</th></tr></thead>
                <tbody>{rows.map((r: any) => <tr key={r.feature}>{COLS.map(([k, , fmt]) => <td key={k} className={`small ${k === "label" ? "strong" : "num"}`}>{fmt(r)}</td>)}<td><Badge>{r.strength}</Badge></td></tr>)}</tbody>
              </table></div>
            </div>
          </Card>
          <div className="grid g-2 mt">
            <Card title="Most correlated pairs" sub="Spearman correlation between factors (Train). Pairs above 0.8 carry overlapping information" flush>
              <div className="table-wrap"><table className="t">
                <thead><tr><th>Factor A</th><th>Factor B</th><th className="r">ρ</th></tr></thead>
                <tbody>{pairs.map((r: any, i: number) => (
                  <tr key={i}><td className="small">{L(r.a)}</td><td className="small">{L(r.b)}</td>
                    <td className="r num strong" style={{ color: Math.abs(r.rho) > 0.8 ? "var(--warn)" : undefined }}>{dec(r.rho, 2)}</td></tr>))}</tbody>
              </table></div>
            </Card>
            <Card title="Unusual values" sub="Outside 3 × IQR fences; kept, and capped only inside model fitting" flush>
              <div className="table-wrap"><table className="t">
                <thead><tr><th>Factor</th><th className="r">Median</th><th className="r">Below</th><th className="r">Above</th><th className="r">Their default rate</th></tr></thead>
                <tbody>{(out.data?.rows || []).filter((r: any) => r.below + r.above > 0).map((r: any) => (
                  <tr key={r.feature}><td className="small strong">{r.label}</td><td className="r num small">{num(r.median, 2)}</td><td className="r num small">{num(r.below)}</td>
                    <td className="r num small">{num(r.above)}</td><td className="r num small">{pct(r.outlier_default_rate)}</td></tr>))}</tbody>
              </table></div>
            </Card>
          </div>
        </>
      )}
    </>
  );
}
