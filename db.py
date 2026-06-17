#!/usr/bin/env python3
"""
db.py  --  SQLite registry for vouchers (single-user, local).

One table, one column per FIELDNAMES entry. On first run, if the legacy
bet_vouchers.csv exists alongside the database, its rows are migrated in so
existing voucher history is preserved.
"""

from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

from voucher_core import FIELDNAMES, LabelConfig

DB_PATH      = Path(__file__).with_name("vouchers.db")
LEGACY_CSV   = Path(__file__).with_name("bet_vouchers.csv")
TABLE        = "vouchers"


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create the table if needed and migrate the legacy CSV once."""
    # Voucher_ID is always FIELDNAMES[0]; make it the primary key.
    col_defs = []
    for name in FIELDNAMES:
        if name == "Voucher_ID":
            col_defs.append('"Voucher_ID" TEXT PRIMARY KEY')
        else:
            col_defs.append(f'"{name}" TEXT')
    with _connect() as conn:
        conn.execute(f'CREATE TABLE IF NOT EXISTS {TABLE} ({", ".join(col_defs)})')
    _migrate_legacy_csv()


def _migrate_legacy_csv():
    if not LEGACY_CSV.exists():
        return
    with _connect() as conn:
        already = conn.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]
        if already:
            return  # don't double-import
        try:
            with open(LEGACY_CSV, newline="") as f:
                rows = list(csv.DictReader(f))
        except OSError:
            return
        for row in rows:
            vid = (row.get("Voucher_ID") or "").strip()
            if vid:
                _insert_row(conn, {k: row.get(k, "") for k in FIELDNAMES})
        conn.commit()


def _insert_row(conn, record: dict):
    placeholders = ", ".join("?" for _ in FIELDNAMES)
    cols = ", ".join(f'"{c}"' for c in FIELDNAMES)
    conn.execute(
        f"INSERT OR IGNORE INTO {TABLE} ({cols}) VALUES ({placeholders})",
        [record.get(c, "") for c in FIELDNAMES],
    )


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def all_ids():
    with _connect() as conn:
        rows = conn.execute(f'SELECT "Voucher_ID" FROM {TABLE}').fetchall()
    return [r["Voucher_ID"] for r in rows]


def all_vouchers():
    with _connect() as conn:
        rows = conn.execute(f"SELECT * FROM {TABLE}").fetchall()
    return [dict(r) for r in rows]


def id_exists(voucher_id: str) -> bool:
    with _connect() as conn:
        row = conn.execute(
            f'SELECT 1 FROM {TABLE} WHERE UPPER("Voucher_ID") = UPPER(?)',
            (voucher_id,),
        ).fetchone()
    return row is not None


def next_id(cfg: LabelConfig) -> str:
    """Next ID for this config's prefix/scheme, honoring the start_at floor."""
    pattern = cfg.id_pattern()
    max_num = cfg.start_at - 1
    for vid in all_ids():
        m = pattern.match(vid)
        if m:
            max_num = max(max_num, int(m.group(1)))
    return cfg.format_id(max_num + 1)


def register(voucher_id: str, inat_url="", collection_date="", notes="") -> bool:
    """Insert a new voucher. Returns False if the ID already exists.

    Metadata is left blank at print time (vouchers are printed before fieldwork)
    and filled into the registry later. The optional args remain for the CLI,
    which can still seed them when a specimen is already known.
    """
    if id_exists(voucher_id):
        return False
    record = {k: "" for k in FIELDNAMES}
    record.update({
        "Voucher_ID":      voucher_id,
        "iNat_Obs_URL":    inat_url,
        "Collection_Date": collection_date,   # blank unless explicitly provided
        "Notes":           notes,
        "Status":          "Active",
    })
    with _connect() as conn:
        _insert_row(conn, record)
        conn.commit()
    return True
