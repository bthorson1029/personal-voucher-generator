#!/usr/bin/env python3
"""
voucher_core.py  --  Shared voucher-label logic.

Holds the parameterized label configuration, ID-scheme helpers, QR rendering,
and PDF generation used by both the CLI (bet_voucher.py) and the web app
(app.py).  Geometry, ID scheme, and typography are all driven by a LabelConfig
so the web UI can customize them without touching this module.
"""

from __future__ import annotations

import io
import re
import sys
from dataclasses import dataclass, asdict, fields

# ---------------------------------------------------------------------------
# Tracking schema (one column per CSV field / DB column)
# ---------------------------------------------------------------------------

FIELDNAMES = [
    "Voucher_ID",        # primary key -- BT-0001, never changes
    "iNat_Obs_URL",      # https://www.inaturalist.org/observations/XXXXXXXX
    "iNat_Obs_ID",       # numeric iNat ID only (for API scripting)
    "Collection_Date",   # YYYY-MM-DD
    "Location_General",  # e.g. "Chestnut Mtn, Hall Co., GA"
    "Taxon_Preliminary", # field ID at time of collection
    "Taxon_iNat",        # iNaturalist community ID
    "Taxon_Final",       # confirmed post-sequencing
    "Substrate",         # e.g. "soil under Quercus alba, base of slope"
    "Habitat",           # e.g. "oak-hickory, NE-facing slope"
    "Specimen_Type",     # dried | tissue-tube | spore-print | fresh
    "Tube_Count",        # number of tissue tubes made
    "Extraction_Done",   # Y / N
    "ITS_Obtained",      # Y / N
    "GenBank_Accession", # e.g. OQ123456
    "BOLD_Accession",    # e.g. BOLD:ABCD1234
    "Notes",
    "Status",            # Active | Sequenced | iNat-Updated | Archived
]

# US Letter, in inches. Page size is fixed; everything else is configurable.
PAGE_W_IN = 8.5
PAGE_H_IN = 11.0

# Fonts we expose in the UI (all built into reportlab, so no font files needed).
ALLOWED_FONTS = [
    "Helvetica", "Helvetica-Bold", "Helvetica-Oblique",
    "Times-Roman", "Times-Bold", "Times-Italic",
    "Courier", "Courier-Bold",
]


# ---------------------------------------------------------------------------
# Label configuration
# ---------------------------------------------------------------------------

@dataclass
class LabelConfig:
    """All customizable parameters for a label sheet. Defaults reproduce the
    original BT voucher sheet exactly (2x1 in labels, 4 cols x 10 rows)."""

    # --- Label geometry (inches) ---
    label_w_in: float = 2.0
    label_h_in: float = 1.0
    label_cols: int = 4
    top_margin_in: float = 0.5     # symmetric top/bottom margin
    crop_marks: bool = True
    border: bool = True

    # --- ID scheme ---
    id_prefix: str = "BT"
    separator: str = "-"
    zero_pad: int = 4
    start_at: int = 138            # floor: never assign below this number

    # --- Typography & style ---
    font: str = "Helvetica-Bold"
    font_size: float = 16.0
    text_color: str = "#000000"    # voucher ID text
    border_color: str = "#C7C7C7"  # perimeter rule (~0.78 gray)

    # ----- derived geometry -----
    @property
    def rows_per_page(self) -> int:
        usable = PAGE_H_IN - 2 * self.top_margin_in
        return max(1, int(usable / self.label_h_in))

    @property
    def labels_per_page(self) -> int:
        return self.rows_per_page * self.label_cols

    # ----- ID helpers -----
    def format_id(self, num: int) -> str:
        return f"{self.id_prefix}{self.separator}{num:0{self.zero_pad}d}"

    def id_pattern(self) -> "re.Pattern":
        return re.compile(
            rf"^{re.escape(self.id_prefix)}{re.escape(self.separator)}(\d+)$",
            re.IGNORECASE,
        )

    # ----- (de)serialization for the web API -----
    def to_dict(self) -> dict:
        d = asdict(self)
        d["rows_per_page"] = self.rows_per_page
        d["labels_per_page"] = self.labels_per_page
        return d

    @classmethod
    def from_dict(cls, data: dict) -> "LabelConfig":
        """Build a config from arbitrary user input, coercing & clamping
        each field to a safe range. Unknown keys are ignored."""
        valid = {f.name for f in fields(cls)}
        clean = {k: v for k, v in (data or {}).items() if k in valid}
        cfg = cls(**clean)
        cfg._validate()
        return cfg

    def _validate(self) -> None:
        # numeric clamps keep a malformed request from producing a broken sheet
        self.label_w_in   = _clamp(float(self.label_w_in), 0.5, PAGE_W_IN)
        self.label_h_in   = _clamp(float(self.label_h_in), 0.25, PAGE_H_IN)
        self.label_cols   = int(_clamp(int(self.label_cols), 1, 12))
        self.top_margin_in = _clamp(float(self.top_margin_in), 0.0, 3.0)
        self.zero_pad     = int(_clamp(int(self.zero_pad), 1, 8))
        self.start_at     = max(0, int(self.start_at))
        self.font_size    = _clamp(float(self.font_size), 4.0, 48.0)
        self.crop_marks   = bool(self.crop_marks)
        self.border       = bool(self.border)
        self.id_prefix    = str(self.id_prefix)[:12]
        self.separator    = str(self.separator)[:3]
        if self.font not in ALLOWED_FONTS:
            self.font = "Helvetica-Bold"
        # columns must physically fit across the page
        max_cols = max(1, int(PAGE_W_IN / self.label_w_in))
        self.label_cols = min(self.label_cols, max_cols)


def _clamp(value, lo, hi):
    return max(lo, min(hi, value))


# ---------------------------------------------------------------------------
# QR code generation
# ---------------------------------------------------------------------------

def make_qr_buffer(data: str) -> io.BytesIO:
    try:
        import qrcode
        import qrcode.constants
    except ImportError:
        sys.exit('ERROR: qrcode not installed.  Run:  pip install "qrcode[pil]"')

    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=12,
        border=2,
    )
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


# ---------------------------------------------------------------------------
# PDF generation
# ---------------------------------------------------------------------------

def generate_labels_pdf(voucher_ids, output, cfg: LabelConfig = None):
    """Produce a US-Letter PDF. IDs are placed one per cell in column-major
    order (top-to-bottom, then left-to-right), matching the original layout.

    `output` may be a path-like or a writable binary file/buffer.
    Returns nothing; raises ValueError if too many IDs for one sheet.
    """
    try:
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.units import inch
        from reportlab.pdfgen.canvas import Canvas
        from reportlab.lib.utils import ImageReader
    except ImportError:
        sys.exit("ERROR: reportlab not installed.  Run:  pip install reportlab")

    if cfg is None:
        cfg = LabelConfig()

    if len(voucher_ids) > cfg.labels_per_page:
        raise ValueError(
            f"{len(voucher_ids)} IDs exceeds labels per page "
            f"({cfg.labels_per_page}). Split into multiple runs."
        )

    PAGE_W, PAGE_H = letter
    LABEL_W = cfg.label_w_in * inch
    LABEL_H = cfg.label_h_in * inch
    ROWS    = cfg.rows_per_page
    OX      = (PAGE_W - cfg.label_cols * LABEL_W) / 2   # center the label block

    CROP_LEN = 0.10 * inch
    CROP_GAP = 0.03 * inch
    # QR is a square sized to the label height (with vertical padding)
    QR_SIZE  = min(LABEL_H * 0.70, LABEL_W * 0.45)
    QR_PAD_R = 0.04 * inch
    QR_PAD_V = (LABEL_H - QR_SIZE) / 2

    text_rgb   = _hex_to_rgb(cfg.text_color)
    border_rgb = _hex_to_rgb(cfg.border_color)

    # Generate (and cache) one QR image per unique ID
    qr_cache = {}
    for vid in dict.fromkeys(voucher_ids):
        qr_cache[vid] = ImageReader(make_qr_buffer(vid))

    # reportlab's Canvas accepts either a filename string or a writable buffer
    c = Canvas(output, pagesize=letter)

    def draw_crop_marks(lx, ly):
        c.setStrokeColorRGB(0.55, 0.55, 0.55)
        c.setLineWidth(0.3)
        c.line(lx - CROP_GAP - CROP_LEN, ly, lx - CROP_GAP, ly)
        c.line(lx, ly - CROP_GAP - CROP_LEN, lx, ly - CROP_GAP)
        c.line(lx + LABEL_W + CROP_GAP, ly, lx + LABEL_W + CROP_GAP + CROP_LEN, ly)
        c.line(lx + LABEL_W, ly - CROP_GAP - CROP_LEN, lx + LABEL_W, ly - CROP_GAP)
        c.line(lx - CROP_GAP - CROP_LEN, ly + LABEL_H, lx - CROP_GAP, ly + LABEL_H)
        c.line(lx, ly + LABEL_H + CROP_GAP, lx, ly + LABEL_H + CROP_GAP + CROP_LEN)
        c.line(lx + LABEL_W + CROP_GAP, ly + LABEL_H, lx + LABEL_W + CROP_GAP + CROP_LEN, ly + LABEL_H)
        c.line(lx + LABEL_W, ly + LABEL_H + CROP_GAP, lx + LABEL_W, ly + LABEL_H + CROP_GAP + CROP_LEN)

    def draw_one_label(lx, ly, vid, qr_img):
        if cfg.border:
            c.setStrokeColorRGB(*border_rgb)
            c.setLineWidth(0.4)
            c.rect(lx, ly, LABEL_W, LABEL_H)

        qr_x = lx + LABEL_W - QR_SIZE - QR_PAD_R
        qr_y = ly + QR_PAD_V
        c.drawImage(qr_img, qr_x, qr_y, QR_SIZE, QR_SIZE)

        rule_x = qr_x - 0.07 * inch
        c.setStrokeColorRGB(*border_rgb)
        c.setLineWidth(0.30)
        c.line(rule_x, ly + 0.12 * inch, rule_x, ly + LABEL_H - 0.12 * inch)

        c.setFont(cfg.font, cfg.font_size)
        c.setFillColorRGB(*text_rgb)
        c.drawString(lx + 0.1 * inch, ly + LABEL_H * 0.38, vid)

        if cfg.crop_marks:
            draw_crop_marks(lx, ly)

    for idx, vid in enumerate(voucher_ids):
        col_idx = idx // ROWS
        row_idx = idx % ROWS
        row_y = PAGE_H - cfg.top_margin_in * inch - (row_idx + 1) * LABEL_H
        draw_one_label(OX + col_idx * LABEL_W, row_y, vid, qr_cache[vid])

    c.save()


def _hex_to_rgb(value: str):
    """'#RRGGBB' -> (r, g, b) floats in 0..1. Falls back to black."""
    try:
        s = value.lstrip("#")
        r = int(s[0:2], 16) / 255.0
        g = int(s[2:4], 16) / 255.0
        b = int(s[4:6], 16) / 255.0
        return (r, g, b)
    except (ValueError, IndexError, AttributeError):
        return (0.0, 0.0, 0.0)
