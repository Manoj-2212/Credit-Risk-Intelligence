import { Download, FileText, Printer } from "lucide-react";
import { Card, Loading, PageHead, useApp } from "../lib";

const EXPORTS = [
  { what: "watchlist", title: "Watchlist", text: "Customers at or above the risk limit, with their chance of default and main reasons.", stage: "explain" },
  { what: "scores", title: "All scores", text: "Every customer's chance of default from all three models, risk band and reasons.", stage: "explain" },
  { what: "data", title: "Customer data", text: "The values the models used for every customer, with their score.", stage: "explain" },
  { what: "factors", title: "Risk factors", text: "Every factor's strength, direction and the groups with the highest and lowest default rates.", stage: "analysis" },
];

export default function Reports() {
  const { ds, key } = useApp();
  if (!ds) return <Loading />;
  return (
    <>
      <PageHead eyebrow={ds.name} title="Reports and exports" sub="Download results as CSV for Excel, or open a one-page summary to print or save as PDF." />
      <Card title="Portfolio summary report" sub="Key figures, risk bands, groups that need attention, strongest risk factors and alerts on one page"
        right={<a className="btn primary" href={`/api/datasets/${key}/report`} target="_blank" rel="noreferrer"><Printer size={15} />Open printable report</a>}>
        <p className="small muted">In the report, use your browser's Print command and choose “Save as PDF” to keep a copy.</p>
      </Card>
      <div className="grid g-2 mt">
        {EXPORTS.map((e) => {
          const ready = ds.stages[e.stage]?.ready;
          return (
            <Card key={e.what} title={<span className="row"><FileText size={16} />{e.title}</span>} sub={e.text}
              right={ready ? <a className="btn" href={`/api/datasets/${key}/export/${e.what}.csv`}><Download size={15} />CSV</a>
                : <span className="small muted">Run the analyses first</span>} />
          );
        })}
      </div>
    </>
  );
}
