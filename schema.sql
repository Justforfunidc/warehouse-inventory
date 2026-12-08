-- Warehouse inventory schema (MySQL 8). Run once:  mysql -u <admin user> -p < schema.sql
-- Column names are the canonical English names from barcode_inventory; no mixed German/English columns.

CREATE DATABASE IF NOT EXISTS barcode_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE barcode_db;

-- One row per pallet, plus one row per emptied bin (palette_id EMPTY_<timestamp>, product_barcode 'EMPTY').
CREATE TABLE IF NOT EXISTS barcode_inventory (
    id              INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    palette_id      VARCHAR(80)   NOT NULL,                 -- PAL<product barcode> or EMPTY_<timestamp>
    location_code   CHAR(4)       NOT NULL,                 -- e.g. A01H (area, position 01-05, level H/L)
    product_barcode VARCHAR(64)   NOT NULL,                 -- 'EMPTY' = the bin has no product
    artikel         VARCHAR(255)  NOT NULL DEFAULT '',
    artikel_number  VARCHAR(64)   NOT NULL DEFAULT '',
    timestamp       DATETIME(6)   NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    status          VARCHAR(16)   NOT NULL,                 -- IN_STOCK, MOVED or EMPTY
    PRIMARY KEY (id),
    UNIQUE KEY uq_palette_id (palette_id),                  -- the operator's choice must identify exactly one pallet
    KEY idx_product_barcode (product_barcode),
    KEY idx_location_code (location_code),
    KEY idx_timestamp (timestamp)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- One row per pallet move.
CREATE TABLE IF NOT EXISTS movement_history (
    id              INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    product_barcode VARCHAR(64)   NOT NULL,
    artikel         VARCHAR(255)  NOT NULL DEFAULT '',
    old_location    CHAR(4)       NOT NULL,
    new_location    CHAR(4)       NOT NULL,
    moved_at        DATETIME(6)   NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (id),
    KEY idx_moved_at (moved_at),
    KEY idx_history_barcode (product_barcode)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
