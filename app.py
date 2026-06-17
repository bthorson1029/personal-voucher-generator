#!/usr/bin/env python3
"""
app.py  --  Web UI for the BT voucher label generator.

Run locally:
    pip install flask "qrcode[pil]" reportlab
    python app.py
    # open http://127.0.0.1:5000

The browser renders a live preview of the sheet as you change parameters;
the actual print-ready PDF is produced server-side with reportlab so it
matches your existing labels exactly. Vouchers are tracked in a local
SQLite database (vouchers.db), migrated once from bet_vouchers.csv if present.
"""

from __future__ import annotations

import io

from flask import Flask, jsonify, request, send_file, render_template

import db
from voucher_core import (
    ALLOWED_FONTS,
    LabelConfig,
    generate_labels_pdf,
    make_qr_buffer,
)

app = Flask(__name__)
db.init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.get("/api/defaults")
def api_defaults():
    """Default config + UI metadata (font list, page size) for first paint."""
    return jsonify({
        "config": LabelConfig().to_dict(),
        "fonts": ALLOWED_FONTS,
    })


@app.post("/api/preview-info")
def api_preview_info():
    """Resolve a config + count into the IDs and geometry the client needs to
    draw the live preview (without registering anything)."""
    payload = request.get_json(silent=True) or {}
    cfg = LabelConfig.from_dict(payload.get("config"))
    count = _clamp_count(payload.get("count", cfg.labels_per_page), cfg)

    start = db.next_id(cfg)
    start_num = int(cfg.id_pattern().match(start).group(1))
    ids = [cfg.format_id(start_num + i) for i in range(count)]

    return jsonify({
        "config": cfg.to_dict(),
        "ids": ids,
        "next_id": start,
    })


@app.get("/api/qr")
def api_qr():
    """QR PNG for a single value, used by the canvas preview."""
    data = request.args.get("data", "")
    buf = make_qr_buffer(data)
    return send_file(buf, mimetype="image/png")


@app.get("/api/vouchers")
def api_vouchers():
    return jsonify({"vouchers": db.all_vouchers()})


@app.post("/api/generate")
def api_generate():
    """Assign + register `count` new vouchers and return a label-sheet PDF."""
    payload = request.get_json(silent=True) or {}
    cfg = LabelConfig.from_dict(payload.get("config"))
    count = _clamp_count(payload.get("count", cfg.labels_per_page), cfg)

    # Vouchers are printed before fieldwork, so no metadata is captured here —
    # collection date, taxon, iNat URL, etc. are filled into the registry later.
    new_ids = []
    for _ in range(count):
        vid = db.next_id(cfg)
        if not db.register(vid):
            return jsonify({"error": f"{vid} already registered"}), 409
        new_ids.append(vid)

    return _pdf_response(new_ids, cfg)


@app.post("/api/reprint")
def api_reprint():
    """Re-generate a PDF for existing IDs without registering anything."""
    payload = request.get_json(silent=True) or {}
    cfg = LabelConfig.from_dict(payload.get("config"))
    ids = [str(v).upper().strip() for v in (payload.get("ids") or []) if str(v).strip()]
    if not ids:
        return jsonify({"error": "No voucher IDs provided"}), 400
    if len(ids) > cfg.labels_per_page:
        return jsonify({
            "error": f"{len(ids)} IDs exceeds {cfg.labels_per_page} per sheet"
        }), 400
    return _pdf_response(ids, cfg)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _pdf_response(ids, cfg):
    buf = io.BytesIO()
    try:
        generate_labels_pdf(ids, buf, cfg)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    buf.seek(0)
    if len(ids) == 1:
        fname = f"{ids[0]}_labels.pdf"
    else:
        fname = f"{ids[0]}_to_{ids[-1]}_labels.pdf"
    return send_file(buf, mimetype="application/pdf",
                     as_attachment=True, download_name=fname)


def _clamp_count(value, cfg):
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = cfg.labels_per_page
    return max(1, min(value, cfg.labels_per_page))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
