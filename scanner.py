"""Handheld barcode scanner client (keyboard wedge). Scan order: location first, then product.

The scanner types like a keyboard and ends every scan with Enter.
    python scanner.py              # wedge mode: reads keystrokes with the `keyboard` package (works without focus)
    python scanner.py --console    # console mode: reads lines with input() (scanner or typing into this window)

All database work goes through the Flask API (same rules as the web page). API address: SCANNER_API_URL
(default http://127.0.0.1:5000).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Iterator

from dotenv import load_dotenv

from codes import clean_scan, is_location_scan, parse_location

load_dotenv()
API_URL = os.environ.get("SCANNER_API_URL", "http://127.0.0.1:5000").rstrip("/")


def api(path: str, payload: dict) -> tuple[int, dict]:
    req = urllib.request.Request(API_URL + path, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.load(exc)
        except ValueError:
            return exc.code, {"error": f"HTTP {exc.code}"}


# --------------------------------------------------------------------------- input sources

def console_lines() -> Iterator[str]:
    while True:
        try:
            yield input("> ")
        except EOFError:
            return


def keyboard_lines() -> Iterator[str]:
    """Collect keystrokes until Enter. The `keyboard` package needs admin rights on Linux/macOS."""
    import keyboard
    buffer: list[str] = []
    while True:
        event = keyboard.read_event()
        if event.event_type != keyboard.KEY_DOWN:
            continue
        if event.name == "enter":
            line, buffer = "".join(buffer), []
            print(f"> {line}")
            yield line
        elif event.name == "space":
            buffer.append(" ")
        elif event.name and len(event.name) == 1:
            buffer.append(event.name)


# --------------------------------------------------------------------------- scan flow

NEW = "NEW"


def choose(palettes: list[dict], lines: Iterator[str], allow_new: str | None = None) -> dict | str | None:
    """Never guess: list the pallets and let the operator type the number (Enter alone cancels)."""
    for i, p in enumerate(palettes, 1):
        print(f"  {i}) {p['palette_id']}  at {p['location_code']}  {p['artikel']}  ({p['timestamp']})")
    if allow_new:
        print(f"  N) create a new pallet PAL{allow_new}")
    print("  Type your choice and press Enter (Enter alone = cancel):")
    answer = clean_scan(next(lines, ""))
    if answer.isdigit() and 1 <= int(answer) <= len(palettes):
        return palettes[int(answer) - 1]
    if allow_new and answer == "N":
        return NEW
    return None


def save_new(barcode: str, location: str) -> None:
    status, data = api("/api/save_product", {"barcode": barcode, "location": location})
    print(f"  NEW pallet {data['palette']['palette_id']} stored at {location}" if status == 201
          else f"  ERROR: {data.get('error', status)}")


def handle_product(barcode: str, location: str, lines: Iterator[str]) -> None:
    status, data = api("/api/check_product", {"barcode": barcode})
    if status != 200:
        print(f"  ERROR: {data.get('error', status)}")
        return
    barcode, palettes, suggestion = data["barcode"], data["palettes"], data.get("suggestion")
    if not palettes and not suggestion:
        save_new(barcode, location)
        return
    if palettes:
        print(f"  {len(palettes)} pallet(s) with this barcode:")
        chosen = choose(palettes, lines)
    else:                                                            # only the Y->Z suggestion matched
        print(f"  No pallet with {barcode}, but {suggestion['barcode']} exists ({suggestion['reason']}):")
        chosen = choose(suggestion["palettes"], lines, allow_new=barcode)
    if chosen == NEW:
        save_new(barcode, location)
        return
    if not chosen:
        print("  Cancelled. Nothing changed.")
        return
    status, data = api("/api/move_palette", {"palette_id": chosen["palette_id"], "new_location": location})
    if status != 200:
        print(f"  ERROR: {data.get('error', status)}")
    elif data["result"] == "unchanged":
        print(f"  {chosen['palette_id']} is already at {location}. Nothing changed.")
    else:
        print(f"  MOVED {chosen['palette_id']} from {data['old_location']} to {data['new_location']}")


def run(lines: Iterator[str]) -> None:
    location = None
    print("Scan a location label (LOC...), then the product. Ctrl+C to quit.")
    for raw in lines:
        value = clean_scan(raw)
        if not value:
            continue
        if is_location_scan(value):
            location = parse_location(value)
            print(f"  Location {location} - now scan the product" if location else f"  Unknown location: {value}")
            continue
        if not location:
            print("  Scan a location first.")
            continue
        try:
            handle_product(value, location, lines)
        except urllib.error.URLError as exc:
            print(f"  ERROR: API not reachable at {API_URL} ({exc.reason})")
        location = None                                              # step 7: forget the location
        print("Scan the next location.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Keyboard-wedge scanner client (location, then product).")
    parser.add_argument("--console", action="store_true", help="read scans with input() instead of the keyboard hook")
    args = parser.parse_args()
    try:
        run(console_lines() if args.console else keyboard_lines())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
