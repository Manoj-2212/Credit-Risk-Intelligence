import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ChevronLeft, ChevronRight, Download, Search } from "lucide-react";
import NeedsRun from "../components/NeedsRun";
import { BandBadge, Card, Loading, SkeletonRows, num, PageHead, pct, useApp, useDs } from "../lib";

function cell(k: string, v: any) {
  if (v === null || v === undefined) return <span className="muted">–</span>;
  if (k === "risk_band") return <BandBadge band={v} />;
  if (k === "pd") return <span className="strong">{pct(v)}</span>;
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "number") return Number.isInteger(v) ? num(v) : v.toFixed(3);
  return String(v);
}

export default function Browse() {
  const { ds, key } = useApp();
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<string | null>(null);
  const [desc, setDesc] = useState(false);
  const [page, setPage] = useState(0);
  const size = 30;
  useEffect(() => { const t = setTimeout(() => setQuery(q), 300); return () => clearTimeout(t); }, [q]);
  useEffect(() => { setPage(0); }, [query, sort, desc, key]);
  const params = new URLSearchParams({ offset: String(page * size), limit: String(size), desc: String(desc) });
  if (sort) params.set("sort", sort);
  if (query) params.set("q", query);
  const { data, loading } = useDs<any>(`/data?${params}`);
  if (!ds) return <Loading />;
  return (
    <>
      <PageHead eyebrow={ds.name} title="Browse data"
        sub={`Every ${ds.entity} with the values the models used and its score. Values cannot be edited here, so results always match the data that was loaded; to correct data, upload a corrected file.`}
        actions={<a className="btn" href={`/api/datasets/${key}/export/data.csv`}><Download size={15} />Export CSV</a>} />
      <NeedsRun stages={["explain"]} what="the data browser" />
      {data?.available && (
        <Card flush>
          <div className="row" style={{ padding: "12px 16px", borderBottom: "1px solid var(--border)" }}>
            <div className="row" style={{ position: "relative" }}>
              <Search size={15} className="muted" style={{ position: "absolute", left: 10 }} />
              <input className="input" placeholder="Find ID" value={q} onChange={(e) => setQ(e.target.value)} style={{ paddingLeft: 32, width: 200 }} />
            </div>
            <span className="small muted" style={{ marginLeft: "auto" }}>Click a column to sort, a row to open the customer</span>
          </div>
          {loading ? <SkeletonRows /> : (
            <div className="table-wrap" style={{ maxHeight: 640 }}>
              <div className="table-wrap"><table className="t">
                <thead><tr>{data.columns.map((c: any) => (
                  <th key={c.key} className="sortable" onClick={() => { if (sort === c.key) setDesc(!desc); else { setSort(c.key); setDesc(false); } }}>
                    {c.label}{sort === c.key ? (desc ? " ↓" : " ↑") : ""}</th>))}</tr></thead>
                <tbody>
                  {data.rows.map((r: any) => (
                    <tr key={r.entity_id} className="clickable" onClick={() => nav(`/customer/${r.entity_id}`)}>
                      {data.columns.map((c: any) => <td key={c.key} className="small num" style={{ whiteSpace: "nowrap" }}>{cell(c.key, r[c.key])}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table></div>
            </div>
          )}
          <div className="pager">
            <span>{num(data.total)} rows · {data.columns.length} columns</span><span className="spacer" />
            <span>Page {page + 1} of {Math.max(1, Math.ceil(data.total / size))}</span>
            <button className="btn sm icon-btn" disabled={page === 0} onClick={() => setPage(page - 1)} aria-label="Previous"><ChevronLeft size={15} /></button>
            <button className="btn sm icon-btn" disabled={(page + 1) * size >= data.total} onClick={() => setPage(page + 1)} aria-label="Next"><ChevronRight size={15} /></button>
          </div>
        </Card>
      )}
    </>
  );
}
