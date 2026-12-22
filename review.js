const state = {
  year: "",
  aircraft: [],
  flights: [],
  pageTotals: { hours: "", dual: "", landings: "" },
  raw: { left: [], right: [] },
  templateText: "",
  status: "OCR has not run yet.",
};

const aircraftBody = document.querySelector("#aircraftTable tbody");
const flightBody = document.querySelector("#flightTable tbody");
const totalsEl = document.querySelector("#totals");
const previewEl = document.querySelector("#csvPreview");
const yearInput = document.querySelector("#yearInput");
const statusEl = document.querySelector("#ocrStatus");
const progressEl = document.querySelector("#ocrProgress");
const progressBar = document.querySelector("#ocrProgressBar");
const ocrBtn = document.querySelector("#ocrBtn");
const rawEl = document.querySelector("#ocrRaw");
const photoLeft = document.querySelector("#photoLeft");
const photoRight = document.querySelector("#photoRight");

function num(value) {
  const n = Number(value);
  return Number.isFinite(n) ? n : 0;
}

function round1(value) {
  return Math.round(value * 10) / 10;
}

function csvEscape(value) {
  const text = String(value ?? "");
  if (/[",\n]/.test(text)) return `"${text.replace(/"/g, '""')}"`;
  return text;
}

function escapeAttr(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;");
}

const ROUTE_STOPWORDS = new Set(["VIA", "AND", "THE", "TO", "FROM", "RTE", "ROUTE", "THEN"]);

function airportCodes(text) {
  const codes = [];
  const tokens = String(text || "").toUpperCase().match(/[A-Z0-9]{2,5}/g) || [];
  tokens.forEach((raw) => {
    if (ROUTE_STOPWORDS.has(raw) || !/[A-Z]/.test(raw)) return;
    let parts = [raw];
    if (/^[A-Z]+$/.test(raw) && raw.length > 4 && raw.length % 4 === 0) {
      parts = raw.match(/.{4}/g) || [raw];
    } else if (/^[A-Z]+$/.test(raw) && raw.length > 4) {
      parts = [raw.slice(0, 4)];
    }
    parts.forEach((token) => {
      if (!ROUTE_STOPWORDS.has(token) && /[A-Z]/.test(token) && token.length >= 2 && token.length <= 5) {
        codes.push(token);
      }
    });
  });
  return codes;
}

function splitRoute(fromText, toText, routeText) {
  let start = airportCodes(fromText);
  let end = airportCodes(toText);
  let via = airportCodes(routeText);
  if (start.length > 1 && !via.length && end.length <= 1) {
    via = start.slice(1);
    start = start.slice(0, 1);
    if (end.length && via.length && via[via.length - 1] === end[0]) via = via.slice(0, -1);
    else if (!end.length && via.length) {
      end = [via[via.length - 1]];
      via = via.slice(0, -1);
    }
  }
  if (end.length > 1 && !via.length) {
    if (!start.length) {
      start = [end[0]];
      via = end.slice(1, -1);
      end = end.slice(-1);
    } else {
      via = end.slice(0, -1);
      end = end.slice(-1);
    }
  }
  const from = start[0] || "";
  const to = end.length ? end[end.length - 1] : "";
  const route = via.filter((code) => code !== from && code !== to).join(" ");
  return { from, to, route };
}

function normalizeRoute(text) {
  return airportCodes(text).join(" ");
}

function routeIsValid(text) {
  const value = String(text || "").trim();
  if (!value) return true;
  const tokens = value.toUpperCase().split(/[^A-Z0-9]+/).filter(Boolean);
  return tokens.length > 0 && tokens.every((token) => (
    !ROUTE_STOPWORDS.has(token) && /[A-Z]/.test(token) && token.length >= 2 && token.length <= 5
  ));
}

function showPhoto(side, url) {
  const image = side === "left" ? photoLeft : photoRight;
  const empty = document.querySelector(side === "left" ? "#photoLeftEmpty" : "#photoRightEmpty");
  if (url) {
    image.src = url;
    image.hidden = false;
    empty.hidden = true;
  } else {
    image.removeAttribute("src");
    image.hidden = true;
    empty.hidden = false;
  }
}

function applyPages(pages) {
  showPhoto("left", pages.left || pages.pages?.[0] || "");
  showPhoto("right", pages.right || pages.pages?.[1] || "");
}

function parseCsv(text) {
  const rows = [];
  let row = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"' && text[i + 1] === '"') {
        cell += '"';
        i += 1;
      } else if (ch === '"') {
        quoted = false;
      } else {
        cell += ch;
      }
    } else if (ch === '"') {
      quoted = true;
    } else if (ch === ",") {
      row.push(cell);
      cell = "";
    } else if (ch === "\n") {
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else if (ch !== "\r") {
      cell += ch;
    }
  }
  if (cell.length || row.length) {
    row.push(cell);
    rows.push(row);
  }
  return rows;
}

function toCsv(rows) {
  return rows.map((row) => row.map(csvEscape).join(",")).join("\n") + "\n";
}

function exportDate(md) {
  if (!md || !state.year) return md || "";
  const parts = md.split("-");
  if (parts.length !== 2 || !parts[0] || !parts[1]) return md;
  return `${state.year}-${parts[0]}-${parts[1]}`;
}

function blankRow(width) {
  return Array.from({ length: width }, () => "");
}

function applyDraft(draft) {
  state.year = draft.year || "";
  yearInput.value = state.year;
  state.aircraft = draft.aircraft || [];
  state.flights = (draft.flights || []).map((flight) => ({
    date: flight.date || "",
    aircraftId: flight.aircraftId || "",
    from: flight.from || "",
    to: flight.to || "",
    route: flight.route || "",
    total: flight.total || "",
    dual: flight.dual || "",
    landings: flight.landings || "",
    pic: flight.pic || "",
    night: flight.night || "",
    solo: flight.solo || "",
    xc: flight.xc || "",
    remarks: flight.remarks || "",
    flags: flight.flags || [],
  }));
  state.pageTotals = draft.pageTotals || { hours: "", dual: "", landings: "" };
  state.raw = draft.raw || { left: [], right: [] };
  state.status = draft.source === "ocr"
    ? `Read by ${draft.engine || "local OCR"} in ${draft.module || "ocr_logbook.py"}: ${state.flights.length} flight rows.`
    : "OCR has not run yet. Click Run OCR.";
}

function buildCsv() {
  const rows = parseCsv(state.templateText);
  const width = Math.max(...rows.map((row) => row.length), 69);
  rows.forEach((row) => {
    while (row.length < width) row.push("");
  });

  state.aircraft.forEach((aircraft, index) => {
    const rowIndex = 5 + index;
    if (!rows[rowIndex]) rows[rowIndex] = blankRow(width);
    rows[rowIndex][0] = aircraft.aircraftId;
    rows[rowIndex][1] = "aircraft";
    rows[rowIndex][2] = aircraft.typeCode;
    rows[rowIndex][3] = "";
    rows[rowIndex][4] = aircraft.make;
    rows[rowIndex][5] = aircraft.model;
    rows[rowIndex][6] = aircraft.gearType;
    rows[rowIndex][7] = aircraft.engineType;
    rows[rowIndex][8] = aircraft.categoryClass;
  });

  const flightRows = state.flights.map((flight) => {
    const row = blankRow(width);
    row[0] = exportDate(flight.date);
    row[1] = flight.aircraftId;
    row[2] = flight.from;
    row[3] = flight.to;
    row[4] = flight.route || "";
    row[11] = flight.total;
    row[12] = flight.pic;
    row[14] = flight.night;
    row[15] = flight.solo;
    row[16] = flight.xc;
    row[26] = flight.landings;
    row[46] = flight.dual;
    row[56] = flight.remarks;
    return row;
  });

  return toCsv(rows.concat(flightRows));
}

function renderTotals() {
  const hours = round1(state.flights.reduce((sum, flight) => sum + num(flight.total), 0));
  const dual = round1(state.flights.reduce((sum, flight) => sum + num(flight.dual), 0));
  const landings = state.flights.reduce((sum, flight) => sum + num(flight.landings), 0);
  const items = [
    ["Hours", hours, state.pageTotals.hours],
    ["Dual received", dual, state.pageTotals.dual],
    ["Day landings", landings, state.pageTotals.landings],
  ];
  totalsEl.innerHTML = items.map(([label, value, expected]) => {
    const expectedText = expected === "" || expected == null ? "not read" : expected;
    const ok = expected !== "" && expected != null && Number(value) === Number(expected);
    return `<div class="stat ${ok ? "ok" : "warn"}"><span>${label}</span><strong>${value}</strong><span>Page total ${expectedText}</span></div>`;
  }).join("");
}

function renderAircraft() {
  aircraftBody.innerHTML = state.aircraft.map((aircraft, index) => `
    <tr>
      ${["aircraftId", "typeCode", "make", "model", "gearType", "engineType", "categoryClass"].map((key) => `
        <td><input data-aircraft="${index}" data-key="${key}" value="${escapeAttr(aircraft[key] || "")}"></td>
      `).join("")}
    </tr>
  `).join("");
}

function renderFlights() {
  flightBody.innerHTML = state.flights.map((flight, index) => `
    <tr>
      <td class="date ${flight.flags?.includes("date") ? "flag" : ""}"><input data-flight="${index}" data-key="date" value="${escapeAttr(flight.date)}"></td>
      <td class="${flight.flags?.includes("aircraftId") ? "flag" : ""}"><input data-flight="${index}" data-key="aircraftId" value="${escapeAttr(flight.aircraftId)}"></td>
      <td class="narrow"><input data-flight="${index}" data-key="from" value="${escapeAttr(flight.from)}"></td>
      <td class="route ${flight.flags?.includes("route") || !routeIsValid(flight.route) ? "flag invalid" : ""}"><input data-flight="${index}" data-key="route" value="${escapeAttr(flight.route || "")}" placeholder="KJFK KORD"></td>
      <td class="narrow"><input data-flight="${index}" data-key="to" value="${escapeAttr(flight.to)}"></td>
      <td class="narrow ${flight.flags?.includes("total") ? "flag" : ""}"><input data-flight="${index}" data-key="total" value="${escapeAttr(flight.total)}"></td>
      <td class="narrow ${flight.flags?.includes("dual") ? "flag" : ""}"><input data-flight="${index}" data-key="dual" value="${escapeAttr(flight.dual)}"></td>
      <td class="narrow ${flight.flags?.includes("landings") ? "flag" : ""}"><input data-flight="${index}" data-key="landings" value="${escapeAttr(flight.landings)}"></td>
      <td class="narrow"><input data-flight="${index}" data-key="pic" value="${escapeAttr(flight.pic)}"></td>
      <td class="narrow"><input data-flight="${index}" data-key="night" value="${escapeAttr(flight.night)}"></td>
      <td class="narrow"><input data-flight="${index}" data-key="solo" value="${escapeAttr(flight.solo)}"></td>
      <td class="narrow"><input data-flight="${index}" data-key="xc" value="${escapeAttr(flight.xc)}"></td>
      <td class="remarks ${flight.flags?.includes("remarks") ? "flag" : ""}"><textarea data-flight="${index}" data-key="remarks">${escapeAttr(flight.remarks)}</textarea></td>
      <td><button type="button" class="secondary" data-remove="${index}">Remove</button></td>
    </tr>
  `).join("");
}

function renderRaw() {
  const left = (state.raw.left || []).map((line, index) => `L${index + 1}: ${line || "(blank)"}`).join("\n");
  const right = (state.raw.right || []).map((line, index) => `R${index + 1}: ${line || "(blank)"}`).join("\n");
  rawEl.textContent = [left, right].filter(Boolean).join("\n\n") || "Run OCR to see the raw text from each page row.";
}

function renderPreview() {
  if (!state.templateText) {
    previewEl.textContent = "Template CSV is still loading.";
    return;
  }
  const csv = buildCsv();
  const lines = csv.trim().split("\n");
  const aircraftLines = lines.slice(5, 5 + Math.max(state.aircraft.length, 1));
  previewEl.textContent = lines.slice(0, 5)
    .concat(aircraftLines, ["..."], lines.slice(-Math.max(state.flights.length, 1)))
    .join("\n");
}

function renderProgress(progress) {
  const running = Boolean(progress?.running);
  progressEl.hidden = !running && !(progress?.percent > 0 && progress?.percent < 100);
  progressBar.style.width = `${progress?.percent || 0}%`;
  if (running || progress?.step) {
    const rows = progress.rowsTotal ? ` ${progress.rowsDone} of ${progress.rowsTotal} rows.` : "";
    state.status = `${progress.step}${rows} ${progress.percent || 0}%`;
  }
  statusEl.textContent = state.status;
}

function render() {
  statusEl.textContent = state.status;
  renderAircraft();
  renderFlights();
  renderTotals();
  renderRaw();
  renderPreview();
}

function downloadCsv() {
  const blob = new Blob([buildCsv()], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "foreflight_logbook_import.csv";
  link.click();
  URL.revokeObjectURL(url);
}

async function pollProgress() {
  while (state.ocrRunning) {
    try {
      const response = await fetch("/api/ocr-progress");
      const progress = await response.json();
      renderProgress(progress);
    } catch (error) {
      state.status = String(error);
      statusEl.textContent = state.status;
    }
    await new Promise((resolve) => setTimeout(resolve, 400));
  }
}

async function runOcr() {
  if (!photoLeft.getAttribute("src") || !photoRight.getAttribute("src")) {
    state.status = "Upload a left photo and a right photo before running OCR.";
    statusEl.textContent = state.status;
    return;
  }
  state.ocrRunning = true;
  ocrBtn.disabled = true;
  state.status = "Running OCR on the page photos...";
  renderProgress({ running: true, percent: 1, step: state.status, rowsDone: 0, rowsTotal: 0 });
  const polling = pollProgress();
  try {
    const response = await fetch("/api/ocr");
    const draft = await response.json();
    state.ocrRunning = false;
    await polling;
    if (!response.ok || draft.error) {
      state.status = draft.error || "OCR failed.";
      renderProgress({ running: false, percent: 0, step: state.status });
      render();
      return;
    }
    applyDraft(draft);
    if (draft.pages?.length) applyPages({ pages: draft.pages, left: draft.pages[0], right: draft.pages[1] });
    progressEl.hidden = true;
    progressBar.style.width = "0";
    render();
  } finally {
    state.ocrRunning = false;
    ocrBtn.disabled = false;
  }
}

document.body.addEventListener("input", (event) => {
  const target = event.target;
  if (target === yearInput) {
    state.year = yearInput.value;
    renderPreview();
    return;
  }
  if (target.dataset.aircraft) {
    state.aircraft[Number(target.dataset.aircraft)][target.dataset.key] = target.value;
    renderPreview();
    return;
  }
  if (target.dataset.flight) {
    const flight = state.flights[Number(target.dataset.flight)];
    const key = target.dataset.key;
    flight[key] = target.value;
    if (key === "from" || key === "to" || key === "route") {
      flight[key] = target.value;
      flight.flags = (flight.flags || []).filter((flag) => flag !== "route" && flag !== key);
      if (key === "route" && !routeIsValid(target.value) && airportCodes(target.value).length === 0 && target.value.trim()) {
        flight.flags.push("route");
      }
    } else {
      flight.flags = (flight.flags || []).filter((flag) => flag !== key);
    }
    renderTotals();
    renderPreview();
  }
});

document.body.addEventListener("change", (event) => {
  const target = event.target;
  if (!target.dataset?.flight) return;
  const key = target.dataset.key;
  if (key !== "from" && key !== "to" && key !== "route") return;
  const flight = state.flights[Number(target.dataset.flight)];
  flight[key] = target.value;
  const parsed = splitRoute(flight.from, flight.to, flight.route);
  flight.from = parsed.from || airportCodes(flight.from)[0] || flight.from.trim().toUpperCase();
  flight.to = parsed.to || airportCodes(flight.to).slice(-1)[0] || flight.to.trim().toUpperCase();
  flight.route = parsed.route || normalizeRoute(flight.route);
  flight.flags = (flight.flags || []).filter((flag) => flag !== "route" && flag !== "from" && flag !== "to");
  if (flight.from && flight.from.length < 3) flight.flags.push("from");
  if (flight.to && flight.to.length < 3) flight.flags.push("to");
  if (!routeIsValid(flight.route)) flight.flags.push("route");
  const index = target.dataset.flight;
  const fromInput = flightBody.querySelector(`input[data-flight="${index}"][data-key="from"]`);
  const toInput = flightBody.querySelector(`input[data-flight="${index}"][data-key="to"]`);
  const routeInput = flightBody.querySelector(`input[data-flight="${index}"][data-key="route"]`);
  if (fromInput) fromInput.value = flight.from;
  if (toInput) toInput.value = flight.to;
  if (routeInput) {
    routeInput.value = flight.route;
    routeInput.closest("td")?.classList.toggle("flag", flight.flags.includes("route"));
    routeInput.closest("td")?.classList.toggle("invalid", flight.flags.includes("route"));
  }
  renderPreview();
});

async function uploadPhoto(side, file) {
  if (!file) return;
  state.status = `Uploading the ${side} page photo...`;
  statusEl.textContent = state.status;
  const response = await fetch(`/api/pages/${side}`, {
    method: "POST",
    headers: { "Content-Type": file.type || "application/octet-stream" },
    body: file,
  });
  const payload = await response.json();
  if (!response.ok || payload.error) {
    state.status = payload.error || `Could not upload the ${side} photo.`;
    statusEl.textContent = state.status;
    return;
  }
  applyPages(payload);
  state.status = `Uploaded the ${side} page photo.`;
  statusEl.textContent = state.status;
}

document.body.addEventListener("click", (event) => {
  const remove = event.target.dataset.remove;
  if (remove !== undefined) {
    state.flights.splice(Number(remove), 1);
    render();
  }
});

ocrBtn.addEventListener("click", () => {
  runOcr().catch((error) => {
    state.status = String(error);
    render();
  });
});

document.querySelector("#resetBtn").addEventListener("click", () => {
  fetch("/api/draft")
    .then((response) => response.json())
    .then((draft) => {
      applyDraft(draft);
      render();
    });
});

document.querySelector("#addFlightBtn").addEventListener("click", () => {
  state.flights.push({
    date: "", aircraftId: "", from: "", to: "", route: "", total: "", dual: "", landings: "",
    pic: "", night: "", solo: "", xc: "", remarks: "", flags: [],
  });
  render();
});

document.querySelector("#exportBtn").addEventListener("click", downloadCsv);
document.querySelector("#exportPreviewBtn").addEventListener("click", downloadCsv);
document.querySelector("#uploadLeft").addEventListener("change", (event) => {
  uploadPhoto("left", event.target.files?.[0]).catch((error) => {
    state.status = String(error);
    statusEl.textContent = state.status;
  });
});
document.querySelector("#uploadRight").addEventListener("change", (event) => {
  uploadPhoto("right", event.target.files?.[0]).catch((error) => {
    state.status = String(error);
    statusEl.textContent = state.status;
  });
});

Promise.all([
  fetch("templates/logbook_template_faa_1.csv").then((response) => response.text()),
  fetch("/api/pages").then((response) => response.json()),
  fetch("/api/draft").then((response) => response.json()),
]).then(([template, pages, draft]) => {
  state.templateText = template;
  applyPages(pages);
  applyDraft(draft);
  render();
}).catch(() => {
  previewEl.textContent = "Could not load the ForeFlight template or OCR draft.";
});

render();
