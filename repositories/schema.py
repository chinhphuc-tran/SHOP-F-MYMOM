"""Lược đồ CSDL. Số tiền lưu bằng số nguyên (đồng) để không sai số."""

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
  full_name TEXT NOT NULL, password_hash TEXT NOT NULL, salt TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('admin','staff')),
  active INTEGER NOT NULL DEFAULT 1, failed_count INTEGER NOT NULL DEFAULT 0,
  locked_until TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS app_settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS api_cache(key TEXT PRIMARY KEY, payload TEXT NOT NULL, fetched_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS drafts(
  user_id INTEGER NOT NULL REFERENCES users(id), kind TEXT NOT NULL,
  payload TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(user_id, kind));
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY, user_id INTEGER, username TEXT NOT NULL, at TEXT NOT NULL,
  action TEXT NOT NULL, entity TEXT NOT NULL, entity_id TEXT, old_value TEXT, new_value TEXT);
CREATE TABLE IF NOT EXISTS attachments(
  id INTEGER PRIMARY KEY, entity TEXT NOT NULL, entity_id TEXT, filename TEXT NOT NULL,
  mime TEXT NOT NULL, data BLOB NOT NULL, note TEXT, user_id INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS categories(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, parent_id INTEGER REFERENCES categories(id));
CREATE UNIQUE INDEX IF NOT EXISTS ux_category ON categories(IFNULL(parent_id,0), name);
CREATE TABLE IF NOT EXISTS products(
  id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL,
  category_id INTEGER REFERENCES categories(id), unit TEXT NOT NULL DEFAULT 'cái',
  cost_price INTEGER NOT NULL CHECK(cost_price>=0),
  retail_price INTEGER NOT NULL CHECK(retail_price>=0),
  wholesale_price INTEGER NOT NULL CHECK(wholesale_price>=0),
  stock INTEGER NOT NULL DEFAULT 0 CHECK(stock>=0),
  min_stock INTEGER NOT NULL DEFAULT 0 CHECK(min_stock>=0),
  search_text TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS customers(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, phone TEXT NOT NULL DEFAULT '',
  address TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '',
  search_text TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE, sale_type TEXT NOT NULL CHECK(sale_type IN ('retail','wholesale')),
  customer_id INTEGER REFERENCES customers(id), subtotal INTEGER NOT NULL, discount INTEGER NOT NULL,
  tax INTEGER NOT NULL, total INTEGER NOT NULL CHECK(total>=0),
  payment_method TEXT NOT NULL CHECK(payment_method IN ('cash','bank','debt')),
  paid INTEGER NOT NULL CHECK(paid>=0),
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','cancelled')),
  invoice_status TEXT NOT NULL DEFAULT 'none' CHECK(invoice_status IN ('none','requested','issued','cancelled')),
  invoice_no TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
  user_id INTEGER NOT NULL REFERENCES users(id), created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS order_items(
  id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  product_id INTEGER NOT NULL REFERENCES products(id), qty INTEGER NOT NULL CHECK(qty>0),
  price INTEGER NOT NULL CHECK(price>=0), cost INTEGER NOT NULL CHECK(cost>=0));
CREATE TABLE IF NOT EXISTS returns(
  id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE, order_id INTEGER NOT NULL REFERENCES orders(id),
  reason TEXT NOT NULL, refund_total INTEGER NOT NULL, debt_offset INTEGER NOT NULL,
  cash_refund INTEGER NOT NULL, tax_refund INTEGER NOT NULL,
  method TEXT NOT NULL CHECK(method IN ('cash','bank')),
  exchange_order_id INTEGER REFERENCES orders(id), user_id INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS return_items(
  id INTEGER PRIMARY KEY, return_id INTEGER NOT NULL REFERENCES returns(id) ON DELETE CASCADE,
  order_item_id INTEGER NOT NULL REFERENCES order_items(id), qty INTEGER NOT NULL CHECK(qty>0),
  refund INTEGER NOT NULL, condition TEXT NOT NULL CHECK(condition IN ('sellable','damaged')));
CREATE TABLE IF NOT EXISTS assets(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, cost INTEGER NOT NULL CHECK(cost>0),
  salvage INTEGER NOT NULL DEFAULT 0 CHECK(salvage>=0), months INTEGER NOT NULL CHECK(months>0),
  start_date TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS depreciation(
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('damaged','expired','shrinkage','asset')),
  product_id INTEGER REFERENCES products(id), asset_id INTEGER REFERENCES assets(id),
  qty INTEGER NOT NULL DEFAULT 1 CHECK(qty>0), amount INTEGER NOT NULL CHECK(amount>=0),
  period TEXT, note TEXT NOT NULL DEFAULT '', return_item_id INTEGER REFERENCES return_items(id),
  user_id INTEGER NOT NULL REFERENCES users(id), at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS ux_asset_period ON depreciation(asset_id, period) WHERE asset_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS stock_ledger(
  id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products(id), amount INTEGER NOT NULL,
  balance_after INTEGER NOT NULL, unit_cost INTEGER NOT NULL, ref_type TEXT NOT NULL, ref_id TEXT,
  note TEXT NOT NULL DEFAULT '', user_id INTEGER NOT NULL REFERENCES users(id), at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cash_ledger(
  id INTEGER PRIMARY KEY, amount INTEGER NOT NULL, method TEXT NOT NULL CHECK(method IN ('cash','bank')),
  category TEXT NOT NULL, ref_type TEXT NOT NULL, ref_id TEXT, customer_id INTEGER REFERENCES customers(id),
  note TEXT NOT NULL DEFAULT '', user_id INTEGER NOT NULL REFERENCES users(id), at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS debt_ledger(
  id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id), amount INTEGER NOT NULL,
  ref_type TEXT NOT NULL, ref_id TEXT, note TEXT NOT NULL DEFAULT '',
  user_id INTEGER NOT NULL REFERENCES users(id), at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS shifts(
  id INTEGER PRIMARY KEY, closed_at TEXT NOT NULL, last_cash_id INTEGER NOT NULL,
  opening INTEGER NOT NULL, expected INTEGER NOT NULL, counted INTEGER NOT NULL,
  note TEXT NOT NULL DEFAULT '', user_id INTEGER NOT NULL REFERENCES users(id));
CREATE INDEX IF NOT EXISTS ix_products_name ON products(name);
CREATE INDEX IF NOT EXISTS ix_orders_created ON orders(created_at);
CREATE INDEX IF NOT EXISTS ix_items_order ON order_items(order_id);
CREATE INDEX IF NOT EXISTS ix_debt_customer ON debt_ledger(customer_id);
CREATE INDEX IF NOT EXISTS ix_stock_product ON stock_ledger(product_id);
"""
