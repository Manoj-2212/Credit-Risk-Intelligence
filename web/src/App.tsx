import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { BrowserRouter, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import {
  Activity, AlertTriangle, BarChart3, Bell, Boxes, CheckCircle2, Database, FileText, FlaskConical, Gauge,
  LayoutDashboard, ListChecks, Loader2, Moon, PanelLeftClose, PanelLeftOpen, Play, Scale, Search, ShieldCheck,
  SlidersHorizontal, Sun, Table2, TrendingUp, Upload, User, Users,
} from "lucide-react";
import { api, AppProvider, useApp, withArticle, type Mode } from "./lib";
import Portfolio from "./pages/Portfolio";
import Watchlist from "./pages/Watchlist";
import Customer from "./pages/Customer";
import Simulator from "./pages/Simulator";
import Alerts from "./pages/Alerts";
import Reports from "./pages/Reports";
import Groups from "./pages/Groups";
import Drivers from "./pages/Drivers";
import Datasets from "./pages/Datasets";
import Browse from "./pages/Browse";
import Models from "./pages/Models";
import Validation from "./pages/Validation";
import Statistics from "./pages/Statistics";
import DataHealth from "./pages/DataHealth";
import Monitoring from "./pages/Monitoring";
import Fairness from "./pages/Fairness";
import Trust from "./pages/Trust";

type NavItem = { to: string; label: string; icon: ReactNode };
const NAV: Record<Mode, { group: string; items: NavItem[] }[]> = {
  business: [
    { group: "Overview", items: [
      { to: "/portfolio", label: "Portfolio", icon: <LayoutDashboard size={17} /> },
      { to: "/watchlist", label: "Watchlist", icon: <ListChecks size={17} /> },
      { to: "/customer", label: "Customer lookup", icon: <Search size={17} /> },
      { to: "/alerts", label: "Alerts", icon: <Bell size={17} /> },
    ] },
    { group: "Understand risk", items: [
      { to: "/groups", label: "Customer groups", icon: <Users size={17} /> },
      { to: "/drivers", label: "Risk drivers", icon: <TrendingUp size={17} /> },
      { to: "/simulator", label: "Risk limit simulator", icon: <SlidersHorizontal size={17} /> },
      { to: "/trust", label: "Trust and fairness", icon: <Scale size={17} /> },
    ] },
    { group: "Data", items: [
      { to: "/reports", label: "Reports and exports", icon: <FileText size={17} /> },
      { to: "/datasets", label: "Datasets and uploads", icon: <Upload size={17} /> },
      { to: "/data", label: "Browse data", icon: <Table2 size={17} /> },
    ] },
  ],
  analyst: [
    { group: "Models", items: [
      { to: "/analyst/models", label: "Model comparison", icon: <BarChart3 size={17} /> },
      { to: "/analyst/validation", label: "Validation and leakage", icon: <ShieldCheck size={17} /> },
      { to: "/analyst/monitoring", label: "Monitoring and stress", icon: <Activity size={17} /> },
      { to: "/analyst/fairness", label: "Fairness checks", icon: <Scale size={17} /> },
    ] },
    { group: "Analysis", items: [
      { to: "/analyst/statistics", label: "Factor statistics", icon: <FlaskConical size={17} /> },
      { to: "/drivers", label: "Risk drivers", icon: <TrendingUp size={17} /> },
      { to: "/groups", label: "Customer groups", icon: <Users size={17} /> },
      { to: "/customer", label: "Customer explanation", icon: <Search size={17} /> },
      { to: "/simulator", label: "Risk limit", icon: <Gauge size={17} /> },
    ] },
    { group: "Data", items: [
      { to: "/analyst/data-health", label: "Data health", icon: <Database size={17} /> },
      { to: "/datasets", label: "Datasets and uploads", icon: <Upload size={17} /> },
      { to: "/data", label: "Browse data", icon: <Table2 size={17} /> },
      { to: "/reports", label: "Exports", icon: <FileText size={17} /> },
    ] },
  ],
};

function Sidebar({ collapsed, onToggle }: { collapsed: boolean; onToggle: () => void }) {
  const { mode, setMode, ds } = useApp();
  const navigate = useNavigate();
  const switchMode = (m: Mode) => {
    setMode(m);
    navigate(m === "analyst" ? "/analyst/models" : "/portfolio");
  };
  return (
    <aside className="side">
      <div className="brand">
        <div className="brand-mark"><Boxes size={18} /></div>
        {!collapsed && <div><div className="brand-name">Credit Risk Intelligence</div><div className="brand-sub">Predictive analytics platform</div></div>}
      </div>
      {collapsed ? (
        <button className="mode-mini" title={`Switch to ${mode === "business" ? "Analyst" : "Business"} mode`}
          onClick={() => switchMode(mode === "business" ? "analyst" : "business")}>{mode === "business" ? "B" : "A"}</button>
      ) : (
        <div className="mode-switch" role="tablist" aria-label="Mode">
          <button className={mode === "business" ? "on" : ""} onClick={() => switchMode("business")}>Business</button>
          <button className={mode === "analyst" ? "on" : ""} onClick={() => switchMode("analyst")}>Analyst</button>
        </div>
      )}
      <nav className="nav">
        {NAV[mode].map((g) => (
          <div key={g.group}>
            {collapsed ? <div className="nav-sep" /> : <div className="nav-group">{g.group}</div>}
            {g.items.map((i) => <NavLink key={i.to} to={i.to} title={collapsed ? i.label : undefined}>{i.icon}{!collapsed && i.label}</NavLink>)}
          </div>
        ))}
      </nav>
      <div className="side-foot">
        {!collapsed && <div className="foot-text">{mode === "business"
          ? "Plain-language answers and actions for credit managers."
          : "Evidence behind every number: validation, statistics and model checks."}
          {ds?.model && <div style={{ marginTop: 8 }}>Model <b>{ds.model.sha256.slice(0, 10)}…</b></div>}</div>}
        <button className="collapse-btn" onClick={onToggle} title={collapsed ? "Expand sidebar" : "Collapse sidebar"} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
          {collapsed ? <PanelLeftOpen size={16} /> : <><PanelLeftClose size={16} />Collapse</>}
        </button>
      </div>
    </aside>
  );
}

type Cmd = { label: string; hint: string; to: string; icon: ReactNode; mode?: Mode };

function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { ds, setMode, datasets, setKey } = useApp();
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { if (open) { setQ(""); setSel(0); setTimeout(() => input.current?.focus(), 0); } }, [open]);
  const items = useMemo<Cmd[]>(() => {
    const out: Cmd[] = [];
    const t = q.trim();
    if (/^\d+$/.test(t)) out.push({ label: `Open ${ds?.entity || "customer"} #${t}`, hint: "Customer", to: `/customer/${t}`, icon: <User size={16} /> });
    const seen = new Set<string>();
    (["business", "analyst"] as Mode[]).forEach((m) => NAV[m].forEach((g) => g.items.forEach((i) => {
      if (seen.has(i.to)) return;
      seen.add(i.to);
      out.push({ label: i.label, hint: m === "business" ? `Business · ${g.group}` : `Analyst · ${g.group}`, to: i.to, icon: i.icon,
        mode: i.to.startsWith("/analyst") ? "analyst" : m === "business" ? "business" : undefined });
    })));
    datasets.forEach((d) => out.push({ label: `Switch to ${d.name}`, hint: "Dataset", to: `dataset:${d.key}`, icon: <Database size={16} /> }));
    const words = t.toLowerCase().split(/\s+/).filter(Boolean);
    return out.filter((c) => /^\d+$/.test(t) ? c.to.startsWith("/customer/") || words.every((w) => c.label.toLowerCase().includes(w))
      : words.every((w) => (c.label + " " + c.hint).toLowerCase().includes(w))).slice(0, 9);
  }, [q, ds, datasets]);
  if (!open) return null;
  const go = (c: Cmd) => {
    if (c.to.startsWith("dataset:")) setKey(c.to.slice(8));
    else { if (c.mode) setMode(c.mode); navigate(c.to); }
    onClose();
  };
  return (
    <div className="palette-back" onMouseDown={onClose}>
      <div className="palette" role="dialog" aria-label="Quick search" onMouseDown={(e) => e.stopPropagation()}>
        <div className="palette-in">
          <Search size={17} className="muted" />
          <input ref={input} value={q} placeholder={`Search pages, datasets, or type ${withArticle(ds?.entity || "customer")} ID…`}
            onChange={(e) => { setQ(e.target.value); setSel(0); }}
            onKeyDown={(e) => {
              if (e.key === "Escape") onClose();
              else if (e.key === "ArrowDown") { e.preventDefault(); setSel((x) => Math.min(x + 1, items.length - 1)); }
              else if (e.key === "ArrowUp") { e.preventDefault(); setSel((x) => Math.max(x - 1, 0)); }
              else if (e.key === "Enter" && items[sel]) go(items[sel]);
            }} />
          <kbd>Esc</kbd>
        </div>
        <ul className="palette-list">
          {items.map((c, i) => (
            <li key={c.to} className={i === sel ? "on" : ""} onMouseEnter={() => setSel(i)} onClick={() => go(c)}>
              <span className="pi">{c.icon}</span><span className="strong">{c.label}</span><span className="small muted" style={{ marginLeft: "auto" }}>{c.hint}</span>
            </li>
          ))}
          {!items.length && <li className="muted">No matches</li>}
        </ul>
      </div>
    </div>
  );
}

function RunStatus() {
  const { job, ds, startRun } = useApp();
  const [err, setErr] = useState<string | null>(null);
  if (job && job.dataset === ds?.key && job.state === "running") {
    return <span className="badge info"><Loader2 size={12} className="spin" />Step {job.current + 1} of {job.steps.length}: {job.labels[job.current]}</span>;
  }
  if (!ds) return null;
  if (ds.ready) return <span className="badge good"><CheckCircle2 size={12} />All analyses up to date</span>;
  return (
    <span className="row">
      <span className="badge warn"><AlertTriangle size={12} />{ds.stages_done} of {ds.stages_total} steps complete</span>
      <button className="btn sm primary" onClick={() => startRun().catch((e) => setErr(e.message))}><Play size={13} />Run all analyses</button>
      {err && <span className="small" style={{ color: "var(--bad)" }}>{err}</span>}
    </span>
  );
}

function ModelChip() {
  const { ds, mode } = useApp();
  if (!ds?.model) return null;
  const when = ds.stages?.monitoring?.updated_at || ds.stages?.models?.updated_at;
  return (
    <span className="small muted row model-chip" style={{ gap: 6, whiteSpace: "nowrap" }} title={`Model bundle ${ds.model.sha256}`}>
      <ShieldCheck size={14} />
      {mode === "analyst" ? ds.model.primary_name[1] : ds.model.primary_name[0]} · limit {(ds.model.risk_limit * 100).toFixed(1)}%
      {when && <> · updated {new Date(when).toLocaleDateString(undefined, { day: "numeric", month: "short" })}</>}
    </span>
  );
}

function Topbar({ onSearch }: { onSearch: () => void }) {
  const { datasets, key, setKey, theme, setTheme, ds } = useApp();
  const mac = typeof navigator !== "undefined" && /Mac/.test(navigator.platform);
  return (
    <header className="topbar">
      <Database size={16} className="muted" />
      <select className="select" value={key} onChange={(e) => setKey(e.target.value)} aria-label="Dataset" style={{ maxWidth: 340 }}>
        {datasets.map((d) => <option key={d.key} value={d.key}>{d.name}{d.kind === "uploaded" ? " (uploaded)" : ""}</option>)}
      </select>
      <RunStatus />
      {ds?.source_kind === "synthetic" && <span className="badge warn" title="Generated data in the source layout, for development only"><AlertTriangle size={12} />Synthetic data: not real results</span>}
      <div className="spacer" />
      <ModelChip />
      <button className="search-btn" onClick={onSearch} aria-label="Quick search">
        <Search size={15} /><span>Search</span><kbd>{mac ? "⌘" : "Ctrl"} K</kbd>
      </button>
      <button className="btn icon-btn" title={theme === "dark" ? "Light theme" : "Dark theme"} aria-label="Toggle theme"
        onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>
        {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
      </button>
    </header>
  );
}

function JobBanner() {
  const { job, ds } = useApp();
  if (!job || job.dataset !== ds?.key || job.state !== "failed") return null;
  return (
    <div className="callout bad" style={{ marginBottom: 20 }}>
      <div className="ic" style={{ color: "var(--bad)" }}><AlertTriangle size={18} /></div>
      <div><h4>The analysis run stopped at “{job.labels[job.current]}”</h4><p>{job.error} Steps before it were saved.</p></div>
    </div>
  );
}

function ScrollTop() {
  const { pathname } = useLocation();
  useEffect(() => { window.scrollTo(0, 0); }, [pathname]);
  return null;
}

function Shell() {
  const { mode } = useApp();
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("cri.side") === "collapsed");
  const [palette, setPalette] = useState(false);
  const toggle = () => setCollapsed((c) => { localStorage.setItem("cri.side", c ? "open" : "collapsed"); return !c; });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((p) => !p); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <div className={`shell ${collapsed ? "collapsed" : ""}`}>
      <Sidebar collapsed={collapsed} onToggle={toggle} />
      <CommandPalette open={palette} onClose={() => setPalette(false)} />
      <div className="main">
        <Topbar onSearch={() => setPalette(true)} />
        <main className="content">
          <ScrollTop />
          <JobBanner />
          <Routes>
            <Route path="/" element={<Navigate to={mode === "analyst" ? "/analyst/models" : "/portfolio"} replace />} />
            <Route path="/portfolio" element={<Portfolio />} />
            <Route path="/watchlist" element={<Watchlist />} />
            <Route path="/customer" element={<Customer />} />
            <Route path="/customer/:id" element={<Customer />} />
            <Route path="/simulator" element={<Simulator />} />
            <Route path="/alerts" element={<Alerts />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="/groups" element={<Groups />} />
            <Route path="/drivers" element={<Drivers />} />
            <Route path="/datasets" element={<Datasets />} />
            <Route path="/data" element={<Browse />} />
            <Route path="/analyst/models" element={<Models />} />
            <Route path="/analyst/validation" element={<Validation />} />
            <Route path="/analyst/statistics" element={<Statistics />} />
            <Route path="/analyst/data-health" element={<DataHealth />} />
            <Route path="/analyst/monitoring" element={<Monitoring />} />
            <Route path="/analyst/fairness" element={<Fairness />} />
            <Route path="/trust" element={<Trust />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </div>
    </div>
  );
}

function Login({ onDone }: { onDone: () => void }) {
  const [pw, setPw] = useState("");
  const [err, setErr] = useState<string | null>(null);
  return (
    <div className="login">
      <form className="card" onSubmit={async (e) => {
        e.preventDefault();
        try { await api("/api/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ password: pw }) }); onDone(); }
        catch (x: any) { setErr(x.message); }
      }}>
        <div className="brand" style={{ padding: "0 0 16px" }}>
          <div className="brand-mark"><Boxes size={18} /></div>
          <div><div className="strong">Credit Risk Intelligence</div><div className="small muted">Sign in to continue</div></div>
        </div>
        <div className="field"><label htmlFor="pw">Password</label>
          <input id="pw" className="input" type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoFocus /></div>
        {err && <p className="small" style={{ color: "var(--bad)" }}>{err}</p>}
        <button className="btn primary" style={{ marginTop: 14, width: "100%", justifyContent: "center" }}>Sign in</button>
      </form>
    </div>
  );
}

export default function App() {
  const [auth, setAuth] = useState<"checking" | "ok" | "needed">("checking");
  useEffect(() => {
    api("/api/session").then(() => setAuth("ok")).catch((e) => setAuth(e.status === 401 ? "needed" : "ok"));
    const onAuth = () => setAuth("needed");
    window.addEventListener("cri-auth", onAuth);
    return () => window.removeEventListener("cri-auth", onAuth);
  }, []);
  if (auth === "checking") return null;
  if (auth === "needed") return <Login onDone={() => window.location.reload()} />;
  return (
    <AppProvider>
      <BrowserRouter><Shell /></BrowserRouter>
    </AppProvider>
  );
}
