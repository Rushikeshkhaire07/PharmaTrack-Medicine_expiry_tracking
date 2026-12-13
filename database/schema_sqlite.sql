-- PharmaTrack SQLite Schema (matches instance/pharmatrack.db)

CREATE TABLE IF NOT EXISTS users (
  id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
  full_name VARCHAR(120) NOT NULL,
  email VARCHAR(180) NOT NULL UNIQUE,
  password_hash VARCHAR(256) NOT NULL,
  role VARCHAR(32) NOT NULL DEFAULT 'household',
  organization_name VARCHAR(160),
  warning_days INTEGER NOT NULL DEFAULT 4,
  email_alerts_enabled BOOLEAN NOT NULL DEFAULT 0,
  sms_alerts_enabled BOOLEAN NOT NULL DEFAULT 0,
  phone_number VARCHAR(32),
  is_active BOOLEAN NOT NULL DEFAULT 1,
  created_at DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS medicines (
  id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  inventory_scope VARCHAR(32) NOT NULL DEFAULT 'household',
  name VARCHAR(160) NOT NULL,
  composition VARCHAR(220),
  dosage_form VARCHAR(64) NOT NULL DEFAULT 'Tablet',
  category VARCHAR(80) NOT NULL DEFAULT 'Other',
  batch_number VARCHAR(80) NOT NULL,
  quantity INTEGER NOT NULL DEFAULT 1,
  unit VARCHAR(32) NOT NULL DEFAULT 'strips',
  low_stock_threshold INTEGER DEFAULT 5,
  storage_location VARCHAR(120),
  barcode_value VARCHAR(120),
  notes TEXT,
  mfg_date DATE NOT NULL,
  exp_date DATE NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'Safe',
  remaining_days INTEGER NOT NULL DEFAULT 0,
  is_disposed BOOLEAN NOT NULL DEFAULT 0,
  disposed_at DATETIME,
  disposal_notes VARCHAR(255),
  last_checked_at DATETIME,
  created_at DATETIME NOT NULL,
  updated_at DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
  medicine_id INTEGER NOT NULL REFERENCES medicines(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  alert_type VARCHAR(32) NOT NULL,
  message VARCHAR(500) NOT NULL,
  channel VARCHAR(32) NOT NULL DEFAULT 'in_app',
  is_read BOOLEAN NOT NULL DEFAULT 0,
  is_acknowledged BOOLEAN NOT NULL DEFAULT 0,
  created_at DATETIME NOT NULL,
  updated_at DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS activity_logs (
  id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER REFERENCES users(id),
  action VARCHAR(64) NOT NULL,
  entity_type VARCHAR(64),
  entity_id INTEGER,
  details VARCHAR(500) NOT NULL,
  ip_address VARCHAR(64),
  created_at DATETIME NOT NULL
);
