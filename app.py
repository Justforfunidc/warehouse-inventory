"""Warehouse inventory web app (Flask + MySQL).

Scan order: location first, then product.
  - product not in stock            -> POST /api/save_product creates pallet PAL<barcode> at the location
  - one or more pallets found       -> the operator chooses one -> POST /api/move_palette
  - chosen pallet already there     -> nothing changes
  - moved                           -> pallet row updated, new EMPTY row for the old bin, movement_history row
All SQL is parameterized. Database settings come only from DB_HOST, DB_USER, DB_PASSWORD, DB_NAME, DB_PORT.
"""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from datetime import datetime

import pymysql
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

from codes import EMPTY, clean_scan, parse_location, product_barcode_problem, z_variant

load_dotenv()
logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper(), format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("warehouse")

app = Flask(__name__)

STATUS_IN_STOCK, STATUS_MOVED, STATUS_EMPTY = "IN_STOCK", "MOVED", "EMPTY"
INVENTORY_COLUMNS = "id, palette_id, location_code, product_barcode, artikel, artikel_number, timestamp, status"


# --------------------------------------------------------------------------- database

def db_settings() -> dict:
    required = ("DB_HOST", "DB_USER", "DB_PASSWORD", "DB_NAME")
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise RuntimeError("missing environment variables: " + ", ".join(missing))
    return {"host": os.environ["DB_HOST"], "user": os.environ["DB_USER"], "password": os.environ["DB_PASSWORD"],
            "database": os.environ["DB_NAME"], "port": int(os.environ.get("DB_PORT") or 3306)}


@contextmanager
def db():
    """One connection per request; commit on success, roll back on any error."""
    conn = pymysql.connect(**db_settings(), charset="utf8mb4", autocommit=False, connect_timeout=5,
                           cursorclass=pymysql.cursors.DictCursor)
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def as_json(row: dict) -> dict:
    return {k: (v.isoformat(timespec="seconds") if isinstance(v, datetime) else v) for k, v in row.items()}


def find_palettes(cur, barcode: str, lock: bool = False) -> list[dict]:
    sql = (f"SELECT {INVENTORY_COLUMNS} FROM barcode_inventory "
           "WHERE product_barcode = %s AND product_barcode <> %s ORDER BY timestamp DESC, id DESC")
    cur.execute(sql + (" FOR UPDATE" if lock else ""), (barcode, EMPTY))
    return cur.fetchall()


# --------------------------------------------------------------------------- helpers

class BadRequest(Exception):
    pass


def json_body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BadRequest("expected a JSON object")
    return data


def product_from(data: dict, key: str = "barcode") -> str:
    barcode = clean_scan(str(data.get(key, "")))
    problem = product_barcode_problem(barcode)
    if problem:
        raise BadRequest(problem)
    return barcode


def location_from(data: dict, key: str) -> str:
    location = parse_location(str(data.get(key, "")))
    if not location:
        raise BadRequest(f"invalid location {data.get(key)!r} (expected e.g. A01H or LOCA01H)")
    return location


@app.errorhandler(BadRequest)
def bad_request(exc):
    return jsonify(error=str(exc)), 400


@app.errorhandler(pymysql.MySQLError)
def database_error(exc):
    log.error("database error: %s", type(exc).__name__)          # no SQL, values or credentials in the log
    return jsonify(error="database error"), 503


@app.errorhandler(RuntimeError)
def config_error(exc):
    log.error("configuration error: %s", exc)
    return jsonify(error="server not configured"), 500


# --------------------------------------------------------------------------- routes

@app.get("/")
def index():
    return render_template("index.html")


@app.get("/health")
def health():
    try:
        with db() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
        return jsonify(status="ok", database="ok")
    except Exception as exc:                                       # report, never crash the health check
        log.warning("health check failed: %s", type(exc).__name__)
        return jsonify(status="degraded", database="unavailable"), 503


@app.get("/get-inventory")
def get_inventory():
    with db() as conn, conn.cursor() as cur:
        cur.execute(f"SELECT {INVENTORY_COLUMNS} FROM barcode_inventory ORDER BY timestamp DESC, id DESC LIMIT 1000")
        rows = cur.fetchall()
    return jsonify([as_json(r) for r in rows])


@app.get("/get-product")
def get_product():
    barcode = clean_scan(request.args.get("barcode", ""))
    problem = product_barcode_problem(barcode)
    if problem:
        raise BadRequest(problem)
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT product_barcode, artikel, artikel_number FROM barcode_inventory "
                    "WHERE product_barcode = %s ORDER BY timestamp DESC, id DESC LIMIT 1", (barcode,))
        row = cur.fetchone()
    if not row:
        return jsonify(error="product not found", barcode=barcode), 404
    return jsonify(row)


@app.post("/api/check_product")
def check_product():
    barcode = product_from(json_body())
    with db() as conn, conn.cursor() as cur:
        palettes = find_palettes(cur, barcode)
        suggestion = None
        alt = z_variant(barcode) if not palettes else None
        if alt:                                                    # offer, never apply silently
            alt_palettes = find_palettes(cur, alt)
            if alt_palettes:
                suggestion = {"barcode": alt, "reason": "a leading Y may be a misread Z",
                              "palettes": [as_json(p) for p in alt_palettes]}
    return jsonify(barcode=barcode, palettes=[as_json(p) for p in palettes], suggestion=suggestion)


@app.post("/api/save_product")
def save_product():
    data = json_body()
    barcode, location = product_from(data), location_from(data, "location")
    with db() as conn, conn.cursor() as cur:
        existing = find_palettes(cur, barcode, lock=True)
        if existing:                                               # never guess: the operator must choose
            return jsonify(error="pallets with this barcode already exist; choose one and move it",
                           palettes=[as_json(p) for p in existing]), 409
        cur.execute("INSERT INTO barcode_inventory (palette_id, location_code, product_barcode, artikel, "
                    "artikel_number, timestamp, status) VALUES (%s, %s, %s, %s, %s, NOW(6), %s)",
                    (f"PAL{barcode}", location, barcode, f"Product {barcode}", barcode, STATUS_IN_STOCK))
        cur.execute(f"SELECT {INVENTORY_COLUMNS} FROM barcode_inventory WHERE id = %s", (cur.lastrowid,))
        palette = cur.fetchone()
    log.info("created %s at %s", palette["palette_id"], location)
    return jsonify(result="created", palette=as_json(palette)), 201


@app.post("/api/move_palette")
def move_palette():
    data = json_body()
    palette_id = clean_scan(str(data.get("palette_id", "")))
    new_location = location_from(data, "new_location")
    if not palette_id or palette_id.startswith(EMPTY):
        raise BadRequest("choose a product pallet (not an EMPTY row)")
    with db() as conn, conn.cursor() as cur:
        cur.execute(f"SELECT {INVENTORY_COLUMNS} FROM barcode_inventory WHERE palette_id = %s AND product_barcode <> %s "
                    "FOR UPDATE", (palette_id, EMPTY))
        palette = cur.fetchone()
        if not palette:
            return jsonify(error="pallet not found", palette_id=palette_id), 404
        old_location = palette["location_code"]
        if old_location == new_location:                           # step 5: already there -> nothing changes
            return jsonify(result="unchanged", palette=as_json(palette))
        # All timestamps come from the database clock (NOW(6)), the same clock as the column defaults.
        cur.execute("SELECT DATE_FORMAT(NOW(6), '%Y%m%d%H%i%s%f') AS stamp")      # no args -> no % escaping
        stamp = cur.fetchone()["stamp"]
        cur.execute("UPDATE barcode_inventory SET location_code = %s, timestamp = NOW(6), status = %s WHERE id = %s",
                    (new_location, STATUS_MOVED, palette["id"]))
        cur.execute("INSERT INTO barcode_inventory (palette_id, location_code, product_barcode, artikel, "
                    "artikel_number, timestamp, status) VALUES (%s, %s, %s, '', '', NOW(6), %s)",
                    (f"EMPTY_{stamp}", old_location, EMPTY, STATUS_EMPTY))
        cur.execute("INSERT INTO movement_history (product_barcode, artikel, old_location, new_location, moved_at) "
                    "VALUES (%s, %s, %s, %s, NOW(6))",
                    (palette["product_barcode"], palette["artikel"], old_location, new_location))
        cur.execute(f"SELECT {INVENTORY_COLUMNS} FROM barcode_inventory WHERE id = %s", (palette["id"],))
        moved = cur.fetchone()
    log.info("moved %s from %s to %s", palette_id, old_location, new_location)
    return jsonify(result="moved", old_location=old_location, new_location=new_location, palette=as_json(moved))


if __name__ == "__main__":
    host = os.environ.get("APP_HOST", "127.0.0.1")
    port = int(os.environ.get("APP_PORT", "5000"))
    try:
        s = db_settings()
        log.info("database: %s@%s:%s/%s", s["user"], s["host"], s["port"], s["database"])   # never the password
    except RuntimeError as exc:
        log.warning("%s (the page loads, database calls will fail)", exc)
    app.run(host=host, port=port, debug=False)
