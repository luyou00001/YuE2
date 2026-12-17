const note = document.getElementById("note");
function esc(value) {
  return String(value).replace(/[&<>"]/g, ch => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;" }[ch]));
}
function list(id, items) {
  document.getElementById(id).innerHTML = (items || []).map(item => `<li>${esc(item)}</li>`).join("");
}
let wasBusy = false;
const diagBox = document.getElementById("diag-text");
const diagNote = document.getElementById("diag-note");
let diagTimer = 0;
function diagBusy(on) {
  document.querySelectorAll("[data-diag]").forEach(button => { button.disabled = on; });
}
async function pollDiag(request, begun) {
  clearTimeout(diagTimer);
  let view = null;
  try {
    const response = await fetch("/api/diag");
    view = await response.json();
  } catch (error) {
    diagNote.textContent = "讀取診斷結果失敗：" + error;
  }
  if (view && view.stamp === request) {
    diagBox.value = view.text || "";
    const waited = Math.round((Date.now() - begun) / 1000);
    if (view.done || waited > 150) {
      diagBusy(false);
      diagNote.textContent = (view.done ? "已收齊 " : "等了 " + waited + " 秒，只收到 ") + view.ready.length + " 台"
        + (view.waiting.length ? "；沒回報：" + view.waiting.join("、") : "") + "。按「複製全部」貼回來。";
      return;
    }
    diagNote.textContent = "已收到 " + view.ready.length + " 台，等待：" + view.waiting.join("、") + "（" + waited + " 秒）";
  }
  diagTimer = setTimeout(() => pollDiag(request, begun), 3000);
}
async function runDiag(mode) {
  diagBusy(true);
  diagBox.value = "";
  diagNote.textContent = "正在向各台要資料…";
  try {
    const response = await fetch("/api/diag?mode=" + mode, { method: "POST" });
    const data = await response.json();
    if (!response.ok) {
      diagNote.textContent = data.error || "送出失敗";
      diagBusy(false);
      return;
    }
    pollDiag(data.stamp, Date.now());
  } catch (error) {
    diagNote.textContent = "送出失敗：" + error;
    diagBusy(false);
  }
}
document.querySelectorAll("[data-diag]").forEach(button => {
  button.onclick = () => runDiag(button.dataset.diag);
});
const diagCopy = document.getElementById("diag-copy");
if (diagCopy) diagCopy.onclick = async function () {
  const text = diagBox.value;
  if (!text) { diagNote.textContent = "還沒有內容"; return; }
  try {
    await navigator.clipboard.writeText(text);
  } catch (error) {
    diagBox.select();
    document.execCommand("copy");
  }
  diagNote.textContent = "已複製 " + text.length + " 字，可以貼回來";
};
function paintMeter(id, info, label) {
  const bar = document.getElementById(id);
  if (!bar) return;
  if (!info || !info.total) { bar.hidden = true; return; }
  const pct = Math.max(0, Math.min(100, info.done * 100 / info.total));
  const width = pct.toFixed(1);
  const text = label + " " + info.done + " / " + info.total + "（" + width + "%）失敗 " + (info.failed || 0) + (info.eta ? "　" + info.eta : "");
  bar.hidden = false;
  if (bar.dataset.text === text) return;
  bar.dataset.text = text;
  bar.innerHTML = '<div class="bar"><span style="width:' + width + '%"></span></div><p class="meter">' + esc(text) + "</p>";
}
function pairButtons(job, machine, running) {
  if (running) {
    return `<button data-stop="${job}" data-machine="${machine}" type="button">殺死進程</button><button data-rerun="${job}" data-machine="${machine}" class="ghost" type="button">重跑</button>`;
  }
  return `<button data-job="${job}" data-machine="${machine}" type="button">執行</button><button data-rerun="${job}" data-machine="${machine}" class="ghost" type="button">重跑</button>`;
}
function hostActions(item, data) {
  const job = item.job || "idle";
  const machine = esc(item.id);
  const copyPending = data.copy_requests && data.copy_requests[item.id];
  const retrainPending = data.retrain_requests && data.retrain_requests[item.id];
  const lisiPending = data.lisi_requests && data.lisi_requests[item.id];
  if (job === "copy_yue2_files" || copyPending === "start" || copyPending === "rerun") {
    return pairButtons("copy_yue2_files", machine, true);
  }
  if (job === "lisi_abc_v9" || lisiPending === "start" || lisiPending === "rerun") {
    return pairButtons("lisi_abc_v9", machine, true);
  }
  if (job === "retrain_50k" || retrainPending === "start" || retrainPending === "rerun") {
    return pairButtons("retrain_50k", machine, true);
  }
  if (job === "panel_shell") {
    return `<button data-stop="panel_shell" data-machine="${machine}" type="button">停止指令</button>`;
  }
  if (job === "suno_train") {
    return `<button data-stop="suno_train" data-machine="${machine}" type="button">停止訓練</button>`;
  }
  if (job === "未開啟" || job === "尚未回報") {
    const label = job === "未開啟" ? "未開啟" : "尚未回報";
    return `<button class="ghost hold" type="button" disabled>${label}</button>`;
  }
  return pairButtons("retrain_50k", machine, false);
}
function jobPhrase(item, data) {
  const copyPending = data && data.copy_requests && data.copy_requests[item.id];
  const retrainPending = data && data.retrain_requests && data.retrain_requests[item.id];
  const lisiPending = data && data.lisi_requests && data.lisi_requests[item.id];
  if (item.job === "copy_yue2_files" || copyPending === "start" || copyPending === "rerun" || copyPending === "stop") return "複製s3文件中";
  if (item.job === "lisi_abc_v9" || lisiPending === "start" || lisiPending === "rerun") return "提取 ABC 和 v9";
  if (item.job === "retrain_50k" || retrainPending === "start" || retrainPending === "rerun") return "批量推理中";
  if (item.job === "suno_train") return "YuE2 訓練中";
  if (item.job === "未開啟") return "未開啟";
  if (item.job === "尚未回報") return "尚未回報";
  if (!item.job || item.job === "idle") return "閒置中";
  return item.job_label || item.job;
}
function activeLogName(item) {
  if (!item.log) return "";
  return item.local ? item.log : "remote:" + item.id + ":" + item.log;
}
function ensureGenProgress() {
  if (document.getElementById("retrain-bar")) return;
  const card = document.querySelector("#task-board details.task-card");
  if (!card) return;
  const box = document.createElement("div");
  box.className = "gen-progress";
  box.innerHTML = '<p class="meter">生成進度</p><p id="run-live" class="run-live"></p><div id="retrain-bar" hidden></div>';
  card.appendChild(box);
}
function paintRetrain(info) {
  ensureGenProgress();
  paintMeter("retrain-bar", info, "推理");
}
function paintLisi(info) {
  paintMeter("lisi-bar", info, "提取");
}
function paintTrainServers(machines) {
  ["train-server", "top-server", "infer-server", "infer-listen-server"].forEach(id => paintOneTrainServer(machines, id));
}
function paintOneTrainServer(machines, id) {
  const pick = document.getElementById(id);
  if (!pick) return;
  const ids = (machines || []).map(item => item.id).join("|");
  if (pick.dataset.ids === ids) return;
  const current = pick.value;
  pick.dataset.ids = ids;
  pick.innerHTML = (machines || []).map(item =>
    `<option value="${esc(item.id)}">${esc(item.name || item.label || item.id)}${item.local ? "（本機）" : ""}</option>`
  ).join("");
  if ([...pick.options].some(option => option.value === current)) pick.value = current;
  else {
    const local = (machines || []).find(item => item.local);
    if (local) pick.value = local.id;
  }
}
let trainRunCache = {};
const trainRunPicks = {"train-": "", "top-": ""};
function paintTrainRuns(data) {
  ["train-", "top-"].forEach(prefix => paintOneTrainRuns(data, prefix));
}
function paintOneTrainRuns(data, prefix) {
  const pick = document.getElementById(prefix + "run");
  if (!pick) return;
  const runs = (data && data.train && data.train.runs) || [];
  const mark = runs.map(item => item.name + ":" + item.step + ":" + item.loss).join("|");
  if (pick.dataset.mark !== mark) {
    const current = trainRunPicks[prefix] || pick.value;
    pick.dataset.mark = mark;
    pick.innerHTML = "";
    runs.forEach(item => {
      const option = document.createElement("option");
      option.value = item.name;
      const loss = item.loss == null ? "" : "  loss " + Number(item.loss).toFixed(3);
      option.textContent = item.name + "  " + item.step + "/" + item.total + loss + (item.done ? "  完成" : "");
      pick.appendChild(option);
    });
    if ([...pick.options].some(option => option.value === current)) pick.value = current;
    else if (pick.options.length) pick.value = pick.options[pick.options.length - 1].value;
    trainRunPicks[prefix] = pick.value;
  }
  const link = document.getElementById(prefix + "listen-link");
  if (link && pick.value) link.href = "/train-listen?run=" + encodeURIComponent(pick.value);
}
function paintTrain(data) {
  ["train-", "top-"].forEach(prefix => paintOneTrain(data, prefix));
}
function paintOneTrain(data, prefix) {
  paintOneTrainRuns(data, prefix);
  paintBaseModels(data, prefix);
  const box = document.getElementById(prefix + "bars");
  if (!box) return;
  const runPick = document.getElementById(prefix + "run");
  const runName = trainRunPicks[prefix] || (runPick && runPick.value) || "";
  const pick = document.getElementById(prefix + "server");
  const chosen = (data && data.machines || []).find(item => pick && item.id === pick.value);
  const latest = (chosen && chosen.train_rows) || (data && data.train && data.train.rows) || [];
  const focus = data && data.train && data.train.focus;
  const liveName = (latest[0] && (latest[0].name || latest[0].mode)) || "";
  let rows = latest;
  let waiting = false;
  if (runName && runName !== liveName) {
    if (focus && focus.name === runName) rows = [focus];
    else if (trainRunCache[runName]) rows = [trainRunCache[runName]];
    else { rows = []; waiting = true; }
  }
  if (focus && focus.name === runName) trainRunCache[runName] = focus;
  const running = chosen ? chosen.job === "suno_train" : Boolean(data && data.train && data.train.running);
  paintListenProgress(data && data.train && data.train.listen, prefix);
  if (!rows.length) {
    box.innerHTML = waiting ? "<p class='meter'>正在讀這個訓練</p>" : (running ? "<p class='meter'>正在啟動</p>" : "");
    const curves = document.getElementById(prefix + "curves");
    if (curves) { curves.innerHTML = ""; curves.dataset.mark = ""; }
    paintTrainBase(null, null, prefix);
    return;
  }
  box.innerHTML = rows.map(row => {
    const pct = row.total ? Math.max(0, Math.min(100, row.step * 100 / row.total)) : 0;
    const loss = row.loss === null || row.loss === undefined ? "-" : Number(row.loss).toFixed(4);
    const usable = row.usable ? ("可用 " + row.usable + " 首，每步 " + row.batch + " 首  ") : "";
    const last = row.last_s ? ("  本步 " + Number(row.last_s).toFixed(1) + " 秒") : "";
    const label = row.total
      ? ((row.mode === "smoke" ? "短試  " : "正式  ") + usable + row.step + " / " + row.total
        + "  loss " + loss + last + (row.eta ? "  " + row.eta : ""))
      : (row.note || "正在準備");
    const where = row.out ? "<p class='meter'>輸出 output " + esc(row.out) + "</p>" : "";
    return "<p class='meter'>" + esc(label) + "</p><div class='bar'><span style='width:" + pct.toFixed(1) + "%'></span></div>" + where;
  }).join("");
  paintTrainCurves(rows, prefix);
  paintTrainCkpts(rows, prefix);
  const meta = ((data && data.train && data.train.runs) || []).find(item => item.name === runName);
  paintTrainBase(rows[0], meta, prefix);
  if (runName && meta && (!trainRunCache[runName] || trainRunCache[runName].step !== meta.step)) loadTrainRun(runName);
}
function paintTrainBase(row, meta, prefix) {
  const node = document.getElementById((prefix || "train-") + "base");
  if (!node) return;
  const config = (row && row.config) || (meta && meta.config) || {};
  const model = config.model || "";
  const top = Number(config.TOP_LAYERS) || 0;
  if (!model) {
    node.textContent = row ? "這份訓練沒有記下基模。" : "";
    return;
  }
  node.textContent = (top > 0 ? ("最後 " + top + " 層全參數，基於 ") : "基於 ") + model;
}
function paintTrainCkpts(rows, prefix) {
  prefix = prefix || "train-";
  const pick = document.getElementById(prefix + "ckpt");
  if (!pick) return;
  const ckpts = (rows[0] && rows[0].ckpts) || [];
  const current = pick.value;
  const mark = ckpts.map(item => item.file + ":" + item.holdout + ":" + (item.best ? 1 : 0)).join("|");
  if (pick.dataset.mark === mark) return;
  pick.dataset.mark = mark;
  pick.innerHTML = "";
  if (!ckpts.length) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "還沒有 step 權重";
    pick.appendChild(option);
    return;
  }
  ckpts.forEach(item => {
    const option = document.createElement("option");
    option.value = item.file;
    const loss = item.holdout == null ? "" : "  holdout " + Number(item.holdout).toFixed(4);
    option.textContent = "step " + item.step + loss + (item.best ? "  最佳 best" : "");
    pick.appendChild(option);
  });
  if ([...pick.options].some(option => option.value === current)) pick.value = current;
  else {
    const best = ckpts.find(item => item.best) || ckpts[ckpts.length - 1];
    pick.value = best.file;
  }
  pick.dataset.out = (rows[0] && rows[0].out) || "";
}
function formatTick(value) {
  const number = Number(value);
  const abs = Math.abs(number);
  if (!Number.isFinite(abs)) return "";
  if (abs !== 0 && (abs < 0.01 || abs >= 100000)) return number.toExponential(1);
  if (abs >= 1000) return number.toFixed(0);
  if (abs >= 10) return number.toFixed(1);
  return number.toFixed(2);
}
function drawChartLegend(ctx, present, points, left, right) {
  ctx.save();
  ctx.font = "13px sans-serif";
  ctx.textBaseline = "middle";
  ctx.textAlign = "left";
  let x = left;
  const y = 14;
  present.forEach(item => {
    let value = null;
    points.forEach(point => {
      const next = Number(point[item[0]]);
      if (Number.isFinite(next)) value = next;
    });
    if (value === null) return;
    let text = item[2] + " " + formatTick(value);
    let span = 16 + ctx.measureText(text).width + 12;
    if (x + span > right) {
      text = formatTick(value);
      span = 16 + ctx.measureText(text).width + 12;
    }
    if (x + span > right) return;
    ctx.fillStyle = item[1];
    ctx.beginPath();
    ctx.arc(x + 5, y, 4, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#f4efe6";
    ctx.fillText(text, x + 14, y);
    x += span;
  });
  ctx.restore();
}
function fitCanvas(canvas, cssHeight) {
  const cssWidth = Math.max(240, canvas.clientWidth || 280);
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.floor(cssWidth * ratio);
  canvas.height = Math.floor(cssHeight * ratio);
  canvas.style.height = cssHeight + "px";
  const ctx = canvas.getContext("2d");
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  return {ctx, width: cssWidth, height: cssHeight};
}
function drawChart(canvas, points, series) {
  const box = fitCanvas(canvas, 220);
  const ctx = box.ctx;
  const width = box.width;
  const height = box.height;
  ctx.clearRect(0, 0, width, height);
  const present = series.filter(item => points.some(point => Number.isFinite(Number(point[item[0]]))));
  if (!present.length) return false;
  const values = [];
  present.forEach(item => points.forEach(point => {
    const value = Number(point[item[0]]);
    if (Number.isFinite(value)) values.push(value);
  }));
  const steps = points.map(point => Number(point.step) || 0);
  const yMin = Math.min.apply(null, values);
  const yMax = Math.max.apply(null, values);
  const yPad = (yMax - yMin) * 0.08 || Math.abs(yMax) * 0.05 || 0.01;
  const low = yMin - yPad;
  const high = yMax + yPad;
  const span = high - low || 1;
  const xMin = Math.min.apply(null, steps);
  const xMax = Math.max.apply(null, steps);
  const xSpan = xMax - xMin || 1;
  const padL = 52;
  const padR = 10;
  const padT = 30;
  const padB = 22;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  ctx.font = "11px sans-serif";
  ctx.strokeStyle = "#3d3832";
  ctx.fillStyle = "#c8bfb0";
  ctx.lineWidth = 1;
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  for (let i = 0; i < 5; i++) {
    const frac = i / 4;
    const y = padT + plotH - frac * plotH;
    ctx.beginPath();
    ctx.moveTo(padL, y);
    ctx.lineTo(width - padR, y);
    ctx.stroke();
    ctx.fillText(formatTick(low + frac * span), padL - 4, y);
  }
  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  for (let i = 0; i < 4; i++) {
    const frac = i / 3;
    const x = padL + frac * plotW;
    ctx.beginPath();
    ctx.moveTo(x, padT);
    ctx.lineTo(x, padT + plotH);
    ctx.stroke();
    ctx.fillText(String(Math.round(xMin + frac * xSpan)), x, padT + plotH + 4);
  }
  const hits = [];
  present.forEach(item => {
    ctx.beginPath();
    ctx.strokeStyle = item[1];
    ctx.lineWidth = 2;
    let moved = false;
    let lastX = 0;
    let lastY = 0;
    points.forEach(point => {
      const value = Number(point[item[0]]);
      if (!Number.isFinite(value)) return;
      const x = padL + ((Number(point.step) || 0) - xMin) / xSpan * plotW;
      const y = padT + plotH - (value - low) / span * plotH;
      if (!moved) { ctx.moveTo(x, y); moved = true; }
      else ctx.lineTo(x, y);
      lastX = x;
      lastY = y;
      hits.push({x, y, step: Number(point.step) || 0, value, label: item[2], key: item[0], color: item[1]});
    });
    ctx.stroke();
    ctx.fillStyle = item[1];
    ctx.beginPath();
    ctx.arc(lastX, lastY, 2.5, 0, Math.PI * 2);
    ctx.fill();
  });
  drawChartLegend(ctx, present, points, padL, width - padR);
  canvas._hits = hits;
  return true;
}
function chartTipAt(canvas, tip, x, y) {
  const hits = canvas._hits || [];
  if (!hits.length) {
    tip.classList.remove("on");
    return null;
  }
  let stepHit = hits[0];
  let bestDx = Math.abs(hits[0].x - x);
  hits.forEach(hit => {
    const dx = Math.abs(hit.x - x);
    if (dx < bestDx) { stepHit = hit; bestDx = dx; }
  });
  let best = stepHit;
  let bestDy = Math.abs(stepHit.y - y);
  hits.forEach(hit => {
    if (hit.step !== stepHit.step) return;
    const dy = Math.abs(hit.y - y);
    if (dy < bestDy) { best = hit; bestDy = dy; }
  });
  const lines = ["step " + best.step];
  const seen = {};
  hits.forEach(hit => {
    if (hit.step !== best.step || seen[hit.key]) return;
    seen[hit.key] = true;
    lines.push(hit.label + " " + formatTick(hit.value));
  });
  tip.textContent = lines.join("\n");
  tip.classList.add("on");
  const width = canvas.clientWidth || 280;
  tip.style.left = Math.max(4, Math.min(x + 12, width - 96)) + "px";
  tip.style.top = Math.max(4, y - 36) + "px";
  return best;
}
function drawHoverDot(overlay, hit) {
  const ratio = window.devicePixelRatio || 1;
  const ctx = overlay.getContext("2d");
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, overlay.width, overlay.height);
  if (!hit) return;
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.beginPath();
  ctx.arc(hit.x, hit.y, 5, 0, Math.PI * 2);
  ctx.fillStyle = "#fff";
  ctx.fill();
  ctx.lineWidth = 2;
  ctx.strokeStyle = hit.color || "#7dcea0";
  ctx.stroke();
}
function bindChartHover(canvas, tip, overlay) {
  canvas.addEventListener("mousemove", function (event) {
    const rect = canvas.getBoundingClientRect();
    const hit = chartTipAt(canvas, tip, event.clientX - rect.left, event.clientY - rect.top);
    drawHoverDot(overlay, hit);
  });
  canvas.addEventListener("mouseleave", function () {
    tip.classList.remove("on");
    drawHoverDot(overlay, null);
  });
}
function paintListenProgress(info, prefix) {
  const host = document.getElementById((prefix || "train-") + "listen-progress");
  if (!host) return;
  if (!info || !info.total) {
    host.innerHTML = "";
    return;
  }
  const pct = Math.max(0, Math.min(100, info.done * 100 / info.total));
  const rows = (info.gpus || []).map(item => {
    const width = item.total ? Math.max(0, Math.min(100, item.done * 100 / item.total)) : 0;
    const text = item.done + "/" + item.total + (item.label ? " " + item.label : "");
    return '<div class="infer-gpu"><b>GPU ' + item.gpu + '</b><div class="bar"><span style="width:' + width.toFixed(1) + '%"></span></div><span>' + esc(text) + '</span></div>';
  }).join("");
  const mark = info.done + "/" + info.total + "|" + rows;
  if (host.dataset.mark === mark) return;
  host.dataset.mark = mark;
  host.innerHTML = '<p class="meter">對聽 ' + info.done + "/" + info.total + "（" + pct.toFixed(0) + "%）</p>" + rows;
}
function paintTrainCurves(rows, prefix) {
  const host = document.getElementById((prefix || "train-") + "curves");
  if (!host) return;
  const mark = (host.clientWidth || 0) + "|" + rows.map(row => {
    const last = (row.curves || [])[(row.curves || []).length - 1] || {};
    return (row.name || row.mode || "") + ":" + row.gpu + ":" + (row.curves || []).length + ":" + (last.step || 0);
  }).join("|");
  if (host.dataset.mark === mark) return;
  host.dataset.mark = mark;
  host.innerHTML = "";
  const charts = [
    {title: "損失", series: [["train/loss", "#7dcea0", "train"], ["holdout/loss", "#e8a87c", "holdout"]]},
    {title: "留出分段", series: [["holdout/c0_500", "#8eb6e8", "0-500"], ["holdout/c500_2k", "#d4a5e0", "500-2k"], ["holdout/c2k_5k", "#e8d48e", "2k-5k"], ["holdout/c5k_up", "#9ad0c2", "5k+"], ["holdout/end", "#e8a87c", "end"]]},
    {title: "梯度", series: [["train/grad_norm", "#8eb6e8", "grad"]]},
    {title: "學習率", series: [["train/lr", "#d4a5e0", "lr"]]},
    {title: "每步秒數", series: [["train/seconds_per_step", "#e8d48e", "sec"]]},
    {title: "每步 token", series: [["train/labelled_tokens", "#9ad0c2", "tokens"]]},
  ];
  rows.forEach(row => {
    const points = row.curves || [];
    if (!points.length) return;
    charts.forEach(spec => {
      const latest = spec.series.map(item => {
        let value = null;
        points.forEach(point => {
          const next = Number(point[item[0]]);
          if (Number.isFinite(next)) value = next;
        });
        return value === null ? "" : formatTick(value);
      });
      if (!latest.some(Boolean)) return;
      const head = document.createElement("div");
      head.className = "train-chart-head";
      const title = document.createElement("p");
      title.className = "train-chart-title";
      title.textContent = spec.title;
      const canvas = document.createElement("canvas");
      canvas.className = "train-curve";
      const overlay = document.createElement("canvas");
      overlay.className = "train-hover";
      const wrap = document.createElement("div");
      wrap.className = "train-plot";
      const tip = document.createElement("div");
      tip.className = "train-tip";
      const cell = document.createElement("div");
      cell.className = "train-cell";
      head.appendChild(title);
      wrap.appendChild(canvas);
      wrap.appendChild(overlay);
      wrap.appendChild(tip);
      cell.appendChild(head);
      cell.appendChild(wrap);
      host.appendChild(cell);
      if (!drawChart(canvas, points, spec.series)) cell.remove();
      else {
        overlay.width = canvas.width;
        overlay.height = canvas.height;
        bindChartHover(canvas, tip, overlay);
      }
    });
  });
}
function selectedTrain(prefix) {
  prefix = prefix || "train-";
  const el = (name) => document.getElementById(prefix + name);
  const resumeState = resumeByPrefix[prefix];
  const mode = (el("mode") || {}).value || "full";
  const rawModel = (el("model") || {}).value || "merged";
  const model = resumeState ? resumeState.base : (rawModel.startsWith("step|") ? "merged" : rawModel);
  const machine = (el("server") || {}).value || "";
  const gpus = [...document.querySelectorAll("#" + prefix + "gpus input:checked")].map(input => Number(input.value));
  const params = {
    epochs: el("epochs").value,
    rank: el("rank").value,
    alpha: el("alpha").value,
    lr_lora: el("lr-lora").value,
    lr_codec: el("lr-codec").value,
    max_len: el("max-len").value,
    accum: el("accum").value,
    micro: el("micro").value,
    holdout: el("holdout").value,
    eval_every: el("eval-every").value,
    save_every: el("save-every").value,
    warmup: el("warmup").value,
    top_layers: (el("top-layers") || {}).value || "0",
    lr_layers: (el("lr-layers") || {}).value || "",
    save_best: Boolean((el("save-best") || {}).checked),
    out: (el("out") || {}).value || "",
    resume: resumeState ? resumeState.file : "",
    resume_from: resumeState && ((el("out") || {}).value || "") !== resumeState.home ? resumeState.home : "",
  };
  return {mode, model, machine, gpus, params};
}
function h200Bar(text, pct) {
  const width = Math.max(0, Math.min(100, Number(pct) || 0)).toFixed(1);
  return "<p class='meter'>" + esc(text || "") + "</p><div class='bar'><span style='width:" + width + "%'></span></div>";
}
function longRunTable(runs) {
  if (!runs.length) return "";
  const cols = runs.length;
  const fmt = v => (v === null || v === undefined) ? "-" : Number(v).toFixed(4);
  const mark = values => {
    const nums = values.filter(v => v !== null && v !== undefined);
    const low = nums.length > 1 ? Math.min.apply(null, nums) : null;
    return values.map(v => (v === null || v === undefined) ? "-" : (low !== null && v === low ? "<b>" + Number(v).toFixed(4) + "</b>" : Number(v).toFixed(4)));
  };
  const head = "<tr><th></th>" + runs.map(r => "<th>" + esc(r.label.split(" ")[0]) + "</th>").join("") + "</tr>";
  const row = (name, cells) => "<tr><th>" + name + "</th>" + cells.map(c => "<td>" + c + "</td>").join("") + "</tr>";
  const rows = [
    row("進度", runs.map(r => r.pct.toFixed(1) + "%")),
    row("第幾輪", runs.map(r => r.done ? "完成" : r.epoch + " / " + r.epochs)),
    row("訓練損失", runs.map(r => r.loss === null ? "-" : r.loss.toFixed(3))),
    row("跳步", runs.map(r => String(r.skipped))),
    row("起點", runs.map(r => fmt(r.base))),
  ];
  const most = Math.max.apply(null, runs.map(r => r.epochs || 0));
  for (let e = 1; e <= most; e++) {
    const vals = runs.map(r => {
      const v = r.epoch_holdout ? r.epoch_holdout[String(e)] : undefined;
      return v === undefined ? null : v;
    });
    if (vals.every(v => v === null) && e > 1) { rows.push(row("第 " + e + " 輪", vals.map(() => "-"))); continue; }
    rows.push(row("第 " + e + " 輪", mark(vals)));
  }
  rows.push(row("最新", mark(runs.map(r => r.latest))));
  rows.push(row("最佳", mark(runs.map(r => r.best))));
  return "<table class='cmp'>" + head + rows.join("") + "</table>";
}
function longSpan(seconds) {
  const total = Math.max(0, Math.round(seconds));
  const h = Math.floor(total / 3600), m = Math.floor((total % 3600) / 60);
  return h ? h + " 小時 " + m + " 分" : m + " 分";
}
function longRunBars(runs) {
  return runs.map(r => {
    const state = r.done ? "完成" : "第 " + r.epoch + " / " + r.epochs + " 輪　" + r.step + " / " + r.total + " 步（" + r.pct.toFixed(1) + "%）　已跑 " + longSpan(r.elapsed) + "　剩餘約 " + longSpan(r.remain || 0) + "　每步 " + r.step_s.toFixed(1) + " 秒";
    return h200Bar(r.label + "　" + state, r.pct);
  }).join("");
}
function paintH200(info) {
  const box = document.getElementById("h200-monitor");
  if (!box || !info) return;
  const mark = JSON.stringify(info);
  if (box.dataset.mark === mark) return;
  box.dataset.mark = mark;
  const abc = info.abc_v9;
  const abcHtml = abc ? "<p class='meter'>11.6 萬首轉 ABC 和 v9</p><p class='meter'>" + esc(abc.summary) + "</p>" + (abc.html || "") : "";
  box.innerHTML = "<p class='meter'>階段 " + esc(info.stage || "") + "　GPU " + esc(info.gpus || "") + "</p>"
    + abcHtml
    + h200Bar(info.gen_text, info.gen_pct)
    + (info.long_runs && info.long_runs.length
        ? "<p class='meter'>" + esc(info.long_note || "") + "</p>" + longRunBars(info.long_runs)
          + "<p class='meter'>各輪結束時的留出損失（越小越好，粗體是該列最好）</p>" + longRunTable(info.long_runs)
          + "<p class='meter'>" + esc(info.long_ref || "") + "</p>"
        : h200Bar(info.train_text, info.train_pct))
    + "<p class='meter'>TensorBoard</p><p><code>" + esc(info.tb_dir || "") + "</code></p><p>" + esc(info.tb_note || "") + "</p>";
}
let lastStatus = null;
function paintServers(data) {
  const board = document.getElementById("servers");
  if (!board) return;
  const machines = (data && data.machines) || [];
  const ids = machines.map(item => item.id).join("|");
  if (board.dataset.ids !== ids) {
    Object.keys(logState).forEach(key => {
      logState[key].shown = "";
      logState[key].at = 0;
    });
    board.dataset.ids = ids;
    const shellBox = document.body.dataset.standalone === "1" ? ""
      : '<div class="cmd-box"><div class="cmd-cwd-line"><span class="cmd-cwd">/home/ma-user/work/YuE2</span><button class="ghost cmd-home" type="button">回到 YuE2</button></div><div class="cmd-line"><textarea class="cmd-input" rows="4" spellcheck="false" placeholder="在上面的目錄執行。cd 會記住，多行依序跑"></textarea><button class="cmd-run" type="button">執行指令</button></div></div>';
    board.innerHTML = machines.map(item =>
      `<section class="server-row" data-host="${esc(item.id)}" data-log-pane="${esc(item.id)}"><span class="host-title"></span><span class="host-actions"></span><div class="pager"><button class="ghost view-toggle" type="button" title="切換日誌和進度">看進度</button><button class="ghost icon-btn log-prev" type="button" title="上一則" aria-label="上一則"><svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M10 3 L5 8 L10 13" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></button><select class="timepick log-pick" title="日誌時間"></select><button class="ghost icon-btn log-next" type="button" title="下一則" aria-label="下一則"><svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M6 3 L11 8 L6 13" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></button><button class="ghost icon-btn log-latest" type="button" title="最新任務日誌" aria-label="最新任務日誌"><svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M3 3 H13" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><path d="M8 13 V6 M5.2 8.6 L8 5.6 L10.8 8.6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></button><button class="ghost icon-btn log-copy" type="button" title="複製完整日誌" aria-label="複製完整日誌"><svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><rect x="6" y="2.5" width="7" height="8" rx="1.2" fill="none" stroke="currentColor" stroke-width="1.4"/><rect x="3" y="5.5" width="7" height="8" rx="1.2" fill="none" stroke="currentColor" stroke-width="1.4"/></svg></button><span class="meter log-note"></span><span class="meter prog-note"></span></div><div class="gpu-lines"></div><div class="prog-pane"></div><div class="log-pane"><p class="meter log-limit"></p><pre class="logtext">還沒有日誌</pre></div>${shellBox}</section>`
    ).join("");
  }
  machines.forEach(item => {
    const host = board.querySelector('[data-host="' + item.id + '"]');
    if (!host) return;
    const title = host.querySelector(".host-title");
    const titleText = ((((item.ssh || "").replace(/^ssh:\/\//, "")) + " " + (item.name || item.label || "")).trim() + " " + jobPhrase(item, data)).trim();
    if (title && title.textContent !== titleText) title.textContent = titleText;
    const actions = host.querySelector(".host-actions");
    const buttons = hostActions(item, data);
    if (actions && actions.dataset.mark !== buttons) {
      actions.dataset.mark = buttons;
      actions.innerHTML = buttons;
    }
    const lines = host.querySelector(".gpu-lines");
    const gpuHtml = item.html || '<p class="meter">尚未回報</p>';
    if (lines && lines.dataset.mark !== gpuHtml) {
      lines.dataset.mark = gpuHtml;
      lines.innerHTML = gpuHtml;
    }
    const prog = host.querySelector(".prog-pane");
    const progHtml = item.prog_html || '<p class="meter">尚未回報</p>';
    if (prog && prog.dataset.mark !== progHtml) {
      prog.dataset.mark = progHtml;
      prog.innerHTML = progHtml;
    }
    const progNote = host.querySelector(".prog-note");
    if (progNote && progNote.textContent !== (item.prog_note || "")) progNote.textContent = item.prog_note || "";
    const toggle = host.querySelector(".view-toggle");
    if (toggle) toggle.hidden = !item.has_prog;
    applyView(host, Boolean(item.has_prog));
    host.dataset.logLocal = item.local ? "1" : "";
    if (item.repo) host.dataset.repo = item.repo;
    const cwd = host.querySelector(".cmd-cwd");
    if (cwd && item.shell_cwd) cwd.textContent = item.shell_cwd;
  });
  paintWorkerLogs(data);
}
function viewKey(id) { return "yue2.view." + id; }
function applyView(host, allowed) {
  let mode = "";
  try { mode = window.localStorage.getItem(viewKey(host.dataset.host)) || ""; } catch (error) { mode = ""; }
  const prog = allowed && mode === "progress";
  host.classList.toggle("show-prog", prog);
  const toggle = host.querySelector(".view-toggle");
  if (toggle) toggle.textContent = prog ? "看日誌" : "看進度";
}
function setAllViews(mode) {
  document.querySelectorAll("#servers .server-row").forEach(function (host) {
    try { window.localStorage.setItem(viewKey(host.dataset.host), mode); } catch (error) {}
    const toggle = host.querySelector(".view-toggle");
    applyView(host, Boolean(toggle) && !toggle.hidden);
  });
}
function toggleView(host) {
  const next = host.classList.contains("show-prog") ? "log" : "progress";
  try { window.localStorage.setItem(viewKey(host.dataset.host), next); } catch (error) {}
  applyView(host, true);
}
function confirmRerun(button) {
  if (button.dataset.rerun !== "retrain_50k") return true;
  return window.confirm("重跑會先停掉這台的生成進程再重新開始。已生成的歌會保留，正在做的那幾首（最多 8 首）會重做。確定嗎？");
}
function paintWorkerLogs(data) {
  const host = document.querySelector('.server-row[data-log-local="1"]');
  if (!host) return;
  if (!data || data.worker_logs === undefined) return;
  const logs = data.worker_logs;
  let box = host.querySelector(".worker-logs");
  if (!logs.length) {
    if (box) box.remove();
    return;
  }
  if (!box) {
    box = document.createElement("div");
    box.className = "worker-logs";
    host.appendChild(box);
  }
  const ids = logs.map(item => item.id).join("|");
  if (box.dataset.ids !== ids) {
    box.dataset.ids = ids;
    box.innerHTML = logs.map(item =>
      '<div class="worker-log" data-worker="' + esc(item.id) + '"><h3>' + esc(item.title) + '</h3><pre class="logtext"></pre></div>'
    ).join("");
  }
  logs.forEach(item => {
    const pre = box.querySelector('[data-worker="' + item.id + '"] pre');
    if (!pre || pre.dataset.mark === item.text) return;
    const nearBottom = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 28;
    pre.dataset.mark = item.text;
    pre.textContent = item.text;
    if (nearBottom) pre.scrollTop = pre.scrollHeight;
  });
}
let last = "";
let treeMark = (document.getElementById("code-tree") || { dataset: {} }).dataset.mark || "";
let workerMark = "";
let seenHead = document.body.getAttribute("data-head") || "";
let taskSig = "";
let lisiSig = "";
let retrainPick = null;
let lisiPick = null;
function retrainChecked() {
  const box = document.getElementById("retrain-pick");
  if (!box) return null;
  return [...box.querySelectorAll("input")].filter(input => input.checked).map(input => input.value);
}
function lisiChecked() {
  const box = document.getElementById("lisi-pick");
  if (!box) return null;
  return [...box.querySelectorAll("input")].filter(input => input.checked).map(input => input.value);
}
function restoreLisiPick() {
  if (!lisiPick) return;
  const box = document.getElementById("lisi-pick");
  if (!box) return;
  const chosen = new Set(lisiPick);
  box.querySelectorAll("input").forEach(input => { input.checked = chosen.has(input.value); });
}
function restoreRetrainPick() {
  if (!retrainPick) return;
  const box = document.getElementById("retrain-pick");
  if (!box) return;
  const chosen = new Set(retrainPick);
  box.querySelectorAll("input").forEach(input => { input.checked = chosen.has(input.value); });
}
function detachDoneIds() {
  const box = document.getElementById("done-ids-wrap");
  const board = document.getElementById("task-board");
  if (box && board && board.contains(box)) board.parentElement.insertBefore(box, board.nextSibling);
}
function attachDoneIds() {
  const card = document.querySelector("#task-board details.task-card");
  const box = document.getElementById("done-ids-wrap");
  if (card && box) card.appendChild(box);
}
let sawJob = false;
const logState = {};
function stateFor(kind) {
  if (!kind) return null;
  if (!logState[kind]) logState[kind] = { selected: "", shown: "", at: 0, rows: [] };
  return logState[kind];
}
function localLogKind() {
  const pane = document.querySelector('.server-row[data-log-local="1"]');
  return pane ? pane.dataset.logPane : "";
}
function paneRoot(kind) {
  if (!kind) return null;
  return document.querySelector('.server-row[data-log-pane="' + kind + '"]');
}
function isTaskLog(row) {
  const name = row && row.name ? row.name : "";
  return name.indexOf("panel.log") < 0;
}
function pinLog(area, state) {
  const pin = function () {
    state.pinning = true;
    area.scrollTop = area.scrollHeight;
    state.pinning = false;
  };
  pin();
  requestAnimationFrame(pin);
}
async function showPaneLog(kind, name, bytes) {
  const root = paneRoot(kind);
  const state = stateFor(kind);
  if (!root || !state) return;
  const fold = root.closest("details");
  const area = root.querySelector(".logtext");
  if (!area) return;
  if (fold && !fold.open) return;
  if (state.pinned !== name) {
    state.pinned = name;
    state.stick = true;
  }
  if (!area.dataset.stickBound) {
    area.dataset.stickBound = "1";
    area.addEventListener("scroll", function () {
      const current = stateFor(kind);
      if (!current || current.pinning) return;
      current.stick = area.scrollHeight - area.scrollTop - area.clientHeight < 48;
    });
  }
  if (!name) {
    area.textContent = "還沒有日誌";
    state.shown = "";
    return;
  }
  const mark = name + ":" + bytes;
  if (mark === state.shown) {
    if (state.stick !== false) pinLog(area, state);
    return;
  }
  if (Date.now() - state.at < 5000) return;
  state.at = Date.now();
  state.shown = mark;
  const response = await fetch("/api/log/" + encodeURIComponent(name));
  const payload = await response.json();
  const clipped = clipLog(payload.text || "");
  if (area.textContent !== clipped.text) area.textContent = clipped.text;
  if (state.stick !== false) pinLog(area, state);
  const limit = root.querySelector(".log-limit");
  if (limit) {
    const total = payload.bytes || 0;
    limit.textContent = (payload.truncated || clipped.clipped)
      ? "只顯示最後 " + Math.min(200, clipped.total) + " 行，全文 " + (total / (1024 * 1024)).toFixed(1) + " MB"
      : "";
  }
}
function clipLog(text) {
  const lines = String(text || "").split("\n");
  if (lines.length <= 200) return { text: lines.join("\n"), total: lines.length, clipped: false };
  return { text: lines.slice(-200).join("\n"), total: lines.length, clipped: true };
}
function paintPane(kind, rows, forceName) {
  const root = paneRoot(kind);
  const state = stateFor(kind);
  if (!root || !state) return;
  state.rows = rows || [];
  const pick = root.querySelector(".log-pick");
  if (!pick) return;
  const sig = state.rows.map(row => row.name).join("|");
  if (pick.dataset.sig !== sig) {
    pick.dataset.sig = sig;
    pick.innerHTML = state.rows.map(row =>
      `<option value="${esc(row.name)}">${esc(row.mtime)}</option>`
    ).join("");
  }
  if (forceName && state.rows.some(row => row.name === forceName)) state.selected = forceName;
  if (!state.selected || !state.rows.some(row => row.name === state.selected)) {
    const task = state.rows.find(isTaskLog);
    state.selected = task ? task.name : (state.rows[0] ? state.rows[0].name : "");
  }
  if (state.selected) pick.value = state.selected;
  pick.onchange = function () {
    state.selected = pick.value;
    state.shown = "";
    state.at = 0;
    const row = state.rows.find(item => item.name === state.selected);
    showPaneLog(kind, state.selected, row ? row.bytes : 0);
  };
  const chosen = state.rows.find(row => row.name === state.selected);
  showPaneLog(kind, state.selected, chosen ? chosen.bytes : 0);
}
function stepPane(kind, direction) {
  const state = stateFor(kind);
  const root = paneRoot(kind);
  if (!state || !root) return;
  const index = state.rows.findIndex(row => row.name === state.selected);
  const next = index + direction;
  if (next < 0 || next >= state.rows.length) return;
  state.selected = state.rows[next].name;
  state.shown = "";
  state.at = 0;
  const pick = root.querySelector(".log-pick");
  if (pick) pick.value = state.selected;
  showPaneLog(kind, state.selected, state.rows[next].bytes);
}
function jumpLatest(kind) {
  const state = stateFor(kind);
  const root = paneRoot(kind);
  if (!state || !root) return;
  const task = state.rows.find(isTaskLog);
  if (!task) return;
  state.selected = task.name;
  state.shown = "";
  state.at = 0;
  const pick = root.querySelector(".log-pick");
  if (pick) pick.value = task.name;
  showPaneLog(kind, task.name, task.bytes);
}
async function copyFullLog(name, note) {
  if (!name) {
    if (note) note.textContent = "沒有日誌";
    return;
  }
  const response = await fetch("/api/log-full/" + encodeURIComponent(name));
  const data = await response.json();
  if (!response.ok) {
    if (note) note.textContent = data.error || "無法複製";
    return;
  }
  if (data.too_big) {
    const text = document.getElementById("log-big-text");
    const box = document.getElementById("log-notice");
    const download = document.getElementById("log-download");
    if (text) text.textContent = "這份日誌有 " + data.lines + " 行，超過 10000 行。可以下載檔案，也可以關閉不下載。";
    if (download) download.dataset.name = name;
    if (box) box.hidden = false;
    return;
  }
  const full = data.text || "";
  try {
    await navigator.clipboard.writeText(full);
  } catch (error) {
    const area = document.createElement("textarea");
    area.value = full;
    document.body.appendChild(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }
  if (note) note.textContent = "已複製 " + data.lines + " 行";
}
const serverFold = document.querySelector('details[data-fold="gpu"]');
if (serverFold) {
  serverFold.addEventListener("click", function (event) {
    const all = event.target.closest("button[data-all-view]");
    if (all) { setAllViews(all.dataset.allView); return; }
    const home = event.target.closest(".cmd-home");
    if (home) {
      const row = event.target.closest(".server-row");
      const repo = (row && row.dataset.repo) || "/home/ma-user/work/YuE2";
      runShell(row.dataset.host, "cd " + repo, row.querySelector(".log-note"));
      return;
    }
    const cmd = event.target.closest(".cmd-run");
    if (cmd) {
      const row = event.target.closest(".server-row");
      const area = row && row.querySelector(".cmd-input");
      runShell(row.dataset.host, area ? area.value : "", row.querySelector(".log-note"));
      return;
    }
    const copyAll = event.target.closest("button[data-copy-all]");
    if (copyAll) { copyAllMachines(copyAll); return; }
    const syncCode = event.target.closest("button[data-sync-code]");
    if (syncCode) { openSyncCode(); return; }
    const row = event.target.closest(".server-row");
    if (row && event.target.closest(".pager, .log-pane")) {
      const kind = row.dataset.logPane;
      if (event.target.closest(".view-toggle")) toggleView(row);
      else if (event.target.closest(".log-prev")) stepPane(kind, -1);
      else if (event.target.closest(".log-next")) stepPane(kind, 1);
      else if (event.target.closest(".log-latest")) jumpLatest(kind);
      else if (event.target.closest(".log-copy")) {
        const state = stateFor(kind);
        copyFullLog(state ? state.selected : "", row.querySelector(".log-note"));
      }
      return;
    }
    const stop = event.target.closest("button[data-stop]");
    const rerun = event.target.closest("button[data-rerun]");
    const button = event.target.closest("button[data-job]");
    if (stop && !stop.disabled) {
      const which = stop.dataset.stop;
      const url = (!which || which === "1" ? "/api/stop" : "/api/stop/" + encodeURIComponent(which)) + machineQuery(stop);
      controlJob(url, "正在停止");
      return;
    }
    if (rerun && !rerun.disabled) { if (confirmRerun(rerun)) controlJob("/api/rerun/" + encodeURIComponent(rerun.dataset.rerun) + machineQuery(rerun), "正在重跑"); return; }
    if (button && !button.disabled) runJob(button.dataset.job, button.dataset.machine);
  });
  serverFold.addEventListener("toggle", function () {
    if (!serverFold.open) return;
    Object.keys(logState).forEach(kind => {
      const state = logState[kind];
      state.shown = "";
      state.at = 0;
      const row = state.rows.find(item => item.name === state.selected);
      showPaneLog(kind, state.selected, row ? row.bytes : 0);
    });
  });
}
const logDownload = document.getElementById("log-download");
if (logDownload) logDownload.onclick = function () {
  const name = logDownload.dataset.name || "";
  if (!name) return;
  const link = document.createElement("a");
  link.href = "/api/log-file/" + encodeURIComponent(name);
  link.download = name.split(":").pop() || "log.txt";
  document.body.appendChild(link);
  link.click();
  link.remove();
};
const logClose = document.getElementById("log-close");
if (logClose) logClose.onclick = function () {
  const box = document.getElementById("log-notice");
  if (box) box.hidden = true;
};
let replyTimes = [];
let replyIndex = -1;
let replyStamp = (document.getElementById("reply") || { dataset: {} }).dataset.stamp || "";
const replyCache = {};
const replyText = {};
function replyCurrent() {
  return replyIndex < 0 ? replyTimes.length - 1 : replyIndex;
}
function storeReply(index, data) {
  replyCache[index] = data.html || "";
  replyText[index] = data.text || "";
}
async function showReply() {
  const box = document.getElementById("reply");
  const pick = document.getElementById("reply-pick");
  const index = replyCurrent();
  if (!box || index < 0) return;
  if (pick) pick.value = String(index);
  if (replyCache[index] === undefined) {
    try {
      const response = await fetch("/api/reply/" + index);
      storeReply(index, await response.json());
    } catch (error) {
      return;
    }
    if (replyCurrent() !== index) return;
  }
  box.innerHTML = replyCache[index];
}
function fillReplyPick() {
  const pick = document.getElementById("reply-pick");
  if (!pick) return;
  pick.innerHTML = replyTimes.map((time, index) =>
    `<option value="${index}">${esc(time || ("第 " + (index + 1) + " 則"))}</option>`
  ).join("");
  pick.onchange = function () { goReply(Number(pick.value)); };
}
function goReply(index) {
  if (index < 0 || index >= replyTimes.length) return;
  replyIndex = index === replyTimes.length - 1 ? -1 : index;
  showReply();
}
async function loadReplies() {
  let data;
  try {
    data = await (await fetch("/api/replies")).json();
  } catch (error) {
    return;
  }
  replyTimes = data.times || [];
  replyStamp = data.stamp || replyStamp;
  Object.keys(replyCache).forEach(key => { delete replyCache[key]; });
  storeReply(replyTimes.length - 1, {html: data.latest_html || "", text: data.latest_text || ""});
  fillReplyPick();
  showReply();
}
const replyPrev = document.getElementById("reply-prev");
const replyNext = document.getElementById("reply-next");
if (replyPrev) replyPrev.onclick = function () { goReply(replyCurrent() - 1); };
if (replyNext) replyNext.onclick = function () { goReply(replyCurrent() + 1); };
const replyLatest = document.getElementById("reply-latest");
if (replyLatest) replyLatest.onclick = function () { goReply(replyTimes.length - 1); };
const replyCopy = document.getElementById("reply-copy");
if (replyCopy) replyCopy.onclick = async function () {
  const note = document.getElementById("reply-copy-note");
  const text = replyText[replyCurrent()] || "";
  if (!text) { if (note) note.textContent = "沒有回答"; return; }
  try {
    await navigator.clipboard.writeText(text);
  } catch (error) {
    const area = document.createElement("textarea");
    area.value = text;
    document.body.appendChild(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }
  if (note) note.textContent = "已複製 " + text.length + " 字";
};
function paintReplies(stamp) {
  if (stamp && stamp !== replyStamp) loadReplies();
}
loadReplies();
document.querySelector('details[data-fold="task"]').addEventListener("click", event => {
  const upload = event.target.closest("button[data-upload]");
  const collect = event.target.closest("button[data-ids]");
  const pkgs = event.target.closest("button[data-pkgs]");
  const stop = event.target.closest("button[data-stop]");
  const rerun = event.target.closest("button[data-rerun]");
  const button = event.target.closest("button[data-job]");
  if (pkgs && !pkgs.disabled) { installLisiPkgs(); return; }
  if (upload && !upload.disabled) { controlJob("/api/retrain-upload", "正在上傳"); return; }
  if (collect && !collect.disabled) { collectIds(); return; }
  if (stop && !stop.disabled) {
    const which = stop.dataset.stop;
    const url = (!which || which === "1" ? "/api/stop" : "/api/stop/" + encodeURIComponent(which)) + machineQuery(stop);
    controlJob(url, "正在停止");
    return;
  }
  if (rerun && !rerun.disabled) { if (confirmRerun(rerun)) controlJob("/api/rerun/" + encodeURIComponent(rerun.dataset.rerun) + machineQuery(rerun), "正在重跑"); return; }
  if (button && !button.disabled) {
    if (button.dataset.job === "retrain_50k" && !button.dataset.machine) { startChosenRetrain(); return; }
    if (button.dataset.job === "lisi_abc_v9" && !button.dataset.machine) { startChosenLisi(); return; }
    runJob(button.dataset.job, button.dataset.machine);
  }
});
const copyIds = document.getElementById("copy-ids");
if (copyIds) copyIds.onclick = async function () {
  const area = document.getElementById("done-ids");
  const text = ((area && area.value) || "").trim();
  const note = document.getElementById("done-ids-note");
  if (!text) { if (note) note.textContent = "還沒有 id"; return; }
  try {
    await navigator.clipboard.writeText(text + "\n");
  } catch (error) {
    area.removeAttribute("readonly");
    area.select();
    document.execCommand("copy");
    area.setAttribute("readonly", "readonly");
  }
  if (note) note.textContent = "已複製 " + text.split("\n").filter(Boolean).length + " 個 id";
};
const trainGpus = document.getElementById("train-gpus");
attachDoneIds();
if (trainGpus && !trainGpus.childElementCount) {
  for (let gpu = 0; gpu < 8; gpu++) {
    const label = document.createElement("label");
    label.className = "pick";
    label.innerHTML = `<input type="checkbox" value="${gpu}" checked> GPU ${gpu}`;
    trainGpus.appendChild(label);
  }
}
const trainAll = document.getElementById("train-all");
if (trainAll) trainAll.onclick = function () {
  const boxes = [...document.querySelectorAll("#train-gpus input")];
  const allOn = boxes.every(input => input.checked);
  boxes.forEach(input => { input.checked = !allOn; });
  trainAll.textContent = allOn ? "全選 GPU select all" : "取消全選 clear";
};
function trainStamp() {
  const now = new Date();
  const pad = function (value) { return String(value).padStart(2, "0"); };
  return now.getFullYear() + pad(now.getMonth() + 1) + pad(now.getDate())
    + "-" + pad(now.getHours()) + pad(now.getMinutes()) + pad(now.getSeconds());
}
function trainOutPath(mode, prefix) {
  const name = prefix === "top-" ? (mode === "smoke" ? "top8-smoke" : "top8") : (mode === "smoke" ? "smoke" : "full");
  return "/cache/yue2_ckpts/llm-suno12w/" + name + "-" + trainStamp();
}
const trainOut = document.getElementById("train-out");
const trainMode = document.getElementById("train-mode");
if (trainOut && trainMode) {
  const refreshOut = function () {
    if (trainOut.dataset.touched) return;
    trainOut.value = trainOutPath(trainMode.value);
  };
  refreshOut();
  trainMode.addEventListener("change", refreshOut);
  trainOut.addEventListener("input", function () { trainOut.dataset.touched = "1"; });
}
async function startTrainForm(prefix) {
  const el = (name) => document.getElementById(prefix + name);
  const out = el("out");
  const mode = el("mode");
  if (out && mode && !out.dataset.touched) out.value = trainOutPath(mode.value, prefix);
  const choice = selectedTrain(prefix);
  const note = el("note");
  if (!choice.gpus.length) {
    if (note) note.textContent = "請至少選一張卡";
    return;
  }
  const server = (el("server") || {}).selectedOptions;
  const serverName = server && server[0] ? server[0].textContent : "這台";
  const modeName = choice.mode === "smoke" ? "短試" : "正式訓練";
  const resumed = resumeByPrefix[prefix];
  if (((el("model") || {}).value || "").startsWith("step|") && !resumed) {
    if (note) note.textContent = "這個 step 沒有當時的訓練參數，不能續訓";
    return;
  }
  const modelName = choice.model === "merged" ? "合併 L2" : (String(choice.model).indexOf("ckpt|") === 0 ? choice.model.slice(5) : "原版基模");
  const resumeText = resumed ? ("從 step " + resumed.step + " 續訓，輸出 " + resumed.out + "。") : "";
  const topNote = Number(choice.params.top_layers) > 0 ? ("，最後 " + choice.params.top_layers + " 層全參數，層 lr " + choice.params.lr_layers) : "";
  if (!window.confirm(resumeText + serverName + "，" + modeName + "，" + modelName + "，GPU " + choice.gpus.join("、")
      + "。輪數 " + choice.params.epochs + "，rank " + choice.params.rank + "，alpha " + choice.params.alpha
      + "，LoRA lr " + choice.params.lr_lora + "，songs/step " + choice.params.accum + "，micro-batch "
      + choice.params.micro + "，holdout " + choice.params.holdout + "，eval every " + choice.params.eval_every
      + "，save every " + choice.params.save_every + topNote
      + (choice.params.save_best ? "，save best" : "") + "。輸出 " + choice.params.out + "。確定嗎？")) return;
  if (note) note.textContent = "正在啟動";
  const response = await fetch("/api/train", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(choice),
  });
  let data = {};
  try { data = await response.json(); } catch (error) { data = {}; }
  if (note) note.textContent = response.ok ? (data.note || "已開始") : (data.error || "無法啟動");
  refresh();
}
const trainStart = document.getElementById("train-start");
if (trainStart) trainStart.onclick = function () { startTrainForm("train-"); };
const trainStop = document.getElementById("train-stop");
if (trainStop) trainStop.onclick = function () { controlJob("/api/stop/suno_train", "正在停止訓練"); };
async function loadTrainRun(name) {
  if (!name) return;
  const response = await fetch("/api/train-run?name=" + encodeURIComponent(name));
  if (!response.ok) return;
  const data = await response.json();
  if (!data.row) return;
  trainRunCache[name] = data.row;
  if (lastStatus) paintTrain(lastStatus);
}
async function startTrainListen(all, prefix) {
  prefix = prefix || "train-";
  const el = (name) => document.getElementById(prefix + name);
  const note = el("infer-note");
  const pick = el("ckpt");
  const gpus = [...document.querySelectorAll("#" + prefix + "infer-gpus input:checked")].map(input => Number(input.value));
  const songs = Number((el("listen-n") || {}).value || 2);
  const prompts = (el("prompts") || {}).value || "";
  const out = (pick && pick.dataset.out) || (el("out") || {}).value || "";
  const step = all ? "all" : ((pick || {}).value || "");
  if (!gpus.length) {
    if (note) note.textContent = "請至少選一張推理卡";
    return;
  }
  if (!out || (!all && !step)) {
    if (note) note.textContent = "還沒有可推理的權重";
    return;
  }
  if (!window.confirm((all ? "全部 step 加基模" : step + " 加基模") + "，" + songs + " 首，GPU " + gpus.join("、") + "。不同 step 會分到這些卡上。確定嗎？")) return;
  if (note) note.textContent = "正在啟動推理";
  const response = await fetch("/api/train-listen", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({out, step, gpus, songs, prompts, machine: (el("server") || {}).value || ""}),
  });
  let data = {};
  try { data = await response.json(); } catch (error) { data = {}; }
  if (note) note.textContent = response.ok ? (data.note || "已開始，完成後打開對聽頁") : (data.error || "無法啟動");
  refresh();
}
const inferOne = document.getElementById("train-infer-one");
const inferAll = document.getElementById("train-infer-all");
if (inferOne) inferOne.onclick = function () { startTrainListen(false); };
if (inferAll) inferAll.onclick = function () { startTrainListen(true); };
const inferGpus = document.getElementById("train-infer-gpus");
if (inferGpus && !inferGpus.childElementCount) {
  for (let gpu = 0; gpu < 8; gpu++) {
    const label = document.createElement("label");
    label.className = "pick";
    label.innerHTML = `<input type="checkbox" value="${gpu}"${gpu === 0 ? " checked" : ""}> GPU ${gpu}`;
    inferGpus.appendChild(label);
  }
}
const inferAllGpus = document.getElementById("train-infer-gpus-all");
if (inferAllGpus) inferAllGpus.onclick = function () {
  const boxes = [...document.querySelectorAll("#train-infer-gpus input")];
  const allOn = boxes.every(input => input.checked);
  boxes.forEach(input => { input.checked = !allOn; });
};
const trainRun = document.getElementById("train-run");
if (trainRun) trainRun.onchange = function () {
  trainRunPicks["train-"] = trainRun.value;
  const link = document.getElementById("train-listen-link");
  if (link) link.href = "/train-listen?run=" + encodeURIComponent(trainRun.value);
  loadTrainRun(trainRun.value);
  refresh();
};
const RESUME_LOCKS = ["train-mode", "train-epochs", "train-rank", "train-alpha", "train-lr-lora", "train-lr-codec", "train-max-len", "train-accum", "train-micro", "train-holdout", "train-eval-every", "train-save-every", "train-warmup", "train-save-best"];
let resumeState = null;
const resumeByPrefix = {"train-": null, "top-": null};
let baseRuns = [];
function setLocked(on) {
  RESUME_LOCKS.forEach(id => {
    const node = document.getElementById(id);
    if (!node) return;
    node.disabled = on;
    node.classList.toggle("is-locked", on);
  });
}
function syncStartButton() {
  const button = document.getElementById("train-start");
  if (!button) return;
  button.textContent = resumeState ? ("從 step " + resumeState.step + " 續訓") : "開始訓練 start";
  const keep = document.getElementById("train-out-keep");
  if (keep) keep.hidden = !resumeState;
}
function refreshResumeHint() {
  const hint = document.getElementById("train-resume-hint");
  if (!hint) return;
  if (!resumeState) {
    hint.hidden = true;
    hint.textContent = "";
    return;
  }
  const out = ((document.getElementById("train-out") || {}).value || "").replace(/\/+$/, "");
  const home = (resumeState.home || "").replace(/\/+$/, "");
  const same = out === home;
  let text = "這是續訓工作，使用當前鎖定的參數。";
  if (same && resumeState.higher > resumeState.step) {
    text += " 這個目錄還有更高的 step " + resumeState.higher + "。用同一條輸出路徑續訓，會刪掉曲線裡比 " + resumeState.step + " 大的點，之後存檔也可能蓋掉更高 step 的權重。";
  } else if (!same) {
    text += " 新路徑只接著往後記，不會改舊目錄裡的曲線和權重。";
  }
  hint.hidden = false;
  hint.textContent = text;
}
function fillResume(run, file) {
  const note = document.getElementById("train-note");
  const cfg = run.config || {};
  const step = Number((file.match(/adapter_step(\d+)/) || [])[1] || 0);
  if (cfg.EPOCHS == null || cfg.RANK == null) {
    resumeState = null;
    resumeByPrefix["train-"] = null;
    setLocked(false);
    syncStartButton();
    refreshResumeHint();
    if (note) note.textContent = "這個 step 沒有當時的訓練參數，不能續訓";
    return;
  }
  const set = (id, value) => {
    if (value == null || value === "") return;
    const node = document.getElementById(id);
    if (node) node.value = value;
  };
  set("train-epochs", cfg.EPOCHS);
  set("train-rank", cfg.RANK);
  set("train-alpha", cfg.ALPHA);
  set("train-lr-lora", cfg.LR_LORA);
  set("train-lr-codec", cfg.LR_CODEC);
  set("train-max-len", cfg.MAX_LEN);
  set("train-accum", cfg.ACCUM);
  set("train-micro", cfg.MICRO);
  set("train-holdout", cfg.HOLDOUT_N);
  set("train-eval-every", cfg.EVAL_EVERY);
  set("train-save-every", cfg.SAVE_EVERY);
  set("train-warmup", cfg.WARMUP);
  set("train-mode", cfg.SMOKE ? "smoke" : "full");
  const saveBest = document.getElementById("train-save-best");
  if (saveBest && "SAVE_BEST" in cfg) saveBest.checked = Boolean(cfg.SAVE_BEST);
  const modelPath = String(cfg.model || "");
  const base = modelPath.includes("YuE2-3B") && !modelPath.includes("merged") ? "base" : "merged";
  const higher = (run.ckpts || []).reduce((best, item) => Math.max(best, item.step || 0), 0);
  const out = document.getElementById("train-out");
  if (out) { out.value = run.out; out.dataset.touched = "1"; }
  resumeState = {file, home: run.out, run: run.name, step, base, higher};
  resumeByPrefix["train-"] = resumeState;
  setLocked(true);
  syncStartButton();
  refreshResumeHint();
  trainRunPicks["train-"] = run.name;
  const view = document.getElementById("train-run");
  if (view && [...view.options].some(option => option.value === run.name)) view.value = run.name;
  if (note) note.textContent = "";
  refresh();
}
function leaveResume() {
  const was = resumeState;
  resumeState = null;
  resumeByPrefix["train-"] = null;
  setLocked(false);
  syncStartButton();
  refreshResumeHint();
  const out = document.getElementById("train-out");
  if (was && out) {
    delete out.dataset.touched;
    if (trainMode) out.value = trainOutPath(trainMode.value);
  }
}
function useFreshOutput(prefix) {
  prefix = prefix || "train-";
  const out = document.getElementById(prefix + "out");
  const mode = document.getElementById(prefix + "mode");
  if (!out || !mode) return;
  out.value = trainOutPath(mode.value, prefix);
  out.dataset.touched = "1";
  refreshResumeHint();
}
function useOldOutput() {
  const out = document.getElementById("train-out");
  if (!out || !resumeState) return;
  out.value = resumeState.home;
  out.dataset.touched = "1";
  refreshResumeHint();
}
function paintBaseModels(data, prefix) {
  prefix = prefix || "train-";
  const pick = document.getElementById(prefix + "model");
  if (!pick) return;
  baseRuns = (data && data.train && data.train.runs) || [];
  const bases = (data && data.train && data.train.bases) || [];
  const marks = ["merged", "base"];
  bases.forEach(item => marks.push(item.id));
  if (prefix !== "top-") baseRuns.forEach(run => (run.ckpts || []).forEach(item => marks.push("step|" + run.name + "|" + item.file)));
  const mark = marks.join(",");
  if (pick.dataset.mark === mark) return;
  const current = pick.value;
  pick.dataset.mark = mark;
  pick.innerHTML = "";
  [["merged", "合併 L2 merged"], ["base", "原版 base"]].forEach(pair => {
    const option = document.createElement("option");
    option.value = pair[0];
    option.textContent = pair[1];
    pick.appendChild(option);
  });
  bases.forEach(item => {
    const option = document.createElement("option");
    option.value = item.id;
    option.textContent = "合併目錄 " + item.label;
    pick.appendChild(option);
  });
  if (prefix !== "top-") baseRuns.forEach(run => (run.ckpts || []).forEach(item => {
    const option = document.createElement("option");
    option.value = "step|" + run.name + "|" + item.file;
    option.textContent = "step " + item.step + "　" + run.name;
    pick.appendChild(option);
  }));
  if ([...pick.options].some(option => option.value === current)) pick.value = current;
  else if (prefix === "top-") {
    const preferred = [...pick.options].reverse().find(option => String(option.value).indexOf("merged-step") >= 0);
    if (preferred) pick.value = preferred.value;
  }
}
function chooseBaseModel() {
  const pick = document.getElementById("train-model");
  const raw = (pick && pick.value) || "merged";
  if (!raw.startsWith("step|")) {
    leaveResume();
    return;
  }
  const parts = raw.split("|");
  const run = baseRuns.find(item => item.name === parts[1]);
  if (!run) return;
  fillResume(run, parts[2]);
}
const trainModel = document.getElementById("train-model");
if (trainModel) trainModel.addEventListener("change", chooseBaseModel);
const trainOutNow = document.getElementById("train-out-now");
if (trainOutNow) trainOutNow.onclick = function (event) { event.preventDefault(); useFreshOutput(); };
const trainOutKeep = document.getElementById("train-out-keep");
if (trainOutKeep) trainOutKeep.onclick = function (event) { event.preventDefault(); useOldOutput(); };
const trainOutField = document.getElementById("train-out");
if (trainOutField) trainOutField.addEventListener("input", refreshResumeHint);
function duplicateTrainForm() {
  const source = document.getElementById("train-box");
  const pane = document.getElementById("task-pane-top");
  if (!source || !pane || document.getElementById("top-box")) return;
  const copy = source.cloneNode(true);
  copy.querySelectorAll("[id]").forEach(node => {
    if (node.id.indexOf("train-") === 0) node.id = "top-" + node.id.slice(6);
  });
  copy.id = "top-box";
  const summary = copy.querySelector("summary");
  if (summary) summary.textContent = "最後 8 層全參數";
  const intro = copy.querySelector(":scope > .meter");
  if (intro) intro.textContent = "從合併後的權重接著訓。凍結第 0–19 層，第 20–27 層的注意力和 MLP 全參數。基模請在輸出前先合併，並把輸出路徑指到新目錄。";
  pane.appendChild(copy);
  const set = (name, value) => { const node = document.getElementById("top-" + name); if (node) node.value = value; };
  set("top-layers", "8");
  set("lr-layers", "0.00002");
  set("lr-codec", "0.00008");
  set("warmup", "500");
  set("micro", "2");
  set("holdout", "320");
  const save = document.getElementById("top-save-best");
  if (save) save.checked = true;
}
function bindCopiedTrain(prefix) {
  const el = (name) => document.getElementById(prefix + name);
  const gpus = el("gpus");
  if (gpus && !gpus.childElementCount) {
    for (let gpu = 0; gpu < 8; gpu++) {
      const label = document.createElement("label");
      label.className = "pick";
      label.innerHTML = `<input type="checkbox" value="${gpu}" checked> GPU ${gpu}`;
      gpus.appendChild(label);
    }
  }
  const all = el("all");
  if (all) all.onclick = function () {
    const boxes = [...document.querySelectorAll("#" + prefix + "gpus input")];
    const allOn = boxes.every(input => input.checked);
    boxes.forEach(input => { input.checked = !allOn; });
    all.textContent = allOn ? "全選 GPU select all" : "取消全選 clear";
  };
  const mode = el("mode");
  const out = el("out");
  if (out && mode && !out.dataset.touched) {
    const refreshOut = function () {
      if (out.dataset.touched) return;
      out.value = trainOutPath(mode.value, prefix);
    };
    refreshOut();
    mode.addEventListener("change", refreshOut);
  }
  const now = el("out-now");
  if (now) now.onclick = function (event) { event.preventDefault(); useFreshOutput(prefix); };
  const start = el("start");
  if (start) start.onclick = function () { startTrainForm(prefix); };
  const stop = el("stop");
  if (stop) stop.onclick = function () { controlJob("/api/stop/suno_train", "正在停止訓練"); };
  const inferHost = el("infer-gpus");
  if (inferHost && !inferHost.childElementCount) {
    for (let gpu = 0; gpu < 8; gpu++) {
      const label = document.createElement("label");
      label.className = "pick";
      label.innerHTML = `<input type="checkbox" value="${gpu}"${gpu === 0 ? " checked" : ""}> GPU ${gpu}`;
      inferHost.appendChild(label);
    }
  }
  const inferAllGpus = el("infer-gpus-all");
  if (inferAllGpus) inferAllGpus.onclick = function () {
    const boxes = [...document.querySelectorAll("#" + prefix + "infer-gpus input")];
    const allOn = boxes.every(input => input.checked);
    boxes.forEach(input => { input.checked = !allOn; });
  };
  const one = el("infer-one");
  const every = el("infer-all");
  if (one) one.onclick = function () { startTrainListen(false, prefix); };
  if (every) every.onclick = function () { startTrainListen(true, prefix); };
  const run = el("run");
  if (run) run.onchange = function () {
    trainRunPicks[prefix] = run.value;
    const link = el("listen-link");
    if (link) link.href = "/train-listen?run=" + encodeURIComponent(run.value);
    loadTrainRun(run.value);
    refresh();
  };
}
duplicateTrainForm();
bindCopiedTrain("top-");
const inferGpuHost = document.getElementById("infer-gpus");
if (inferGpuHost && !inferGpuHost.childElementCount) {
  for (let gpu = 0; gpu < 8; gpu++) {
    const label = document.createElement("label");
    label.className = "pick";
    label.innerHTML = `<input type="checkbox" value="${gpu}"${gpu === 0 ? " checked" : ""}> GPU ${gpu}`;
    inferGpuHost.appendChild(label);
  }
}
const inferGpuAll = document.getElementById("infer-gpus-all");
if (inferGpuAll) inferGpuAll.onclick = function () {
  const boxes = [...document.querySelectorAll("#infer-gpus input")];
  const allOn = boxes.every(input => input.checked);
  boxes.forEach(input => { input.checked = !allOn; });
};
const inferAdd = document.getElementById("infer-add-song");
if (inferAdd) inferAdd.onclick = function () { addInferSong(); };
const inferLoad = document.getElementById("infer-load-prompts");
if (inferLoad) inferLoad.onclick = async function () {
  const note = document.getElementById("infer-note");
  const response = await fetch("/api/prompt-files");
  let data = {};
  try { data = await response.json(); } catch (error) { data = {}; }
  const songs = data.songs || [];
  if (!songs.length) { if (note) note.textContent = "test_prompts 裡沒有可用的 json"; return; }
  const host = document.getElementById("infer-songs");
  if (host) host.innerHTML = "";
  const ids = document.getElementById("infer-ids");
  if (ids) ids.value = "";
  songs.forEach(addInferSong);
  applyInferSeeds();
  if (note) note.textContent = "已載入 " + songs.length + " 首";
};
async function loadFixedSongs() {
  const note = document.getElementById("infer-note");
  const response = await fetch("/api/fixed-listen");
  let data = {};
  try { data = await response.json(); } catch (error) { data = {}; }
  const songs = data.songs || [];
  if (!songs.length) { if (note) note.textContent = "固定三首還沒有放進 listen_fixed"; return; }
  const host = document.getElementById("infer-songs");
  if (host) host.innerHTML = "";
  const ids = document.getElementById("infer-ids");
  if (ids) ids.value = "";
  songs.forEach(addInferSong);
  if (note) note.textContent = "已載入固定 " + songs.length + " 首。abc 空著時仍是 cot=full 現寫樂譜。";
}
const inferFixed = document.getElementById("infer-load-fixed");
if (inferFixed) inferFixed.onclick = function () { loadFixedSongs(); };
loadFixedSongs();
const inferStart = document.getElementById("infer-start");
if (inferStart) inferStart.onclick = function () { startInfer(); };
const inferOut = document.getElementById("infer-out");
if (inferOut) {
  if (!/_20\d{6}-\d{6}$/.test(inferOut.value || "")) inferOut.value = "/cache/yue2_inference_outputs/infer_" + trainStamp();
  inferOut.addEventListener("input", function () { inferOut.dataset.touched = "1"; });
}
const inferOutNow = document.getElementById("infer-out-now");
if (inferOutNow) inferOutNow.onclick = function (event) {
  event.preventDefault();
  const field = document.getElementById("infer-out");
  if (!field) return;
  const stem = (field.value || "/cache/yue2_inference_outputs/infer").replace(/_20\d{6}-\d{6}$/, "").replace(/\/+$/, "");
  field.value = stem + "_" + trainStamp();
};
const inferServer = document.getElementById("infer-server");
if (inferServer) inferServer.addEventListener("change", function () {
  const host = document.getElementById("infer-bases");
  if (host) host.dataset.mark = "";
  if (lastStatus) paintInfer(lastStatus);
});
const inferAddCombo = document.getElementById("infer-add-combo");
if (inferAddCombo) inferAddCombo.onclick = function () { addInferCombo(); };
function inferSeedMode() {
  const picked = document.querySelector('input[name="infer-seed-mode"]:checked');
  return picked ? picked.value : "fixed";
}
function randomInferSeed() {
  const buf = new Uint32Array(1);
  if (window.crypto && window.crypto.getRandomValues) window.crypto.getRandomValues(buf);
  else buf[0] = Math.floor(Math.random() * 2000000000);
  return (buf[0] % 2000000000) + 1;
}
function applyInferSeeds() {
  const mode = inferSeedMode();
  const fixed = Number((document.getElementById("infer-seed-fixed") || {}).value || 831001);
  document.querySelectorAll("#infer-songs .infer-seed").forEach(input => {
    input.value = String(mode === "random" ? randomInferSeed() : (Number.isFinite(fixed) ? fixed : 831001));
  });
  const field = document.getElementById("infer-seed-fixed");
  if (field) field.disabled = mode === "random";
}
document.querySelectorAll('input[name="infer-seed-mode"]').forEach(input => {
  input.addEventListener("change", applyInferSeeds);
});
const inferSeedFill = document.getElementById("infer-seed-fill");
if (inferSeedFill) inferSeedFill.onclick = function () { applyInferSeeds(); };
applyInferSeeds();
const syncGo = document.getElementById("sync-go");
if (syncGo) syncGo.onclick = function () { syncCodeNorth(); };
const syncClose = document.getElementById("sync-close");
if (syncClose) syncClose.onclick = function () {
  const box = document.getElementById("sync-notice");
  if (box) box.hidden = true;
};
const inferListenRun = document.getElementById("infer-listen-run");
if (inferListenRun) inferListenRun.onchange = function () {
  if (lastStatus) paintInferOuts(lastStatus);
};
const inferListenServer = document.getElementById("infer-listen-server");
if (inferListenServer) inferListenServer.addEventListener("change", function () {
  const pick = document.getElementById("infer-listen-run");
  if (pick) pick.dataset.mark = "";
  if (lastStatus) paintInferOuts(lastStatus);
});
const inferSync = document.getElementById("infer-sync");
if (inferSync) inferSync.onclick = async function () {
  const hint = document.getElementById("infer-out-note");
  const machine = (document.getElementById("infer-listen-server") || {}).value || "";
  const run = (document.getElementById("infer-listen-run") || {}).value || "";
  if (hint) hint.textContent = "正在請對方打包";
  const response = await fetch("/api/infer-sync", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({machine, run}),
  });
  let data = {};
  try { data = await response.json(); } catch (error) { data = {}; }
  if (hint) hint.textContent = data.note || data.error || (response.ok ? "已開始同步" : "無法同步");
  refresh();
};
document.querySelectorAll(".task-tab").forEach(button => {
  button.onclick = function () {
    document.querySelectorAll(".task-tab").forEach(item => item.classList.toggle("on", item === button));
    document.querySelectorAll(".task-pane").forEach(pane => {
      pane.classList.toggle("on", pane.dataset.taskPane === button.dataset.taskTab);
    });
    refresh();
  };
});
const taskGrow = document.getElementById("task-grow");
const serverGrow = document.getElementById("server-grow");
const inferGrow = document.getElementById("infer-grow");
function syncGrowLabels() {
  if (taskGrow) taskGrow.textContent = document.body.classList.contains("task-tall") ? "收回" : "展開";
  if (serverGrow) serverGrow.textContent = document.body.classList.contains("server-tall") ? "收回" : "展開";
  if (inferGrow) inferGrow.textContent = document.body.classList.contains("infer-tall") ? "收回" : "展開";
}
if (taskGrow) taskGrow.onclick = function (event) {
  event.preventDefault();
  event.stopPropagation();
  document.body.classList.toggle("task-tall");
  if (document.body.classList.contains("task-tall")) document.body.classList.remove("infer-tall");
  syncGrowLabels();
};
if (serverGrow) serverGrow.onclick = function (event) {
  event.preventDefault();
  event.stopPropagation();
  document.body.classList.toggle("server-tall");
  syncGrowLabels();
};
if (inferGrow) inferGrow.onclick = function (event) {
  event.preventDefault();
  event.stopPropagation();
  document.body.classList.toggle("infer-tall");
  if (document.body.classList.contains("infer-tall")) document.body.classList.remove("task-tall");
  syncGrowLabels();
};
let gitPhase = "";
function paintGitNotice(data) {
  const box = document.getElementById("git-notice");
  if (!box) return;
  const headMoved = Boolean(data.head_full && seenHead && data.head_full !== seenHead);
  if (data.head_full) seenHead = data.head_full;
  const syncing = data.sync_state === "syncing";
  if (syncing) gitPhase = "wait";
  else if (gitPhase === "wait" || headMoved) gitPhase = "ready";
  if (gitPhase !== "wait" && gitPhase !== "ready") return;
  box.hidden = false;
  const title = document.getElementById("git-title");
  const text = document.getElementById("git-text");
  const button = document.getElementById("reload-page");
  if (gitPhase === "wait") {
    if (title) title.textContent = "正在更新代碼";
    if (text) text.textContent = "正在更新代碼，請等待更新完成。";
    if (button) button.hidden = true;
  } else {
    if (title) title.textContent = "代碼已更新";
    if (text) text.textContent = "更新已經完成。重整後才會看到新介面。";
    if (button) button.hidden = false;
  }
}
let inferBases = [];
let inferLoras = [];
let inferBaseId = "";
let inferBaseStepId = "";
let inferLoraId = "none";
let inferLoraStepId = "";
let inferDecoder = "v9";
let inferCombos = [];
function inferBaseFields(model) {
  const text = String(model || "");
  if (!text) return null;
  if (text.endsWith("/llm-v9code-l2-merged")) return {kind: "base", model: "merged"};
  if (text.endsWith("/YuE2-3B")) return {kind: "base", model: "base"};
  const mark = "/yue2_ckpts/";
  const at = text.indexOf(mark);
  if (at >= 0) return {kind: "base", model: "ckpt|" + text.slice(at + mark.length)};
  return null;
}
function weightToken(text) {
  const raw = String(text || "").replace(/\\/g, "/").replace(/\/+$/, "");
  if (!raw) return "";
  if (raw.indexOf("llm-v9code-l2-merged") >= 0) return "merged";
  if (raw.endsWith("/YuE2-3B") || raw.endsWith("YuE2-3B")) return "base";
  const mark = "/yue2_ckpts/";
  const at = raw.indexOf(mark);
  if (at >= 0) return "ckpt|" + raw.slice(at + mark.length);
  return "";
}
function inferCatalog(data) {
  const serverId = (document.getElementById("infer-server") || {}).value || "";
  const machine = ((data && data.machines) || []).find(item => item.id === serverId);
  const inventory = (machine && machine.bases) || {};
  const reported = machine && machine.job !== "尚未回報" && machine.bases;
  if (!reported) {
    return {bases: [{id: "missing", label: "尚未回報", note: "這台還沒回報基模", fields: null, steps: []}], loras: []};
  }
  const childSteps = {merged: [], base: []};
  const loose = [];
  const bases = [];
  const addBase = (id, label, fields, extra) => bases.push({
    id: id, label: label, note: "", fields: fields, steps: [{id: id + "|self", label: "基模本身", fields: fields}].concat(extra || []),
  });
  (inventory.merged_dirs || []).forEach(item => {
    const label = String(item.label || "");
    if (label === "llm-v9code-l2-merged" || label.endsWith("/llm-v9code-l2-merged")) return;
    const token = item.base || weightToken(item.source);
    const row = {
      id: item.id,
      label: item.step != null ? ("step " + item.step) : label,
      title: label,
      step: item.step,
      fields: {kind: "base", model: item.id},
    };
    if ((token === "merged" && inventory.merged) || (token === "base" && inventory.original)) childSteps[token].push(row);
    else loose.push(item);
  });
  const sortSteps = list => list.slice().sort((a, b) => (Number(a.step) || 0) - (Number(b.step) || 0));
  if (inventory.merged) addBase("merged", "合併 L2", {kind: "base", model: "merged"}, sortSteps(childSteps.merged));
  if (inventory.original) addBase("original", "原版 YuE2-3B", {kind: "base", model: "base"}, sortSteps(childSteps.base));
  loose.forEach(item => addBase(item.id, String(item.label || ""), {kind: "base", model: item.id}, []));
  const loras = [{id: "none", label: "不用 LORA", note: "", baseToken: "", baseModel: "", steps: []}];
  (machine.steps || []).forEach(run => {
    const ckpts = (run.steps || run.ckpts || []).slice().sort((a, b) => a.step - b.step);
    if (!ckpts.length) return;
    const top = Number(run.top) || 0;
    const baseModel = run.model || "";
    loras.push({
      id: run.out || run.name,
      label: run.name || run.rel || "LORA",
      note: top ? ("最後 " + top + " 層") : "LORA",
      title: (run.rel || run.name || "") + (baseModel ? ("\n" + baseModel) : "\n訓練紀錄沒有寫基模路徑"),
      baseModel: baseModel,
      baseToken: run.base || weightToken(baseModel),
      steps: ckpts.map(ckpt => ({
        id: "step|" + run.out + "|" + ckpt.file,
        label: "step " + String(ckpt.step).padStart(6, "0"),
        step: ckpt.step,
        fields: {kind: "step", out: run.out || "", file: ckpt.file},
      })),
    });
  });
  if (!bases.length) bases.push({id: "empty", label: "這台沒有基模", note: "", fields: null, steps: []});
  return {bases: bases, loras: loras};
}
function inferCurrentBase() {
  return inferBases.find(item => item.id === inferBaseId) || inferBases[0] || null;
}
function inferCurrentLora() {
  return inferLoras.find(item => item.id === inferLoraId) || inferLoras[0] || null;
}
function loraEnabled(lora, base) {
  if (!lora || lora.id === "none") return true;
  if (!base || !base.fields) return false;
  const token = lora.baseToken || weightToken(lora.baseModel);
  if (!token) return true;
  return token === base.fields.model;
}
function inferBaseStepRows() {
  const base = inferCurrentBase();
  return (base && base.steps) || [];
}
function inferLoraStepRows() {
  const lora = inferCurrentLora();
  if (!lora || lora.id === "none" || !loraEnabled(lora, inferCurrentBase())) {
    return [{id: "none|skip", label: "不用", fields: null}];
  }
  return lora.steps || [];
}
function inferCurrentBaseStep() {
  const steps = inferBaseStepRows();
  return steps.find(item => item.id === inferBaseStepId) || steps[steps.length - 1] || steps[0] || null;
}
function inferCurrentLoraStep() {
  const steps = inferLoraStepRows();
  return steps.find(item => item.id === inferLoraStepId) || steps[steps.length - 1] || steps[0] || null;
}
function pickLargest(steps) {
  const numbered = (steps || []).filter(item => item.step != null);
  return numbered.length ? numbered[numbered.length - 1] : (steps || [])[0];
}
function chooseInferBase(id) {
  inferBaseId = id;
  const base = inferCurrentBase();
  const basePick = pickLargest(inferBaseStepRows());
  inferBaseStepId = basePick ? basePick.id : "";
  if (!loraEnabled(inferCurrentLora(), base)) inferLoraId = "none";
  const loraPick = pickLargest(inferLoraStepRows());
  inferLoraStepId = loraPick ? loraPick.id : "";
  inferDecoder = "v9";
  paintInferColumns();
}
function chooseInferLora(id) {
  const lora = inferLoras.find(item => item.id === id);
  if (!loraEnabled(lora, inferCurrentBase())) return;
  inferLoraId = id;
  const loraPick = pickLargest(inferLoraStepRows());
  inferLoraStepId = loraPick ? loraPick.id : "";
  paintInferColumns();
}
function paintColumn(host, rows, selected, onpick) {
  if (!host) return;
  const scroller = host.parentElement || host;
  const top = scroller.scrollTop;
  host.innerHTML = "";
  rows.forEach(row => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "infer-folder" + (row.disabled ? " off" : "") + (!row.disabled && row.id === selected ? " on" : "");
    button.innerHTML = "<b></b><small></small>";
    const full = row.title || row.label || "";
    button.title = full;
    button.querySelector("b").textContent = row.label;
    button.querySelector("b").title = full;
    button.querySelector("small").textContent = row.note || "";
    button.onclick = function () { if (!row.disabled) onpick(row.id); };
    host.appendChild(button);
  });
  scroller.scrollTop = top;
}
function paintInferColumns() {
  const base = inferCurrentBase();
  paintColumn(document.getElementById("infer-bases"), inferBases.map(item => ({id: item.id, label: item.label, note: item.note, title: item.label})), inferBaseId, chooseInferBase);
  paintColumn(document.getElementById("infer-base-steps"), inferBaseStepRows().map(item => ({id: item.id, label: item.label, note: "", title: item.title || item.label})), inferBaseStepId, function (id) {
    inferBaseStepId = id;
    paintInferColumns();
  });
  paintColumn(document.getElementById("infer-loras"), inferLoras.map(item => {
    const enabled = loraEnabled(item, base);
    const why = (item.title || item.label) + (enabled || item.id === "none" ? "" : "（不是這個基模訓練的）");
    return {id: item.id, label: item.label, note: item.note, title: why, disabled: !enabled};
  }), inferLoraId, chooseInferLora);
  paintColumn(document.getElementById("infer-lora-steps"), inferLoraStepRows().map(item => ({id: item.id, label: item.label, note: ""})), inferLoraStepId, function (id) {
    inferLoraStepId = id;
    paintInferColumns();
  });
  paintColumn(document.getElementById("infer-decoders"), [
    {id: "v9", label: "v9 decoder", note: "預設"},
    {id: "official", label: "官方 decoder", note: ""},
  ], inferDecoder, function (id) {
    inferDecoder = id;
    paintInferColumns();
  });
}
function paintInferCombos() {
  const host = document.getElementById("infer-combos");
  if (!host) return;
  host.innerHTML = "";
  if (!inferCombos.length) {
    const empty = document.createElement("p");
    empty.className = "combo-empty";
    empty.textContent = "還沒有組合";
    host.appendChild(empty);
    return;
  }
  inferCombos.forEach((combo, index) => {
    const row = document.createElement("div");
    row.className = "infer-combo";
    const text = document.createElement("span");
    text.textContent = combo.label;
    const del = document.createElement("button");
    del.type = "button";
    del.className = "ghost";
    del.textContent = "刪除";
    del.onclick = function () {
      inferCombos.splice(index, 1);
      paintInferCombos();
    };
    row.appendChild(text);
    row.appendChild(del);
    host.appendChild(row);
  });
}
function addInferCombo() {
  const note = document.getElementById("infer-note");
  const base = inferCurrentBase();
  const baseStep = inferCurrentBaseStep();
  const lora = inferCurrentLora();
  const loraStep = inferCurrentLoraStep();
  if (!base || !base.fields || !baseStep || !baseStep.fields) {
    if (note) note.textContent = "請先選基模和基模 STEP";
    return;
  }
  if (lora && lora.id !== "none" && !loraEnabled(lora, base)) {
    if (note) note.textContent = "這個 LORA 不是在目前基模上訓練的";
    return;
  }
  const decoderName = inferDecoder === "official" ? "官方 DECODER" : "v9 DECODER";
  const useLora = lora && lora.id !== "none" && loraStep && loraStep.fields;
  const loraName = useLora ? (lora.label + " · " + loraStep.label + " · ") : "";
  const label = base.label + " · " + baseStep.label + " · " + loraName + decoderName;
  if (inferCombos.some(item => item.label === label)) {
    if (note) note.textContent = "這個組合已經在右邊";
    return;
  }
  const fields = useLora
    ? Object.assign({decoder: inferDecoder, model: baseStep.fields.model}, loraStep.fields)
    : Object.assign({decoder: inferDecoder}, baseStep.fields);
  inferCombos.push({label: label, fields: fields});
  if (note) note.textContent = "已加入 " + label;
  paintInferCombos();
}
function paintInfer(data) {
  const catalog = inferCatalog(data);
  const mark = catalog.bases.map(item => item.id + ":" + (item.steps || []).map(step => step.id).join(",")).join("|") + "#" + catalog.loras.map(item => item.id + ":" + item.baseToken + ":" + (item.steps || []).map(step => step.id).join(",")).join("|");
  const host = document.getElementById("infer-bases");
  if (host && host.dataset.mark !== mark) {
    host.dataset.mark = mark;
    inferBases = catalog.bases;
    inferLoras = catalog.loras;
    if (!inferBases.some(item => item.id === inferBaseId)) inferBaseId = (inferBases[0] && inferBases[0].id) || "";
    if (!inferLoras.some(item => item.id === inferLoraId) || !loraEnabled(inferCurrentLora(), inferCurrentBase())) {
      const suno = inferLoras.find(item => item.label === "suno12w" && loraEnabled(item, inferCurrentBase()));
      inferLoraId = suno ? suno.id : "none";
    }
    inferDecoder = inferDecoder || "v9";
    if (!inferBaseStepRows().some(item => item.id === inferBaseStepId)) {
      const basePick = pickLargest(inferBaseStepRows());
      inferBaseStepId = basePick ? basePick.id : "";
    }
    if (!inferLoraStepRows().some(item => item.id === inferLoraStepId)) {
      const loraPick = pickLargest(inferLoraStepRows());
      inferLoraStepId = loraPick ? loraPick.id : "";
    }
    paintInferColumns();
  }
  paintInferOuts(data);
}
function inferSelectedMachine(data) {
  const serverId = (document.getElementById("infer-server") || {}).value || "";
  return ((data && data.machines) || []).find(item => item.id === serverId) || null;
}
function inferListenMachine(data) {
  const serverId = (document.getElementById("infer-listen-server") || {}).value || "";
  return ((data && data.machines) || []).find(item => item.id === serverId) || null;
}
function paintInferOuts(data) {
  const pick = document.getElementById("infer-listen-run");
  const link = document.getElementById("infer-listen-open");
  const hint = document.getElementById("infer-out-note");
  const sync = document.getElementById("infer-sync");
  if (!pick) return;
  const machine = inferListenMachine(data);
  const published = machine && Array.isArray(machine.infer_outs);
  const rows = published ? machine.infer_outs : ((machine && machine.local && data && data.train && data.train.infer_outs) || []);
  const names = rows.map(item => item.name).filter(Boolean);
  const mark = ((machine && machine.id) || "") + "|" + names.join(",");
  if (pick.dataset.mark !== mark) {
    const previous = pick.value;
    pick.dataset.mark = mark;
    if (!names.length) {
      pick.innerHTML = '<option value="">' + (published || (machine && machine.local) ? "還沒有輸出" : "這台尚未回報輸出") + "</option>";
    } else {
      pick.innerHTML = names.map(name => '<option value="' + esc(name) + '">' + esc(name) + "</option>").join("");
      pick.value = names.indexOf(previous) >= 0 ? previous : names[0];
    }
  }
  const chosen = rows.find(item => item.name === pick.value) || null;
  const complete = Boolean(chosen && chosen.complete);
  const fetch = (data && data.infer_fetch) || {};
  const fetching = fetch.state === "packing" || fetch.state === "downloading";
  if (sync) {
    sync.hidden = !(machine && !machine.local && complete && pick.value);
    sync.disabled = Boolean(fetching);
    sync.textContent = fetching && fetch.run === pick.value ? "正在同步" : "同步到本機";
  }
  if (link) {
    const here = Boolean(machine && machine.local && pick.value);
    link.hidden = !here;
    if (here) link.href = "/infer-listen?run=" + encodeURIComponent(pick.value);
  }
  if (hint) {
    if (fetch.note && fetch.run === pick.value) hint.textContent = fetch.note;
    else if (machine && !machine.local) hint.textContent = "生成完成後可同步到本機 /cache，再打開對聽。";
    else hint.textContent = "";
  }
  paintListenProgress(chosen && chosen.total ? {done: chosen.done, total: chosen.total, gpus: chosen.gpus || []} : null, "infer-");
}

let inferSongCount = 0;
function addInferSong(song) {
  const host = document.getElementById("infer-songs");
  if (!host) return;
  inferSongCount += 1;
  const card = document.createElement("div");
  card.className = "infer-song";
  const ident = (song && song.id) || ("song" + inferSongCount);
  card.innerHTML = '<div class="train-row"><strong></strong><button class="ghost" type="button">刪除</button></div>'
    + '<label>id<input type="text" class="infer-id" spellcheck="false"></label>'
    + '<label>prompt<textarea class="infer-prompt" rows="3" spellcheck="false" placeholder="風格描述，可以是一句話，不只是逗號 tag"></textarea></label>'
    + '<label>歌詞 lyrics<textarea class="infer-lyrics" rows="6" spellcheck="false"></textarea></label>'
    + '<label>seed<input type="number" class="infer-seed" value="831001"></label>';
  card.querySelector("strong").textContent = ident;
  card.querySelector(".infer-id").value = ident;
  card.querySelector(".infer-prompt").value = (song && (song.prompt || song.tags)) || "";
  card.querySelector(".infer-lyrics").value = (song && song.lyrics) || "";
  card.dataset.abc = (song && song.abc) || "";
  const fixedSeed = Number((document.getElementById("infer-seed-fixed") || {}).value || 831001);
  const pickedSeed = song && song.seed != null && song.seed !== "" ? song.seed : (inferSeedMode() === "random" ? randomInferSeed() : fixedSeed);
  card.querySelector(".infer-seed").value = String(pickedSeed);
  card.querySelector("button").onclick = function () { card.remove(); };
  host.appendChild(card);
}
function inferSongs() {
  return [...document.querySelectorAll("#infer-songs .infer-song")].map(card => ({
    id: card.querySelector(".infer-id").value,
    tags: card.querySelector(".infer-prompt").value,
    lyrics: card.querySelector(".infer-lyrics").value,
    seed: Number(card.querySelector(".infer-seed").value || 831001),
    abc: card.dataset.abc || "",
  })).filter(item => item.tags.trim() || item.lyrics.trim());
}
async function startInfer() {
  const note = document.getElementById("infer-note");
  const picked = inferCombos;
  const targets = picked.map(item => item.fields);
  const gpus = [...document.querySelectorAll("#infer-gpus input:checked")].map(input => Number(input.value));
  const ids = ((document.getElementById("infer-ids") || {}).value || "").trim();
  const songs = ids ? [] : inferSongs();
  if (!targets.length) { if (note) note.textContent = "請先加入至少一個組合"; return; }
  if (!gpus.length) { if (note) note.textContent = "請至少選一張推理卡"; return; }
  if (!ids && !songs.length) { if (note) note.textContent = "請載入歌詞，或填 prompt id"; return; }
  const names = picked.map(item => item.label).join("、");
  if (!window.confirm((ids ? "已有 prompt" : (songs.length + " 首歌詞")) + "，權重 " + names + "，GPU " + gpus.join("、") + "。確定嗎？")) return;
  if (note) note.textContent = "正在啟動推理";
  const response = await fetch("/api/custom-listen", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({
      targets, songs, ids, gpus, seed_mode: inferSeedMode(),
      out: (document.getElementById("infer-out") || {}).value || "",
      machine: (document.getElementById("infer-server") || {}).value || "",
    }),
  });
  let data = {};
  try { data = await response.json(); } catch (error) { data = {}; }
  if (note) note.textContent = response.ok ? (data.note || "已開始") : (data.error || "無法啟動");
  const link = document.getElementById("infer-link");
  if (response.ok && data.run && link) link.href = "/infer-listen?run=" + encodeURIComponent(data.run);
  const listenPick = document.getElementById("infer-listen-run");
  if (response.ok && data.run && listenPick) listenPick.value = data.run;
  refresh();
}
async function refresh() {
  let response;
  try {
    const activePrefix = (document.querySelector(".task-pane.on") || {}).dataset;
    const pickedRun = trainRunPicks[(activePrefix && activePrefix.taskPane === "top") ? "top-" : "train-"];
    const runQuery = pickedRun ? "&run=" + encodeURIComponent(pickedRun) : "";
    response = await fetch("/api/status?tree=" + encodeURIComponent(treeMark) + "&wl=" + encodeURIComponent(workerMark) + runQuery);
  } catch (error) {
    document.getElementById("revision").textContent = "連不上控制台，請確認這個程序還在跑";
    return;
  }
  let data;
  try {
    const text = await response.text();
    data = JSON.parse(text.replace(/-Infinity\b/g, "null").replace(/\bInfinity\b/g, "null").replace(/\bNaN\b/g, "null"));
  } catch (error) {
    document.getElementById("revision").textContent = "狀態不是有效資料，HTTP " + response.status;
    return;
  }
  if (data.error) {
    document.getElementById("revision").textContent = data.error;
    return;
  }
  paintGitNotice(data);
  const key = JSON.stringify(data);
  if (key === last) return;
  last = key;
  applyStatus(data);
}
function applyStatus(data) {
  try {
  document.getElementById("revision").textContent = `${data.branch} @ ${data.head}，未提交 ${data.dirty_count} 個路徑`;
  paintReplies(data.reply_stamp);
  pinSide();
  const busy = Boolean(data.running);
  if (data.running) sawJob = true;
  else if (sawJob) {
    sawJob = false;
    const doneBox = document.getElementById("done-notice");
    const doneTitle = document.getElementById("done-title");
    const doneText = document.getElementById("done-text");
    const ok = data.finished_exit === 0;
    if (doneTitle) doneTitle.textContent = ok ? ((data.finished_title || "任務") + "已完成") : "任務已結束";
    if (doneText) doneText.textContent = ok ? "日誌已留在右側。已完成的任務保持收起。" : ("exit=" + data.finished_exit);
  if (data.finished_log) {
    const kind = localLogKind();
    const state = stateFor(kind);
    if (state) state.selected = data.finished_log;
  }
    if (doneBox) doneBox.hidden = false;
  }
  if (note) note.textContent = data.copy_note || "";
  paintTrainServers(data.machines || []);
  paintServers(data);
  paintTrain(data);
  try {
    paintInfer(data);
  } catch (error) {
    document.getElementById("revision").textContent = "推理畫面填資料失敗：" + error;
  }
  paintH200(data.h200_run);
  lastStatus = data;
  if (data.worker_mark) workerMark = data.worker_mark;
  const board = document.getElementById("task-board");
  const lisiBoard = document.getElementById("lisi-board");
  const pickedNow = retrainChecked();
  if (pickedNow) retrainPick = pickedNow;
  const lisiNow = lisiChecked();
  if (lisiNow) lisiPick = lisiNow;
  if (lisiBoard && data.lisi_html && data.lisi_html !== lisiSig) {
    lisiSig = data.lisi_html;
    lisiBoard.innerHTML = data.lisi_html;
    restoreLisiPick();
  }
  if (board && data.task_html && data.task_html !== taskSig) {
    detachDoneIds();
    taskSig = data.task_html;
    board.innerHTML = data.task_html;
    restoreRetrainPick();
  }
  const live = document.getElementById("run-live");
  if (live) live.textContent = data.run_detail || "";
  paintRetrain(data.retrain);
  paintLisi(data.lisi);
  attachDoneIds();
  document.querySelectorAll("button[data-job]").forEach(button => {
    const id = button.dataset.job;
    button.disabled = false;
  });
  if (busy && !wasBusy) {
    document.querySelectorAll("details.task-card.task-done[open]").forEach(node => node.removeAttribute("open"));
  }
  wasBusy = busy;
  const syncHead = document.getElementById("sync-head");
  if (syncHead && data.sync_head) syncHead.textContent = data.sync_head;
  const syncSteps = document.getElementById("sync-steps");
  if (syncSteps && data.sync_steps) syncSteps.innerHTML = data.sync_steps;
  const tree = document.getElementById("code-tree");
  if (tree && data.tree_html) {
    tree.innerHTML = data.tree_html;
    tree.dataset.mark = data.tree_mark || "";
    treeMark = data.tree_mark || "";
  }
  const treeCount = document.getElementById("tree-count");
  if (treeCount && data.tree_count) treeCount.innerHTML = data.tree_count;
  (data.machines || []).forEach(item => {
    const state = stateFor(item.id);
    const active = activeLogName(item);
    let force = "";
    if (item.local && !data.running && data.finished_log && state && !state.selected) state.selected = data.finished_log;
    if (active && state && item.job && item.job !== "idle" && item.job !== "尚未回報" && item.job !== "未開啟" && (item.logs || []).some(row => row.name === active)) {
      if (state.follow !== active) {
        state.follow = active;
        state.selected = "";
        state.shown = "";
        state.at = 0;
        state.stick = true;
      }
      force = active;
    }
    paintPane(item.id, item.logs || [], force);
  });
  } catch (error) {
    document.getElementById("revision").textContent = "頁面填資料失敗：" + error;
  }
}
function machineQuery(button) {
  const machine = button && button.dataset.machine;
  return machine ? "?machine=" + encodeURIComponent(machine) : "";
}
async function controlJob(url, label) {
  const live = document.getElementById("run-live");
  if (live) live.textContent = label;
  const response = await fetch(url, { method: "POST" });
  const data = await response.json();
  if (live) live.textContent = response.ok ? label : (data.error || "無法執行");
  refresh();
}
async function installLisiPkgs() {
  const box = document.getElementById("lisi-pick");
  const ids = box ? [...box.querySelectorAll("input:checked")].map(input => input.value) : [];
  const note = document.getElementById("lisi-live");
  if (!ids.length) {
    if (note) note.textContent = "請至少勾一台機器";
    return;
  }
  if (note) note.textContent = "正在安裝缺包";
  const response = await fetch("/api/lisi-pkgs", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({machines: ids}),
  });
  const data = await response.json();
  if (note) note.textContent = response.ok ? (data.note || "已送出安裝") : (data.error || "無法安裝");
}
async function startChosenLisi() {
  const box = document.getElementById("lisi-pick");
  const ids = box ? [...box.querySelectorAll("input:checked")].map(input => input.value) : [];
  const note = document.getElementById("note");
  if (!ids.length) {
    if (note) note.textContent = "請至少勾一台機器";
    return;
  }
  const live = document.getElementById("lisi-live");
  if (live) live.textContent = "啟動中";
  const response = await fetch("/api/run/lisi_abc_v9", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({machines: ids}),
  });
  const data = await response.json();
  if (note) note.textContent = response.ok ? (data.note || "已開始") : (data.error || "無法啟動");
  if (live) live.textContent = response.ok ? "已開始" : (data.error || "無法啟動");
  refresh();
}
async function startChosenRetrain() {
  const box = document.getElementById("retrain-pick");
  const ids = box ? [...box.querySelectorAll("input:checked")].map(input => input.value) : [];
  const note = document.getElementById("note");
  if (!ids.length) {
    if (note) note.textContent = "請至少勾一台機器";
    return;
  }
  const all = box ? box.querySelectorAll("input").length : ids.length;
  if (ids.length < all && !window.confirm("沒勾的機器不會跑。只在那些機器上完成、還沒收進 retrain_done_ids.txt 的歌，會被勾到的機器重做。確定嗎？")) return;
  const live = document.getElementById("run-live");
  if (live) live.textContent = "啟動中";
  const response = await fetch("/api/run/retrain_50k", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({machines: ids}),
  });
  const data = await response.json();
  if (note) note.textContent = response.ok ? (data.note || "已開始") : (data.error || "無法啟動");
  if (live) live.textContent = response.ok ? "已開始" : (data.error || "無法啟動");
  refresh();
}
async function collectIds() {
  const note = document.getElementById("done-ids-note");
  if (note) note.textContent = "正在向各台收集…";
  try {
    const sent = await fetch("/api/retrain-ids", {method: "POST"});
    const sentData = await sent.json();
    if (!sent.ok) {
      if (note) note.textContent = sentData.error || "無法收集";
      return;
    }
  } catch (error) {
    if (note) note.textContent = "無法收集";
    return;
  }
  for (let i = 0; i < 6; i++) {
    await new Promise(resolve => setTimeout(resolve, 2000));
    let data;
    try { data = await (await fetch("/api/retrain-ids")).json(); } catch (error) { continue; }
    const box = document.getElementById("done-ids");
    if (box) box.value = data.text || "";
    const parts = (data.machines || []).map(row => row.name + " " + row.count + " 首");
    if (note) note.textContent = parts.join("，") + "。共 " + (data.count || 0) + " 個不重複 id。複製後貼進 public/retrain_done_ids.txt。";
  }
}
async function runShell(machine, script, note) {
  const text = (script || "").replace(/\r\n/g, "\n");
  if (!text.trim()) {
    if (note) note.textContent = "沒有指令";
    return;
  }
  if (note) note.textContent = "正在送出";
  const response = await fetch("/api/shell?machine=" + encodeURIComponent(machine), {
    method: "POST",
    headers: {"Content-Type": "text/plain;charset=utf-8"},
    body: text,
  });
  let data = {};
  try { data = await response.json(); } catch (error) { data = {}; }
  if (note) note.textContent = response.ok ? "已送出，輸出在上方日誌" : (data.error || "無法執行");
  refresh();
}
async function runJob(id, machine) {
  const live = document.getElementById("run-live");
  if (live) live.textContent = "啟動中";
  const url = "/api/run/" + encodeURIComponent(id) + (machine ? "?machine=" + encodeURIComponent(machine) : "");
  const response = await fetch(url, { method: "POST" });
  const data = await response.json();
  if (note) note.textContent = response.ok ? (data.note || "已開始") : (data.error || "無法啟動");
  if (live) live.textContent = response.ok ? "已開始" : (data.error || "無法啟動");
  refresh();
}
function openSyncCode() {
  const box = document.getElementById("sync-notice");
  const pick = document.getElementById("sync-machine");
  if (!box || !pick) return;
  const machines = (lastStatus && lastStatus.machines) || [];
  pick.innerHTML = "";
  machines.forEach(item => {
    const option = document.createElement("option");
    option.value = item.id;
    const busy = item.job && item.job !== "idle" && item.job !== "尚未回報" && item.job !== "未開啟";
    option.textContent = (item.name || item.label || item.id) + (busy ? ("　" + item.job) : "　閒置");
    pick.appendChild(option);
  });
  const free = [...pick.options].find(option => option.textContent.endsWith("閒置"));
  if (free) pick.value = free.value;
  box.hidden = false;
}
async function syncCodeNorth() {
  const note = document.getElementById("copy-all-note");
  const pick = document.getElementById("sync-machine");
  const machine = (pick && pick.value) || "";
  const box = document.getElementById("sync-notice");
  if (box) box.hidden = true;
  if (note) note.textContent = "正在送出…";
  try {
    const response = await fetch("/api/sync-code?machine=" + encodeURIComponent(machine), { method: "POST" });
    const data = await response.json();
    if (note) note.textContent = response.ok ? (data.note || data.dest || "已開始") : (data.error || "無法送出");
  } catch (error) {
    if (note) note.textContent = "送不出去：" + error;
  }
  refresh();
}
async function copyAllMachines(button) {
  const note = document.getElementById("copy-all-note");
  if (!window.confirm("在清單裡所有機器的 /home/ma-user/work/YuE2/ 底下運行 python copy_files_from_s3_roma_sh.py，把 s3 的 yue2_files 複製到各台 /cache/yue2_files。確定嗎？")) return;
  button.disabled = true;
  if (note) note.textContent = "正在送出…";
  try {
    const response = await fetch("/api/copy-all", { method: "POST" });
    const data = await response.json();
    if (note) note.textContent = response.ok ? (data.note || "已送出") : (data.error || "無法送出");
  } catch (error) {
    if (note) note.textContent = "送不出去：" + error;
  }
  button.disabled = false;
  refresh();
}
function pinSide() {
  const bar = document.querySelector(".topbar");
  if (!bar) return;
  const gap = Math.ceil(bar.offsetHeight + parseFloat(getComputedStyle(bar).marginBottom));
  document.documentElement.style.setProperty("--side-top", gap + "px");
}
const reloadPage = document.getElementById("reload-page");
if (reloadPage) reloadPage.onclick = function () { location.reload(); };
const copyDone = document.getElementById("copy-done");
if (copyDone) copyDone.onclick = async function () {
  const kind = localLogKind();
  const pane = paneRoot(kind);
  const state = stateFor(kind);
  await copyFullLog(state ? state.selected : "", pane ? pane.querySelector(".log-note") : null);
};
const closeDone = document.getElementById("close-done");
if (closeDone) closeDone.onclick = function () {
  const box = document.getElementById("done-notice");
  if (box) box.hidden = true;
};
pinSide();
window.addEventListener("resize", pinSide);
paintInferCombos();
refresh();
setInterval(refresh, 2000);
