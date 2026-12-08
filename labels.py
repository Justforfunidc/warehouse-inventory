"""Location CSV and Zebra ZPL labels (Code 39) over a serial port.

    python labels.py locations-csv [--out locations.csv]          # all 126 location codes
    python labels.py location A01H [--dry-run]                     # one location label (LOCA01H)
    python labels.py product --artikel "Schrauben M8" --artikelnummer 4711 --barcode 2000000000015 [--datum 2026-12-08] [--dry-run]
    python labels.py product --csv labels.csv [--row 1] [--dry-run]   # CSV columns: Artikel, Artikelnummer, Barcode, Datum

The printer port and speed come from PRINTER_PORT (default COM3) and PRINTER_BAUD (default 9600).
Data is sent as UTF-8 (ZPL ^CI28). Barcodes are always Code 39 with the data wrapped in asterisks (*DATA*).
A value that is not valid Code 39 is rejected with an explanation; it is never converted to another type.
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
from datetime import date

from dotenv import load_dotenv

from codes import LOCATION_CODES, code39_problem, location_barcode, parse_location

load_dotenv()

LABEL_WIDTH_DOTS = int(os.environ.get("LABEL_WIDTH_DOTS", "812"))   # 4 inch at 203 dpi
MARGIN = 40
MODULE = 2                                                           # narrow bar width in dots (^BY)
RATIO = 3                                                            # wide:narrow ratio


class LabelError(Exception):
    pass


def zpl_text(value: str) -> str:
    """Escape a text field for ^FH (hex escapes) so ^ ~ and _ in article names cannot break the label."""
    return "".join(f"_{ord(ch):02X}" if ch in "^~_" else ch for ch in value)


def code39_field(value: str) -> str:
    problem = code39_problem(value)
    if problem:
        raise LabelError(f"{value!r} cannot be printed: {problem}")
    data = f"*{value}*"
    # Code 39 width per character: 6 narrow + 3 wide elements + 1 gap = 16 narrow units at ratio 3.
    width = (len(data) + 2) * (6 + 3 * RATIO + 1) * MODULE
    if width > LABEL_WIDTH_DOTS - 2 * MARGIN:
        raise LabelError(f"barcode {value!r} is about {width} dots wide and does not fit on a "
                         f"{LABEL_WIDTH_DOTS}-dot label; use a wider label (LABEL_WIDTH_DOTS) or a shorter value")
    return data


def location_label(code: str) -> str:
    location = parse_location(code)
    if not location:
        raise LabelError(f"invalid location code: {code!r}")
    data = code39_field(location_barcode(location))
    return ("^XA^CI28\n"
            f"^PW{LABEL_WIDTH_DOTS}\n"
            f"^FO{MARGIN},30^A0N,70,70^FD{location}^FS\n"
            f"^FO{MARGIN},120^BY{MODULE},{RATIO},140^B3N,N,140,Y,N^FD{data}^FS\n"
            "^XZ\n")


def product_label(artikel: str, artikelnummer: str, barcode: str, datum: str) -> str:
    barcode = barcode.strip()
    if len(barcode) > 2 and barcode.startswith("*") and barcode.endswith("*"):
        barcode = barcode[1:-1]                                      # already wrapped; we add the asterisks below
    data = code39_field(barcode)                                     # rejects, never changes, an invalid value
    return ("^XA^CI28\n"
            f"^PW{LABEL_WIDTH_DOTS}\n"
            f"^FO{MARGIN},25^A0N,42,42^FH^FD{zpl_text(artikel)}^FS\n"
            f"^FO{MARGIN},80^A0N,32,32^FH^FDArt.-Nr. {zpl_text(artikelnummer)}^FS\n"
            f"^FO{MARGIN},130^BY{MODULE},{RATIO},110^B3N,N,110,Y,N^FD{data}^FS\n"
            f"^FO{MARGIN},300^A0N,28,28^FH^FDDatum: {zpl_text(datum)}^FS\n"
            "^XZ\n")


def send(zpl: str) -> None:
    import serial                                                    # pyserial
    port = os.environ.get("PRINTER_PORT", "COM3")
    baud = int(os.environ.get("PRINTER_BAUD", "9600"))
    try:
        with serial.serial_for_url(port, baudrate=baud, timeout=5, write_timeout=10) as conn:
            conn.write(zpl.encode("utf-8"))
            conn.flush()
    except serial.SerialException as exc:
        raise LabelError(f"could not send to printer on {port} at {baud} baud: {exc}") from None
    print(f"label sent to {port} ({baud} baud)")


def write_locations_csv(path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["location_code", "barcode", "code39_data"])
        for code in LOCATION_CODES:
            barcode = location_barcode(code)
            writer.writerow([code, barcode, f"*{barcode}*"])
    print(f"{len(LOCATION_CODES)} locations written to {path}")


def read_csv_row(path: str, row: int) -> dict:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    missing = {"Artikel", "Artikelnummer", "Barcode"} - set(rows[0].keys() if rows else [])
    if missing:
        raise LabelError(f"{path}: missing column(s) {', '.join(sorted(missing))}")
    if not 1 <= row <= len(rows):
        raise LabelError(f"{path}: row {row} does not exist ({len(rows)} data rows)")
    return rows[row - 1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Location CSV and Zebra Code 39 labels.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("locations-csv", help="write all location codes to a CSV file")
    p.add_argument("--out", default="locations.csv")
    p = sub.add_parser("location", help="print one location label")
    p.add_argument("code", help="e.g. A01H or LOCA01H")
    p.add_argument("--dry-run", action="store_true", help="print the ZPL instead of sending it")
    p = sub.add_parser("product", help="print one product label")
    p.add_argument("--artikel")
    p.add_argument("--artikelnummer")
    p.add_argument("--barcode")
    p.add_argument("--datum", help="default: today (YYYY-MM-DD)")
    p.add_argument("--csv", help="read Artikel, Artikelnummer, Barcode, Datum from this CSV file")
    p.add_argument("--row", type=int, default=1, help="data row in the CSV (default 1)")
    p.add_argument("--dry-run", action="store_true", help="print the ZPL instead of sending it")
    args = parser.parse_args(argv)

    try:
        if args.command == "locations-csv":
            write_locations_csv(args.out)
            return 0
        if args.command == "location":
            zpl = location_label(args.code)
        else:
            if args.csv:
                r = read_csv_row(args.csv, args.row)
                artikel, nummer, barcode, datum = r["Artikel"], r["Artikelnummer"], r["Barcode"], r.get("Datum") or ""
            else:
                if not (args.artikel and args.artikelnummer and args.barcode):
                    parser.error("product needs --artikel, --artikelnummer and --barcode (or --csv)")
                artikel, nummer, barcode, datum = args.artikel, args.artikelnummer, args.barcode, args.datum or ""
            zpl = product_label(artikel, nummer, barcode, datum or date.today().isoformat())
        if args.dry_run:
            sys.stdout.buffer.write(zpl.encode("utf-8"))             # same bytes as sent to the printer
            sys.stdout.flush()
        else:
            send(zpl)
        return 0
    except LabelError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
