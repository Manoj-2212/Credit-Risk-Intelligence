import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ChevronLeft, ChevronRight, Download, Info, Search } from "lucide-react";
import NeedsRun from "../components/NeedsRun";
import { BAND_COLOR, BandBadge, Card, Empty, Loading, SkeletonRows, Meter, money, num, PageHead, PARTITION_NAME, pct, useApp, useDs } from "../lib";

type View = { id: string; label: string; params: Record<string, string> };
const VIEWS: View[] = [
  { id: "veryhigh", label: "Very high risk", params: { band: "Very high" } },
  { id: "top100", label: "Top 100", params: { top: "100" } },
  { id: "top500", label: "Top 500", params: { top: "500" } },
  { id: "top1000", label: "Top 1,000", params: { top: "1000" } },
  { id: "limit", label: "All above the risk limit", params: { flagged: "true" } },
];

export default function Watchlist() {
  const { ds, key, mode } = useApp();
  const nav = useNavigate();
  const [view, setView] = useState("veryhigh");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState("pd");
  const [desc, setDesc] = useState(true);
  const [page, setPage] = useState(0);
  const size = 25;
  useEffect(() => { const t = setTimeout(() => setQuery(q), 300); return () => clearTimeout(t); }, [q]);
  useEffect(() => { setPage(0); }, [view, query, sort, desc, key]);
  const v = VIEWS.find((x) => x.id === view)!;
  const params = new URLSearchParams({ ...v.params, sort, desc: String(desc), offset: String(page * size), limit: String(size) });
  if (query) params.set("q", query);
  const { data, loading } = useDs<any>(`/customers?${params}`);
  const port = useDs<any>("/portfolio");
  if (!ds) return <Loading />;
  const cur = ds.currency;
  const s = port.data?.scored;
  const vh = port.data?.bands?.find((b: any) => b.band === "Very high");
  const exportHref = `/api/datasets/${key}/export/watchlist.csv?${new URLSearchParams(v.params)}`;
  const th = (k: string, label: string, right = false) => (
    <th className={`sortable ${right ? "r" : ""}`} onClick={() => { if (sort === k) setDesc(!desc); else { setSort(k); setDesc(true); } }}>
      {label}{sort === k ? (desc ? " ↓" : " ↑") : ""}
    </th>
  );
  return (
    <>
      <PageHead eyebrow={ds.name} title="Watchlist"
        sub={`A review queue: the ${ds.entity_plural} most likely to default, with the main reasons. Choose a queue size your team can handle; click a row for the full explanation.`}
        actions={<>
          <a className="btn" href={exportHref}><Download size={15} />Export this queue</a>
          <a className="btn" href={`/api/datasets/${key}/export/scores.csv`}><Download size={15} />Export all scores</a>
        </>} />
      <NeedsRun stages={["explain"]} what="the watchlist" />
      {ds.stages.explain?.ready && (
        <>
          {s && (
            <div className="callout accent" style={{ marginBottom: 16 }}>
              <div className="ic"><Info size={18} /></div>
              <div>
                <h4>Start with the Very high band: {num(vh?.accounts)} {ds.entity_plural} ({pct(vh?.share)})</h4>
                <p className="small">The lending rule flags every {ds.entity} at or above the {pct(s.risk_limit)} risk limit ({num(s.all.flagged)}, {pct(s.all.flagged_share)}): above it, the expected loss outweighs the margin, so those {ds.entity_plural} should not get more credit. That is too many to review one by one, so the queue below starts with the highest risk.</p>
              </div>
            </div>
          )}
          <Card flush>
            <div className="row wrap" style={{ padding: "14px 16px", gap: 12, borderBottom: "1px solid var(--border)" }}>
              <div className="seg" role="tablist" aria-label="Queue">
                {VIEWS.map((x) => <button key={x.id} className={view === x.id ? "on" : ""} onClick={() => setView(x.id)}>
                  {x.id === "veryhigh" && <span className="dot" style={{ background: BAND_COLOR["Very high"], marginRight: 6 }} />}{x.label}</button>)}
              </div>
              <div className="row" style={{ marginLeft: "auto", position: "relative" }}>
                <Search size={15} className="muted" style={{ position: "absolute", left: 10 }} />
                <input className="input" placeholder={`Find ${ds.entity} ID`} value={q} onChange={(e) => setQ(e.target.value)} style={{ paddingLeft: 32, width: 180 }} />
              </div>
            </div>
            {loading && !data ? <SkeletonRows /> : !data?.rows?.length ? <Empty title="No matches">Try a different queue or ID.</Empty> : (
              <div className="table-wrap"><table className="t">
                <thead><tr>
                  <th>{ds.entity} ID</th>{th("pd", "Chance of default")}<th>Band</th>
                  <th>Main reasons</th>{th("exposure", "Credit", true)}{th("amount_at_risk", "Limit × chance", true)}
                  {mode === "analyst" && <th>Data group</th>}
                </tr></thead>
                <tbody>
                  {data.rows.map((r: any) => (
                    <tr key={r.id} className="clickable" onClick={() => nav(`/customer/${r.id}`)}>
                      <td className="strong num">#{r.id}</td>
                      <td style={{ minWidth: 140 }}>
                        <div className="row"><span className="num strong" style={{ width: 52 }}>{pct(r.pd, 1)}</span>
                          <div style={{ flex: 1 }}><Meter value={r.pd} color={BAND_COLOR[r.band]} /></div></div>
                      </td>
                      <td><BandBadge band={r.band} /></td>
                      <td className="small" style={{ color: "var(--text-2)", minWidth: 240 }}>
                        {r.reasons.length ? r.reasons.map((x: string) => <div key={x}>{x}</div>) : "–"}
                      </td>
                      <td className="r num">{money(r.exposure, cur)}</td>
                      <td className="r num">{money(r.amount_at_risk, cur)}</td>
                      {mode === "analyst" && <td className="small muted">{PARTITION_NAME[r.partition] || r.partition}</td>}
                    </tr>
                  ))}
                </tbody>
              </table></div>
            )}
            {data && (
              <div className="pager">
                <span>{num(data.total)} {ds.entity_plural} in this queue</span>
                <span className="spacer" />
                <span>Page {page + 1} of {Math.max(1, Math.ceil(data.total / size))}</span>
                <button className="btn sm icon-btn" disabled={page === 0} onClick={() => setPage(page - 1)} aria-label="Previous"><ChevronLeft size={15} /></button>
                <button className="btn sm icon-btn" disabled={(page + 1) * size >= data.total} onClick={() => setPage(page + 1)} aria-label="Next"><ChevronRight size={15} /></button>
              </div>
            )}
          </Card>
        </>
      )}
    </>
  );
}
