# Logbook review

Run local OCR on paper logbook photos, edit the draft, and export a ForeFlight import CSV. OCR uses RapidOCR with an English PP-OCRv5 recognition model inside Docker. It does not call a cloud API. The first image build downloads that model once.

## Photos and files

- Use **Upload left photo** and **Upload right photo** on the review page. One spread is two images: left page, then right page.
- `templates/` holds the ForeFlight CSV template. Keep the header rows unchanged.
- `output/` stores the latest OCR draft after you click **Run OCR**.

Photos, the template, and OCR output stay local. Git ignores them.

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

1. Upload the left page photo and the right page photo with the buttons above each preview.
2. Click **Run OCR**. That button calls `/api/ocr`, which runs RapidOCR in `ocr_logbook.py` on the uploaded photos. The page starts empty. Aircraft IDs and totals appear only from that OCR pass.
3. Check the year. Dates on the page are month and day. Export writes `YYYY-MM-DD` with this year.
4. Compare the photos with the raw OCR text and the flight table. The photos stay pinned at the top while you correct cells.
5. Edit any cell. Yellow cells are the ones OCR was unsure about.
6. Enter From, To, and Route. Route accepts several intermediate airport codes, separated by spaces, such as `KJFK KORD KDEN`.
7. Watch the totals. Hours, dual received, and day landings should match the page totals OCR read.
8. Click **Download CSV** at the top, or **Export CSV** beside the preview.
9. Import the downloaded file in ForeFlight with the logbook template importer.

Handwriting OCR will miss cells. The paper logbook stays the record. Treat the CSV as a draft until the rows match the page.

## Export notes

- Aircraft IDs are written as N-numbers when OCR finds a tail number.
- Day landings from the paper column go to **Landing Full-Stop Day**. Split full-stop and touch-and-go in the table if you need that distinction.
- Remarks come from the OCR text on the right page. Edit them before export.
- Route is the ForeFlight Route column: intermediate airports between From and To.
