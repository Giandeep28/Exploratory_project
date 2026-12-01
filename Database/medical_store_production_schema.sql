-- Production schema for Shayam Medical Store (reconciled with Alembic head 0014_bill_returns).
-- Single source of truth: run `alembic upgrade head` on an empty database rather than loading this snapshot and replaying migrations.
-- This is the production structure only; the teacher demonstration dataset is separate.
-- Product identity is stored once in medicines; each batch is one row in inventory.
-- The website updates medicines, inventory, bills, and bill_items through the API.
-- No stock triggers are used: the backend deducts stock and saves each bill atomically.

CREATE DATABASE IF NOT EXISTS shree_shyam_medical_store
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE shree_shyam_medical_store;

CREATE TABLE IF NOT EXISTS medicines (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(180) NOT NULL,
    brand_name VARCHAR(150) NULL,
    generic_salt VARCHAR(255) NULL,
    power_or_volume VARCHAR(50) NULL,
    category VARCHAR(100) NULL,
    barcode VARCHAR(80) NULL,
    company VARCHAR(180) NULL COMMENT 'Manufacturer/company, not the medicine name',
    price DECIMAL(10,2) NOT NULL DEFAULT 0.00,
    threshold_qty INT NOT NULL DEFAULT 10,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT uq_medicines_name UNIQUE (name),
    CONSTRAINT uq_medicines_barcode UNIQUE (barcode),
    CONSTRAINT ck_medicines_threshold CHECK (threshold_qty >= 0)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS suppliers (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(180) NOT NULL,
    phone VARCHAR(40) NULL,
    email VARCHAR(180) NULL,
    CONSTRAINT uq_suppliers_name UNIQUE (name)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS users (
    id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(100) NOT NULL,
    password_hash VARCHAR(200) NOT NULL,
    role VARCHAR(20) NOT NULL DEFAULT 'user',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    auth_version INT NOT NULL DEFAULT 0,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_users_username UNIQUE (username),
    INDEX ix_users_username (username)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS password_reset_challenges (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    code_hash VARCHAR(64) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at DATETIME NOT NULL,
    consumed_at DATETIME NULL,
    attempt_count INT NOT NULL DEFAULT 0,
    sent_at DATETIME NOT NULL,
    send_window_started_at DATETIME NOT NULL,
    send_count INT NOT NULL DEFAULT 1,
    CONSTRAINT uq_password_reset_user UNIQUE (user_id),
    CONSTRAINT fk_password_reset_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    INDEX ix_password_reset_challenges_user_id (user_id)
) ENGINE=InnoDB;

-- One row per medicine batch. Repeated batches do not duplicate the medicine catalog.
CREATE TABLE IF NOT EXISTS inventory (
    id INT AUTO_INCREMENT PRIMARY KEY,
    medicine_id INT NOT NULL,
    supplier_id INT NULL,
    batch_no VARCHAR(80) NOT NULL,
    manufacturing_date DATE NULL,
    expiry_date DATE NOT NULL,
    quantity INT NOT NULL,
    hsn VARCHAR(20) NULL,
    o_mrp DECIMAL(10,2) NULL,
    mrp DECIMAL(10,2) NULL,
    rate DECIMAL(10,2) NULL,
    sgst_percent DECIMAL(5,2) NOT NULL DEFAULT 0.00,
    cgst_percent DECIMAL(5,2) NOT NULL DEFAULT 0.00,
    shelf_section VARCHAR(100) NULL,
    received_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_inventory_medicine_batch UNIQUE (medicine_id, batch_no),
    CONSTRAINT ck_inventory_quantity CHECK (quantity >= 0),
    CONSTRAINT ck_inventory_tax CHECK (sgst_percent >= 0 AND cgst_percent >= 0),
    CONSTRAINT fk_inventory_medicine FOREIGN KEY (medicine_id) REFERENCES medicines(id) ON DELETE RESTRICT,
    CONSTRAINT fk_inventory_supplier FOREIGN KEY (supplier_id) REFERENCES suppliers(id) ON DELETE SET NULL,
    INDEX ix_inventory_medicine_id (medicine_id),
    INDEX ix_inventory_expiry_date (expiry_date)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS bills (
    id INT AUTO_INCREMENT PRIMARY KEY,
    invoice_no VARCHAR(40) NOT NULL,
    seller_name VARCHAR(180) NULL,
    seller_address VARCHAR(255) NULL,
    seller_phone VARCHAR(80) NULL,
    seller_dl_numbers VARCHAR(160) NULL,
    pharmacist_name VARCHAR(120) NULL,
    pharmacist_qualification VARCHAR(80) NULL,
    bill_date DATE NOT NULL,
    cases INT NOT NULL DEFAULT 0,
    subtotal DECIMAL(12,2) NOT NULL DEFAULT 0.00,
    total_discount DECIMAL(12,2) NOT NULL DEFAULT 0.00,
    sgst_payable DECIMAL(12,2) NOT NULL DEFAULT 0.00,
    cgst_payable DECIMAL(12,2) NOT NULL DEFAULT 0.00,
    cr_dr_note DECIMAL(12,2) NOT NULL DEFAULT 0.00,
    grand_total DECIMAL(12,2) NOT NULL DEFAULT 0.00,
    payment_method VARCHAR(20) NOT NULL DEFAULT 'cash',
    status VARCHAR(20) NOT NULL DEFAULT 'completed',
    void_reason VARCHAR(255) NULL,
    voided_at DATETIME NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_bills_invoice_no UNIQUE (invoice_no),
    INDEX ix_bills_created_at (created_at)
) ENGINE=InnoDB;

-- Item names and prices are snapshots so printed/reopened invoices remain unchanged.
CREATE TABLE IF NOT EXISTS bill_items (
    id INT AUTO_INCREMENT PRIMARY KEY,
    bill_id INT NOT NULL,
    sno INT NOT NULL,
    batch_id INT NOT NULL,
    product_name VARCHAR(180) NOT NULL,
    o_mrp DECIMAL(10,2) NOT NULL DEFAULT 0.00,
    hsn VARCHAR(20) NOT NULL DEFAULT '',
    batch_no VARCHAR(80) NOT NULL,
    exp_date VARCHAR(10) NOT NULL,
    qty INT NOT NULL,
    free_qty INT NOT NULL DEFAULT 0,
    mrp DECIMAL(10,2) NOT NULL,
    rate DECIMAL(10,2) NOT NULL,
    dis_percent DECIMAL(5,2) NOT NULL DEFAULT 0.00,
    sgst_percent DECIMAL(5,2) NOT NULL DEFAULT 0.00,
    cgst_percent DECIMAL(5,2) NOT NULL DEFAULT 0.00,
    amount DECIMAL(12,2) NOT NULL,
    CONSTRAINT uq_bill_line_number UNIQUE (bill_id, sno),
    CONSTRAINT ck_bill_item_quantities CHECK (qty > 0 AND free_qty >= 0),
    CONSTRAINT ck_bill_item_discount CHECK (dis_percent >= 0 AND dis_percent <= 100),
    CONSTRAINT fk_bill_items_bill FOREIGN KEY (bill_id) REFERENCES bills(id) ON DELETE CASCADE,
    CONSTRAINT fk_bill_items_inventory FOREIGN KEY (batch_id) REFERENCES inventory(id) ON DELETE RESTRICT,
    INDEX ix_bill_items_bill_id (bill_id),
    INDEX ix_bill_items_batch_id (batch_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS bill_returns (
    id INT AUTO_INCREMENT PRIMARY KEY,
    bill_id INT NOT NULL,
    reason VARCHAR(255) NOT NULL,
    refund_amount DECIMAL(12,2) NOT NULL DEFAULT 0.00,
    user_id INT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_bill_returns_bill FOREIGN KEY (bill_id) REFERENCES bills(id) ON DELETE CASCADE,
    CONSTRAINT fk_bill_returns_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL,
    INDEX ix_bill_returns_bill_id (bill_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS bill_return_items (
    id INT AUTO_INCREMENT PRIMARY KEY,
    return_id INT NOT NULL,
    bill_item_id INT NOT NULL,
    batch_id INT NOT NULL,
    qty INT NOT NULL,
    refund_amount DECIMAL(12,2) NOT NULL,
    CONSTRAINT ck_bill_return_item_qty CHECK (qty > 0),
    CONSTRAINT fk_bill_return_items_return FOREIGN KEY (return_id) REFERENCES bill_returns(id) ON DELETE CASCADE,
    CONSTRAINT fk_bill_return_items_bill_item FOREIGN KEY (bill_item_id) REFERENCES bill_items(id) ON DELETE RESTRICT,
    CONSTRAINT fk_bill_return_items_batch FOREIGN KEY (batch_id) REFERENCES inventory(id) ON DELETE RESTRICT,
    INDEX ix_bill_return_items_return_id (return_id),
    INDEX ix_bill_return_items_bill_item_id (bill_item_id),
    INDEX ix_bill_return_items_batch_id (batch_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS stock_notifications (
    id INT AUTO_INCREMENT PRIMARY KEY,
    batch_id INT NOT NULL,
    product_name VARCHAR(180) NOT NULL,
    batch_no VARCHAR(80) NOT NULL,
    remaining_qty INT NOT NULL,
    threshold_qty INT NOT NULL,
    message VARCHAR(255) NOT NULL,
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_stock_notifications_inventory FOREIGN KEY (batch_id) REFERENCES inventory(id) ON DELETE CASCADE,
    INDEX ix_stock_notifications_batch_id (batch_id)
) ENGINE=InnoDB;

-- Auditable stock changes; quantities are signed deltas (positive in, negative out).
CREATE TABLE IF NOT EXISTS stock_movements (
    id INT AUTO_INCREMENT PRIMARY KEY,
    batch_id INT NOT NULL,
    movement_type VARCHAR(30) NOT NULL,
    quantity_delta INT NOT NULL,
    reason VARCHAR(255) NOT NULL,
    reference VARCHAR(80) NULL,
    user_id INT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_stock_movements_inventory FOREIGN KEY (batch_id) REFERENCES inventory(id) ON DELETE RESTRICT,
    CONSTRAINT fk_stock_movements_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL,
    INDEX ix_stock_movements_batch_id (batch_id),
    INDEX ix_stock_movements_created_at (created_at)
) ENGINE=InnoDB;

-- Successful SNS sends only, so scheduled expiry summaries are not repeated after API restarts.
CREATE TABLE IF NOT EXISTS sns_dispatches (
    id INT AUTO_INCREMENT PRIMARY KEY,
    event_key VARCHAR(140) NOT NULL,
    event_type VARCHAR(40) NOT NULL,
    sent_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_sns_dispatch_event_key UNIQUE (event_key)
) ENGINE=InnoDB;

-- Source purchase-document extraction is optional and separate from live stock receipts.
CREATE TABLE IF NOT EXISTS extracted_products (
    id INT AUTO_INCREMENT PRIMARY KEY,
    canonical_name VARCHAR(255) NOT NULL,
    normalized_name VARCHAR(255) NOT NULL,
    category VARCHAR(40) NOT NULL DEFAULT 'unclassified',
    CONSTRAINT uq_extracted_products_normalized UNIQUE (normalized_name),
    UNIQUE INDEX ix_extracted_products_canonical_name (canonical_name)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS source_documents (
    id INT AUTO_INCREMENT PRIMARY KEY,
    document_type VARCHAR(30) NOT NULL DEFAULT 'supplier_invoice',
    supplier_name VARCHAR(180) NOT NULL,
    document_number VARCHAR(80) NOT NULL,
    document_date DATE NULL,
    source_filename VARCHAR(255) NULL,
    UNIQUE INDEX ix_source_documents_document_number (document_number),
    INDEX ix_source_documents_document_date (document_date)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS source_document_items (
    id INT AUTO_INCREMENT PRIMARY KEY,
    document_id INT NOT NULL,
    line_number INT NOT NULL,
    product_id INT NOT NULL,
    quantity INT NOT NULL,
    pack_description VARCHAR(100) NULL,
    batch_no VARCHAR(80) NULL,
    expiry_text VARCHAR(30) NULL,
    mrp DECIMAL(10,2) NULL,
    unit_rate DECIMAL(10,2) NULL,
    line_total DECIMAL(12,2) NULL,
    transcription_note TEXT NULL,
    CONSTRAINT uq_source_item_line UNIQUE (document_id, line_number),
    CONSTRAINT fk_source_item_document FOREIGN KEY (document_id) REFERENCES source_documents(id) ON DELETE CASCADE,
    CONSTRAINT fk_source_item_product FOREIGN KEY (product_id) REFERENCES extracted_products(id),
    INDEX ix_source_document_items_document_id (document_id),
    INDEX ix_source_document_items_product_id (product_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS shelf_photo_observations (
    id INT AUTO_INCREMENT PRIMARY KEY,
    product_id INT NOT NULL,
    source_filename VARCHAR(255) NOT NULL,
    quantity INT NULL COMMENT 'NULL when a photo does not support a reliable count',
    observation_note TEXT NULL,
    CONSTRAINT uq_shelf_product_photo UNIQUE (product_id, source_filename),
    CONSTRAINT fk_shelf_observation_product FOREIGN KEY (product_id) REFERENCES extracted_products(id) ON DELETE CASCADE,
    INDEX ix_shelf_photo_observations_product_id (product_id)
) ENGINE=InnoDB;

-- Convenience read view exposing the original production inventory fields without duplicating product data.
CREATE OR REPLACE VIEW inventory_details AS
SELECT i.id AS item_id, m.name AS item_name, m.brand_name, m.generic_salt,
       m.power_or_volume, m.category, i.batch_no, i.expiry_date,
       m.price AS unit_price, i.quantity, m.threshold_qty AS low_stock_alert,
       i.shelf_section, m.created_at, m.updated_at, i.hsn, i.o_mrp, i.mrp, i.rate,
       i.sgst_percent, i.cgst_percent
FROM inventory i JOIN medicines m ON m.id = i.medicine_id;
