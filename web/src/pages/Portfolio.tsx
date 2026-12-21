import { Link } from "react-router-dom";
import { ArrowRight, Bell, CircleDollarSign, Scale, ShieldAlert, Target, TrendingUp, Users } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import NeedsRun from "../components/NeedsRun";
import {
  axis, Badge, BAND_COLOR, BandBadge, Card, ChartTip, ErrorBox, Kpi, Loading, Skeleton, Meter, MiniHist, money, num, PageHead, pct,
  useApp, useDs,
} from "../lib";

export default function Portfolio() {
  const { ds } = useApp();
  const { data: p, error, loading } = useDs<any>("/portfolio");
  const alerts = useDs<any>("/alerts");
  if (!ds) return <Loading />;
  const cur = ds.currency;
  const s = p?.scored;
  const o = p?.observed;
  const ent = ds.entity_plural;

  const headline = s
    ? `Out of ${num(s.all.accounts)} ${ent}, about ${pct(s.held_out.expected_default_rate, 0)} are expected to default. `
      + `${num(s.all.flagged)} are at or above the risk limit and should be reviewed.`
    : o ? `${pct(o.default_rate, 1)} of ${ent} in the analysis sample defaulted.` : "";

  return (
    <>
      <PageHead eyebrow={ds.name} title="Portfolio overview" sub={s ? "How risky is the portfolio, and what needs attention?" : headline || "How risky is the portfolio, and what needs attention?"}
        actions={<>
          <Link className="btn" to="/reports"><ArrowRight size={15} />Reports</Link>
          <Link className="btn primary" to="/watchlist"><ShieldAlert size={15} />Open watchlist</Link>
        </>} />
      <ErrorBox error={error} />
      {loading && !p ? <Skeleton rows={2} kpis /> : (
        <>
          {!s && <NeedsRun stages={["explain"]} what="the portfolio risk view" />}
          {s && (
            <div className="hero-banner">
              <div className="hb-main">
                <div className="hb-eyebrow">Expected default rate · {num(s.held_out.accounts)} {ent} the models never trained on</div>
                <div className="hb-value num">{pct(s.held_out.expected_default_rate)}</div>
                <div className="hb-sub">{headline}</div>
                <div className="hb-chips">
                  {p.test_auc && <span className="hb-chip"><Target size={13} />Test AUC {p.test_auc.value.toFixed(3)}</span>}
                  <span className="hb-chip"><ShieldAlert size={13} />Risk limit {pct(s.risk_limit)}</span>
                  {p.trust && <Link to="/trust" className="hb-chip"><Scale size={13} />{p.trust.warnings ? `${p.trust.warnings} trust check(s) to review` : `${p.trust.passed} of ${p.trust.checks} trust checks passed`}</Link>}
                </div>
              </div>
              {p.pd_hist?.length > 0 && (
                <div className="hb-chart">
                  <div className="hb-eyebrow">Spread of predicted risk, all {ent}</div>
                  <MiniHist bins={p.pd_hist} limit={s.risk_limit} height={96} />
                  <div className="hb-axis"><span>0%</span><span>dashed line: risk limit</span><span>100%</span></div>
                </div>
              )}
            </div>
          )}
          {s && (
            <div className="grid g-4 mt">
              <Kpi label={<><ShieldAlert size={14} />Above the risk limit</>} value={num(s.all.flagged)}
                tone="var(--band-veryhigh)"
                foot={<><Badge tone="bad">{pct(s.all.flagged_share)}</Badge> of all {ent}</>} />
              <Kpi label={<><CircleDollarSign size={14} />Expected loss on current balances</>}
                value={s.all.balance_at_risk !== null ? money(s.all.balance_at_risk, cur) : "Not available"}
                tone="var(--band-high)"
                foot={s.all.balance_at_risk !== null ? "Chance of default × balance owed today"
                  : "The data has no outstanding-balance field"} />
              <Kpi label={<><Users size={14} />Total credit granted</>} value={money(s.all.exposure, cur)} tone="var(--accent)"
                foot={<>If every limit were fully drawn: {money(s.all.limit_at_risk, cur)} at risk</>} />
              <Kpi label={<><TrendingUp size={14} />Expected defaults</>} value={num(s.all.expected_defaults)} tone="var(--band-moderate)"
                foot={<>Sum of predicted chances across all {ent}</>} />
            </div>
          )}

          {s && (
            <div className="grid g-21 mt">
              <Card title="Where the portfolio sits" sub={`${ent[0].toUpperCase() + ent.slice(1)} in each risk band, by predicted chance of default`}>
                <div style={{ height: 260 }}>
                  <ResponsiveContainer>
                    <BarChart data={p.bands} margin={{ top: 22, right: 8, left: 0, bottom: 0 }} barCategoryGap="32%">
                      <CartesianGrid vertical={false} stroke="var(--grid)" />
                      <XAxis dataKey="band" {...axis} tick={{ fontSize: 12 }} />
                      <YAxis {...axis} tickFormatter={(v) => num(v)} width={56} />
                      <Tooltip cursor={{ fill: "var(--surface-3)" }} content={<ChartTip fmt={(v: number) => num(v)}
                        title={(r: any) => `${r.band} (${r.range})`} />} />
                      <Bar dataKey="accounts" name={ent} radius={[6, 6, 0, 0]}>
                        {p.bands.map((b: any) => <Cell key={b.band} fill={BAND_COLOR[b.band]} />)}
                        <LabelList dataKey="accounts" position="top" formatter={(v: any) => num(v)} style={{ fill: "var(--text-2)", fontSize: 12, fontWeight: 600 }} />
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
                <div className="grid g-4" style={{ gap: 10, marginTop: 8 }}>
                  {p.bands.map((b: any) => (
                    <div key={b.band}>
                      <BandBadge band={b.band} />
                      <div className="strong num" style={{ fontSize: 18, marginTop: 6 }}>{pct(b.share, 0)}</div>
                      <div className="small muted">{b.range} chance · {money(b.exposure, cur)} credit</div>
                    </div>
                  ))}
                </div>
              </Card>
              <Card title="Do the predictions hold up?" sub="Each band checked against what actually happened to unseen test customers">
                {p.band_check.length ? (
                  <div className="table-wrap"><table className="t">
                    <thead><tr><th>Band</th><th className="r">Predicted</th><th className="r">Actual</th></tr></thead>
                    <tbody>
                      {p.band_check.map((b: any) => (
                        <tr key={b.band}><td><BandBadge band={b.band} /><div className="small muted num" style={{ marginTop: 3 }}>{num(b.accounts)} {ent}</div></td>
                          <td className="r num">{pct(b.mean_predicted)}</td>
                          <td className="r num strong">{pct(b.observed)}</td></tr>
                      ))}
                    </tbody>
                  </table></div>
                ) : <p className="muted">Available after the held-back test has run.</p>}
                {p.test_auc && <p className="small muted" style={{ marginTop: 12 }}>
                  The model ranks a defaulter above a non-defaulter {pct(p.test_auc.value, 0)} of the time on customers it never saw.</p>}
              </Card>
            </div>
          )}

          <div className="grid g-3 mt">
            <Card title="Groups that need attention" sub="Default rate clearly above average"
              right={<Link to="/groups" className="small">All groups</Link>}>
              {p?.attention?.length ? (
                <ul className="list-plain">
                  {p.attention.map((g: any) => (
                    <li key={g.segment + g.level}>
                      <div style={{ flex: 1, minWidth: 0 }}>
                        <div className="strong">{g.level}</div>
                        <div className="small muted">{g.segment_title} · {pct(g.share_of_accounts, 0)} of {ent}</div>
                        <div style={{ marginTop: 6 }}><Meter value={g.default_rate} color="var(--band-veryhigh)" max={Math.max(...p.attention.map((x: any) => x.default_rate))} /></div>
                      </div>
                      <div className="strong num" style={{ color: "var(--bad)" }}>{pct(g.default_rate, 0)}</div>
                    </li>
                  ))}
                </ul>
              ) : <p className="muted">{o ? "No group stands out clearly from the average." : "Available after the analysis runs."}</p>}
              {o && <p className="small muted">Average default rate: {pct(o.default_rate)}.</p>}
            </Card>
            <Card title="What drives default" sub="Strongest warning signs in this portfolio"
              right={<Link to="/drivers" className="small">Details</Link>}>
              {p?.drivers?.length ? (
                <ul className="list-plain">
                  {p.drivers.map((d: any, i: number) => (
                    <li key={d.feature}><span className="rank">{i + 1}</span>
                      <div style={{ flex: 1 }}><div className="strong">{d.label}</div><div className="small muted">{d.direction}</div></div>
                      <Badge tone={d.strength === "Very strong" ? "bad" : d.strength === "Strong" ? "serious" : "neutral"}>{d.strength}</Badge></li>
                  ))}
                </ul>
              ) : <p className="muted">Available after the analysis runs.</p>}
            </Card>
            <Card title="Alerts" sub="Things to look at now" right={<Link to="/alerts" className="small">All alerts</Link>}>
              {alerts.data?.alerts?.length ? (
                <ul className="list-plain">
                  {alerts.data.alerts.slice(0, 4).map((a: any, i: number) => (
                    <li key={i} style={{ alignItems: "flex-start" }}>
                      <Bell size={16} style={{ color: a.severity === "warning" || a.severity === "error" ? "var(--warn)" : "var(--info)", marginTop: 2, flex: "none" }} />
                      <div><div className="strong">{a.title}</div><div className="small muted">{a.action || a.detail}</div></div>
                    </li>
                  ))}
                </ul>
              ) : <p className="muted">No alerts.</p>}
              <Link to="/simulator" className="btn sm" style={{ marginTop: 10 }}><TrendingUp size={14} />Try a different risk limit</Link>
            </Card>
          </div>
        </>
      )}
    </>
  );
}
