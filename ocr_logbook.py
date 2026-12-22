"""Local OCR for a two-photo logbook spread. No cloud API.

RapidOCR runs inside this module. The review page calls run_ocr() through
GET /api/ocr. Recognition uses the English PP-OCRv5 model when it is present.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import cv2
from rapidocr_onnxruntime import RapidOCR

ROOT = Path(__file__).resolve().parent
PAGES_DIR = ROOT / "pages"
OUTPUT_DIR = ROOT / "output"
DRAFT_PATH = OUTPUT_DIR / "ocr-draft.json"
REC_MODELS = [
    Path("/opt/ocr-models/en_PP-OCRv5_rec_mobile.onnx"),
    ROOT / "models" / "en_PP-OCRv5_rec_mobile.onnx",
]

DATE_RE = re.compile(r"^(\d{1,2})[/-](\d{1,2})$")
MODEL_IDENT_RE = re.compile(r"^([A-Z]{1,3}\d{2,4}[A-Z]?)([A-Z0-9]{4,6})?$")

_ENGINE = None


def rec_model_path() -> Path | None:
    for path in REC_MODELS:
        if path.exists():
            return path
    return None


def engine() -> RapidOCR:
    global _ENGINE
    if _ENGINE is None:
        model = rec_model_path()
        _ENGINE = RapidOCR(rec_model_path=str(model)) if model else RapidOCR()
    return _ENGINE


def list_page_images() -> list[Path]:
    images = [
        path
        for path in sorted(PAGES_DIR.iterdir())
        if path.suffix.lower() in {".jpg", ".jpeg", ".png"}
    ]
    if len(images) < 2:
        raise FileNotFoundError("Need a left-page photo and a right-page photo in pages/.")
    return images[:2]


def ocr_image(image) -> list[dict]:
    result, _ = engine()(image)
    boxes = []
    for item in result or []:
        points, text, score = item
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        boxes.append(
            {
                "text": str(text).strip(),
                "score": float(score),
                "x": float(sum(xs) / len(xs)),
                "y": float(sum(ys) / len(ys)),
            }
        )
    return [box for box in boxes if box["text"]]


def read_image(path: Path):
    image = cv2.imread(str(path))
    if image is None:
        raise FileNotFoundError(path)
    return image


def ocr_region(image, x0: int, x1: int, y0: int, y1: int, scale: float = 2.5) -> list[dict]:
    height, width = image.shape[:2]
    x0, x1 = max(0, x0), min(width, x1)
    y0, y1 = max(0, y0), min(height, y1)
    crop = image[y0:y1, x0:x1]
    if crop.size == 0:
        return []
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    big = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    boxes = ocr_image(cv2.cvtColor(big, cv2.COLOR_GRAY2BGR))
    for box in boxes:
        box["x"] = box["x"] / scale + x0
        box["y"] = box["y"] / scale + y0
    return boxes


def merge_boxes(*groups: list[dict]) -> list[dict]:
    merged = []
    for group in groups:
        for box in group:
            duplicate = False
            for existing in merged:
                if abs(existing["x"] - box["x"]) < 18 and abs(existing["y"] - box["y"]) < 16:
                    if box["score"] > existing["score"]:
                        existing.update(box)
                    duplicate = True
                    break
            if not duplicate:
                merged.append(dict(box))
    return merged


def cluster_rows(boxes: list[dict], gap: float = 42) -> list[list[dict]]:
    if not boxes:
        return []
    ordered = sorted(boxes, key=lambda box: box["y"])
    rows = [[ordered[0]]]
    for box in ordered[1:]:
        if abs(box["y"] - rows[-1][-1]["y"]) <= gap:
            rows[-1].append(box)
        else:
            rows.append([box])
    return [sorted(row, key=lambda box: box["x"]) for row in rows]


def row_text(row: list[dict]) -> str:
    return " ".join(box["text"] for box in row if box["text"])


def header_x(boxes: list[dict], labels: tuple[str, ...], default: float) -> float:
    for box in boxes:
        text = re.sub(r"[^A-Z]", "", box["text"].upper())
        if any((text == label) if len(label) <= 3 else (label in text) for label in labels):
            return box["x"]
    return default


def clean_code(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def nearby(boxes: list[dict], y: float, limit: float = 42) -> list[dict]:
    return [box for box in boxes if abs(box["y"] - y) <= limit]


def parse_date(text: str) -> str:
    compact = re.sub(r"\s+", "", text)
    match = DATE_RE.fullmatch(compact)
    if not match:
        digits = re.sub(r"\D", "", compact)
        if re.fullmatch(r"\d{3,4}", digits) and ("/" in compact or "-" in compact or len(digits) == 4):
            match_text = f"{int(digits[:-2])}/{digits[-2:]}"
            match = DATE_RE.fullmatch(match_text)
        if not match:
            return ""
    month, day = int(match.group(1)), int(match.group(2))
    if month < 1 or month > 12 or day < 1 or day > 31:
        return ""
    return f"{month:02d}-{day:02d}"


def best_date(hits: list[dict]) -> tuple[str, str]:
    ordered = sorted(hits, key=lambda box: box["x"])
    candidates = []
    for box in sorted(hits, key=lambda box: -box["score"]):
        parsed = parse_date(box["text"])
        if parsed:
            candidates.append((parsed, box["score"], len(re.sub(r"\D", "", box["text"]))))
    if not candidates:
        month_boxes = [box for box in ordered if re.fullmatch(r"\d{1,2}", re.sub(r"\D", "", box["text"])) and len(re.sub(r"\D", "", box["text"])) <= 2]
        if len(month_boxes) >= 2:
            parsed = parse_date(f"{digit_text(month_boxes[0]['text'])}/{digit_text(month_boxes[-1]['text'])}")
            if parsed:
                candidates.append((parsed, 0.5, 3))
    if candidates:
        chosen = max(candidates, key=lambda item: (item[2], item[1]))[0]
        return chosen, chosen
    raw = " ".join(box["text"] for box in ordered)
    return "", raw


def split_model_ident(text: str) -> tuple[str, str]:
    compact = clean_code(text)
    match = MODEL_IDENT_RE.fullmatch(compact)
    if match and match.group(2):
        return match.group(1) or "", match.group(2) or ""
    tail = re.search(r"(\d{4,5})", compact)
    if tail:
        model = compact[: tail.start()]
        half = len(model) // 2
        if half and model[:half] == model[half:]:
            model = model[:half]
        return model, tail.group(1)
    return compact, ""


def digit_text(text: str) -> str:
    return re.sub(r"\D", "", text)


def hour_token(text: str) -> str:
    digits = digit_text(text)
    if re.fullmatch(r"\d{1,2}", digits) and not re.search(r"[A-Za-z]{2,}", text):
        return digits
    return ""


def hours_from_pair(whole: str, tenths: str) -> str:
    whole_digits = digit_text(whole)
    tenth_digits = digit_text(tenths)
    if whole_digits and len(tenth_digits) == 1:
        return f"{int(whole_digits)}.{tenth_digits}"
    if whole_digits and len(tenth_digits) > 1:
        return f"{int(whole_digits)}.{tenth_digits}"
    if whole_digits and len(whole_digits) == 2 and not tenth_digits:
        return f"{whole_digits[0]}.{whole_digits[1]}"
    if whole_digits:
        return whole_digits
    if tenth_digits:
        return f".{tenth_digits[0]}"
    return ""


def hours_near(boxes: list[dict], y: float, whole_x: float, tenth_x: float) -> str:
    hits = [box for box in nearby(boxes, y, 40) if hour_token(box["text"])]
    whole = [box for box in hits if abs(box["x"] - whole_x) <= 55]
    tenths = [box for box in hits if abs(box["x"] - tenth_x) <= 55]
    whole_text = min(whole, key=lambda box: abs(box["y"] - y))["text"] if whole else ""
    tenth_text = min(tenths, key=lambda box: abs(box["y"] - y))["text"] if tenths else ""
    return hours_from_pair(whole_text, tenth_text)


def hours_for_row(boxes: list[dict], flights: list[dict], index: int, whole_x: float, tenth_x: float) -> str:
    y = flights[index]["y"]
    hits = []
    for box in boxes:
        if not hour_token(box["text"]):
            continue
        nearest = min(range(len(flights)), key=lambda i: abs(flights[i]["y"] - box["y"]))
        if nearest == index and abs(flights[nearest]["y"] - box["y"]) <= 65:
            hits.append(box)
    whole = [box for box in hits if abs(box["x"] - whole_x) <= 55]
    tenths = [box for box in hits if abs(box["x"] - tenth_x) <= 55]
    whole_text = min(whole, key=lambda box: abs(box["y"] - y))["text"] if whole else ""
    tenth_text = min(tenths, key=lambda box: abs(box["y"] - y))["text"] if tenths else ""
    return hours_from_pair(whole_text, tenth_text)


def choose_hours(*values: str) -> str:
    complete = [value for value in values if re.fullmatch(r"\d{1,2}\.\d", value or "")]
    if complete:
        counts = {}
        for value in complete:
            counts[value] = counts.get(value, 0) + 1
        return max(complete, key=lambda value: counts[value])
    partial = [value for value in values if value]
    return partial[0] if partial else ""


def landing_value(text: str) -> str:
    digits = digit_text(text)
    if re.fullmatch(r"\d{1,2}", digits):
        return digits
    return ""


def best_landing(*texts: str) -> str:
    values = [landing_value(text) for text in texts if landing_value(text)]
    if not values:
        return ""
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return max(values, key=lambda value: (counts[value], len(value)))


def airport_code(text: str) -> str:
    return re.sub(r"[^A-Z]", "", text.upper())[:4]


def parse_left(image, page_boxes: list[dict]) -> tuple[list[dict], dict, str, list[str]]:
    height, width = image.shape[:2]
    date_x = header_x(page_boxes, ("DATE",), width * 0.15)
    model_x = header_x(page_boxes, ("MODEL", "MAKE"), width * 0.20)
    ident_x = header_x(page_boxes, ("IDENT",), width * 0.26)
    from_x = header_x(page_boxes, ("FROM",), width * 0.32)
    to_x = header_x(page_boxes, ("TO",), width * 0.38)
    duration_x = header_x(page_boxes, ("DURATION",), width * 0.44)
    sel_x = header_x(page_boxes, ("SEL",), width * 0.51)
    landing_x = header_x(page_boxes, ("LANDINGS",), width * 0.92)

    y0, y1 = int(height * 0.20), int(height * 0.84)
    boxes = merge_boxes(
        page_boxes,
        ocr_region(image, int(date_x - 80), int(date_x + 100), y0, y1),
        ocr_region(image, int(model_x - 100), int(ident_x + 150), y0, y1),
        ocr_region(image, int(from_x - 90), int(to_x + 100), y0, y1),
        ocr_region(image, int(duration_x - 90), int(sel_x + 180), y0, y1),
        ocr_region(image, int(landing_x - 90), int(landing_x + 90), y0, y1),
    )

    year = ""
    for box in boxes:
        if re.fullmatch(r"20\d{2}", box["text"]):
            year = box["text"]
            break

    anchors = [
        box
        for box in boxes
        if height * 0.24 < box["y"] < height * 0.76
        and (abs(box["x"] - date_x) < 120 or abs(box["x"] - ident_x) < 160 or abs(box["x"] - model_x) < 140)
    ]
    flights = []
    for group in cluster_rows(anchors, gap=36):
        center = sum(box["y"] for box in group) / len(group)
        flights.append({"y": center, "flags": []})

    raw = []
    totals = {"hours": "", "dual": "", "landings": ""}
    for index, flight in enumerate(flights):
        hits = nearby(boxes, flight["y"], 42)
        date_hits = [box for box in hits if abs(box["x"] - date_x) < 110]
        ident_hits = [box for box in hits if model_x - 120 < box["x"] < ident_x + 160]
        from_hits = [box for box in hits if abs(box["x"] - from_x) < 110]
        to_hits = [box for box in hits if abs(box["x"] - to_x) < 110]
        landing_hits = [box for box in hits if abs(box["x"] - landing_x) < 90]

        date, raw_date = best_date(date_hits)
        model, ident = split_model_ident(row_text(sorted(ident_hits, key=lambda box: box["x"])))
        from_code = airport_code(row_text(from_hits))
        to_code = airport_code(row_text(to_hits))
        duration = hours_for_row(boxes, flights, index, duration_x - 30, duration_x + 90)
        sel = hours_for_row(boxes, flights, index, sel_x - 20, sel_x + 110)
        total = choose_hours(duration, sel)
        landings = best_landing(*(box["text"] for box in landing_hits))

        flags = []
        if not date:
            flags.append("date")
        if not ident:
            flags.append("aircraftId")
        if len(from_code) < 3:
            flags.append("from")
        if len(to_code) < 3:
            flags.append("to")
        if not re.fullmatch(r"\d{1,2}\.\d", total or ""):
            flags.append("total")
        if date and raw_date and len(re.sub(r"\D", "", raw_date)) < 3:
            flags.append("date")
        if not landings:
            flags.append("landings")

        raw.append(
            " | ".join(
                part
                for part in [
                    raw_date or date,
                    row_text(sorted(ident_hits, key=lambda box: box["x"])),
                    from_code,
                    to_code,
                    total,
                    landings,
                ]
                if part
            )
        )
        flight.update(
            {
                "date": date or raw_date,
                "model": model,
                "aircraftId": ident,
                "from": from_code,
                "to": to_code,
                "total": total,
                "leftLandings": landings,
                "flags": flags,
            }
        )

    if flights:
        total_y = flights[-1]["y"] + 90
        totals["hours"] = choose_hours(
            hours_near(boxes, total_y, duration_x - 30, duration_x + 90),
            hours_near(boxes, total_y, sel_x - 20, sel_x + 110),
        )
        landing_totals = [
            box for box in boxes if abs(box["x"] - landing_x) < 90 and box["y"] > flights[-1]["y"] + 30
        ]
        if landing_totals:
            totals["landings"] = best_landing(*(box["text"] for box in landing_totals))
        raw.append(f"PAGE TOTAL {totals['hours']} {totals['landings']}".strip())
    return flights, totals, year, raw


def map_y(y: float, src_a: float, src_b: float, dst_a: float, dst_b: float) -> float:
    if abs(src_b - src_a) < 1:
        return y
    return dst_a + (y - src_a) * (dst_b - dst_a) / (src_b - src_a)


def nearest_row(rows: list[dict], y: float, limit: float) -> dict | None:
    best = None
    best_delta = limit
    for row in rows:
        delta = abs(row["y"] - y)
        if delta < best_delta:
            best = row
            best_delta = delta
    return best


def parse_right(image, page_boxes: list[dict], flights: list[dict]) -> tuple[dict, list[str]]:
    height, width = image.shape[:2]
    day_x = header_x(page_boxes, ("DAY",), width * 0.11)
    dual_x = header_x(page_boxes, ("FLIGHT",), width * 0.25)
    y0, y1 = int(height * 0.18), int(height * 0.86)
    boxes = merge_boxes(
        page_boxes,
        ocr_region(image, int(day_x - 80), int(day_x + 100), y0, y1),
        ocr_region(image, int(dual_x - 140), int(dual_x + 180), y0, y1),
        ocr_region(image, int(width * 0.48), int(width * 0.86), y0, int(height * 0.78), scale=2.0),
    )
    remark_boxes = [box for box in boxes if box["x"] > width * 0.48 and height * 0.20 < box["y"] < height * 0.78]
    totals = {"dual": "", "landings": ""}
    raw = []
    if not flights:
        return totals, [row_text(row) for row in cluster_rows(remark_boxes, gap=24)]

    remark_rows = cluster_rows(remark_boxes, gap=22)
    remark_ys = [sum(box["y"] for box in row) / len(row) for row in remark_rows]
    src_a = remark_ys[0] if remark_ys else flights[0]["y"]
    src_b = remark_ys[-1] if remark_ys else flights[-1]["y"]
    data_bottom = src_b + 28
    dst_a, dst_b = flights[0]["y"], flights[-1]["y"]

    def aligned(y: float) -> float:
        return map_y(y, src_a, src_b, dst_a, dst_b)

    landing_boxes = [box for box in boxes if abs(box["x"] - day_x) < 90 and digit_text(box["text"])]
    for box in landing_boxes:
        if box["y"] > data_bottom:
            totals["landings"] = best_landing(box["text"]) or totals["landings"]
            raw.append(f"landing total {box['text']}")
            continue
        row = nearest_row(flights, aligned(box["y"]), 70)
        value = landing_value(box["text"])
        if row is not None and value:
            row["landings"] = best_landing(row.get("landings", ""), value)
            raw.append(f"landing {box['text']}")

    dual_boxes = [box for box in boxes if dual_x - 140 < box["x"] < dual_x + 180]
    for row_boxes in cluster_rows(dual_boxes, gap=28):
        center = sum(box["y"] for box in row_boxes) / len(row_boxes)
        whole = [box["text"] for box in row_boxes if box["x"] < dual_x and hour_token(box["text"])]
        tenths = [box["text"] for box in row_boxes if box["x"] >= dual_x and hour_token(box["text"])]
        value = hours_from_pair(" ".join(whole), " ".join(tenths))
        if value in {"0", "0.0"}:
            value = ""
        if center > data_bottom:
            totals["dual"] = choose_hours(value, hours_from_pair(row_text(row_boxes), "")) or totals["dual"]
            raw.append(f"dual total {row_text(row_boxes)}")
            continue
        row = nearest_row(flights, aligned(center), 70)
        if row is not None and value:
            row["dual"] = choose_hours(row.get("dual", ""), value)
        raw.append(f"dual {row_text(row_boxes)}")

    for row_boxes in remark_rows:
        center = sum(box["y"] for box in row_boxes) / len(row_boxes)
        text = row_text(row_boxes)
        raw.append(text)
        row = nearest_row(flights, aligned(center), 70)
        if row is None:
            continue
        row["remarks"] = (row.get("remarks", "") + " " + text).strip()

    return totals, raw


def aircraft_from_flights(flights: list[dict]) -> list[dict]:
    seen = []
    aircraft = []
    for flight in flights:
        ident = flight.get("aircraftId") or ""
        if not ident or ident in seen:
            continue
        seen.append(ident)
        aircraft.append(
            {
                "aircraftId": ident if ident.startswith("N") else f"N{ident}",
                "typeCode": "",
                "make": "",
                "model": flight.get("model") or "",
                "gearType": "",
                "engineType": "",
                "categoryClass": "",
            }
        )
    return aircraft


def run_ocr() -> dict:
    left_path, right_path = list_page_images()
    left_image = read_image(left_path)
    right_image = read_image(right_path)
    left_boxes = ocr_image(left_image)
    right_boxes = ocr_image(right_image)
    flights, left_totals, year, left_raw = parse_left(left_image, left_boxes)
    right_totals, right_raw = parse_right(right_image, right_boxes, flights)

    exported = []
    for flight in flights:
        ident = flight.get("aircraftId") or ""
        if ident and not ident.startswith("N"):
            ident = f"N{ident}"
        flags = list(flight.get("flags") or [])
        total = flight.get("total") or ""
        dual = flight.get("dual") or ""
        if not dual:
            flags.append("dual")
        if flight.get("remarks"):
            flags.append("remarks")
        landings = best_landing(flight.get("landings", ""), flight.get("leftLandings", ""))
        if landings:
            flags = [flag for flag in flags if flag != "landings"]
        else:
            flags.append("landings")
        if dual and total and dual != total and re.fullmatch(r"\d{1,2}\.\d", dual) and re.fullmatch(r"\d{1,2}\.\d", total):
            flags.append("dual")
        exported.append(
            {
                "date": flight.get("date") or "",
                "aircraftId": ident,
                "from": flight.get("from") or "",
                "to": flight.get("to") or "",
                "total": total,
                "dual": dual,
                "landings": landings,
                "pic": "",
                "night": "",
                "solo": "",
                "xc": "",
                "remarks": flight.get("remarks") or "",
                "flags": list(dict.fromkeys(flags)),
                "model": flight.get("model") or "",
            }
        )

    model = rec_model_path()
    draft = {
        "source": "ocr",
        "engine": "rapidocr-en-ppocrv5" if model else "rapidocr",
        "module": "ocr_logbook.py",
        "year": year,
        "pages": [left_path.name, right_path.name],
        "pageTotals": {
            "hours": left_totals.get("hours") or "",
            "dual": right_totals.get("dual") or "",
            "landings": right_totals.get("landings") or left_totals.get("landings") or "",
        },
        "aircraft": aircraft_from_flights(exported),
        "flights": exported,
        "raw": {"left": left_raw, "right": right_raw},
    }
    OUTPUT_DIR.mkdir(exist_ok=True)
    DRAFT_PATH.write_text(json.dumps(draft, indent=2), encoding="utf-8")
    return draft


if __name__ == "__main__":
    print(json.dumps(run_ocr(), indent=2))
