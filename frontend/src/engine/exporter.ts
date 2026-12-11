/* Zero-dependency browser exporters. No CDN, no backend, no external scripts. */

import type { AuditEntry, DagNodeModel } from "../types";

function escapeHtml(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

export function exportPython(title: string, statements: string[], audit: AuditEntry[]): string {
  const auditLines = audit.map((entry) => `# AUDIT ${entry.level}: ${entry.text}`).join("\n");
  const body = statements
    .map(
      (sql, index) =>
        `result_${index + 1} = connection.execute(${JSON.stringify(sql)}).fetchdf()\nprint(result_${index + 1}.head())`,
    )
    .join("\n");
  return `"""${title} — exported by Gridloom"""\n\nimport duckdb\n\n${auditLines}\nconnection = duckdb.connect(":memory:")\n${body}\nconnection.close()\n`;
}

export function exportNotebook(title: string, statements: string[], audit: AuditEntry[]): string {
  const source = exportPython(title, statements, audit).split("\n");
  return JSON.stringify(
    {
      cells: [
        { cell_type: "markdown", metadata: {}, source: [`# ${title}\n`, "\n", "Exported by Gridloom.\n"] },
        {
          cell_type: "code",
          execution_count: null,
          metadata: {},
          outputs: [],
          source,
        },
      ],
      metadata: {
        kernelspec: { display_name: "Python 3", language: "python", name: "python3" },
        language_info: { name: "python", version: "3.11" },
      },
      nbformat: 4,
      nbformat_minor: 5,
    },
    null,
    2,
  );
}

export function exportHtml(
  title: string,
  statements: string[],
  audit: AuditEntry[],
  nodes: DagNodeModel[],
): string {
  const payload = JSON.stringify({ statements, audit, nodes }, null, 2).replace(/<\//g, "<\\/");
  const rows = audit
    .slice(-30)
    .map((entry) => `<li><span class="mono">${entry.time}</span> ${escapeHtml(entry.text)}</li>`)
    .join("");
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${escapeHtml(title)}</title>
<style>body{font:14px/1.5 system-ui,sans-serif;margin:32px;color:#20242a;background:#fafafa}main{max-width:960px;margin:auto}h1{font-size:22px;font-weight:500}.mono{font-family:ui-monospace,monospace;color:#6b7280}.card{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:20px;margin:16px 0}pre{white-space:pre-wrap;overflow:auto}@media(prefers-color-scheme:dark){body{background:#111417;color:#e5e7eb}.card{background:#181c20;border-color:#2a3038}}</style></head>
<body><main><h1>${escapeHtml(title)}</h1><p class="mono">Offline Gridloom report · all data embedded</p>
<section class="card"><h2>Audit log</h2><ul>${rows}</ul></section>
<section class="card"><h2>Executed statements</h2><pre id="statements"></pre></section></main>
<script type="application/json" id="gridloom-data">${payload}</script>
<script>const d=JSON.parse(document.getElementById('gridloom-data').textContent);document.getElementById('statements').textContent=d.statements.join('\\n\\n');</script></body></html>`;
}

export function downloadText(name: string, text: string, mime: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: mime }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  URL.revokeObjectURL(url);
}
