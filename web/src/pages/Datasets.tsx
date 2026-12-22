import { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, CheckCircle2, Database, FileUp, Info, Loader2, Play, Trash2, XCircle } from "lucide-react";
import { api, Badge, Card, num, PageHead, pct, postJson, useApp } from "../lib";

const SEV: Record<string, [string, any]> = {
  error: ["bad", XCircle], warning: ["warn", AlertTriangle], pass: ["good", CheckCircle2], info: ["info", Info],
};

function DatasetList() {
  const { datasets, key, setKey, startRun, refreshDatasets, job, readOnly } = useApp();
  const nav = useNavigate();
  const [confirm, setConfirm] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  return (
    <div className="grid g-3">
      {datasets.map((d) => {
        const running = job?.dataset === d.key && job.state === "running";
        return (
          <div key={d.key} className="card" style={d.key === key ? { borderColor: "var(--accent)", boxShadow: "0 0 0 3px var(--accent-soft)" } : undefined}>
            <div className="row"><Database size={16} className="muted" /><span className="strong">{d.name}</span>
              <span style={{ marginLeft: "auto" }}><Badge tone={d.kind === "uploaded" ? "info" : "neutral"}>{d.kind === "uploaded" ? "Uploaded" : "Built-in"}</Badge></span></div>
            <div className="small muted" style={{ marginTop: 4, minHeight: 20 }}>{d.description || d.source_file || "–"}</div>
            <div className="row small" style={{ marginTop: 10 }}>
              <span className="muted">{num(d.rows)} rows</span>
              <span className="muted">·</span>
              {d.ready ? <Badge tone="good">Ready</Badge> : <Badge tone="warn">{d.stages_done} of {d.stages_total} steps</Badge>}
              {d.model && <span className="muted">· limit {pct(d.model.risk_limit)}</span>}
            </div>
            {running && <div className="small" style={{ marginTop: 8 }}><Loader2 size={12} className="spin" /> {job!.labels[job!.current]}</div>}
            <div className="row wrap" style={{ marginTop: 14, gap: 8 }}>
              {d.key !== key ? <button className="btn sm primary" onClick={() => { setKey(d.key); nav("/"); }}>Open</button>
                : <Badge tone="info">Currently open</Badge>}
              {!readOnly && <button className="btn sm" disabled={!!running} onClick={() => { setKey(d.key); startRun(d.key).catch((e) => setErr(e.message)); }}><Play size={13} />{d.ready ? "Run again" : "Run all analyses"}</button>}
              {d.kind === "uploaded" && (confirm === d.key ? (
                <>
                  <button className="btn sm danger" onClick={async () => {
                    try { await api(`/api/datasets/${d.key}`, { method: "DELETE" }); setConfirm(null); refreshDatasets(); }
                    catch (e: any) { setErr(e.message); }
                  }}><Trash2 size={13} />Delete tables and results</button>
                  <button className="btn sm ghost" onClick={() => setConfirm(null)}>Cancel</button>
                </>
              ) : <button className="btn sm ghost danger" onClick={() => setConfirm(d.key)}><Trash2 size={13} />Delete</button>)}
            </div>
          </div>
        );
      })}
      {err && <p className="small" style={{ color: "var(--bad)" }}>{err}</p>}
    </div>
  );
}

type Inspect = any;

function UploadWizard() {
  const { refreshDatasets, setKey, watchJob } = useApp();
  const nav = useNavigate();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [token, setToken] = useState<string | null>(null);
  const [fileName, setFileName] = useState("");
  const [opts, setOpts] = useState({ header: "auto", delimiter: "auto", sheet: "" });
  const [ins, setIns] = useState<Inspect | null>(null);
  const [roles, setRoles] = useState<Record<string, string>>({});
  const [outcome, setOutcome] = useState("");
  const [pos, setPos] = useState<string[]>([]);
  const [neg, setNeg] = useState<string[]>([]);
  const [biz, setBiz] = useState<Record<string, string | null>>({});
  const [meta, setMeta] = useState({ name: "", entity_label: "loan", currency: "", description: "" });
  const [findings, setFindings] = useState<any[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const inspect = async (tok: string, o = opts) => {
    setBusy("Reading the file…"); setErr(null); setFindings(null);
    try {
      const fd = new FormData();
      fd.set("header", o.header); fd.set("delimiter", o.delimiter); if (o.sheet) fd.set("sheet", o.sheet);
      const r = await api<Inspect>(`/api/uploads/${tok}/inspect`, { method: "POST", body: fd });
      setIns(r);
      const s = r.suggestion;
      setRoles(s.roles); setOutcome(s.outcome || ""); setPos(s.positive); setNeg(s.negative); setBiz(s.business);
      setMeta((m) => ({ ...m, name: m.name || r.suggested_name }));
    } catch (e: any) { setErr(e.message); setIns(null); }
    setBusy(null);
  };

  const send = async (f: File) => {
    setBusy("Uploading…"); setErr(null); setIns(null); setFileName(f.name);
    const fd = new FormData(); fd.set("file", f);
    try {
      const r = await api<any>("/api/uploads", { method: "POST", body: fd });
      setToken(r.token);
      const o = { header: "auto", delimiter: "auto", sheet: "" };
      setOpts(o);
      await inspect(r.token, o);
    } catch (e: any) { setErr(e.message); setBusy(null); }
  };

  const mapping = () => ({ ...opts, sheet: opts.sheet || null, ...meta, roles: { ...roles, ...(outcome ? { [outcome]: "outcome" } : {}) },
    outcome, positive: pos, negative: neg, business: biz });

  const check = async () => {
    setBusy("Checking the mapping…");
    try { const r = await postJson(`/api/uploads/${token}/validate`, mapping()); setFindings(r.findings); }
    catch (e: any) { setErr(e.message); }
    setBusy(null);
  };

  const save = async () => {
    setBusy("Loading into PostgreSQL…"); setErr(null);
    try {
      const r = await postJson(`/api/uploads/${token}/save`, mapping());
      refreshDatasets(); setKey(r.key); watchJob(r.job);
      nav("/portfolio");
    } catch (e: any) {
      setErr(e.message);
      if (e.body?.findings) setFindings(e.body.findings);
    }
    setBusy(null);
  };

  const toggle = (v: string) => {
    if (pos.includes(v)) { setPos(pos.filter((x) => x !== v)); setNeg([...neg, v]); }
    else if (neg.includes(v)) { setNeg(neg.filter((x) => x !== v)); }
    else setPos([...pos, v]);
  };

  const counts = outcome && ins ? ins.value_counts[outcome] || [] : [];
  const nPos = counts.filter((c: any) => pos.includes(c.value)).reduce((a: number, c: any) => a + c.count, 0);
  const nNeg = counts.filter((c: any) => neg.includes(c.value)).reduce((a: number, c: any) => a + c.count, 0);
  const blocking = findings?.some((f) => f.severity === "error");

  return (
    <Card title="Upload a dataset" sub="CSV, text (.txt .tsv .data .dat) or Excel (.xlsx .xls). Each row is one customer or loan with a known outcome.">
      {!ins && (
        <div className={`drop ${over ? "over" : ""}`} onClick={() => input.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); const f = e.dataTransfer.files[0]; if (f) send(f); }}>
          <FileUp size={28} className="muted" />
          <div className="strong" style={{ marginTop: 8 }}>Drop a file here or click to choose</div>
          <div className="small muted">Up to 200 MB. Nothing is saved until you confirm the mapping.</div>
          <input ref={input} type="file" hidden accept=".csv,.txt,.tsv,.data,.dat,.xlsx,.xls,.xlsm" onChange={(e) => e.target.files?.[0] && send(e.target.files[0])} />
        </div>
      )}
      {busy && <p className="row small"><Loader2 size={14} className="spin" />{busy}</p>}
      {err && <div className="callout bad" style={{ marginTop: 12 }}><div><h4>{fileName}</h4><p>{err}</p></div></div>}
      {token && (err || ins) && (
        <div className="row wrap" style={{ marginTop: 14, gap: 12 }}>
          <div className="field"><label>Column names</label>
            <select className="select" value={opts.header} onChange={(e) => { const o = { ...opts, header: e.target.value }; setOpts(o); inspect(token, o); }}>
              <option value="auto">Detect automatically</option><option value="first">In the first row</option>
              <option value="second">In the second row</option><option value="none">No column names</option>
            </select></div>
          <div className="field"><label>Values separated by</label>
            <select className="select" value={opts.delimiter} onChange={(e) => { const o = { ...opts, delimiter: e.target.value }; setOpts(o); inspect(token, o); }}>
              <option value="auto">Detect automatically</option><option value="comma">Comma</option><option value="semicolon">Semicolon</option>
              <option value="tab">Tab</option><option value="pipe">Pipe |</option><option value="space">Spaces</option>
            </select></div>
          {ins?.info?.sheets?.length > 1 && (
            <div className="field"><label>Sheet</label>
              <select className="select" value={opts.sheet || ins.info.sheet} onChange={(e) => { const o = { ...opts, sheet: e.target.value }; setOpts(o); inspect(token, o); }}>
                {ins.info.sheets.map((s: string) => <option key={s}>{s}</option>)}
              </select></div>
          )}
          <button className="btn ghost" style={{ alignSelf: "flex-end" }} onClick={() => { setToken(null); setIns(null); setErr(null); setFindings(null); setMeta({ name: "", entity_label: "loan", currency: "", description: "" }); }}>Choose another file</button>
        </div>
      )}
      {ins && (
        <>
          <div className="callout accent" style={{ marginTop: 14 }}>
            <div><h4>{fileName}: {num(ins.info.rows)} rows, {ins.info.columns} columns</h4>
              <p className="small">{ins.info.header_note || (ins.info.header_row ? `Column names read from row ${ins.info.header_row}.` : "No column names; columns are numbered.")}
                {ins.info.delimiter ? ` Separator: ${ins.info.delimiter === "\t" ? "tab" : ins.info.delimiter}.` : ""} Check the preview below looks right.</p></div>
          </div>
          <div className="table-wrap mt" style={{ maxHeight: 230, border: "1px solid var(--border)", borderRadius: 10 }}>
            <div className="table-wrap"><table className="t">
              <thead><tr>{Object.keys(ins.preview[0] || {}).map((c) => <th key={c}>{c}</th>)}</tr></thead>
              <tbody>{ins.preview.slice(0, 6).map((r: any, i: number) => <tr key={i}>{Object.values(r).map((v: any, j) => <td key={j} className="small">{v === null ? "" : String(v)}</td>)}</tr>)}</tbody>
            </table></div>
          </div>

          <h3 style={{ fontSize: 15, margin: "22px 0 8px" }}>1. Which column is the outcome?</h3>
          <div className="row wrap" style={{ gap: 12, alignItems: "flex-end" }}>
            <div className="field"><label>Outcome column</label>
              <select className="select" value={outcome} onChange={(e) => {
                const c = e.target.value; setOutcome(c);
                setRoles((r) => { const n = { ...r }; Object.keys(n).forEach((k) => { if (n[k] === "outcome") n[k] = "exclude"; }); if (c) n[c] = "outcome"; return n; });
                setPos([]); setNeg([]); setFindings(null);
              }}>
                <option value="">Choose…</option>
                {Object.keys(ins.value_counts).map((c) => <option key={c}>{c}</option>)}
              </select></div>
            <div className="small muted" style={{ maxWidth: 520 }}>Only columns with 12 or fewer distinct values are listed.</div>
          </div>
          {outcome && (
            <>
              <p className="small" style={{ margin: "12px 0 6px" }}>Click each value to mark it: <span className="chip-check pos">Default</span> <span className="chip-check neg">Repaid</span> <span className="chip-check">Unknown, left out</span></p>
              <div className="row wrap" style={{ gap: 8 }}>
                {counts.map((c: any) => (
                  <button key={c.value} className={`chip-check ${pos.includes(c.value) ? "pos" : neg.includes(c.value) ? "neg" : ""}`} onClick={() => { toggle(c.value); setFindings(null); }}>
                    <b>{c.value}</b> <span className="num">{num(c.count)} rows</span>
                  </button>
                ))}
              </div>
              {nPos + nNeg > 0 && (
                <p className="small" style={{ marginTop: 10 }}>This gives a default rate of <b>{pct(nPos / (nPos + nNeg))}</b> ({num(nPos)} defaults, {num(nNeg)} repaid).
                  {nPos > nNeg && <span style={{ color: "var(--warn)" }}> More than half would be defaults. Check the values are not the wrong way round.</span>}</p>
              )}
            </>
          )}

          <h3 style={{ fontSize: 15, margin: "22px 0 8px" }}>2. How should each column be used?</h3>
          <div className="table-wrap" style={{ maxHeight: 380, border: "1px solid var(--border)", borderRadius: 10 }}>
            <div className="table-wrap"><table className="t">
              <thead><tr><th>Column</th><th>Looks like</th><th>Missing</th><th>Use as</th></tr></thead>
              <tbody>
                {ins.profile.map((p: any) => (
                  <tr key={p.column}>
                    <td className="strong small">{p.column}</td>
                    <td className="small muted">{p.detected}{p.distinct !== undefined ? ` · ${num(p.distinct)} values` : ""}</td>
                    <td className="small num">{pct(p.missing_share, 0)}</td>
                    <td>{p.column === outcome ? <Badge tone="info">Outcome</Badge> : (
                      <select className="select" style={{ height: 30 }} value={roles[p.column] || "exclude"} onChange={(e) => { setRoles({ ...roles, [p.column]: e.target.value }); setFindings(null); }}>
                        {ins.roles.filter((r: string) => r !== "outcome").map((r: string) => <option key={r} value={r}>{ins.role_labels[r]}</option>)}
                      </select>)}</td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          </div>

          <h3 style={{ fontSize: 15, margin: "22px 0 8px" }}>3. Business fields and name</h3>
          <div className="grid g-3" style={{ gap: 12 }}>
            {Object.entries(ins.business_fields).map(([k, label]: any) => (
              <div key={k} className="field"><label>{label}</label>
                <select className="select" value={biz[k] || ""} onChange={(e) => setBiz({ ...biz, [k]: e.target.value || null })}>
                  <option value="">Not in this file</option>
                  {ins.profile.map((p: any) => <option key={p.column}>{p.column}</option>)}
                </select></div>
            ))}
            <div className="field"><label>Dataset name</label><input className="input" value={meta.name} onChange={(e) => setMeta({ ...meta, name: e.target.value })} /></div>
            <div className="field"><label>Each row is a</label>
              <select className="select" value={meta.entity_label} onChange={(e) => setMeta({ ...meta, entity_label: e.target.value })}>
                {["loan", "account", "customer", "application"].map((x) => <option key={x}>{x}</option>)}</select></div>
            <div className="field"><label>Currency (optional)</label><input className="input" placeholder="e.g. INR" value={meta.currency} onChange={(e) => setMeta({ ...meta, currency: e.target.value })} /></div>
          </div>

          <div className="row" style={{ marginTop: 22, gap: 10 }}>
            <button className="btn" onClick={check} disabled={!!busy || !outcome}>Check mapping</button>
            <button className="btn primary" onClick={save} disabled={!!busy || !outcome || !findings || blocking}><Play size={14} />Load and run all analyses</button>
            {!findings && <span className="small muted">Check the mapping first.</span>}
          </div>
          {findings && (
            <div className="stack mt">
              {findings.filter((f) => f.severity !== "pass").length === 0 && <div className="callout accent"><div><h4>No problems found</h4><p className="small">You can load the data.</p></div></div>}
              {findings.filter((f) => f.severity !== "pass").map((f, i) => {
                const [tone, Icon] = SEV[f.severity] || SEV.info;
                return (
                  <div key={i} className="row" style={{ alignItems: "flex-start", gap: 10 }}>
                    <Icon size={16} style={{ color: `var(--${tone})`, marginTop: 2, flex: "none" }} />
                    <div className="small"><b>{f.title}</b>{f.column ? ` (${f.column})` : ""}. {f.detail} {f.treatment && <span className="muted">{f.treatment}.</span>}</div>
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}
    </Card>
  );
}

export default function Datasets() {
  const { readOnly } = useApp();
  return (
    <>
      <PageHead title="Datasets and uploads" sub="Switch between datasets, run the analyses, or add your own data. Every dataset gets the same checks, split, models and reports." />
      <DatasetList />
      <div className="mt-l">{readOnly ? (
        <Card title="Upload a dataset" sub="Not available in this online copy.">
          <p className="small">This online copy is view-only: you can explore every page, but not upload data or run the analyses again.
            Both work when the app runs on your own computer.</p>
        </Card>
      ) : <UploadWizard />}</div>
    </>
  );
}
