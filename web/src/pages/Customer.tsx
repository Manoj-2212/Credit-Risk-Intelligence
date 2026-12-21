import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowDownRight, ArrowUpRight, Search } from "lucide-react";
import { Bar, BarChart, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import NeedsRun from "../components/NeedsRun";
import {
  axis, Badge, BAND_COLOR, BandBadge, Card, ChartTip, dec, Empty, ErrorBox, Loading, Meter, MODEL_COLOR, modelName,
  money, num, PageHead, PARTITION_NAME, pct, useApp, useDs,
} from "../lib";

function fmtValue(v: any) {
  if (v === null || v === undefined) return "–";
  if (typeof v === "number") return Math.abs(v) < 10 && !Number.isInteger(v) ? v.toFixed(2) : num(v);
  if (typeof v === "boolean") return v ? "Yes" : "No";
  return String(v);
}

export default function Customer() {
  const { id } = useParams();
  const nav = useNavigate();
  const { ds, mode } = useApp();
  const [q, setQ] = useState(id || "");
  useEffect(() => { setQ(id || ""); }, [id]);
  const { data: c, error, loading } = useDs<any>(id ? `/customers/${id}` : null);
  const top = useDs<any>(!id ? "/customers?limit=6&flagged=true" : null);
  if (!ds) return <Loading />;
  const analyst = mode === "analyst";

  const search = (
    <form className="row" onSubmit={(e) => { e.preventDefault(); if (q.trim()) nav(`/customer/${q.trim()}`); }}>
      <div className="row" style={{ position: "relative" }}>
        <Search size={15} className="muted" style={{ position: "absolute", left: 10 }} />
        <input className="input" placeholder={`${ds.entity} ID`} value={q} onChange={(e) => setQ(e.target.value)} style={{ paddingLeft: 32, width: 200 }} />
      </div>
      <button className="btn primary">Look up</button>
    </form>
  );

  const drivers = c ? (() => {
    const withC = c.factors.filter((f: any) => f.contribution !== null);
    const up = withC.filter((f: any) => f.contribution > 0).slice(0, 7);
    const down = withC.filter((f: any) => f.contribution < 0).sort((a: any, b: any) => a.contribution - b.contribution).slice(0, 4);
    return [...up, ...down.reverse()].map((f: any) => ({ ...f, name: f.label }));
  })() : [];

  const topUp = c ? c.factors.filter((f: any) => (f.contribution || 0) > 0).slice(0, 3) : [];

  return (
    <>
      <PageHead eyebrow={ds.name} title={id ? `${ds.entity[0].toUpperCase() + ds.entity.slice(1)} #${id}` : "Customer lookup"}
        sub={id ? "Predicted chance of default, the decision it implies, and the reasons behind it."
          : `Enter a ${ds.entity} ID to see its risk and the reasons for it.`} actions={search} />
      <NeedsRun stages={["explain"]} what="customer explanations" />
      <ErrorBox error={error} />
      {!id && ds.stages.explain?.ready && (
        <Card title="Highest-risk accounts right now" sub="A starting point: open any of them">
          {top.data?.rows ? (
            <div className="grid g-3">
              {top.data.rows.map((r: any) => (
                <Link key={r.id} to={`/customer/${r.id}`} className="card" style={{ textDecoration: "none", color: "inherit", boxShadow: "none" }}>
                  <div className="row"><span className="strong">#{r.id}</span><span style={{ marginLeft: "auto" }}><BandBadge band={r.band} /></span></div>
                  <div className="strong num" style={{ fontSize: 24, marginTop: 6 }}>{pct(r.pd, 0)}</div>
                  <div className="small muted">{r.reasons.slice(0, 2).join(" · ")}</div>
                </Link>
              ))}
            </div>
          ) : <Loading />}
        </Card>
      )}
      {id && loading && <Loading />}
      {c && (
        <>
          <div className="grid g-3">
            <div className="card">
              <div className="small muted strong">Chance of default</div>
              <div className="row" style={{ alignItems: "flex-end", marginTop: 8 }}>
                <span className="gauge-num num" style={{ color: BAND_COLOR[c.band] }}>{pct(c.pd, 0)}</span>
                <span style={{ marginLeft: "auto" }}><BandBadge band={c.band} /></span>
              </div>
              <div style={{ marginTop: 14 }}><Meter value={c.pd} color={BAND_COLOR[c.band]} /></div>
              <div className="row small muted" style={{ marginTop: 6 }}>
                <span>0%</span><span style={{ marginLeft: "auto" }}>risk limit {pct(c.risk_limit)}</span><span style={{ marginLeft: "auto" }}>100%</span>
              </div>
              <div className={`callout ${c.flagged ? "bad" : "accent"}`} style={{ marginTop: 16, padding: 12 }}>
                <div>
                  <h4>{c.flagged ? "Review before lending more" : "Within the risk limit"}</h4>
                  <p className="small">{c.flagged
                    ? `The predicted chance is at or above the ${pct(c.risk_limit)} limit, where expected losses outweigh the margin.`
                    : `The predicted chance is below the ${pct(c.risk_limit)} limit.`}</p>
                </div>
              </div>
            </div>
            <Card title="Main reasons" sub="The factors that raise this customer's predicted risk most">
              {topUp.length ? (
                <ul className="list-plain">
                  {topUp.map((r: any, i: number) => (
                    <li key={r.feature}><span className="rank">{i + 1}</span>
                      <div style={{ flex: 1 }}>
                        <div className="strong">{r.label}</div>
                        <div className="small muted">Value: {fmtValue(r.value)}</div>
                      </div>
                      {analyst && <Badge tone="bad">+{dec(r.contribution, 2)}</Badge>}
                    </li>
                  ))}
                </ul>
              ) : <p className="muted">Nothing in this customer's data raises the risk above the portfolio baseline.</p>}
            </Card>
            <Card title="What the three models say" sub="All three were trained on the same data; the platform uses the first">
              {Object.entries(c.models).map(([m, v]: any) => (
                <div key={m} style={{ marginBottom: 12 }}>
                  <div className="row small"><span className="dot" style={{ background: MODEL_COLOR[m] }} />
                    <span>{modelName(m, mode)}</span><span className="strong num" style={{ marginLeft: "auto" }}>{pct(v)}</span></div>
                  <div style={{ marginTop: 5 }}><Meter value={v} color={MODEL_COLOR[m]} /></div>
                </div>
              ))}
              <dl className="kv" style={{ marginTop: 14 }}>
                <dt>Credit</dt><dd className="num">{money(c.exposure, ds.currency)}</dd>
                {c.balance !== null && <><dt>Balance</dt><dd className="num">{money(c.balance, ds.currency)}</dd></>}
                {analyst && <><dt>Data group</dt><dd>{PARTITION_NAME[c.partition] || c.partition}{c.partition === "train" ? " (model learned from this customer)" : ""}</dd></>}
              </dl>
            </Card>
          </div>

          <div className="grid g-21 mt">
            <Card title="Why this prediction" sub={analyst
              ? "Contribution of each factor to the primary model's log-odds (SHAP-style); bars right increase risk"
              : "Bars to the right push the risk up; bars to the left bring it down"}>
              <div style={{ height: Math.max(220, drivers.length * 34) }}>
                <ResponsiveContainer>
                  <BarChart data={drivers} layout="vertical" margin={{ left: 8, right: 24 }}>
                    <XAxis type="number" {...axis} tickFormatter={(v) => (analyst ? dec(v, 2) : "")} />
                    <YAxis type="category" dataKey="name" width={250} {...axis} tick={{ fontSize: 12 }} />
                    <ReferenceLine x={0} stroke="var(--border-strong)" />
                    <Tooltip cursor={{ fill: "var(--surface-3)" }} content={<ChartTip title={(r: any) => `${r.label}: ${fmtValue(r.value)}`}
                      fmt={(v: number) => (analyst ? `${v > 0 ? "+" : ""}${dec(v, 3)} log-odds` : v > 0 ? "raises risk" : "lowers risk")} />} />
                    <Bar dataKey="contribution" name="Effect" radius={4} barSize={18}>
                      {drivers.map((d: any) => <Cell key={d.feature} fill={d.contribution > 0 ? "var(--band-veryhigh)" : "var(--band-low)"} />)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card title="Customer details" sub="The values the models used" flush>
              <div className="table-wrap" style={{ maxHeight: 420, overflowY: "auto" }}>
                <div className="table-wrap"><table className="t">
                  <tbody>
                    {c.factors.map((f: any) => (
                      <tr key={f.feature}>
                        <td className="small">{f.label}</td>
                        <td className="r strong small num">{fmtValue(f.value)}</td>
                        <td style={{ width: 24 }}>{f.contribution > 0.05 ? <ArrowUpRight size={14} color="var(--bad)" />
                          : f.contribution < -0.05 ? <ArrowDownRight size={14} color="var(--good)" /> : null}</td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              </div>
            </Card>
          </div>

          {analyst && c.score && (
            <Card className="mt" title={`Scorecard: ${num(c.score.total, 0)} points`} sub="600 points at 50:1 good-to-bad odds; every 20 points doubles the odds. Lower is riskier."
              right={c.reasons.length ? <span className="small">Reason codes: {c.reasons.map((r: any) => `${r.label} (−${dec(r.points_lost, 1)})`).join(", ")}</span> : null}>
              <div className="grid g-4" style={{ gap: 10 }}>
                {c.score.parts.map((p: any) => (
                  <div key={p.feature} className="row small" style={{ justifyContent: "space-between", borderBottom: "1px solid var(--border)", padding: "6px 0" }}>
                    <span className="muted">{p.label}</span><span className="strong num">{dec(p.points, 1)}</span>
                  </div>
                ))}
              </div>
            </Card>
          )}
        </>
      )}
      {id && !loading && !c && !error && <Empty title="Not found" />}
    </>
  );
}
