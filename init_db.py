import sqlite3

conn = sqlite3.connect("shop.db")
cur = conn.cursor()

# Customers table
cur.execute("""
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    phone_number TEXT UNIQUE NOT NULL
)
""")

# Shopkeepers table
cur.execute("""
CREATE TABLE IF NOT EXISTS shopkeepers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL,
    shop_name TEXT NOT NULL,
    shop_details TEXT,
    location TEXT
)
""")

# Products table
cur.execute("""
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shopkeeper_id INTEGER,
    product_name TEXT,
    price REAL,
    image_url TEXT,
    description TEXT,
    stock REAL,
    FOREIGN KEY(shopkeeper_id) REFERENCES shopkeepers(id)
)
""")

# Orders table
cur.execute("""
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL,
    shopkeeper_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'Pending',
    comment TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(customer_id) REFERENCES customers(id),
    FOREIGN KEY(shopkeeper_id) REFERENCES shopkeepers(id)
)
""")

# Order items table
cur.execute("""
CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    quantity REAL NOT NULL,
    FOREIGN KEY(order_id) REFERENCES orders(id),
    FOREIGN KEY(product_id) REFERENCES products(id)
)
""")

# Product reviews table
cur.execute("""
CREATE TABLE IF NOT EXISTS product_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    rating INTEGER NOT NULL,
    review_text TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(customer_id) REFERENCES customers(id),
    FOREIGN KEY(product_id) REFERENCES products(id)
)
""")

# Store reviews table
cur.execute("""
CREATE TABLE IF NOT EXISTS store_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL,
    shopkeeper_id INTEGER NOT NULL,
    rating INTEGER NOT NULL,
    review_text TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(customer_id) REFERENCES customers(id),
    FOREIGN KEY(shopkeeper_id) REFERENCES shopkeepers(id)
)
""")

# Add image_path column to product_reviews if missing
cur.execute("PRAGMA table_info(product_reviews)")
product_review_columns = [row[1] for row in cur.fetchall()]
if "image_path" not in product_review_columns:
    cur.execute("ALTER TABLE product_reviews ADD COLUMN image_path TEXT")

# Add image_path column to store_reviews if missing
cur.execute("PRAGMA table_info(store_reviews)")
store_review_columns = [row[1] for row in cur.fetchall()]
if "image_path" not in store_review_columns:
    cur.execute("ALTER TABLE store_reviews ADD COLUMN image_path TEXT")

conn.commit()
conn.close()

print("Database created successfully.")