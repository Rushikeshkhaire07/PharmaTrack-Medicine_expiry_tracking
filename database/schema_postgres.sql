-- PharmaTrack PostgreSQL Schema
-- Compatible with Render Managed PostgreSQL, Docker postgres:16-alpine, and Supabase/Neon

CREATE TABLE IF NOT EXISTS users (
  id SERIAL PRIMARY KEY,
  full_name VARCHAR(120) NOT NULL,
  email VARCHAR(180) NOT NULL UNIQUE,
  password_hash VARCHAR(256) NOT NULL,
  role VARCHAR(32) NOT NULL DEFAULT 'household',
  organization_name VARCHAR(160),
  warning_days INTEGER NOT NULL DEFAULT 4,
  email_alerts_enabled BOOLEAN NOT NULL DEFAULT FALSE,
  sms_alerts_enabled BOOLEAN NOT NULL DEFAULT FALSE,
  phone_number VARCHAR(32),
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);

CREATE TABLE IF NOT EXISTS medicines (
  id SERIAL PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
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
  is_disposed BOOLEAN NOT NULL DEFAULT FALSE,
  disposed_at TIMESTAMPTZ,
  disposal_notes VARCHAR(255),
  last_checked_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_medicines_name ON medicines(name);
CREATE INDEX IF NOT EXISTS idx_medicines_batch ON medicines(batch_number);
CREATE INDEX IF NOT EXISTS idx_medicines_exp_date ON medicines(exp_date);
CREATE INDEX IF NOT EXISTS idx_medicines_status ON medicines(status);

CREATE TABLE IF NOT EXISTS alerts (
  id SERIAL PRIMARY KEY,
  medicine_id INTEGER NOT NULL REFERENCES medicines(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  alert_type VARCHAR(32) NOT NULL,
  message VARCHAR(500) NOT NULL,
  channel VARCHAR(32) NOT NULL DEFAULT 'in_app',
  is_read BOOLEAN NOT NULL DEFAULT FALSE,
  is_acknowledged BOOLEAN NOT NULL DEFAULT FALSE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_alerts_type ON alerts(alert_type);
CREATE INDEX IF NOT EXISTS idx_alerts_read ON alerts(is_read);

CREATE TABLE IF NOT EXISTS activity_logs (
  id SERIAL PRIMARY KEY,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  action VARCHAR(64) NOT NULL,
  entity_type VARCHAR(64),
  entity_id INTEGER,
  details VARCHAR(500) NOT NULL,
  ip_address VARCHAR(64),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_logs_action ON activity_logs(action);
CREATE INDEX IF NOT EXISTS idx_logs_created ON activity_logs(created_at);
