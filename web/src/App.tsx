import { useEffect, useState, type ReactNode } from "react";
import { BrowserRouter, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import {
  Activity, AlertTriangle, BarChart3, Bell, Boxes, CheckCircle2, Database, FileText, FlaskConical, Gauge,
  LayoutDashboard, ListChecks, Loader2, Moon, Play, Search, ShieldCheck, SlidersHorizontal, Sun, Table2,
  TrendingUp, Upload, Users,
} from "lucide-react";
import { api, AppProvider, useApp, type Mode } from "./lib";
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

function Sidebar() {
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
        <div><div className="brand-name">Credit Risk Intelligence</div><div className="brand-sub">Predictive analytics platform</div></div>
      </div>
      <div className="mode-switch" role="tablist" aria-label="Mode">
        <button className={mode === "business" ? "on" : ""} onClick={() => switchMode("business")}>Business</button>
        <button className={mode === "analyst" ? "on" : ""} onClick={() => switchMode("analyst")}>Analyst</button>
      </div>
      <nav className="nav">
        {NAV[mode].map((g) => (
          <div key={g.group}>
            <div className="nav-group">{g.group}</div>
            {g.items.map((i) => <NavLink key={i.to} to={i.to}>{i.icon}{i.label}</NavLink>)}
          </div>
        ))}
      </nav>
      <div className="side-foot">
        {mode === "business"
          ? <>Plain-language answers and actions for credit managers.</>
          : <>Evidence behind every number: validation, statistics and model checks.</>}
        {ds?.model && <div style={{ marginTop: 8 }}>Model <b>{ds.model.sha256.slice(0, 10)}…</b></div>}
      </div>
    </aside>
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
    <span className="small muted row" style={{ gap: 6 }} title={`Model bundle ${ds.model.sha256}`}>
      <ShieldCheck size={14} />
      {mode === "analyst" ? ds.model.primary_name[1] : ds.model.primary_name[0]} · limit {(ds.model.risk_limit * 100).toFixed(1)}%
      {when && <> · updated {new Date(when).toLocaleDateString(undefined, { day: "numeric", month: "short" })}</>}
    </span>
  );
}

function Topbar() {
  const { datasets, key, setKey, theme, setTheme } = useApp();
  return (
    <header className="topbar">
      <Database size={16} className="muted" />
      <select className="select" value={key} onChange={(e) => setKey(e.target.value)} aria-label="Dataset" style={{ maxWidth: 340 }}>
        {datasets.map((d) => <option key={d.key} value={d.key}>{d.name}{d.kind === "uploaded" ? " (uploaded)" : ""}</option>)}
      </select>
      <RunStatus />
      <div className="spacer" />
      <ModelChip />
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
  return (
    <div className="shell">
      <Sidebar />
      <div className="main">
        <Topbar />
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
