import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { AlertTriangle, Inbox, Loader2 } from "lucide-react";

// ---------------------------------------------------------------- API

export class ApiError extends Error {
  status: number;
  body: any;
  constructor(status: number, message: string, body?: any) {
    super(message);
    this.status = status;
    this.body = body;
  }
}

export async function api<T = any>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { credentials: "same-origin", ...init });
  const text = await res.text();
  const body = text ? (() => { try { return JSON.parse(text); } catch { return text; } })() : null;
  if (!res.ok) {
    const msg = typeof body === "object" && body?.detail
      ? (typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail))
      : `Request failed (${res.status})`;
    if (res.status === 401 && path !== "/api/login") window.dispatchEvent(new Event("cri-auth"));
    throw new ApiError(res.status, msg, body);
  }
  return body as T;
}

export const postJson = (path: string, data: unknown) =>
  api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });

export function useApi<T = any>(path: string | null, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(!!path);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!path) { setData(null); setLoading(false); return; }
    let live = true;
    setLoading(true);
    setError(null);
    api<T>(path)
      .then((d) => live && setData(d))
      .catch((e) => live && setError(e))
      .finally(() => live && setLoading(false));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, tick, ...deps]);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { data, error, loading, reload };
}

// ---------------------------------------------------------------- app state

export type Mode = "business" | "analyst";
export type Theme = "light" | "dark";

export interface DatasetSummary {
  key: string; name: string; kind: string; entity: string; entity_plural: string; outcome: string;
  currency: string; description: string; source_kind?: string; rows?: number;
  stages: Record<string, { ready: boolean; updated_at?: string }>;
  stages_done: number; stages_total: number; ready: boolean;
  business_fields: Record<string, string>;
  model: null | { primary: string; primary_name: [string, string]; risk_limit: number; sha256: string;
    run_id: string; loss: number; margin: number; features: number };
  job?: Job | null; error?: string;
}

export interface Job {
  id: string; dataset: string; state: "running" | "succeeded" | "failed"; steps: string[]; labels: string[];
  current: number; error: string | null; started_at: string; finished_at: string | null;
}

interface AppState {
  mode: Mode; setMode: (m: Mode) => void;
  theme: Theme; setTheme: (t: Theme) => void;
  datasets: DatasetSummary[]; refreshDatasets: () => void;
  key: string; setKey: (k: string) => void;
  ds: DatasetSummary | null;
  job: Job | null; startRun: (key?: string) => Promise<void>; watchJob: (j: Job) => void;
  version: number;
  readOnly: boolean;
}

const Ctx = createContext<AppState | null>(null);
export const useApp = () => useContext(Ctx)!;

function stored<T extends string>(name: string, fallback: T): T {
  try { return (localStorage.getItem(name) as T) || fallback; } catch { return fallback; }
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [mode, setModeState] = useState<Mode>(stored("cri.mode", "business"));
  const [theme, setThemeState] = useState<Theme>(
    stored("cri.theme", window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [key, setKeyState] = useState<string>(stored("cri.dataset", ""));
  const [job, setJob] = useState<Job | null>(null);
  const [version, setVersion] = useState(0);
  const [readOnly, setReadOnly] = useState(false);
  const timer = useRef<number | null>(null);

  const setMode = (m: Mode) => { setModeState(m); localStorage.setItem("cri.mode", m); };
  const setTheme = (t: Theme) => { setThemeState(t); localStorage.setItem("cri.theme", t); };
  const setKey = (k: string) => { setKeyState(k); localStorage.setItem("cri.dataset", k); };

  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);

  const refreshDatasets = useCallback(() => {
    api<{ datasets: DatasetSummary[]; default: string; read_only: boolean }>("/api/datasets").then((r) => {
      setDatasets(r.datasets);
      setReadOnly(r.read_only);
      setKeyState((k) => (r.datasets.some((d) => d.key === k) ? k : r.default));
    }).catch(() => undefined);
  }, []);
  useEffect(() => { refreshDatasets(); }, [refreshDatasets]);

  const watchJob = useCallback((j: Job) => {
    setJob(j);
    if (timer.current) window.clearInterval(timer.current);
    timer.current = window.setInterval(async () => {
      try {
        const next = await api<Job>(`/api/jobs/${j.id}`);
        setJob(next);
        if (next.state !== "running") {
          if (timer.current) window.clearInterval(timer.current);
          refreshDatasets();
          setVersion((v) => v + 1);
        }
      } catch { if (timer.current) window.clearInterval(timer.current); }
    }, 1500);
  }, [refreshDatasets]);

  const startRun = useCallback(async (k?: string) => {
    const j = await api<Job>(`/api/datasets/${k || key}/run`, { method: "POST" });
    watchJob(j);
  }, [key, watchJob]);

  const ds = datasets.find((d) => d.key === key) || null;
  useEffect(() => { if (ds?.job && ds.job.state === "running" && (!job || job.id !== ds.job.id)) watchJob(ds.job); },
    [ds, job, watchJob]);

  return (
    <Ctx.Provider value={{ mode, setMode, theme, setTheme, datasets, refreshDatasets, key, setKey, ds, job,
      startRun, watchJob, version, readOnly }}>
      {children}
    </Ctx.Provider>
  );
}

/** Fetch a dataset-scoped path; refetches when the dataset or a finished run changes. */
export function useDs<T = any>(path: string | null) {
  const { key, version } = useApp();
  return useApi<T>(key && path !== null ? `/api/datasets/${key}${path}` : null, [version]);
}

export function useResult(stage: string, name: string) {
  return useDs<{ available: boolean; rows: any[] }>(`/results/${stage}/${name}`);
}

// ---------------------------------------------------------------- formatting

/** "an account", "a loan" */
export const withArticle = (w: string) => `${/^[aeiou]/i.test(w) ? "an" : "a"} ${w}`;

export const pct = (v: number | null | undefined, d = 1) =>
  v === null || v === undefined || Number.isNaN(v) ? "–" : `${(v * 100).toFixed(d)}%`;
export const num = (v: number | null | undefined, d = 0) =>
  v === null || v === undefined || Number.isNaN(v) ? "–"
    : v.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
export function compact(v: number | null | undefined) {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  const a = Math.abs(v);
  if (a >= 1e9) return `${(v / 1e9).toFixed(2)}B`;
  if (a >= 1e6) return `${(v / 1e6).toFixed(1)}M`;
  if (a >= 1e4) return `${(v / 1e3).toFixed(0)}k`;
  return num(v);
}
export const money = (v: number | null | undefined, cur = "") => (v === null || v === undefined ? "–" : `${cur ? cur + " " : ""}${compact(v)}`);
export const dec = (v: number | null | undefined, d = 3) => (v === null || v === undefined ? "–" : v.toFixed(d));

export const BAND_COLOR: Record<string, string> = {
  Low: "var(--band-low)", Moderate: "var(--band-moderate)", High: "var(--band-high)", "Very high": "var(--band-veryhigh)",
};
export const BAND_TONE: Record<string, string> = { Low: "good", Moderate: "warn", High: "serious", "Very high": "bad" };
export const MODEL_COLOR: Record<string, string> = {
  lightgbm: "var(--m-lightgbm)", logistic: "var(--m-logistic)", scorecard: "var(--m-scorecard)",
};
export const MODEL_NAME: Record<string, [string, string]> = {
  lightgbm: ["Gradient-boosted model", "LightGBM"],
  logistic: ["Regression model", "Logistic regression"],
  scorecard: ["Points scorecard", "WoE scorecard"],
};
export function modelName(m: string, mode: Mode) { return (MODEL_NAME[m] || [m, m])[mode === "analyst" ? 1 : 0]; }
export const PARTITION_NAME: Record<string, string> = {
  train: "Training", calibration: "Calibration", threshold: "Limit check", test: "Test", train_cv: "Training (cross-validated)",
};

// ---------------------------------------------------------------- UI pieces

export function PageHead({ eyebrow, title, sub, actions }: { eyebrow?: string; title: string; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h1>{title}</h1>
        {sub && <p>{sub}</p>}
      </div>
      {actions && <div className="actions">{actions}</div>}
    </div>
  );
}

export function Card({ title, sub, right, children, flush, className = "" }:
  { title?: ReactNode; sub?: ReactNode; right?: ReactNode; children?: ReactNode; flush?: boolean; className?: string }) {
  return (
    <div className={`card ${flush ? "flush" : ""} ${className}`}>
      {(title || right) && (
        <div className="card-head">
          <div>{title && <h3>{title}</h3>}{sub && <div className="sub">{sub}</div>}</div>
          {right && <div className="right">{right}</div>}
        </div>
      )}
      {children}
    </div>
  );
}

export function Kpi({ label, value, unit, foot, tone, hero, icon }:
  { label: ReactNode; value: ReactNode; unit?: string; foot?: ReactNode; tone?: string; hero?: boolean; icon?: ReactNode }) {
  return (
    <div className={`card kpi ${hero ? "hero" : ""}`}>
      {tone && <span className="bar" style={{ background: tone }} />}
      <div className="label">{icon}{label}</div>
      <div className="value num">{value}{unit && <small>{unit}</small>}</div>
      {foot && <div className="foot">{foot}</div>}
    </div>
  );
}

export const Badge = ({ tone = "neutral", children }: { tone?: string; children: ReactNode }) =>
  <span className={`badge ${tone}`}>{children}</span>;

export const BandBadge = ({ band }: { band: string }) =>
  <Badge tone={BAND_TONE[band] || "neutral"}><span className="dot" style={{ background: BAND_COLOR[band] }} />{band}</Badge>;

export function Skeleton({ rows = 3, kpis = false }: { rows?: number; kpis?: boolean }) {
  return (
    <div className="skel-wrap" aria-busy="true" aria-label="Loading">
      {kpis && <div className="grid g-4" style={{ marginBottom: 16 }}>{[0, 1, 2, 3].map((i) => <div key={i} className="card skel-card"><div className="skel w40" /><div className="skel h28 w60" /><div className="skel w80" /></div>)}</div>}
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="card skel-card" style={{ marginBottom: 16 }}>
          <div className="skel w30" /><div className="skel h120" /><div className="skel w70" />
        </div>
      ))}
    </div>
  );
}

export function Loading() {
  return <Skeleton rows={2} />;
}

export function SkeletonRows({ n = 8 }: { n?: number }) {
  return (
    <div style={{ padding: "8px 16px" }} aria-busy="true">
      {Array.from({ length: n }).map((_, i) => <div key={i} className="skel-line"><div className="skel w20" /><div className="skel w50" /><div className="skel w15" /></div>)}
    </div>
  );
}

export function InlineLoading() {
  return <div className="empty" style={{ padding: 24 }}><Loader2 className="spin" size={20} /></div>;
}

/** Half-circle gauge for a probability, with the bands as coloured arcs and a marker at the risk limit. */
export function RiskGauge({ value, limit, band }: { value: number; limit?: number | null; band: string }) {
  const R = 86, cx = 100, cy = 100, W = 14;
  const pt = (p: number, r = R) => {
    const a = Math.PI * (1 - Math.max(0, Math.min(1, p)));
    return [cx + r * Math.cos(a), cy - r * Math.sin(a)];
  };
  const arc = (a: number, b: number) => {
    const [x1, y1] = pt(a), [x2, y2] = pt(b);
    return `M ${x1} ${y1} A ${R} ${R} 0 0 1 ${x2} ${y2}`;
  };
  // the gauge reads 0–60%, where nearly all predictions sit; values above it pin to the end
  const SCALE = 0.6;
  const s = (p: number) => Math.min(p, SCALE) / SCALE;
  const segs = [["Low", 0, 0.1], ["Moderate", 0.1, 0.2], ["High", 0.2, 0.4], ["Very high", 0.4, SCALE]] as const;
  const [nx, ny] = pt(s(value), R - 26);
  const [lx1, ly1] = pt(s(limit ?? 0), R - W / 2 - 4), [lx2, ly2] = pt(s(limit ?? 0), R + W / 2 + 4);
  return (
    <svg viewBox="0 0 200 118" className="gauge" role="img" aria-label={`Chance of default ${pct(value)}, band ${band}`}>
      <path d={arc(0, 1)} stroke="var(--surface-3)" strokeWidth={W} fill="none" strokeLinecap="round" />
      {segs.map(([b, a, z]) => <path key={b} d={arc(s(a) + 0.004, s(z) - 0.004)} stroke={BAND_COLOR[b]} strokeWidth={W} fill="none" opacity={b === band ? 1 : 0.28} />)}
      {limit !== undefined && limit !== null && <line x1={lx1} y1={ly1} x2={lx2} y2={ly2} stroke="var(--text)" strokeWidth={2} />}
      <line x1={cx} y1={cy} x2={nx} y2={ny} stroke="var(--text)" strokeWidth={3} strokeLinecap="round" />
      <circle cx={cx} cy={cy} r={6} fill="var(--text)" />
      <text x={14} y={116} className="gauge-tick">0%</text>
      <text x={186} y={116} className="gauge-tick" textAnchor="end">{pct(SCALE, 0)}+</text>
    </svg>
  );
}

/** Tiny bar histogram drawn in SVG; bars coloured by band. */
export function MiniHist({ bins, limit, height = 64 }: { bins: { from: number; to: number; accounts: number; band: string }[]; limit?: number | null; height?: number }) {
  const max = Math.max(1, ...bins.map((b) => b.accounts));
  const n = bins.length, w = 100 / n;
  return (
    <svg viewBox={`0 0 100 ${height}`} preserveAspectRatio="none" className="mini-hist" style={{ height }}>
      {bins.map((b, i) => {
        const h = (b.accounts / max) * (height - 2);
        return <rect key={i} x={i * w + 0.4} y={height - h} width={w - 0.8} height={h} rx={0.8} fill={BAND_COLOR[b.band]}><title>{`${pct(b.from, 0)}–${pct(b.to, 0)}: ${num(b.accounts)}`}</title></rect>;
      })}
      {limit !== undefined && limit !== null && <line x1={limit * 100} x2={limit * 100} y1={0} y2={height} stroke="currentColor" strokeWidth={0.6} strokeDasharray="2 1.5" vectorEffect="non-scaling-stroke" />}
    </svg>
  );
}

export function Empty({ title, children, icon }: { title: string; children?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="empty">
      <div className="ic">{icon || <Inbox size={24} />}</div>
      <h3>{title}</h3>
      <div style={{ maxWidth: 520, margin: "0 auto" }}>{children}</div>
    </div>
  );
}

export function ErrorBox({ error }: { error: Error | null }) {
  if (!error) return null;
  return (
    <div className="callout bad">
      <div className="ic" style={{ color: "var(--bad)" }}><AlertTriangle size={18} /></div>
      <div><h4>Something went wrong</h4><p>{error.message}</p></div>
    </div>
  );
}

export function Meter({ value, color, max = 1 }: { value: number | null; color?: string; max?: number }) {
  const w = value === null ? 0 : Math.max(0, Math.min(1, value / max)) * 100;
  return <div className="meter"><span style={{ width: `${w}%`, background: color || "var(--accent)" }} /></div>;
}

export function ChartTip({ active, payload, label, fmt, title }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="chart-tip">
      <div className="t">{title ? title(payload[0].payload, label) : label}</div>
      {payload.map((p: any) => (
        <div key={p.dataKey + p.name} className="row" style={{ gap: 8 }}>
          <span className="dot" style={{ background: p.color || p.fill }} />
          <span className="muted">{p.name}</span>
          <span className="strong num" style={{ marginLeft: "auto" }}>{fmt ? fmt(p.value, p) : p.value}</span>
        </div>
      ))}
    </div>
  );
}

export const axis = { stroke: "var(--border-strong)", tickLine: false, axisLine: false } as const;

/** Legend props that keep the series in the given order (Recharts sorts by name otherwise). */
export function legendOrder(names: string[]) {
  return { itemSorter: (i: any) => names.indexOf(i.value), iconSize: 10, wrapperStyle: { fontSize: 12, paddingTop: 10 } } as any;
}
