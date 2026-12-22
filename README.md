# Logbook review

Run local OCR on paper logbook photos, edit the draft, and export a ForeFlight import CSV. OCR uses RapidOCR with an English PP-OCRv5 recognition model inside Docker. It does not call a cloud API. The first image build downloads that model once.

## Folders

- Upload the left-page photo and the right-page photo on the review page. The app stores them locally in `pages/`.
- `templates/logbook_template_faa_1.csv` is the ForeFlight import template. Keep the header rows unchanged.
- `output/` stores the latest OCR draft after you click **Run OCR**.

Photos and OCR output stay local. Git ignores them. The ForeFlight template stays in `templates/` so export keeps the required header rows.

## Start the app

Docker Desktop must be running.

```bash
docker compose up --build
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080).

Stop it with:

```bash
docker compose down
```

## Use the review page

1. Click **Upload left** or **Upload right**. Each photo appears in the side panel as soon as it is uploaded. Drag the photo to move it, and use Zoom if a cell is hard to read.
2. Click **Run OCR**. That button calls `/api/ocr`, which runs RapidOCR in `ocr_logbook.py` on the uploaded photos. Aircraft IDs and totals appear only from that OCR pass.
3. Check the year. Dates on the page are month and day. Export writes `YYYY-MM-DD` with this year.
4. Keep the photos in the side panel while you edit. Use Left page or Right page to switch sides.
5. Edit any cell. Yellow cells are the ones OCR was unsure about. Put intermediate airports in **Route**, separated by spaces. Drag a flight row to rearrange it, or use **Insert below** to add a row between flights.
6. Click a flight cell, then **Re-OCR cell**. Draw a box around that handwriting on the photo and use the text that comes back.
7. In **Airports identified** or **Aircraft identified**, select a value to highlight the matching cells in the table and on the page photo. Correct the confirmed value to apply it to every highlighted cell.
8. Click a flight cell to highlight that same cell on the left or right page photo.
9. Watch the totals. Hours, dual received, and day landings should match the page totals OCR read.
10. Click **Download CSV** at the top, or **Export CSV** beside the preview.
11. Import the downloaded file in ForeFlight with the logbook template importer.

Handwriting OCR will miss cells. The paper logbook stays the record. Treat the CSV as a draft until the rows match the page.

## Export notes

- Aircraft IDs are written as N-numbers when OCR finds a tail number.
- Day landings from the paper column go to **Landing Full-Stop Day**. Split full-stop and touch-and-go in the table if you need that distinction.
- Remarks come from the OCR text on the right page. Edit them before export.
- Route is written to the ForeFlight Route column. Use spaces between intermediate airport codes.
