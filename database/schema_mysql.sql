-- PharmaTrack MySQL / MariaDB Schema (XAMPP / MySQL Workbench compatible)
-- Aligns with Section 5.1 Database Layer (Fig. 1): User Data, Medicine Master, Batch Details, Expiry Info, Logs & History

CREATE DATABASE IF NOT EXISTS pharmatrack
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE pharmatrack;

CREATE TABLE IF NOT EXISTS users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  full_name VARCHAR(120) NOT NULL,
  email VARCHAR(180) NOT NULL UNIQUE,
  password_hash VARCHAR(256) NOT NULL,
  role VARCHAR(32) NOT NULL DEFAULT 'household',
  organization_name VARCHAR(160) NULL,
  warning_days INT NOT NULL DEFAULT 4,
  email_alerts_enabled TINYINT(1) NOT NULL DEFAULT 0,
  sms_alerts_enabled TINYINT(1) NOT NULL DEFAULT 0,
  phone_number VARCHAR(32) NULL,
  is_active TINYINT(1) NOT NULL DEFAULT 1,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_users_role (role)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS medicines (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  inventory_scope VARCHAR(32) NOT NULL DEFAULT 'household',
  name VARCHAR(160) NOT NULL,
  composition VARCHAR(220) NULL,
  dosage_form VARCHAR(64) NOT NULL DEFAULT 'Tablet',
  category VARCHAR(80) NOT NULL DEFAULT 'Other',
  batch_number VARCHAR(80) NOT NULL,
  quantity INT NOT NULL DEFAULT 1,
  unit VARCHAR(32) NOT NULL DEFAULT 'strips',
  low_stock_threshold INT NULL DEFAULT 5,
  storage_location VARCHAR(120) NULL,
  barcode_value VARCHAR(120) NULL,
  notes TEXT NULL,
  mfg_date DATE NOT NULL,
  exp_date DATE NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'Safe',
  remaining_days INT NOT NULL DEFAULT 0,
  is_disposed TINYINT(1) NOT NULL DEFAULT 0,
  disposed_at DATETIME NULL,
  disposal_notes VARCHAR(255) NULL,
  last_checked_at DATETIME NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  CONSTRAINT fk_medicines_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  INDEX idx_medicines_name (name),
  INDEX idx_medicines_batch (batch_number),
  INDEX idx_medicines_exp_date (exp_date),
  INDEX idx_medicines_status (status),
  INDEX idx_medicines_scope (inventory_scope)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS alerts (
  id INT AUTO_INCREMENT PRIMARY KEY,
  medicine_id INT NOT NULL,
  user_id INT NOT NULL,
  alert_type VARCHAR(32) NOT NULL,
  message VARCHAR(500) NOT NULL,
  channel VARCHAR(32) NOT NULL DEFAULT 'in_app',
  is_read TINYINT(1) NOT NULL DEFAULT 0,
  is_acknowledged TINYINT(1) NOT NULL DEFAULT 0,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  CONSTRAINT fk_alerts_medicine FOREIGN KEY (medicine_id) REFERENCES medicines(id) ON DELETE CASCADE,
  CONSTRAINT fk_alerts_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  INDEX idx_alerts_type (alert_type),
  INDEX idx_alerts_read (is_read)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS activity_logs (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NULL,
  action VARCHAR(64) NOT NULL,
  entity_type VARCHAR(64) NULL,
  entity_id INT NULL,
  details VARCHAR(500) NOT NULL,
  ip_address VARCHAR(64) NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_logs_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL,
  INDEX idx_logs_action (action),
  INDEX idx_logs_created (created_at)
) ENGINE=InnoDB;
