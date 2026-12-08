# Warehouse Inventory: Barcode Scanning, MySQL Stock Tracking and Zebra Labels

A local warehouse system for tracking **which pallet is in which bin**. Operators scan a location label and then a
product, and the system stores, moves or lists pallets. A Flask web page shows and moves stock, a keyboard-wedge
scanner client works without a browser, and Zebra printers get Code 39 location and product labels generated as
ZPL.

Author: **Winston W.** · [LinkedIn](https://www.linkedin.com/in/winston-it)

> **Status: portfolio rebuild of a prototype I built in early 2025.** The original prototype ran with a real
> handheld scanner (keyboard wedge) and a Zebra printer on a serial port. This rebuild was tested end to end
> against MySQL 8.4, in headless Chrome and with a serial loopback port, but hasn't run on that hardware yet.
> All barcodes and product data in this repository are demo values.

## Architecture

```
 handheld scanner (keyboard wedge)        browser: camera (Html5Qrcode) / manual form
            │  keystrokes + Enter                          │  fetch() JSON
            ▼                                              ▼
      scanner.py  ──────── HTTP JSON API ────────►  app.py (Flask)
                                                       │  parameterized SQL, one transaction per move
                                                       ▼
                                                 MySQL: barcode_inventory, movement_history

      labels.py  ── ZPL (Code 39, UTF-8 ^CI28) ──► Zebra printer on a serial port (pyserial)
      codes.py   ── shared rules: location codes, scan cleaning, Code 39 validation, Y/Z swap check
```

| Component | What it does |
|---|---|
| **Flask app** (`app.py`, `templates/index.html`) | Scanner page with camera reader, manual form, searchable inventory table and a move dialog; JSON API used by the page and the scanner client |
| **MySQL** (`schema.sql`) | `barcode_inventory` (one row per pallet plus one row per emptied bin) and `movement_history` (one row per move); utf8mb4; unique `palette_id` |
| **Keyboard-wedge scanner** (`scanner.py`) | Reads a handheld scanner that types like a keyboard (`keyboard` package), or console input; same rules as the web page because it uses the same API |
| **Zebra ZPL labels** (`labels.py`) | Generates all location codes as CSV and prints one location or product label over a serial port |

## Highlights

- **SQL injection protection:** every query is parameterized (`%s` placeholders, PyMySQL). The only interpolated
  part is a fixed column list in the code. A test with `X' OR 1=1 --` as a barcode was treated as plain data.
- **Consistent moves:** a move updates the pallet, writes an `EMPTY` row for the old bin and adds a history row in
  **one transaction**, with a row lock (`SELECT … FOR UPDATE`), so two simultaneous scans can't move a pallet
  twice. All timestamps come from the database clock.
- **No guessing:** if several pallets share a barcode, the operator chooses (radio buttons on the page, a numbered
  list in the scanner client). The app never picks one.
- **Keyboard-wedge handling with Y/Z swap detection:** scans are trimmed, uppercased and stripped of Code 39 `*`.
  A scanner configured for a US (QWERTY) layout on a German (QWERTZ) PC types `Y` instead of `Z`. If a barcode
  starting with `Y` isn't found but its `Z` variant is, the Z pallet is **offered** to the operator, never applied
  silently.
- **Zebra ZPL generation:** Code 39 with validation. Invalid values (lowercase letters, `_`, `*`, umlauts) are
  rejected with an explanation instead of being changed or switched to another symbology. There's a width check
  against the label size, UTF-8 text via `^CI28` and `^FH` escaping, so article names containing `^` or `~`
  can't break the label.
- **Secrets only from the environment:** database credentials, printer port and baud rate come from environment
  variables or a local `.env` file, which is git-ignored. Passwords are never logged, and the Flask debugger is off.

## Scan workflow

Always **location first, then product**.

1. Scan a location label (`LOCA01H`). The location is remembered.
2. Scan the product barcode:
   - not in stock → a new pallet `PAL<barcode>` is created at that location
   - one or more pallets with this barcode → listed, **the operator chooses**
   - the chosen pallet is already there → nothing changes
   - otherwise → moved: pallet row updated, new `EMPTY` row for the old bin, one `movement_history` row
3. The location is forgotten. Scan the next location.

A product scanned before a location is rejected. Status values: `IN_STOCK`, `MOVED`, `EMPTY`.

## Location codes

| Area | Positions | Levels | Example |
|---|---|---|---|
| A | 01–03 | H (high), L (low) | A01H |
| B–L, U | 01–05 | H, L | B03L, U05H |

126 locations. The label barcode is `LOC` + code (`LOCA01H`), printed as Code 39 with the data in asterisks
(`*LOCA01H*`). The layout is defined in one place (`codes.py`) and can be adapted to another warehouse.

## API

| Method | Route | Purpose |
|---|---|---|
| GET | `/` | scanner page |
| GET | `/health` | database connectivity check |
| GET | `/get-inventory` | latest 1000 rows, including `palette_id` |
| GET | `/get-product?barcode=` | article data for a barcode |
| POST | `/api/check_product` `{"barcode"}` | list the pallets with this barcode (plus a Y/Z suggestion) |
| POST | `/api/save_product` `{"barcode", "location"}` | create a new pallet (refused if pallets already exist) |
| POST | `/api/move_palette` `{"palette_id", "new_location"}` | move the chosen pallet |

## Setup

Requirements: Python 3.10+, MySQL 8, a Zebra printer on a serial/COM port for printing (optional).

```bash
python -m venv .venv
.venv\Scripts\activate                 # Linux/macOS: . .venv/bin/activate
pip install -r requirements.txt

mysql -u root -p < schema.sql          # creates the database barcode_db with both tables
```

Create a dedicated database user with only the rights the app needs (no DELETE, no admin rights):

```sql
CREATE USER 'warehouse_app'@'localhost' IDENTIFIED BY '<choose a strong password>';
GRANT SELECT, INSERT, UPDATE ON barcode_db.* TO 'warehouse_app'@'localhost';
```

Copy `.env.example` to `.env` and enter that user and password. `.env` is never committed.

| Variable | Default | Description |
|---|---|---|
| `DB_HOST`, `DB_PORT` | –, `3306` | MySQL server |
| `DB_USER`, `DB_PASSWORD` | – | database account (required) |
| `DB_NAME` | – | `barcode_db` |
| `APP_HOST`, `APP_PORT` | `127.0.0.1`, `5000` | web app address |
| `SCANNER_API_URL` | `http://127.0.0.1:5000` | API used by `scanner.py` |
| `PRINTER_PORT`, `PRINTER_BAUD` | `COM3`, `9600` | Zebra serial port |
| `LABEL_WIDTH_DOTS` | `812` | label width (4 in. at 203 dpi) |

## Run

```bash
python app.py                          # web app: http://localhost:5000
python scanner.py                      # handheld scanner in keyboard-wedge mode (needs the web app running)
python scanner.py --console            # same flow with typed input
```

The camera reader works on `http://localhost:5000`. Browsers allow the camera only on HTTPS or localhost, so a
phone on `http://<PC address>:5000` can use the manual form only. There is no login. Set `APP_HOST=0.0.0.0` only
in a trusted network.

## Labels and a single test print

```bash
python labels.py locations-csv                         # locations.csv with all 126 codes
python labels.py location A01H --dry-run               # show the ZPL without printing
python labels.py location A01H                         # print ONE location label on PRINTER_PORT
python labels.py product --artikel "Schrauben M8" --artikelnummer 4711 --barcode 2000000000015
python labels.py product --csv labels.csv --row 1      # CSV columns: Artikel, Artikelnummer, Barcode, Datum
```

Check the first print with your scanner. Zebra's `^B3` normally adds the Code 39 start/stop characters itself.
If the scanner reads the asterisks oddly, remove them from the label data in `labels.py`.

## Verification

- **API against MySQL 8.4 (temporary container):** create, move, "already there", several pallets with the same
  barcode, the Y/Z suggestion, invalid locations, `EMPTY` and location barcodes rejected as products, malformed
  JSON, the SQL-injection attempt.
- **Web page in headless Chrome:** manual form, move dialog with radio buttons, inventory table and search, no
  JavaScript errors.
- **Labels:** 126 location codes, invalid Code 39 values rejected, labels too wide rejected, UTF-8 bytes on the
  serial port checked with pyserial's `loop://`.
- **Hardware:** the original 2025 prototype was used with a handheld scanner and a Zebra printer. Most product
  barcodes scanned correctly, but two or three specific products came through with wrong values (see
  *Limitations*). The rebuild hasn't been run on the hardware yet.

## Limitations and next steps

- **Known issue from the prototype:** with the original prototype, two or three specific product barcodes were
  read with wrong values. The cause isn't confirmed yet. Typical causes are scanner settings (keyboard layout,
  UPC-A/EAN-13 conversion, Code 39 check-digit or Full-ASCII mode), which need checking on the hardware.
- No user accounts or login; meant for a local, trusted network.
- No automated test suite in the repository yet. The checks above were run manually.
- Ideas: unit tests for `codes.py` and the API, a stock overview per bin (current state instead of the latest
  rows), HTTPS for phone cameras, an export of the movement history.

## License

[MIT](LICENSE) © 2026 Winston W.

---

## Kurzfassung (Deutsch)

Lokales Lagersystem: Zuerst wird der Lagerplatz gescannt, dann das Produkt. Das System legt Paletten an, bucht sie
um oder lässt bei mehreren Paletten mit demselben Barcode den Bediener wählen. Technik: Flask-Weboberfläche
(Kamera-Scanner, manuelle Eingabe, durchsuchbare Bestandsliste), MySQL mit parametrisierten Abfragen und
Transaktionen, ein Handscanner im Tastatur-Modus mit Erkennung der Y/Z-Vertauschung (QWERTZ/QWERTY) und
Zebra-Etiketten in ZPL (Code 39, UTF-8) über eine serielle Schnittstelle. Zugangsdaten kommen nur aus
Umgebungsvariablen. Status: Portfolio-Neuaufbau eines Prototyps von Anfang 2025. Der ursprüngliche Prototyp lief
mit echtem Handscanner und Zebra-Drucker (bei zwei bis drei Produkten lieferte der Scanner falsche Werte; Ursache
noch offen). Der Neuaufbau ist mit MySQL 8.4 und Headless-Chrome getestet, aber noch nicht auf der Hardware.
Lizenz: MIT.
