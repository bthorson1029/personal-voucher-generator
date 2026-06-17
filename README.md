# Voucher Label Generator

Generates print-ready sheets of specimen voucher labels (unique ID + QR code)
and tracks every voucher in a local registry. Available as both a **web app**
(with live preview + parameter customization) and a **command-line tool**.

Labels are laid out on US Letter, filled column-major (top-to-bottom, then
left-to-right) so a sheet matches the original BT voucher layout.

## Setup

```sh
pip install -r requirements.txt
```

Requires Python 3.9+, Flask, reportlab, and qrcode.

## Web app

```sh
python app.py
# open http://127.0.0.1:5000
```

- **Live preview** — a canvas mirrors the exact PDF geometry and re-renders as
  you edit any parameter.
- **Customizable parameters**
  - *ID scheme* — prefix, separator, zero-padding, starting number.
  - *Label geometry* — width, height, columns, margins, border, crop marks.
  - *Typography & style* — font, size, text color, border/rule color.
- **Register & download PDF** — assigns the next N IDs, records them in the
  registry, and downloads the print-ready PDF (rendered server-side with
  reportlab so it's identical to the preview).
- **Reprint** — re-generate a PDF for existing IDs without registering.
- **View registry** — browse all tracked vouchers and their metadata.

The QR code on each label encodes the voucher ID.

## Command line

```sh
python bet_voucher.py new                       # fill a sheet
python bet_voucher.py new --count 5             # 5 vouchers
python bet_voucher.py new --count 1 --inat URL  # single voucher with iNat URL
python bet_voucher.py reprint BT-0138 BT-0139
python bet_voucher.py reprint --range BT-0138 BT-0177
python bet_voucher.py reprint --page 1
python bet_voucher.py peek                      # next ID, no registration
python bet_voucher.py list                      # all registered IDs
```

## Data storage

Vouchers are stored in a local SQLite database, `vouchers.db`, shared by the
web app and the CLI. On first run, if a legacy `bet_vouchers.csv` is present it
is migrated into the database automatically (once). The full metadata schema
(taxon, location, substrate, sequencing status, GenBank/BOLD accessions, etc.)
is preserved as columns.

## Files

| File               | Purpose                                              |
| ------------------ | ---------------------------------------------------- |
| `app.py`           | Flask web server + JSON API                          |
| `bet_voucher.py`   | Command-line interface                               |
| `voucher_core.py`  | Shared `LabelConfig`, QR + PDF rendering             |
| `db.py`            | SQLite registry + legacy CSV migration               |
| `templates/`       | Web UI HTML                                          |
| `static/`          | Web UI CSS + JavaScript (canvas live preview)        |
