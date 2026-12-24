const state = {
  year: "",
  aircraft: [],
  airports: [],
  selectedAirport: "",
  aircraftIds: [],
  selectedAircraft: "",
  selectedCell: null,
  selectedColumn: "",
  selectedRow: null,
  columnBoxes: {},
  rowBoxes: {},
  ocrPoints: null,
  layout: { left: { rows: [] }, right: { rows: [] } },
  flights: [],
  pageTotals: { hours: "", dual: "", landings: "" },
  raw: { left: [], right: [] },
  templateText: "",
  status: "OCR has not run yet.",
};

const aircraftBody = document.querySelector("#aircraftTable tbody");
const aircraftIdentBody = document.querySelector("#aircraftIdentTable tbody");
const airportBody = document.querySelector("#airportTable tbody");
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
const HOUR_FIELDS = ["total", "dual", "pic", "night", "solo", "xc", "actualInstrument", "simulatedInstrument"];
const RIGHT_FIELDS = ["landings", "nightLandings", "dual", "remarks", "pic", "night", "solo", "xc"];
const LEFT_FIELDS = ["date", "aircraftId", "from", "to", "total", "landings", "nightLandings", "actualInstrument", "simulatedInstrument"];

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

function normalizeHoursInput(value) {
  const raw = value.trim();
  if (/^\d{1,2}\.\d$/.test(raw)) return `${Number(raw.split(".")[0])}.${raw.split(".")[1]}`;
  if (/^\.\d$/.test(raw)) return `0.${raw[1]}`;
  if (/^\d$/.test(raw)) return `${raw}.0`;
  if (/^\d{2}$/.test(raw)) return `${raw[0]}.${raw[1]}`;
  return "";
}

function normalizeDateInput(value) {
  const compact = value.trim().replace(/[.\s]/g, "/");
  const match = compact.match(/^(\d{1,2})[/-](\d{1,2})$/) || compact.match(/^(\d{2})(\d{2})$/);
  if (!match) return "";
  const month = Number(match[1]);
  const day = Number(match[2]);
  if (month < 1 || month > 12 || day < 1 || day > 31) return "";
  return `${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

function blankRow(width) {
  return Array.from({ length: width }, () => "");
}

function applyDraft(draft) {
  state.year = draft.year || "";
  yearInput.value = state.year;
  state.aircraft = draft.aircraft || [];
  state.flights = (draft.flights || []).map((flight, index) => ({
    pageRow: index,
    date: flight.date || "",
    aircraftId: flight.aircraftId || "",
    from: flight.from || "",
    route: flight.route || "",
    to: flight.to || "",
    total: flight.total || "",
    dual: flight.dual || "",
    landings: flight.landings || "",
    nightLandings: flight.nightLandings || "",
    pic: flight.pic || "",
    night: flight.night || "",
    solo: flight.solo || "",
    xc: flight.xc || "",
    actualInstrument: flight.actualInstrument || "",
    simulatedInstrument: flight.simulatedInstrument || "",
    remarks: flight.remarks || "",
    flags: flight.flags || [],
    boxes: {},
  }));
  state.pageTotals = draft.pageTotals || { hours: "", dual: "", landings: "" };
  rebuildAirports();
  rebuildAircraftIds();
  state.layout = draft.layout || { left: { rows: [] }, right: { rows: [] } };
  state.raw = draft.raw || { left: [], right: [] };
  state.status = draft.source === "ocr"
    ? `Read by ${draft.engine || "local OCR"} in ${draft.module || "ocr_logbook.py"}: ${state.flights.length} flight rows.`
    : "OCR has not run yet. Click Run OCR.";
}

function templateReady() {
  return state.templateText.startsWith("ForeFlight Logbook Import")
    && state.templateText.includes("Aircraft Table")
    && state.templateText.includes("Flights Table");
}

function buildCsv() {
  if (!templateReady()) {
    throw new Error("The ForeFlight template did not load, so the CSV was not written.");
  }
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
    row[4] = flight.route;
    row[11] = flight.total;
    row[12] = flight.pic;
    row[14] = flight.night;
    row[15] = flight.solo;
    row[16] = flight.xc;
    row[26] = flight.landings;
    row[27] = flight.nightLandings;
    row[30] = flight.actualInstrument;
    row[31] = flight.simulatedInstrument;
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

function airportCodesFromFlight(flight) {
  return [flight.from, flight.to, ...(flight.route || "").split(/\s+/)]
    .map((code) => String(code || "").trim().toUpperCase())
    .filter(Boolean);
}

function airportPlaces(code) {
  const wanted = String(code || "").trim().toUpperCase();
  const places = [];
  state.flights.forEach((flight, index) => {
    if ((flight.from || "").trim().toUpperCase() === wanted) places.push({ flight: index, field: "from", label: `${index + 1} From` });
    if ((flight.route || "").split(/\s+/).some((part) => part.trim().toUpperCase() === wanted)) {
      places.push({ flight: index, field: "route", label: `${index + 1} Route` });
    }
    if ((flight.to || "").trim().toUpperCase() === wanted) places.push({ flight: index, field: "to", label: `${index + 1} To` });
  });
  return places;
}

function rebuildAirports() {
  const previous = new Map((state.airports || []).map((airport) => [airport.ocr, airport.confirmed]));
  const counts = new Map();
  state.flights.forEach((flight) => {
    airportCodesFromFlight(flight).forEach((code) => {
      counts.set(code, (counts.get(code) || 0) + 1);
    });
  });
  state.airports = [...counts.entries()].map(([ocr, count]) => ({
    ocr,
    confirmed: previous.get(ocr) || ocr,
    count,
    places: airportPlaces(ocr),
  }));
  if (state.selectedAirport && !state.airports.some((airport) => airport.ocr === state.selectedAirport)) {
    state.selectedAirport = "";
  }
}

function selectedAirportCodes() {
  const airport = state.airports.find((item) => item.ocr === state.selectedAirport);
  if (!airport) return new Set();
  return new Set([airport.ocr, airport.confirmed].filter(Boolean).map((code) => code.toUpperCase()));
}

function cellMatchesAirport(value, codes) {
  return String(value || "")
    .split(/\s+/)
    .some((part) => codes.has(part.trim().toUpperCase()));
}

function aircraftPlaces(aircraftId) {
  const wanted = String(aircraftId || "").trim().toUpperCase();
  return state.flights.flatMap((flight, index) => (
    (flight.aircraftId || "").trim().toUpperCase() === wanted
      ? [{ flight: index, field: "aircraftId", label: `${index + 1} Aircraft` }]
      : []
  ));
}

function rebuildAircraftIds() {
  const previous = new Map((state.aircraftIds || []).map((item) => [item.ocr, item.confirmed]));
  const counts = new Map();
  state.flights.forEach((flight) => {
    const id = String(flight.aircraftId || "").trim().toUpperCase();
    if (id) counts.set(id, (counts.get(id) || 0) + 1);
  });
  state.aircraftIds = [...counts.entries()].map(([ocr, count]) => ({
    ocr,
    confirmed: previous.get(ocr) || ocr,
    count,
    places: aircraftPlaces(ocr),
  }));
  if (state.selectedAircraft && !state.aircraftIds.some((item) => item.ocr === state.selectedAircraft)) {
    state.selectedAircraft = "";
  }
}

function selectedAircraftIds() {
  const item = state.aircraftIds.find((entry) => entry.ocr === state.selectedAircraft);
  if (!item) return new Set();
  return new Set([item.ocr, item.confirmed].filter(Boolean).map((value) => value.toUpperCase()));
}

function polygonMarkup(points) {
  if (!points) return "";
  return `<polygon points="${points.map((point) => point.join(",")).join(" ")}"></polygon>`;
}

function highlightAirportCells() {
  const codes = selectedAirportCodes();
  const aircraftIds = selectedAircraftIds();
  document.querySelectorAll("#airportTable tbody tr").forEach((row) => {
    row.classList.toggle("selected", row.dataset.airportRow === state.selectedAirport);
  });
  document.querySelectorAll("#aircraftIdentTable tbody tr").forEach((row) => {
    row.classList.toggle("selected", row.dataset.aircraftRow === state.selectedAircraft);
  });
  document.querySelectorAll("#flightTable td").forEach((cell) => {
    cell.classList.remove("airport-hit", "cell-hit");
  });
  document.querySelectorAll("#flightTable [data-key=from], #flightTable [data-key=route], #flightTable [data-key=to]").forEach((input) => {
    input.closest("td").classList.toggle("airport-hit", codes.size > 0 && cellMatchesAirport(input.value, codes));
  });
  document.querySelectorAll("#flightTable [data-key=aircraftId]").forEach((input) => {
    input.closest("td").classList.toggle("airport-hit", aircraftIds.size > 0 && aircraftIds.has(input.value.trim().toUpperCase()));
  });
  if (state.selectedCell) {
    const input = document.querySelector(`#flightTable [data-flight="${state.selectedCell.flight}"][data-key="${state.selectedCell.field}"]`);
    if (input) input.closest("td").classList.add("cell-hit");
  }
  document.querySelectorAll("#flightTable th[data-column]").forEach((header) => {
    header.classList.toggle("column-hit", header.dataset.column === state.selectedColumn);
  });
  if (state.selectedRow != null) {
    document.querySelectorAll(`#flightTable [data-flight="${state.selectedRow}"]`).forEach((input) => {
      input.closest("td").classList.add("cell-hit");
    });
  }
  renderPhotoMarks();
  updateCellTools();
  syncCellBoxMode();
}

function renderPhotoMarks() {
  const leftSvg = document.querySelector("#photoMarksLeft");
  const rightSvg = document.querySelector("#photoMarksRight");
  if (!leftSvg || !rightSvg) return;
  const codes = selectedAirportCodes();
  const aircraftIds = selectedAircraftIds();
  const leftRows = state.layout?.left?.rows || [];
  const rightRows = state.layout?.right?.rows || [];
  const selectedFlight = state.selectedCell ? state.flights[state.selectedCell.flight] : null;
  leftSvg.innerHTML = leftRows.map((row, index) => {
    const flight = state.flights.find((item) => item.pageRow === index);
    if (!flight) return "";
    const marks = [];
    if (codes.size > 0) {
      const routeHit = cellMatchesAirport(flight.route, codes);
      if (routeHit || cellMatchesAirport(flight.from, codes)) marks.push(polygonMarkup(row.from));
      if (routeHit || cellMatchesAirport(flight.to, codes)) marks.push(polygonMarkup(row.to));
    }
    if (aircraftIds.size > 0 && aircraftIds.has((flight.aircraftId || "").trim().toUpperCase())) {
      marks.push(polygonMarkup(row.aircraftId));
    }
    return marks.join("");
  }).join("") + editableBoxMarkup("left");
  rightSvg.innerHTML = rightRows.map((row, index) => {
    if (!selectedFlight || selectedFlight.pageRow !== index || state.ocrPoints) return "";
    return polygonMarkup(row[state.selectedCell.field]);
  }).join("") + editableBoxMarkup("right");
}

function editableBoxMarkup(side) {
  if (!state.ocrPoints || activeOcrSide() !== side) return "";
  const points = state.ocrPoints.map((point) => point.join(",")).join(" ");
  const handles = state.ocrPoints.map((point, index) => (
    `<circle class="ocr-handle" data-vertex="${index}" cx="${point[0]}" cy="${point[1]}" r="0.006"></circle>`
  )).join("");
  return `<polygon class="ocr-edit-box" points="${points}"></polygon>${handles}`;
}

function activeOcrSide() {
  if (state.selectedCell) return cellSide(state.selectedCell.field);
  if (state.selectedColumn) return cellSide(state.selectedColumn);
  if (state.selectedRow != null) {
    return document.querySelector("#rightFigure")?.hidden ? "left" : "right";
  }
  return "";
}

function canEditCellBox(side) {
  return Boolean(activeOcrSide()) && activeOcrSide() === side;
}

function rememberCurrentBox() {
  if (!state.ocrPoints) return;
  const points = state.ocrPoints.map((point) => [...point]);
  if (state.selectedCell) {
    const flight = state.flights[state.selectedCell.flight];
    if (!flight) return;
    flight.boxes = flight.boxes || {};
    flight.boxes[state.selectedCell.field] = points;
  } else if (state.selectedColumn) {
    state.columnBoxes[state.selectedColumn] = points;
  } else if (state.selectedRow != null) {
    state.rowBoxes[`${state.selectedRow}:${activeOcrSide()}`] = points;
  }
}

function savedCellBox(flightIndex, field) {
  const points = state.flights[flightIndex]?.boxes?.[field];
  return points ? points.map((point) => [...point]) : null;
}

function syncCellBoxMode() {
  const dock = document.querySelector(".photo-dock");
  if (dock) dock.classList.toggle("cell-box-edit", Boolean(activeOcrSide()));
}

function clearHighlights() {
  rememberCurrentBox();
  state.selectedAirport = "";
  state.selectedAircraft = "";
  state.selectedCell = null;
  state.selectedColumn = "";
  state.selectedRow = null;
  state.ocrPoints = null;
  boxDrag = null;
  syncCellBoxMode();
}

function selectAirport(ocr, scrollTarget) {
  clearHighlights();
  state.selectedAirport = ocr || "";
  if (state.selectedAirport) showSide("left");
  highlightAirportCells();
  if (!scrollTarget || !state.selectedAirport) return;
  const cell = typeof scrollTarget === "object"
    ? document.querySelector(`#flightTable input[data-flight="${scrollTarget.flight}"][data-key="${scrollTarget.field}"]`)
    : document.querySelector("#flightTable td.airport-hit");
  if (cell) cell.scrollIntoView({ block: "center", behavior: "smooth" });
}

function selectAircraft(ocr, scrollTarget) {
  clearHighlights();
  state.selectedAircraft = ocr || "";
  if (state.selectedAircraft) showSide("left");
  highlightAirportCells();
  if (!scrollTarget || !state.selectedAircraft) return;
  const cell = typeof scrollTarget === "object"
    ? document.querySelector(`#flightTable input[data-flight="${scrollTarget.flight}"][data-key="aircraftId"]`)
    : document.querySelector("#flightTable td.airport-hit");
  if (cell) cell.scrollIntoView({ block: "center", behavior: "smooth" });
}

function selectFlightCell(flight, field) {
  clearHighlights();
  state.selectedCell = { flight, field };
  const saved = savedCellBox(flight, field);
  state.ocrPoints = saved || layoutBoxForSelection();
  showSide(cellSide(field));
  highlightAirportCells();
  if (state.ocrPoints && !saved) readSelectedCell();
}

function layoutFieldName(field) {
  return field === "route" ? "from" : field;
}

function columnBoxForField(field) {
  const side = cellSide(field);
  const rows = state.layout?.[side]?.rows || [];
  const key = layoutFieldName(field);
  const polys = rows.map((row) => row[key]).filter(Boolean);
  if (!polys.length) return null;
  const xs = polys.flat().map((point) => point[0]);
  const ys = polys.flat().map((point) => point[1]);
  return rectPoints([Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]);
}

function rowBoxForFlight(flightIndex, side) {
  const flight = state.flights[flightIndex];
  if (!flight || flight.pageRow == null) return null;
  const row = state.layout?.[side]?.rows?.[flight.pageRow];
  if (!row) return null;
  const polys = Object.values(row).filter(Boolean);
  const xs = polys.flat().map((point) => point[0]);
  const ys = polys.flat().map((point) => point[1]);
  return rectPoints([Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]);
}

function selectColumn(field) {
  clearHighlights();
  state.selectedColumn = field;
  state.ocrPoints = state.columnBoxes[field]?.map((point) => [...point]) || columnBoxForField(field);
  showSide(cellSide(field));
  highlightAirportCells();
  if (state.ocrPoints) readSelectedRegion();
}

function selectRow(flightIndex) {
  clearHighlights();
  state.selectedRow = flightIndex;
  const side = document.querySelector("#rightFigure")?.hidden ? "left" : "right";
  state.ocrPoints = state.rowBoxes[`${flightIndex}:${side}`]?.map((point) => [...point]) || rowBoxForFlight(flightIndex, side);
  showSide(side);
  highlightAirportCells();
  if (state.ocrPoints) readSelectedRegion();
}

function applyAircraftId(index, confirmed) {
  const item = state.aircraftIds[index];
  if (!item) return;
  const next = confirmed.trim().toUpperCase();
  const replace = new Set([item.ocr, item.confirmed].filter(Boolean));
  state.flights.forEach((flight) => {
    if (replace.has((flight.aircraftId || "").toUpperCase())) flight.aircraftId = next;
  });
  state.aircraft.forEach((aircraft) => {
    if (replace.has((aircraft.aircraftId || "").toUpperCase())) aircraft.aircraftId = next;
  });
  item.confirmed = next;
}

function applyAirport(index, confirmed) {
  const airport = state.airports[index];
  if (!airport) return;
  const next = confirmed.trim().toUpperCase();
  const replace = new Set([airport.ocr, airport.confirmed].filter(Boolean));
  state.flights.forEach((flight) => {
    if (replace.has((flight.from || "").toUpperCase())) flight.from = next;
    if (replace.has((flight.to || "").toUpperCase())) flight.to = next;
    flight.route = (flight.route || "")
      .split(/\s+/)
      .filter(Boolean)
      .map((code) => (replace.has(code.toUpperCase()) ? next : code))
      .join(" ");
  });
  airport.confirmed = next;
}

function renderAircraftIds() {
  aircraftIdentBody.innerHTML = state.aircraftIds.map((item, index) => `
    <tr data-aircraft-row="${item.ocr}" class="${item.ocr === state.selectedAircraft ? "selected" : ""}">
      <td><button type="button" class="linkish" data-aircraft-select="${item.ocr}">${item.ocr}</button></td>
      <td><input data-aircraft-ident="${index}" value="${item.confirmed}"></td>
      <td>${item.count}</td>
      <td class="airport-places">${item.places.map((place) => `<button type="button" class="linkish" data-aircraft-place="${item.ocr}" data-flight="${place.flight}">${place.label}</button>`).join(" ")}</td>
    </tr>
  `).join("") || `<tr><td colspan="4">No aircraft IDs identified yet.</td></tr>`;
}

function renderAirports() {
  airportBody.innerHTML = state.airports.map((airport, index) => `
    <tr data-airport-row="${airport.ocr}" class="${airport.ocr === state.selectedAirport ? "selected" : ""}">
      <td><button type="button" class="linkish" data-airport-select="${airport.ocr}">${airport.ocr}</button></td>
      <td><input data-airport="${index}" value="${airport.confirmed}"></td>
      <td>${airport.count}</td>
      <td class="airport-places">${airport.places.map((place) => `<button type="button" class="linkish" data-airport-place="${airport.ocr}" data-flight="${place.flight}" data-key="${place.field}">${place.label}</button>`).join(" ")}</td>
    </tr>
  `).join("") || `<tr><td colspan="4">No airport codes identified yet.</td></tr>`;
}

function renderAircraft() {
  aircraftBody.innerHTML = state.aircraft.map((aircraft, index) => `
    <tr>
      ${["aircraftId", "typeCode", "make", "model", "gearType", "engineType", "categoryClass"].map((key) => `
        <td><input data-aircraft="${index}" data-key="${key}" value="${aircraft[key] || ""}"></td>
      `).join("")}
    </tr>
  `).join("");
}

function blankFlight() {
  return {
    pageRow: null, date: "", aircraftId: "", from: "", route: "", to: "", total: "", dual: "", landings: "",
    nightLandings: "", pic: "", night: "", solo: "", xc: "", actualInstrument: "", simulatedInstrument: "",
    remarks: "", flags: [], boxes: {},
  };
}

function cellSide(field) {
  if (field === "nightLandings") return "right";
  return RIGHT_FIELDS.includes(field) ? "right" : "left";
}

function layoutBoxForSelection() {
  if (!state.selectedCell) return null;
  const flight = state.flights[state.selectedCell.flight];
  if (!flight || flight.pageRow == null) return null;
  const side = cellSide(state.selectedCell.field);
  const row = state.layout?.[side]?.rows?.[flight.pageRow];
  if (!row) return null;
  const field = state.selectedCell.field === "route" ? "from" : state.selectedCell.field;
  return row[field] ? row[field].map((point) => [...point]) : null;
}

function setCellReadStatus(text) {
  const status = document.querySelector("#cellReadStatus");
  if (status) status.textContent = text || "";
}

function updateCellTools() {
  if (!state.selectedCell && !state.selectedColumn && state.selectedRow == null) {
    state.ocrPoints = null;
    setCellReadStatus("Select a flight cell, a column header, or Read this row before drawing a box on the photo.");
    syncCellBoxMode();
    return;
  }
  if (!state.ocrPoints && state.selectedCell) state.ocrPoints = savedCellBox(state.selectedCell.flight, state.selectedCell.field) || layoutBoxForSelection();
  syncCellBoxMode();
}

function renderFlights() {
  flightBody.innerHTML = state.flights.map((flight, index) => `
    <tr data-flight-row="${index}">
      <td class="row-tools">
        <button type="button" class="row-menu-btn" draggable="true" data-row-menu="${index}" data-drag-row="${index}" aria-label="Row options" aria-haspopup="true" title="Click for options, drag to reorder">☰</button>
        <div class="row-menu" hidden>
          <button type="button" data-read-row="${index}">Read this row</button>
          <button type="button" data-insert="${index}">Insert below</button>
          <button type="button" data-remove="${index}">Delete</button>
        </div>
      </td>
      <td class="date ${flight.flags?.includes("date") ? "flag" : ""}"><input data-flight="${index}" data-key="date" value="${flight.date}" placeholder="MM-DD" title="Month and day, for example 04-02"></td>
      <td class="${flight.flags?.includes("aircraftId") ? "flag" : ""}"><input data-flight="${index}" data-key="aircraftId" value="${flight.aircraftId}"></td>
      <td class="narrow"><input data-flight="${index}" data-key="from" value="${flight.from}"></td>
      <td><input data-flight="${index}" data-key="route" value="${flight.route || ""}"></td>
      <td class="narrow"><input data-flight="${index}" data-key="to" value="${flight.to}"></td>
      <td class="narrow ${flight.flags?.includes("total") ? "flag" : ""}"><input data-flight="${index}" data-key="total" value="${flight.total}" placeholder="0.0" title="Hours with one decimal, for example 0.6"></td>
      <td class="narrow ${flight.flags?.includes("dual") ? "flag" : ""}"><input data-flight="${index}" data-key="dual" value="${flight.dual}" placeholder="0.0" title="Hours with one decimal, for example 0.6"></td>
      <td class="narrow ${flight.flags?.includes("landings") ? "flag" : ""}"><input data-flight="${index}" data-key="landings" value="${flight.landings}"></td>
      <td class="narrow ${flight.flags?.includes("nightLandings") ? "flag" : ""}"><input data-flight="${index}" data-key="nightLandings" value="${flight.nightLandings || ""}"></td>
      <td class="narrow"><input data-flight="${index}" data-key="pic" value="${flight.pic}"></td>
      <td class="narrow"><input data-flight="${index}" data-key="night" value="${flight.night}"></td>
      <td class="narrow"><input data-flight="${index}" data-key="solo" value="${flight.solo}"></td>
      <td class="narrow"><input data-flight="${index}" data-key="xc" value="${flight.xc}"></td>
      <td class="narrow ${flight.flags?.includes("actualInstrument") ? "flag" : ""}"><input data-flight="${index}" data-key="actualInstrument" value="${flight.actualInstrument || ""}" placeholder="0.0" title="Hours with one decimal, for example 0.6"></td>
      <td class="narrow ${flight.flags?.includes("simulatedInstrument") ? "flag" : ""}"><input data-flight="${index}" data-key="simulatedInstrument" value="${flight.simulatedInstrument || ""}" placeholder="0.0" title="Hours with one decimal, for example 0.6"></td>
      <td class="remarks ${flight.flags?.includes("remarks") ? "flag" : ""}"><textarea data-flight="${index}" data-key="remarks" spellcheck="true" lang="en">${flight.remarks}</textarea></td>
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
  if (!templateReady()) {
    previewEl.textContent = "The ForeFlight template did not load. Export is blocked until templates/logbook_template_faa_1.csv is available.";
    return;
  }
  const csv = buildCsv();
  const lines = csv.trim().split("\n");
  const aircraftLines = lines.slice(5, 5 + Math.max(state.aircraft.length, 1));
  const flightHeaderAt = lines.findIndex((line) => line.startsWith("Flights Table"));
  const flightHeader = flightHeaderAt >= 0 ? lines.slice(flightHeaderAt, flightHeaderAt + 3) : [];
  previewEl.textContent = lines.slice(0, 5)
    .concat(aircraftLines, ["..."], flightHeader, ["..."], lines.slice(-Math.max(state.flights.length, 1)))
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
  rebuildAirports();
  rebuildAircraftIds();
  renderAirports();
  renderAircraftIds();
  renderAircraft();
  renderFlights();
  highlightAirportCells();
  renderPhotoMarks();
  renderTotals();
  renderRaw();
  renderPreview();
}

function downloadCsv() {
  if (!templateReady()) {
    state.status = "The ForeFlight template did not load. Export is blocked.";
    statusEl.textContent = state.status;
    return;
  }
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
    flight[target.dataset.key] = target.value;
    flight.flags = (flight.flags || []).filter((flag) => flag !== target.dataset.key);
    if (["from", "to", "route"].includes(target.dataset.key)) {
      rebuildAirports();
      renderAirports();
    }
    if (target.dataset.key === "aircraftId") {
      rebuildAircraftIds();
      renderAircraftIds();
    }
    highlightAirportCells();
    renderTotals();
    renderPreview();
  }
});

document.body.addEventListener("change", (event) => {
  const target = event.target;
  if (target.dataset.flight && target.dataset.key === "date") {
    const normalized = normalizeDateInput(target.value);
    if (normalized) {
      target.value = normalized;
      state.flights[Number(target.dataset.flight)].date = normalized;
      renderPreview();
    } else if (target.value.trim()) {
      setCellReadStatus("Dates use MM-DD, for example 04-02.");
    }
  }
  if (target.dataset.flight && HOUR_FIELDS.includes(target.dataset.key)) {
    const normalized = normalizeHoursInput(target.value);
    if (normalized) {
      target.value = normalized;
      state.flights[Number(target.dataset.flight)][target.dataset.key] = normalized;
      renderTotals();
      renderPreview();
    } else if (target.value.trim()) {
      setCellReadStatus("Hour columns use one decimal, for example 0.6.");
    }
  }
  if (target.dataset.airport) {
    const airport = state.airports[Number(target.dataset.airport)];
    applyAirport(Number(target.dataset.airport), target.value);
    target.value = target.value.trim().toUpperCase();
    if (airport) {
      clearHighlights();
      state.selectedAirport = airport.ocr;
    }
    renderFlights();
    highlightAirportCells();
    renderPreview();
  }
  if (target.dataset.aircraftIdent) {
    const item = state.aircraftIds[Number(target.dataset.aircraftIdent)];
    applyAircraftId(Number(target.dataset.aircraftIdent), target.value);
    target.value = target.value.trim().toUpperCase();
    const next = target.value.trim().toUpperCase();
    rebuildAircraftIds();
    clearHighlights();
    state.selectedAircraft = next;
    renderAircraftIds();
    renderAircraft();
    renderFlights();
    highlightAirportCells();
    renderPreview();
  }
  if (target.dataset.aircraft && target.dataset.key === "aircraftId") {
    const aircraft = state.aircraft[Number(target.dataset.aircraft)];
    const previous = (target.dataset.previousId || aircraft.aircraftId || "").toUpperCase();
    const next = target.value.trim().toUpperCase();
    aircraft.aircraftId = next;
    target.value = next;
    state.flights.forEach((flight) => {
      if ((flight.aircraftId || "").toUpperCase() === previous) flight.aircraftId = next;
    });
    rebuildAircraftIds();
    clearHighlights();
    state.selectedAircraft = next;
    renderAircraftIds();
    renderFlights();
    highlightAirportCells();
    renderPreview();
  }
});

function closeRowMenus() {
  document.querySelectorAll("#flightTable .row-menu").forEach((menu) => {
    menu.hidden = true;
  });
}

let rowMenuOpenedAt = 0;

function openRowMenu(button) {
  const menu = button.closest(".row-tools").querySelector(".row-menu");
  const alreadyOpen = !menu.hidden;
  closeRowMenus();
  if (alreadyOpen) return;
  const rect = button.getBoundingClientRect();
  menu.hidden = false;
  menu.style.left = `${Math.min(rect.right + 4, window.innerWidth - 168)}px`;
  menu.style.top = `${rect.top}px`;
  rowMenuOpenedAt = Date.now();
}

document.body.addEventListener("click", (event) => {
  const menuButton = event.target.closest("[data-row-menu]");
  if (menuButton) {
    if (Date.now() - rowMenuDragEndedAt < 300) return;
    openRowMenu(menuButton);
    return;
  }
  if (!event.target.closest(".row-menu")) closeRowMenus();
  if (event.target.dataset.airportPlace) {
    selectAirport(event.target.dataset.airportPlace, {
      flight: Number(event.target.dataset.flight),
      field: event.target.dataset.key,
    });
  } else if (event.target.dataset.aircraftPlace) {
    selectAircraft(event.target.dataset.aircraftPlace, { flight: Number(event.target.dataset.flight) });
  } else {
    const airportSelect = event.target.closest("[data-airport-select], [data-airport-row]");
    if (airportSelect && !event.target.closest("input")) {
      const ocr = airportSelect.dataset.airportSelect || airportSelect.dataset.airportRow;
      selectAirport(ocr, Boolean(event.target.dataset.airportSelect));
    }
    const aircraftSelect = event.target.closest("[data-aircraft-select], [data-aircraft-row]");
    if (aircraftSelect && !event.target.closest("input")) {
      const ocr = aircraftSelect.dataset.aircraftSelect || aircraftSelect.dataset.aircraftRow;
      selectAircraft(ocr, Boolean(event.target.dataset.aircraftSelect));
    }
  }
  if (event.target.dataset.flight) {
    selectFlightCell(Number(event.target.dataset.flight), event.target.dataset.key);
  }
  const columnHeader = event.target.closest("#flightTable th[data-column]");
  if (columnHeader) selectColumn(columnHeader.dataset.column);
  if (event.target.dataset.readRow !== undefined) {
    closeRowMenus();
    selectRow(Number(event.target.dataset.readRow));
  }
  if (event.target.dataset.insert !== undefined) {
    state.flights.splice(Number(event.target.dataset.insert) + 1, 0, blankFlight());
    closeRowMenus();
    render();
  }
  const remove = event.target.dataset.remove;
  if (remove !== undefined) {
    state.flights.splice(Number(remove), 1);
    closeRowMenus();
    render();
  }
  if (
    (state.selectedCell || state.selectedColumn || state.selectedRow != null)
    && !event.target.closest("#flightTable [data-flight]")
    && !event.target.closest("#flightTable th[data-column]")
    && !event.target.closest(".photo-dock")
    && !event.target.closest(".row-tools")
  ) {
    clearHighlights();
    highlightAirportCells();
  }
});

let dragFlightIndex = null;
let dropInsertIndex = null;
let rowMenuDragEndedAt = 0;

function clearDropPreview() {
  dropInsertIndex = null;
  document.querySelectorAll("#flightTable tr.drop-before, #flightTable tr.drop-after").forEach((row) => {
    row.classList.remove("drop-before", "drop-after");
  });
}

function dropIndexFromEvent(event) {
  const row = event.target.closest("[data-flight-row]");
  if (!row) return null;
  const rect = row.getBoundingClientRect();
  const after = event.clientY > rect.top + rect.height / 2;
  return Number(row.dataset.flightRow) + (after ? 1 : 0);
}

function showDropPreview(insertIndex) {
  clearDropPreview();
  dropInsertIndex = insertIndex;
  const rows = [...flightBody.querySelectorAll("[data-flight-row]")];
  if (!rows.length) return;
  if (insertIndex >= rows.length) rows[rows.length - 1].classList.add("drop-after");
  else rows[insertIndex].classList.add("drop-before");
}

flightBody.addEventListener("dragstart", (event) => {
  const handle = event.target.closest("[data-drag-row]");
  if (!handle) return;
  closeRowMenus();
  dragFlightIndex = Number(handle.dataset.dragRow);
  handle.closest("tr").classList.add("dragging-row");
  event.dataTransfer.effectAllowed = "move";
  event.dataTransfer.setData("text/plain", String(dragFlightIndex));
});
flightBody.addEventListener("dragover", (event) => {
  if (dragFlightIndex === null) return;
  event.preventDefault();
  const insertIndex = dropIndexFromEvent(event);
  if (insertIndex === null) return;
  showDropPreview(insertIndex);
});
flightBody.addEventListener("drop", (event) => {
  if (dragFlightIndex === null) return;
  event.preventDefault();
  const insertIndex = dropInsertIndex ?? dropIndexFromEvent(event);
  clearDropPreview();
  if (insertIndex === null || insertIndex === dragFlightIndex || insertIndex === dragFlightIndex + 1) {
    dragFlightIndex = null;
    return;
  }
  const [moved] = state.flights.splice(dragFlightIndex, 1);
  const targetIndex = insertIndex > dragFlightIndex ? insertIndex - 1 : insertIndex;
  state.flights.splice(targetIndex, 0, moved);
  dragFlightIndex = null;
  state.selectedCell = null;
  render();
});
flightBody.addEventListener("dragend", () => {
  dragFlightIndex = null;
  clearDropPreview();
  document.querySelectorAll("tr.dragging-row").forEach((row) => row.classList.remove("dragging-row"));
  rowMenuDragEndedAt = Date.now();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeRowMenus();
});
document.querySelector("#flightTable").closest(".table-wrap").addEventListener("scroll", () => {
  if (Date.now() - rowMenuOpenedAt < 250) return;
  closeRowMenus();
});
window.addEventListener("resize", closeRowMenus);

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
  state.flights.push(blankFlight());
  render();
});

let boxDrag = null;

function photoPoint(event, image) {
  const rect = image.getBoundingClientRect();
  return [
    Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)),
    Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height)),
  ];
}

function rectPoints(a, b) {
  const x0 = Math.min(a[0], b[0]);
  const y0 = Math.min(a[1], b[1]);
  const x1 = Math.max(a[0], b[0]);
  const y1 = Math.max(a[1], b[1]);
  return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
}

function fieldBox(flightIndex, field) {
  const flight = state.flights[flightIndex];
  if (!flight || flight.pageRow == null) return null;
  const side = cellSide(field);
  const row = state.layout?.[side]?.rows?.[flight.pageRow];
  const poly = row?.[layoutFieldName(field)];
  if (!poly) return null;
  const xs = poly.map((point) => point[0]);
  const ys = poly.map((point) => point[1]);
  return { x0: Math.min(...xs), x1: Math.max(...xs), y0: Math.min(...ys), y1: Math.max(...ys) };
}

function boxBounds(points) {
  const xs = points.map((point) => point[0]);
  const ys = points.map((point) => point[1]);
  return { x0: Math.min(...xs), x1: Math.max(...xs), y0: Math.min(...ys), y1: Math.max(...ys) };
}

function overlaps(a0, a1, b0, b1) {
  return Math.min(a1, b1) - Math.max(a0, b0) > 0;
}

function cleanedFieldText(field, text) {
  if (field === "date") return normalizeDateInput(text) || text;
  if (HOUR_FIELDS.includes(field)) return normalizeHoursInput(text.replace("|", " ")) || text;
  if (field === "from" || field === "to" || field === "route") return text.replace(/[^A-Za-z0-9 ]/g, "").toUpperCase();
  if (field === "aircraftId") {
    const digits = text.replace(/\D/g, "");
    return digits ? `N${digits.slice(-5)}` : text;
  }
  if (field === "landings" || field === "nightLandings") return text.replace(/\D/g, "") || text;
  return text;
}

function applyFieldValue(flightIndex, field, text) {
  if (!text) return;
  const flight = state.flights[flightIndex];
  flight[field] = cleanedFieldText(field, text);
  flight.flags = (flight.flags || []).filter((flag) => flag !== field);
}

function applyColumnLines(field, lines) {
  const bounds = boxBounds(state.ocrPoints);
  let filled = 0;
  state.flights.forEach((flight, index) => {
    const band = fieldBox(index, field);
    if (!band || !overlaps(band.y0, band.y1, bounds.y0, bounds.y1)) return;
    const hits = lines.filter((line) => line.y >= band.y0 - 0.01 && line.y <= band.y1 + 0.01);
    if (!hits.length) return;
    applyFieldValue(index, field, hits.map((line) => line.text).join(" "));
    filled += 1;
  });
  return filled;
}

function applyRowLines(flightIndex, side, lines) {
  const fields = side === "right" ? RIGHT_FIELDS : LEFT_FIELDS;
  const bounds = boxBounds(state.ocrPoints);
  let filled = 0;
  fields.forEach((field) => {
    const band = fieldBox(flightIndex, field);
    if (!band || !overlaps(band.x0, band.x1, bounds.x0, bounds.x1) || !overlaps(band.y0, band.y1, bounds.y0, bounds.y1)) return;
    const hits = lines.filter((line) => line.x >= band.x0 - 0.01 && line.x <= band.x1 + 0.01 && line.y >= band.y0 - 0.015 && line.y <= band.y1 + 0.015);
    if (!hits.length) return;
    applyFieldValue(flightIndex, field, hits.map((line) => line.text).join(" "));
    filled += 1;
  });
  return filled;
}

function clipBoxToBounds(cell, bounds) {
  const x0 = Math.max(cell.x0, bounds.x0);
  const y0 = Math.max(cell.y0, bounds.y0);
  const x1 = Math.min(cell.x1, bounds.x1);
  const y1 = Math.min(cell.y1, bounds.y1);
  if (x1 - x0 < 0.004 || y1 - y0 < 0.004) return null;
  return rectPoints([x0, y0], [x1, y1]);
}

async function readOneCell(flightIndex, field, points) {
  const response = await fetch("/api/ocr-region", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      side: cellSide(field),
      field,
      points,
    }),
  });
  const result = await response.json();
  if (!response.ok || result.error || !result.text) return false;
  applyFieldValue(flightIndex, field, result.text);
  return true;
}

async function readSelectedRegion() {
  if (state.selectedCell) {
    await readSelectedCell();
    rememberCurrentBox();
    return;
  }
  if (!state.ocrPoints || (!state.selectedColumn && state.selectedRow == null)) return;
  rememberCurrentBox();
  const bounds = boxBounds(state.ocrPoints);
  const jobs = [];
  if (state.selectedColumn) {
    state.flights.forEach((flight, index) => {
      const cell = fieldBox(index, state.selectedColumn);
      const points = cell && clipBoxToBounds(cell, bounds);
      if (points) jobs.push({ index, field: state.selectedColumn, points });
    });
  } else {
    const side = activeOcrSide();
    const fields = side === "right" ? RIGHT_FIELDS : LEFT_FIELDS;
    fields.forEach((field) => {
      const cell = fieldBox(state.selectedRow, field);
      const points = cell && clipBoxToBounds(cell, bounds);
      if (points) jobs.push({ index: state.selectedRow, field, points });
    });
  }
  let filled = 0;
  for (let index = 0; index < jobs.length; index += 1) {
    const job = jobs[index];
    setCellReadStatus(`Reading ${job.field} ${index + 1} of ${jobs.length}...`);
    if (await readOneCell(job.index, job.field, job.points)) filled += 1;
  }
  render();
  setCellReadStatus(filled ? `Read ${filled} cell${filled === 1 ? "" : "s"} from that box.` : "No text found in that box.");
}

async function readSelectedCell() {
  if (!state.selectedCell || !state.ocrPoints) return;
  setCellReadStatus("Reading the selected cell...");
  const response = await fetch("/api/ocr-region", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      side: cellSide(state.selectedCell.field),
      field: state.selectedCell.field,
      points: state.ocrPoints,
    }),
  });
  const result = await response.json();
  if (!response.ok || result.error) {
    setCellReadStatus(result.error || "Cell OCR failed.");
    return;
  }
  if (HOUR_FIELDS.includes(state.selectedCell.field) && !/^\d{1,2}\.\d$/.test(result.text || "")) {
    const flight = state.flights[state.selectedCell.flight];
    flight.flags = [...new Set([...(flight.flags || []), state.selectedCell.field])];
    const cell = document.querySelector(`#flightTable [data-flight="${state.selectedCell.flight}"][data-key="${state.selectedCell.field}"]`);
    if (cell) cell.closest("td").classList.add("flag");
    const raw = result.raw || result.text || "nothing";
    setCellReadStatus(`OCR read "${raw}". Hour columns use one decimal, for example 0.6.`);
    return;
  }
  if (state.selectedCell.field === "date" && !/^\d{2}-\d{2}$/.test(result.text || "")) {
    const flight = state.flights[state.selectedCell.flight];
    flight.flags = [...new Set([...(flight.flags || []), "date"])];
    const cell = document.querySelector(`#flightTable [data-flight="${state.selectedCell.flight}"][data-key="date"]`);
    if (cell) cell.closest("td").classList.add("flag");
    const raw = result.raw || result.text || "nothing";
    setCellReadStatus(`OCR read "${raw}". Dates use MM-DD, for example 04-02.`);
    return;
  }
  if (result.text) {
    const flight = state.flights[state.selectedCell.flight];
    flight[state.selectedCell.field] = result.text;
    flight.flags = (flight.flags || []).filter((flag) => flag !== state.selectedCell.field);
    const input = document.querySelector(`#flightTable [data-flight="${state.selectedCell.flight}"][data-key="${state.selectedCell.field}"]`);
    if (input) input.value = result.text;
    renderPreview();
    renderTotals();
  }
  if (state.selectedCell.field === "date" && result.text) {
    setCellReadStatus(`Cell read: ${result.text}. Date format is MM-DD.`);
    return;
  }
  if (HOUR_FIELDS.includes(state.selectedCell.field) && result.text) {
    setCellReadStatus(`Cell read: ${result.text}. Hours use one decimal, for example 0.6.`);
    return;
  }
  setCellReadStatus(result.text ? `Cell read: ${result.text}` : "No text found in that box.");
}

function enableCellBox(figure, image) {
  const side = image === photoLeft ? "left" : "right";
  figure.addEventListener("pointerdown", (event) => {
    if (!canEditCellBox(side) || event.target.closest("label, button, input, figcaption")) return;
    event.preventDefault();
    event.stopPropagation();
    const point = photoPoint(event, image);
    const vertex = event.target.dataset?.vertex;
    boxDrag = vertex != null
      ? { mode: "vertex", index: Number(vertex) }
      : { mode: "draw", start: point };
    if (boxDrag.mode === "draw") state.ocrPoints = rectPoints(point, point);
    figure.setPointerCapture(event.pointerId);
    renderPhotoMarks();
  });
  figure.addEventListener("pointermove", (event) => {
    if (!boxDrag || !state.ocrPoints || !canEditCellBox(side)) return;
    const point = photoPoint(event, image);
    if (boxDrag.mode === "vertex") state.ocrPoints[boxDrag.index] = point;
    else state.ocrPoints = rectPoints(boxDrag.start, point);
    renderPhotoMarks();
  });
  figure.addEventListener("pointerup", () => {
    if (!boxDrag) return;
    const shouldRead = canEditCellBox(side);
    boxDrag = null;
    if (shouldRead) {
      rememberCurrentBox();
      readSelectedRegion();
    }
  });
}

enableCellBox(photoLeft.closest("figure"), photoLeft);
enableCellBox(photoRight.closest("figure"), photoRight);

document.querySelector("#exportBtn").addEventListener("click", downloadCsv);
document.querySelector("#exportPreviewBtn").addEventListener("click", downloadCsv);

Promise.all([
  fetch("/api/template").then((response) => {
    if (!response.ok) throw new Error("template");
    return response.text();
  }),
  fetch("/api/pages").then((response) => response.json()),
  fetch("/api/draft").then((response) => response.json()),
]).then(([template, pages, draft]) => {
  state.templateText = template;
  if (!templateReady()) {
    state.templateText = "";
    previewEl.textContent = "The ForeFlight template did not load. Export is blocked until templates/logbook_template_faa_1.csv is available.";
  }
  showPages(pages);
  applyDraft(draft);
  render();
}).catch(() => {
  previewEl.textContent = "Could not load the ForeFlight template or OCR draft.";
});

function showPages(pages) {
  const left = pages.left || "";
  const right = pages.right || "";
  if (left) photoLeft.src = `${left}?t=${Date.now()}`;
  else photoLeft.removeAttribute("src");
  if (right) photoRight.src = `${right}?t=${Date.now()}`;
  else photoRight.removeAttribute("src");
  photoLeft.closest("figure").classList.toggle("empty", !left);
  photoRight.closest("figure").classList.toggle("empty", !right);
  photoLeft.onload = () => {
    applyPhotoZoom(Number(document.querySelector("#photoZoom").value) / 100);
  };
  photoRight.onload = () => renderPhotoMarks();
}

function showSide(side) {
  photoLeft.closest("figure").hidden = side !== "left";
  photoRight.closest("figure").hidden = side !== "right";
  document.querySelector("#showLeftBtn").classList.toggle("secondary", side !== "left");
  document.querySelector("#showRightBtn").classList.toggle("secondary", side !== "right");
}

async function uploadPage(side, file) {
  state.status = `Uploading ${side} page...`;
  statusEl.textContent = state.status;
  const response = await fetch(`/api/upload?side=${side}`, {
    method: "POST",
    headers: { "Content-Type": file.type || "application/octet-stream" },
    body: file,
  });
  const result = await response.json();
  if (!response.ok || result.error) {
    state.status = result.error || "Upload failed.";
    statusEl.textContent = state.status;
    return;
  }
  showSide(side);
  const image = side === "left" ? photoLeft : photoRight;
  image.src = `${result.path}?t=${Date.now()}`;
  image.closest("figure").classList.remove("empty");
  const pages = await fetch("/api/pages").then((item) => item.json());
  showPages(pages);
  showSide(side);
  const waiting = !pages.left || !pages.right;
  state.status = waiting
    ? `${side === "left" ? "Left" : "Right"} page uploaded. Upload the other page before Run OCR.`
    : `${side === "left" ? "Left" : "Right"} page uploaded. Both pages are ready for OCR.`;
  statusEl.textContent = state.status;
}

document.querySelector("#showLeftBtn").addEventListener("click", () => showSide("left"));
document.querySelector("#showRightBtn").addEventListener("click", () => showSide("right"));
function applyPhotoZoom(scale) {
  const zoom = Math.max(1, Math.min(2.5, scale));
  const dock = document.querySelector(".photo-dock");
  const width = `${Math.round((dock.clientWidth - 8) * zoom)}px`;
  document.querySelectorAll(".photo-frame").forEach((frame) => {
    frame.style.width = width;
  });
  document.querySelector("#photoZoom").value = String(Math.round(zoom * 100));
  renderPhotoMarks();
}

document.querySelector("#photoZoom").addEventListener("input", (event) => {
  applyPhotoZoom(Number(event.target.value) / 100);
});
document.querySelector(".photo-dock").addEventListener("wheel", (event) => {
  if (!event.ctrlKey && !event.metaKey) return;
  event.preventDefault();
  const current = Number(document.querySelector("#photoZoom").value) / 100;
  applyPhotoZoom(current + (event.deltaY < 0 ? 0.1 : -0.1));
}, { passive: false });
document.querySelector("#uploadLeft").addEventListener("change", (event) => {
  const file = event.target.files?.[0];
  if (!file) return;
  showSide("left");
  photoLeft.src = URL.createObjectURL(file);
  photoLeft.closest("figure").classList.remove("empty");
  uploadPage("left", file);
});
document.querySelector("#uploadRight").addEventListener("change", (event) => {
  const file = event.target.files?.[0];
  if (!file) return;
  showSide("right");
  photoRight.src = URL.createObjectURL(file);
  photoRight.closest("figure").classList.remove("empty");
  uploadPage("right", file);
});

function enablePhotoPan(figure) {
  let dragging = false;
  let startX = 0;
  let startY = 0;
  let scrollLeft = 0;
  let scrollTop = 0;
  figure.addEventListener("dragstart", (event) => {
    event.preventDefault();
  });
  figure.addEventListener("pointerdown", (event) => {
    if (activeOcrSide()) return;
    if (event.target.closest("label, button, input, figcaption")) return;
    if (!figure.querySelector("img")?.getAttribute("src")) return;
    event.preventDefault();
    dragging = true;
    figure.classList.add("dragging");
    startX = event.clientX;
    startY = event.clientY;
    scrollLeft = figure.scrollLeft;
    scrollTop = figure.scrollTop;
    figure.setPointerCapture(event.pointerId);
  });
  figure.addEventListener("pointermove", (event) => {
    if (!dragging) return;
    event.preventDefault();
    figure.scrollLeft = scrollLeft - (event.clientX - startX);
    figure.scrollTop = scrollTop - (event.clientY - startY);
  });
  const stopDrag = () => {
    dragging = false;
    figure.classList.remove("dragging");
  };
  figure.addEventListener("pointerup", stopDrag);
  figure.addEventListener("pointercancel", stopDrag);
}

enablePhotoPan(photoLeft.closest("figure"));
enablePhotoPan(photoRight.closest("figure"));
document.body.addEventListener("focusin", (event) => {
  if (event.target.dataset?.airport) {
    const airport = state.airports[Number(event.target.dataset.airport)];
    if (airport) selectAirport(airport.ocr, false);
  }
  if (event.target.dataset?.aircraftIdent) {
    const item = state.aircraftIds[Number(event.target.dataset.aircraftIdent)];
    if (item) selectAircraft(item.ocr, false);
  }
  if (event.target.dataset?.aircraft && event.target.dataset.key === "aircraftId") {
    event.target.dataset.previousId = event.target.value;
    selectAircraft(event.target.value.trim().toUpperCase(), false);
  }
  if (event.target.dataset?.flight) {
    selectFlightCell(Number(event.target.dataset.flight), event.target.dataset.key);
  }
});

render();
