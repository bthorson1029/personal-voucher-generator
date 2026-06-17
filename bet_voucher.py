#!/usr/bin/env python3
"""
bet_voucher.py  --  BT Voucher Label Generator (CLI)

Generates a letter-sized PDF of voucher labels (one unique ID + QR per cell)
and tracks every voucher in a local SQLite database (vouchers.db), shared with
the web app (app.py). The database is migrated once from the legacy
bet_vouchers.csv if that file is present.

Install dependencies:
    pip install -r requirements.txt

Commands:
    new         Assign next N IDs, register them, generate a label sheet PDF
    reprint     Reprint labels for existing voucher IDs / a range / a page
    peek        Show the next ID without registering anything
    list        List all registered voucher IDs

Examples:
    python bet_voucher.py new                       # fills a sheet
    python bet_voucher.py new --count 5             # 5 vouchers
    python bet_voucher.py new --count 1 --inat URL  # single voucher w/ iNat URL
    python bet_voucher.py reprint BT-0138 BT-0139
    python bet_voucher.py reprint --range BT-0138 BT-0177
    python bet_voucher.py reprint --page 1
    python bet_voucher.py peek
    python bet_voucher.py list

For the web UI (live preview + parameter customization) run:  python app.py
"""

import argparse
import sys
from pathlib import Path

import db
from voucher_core import LabelConfig, generate_labels_pdf

CFG = LabelConfig()   # CLI uses the default geometry/scheme


def make_pdf_path(voucher_ids, override):
    if override:
        return Path(override)
    if len(voucher_ids) == 1:
        return Path(f"{voucher_ids[0]}_labels.pdf")
    return Path(f"{voucher_ids[0]}_to_{voucher_ids[-1]}_labels.pdf")


def cmd_new(args):
    count = args.count
    if count < 1:
        sys.exit("ERROR: --count must be at least 1.")
    if count > CFG.labels_per_page:
        sys.exit(
            f"ERROR: --count {count} exceeds labels per page "
            f"({CFG.labels_per_page}). Use multiple runs for larger batches."
        )
    if count > 1 and (args.inat or args.notes):
        print("NOTE: --inat and --notes are ignored when --count > 1. "
              "Fill those columns in directly after the fact.")

    new_ids = []
    for _ in range(count):
        vid = db.next_id(CFG)
        inat = args.inat if count == 1 else ""
        notes = args.notes if count == 1 else ""
        if not db.register(vid, inat, args.date, notes):
            sys.exit(f"ERROR: {vid} already exists in the registry.")
        new_ids.append(vid)
        print(f"  Registered: {vid}")

    out = make_pdf_path(new_ids, args.out)
    generate_labels_pdf(new_ids, str(out), CFG)
    range_str = new_ids[0] if len(new_ids) == 1 else f"{new_ids[0]} to {new_ids[-1]}"
    print(f"Saved: {out}")
    print(f"Done  --  {len(new_ids)} voucher(s) ({range_str}), wrote {out}")


def ids_for_page(page_num):
    """Return the voucher IDs that belong to the given 1-indexed page number."""
    pattern = CFG.id_pattern()
    sorted_ids = sorted(
        [v for v in db.all_ids() if pattern.match(v)],
        key=lambda v: int(pattern.match(v).group(1)),
    )
    start = (page_num - 1) * CFG.labels_per_page
    return sorted_ids[start: start + CFG.labels_per_page]


def cmd_reprint(args):
    if args.page is None and not args.voucher_ids and not args.id_range:
        sys.exit("ERROR: provide voucher ID(s), --range START END, or --page N.")

    if args.id_range:
        pattern = CFG.id_pattern()
        m1 = pattern.match(args.id_range[0].upper())
        m2 = pattern.match(args.id_range[1].upper())
        if not m1 or not m2:
            sys.exit("ERROR: --range values must be valid voucher IDs, "
                     "e.g. --range BT-0138 BT-0177")
        start_num, end_num = int(m1.group(1)), int(m2.group(1))
        if start_num > end_num:
            start_num, end_num = end_num, start_num
        ids = [CFG.format_id(n) for n in range(start_num, end_num + 1)]
        print(f"Range: {ids[0]} to {ids[-1]} ({len(ids)} labels)")
    elif args.page is not None:
        ids = ids_for_page(args.page)
        if not ids:
            sys.exit(f"ERROR: page {args.page} is empty "
                     f"(only {len(db.all_ids())} vouchers registered).")
        print(f"Reprinting page {args.page}: {ids[0]} to {ids[-1]}")
    else:
        ids = [v.upper() for v in args.voucher_ids]

    if len(ids) > CFG.labels_per_page:
        sys.exit(f"ERROR: {len(ids)} IDs exceeds {CFG.labels_per_page} per sheet.")
    for vid in ids:
        if not db.id_exists(vid):
            print(f"WARNING: {vid} not found in registry. Printing anyway.")
    out = make_pdf_path(ids, args.out)
    generate_labels_pdf(ids, str(out), CFG)
    print(f"Saved: {out}")
    print(f"Done  --  wrote {out}")


def cmd_peek(_args):
    print(f"Next ID: {db.next_id(CFG)}")


def cmd_list(_args):
    ids = db.all_ids()
    if not ids:
        print("No vouchers registered yet.")
    else:
        print(f"Registered vouchers ({len(ids)}):")
        for vid in ids:
            print(f"  {vid}")


def main():
    db.init_db()
    p = argparse.ArgumentParser(
        prog="bet_voucher.py",
        description="BT Voucher Label Generator",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    sub = p.add_subparsers(dest="command")

    n = sub.add_parser("new", help="Assign next N IDs, register, generate label sheet")
    n.add_argument("--count", type=int, default=CFG.labels_per_page, metavar="N",
                   help=f"Number of vouchers (default: {CFG.labels_per_page}, fills one sheet)")
    n.add_argument("--inat", default="", metavar="URL",
                   help="iNaturalist observation URL (only applied when --count 1)")
    n.add_argument("--date", default="", metavar="YYYY-MM-DD",
                   help="Collection date for all new vouchers (default: today)")
    n.add_argument("--notes", default="", help="Notes (only applied when --count 1)")
    n.add_argument("--out", default="", metavar="FILE.pdf", help="Output PDF filename")

    r = sub.add_parser("reprint", help="Reprint labels for existing IDs")
    r.add_argument("voucher_ids", nargs="*", help="Voucher ID(s), e.g. BT-0138 BT-0139")
    r.add_argument("--range", nargs=2, metavar=("START", "END"), dest="id_range",
                   help="Reprint a consecutive range, e.g. --range BT-0138 BT-0177")
    r.add_argument("--page", type=int, default=None, metavar="N",
                   help=f"Reprint a full page (page 1 = first {CFG.labels_per_page} IDs)")
    r.add_argument("--out", default="", metavar="FILE.pdf", help="Output PDF filename")

    sub.add_parser("peek", help="Preview next ID without registering")
    sub.add_parser("list", help="List all registered voucher IDs")

    args = p.parse_args()
    dispatch = {"new": cmd_new, "reprint": cmd_reprint, "peek": cmd_peek, "list": cmd_list}
    fn = dispatch.get(args.command)
    if fn:
        fn(args)
    else:
        p.print_help()


if __name__ == "__main__":
    main()
