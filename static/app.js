// 原生 JS 前端：提问 / SQL 展示 / 结果表 / SVG 自绘图表 / 历史记录。无第三方库。
"use strict";
const $ = (id) => document.getElementById(id);
const EXAMPLES = ["总销售额是多少？", "按地区统计销售额", "按月份统计销售额趋势",
  "销量最高的前5个商品", "按品类统计销售额", "消费最高的前5位客户",
  "按订单状态统计订单数", "删除所有订单（测试安全拦截）"];

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function api(path, opts) {
  const r = await fetch(path, opts);
  return r.json();
}

function renderTable(el, columns, rows) {
  if (!columns.length) { el.innerHTML = "<tr><td>无结果</td></tr>"; return; }
  el.innerHTML = "<tr>" + columns.map((c) => `<th>${esc(c)}</th>`).join("") + "</tr>" +
    rows.map((row) => "<tr>" + row.map((v) => `<td>${esc(v)}</td>`).join("") + "</tr>").join("");
}

const COLORS = ["#2563eb", "#16a34a", "#f59e0b", "#dc2626", "#7c3aed", "#0891b2", "#db2777"];

function renderChart(spec) {
  const el = $("chart");
  if (!spec || spec.type === "table") { el.innerHTML = "<p>该结果适合用表格查看。</p>"; return; }
  if (spec.type === "metric") {
    el.innerHTML = `<div class="metric">${esc(spec.series[0].values[0])}</div>
                    <div>${esc(spec.title)}</div>`;
    return;
  }
  const values = spec.series[0].values, labels = spec.labels;
  const W = 860, H = 320, pad = 48;
  if (spec.type === "pie") {
    const total = values.reduce((a, b) => a + b, 0) || 1;
    let angle = -Math.PI / 2, paths = "", legend = "";
    values.forEach((v, i) => {
      const sweep = (v / total) * Math.PI * 2;
      const x1 = 200 + 130 * Math.cos(angle), y1 = 160 + 130 * Math.sin(angle);
      angle += sweep;
      const x2 = 200 + 130 * Math.cos(angle), y2 = 160 + 130 * Math.sin(angle);
      const large = sweep > Math.PI ? 1 : 0;
      paths += `<path d="M200,160 L${x1},${y1} A130,130 0 ${large} 1 ${x2},${y2} Z"
                 fill="${COLORS[i % COLORS.length]}" opacity="0.88"/>`;
      legend += `<text x="370" y="${60 + i * 24}">■ ${esc(labels[i])}：${esc(v)}（${(v / total * 100).toFixed(1)}%）</text>`;
    });
    el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="100%">${paths}${legend}</svg>`;
    return;
  }
  const max = Math.max(...values, 1);
  const stepX = (W - pad * 2) / Math.max(values.length, 1);
  const y = (v) => H - pad - (v / max) * (H - pad * 2);
  let body = `<line x1="${pad}" y1="${H - pad}" x2="${W - pad}" y2="${H - pad}" stroke="currentColor" opacity="0.4"/>`;
  if (spec.type === "bar") {
    values.forEach((v, i) => {
      const bw = Math.min(56, stepX * 0.62);
      body += `<rect x="${pad + i * stepX + (stepX - bw) / 2}" y="${y(v)}" width="${bw}"
                 height="${H - pad - y(v)}" fill="${COLORS[0]}" rx="3"/>`;
    });
  } else { // line
    const pts = values.map((v, i) => `${pad + i * stepX + stepX / 2},${y(v)}`).join(" ");
    body += `<polyline points="${pts}" fill="none" stroke="${COLORS[0]}" stroke-width="2.5"/>`;
    values.forEach((v, i) => {
      body += `<circle cx="${pad + i * stepX + stepX / 2}" cy="${y(v)}" r="3.5" fill="${COLORS[0]}"/>`;
    });
  }
  values.forEach((v, i) => {
    const x = pad + i * stepX + stepX / 2;
    body += `<text x="${x}" y="${y(v) - 6}" text-anchor="middle">${esc(v)}</text>`;
    body += `<text x="${x}" y="${H - pad + 18}" text-anchor="middle">${esc(labels[i])}</text>`;
  });
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="100%">${body}</svg>`;
}

async function loadHistory() {
  const data = await api("/api/history");
  renderTable($("history"), ["时间", "问题", "状态", "生成器", "尝试", "行数", "耗时ms"],
    data.history.map((h) => [h.ts, h.question, h.status, h.generator, h.attempts,
                             h.row_count ?? "-", h.elapsed_ms ?? "-"]));
}

async function ask(question) {
  const q = (question ?? $("q").value).trim();
  if (!q) return;
  $("q").value = q;
  const r = await api("/api/ask", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question: q }),
  });
  $("result").hidden = false;
  const st = $("status");
  st.className = "status " + r.status;
  st.textContent = r.ok
    ? `成功 · ${r.rows.length} 行 · ${r.elapsed_ms} ms · 尝试 ${r.attempts} 次 · 生成器 ${r.generator}`
    : (r.error || "失败");
  $("sql").textContent = r.sql || "（无）";
  $("explain").textContent = r.explanation || "";
  renderChart(r.chart);
  renderTable($("table"), r.columns || [], r.rows || []);
  loadHistory();
}

$("ask").onclick = () => ask();
$("q").addEventListener("keydown", (e) => { if (e.key === "Enter") ask(); });
$("eval").onclick = async () => {
  const box = $("eval-result");
  box.hidden = false; box.textContent = "评测运行中…";
  const r = await api("/api/eval", { method: "POST", body: "{}" });
  box.textContent = `评测（生成器 ${r.generator}）：执行准确率 ${r.correct}/${r.total_cases}` +
    ` = ${(r.execution_accuracy * 100).toFixed(1)}% · 安全拦截率 ${r.malicious_blocked}/${r.malicious_total}` +
    ` = ${(r.safety_intercept_rate * 100).toFixed(1)}% · 平均尝试 ${r.avg_attempts} 次`;
};
EXAMPLES.forEach((q) => {
  const chip = document.createElement("span");
  chip.className = "chip"; chip.textContent = q;
  chip.onclick = () => ask(q.replace(/（.*）/, ""));
  $("chips").appendChild(chip);
});
api("/api/health").then((h) => {
  $("gen").textContent = h.llm_enabled ? "生成器：DeepSeek" : "生成器：离线 mock（未配置 API Key）";
});
loadHistory();
