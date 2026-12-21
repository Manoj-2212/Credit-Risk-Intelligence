import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ChevronLeft, ChevronRight, Download, Search } from "lucide-react";
import NeedsRun from "../components/NeedsRun";
import { BAND_COLOR, BandBadge, Card, Empty, Loading, SkeletonRows, Meter, money, num, PageHead, PARTITION_NAME, pct, useApp, useDs } from "../lib";

const BANDS = ["All", "Very high", "High", "Moderate", "Low"];

export default function Watchlist() {
  const { ds, key, mode } = useApp();
  const nav = useNavigate();
  const [band, setBand] = useState("All");
  const [onlyFlagged, setOnlyFlagged] = useState(true);
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState("pd");
  const [desc, setDesc] = useState(true);
  const [page, setPage] = useState(0);
  const size = 25;
  useEffect(() => { const t = setTimeout(() => setQuery(q), 300); return () => clearTimeout(t); }, [q]);
  useEffect(() => { setPage(0); }, [band, onlyFlagged, query, sort, desc, key]);
  const params = new URLSearchParams({ sort, desc: String(desc), offset: String(page * size), limit: String(size) });
  if (band !== "All") params.set("band", band);
  if (onlyFlagged) params.set("flagged", "true");
  if (query) params.set("q", query);
  const { data, loading } = useDs<any>(`/customers?${params}`);
  if (!ds) return <Loading />;
  const cur = ds.currency;
  const th = (k: string, label: string, right = false) => (
    <th className={`sortable ${right ? "r" : ""}`} onClick={() => { if (sort === k) setDesc(!desc); else { setSort(k); setDesc(true); } }}>
      {label}{sort === k ? (desc ? " ↓" : " ↑") : ""}
    </th>
  );
  return (
    <>
      <PageHead eyebrow={ds.name} title="Watchlist"
        sub={`${ds.entity_plural[0].toUpperCase() + ds.entity_plural.slice(1)} ranked by their chance of default, with the main reasons. Click a row for the full explanation.`}
        actions={<>
          <a className="btn" href={`/api/datasets/${key}/export/watchlist.csv`}><Download size={15} />Export over-limit list</a>
          <a className="btn" href={`/api/datasets/${key}/export/scores.csv`}><Download size={15} />Export all scores</a>
        </>} />
      <NeedsRun stages={["explain"]} what="the watchlist" />
      {ds.stages.explain?.ready && (
        <Card flush>
          <div className="row wrap" style={{ padding: "14px 16px", gap: 12, borderBottom: "1px solid var(--border)" }}>
            <div className="seg">
              {BANDS.map((b) => <button key={b} className={band === b ? "on" : ""} onClick={() => setBand(b)}>
                {b !== "All" && <span className="dot" style={{ background: BAND_COLOR[b], marginRight: 6 }} />}{b}</button>)}
            </div>
            <label className="row small" style={{ gap: 6, cursor: "pointer" }}>
              <input type="checkbox" checked={onlyFlagged} onChange={(e) => setOnlyFlagged(e.target.checked)} />
              Only at or above the risk limit
            </label>
            <div className="row" style={{ marginLeft: "auto", position: "relative" }}>
              <Search size={15} className="muted" style={{ position: "absolute", left: 10 }} />
              <input className="input" placeholder={`Find ${ds.entity} ID`} value={q} onChange={(e) => setQ(e.target.value)} style={{ paddingLeft: 32, width: 200 }} />
            </div>
          </div>
          {loading && !data ? <SkeletonRows /> : !data?.rows?.length ? <Empty title="No matches">Try a different filter.</Empty> : (
            <div className="table-wrap">
              <div className="table-wrap"><table className="t">
                <thead><tr>
                  <th>{ds.entity} ID</th>{th("pd", "Chance of default")}<th>Risk band</th>
                  <th>Main reasons</th>{th("exposure", "Credit", true)}{th("amount_at_risk", "Limit × chance", true)}
                  {mode === "analyst" && <th>Data group</th>}
                </tr></thead>
                <tbody>
                  {data.rows.map((r: any) => (
                    <tr key={r.id} className="clickable" onClick={() => nav(`/customer/${r.id}`)}>
                      <td className="strong num">#{r.id}</td>
                      <td style={{ minWidth: 150 }}>
                        <div className="row"><span className="num strong" style={{ width: 48 }}>{pct(r.pd, 0)}</span>
                          <div style={{ flex: 1 }}><Meter value={r.pd} color={BAND_COLOR[r.band]} /></div></div>
                      </td>
                      <td><BandBadge band={r.band} /></td>
                      <td className="small" style={{ color: "var(--text-2)", maxWidth: 380 }}>{r.reasons.join(" · ") || "–"}</td>
                      <td className="r num">{money(r.exposure, cur)}</td>
                      <td className="r num">{money(r.amount_at_risk, cur)}</td>
                      {mode === "analyst" && <td className="small muted">{PARTITION_NAME[r.partition] || r.partition}</td>}
                    </tr>
                  ))}
                </tbody>
              </table></div>
            </div>
          )}
          {data && (
            <div className="pager">
              <span>{num(data.total)} {ds.entity_plural}</span>
              <span className="spacer" />
              <span>Page {page + 1} of {Math.max(1, Math.ceil(data.total / size))}</span>
              <button className="btn sm icon-btn" disabled={page === 0} onClick={() => setPage(page - 1)} aria-label="Previous"><ChevronLeft size={15} /></button>
              <button className="btn sm icon-btn" disabled={(page + 1) * size >= data.total} onClick={() => setPage(page + 1)} aria-label="Next"><ChevronRight size={15} /></button>
            </div>
          )}
        </Card>
      )}
    </>
  );
}
