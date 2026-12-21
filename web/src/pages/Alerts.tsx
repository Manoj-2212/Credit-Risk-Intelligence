import { AlertTriangle, Info, OctagonAlert } from "lucide-react";
import NeedsRun from "../components/NeedsRun";
import { Badge, Card, Empty, Loading, PageHead, useApp, useDs } from "../lib";

const TONE: Record<string, [string, any, string]> = {
  error: ["bad", OctagonAlert, "Act now"], warning: ["warn", AlertTriangle, "Review"], info: ["info", Info, "For information"],
};

export default function Alerts() {
  const { ds } = useApp();
  const { data, loading } = useDs<any>("/alerts");
  if (!ds) return <Loading />;
  const alerts = data?.alerts || [];
  const counts = alerts.reduce((a: any, x: any) => ({ ...a, [x.severity]: (a[x.severity] || 0) + 1 }), {});
  return (
    <>
      <PageHead eyebrow={ds.name} title="Alerts"
        sub="Early warnings from the latest run: risk concentration, changes in customer data and data-quality issues." />
      <NeedsRun stages={["monitoring"]} what="monitoring alerts" />
      {loading && !data ? <Loading /> : !alerts.length ? (ds.stages.monitoring?.ready ? <Card><Empty title="No alerts">Nothing needs attention in the latest run.</Empty></Card> : null) : (
        <>
          <div className="row" style={{ marginBottom: 14 }}>
            {(["error", "warning", "info"] as const).map((k) => counts[k] ? <Badge key={k} tone={TONE[k][0]}>{counts[k]} {TONE[k][2].toLowerCase()}</Badge> : null)}
          </div>
          <div className="stack">
            {alerts.map((a: any, i: number) => {
              const [tone, Icon, word] = TONE[a.severity] || TONE.info;
              return (
                <div key={i} className="card row" style={{ alignItems: "flex-start", gap: 14 }}>
                  <div style={{ width: 38, height: 38, borderRadius: 10, display: "grid", placeItems: "center", background: `var(--${tone === "warn" ? "warn" : tone}-soft)`, color: `var(--${tone === "warn" ? "warn" : tone})`, flex: "none" }}><Icon size={18} /></div>
                  <div style={{ flex: 1 }}>
                    <div className="row wrap"><span className="strong">{a.title}</span><Badge tone={tone}>{word}</Badge><span className="small muted" style={{ marginLeft: "auto" }}>{a.area} · {a.source}</span></div>
                    {a.detail && <div className="small" style={{ color: "var(--text-2)", marginTop: 4 }}>{a.detail}</div>}
                    {a.action && <div className="small" style={{ marginTop: 6 }}><span className="muted">Suggested action: </span>{a.action}</div>}
                  </div>
                </div>
              );
            })}
          </div>
        </>
      )}
    </>
  );
}
