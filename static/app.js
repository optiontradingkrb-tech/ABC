const REFRESH_MS = 120000;
const IST_OFFSET_SECONDS = 5.5 * 60 * 60;

const state = {
  oiChart: null,
  candleChart: null,
  candleSeries: null,
  vwapSeries: null,
  priceLines: [],
  candleRows: [],
  candleLevels: null,
};

const fmt = new Intl.NumberFormat("en-IN");

const ids = [
  "pcr",
  "sourceFile",
  "support",
  "resistance",
  "atm",
  "signal",
  "signalReason",
  "entry",
  "stopLoss",
  "target",
  "holdTime",
  "targetPoints",
  "confidenceLabel",
  "confidenceScore",
  "smartMoneyStatus",
  "ceChange",
  "peChange",
  "totalDays",
  "bullishCount",
  "bearishCount",
  "accuracy",
  "lastUpdated",
  "dataSource",
  "signalBadge",
  "totalCeOi",
  "totalPeOi",
  "maxCeOi",
  "maxPeOi",
  "yahooTrend",
  "yahooPrice",
  "yahooUpdated",
  "yahooOpen",
  "yahooHigh",
  "yahooLow",
  "yahooClose",
  "yahooVwap",
  "yahooVolume",
  "todayTotal",
  "todayWins",
  "todayLosses",
  "todayAccuracy",
  "todayOpen",
  "maxSignals",
];

const el = Object.fromEntries(ids.map((id) => [id, document.getElementById(id)]));
const banner = document.getElementById("statusBanner");
const uploadForm = document.getElementById("uploadForm");
const csvFile = document.getElementById("csvFile");
const fileLabel = document.getElementById("fileLabel");
const yahooSymbol = document.getElementById("yahooSymbol");
const signalCard = document.getElementById("signalCard");
const buildupList = document.getElementById("buildupList");
const backtestFiles = document.getElementById("backtestFiles");
const signalList = document.getElementById("signalList");
const candleRows = document.getElementById("candleRows");
const levelBadges = document.getElementById("levelBadges");
const ceMeter = document.getElementById("ceMeter");
const peMeter = document.getElementById("peMeter");

Chart.defaults.color = "#8ea0b6";
Chart.defaults.borderColor = "rgba(142, 160, 182, 0.16)";
Chart.defaults.font.family = "Inter, system-ui, sans-serif";

yahooSymbol.value = sessionStorage.getItem("yahooSymbol") || yahooSymbol.value;
yahooSymbol.addEventListener("change", () => {
  sessionStorage.setItem("yahooSymbol", yahooSymbol.value.trim() || "^NSEI");
  refreshAll();
});
yahooSymbol.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    sessionStorage.setItem("yahooSymbol", yahooSymbol.value.trim() || "^NSEI");
    refreshAll();
  }
});

csvFile.addEventListener("change", () => {
  fileLabel.textContent = csvFile.files[0]?.name || "Upload CSV";
});

uploadForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!csvFile.files.length) {
    showBanner("Choose a CSV file before analyzing.");
    return;
  }

  const formData = new FormData(uploadForm);
  showBanner("Uploading CSV and refreshing dashboard...");
  const response = await fetch("/upload", { method: "POST", body: formData });
  const payload = await response.json();
  if (!response.ok) {
    showBanner(payload.detail || "Upload failed.");
    return;
  }
  showBanner(payload.message);
  await refreshAll();
});

async function refreshAll() {
  await Promise.all([loadAnalysis(), loadBacktest(), loadTodaySignals()]);
}

async function loadAnalysis() {
  try {
    const params = new URLSearchParams({ symbol: yahooSymbol.value.trim() || "^NSEI", ts: Date.now().toString() });
    const response = await fetch(`/analyze?${params.toString()}`);
    const data = await response.json();
    if (data.status !== "ok") {
      resetDashboard(data.message || "No Data");
      return;
    }
    hideBanner();
    renderAnalysis(data);
  } catch (error) {
    resetDashboard("Could not reach analyzer API.");
  }
}

async function loadBacktest() {
  try {
    const response = await fetch(`/backtest?ts=${Date.now()}`);
    const data = await response.json();
    renderBacktest(data);
  } catch (error) {
    renderBacktest({ total_days: 0, bullish_count: 0, bearish_count: 0, accuracy_percent: 0, files: [] });
  }
}

async function loadTodaySignals() {
  try {
    const response = await fetch(`/signals/today?ts=${Date.now()}`);
    const data = await response.json();
    renderTodaySignals(data);
  } catch (error) {
    renderTodaySignals({ total: 0, wins: 0, losses: 0, open: 0, accuracy_percent: 0, max_daily_signals: 5, signals: [] });
  }
}

function renderAnalysis(data) {
  const { metrics, signal, trade, smart_money: smartMoney } = data;
  el.pcr.textContent = metrics.pcr.toFixed(2);
  el.sourceFile.textContent = data.source_file || "Latest CSV";
  el.dataSource.textContent = `${data.source_file || "CSV"} + Yahoo ${data.yahoo?.symbol || ""}`;
  el.support.textContent = fmt.format(metrics.support);
  el.resistance.textContent = fmt.format(metrics.resistance);
  el.atm.textContent = fmt.format(metrics.atm);
  el.totalCeOi.textContent = fmt.format(metrics.total_ce_oi);
  el.totalPeOi.textContent = fmt.format(metrics.total_pe_oi);
  el.maxCeOi.textContent = fmt.format(metrics.max_ce_oi);
  el.maxPeOi.textContent = fmt.format(metrics.max_pe_oi);
  el.yahooTrend.textContent = data.yahoo?.trend || "--";
  el.yahooPrice.textContent = data.yahoo?.status === "ok" ? `${data.yahoo.symbol} @ ${fmt.format(data.yahoo.last_price)} | VWAP ${fmt.format(data.yahoo.vwap)}` : data.yahoo?.message || "--";
  el.signal.textContent = signal.direction === signal.action ? signal.direction : `${signal.direction} | ${signal.action}`;
  el.signalBadge.textContent = signal.direction;
  el.signalReason.textContent = signal.reason;
  el.entry.textContent = displayValue(trade.entry);
  el.stopLoss.textContent = displayValue(trade.stop_loss);
  el.target.textContent = displayValue(trade.target);
  el.targetPoints.textContent = `${trade.stop_loss_points} SL | ${trade.target_points} profit`;
  el.confidenceLabel.textContent = signal.confidence?.label || "--";
  el.confidenceScore.textContent = signal.confidence ? `${signal.confidence.score}% confidence` : "--";
  el.holdTime.textContent = trade.hold_time;
  el.smartMoneyStatus.textContent = smartMoney.status;
  el.ceChange.textContent = fmt.format(smartMoney.total_ce_oi_change);
  el.peChange.textContent = fmt.format(smartMoney.total_pe_oi_change);
  el.lastUpdated.textContent = `Last updated ${new Date(data.updated_at).toLocaleString()}`;

  signalCard.classList.toggle("bullish", signal.direction === "BUY");
  signalCard.classList.toggle("bearish", signal.direction === "SELL");
  el.signal.className = signal.direction === "BUY" ? "positive" : signal.direction === "SELL" ? "negative" : "confidence-medium";
  el.signalBadge.className = signal.direction === "BUY" ? "badge positive-bg" : signal.direction === "SELL" ? "badge negative-bg" : "badge";
  el.confidenceLabel.className = confidenceClass(signal.confidence?.label);
  renderMeters(metrics.total_ce_oi, metrics.total_pe_oi);

  renderBuildup(smartMoney.buildup || []);
  renderOiChart(data.chart, metrics.support, metrics.resistance, metrics.atm);
  renderCandleChart(data.yahoo?.candles || [], {
    support: metrics.support,
    resistance: metrics.resistance,
    vwap: data.yahoo?.vwap,
  });
  renderYahooCandles(data.yahoo);
}

function displayValue(value) {
  if (typeof value === "number") return fmt.format(value);
  if (typeof value === "string" && value.includes("-")) {
    return value
      .split("-")
      .map((part) => fmt.format(Number(part)))
      .join(" - ");
  }
  return value || "--";
}

function confidenceClass(label) {
  if (label === "High") return "positive";
  if (label === "Low") return "negative";
  return "confidence-medium";
}

function renderMeters(ceOi, peOi) {
  const total = Math.max(ceOi + peOi, 1);
  ceMeter.style.width = `${Math.max((ceOi / total) * 100, 4)}%`;
  peMeter.style.width = `${Math.max((peOi / total) * 100, 4)}%`;
}

function renderBuildup(rows) {
  buildupList.innerHTML = "";
  if (!rows.length) {
    buildupList.innerHTML = "<div><strong>No OI change data</strong><span>Upload CSV with change columns</span></div>";
    return;
  }
  rows.forEach((row) => {
    const item = document.createElement("div");
    item.innerHTML = `
      <strong>${fmt.format(row.strike)}</strong>
      <span>${row.label}</span>
    `;
    buildupList.appendChild(item);
  });
}

function renderYahooCandles(yahoo) {
  const candles = yahoo?.candles || [];
  const latest = candles[candles.length - 1];
  el.yahooUpdated.textContent = yahoo?.status === "ok" ? yahoo.updated_at || "--" : yahoo?.message || "--";
  el.yahooOpen.textContent = latest ? fmt.format(latest.open) : "--";
  el.yahooHigh.textContent = latest ? fmt.format(latest.high) : "--";
  el.yahooLow.textContent = latest ? fmt.format(latest.low) : "--";
  el.yahooClose.textContent = latest ? fmt.format(latest.close) : "--";
  el.yahooVwap.textContent = yahoo?.status === "ok" ? fmt.format(yahoo.vwap) : "--";
  el.yahooVolume.textContent = latest ? fmt.format(latest.volume) : "--";

  candleRows.innerHTML = "";
  if (!candles.length) {
    candleRows.innerHTML = `<tr><td colspan="6">${yahoo?.message || "No Yahoo candles available"}</td></tr>`;
    return;
  }

  candles.slice(-12).reverse().forEach((row) => {
    const tr = document.createElement("tr");
    const candleClass = row.close >= row.open ? "positive" : "negative";
    tr.innerHTML = `
      <td>${row.time.slice(11, 16)}</td>
      <td>${fmt.format(row.open)}</td>
      <td>${fmt.format(row.high)}</td>
      <td>${fmt.format(row.low)}</td>
      <td class="${candleClass}">${fmt.format(row.close)}</td>
      <td>${fmt.format(row.volume)}</td>
    `;
    candleRows.appendChild(tr);
  });
}

function renderBacktest(data) {
  el.totalDays.textContent = fmt.format(data.total_days || 0);
  el.bullishCount.textContent = fmt.format(data.bullish_count || 0);
  el.bearishCount.textContent = fmt.format(data.bearish_count || 0);
  el.accuracy.textContent = `${Number(data.accuracy_percent || 0).toFixed(2)}%`;

  backtestFiles.innerHTML = "";
  const files = data.files || [];
  if (!files.length) {
    backtestFiles.innerHTML = "<div><strong>No backtest files</strong><span>Add CSVs to /data</span></div>";
    return;
  }

  files.slice().reverse().forEach((file) => {
    const item = document.createElement("div");
    const cls = file.signal === "Bullish" ? "positive" : file.signal === "Bearish" ? "negative" : "";
    item.innerHTML = `
      <strong>${file.file}</strong>
      <span class="${cls}">${file.signal} · PCR ${Number(file.pcr).toFixed(2)}</span>
    `;
    backtestFiles.appendChild(item);
  });
}

function renderTodaySignals(data) {
  el.todayTotal.textContent = fmt.format(data.total || 0);
  el.todayWins.textContent = fmt.format(data.wins || 0);
  el.todayLosses.textContent = fmt.format(data.losses || 0);
  el.todayOpen.textContent = fmt.format(data.open || 0);
  el.maxSignals.textContent = fmt.format(data.max_daily_signals || 5);
  el.todayAccuracy.textContent = `${Number(data.accuracy_percent || 0).toFixed(2)}%`;

  signalList.innerHTML = "";
  const signals = data.signals || [];
  if (!signals.length) {
    signalList.innerHTML = "<div><strong>No signals today</strong><span>Waiting for valid setup</span></div>";
    return;
  }

  signals.forEach((signal) => {
    const item = document.createElement("div");
    const statusClass = signal.result === "WIN" ? "positive" : signal.result === "LOSS" ? "negative" : "confidence-medium";
    item.innerHTML = `
      <strong>${signal.side} @ ${fmt.format(signal.entry)}</strong>
      <span class="${statusClass}">${signal.result || signal.status} | SL ${fmt.format(signal.stop_loss)} | T ${fmt.format(signal.target)}</span>
    `;
    signalList.appendChild(item);
  });
}

function renderOiChart(rows, support, resistance, atm) {
  const labels = rows.map((row) => row.strike);
  const ceColors = rows.map((row) => row.strike === resistance ? "#ff9a9f" : "rgba(255, 95, 109, 0.72)");
  const peColors = rows.map((row) => row.strike === support ? "#79e3b5" : "rgba(35, 196, 131, 0.72)");

  const config = {
    type: "bar",
    data: {
      labels,
      datasets: [
        { label: "CE OI", data: rows.map((row) => row.ce_oi), backgroundColor: ceColors, borderRadius: 4 },
        { label: "PE OI", data: rows.map((row) => row.pe_oi), backgroundColor: peColors, borderRadius: 4 },
      ],
    },
    options: chartOptions((context) => {
      const strike = labels[context.dataIndex];
      if (strike === support) return "Support";
      if (strike === resistance) return "Resistance";
      if (strike === atm) return "ATM";
      return "";
    }),
  };

  state.oiChart = replaceChart(state.oiChart, "oiChart", config);
}

function renderCandleChart(rows, levels = {}) {
  state.candleRows = rows;
  state.candleLevels = levels;

  if (window.LightweightCharts) {
    renderLightweightCandles(rows, levels);
    return;
  }
  renderCanvasFallback(rows, levels);
}

function renderLightweightCandles(rows, levels = {}) {
  const container = document.getElementById("candleChart");
  if (!container || !rows.length) {
    container.innerHTML = '<div class="empty-chart">No Yahoo candle data</div>';
    levelBadges.innerHTML = "";
    return;
  }

  container.innerHTML = "";
  levelBadges.innerHTML = "";
  state.priceLines = [];
  state.candleChart = LightweightCharts.createChart(container, {
    layout: {
      background: { color: "#101824" },
      textColor: "#8ea0b6",
      fontFamily: "Inter, system-ui, sans-serif",
    },
    grid: {
      vertLines: { color: "rgba(142, 160, 182, 0.08)" },
      horzLines: { color: "rgba(142, 160, 182, 0.12)" },
    },
    rightPriceScale: {
      borderColor: "#243142",
      scaleMargins: { top: 0.12, bottom: 0.12 },
    },
    timeScale: {
      borderColor: "#243142",
      timeVisible: true,
      secondsVisible: false,
      rightOffset: 8,
      barSpacing: 8,
    },
    crosshair: {
      mode: LightweightCharts.CrosshairMode.Normal,
      vertLine: { color: "rgba(95, 180, 255, 0.45)", labelBackgroundColor: "#5fb4ff" },
      horzLine: { color: "rgba(95, 180, 255, 0.45)", labelBackgroundColor: "#5fb4ff" },
    },
    localization: {
      priceFormatter: (price) => fmt.format(Number(price).toFixed(2)),
    },
  });

  state.candleSeries = state.candleChart.addCandlestickSeries({
    upColor: "#23c483",
    downColor: "#ff5f6d",
    borderUpColor: "#23c483",
    borderDownColor: "#ff5f6d",
    wickUpColor: "#23c483",
    wickDownColor: "#ff5f6d",
    priceLineColor: "#5fb4ff",
  });

  const candleData = rows.map((row) => ({
    time: chartTime(row.timestamp),
    open: row.open,
    high: row.high,
    low: row.low,
    close: row.close,
  }));
  state.candleSeries.setData(candleData);

  state.vwapSeries = state.candleChart.addLineSeries({
    color: "#f8c14a",
    lineWidth: 2,
    priceLineVisible: false,
    lastValueVisible: true,
  });
  if (levels.vwap) {
    state.vwapSeries.setData(rows.map((row) => ({ time: chartTime(row.timestamp), value: levels.vwap })));
  }

  const last = rows[rows.length - 1];
  const prev = rows[rows.length - 2] || last;
  addPriceLine("Last", last.close, "#5fb4ff", LightweightCharts.LineStyle.Solid);
  addPriceLine("VWAP", levels.vwap, "#f8c14a", LightweightCharts.LineStyle.Dashed);
  addPriceLine("Prev High", prev.high, "#79e3b5", LightweightCharts.LineStyle.Dashed);
  addPriceLine("Prev Low", prev.low, "#ff9a9f", LightweightCharts.LineStyle.Dashed);
  addPriceLine("Support", levels.support, "#23c483", LightweightCharts.LineStyle.LargeDashed);
  addPriceLine("Resistance", levels.resistance, "#ff5f6d", LightweightCharts.LineStyle.LargeDashed);
  renderLevelBadges(rows, levels);

  state.candleChart.timeScale().fitContent();
}

function chartTime(timestamp) {
  return Math.floor(Number(timestamp) + IST_OFFSET_SECONDS);
}

function addPriceLine(title, price, color, lineStyle) {
  if (price === undefined || price === null || Number.isNaN(Number(price)) || !state.candleSeries) return;
  state.priceLines.push(
    state.candleSeries.createPriceLine({
      price: Number(price),
      color,
      lineWidth: 1,
      lineStyle,
      axisLabelVisible: true,
      title,
    }),
  );
}

function renderLevelBadges(rows, levels = {}) {
  if (!levelBadges) return;
  const highs = rows.map((row) => row.high);
  const lows = rows.map((row) => row.low);
  const visibleHigh = Math.max(...highs);
  const visibleLow = Math.min(...lows);
  const supportState = levelPosition(levels.support, visibleLow, visibleHigh);
  const resistanceState = levelPosition(levels.resistance, visibleLow, visibleHigh);

  levelBadges.innerHTML = `
    <div class="level-badge support ${supportState}">
      <span>Support</span><strong>${displayLevel(levels.support)}</strong><small>${supportText(supportState)}</small>
    </div>
    <div class="level-badge resistance ${resistanceState}">
      <span>Resistance</span><strong>${displayLevel(levels.resistance)}</strong><small>${supportText(resistanceState)}</small>
    </div>
  `;
}

function levelPosition(level, low, high) {
  const price = Number(level);
  if (!Number.isFinite(price)) return "missing";
  if (price > high) return "above";
  if (price < low) return "below";
  return "visible";
}

function displayLevel(level) {
  const price = Number(level);
  return Number.isFinite(price) ? fmt.format(price) : "--";
}

function supportText(position) {
  if (position === "above") return "above candles";
  if (position === "below") return "below candles";
  if (position === "visible") return "line on chart";
  return "not available";
}

function renderCanvasFallback(rows, levels = {}) {
  state.candleRows = rows;
  state.candleLevels = levels;
  const container = document.getElementById("candleChart");
  container.innerHTML = '<canvas id="candleCanvas"></canvas>';
  drawCandles(rows, levels);
}

function drawCandles(rows, levels = {}) {
  const canvas = document.getElementById("candleCanvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.max(1, Math.floor(rect.width * dpr));
  canvas.height = Math.max(1, Math.floor(rect.height * dpr));
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, rect.width, rect.height);

  const width = rect.width;
  const height = rect.height;
  const pad = { left: 58, right: 72, top: 22, bottom: 34 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  ctx.fillStyle = "#101824";
  ctx.fillRect(0, 0, width, height);

  if (!rows.length) {
    ctx.fillStyle = "#8ea0b6";
    ctx.font = "14px Inter, system-ui, sans-serif";
    ctx.fillText("No Yahoo candle data", pad.left, height / 2);
    return;
  }

  const candles = rows.slice(-60);
  const highs = candles.map((row) => row.high);
  const lows = candles.map((row) => row.low);
  const visibleHigh = Math.max(...highs);
  const visibleLow = Math.min(...lows);
  const buffer = Math.max((visibleHigh - visibleLow) * 0.15, visibleHigh * 0.001);
  const maxPrice = visibleHigh + buffer;
  const minPrice = visibleLow - buffer;
  const priceToY = (price) => pad.top + ((maxPrice - price) / (maxPrice - minPrice || 1)) * plotH;
  const xStep = plotW / candles.length;
  const candleW = Math.max(3, Math.min(12, xStep * 0.58));

  drawGrid(ctx, pad, width, height, minPrice, maxPrice, priceToY);

  candles.forEach((row, index) => {
    const x = pad.left + index * xStep + xStep / 2;
    const yOpen = priceToY(row.open);
    const yClose = priceToY(row.close);
    const yHigh = priceToY(row.high);
    const yLow = priceToY(row.low);
    const bullish = row.close >= row.open;
    const color = bullish ? "#23c483" : "#ff5f6d";

    ctx.strokeStyle = color;
    ctx.lineWidth = 1.25;
    ctx.beginPath();
    ctx.moveTo(x, yHigh);
    ctx.lineTo(x, yLow);
    ctx.stroke();

    ctx.fillStyle = color;
    const bodyTop = Math.min(yOpen, yClose);
    const bodyHeight = Math.max(2, Math.abs(yClose - yOpen));
    ctx.fillRect(x - candleW / 2, bodyTop, candleW, bodyHeight);
  });

  const last = candles[candles.length - 1];
  const prev = candles[candles.length - 2] || last;
  drawLevel(ctx, "Last", last.close, "#5fb4ff", priceToY, pad, width, minPrice, maxPrice, false);
  drawLevel(ctx, "VWAP", levels.vwap, "#f8c14a", priceToY, pad, width, minPrice, maxPrice, true);
  drawLevel(ctx, "Prev High", prev.high, "#79e3b5", priceToY, pad, width, minPrice, maxPrice, true);
  drawLevel(ctx, "Prev Low", prev.low, "#ff9a9f", priceToY, pad, width, minPrice, maxPrice, true);
  drawLevel(ctx, "Support", levels.support, "#23c483", priceToY, pad, width, minPrice, maxPrice, true);
  drawLevel(ctx, "Resistance", levels.resistance, "#ff5f6d", priceToY, pad, width, minPrice, maxPrice, true);

  ctx.fillStyle = "#8ea0b6";
  ctx.font = "11px Inter, system-ui, sans-serif";
  candles.filter((_, index) => index % Math.ceil(candles.length / 6) === 0).forEach((row, index) => {
    const sourceIndex = candles.indexOf(row);
    const x = pad.left + sourceIndex * xStep + xStep / 2;
    ctx.fillText(row.time.slice(11, 16), x - 14, height - 12);
  });
}

function drawGrid(ctx, pad, width, height, minPrice, maxPrice, priceToY) {
  ctx.strokeStyle = "rgba(142, 160, 182, 0.14)";
  ctx.lineWidth = 1;
  ctx.font = "11px Inter, system-ui, sans-serif";
  ctx.fillStyle = "#8ea0b6";

  for (let i = 0; i <= 4; i += 1) {
    const price = minPrice + ((maxPrice - minPrice) * i) / 4;
    const y = priceToY(price);
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(width - pad.right, y);
    ctx.stroke();
    ctx.fillText(fmt.format(price.toFixed(2)), width - pad.right + 8, y + 4);
  }
}

function drawLevel(ctx, label, price, color, priceToY, pad, width, minPrice, maxPrice, dashed) {
  if (price === undefined || price === null || Number.isNaN(Number(price))) return;
  const numericPrice = Number(price);
  const inRange = numericPrice >= minPrice && numericPrice <= maxPrice;
  const y = inRange ? priceToY(numericPrice) : numericPrice > maxPrice ? pad.top + 8 : pad.top + (priceToY(minPrice) - pad.top) - 8;

  ctx.save();
  ctx.strokeStyle = color;
  ctx.fillStyle = color;
  ctx.lineWidth = inRange ? 1.3 : 1;
  ctx.setLineDash(dashed ? [6, 5] : []);
  ctx.beginPath();
  ctx.moveTo(pad.left, y);
  ctx.lineTo(width - pad.right, y);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.font = "11px Inter, system-ui, sans-serif";
  const text = `${label} ${fmt.format(numericPrice.toFixed(2))}`;
  const textW = ctx.measureText(text).width + 10;
  ctx.fillRect(width - pad.right - textW, y - 10, textW, 18);
  ctx.fillStyle = label === "VWAP" ? "#101824" : "#06110d";
  if (label === "Resistance" || label === "Prev Low") ctx.fillStyle = "#1c0508";
  if (label === "Last") ctx.fillStyle = "#06111c";
  ctx.fillText(text, width - pad.right - textW + 5, y + 4);
  ctx.restore();
}

function chartOptions(footerLabel, beginAtZero = true, sourceRows = []) {
  return {
    responsive: true,
    maintainAspectRatio: false,
    interaction: { intersect: false, mode: "index" },
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: "#0d1420",
        borderColor: "#243142",
        borderWidth: 1,
        callbacks: {
          label: (context) => {
            const row = sourceRows[context.dataIndex];
            if (row) {
              return [
                `O: ${fmt.format(row.open)} H: ${fmt.format(row.high)}`,
                `L: ${fmt.format(row.low)} C: ${fmt.format(row.close)}`,
                `Vol: ${fmt.format(row.volume)}`,
              ];
            }
            return `${context.dataset.label}: ${fmt.format(context.raw)}`;
          },
          footer: (items) => footerLabel(items[0]) || undefined,
        },
      },
    },
    scales: {
      x: { grid: { display: false }, ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: 16 } },
      y: { beginAtZero, ticks: { callback: (value) => fmt.format(value) } },
    },
  };
}

function replaceChart(existingChart, canvasId, config) {
  if (existingChart) existingChart.destroy();
  return new Chart(document.getElementById(canvasId), config);
}

function resetDashboard(message) {
  showBanner(message);
  ["pcr", "support", "resistance", "atm", "signal", "entry", "stopLoss", "target", "targetPoints", "confidenceLabel", "confidenceScore", "holdTime", "ceChange", "peChange", "totalCeOi", "totalPeOi", "maxCeOi", "maxPeOi", "yahooTrend", "yahooPrice", "yahooUpdated", "yahooOpen", "yahooHigh", "yahooLow", "yahooClose", "yahooVwap", "yahooVolume", "todayTotal", "todayWins", "todayLosses", "todayAccuracy", "todayOpen", "maxSignals"].forEach((id) => {
    el[id].textContent = "--";
  });
  el.sourceFile.textContent = "No Data";
  el.dataSource.textContent = "Waiting";
  el.signalBadge.textContent = "No Data";
  el.signalBadge.className = "badge";
  el.signalReason.textContent = "Add CSV files to the data folder or upload one here.";
  el.smartMoneyStatus.textContent = "--";
  renderMeters(0, 0);
  signalCard.classList.remove("bullish", "bearish");
  renderBuildup([]);
  renderOiChart([], 0, 0, 0);
  renderCandleChart([]);
  renderYahooCandles(null);
}

function showBanner(message) {
  banner.textContent = message;
  banner.classList.remove("hidden");
}

function hideBanner() {
  banner.classList.add("hidden");
}

refreshAll();
setInterval(refreshAll, REFRESH_MS);
window.addEventListener("resize", () => renderCandleChart(state.candleRows, state.candleLevels || {}));
