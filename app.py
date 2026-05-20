import os
import uuid
from flask import Flask, render_template, request, redirect, url_for, session, jsonify, flash
from werkzeug.utils import secure_filename
from database import get_connection

app = Flask(__name__)
app.secret_key = "preorder_secret_key"

UPLOAD_FOLDER = os.path.join("static", "review_uploads")
ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


def allowed_review_image(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_IMAGE_EXTENSIONS


def save_review_image(image_file):
    if not image_file or image_file.filename.strip() == "":
        return None

    if not allowed_review_image(image_file.filename):
        return None

    original_name = secure_filename(image_file.filename)
    ext = original_name.rsplit(".", 1)[1].lower()
    unique_name = f"{uuid.uuid4().hex}.{ext}"

    save_path = os.path.join(app.config["UPLOAD_FOLDER"], unique_name)
    image_file.save(save_path)

    return f"review_uploads/{unique_name}"

def get_cart():
    cart = session.get("cart")

    if not cart or not isinstance(cart, dict):
        cart = {"shop_id": None, "items": {}}

    if "items" not in cart:
        cart["items"] = {}

    return cart


def save_cart(cart):
    session["cart"] = cart
    session.modified = True

@app.route("/")
def home():
    return render_template("home.html", active_tab="customer_login", message=None)


@app.route("/customer_register", methods=["GET", "POST"])
def customer_register():
    if request.method == "GET":
        return render_template("home.html", active_tab="customer_register", message=None)

    name = request.form["name"]
    phone_number = request.form["phone_number"]

    conn = get_connection()
    cur = conn.cursor()

    try:
        cur.execute(
            "INSERT INTO customers (name, phone_number) VALUES (?, ?)",
            (name, phone_number)
        )
        conn.commit()
        message = "Customer registered successfully. Please log in."
        active_tab = "customer_login"
    except Exception as e:
        message = f"Error: {e}"
        active_tab = "customer_register"

    conn.close()
    return render_template("home.html", active_tab=active_tab, message=message)


@app.route("/customer_login", methods=["GET", "POST"])
def customer_login():
    if request.method == "GET":
        return render_template("home.html", active_tab="customer_login", message=None)

    name = request.form["name"]
    phone_number = request.form["phone_number"]

    conn = get_connection()
    cur = conn.cursor()

    cur.execute(
        "SELECT * FROM customers WHERE name = ? AND phone_number = ?",
        (name, phone_number)
    )
    customer = cur.fetchone()
    conn.close()

    if customer:
        session["customer_id"] = customer["id"]
        session["customer_name"] = customer["name"]
        return redirect(url_for("choose_location"))
    else:
        return render_template(
            "home.html",
            active_tab="customer_login",
            message="Invalid customer credentials."
        )


@app.route("/choose_location", methods=["GET", "POST"])
def choose_location():
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    if request.method == "POST":
        location = request.form["location"]
        session["selected_location"] = location
        return redirect(url_for("shop_list"))

    return render_template("choose_location.html")


@app.route("/shops")
def shop_list():
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    selected_location = session.get("selected_location", "")
    search = request.args.get("search", "").strip()
    location = request.args.get("location", "").strip()

    if not location:
        location = selected_location

    conn = get_connection()
    cur = conn.cursor()

    query = "SELECT * FROM shopkeepers"
    conditions = []
    params = []

    if location:
        conditions.append("location = ?")
        params.append(location)

    if search:
        conditions.append("shop_name LIKE ?")
        params.append(f"%{search}%")

    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    query += " ORDER BY shop_name"

    cur.execute(query, params)
    shops = cur.fetchall()
    conn.close()

    return render_template(
        "shop_list.html",
        shops=shops,
        location=location,
        selected_location=selected_location,
        search=search
    )


@app.route("/shop/<int:shop_id>")
def view_shop_products(shop_id):
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    conn = get_connection()
    cur = conn.cursor()

    cur.execute("SELECT * FROM shopkeepers WHERE id = ?", (shop_id,))
    shop = cur.fetchone()

    if not shop:
        conn.close()
        return redirect(url_for("shop_list"))

    cur.execute("""
        SELECT
            p.*,
            COALESCE(ROUND(AVG(pr.rating), 1), 0) AS avg_rating,
            COUNT(pr.id) AS review_count
        FROM products p
        LEFT JOIN product_reviews pr ON p.id = pr.product_id
        WHERE p.shopkeeper_id = ?
        GROUP BY p.id
        ORDER BY p.id DESC
    """, (shop_id,))
    products = cur.fetchall()

    cur.execute("""
        SELECT
            COALESCE(ROUND(AVG(rating), 1), 0) AS avg_rating,
            COUNT(*) AS review_count
        FROM store_reviews
        WHERE shopkeeper_id = ?
    """, (shop_id,))
    store_rating = cur.fetchone()

    cur.execute("""
        SELECT
            pr.*,
            c.name AS customer_name
        FROM product_reviews pr
        JOIN customers c ON pr.customer_id = c.id
        JOIN products p ON pr.product_id = p.id
        WHERE p.shopkeeper_id = ?
        ORDER BY pr.id DESC
    """, (shop_id,))
    all_product_reviews = cur.fetchall()

    product_reviews_map = {}
    for review in all_product_reviews:
        product_id = review["product_id"]
        if product_id not in product_reviews_map:
            product_reviews_map[product_id] = []
        product_reviews_map[product_id].append(review)

    cur.execute("""
        SELECT
            sr.*,
            c.name AS customer_name
        FROM store_reviews sr
        JOIN customers c ON sr.customer_id = c.id
        WHERE sr.shopkeeper_id = ?
        ORDER BY sr.id DESC
    """, (shop_id,))
    store_reviews = cur.fetchall()

    cur.execute("""
        SELECT DISTINCT oi.product_id
        FROM orders o
        JOIN order_items oi ON o.id = oi.order_id
        WHERE o.customer_id = ?
          AND o.shopkeeper_id = ?
          AND o.status = 'Completed'
    """, (session["customer_id"], shop_id))
    completed_product_ids = {row["product_id"] for row in cur.fetchall()}

    cur.execute("""
        SELECT pr.product_id
        FROM product_reviews pr
        JOIN products p ON pr.product_id = p.id
        WHERE pr.customer_id = ?
          AND p.shopkeeper_id = ?
    """, (session["customer_id"], shop_id))
    reviewed_product_ids = {row["product_id"] for row in cur.fetchall()}

    cur.execute("""
        SELECT 1
        FROM orders
        WHERE customer_id = ?
          AND shopkeeper_id = ?
          AND status = 'Completed'
        LIMIT 1
    """, (session["customer_id"], shop_id))
    can_review_store = cur.fetchone() is not None

    cur.execute("""
        SELECT 1
        FROM store_reviews
        WHERE customer_id = ?
          AND shopkeeper_id = ?
        LIMIT 1
    """, (session["customer_id"], shop_id))
    already_reviewed_store = cur.fetchone() is not None

    conn.close()

    return render_template(
        "product_list.html",
        shop=shop,
        products=products,
        store_rating=store_rating,
        product_reviews_map=product_reviews_map,
        store_reviews=store_reviews,
        completed_product_ids=completed_product_ids,
        reviewed_product_ids=reviewed_product_ids,
        can_review_store=can_review_store,
        already_reviewed_store=already_reviewed_store
    )

@app.route("/place-order/<int:shop_id>", methods=["POST"])
def place_order(shop_id):
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    comment = request.form.get("comment", "").strip()
    product_ids = request.form.getlist("product_id")
    quantities = request.form.getlist("quantity")

    valid_items = []

    for product_id, quantity in zip(product_ids, quantities):
        quantity = quantity.strip()
        if quantity:
            try:
                qty_value = float(quantity)
                if qty_value > 0:
                    valid_items.append((int(product_id), qty_value))
            except ValueError:
                pass

    if not valid_items:
        flash("Please enter at least one valid quantity before placing the preorder.", "error")
        return redirect(url_for("view_shop_products", shop_id=shop_id))

    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        INSERT INTO orders (customer_id, shopkeeper_id, status, comment)
        VALUES (?, ?, ?, ?)
    """, (
        session["customer_id"],
        shop_id,
        "Pending",
        comment
    ))

    order_id = cur.lastrowid

    for product_id, qty_value in valid_items:
        cur.execute("""
            INSERT INTO order_items (order_id, product_id, quantity)
            VALUES (?, ?, ?)
        """, (order_id, product_id, qty_value))

    conn.commit()
    conn.close()

    flash("Preorder placed successfully. You can track it in My Orders.", "success")
    return redirect(url_for("customer_orders"))


@app.route("/customer-orders")
def customer_orders():
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    search = request.args.get("search", "").strip()
    status = request.args.get("status", "").strip()

    conn = get_connection()
    cur = conn.cursor()

    query = """
        SELECT orders.*, shopkeepers.shop_name
        FROM orders
        JOIN shopkeepers ON orders.shopkeeper_id = shopkeepers.id
        WHERE orders.customer_id = ?
    """
    params = [session["customer_id"]]

    if search:
        query += " AND shopkeepers.shop_name LIKE ?"
        params.append(f"%{search}%")

    if status:
        query += " AND orders.status = ?"
        params.append(status)

    query += " ORDER BY orders.id DESC"

    cur.execute(query, params)
    orders = cur.fetchall()

    full_orders = []

    for order in orders:
        cur.execute("""
            SELECT products.product_name, order_items.quantity
            FROM order_items
            JOIN products ON order_items.product_id = products.id
            WHERE order_items.order_id = ?
        """, (order["id"],))
        order_items = cur.fetchall()

        full_orders.append({
            "order": order,
            "order_items": order_items
        })

    conn.close()

    return render_template(
        "customer_orders.html",
        full_orders=full_orders,
        search=search,
        status=status
    )


@app.route("/cancel-order/<int:order_id>", methods=["POST"])
def cancel_order(order_id):
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        UPDATE orders
        SET status = ?
        WHERE id = ? AND customer_id = ? AND status = 'Pending'
    """, ("Cancelled by Customer", order_id, session["customer_id"]))

    conn.commit()
    conn.close()

    return redirect(url_for("customer_orders"))


@app.route("/customer_dashboard")
def customer_dashboard():
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    return render_template(
        "customer_dashboard.html",
        customer_name=session["customer_name"]
    )


@app.route("/shopkeeper_register", methods=["GET", "POST"])
def shopkeeper_register():
    if request.method == "GET":
        return render_template("home.html", active_tab="shopkeeper_register", message=None)

    username = request.form["username"]
    password = request.form["password"]
    shop_name = request.form["shop_name"]
    shop_details = request.form["shop_details"]
    location = request.form["location"]

    conn = get_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            INSERT INTO shopkeepers
            (username, password, shop_name, shop_details, location)
            VALUES (?, ?, ?, ?, ?)
        """, (username, password, shop_name, shop_details, location))
        conn.commit()
        message = "Shopkeeper registered successfully. Please log in."
        active_tab = "shopkeeper_login"
    except Exception as e:
        message = f"Error: {e}"
        active_tab = "shopkeeper_register"

    conn.close()
    return render_template("home.html", active_tab=active_tab, message=message)


@app.route("/shopkeeper_login", methods=["GET", "POST"])
def shopkeeper_login():
    if request.method == "GET":
        return render_template("home.html", active_tab="shopkeeper_login", message=None)

    username = request.form["username"]
    password = request.form["password"]

    conn = get_connection()
    cur = conn.cursor()

    cur.execute(
        "SELECT * FROM shopkeepers WHERE username = ? AND password = ?",
        (username, password)
    )
    shopkeeper = cur.fetchone()
    conn.close()

    if shopkeeper:
        session["shopkeeper_id"] = shopkeeper["id"]
        session["shop_name"] = shopkeeper["shop_name"]
        return redirect(url_for("shopkeeper_dashboard"))
    else:
        return render_template(
            "home.html",
            active_tab="shopkeeper_login",
            message="Invalid shopkeeper credentials."
        )


@app.route("/shopkeeper_dashboard")
def shopkeeper_dashboard():
    if "shopkeeper_id" not in session:
        return redirect(url_for("shopkeeper_login"))

    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT
            p.id,
            p.shopkeeper_id,
            p.product_name,
            p.price,
            p.image_url,
            p.description,
            p.stock,
            COALESCE(ROUND(AVG(pr.rating), 1), 0) AS avg_rating,
            COUNT(pr.id) AS review_count
        FROM products p
        LEFT JOIN product_reviews pr ON p.id = pr.product_id
        WHERE p.shopkeeper_id = ?
        GROUP BY
            p.id, p.shopkeeper_id, p.product_name, p.price,
            p.image_url, p.description, p.stock
        ORDER BY p.id DESC
    """, (session["shopkeeper_id"],))
    products = cur.fetchall()

    conn.close()

    return render_template(
        "shopkeeper_dashboard.html",
        shop_name=session["shop_name"],
        products=products
    )


@app.route("/add_product", methods=["GET", "POST"])
def add_product():
    if "shopkeeper_id" not in session:
        return redirect(url_for("shopkeeper_login"))

    if request.method == "POST":
        product_name = request.form["product_name"]
        price = request.form["price"]
        image_url = request.form["image_url"]
        description = request.form["description"]
        stock = request.form["stock"]

        conn = get_connection()
        cur = conn.cursor()

        cur.execute("""
            INSERT INTO products
            (shopkeeper_id, product_name, price, image_url, description, stock)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            session["shopkeeper_id"],
            product_name,
            price,
            image_url,
            description,
            stock
        ))

        conn.commit()
        conn.close()

        return redirect(url_for("shopkeeper_dashboard"))

    return render_template("add_product.html")


@app.route("/edit_product/<int:product_id>", methods=["GET", "POST"])
def edit_product(product_id):
    if "shopkeeper_id" not in session:
        return redirect(url_for("shopkeeper_login"))

    conn = get_connection()
    cur = conn.cursor()

    if request.method == "POST":
        product_name = request.form["product_name"]
        price = request.form["price"]
        image_url = request.form["image_url"]
        description = request.form["description"]
        stock = request.form["stock"]

        cur.execute("""
            UPDATE products
            SET product_name = ?, price = ?, image_url = ?, description = ?, stock = ?
            WHERE id = ? AND shopkeeper_id = ?
        """, (
            product_name,
            price,
            image_url,
            description,
            stock,
            product_id,
            session["shopkeeper_id"]
        ))

        conn.commit()
        conn.close()

        return redirect(url_for("shopkeeper_dashboard"))

    cur.execute(
        "SELECT * FROM products WHERE id = ? AND shopkeeper_id = ?",
        (product_id, session["shopkeeper_id"])
    )
    product = cur.fetchone()
    conn.close()

    if not product:
        return redirect(url_for("shopkeeper_dashboard"))

    return render_template("edit_product.html", product=product)


@app.route("/delete_product/<int:product_id>")
def delete_product(product_id):
    if "shopkeeper_id" not in session:
        return redirect(url_for("shopkeeper_login"))

    conn = get_connection()
    cur = conn.cursor()

    cur.execute(
        "DELETE FROM products WHERE id = ? AND shopkeeper_id = ?",
        (product_id, session["shopkeeper_id"])
    )

    conn.commit()
    conn.close()

    return redirect(url_for("shopkeeper_dashboard"))


@app.route("/shopkeeper-orders")
def shopkeeper_orders():
    if "shopkeeper_id" not in session:
        return redirect(url_for("shopkeeper_login"))

    search = request.args.get("search", "").strip()
    status = request.args.get("status", "").strip()

    conn = get_connection()
    cur = conn.cursor()

    query = """
        SELECT orders.*, customers.name AS customer_name
        FROM orders
        JOIN customers ON orders.customer_id = customers.id
        WHERE orders.shopkeeper_id = ?
    """
    params = [session["shopkeeper_id"]]

    if search:
        query += " AND customers.name LIKE ?"
        params.append(f"%{search}%")

    if status:
        query += " AND orders.status = ?"
        params.append(status)

    query += " ORDER BY orders.id DESC"

    cur.execute(query, params)
    orders = cur.fetchall()

    full_orders = []

    for order in orders:
        cur.execute("""
            SELECT products.product_name, order_items.quantity
            FROM order_items
            JOIN products ON order_items.product_id = products.id
            WHERE order_items.order_id = ?
        """, (order["id"],))
        order_items = cur.fetchall()

        full_orders.append({
            "order": order,
            "order_items": order_items
        })

    conn.close()

    return render_template(
        "shopkeeper_orders.html",
        full_orders=full_orders,
        shop_name=session["shop_name"],
        search=search,
        status=status
    )

@app.route("/update-order-status/<int:order_id>", methods=["POST"])
def update_order_status(order_id):
    if "shopkeeper_id" not in session:
        return redirect(url_for("shopkeeper_login"))

    new_status = request.form.get("status", "").strip()

    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT id, shopkeeper_id, status
        FROM orders
        WHERE id = ?
    """, (order_id,))
    order = cur.fetchone()

    if not order:
        conn.close()
        return redirect(url_for("shopkeeper_orders"))

    if order["shopkeeper_id"] != session["shopkeeper_id"]:
        conn.close()
        return redirect(url_for("shopkeeper_orders"))

    current_status = order["status"]

    allowed = False

    if current_status == "Pending" and new_status in ["Ready", "Cancelled by Shopkeeper"]:
        allowed = True
    elif current_status == "Ready" and new_status == "Completed":
        allowed = True

    if allowed:
        cur.execute("""
            UPDATE orders
            SET status = ?
            WHERE id = ? AND shopkeeper_id = ?
        """, (new_status, order_id, session["shopkeeper_id"]))
        conn.commit()

    conn.close()
    return redirect(url_for("shopkeeper_orders"))


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


@app.route("/public-products")
def public_products():
    search = request.args.get("search", "").strip()
    location = request.args.get("location", "").strip()

    conn = get_connection()
    cur = conn.cursor()

    query = """
        SELECT
            p.id,
            p.shopkeeper_id,
            p.product_name,
            p.price,
            p.image_url,
            p.description,
            p.stock,
            s.shop_name,
            s.location,
            COALESCE(ROUND(AVG(pr.rating), 1), 0) AS avg_rating,
            COUNT(pr.id) AS review_count
        FROM products p
        JOIN shopkeepers s ON p.shopkeeper_id = s.id
        LEFT JOIN product_reviews pr ON p.id = pr.product_id
    """

    conditions = []
    params = []

    if search:
        conditions.append("p.product_name LIKE ?")
        params.append(f"%{search}%")

    if location:
        conditions.append("s.location = ?")
        params.append(location)

    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    query += """
        GROUP BY
            p.id, p.shopkeeper_id, p.product_name, p.price, p.image_url,
            p.description, p.stock, s.shop_name, s.location
        ORDER BY p.id DESC
    """

    cur.execute(query, params)
    products = cur.fetchall()
    conn.close()

    return render_template(
        "public_products.html",
        products=products,
        search=search,
        location=location
    )


@app.route("/api/products")
def api_products():
    location = request.args.get("location")

    conn = get_connection()
    cur = conn.cursor()

    if location:
        cur.execute("""
            SELECT
                products.id,
                products.product_name,
                products.price,
                products.image_url,
                products.description,
                products.stock,
                shopkeepers.shop_name,
                shopkeepers.location
            FROM products
            JOIN shopkeepers ON products.shopkeeper_id = shopkeepers.id
            WHERE shopkeepers.location = ?
            ORDER BY products.id DESC
        """, (location,))
    else:
        cur.execute("""
            SELECT
                products.id,
                products.product_name,
                products.price,
                products.image_url,
                products.description,
                products.stock,
                shopkeepers.shop_name,
                shopkeepers.location
            FROM products
            JOIN shopkeepers ON products.shopkeeper_id = shopkeepers.id
            ORDER BY products.id DESC
        """)

    rows = cur.fetchall()
    conn.close()

    products = []
    for row in rows:
        products.append({
            "id": row["id"],
            "product_name": row["product_name"],
            "price": row["price"],
            "image_url": row["image_url"],
            "description": row["description"],
            "stock": row["stock"],
            "shop_name": row["shop_name"],
            "location": row["location"]
        })

    return jsonify(products)


@app.route("/api/shops")
def api_shops():
    location = request.args.get("location")

    conn = get_connection()
    cur = conn.cursor()

    if location:
        cur.execute("""
            SELECT id, shop_name, shop_details, location
            FROM shopkeepers
            WHERE location = ?
            ORDER BY shop_name
        """, (location,))
    else:
        cur.execute("""
            SELECT id, shop_name, shop_details, location
            FROM shopkeepers
            ORDER BY shop_name
        """)

    rows = cur.fetchall()
    conn.close()

    shops = []
    for row in rows:
        shops.append({
            "id": row["id"],
            "shop_name": row["shop_name"],
            "shop_details": row["shop_details"],
            "location": row["location"]
        })

    return jsonify(shops)

@app.route("/add-product-review/<int:shop_id>/<int:product_id>", methods=["POST"])
def add_product_review(shop_id, product_id):
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    redirect_target = request.referrer or url_for("product_detail", product_id=product_id)

    rating = request.form.get("rating", "").strip()
    review_text = request.form.get("review_text", "").strip()
    image_file = request.files.get("review_image")

    try:
        rating = int(rating)
    except ValueError:
        flash("Please select a valid product rating from 1 to 5.", "error")
        return redirect(redirect_target)

    if rating < 1 or rating > 5:
        flash("Product rating must be between 1 and 5.", "error")
        return redirect(redirect_target)

    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT 1
        FROM orders o
        JOIN order_items oi ON o.id = oi.order_id
        WHERE o.customer_id = ?
          AND o.shopkeeper_id = ?
          AND oi.product_id = ?
          AND o.status = 'Completed'
        LIMIT 1
    """, (session["customer_id"], shop_id, product_id))
    completed_order = cur.fetchone()

    if not completed_order:
        conn.close()
        flash("You can review this product only after a completed pickup.", "error")
        return redirect(redirect_target)

    cur.execute("""
        SELECT 1
        FROM product_reviews
        WHERE customer_id = ? AND product_id = ?
        LIMIT 1
    """, (session["customer_id"], product_id))
    already_reviewed = cur.fetchone()

    if already_reviewed:
        conn.close()
        flash("You have already reviewed this product.", "error")
        return redirect(redirect_target)

    image_path = save_review_image(image_file)
    if image_file and image_file.filename.strip() != "" and image_path is None:
        conn.close()
        flash("Only png, jpg, jpeg, or webp images are allowed for product reviews.", "error")
        return redirect(redirect_target)

    cur.execute("""
        INSERT INTO product_reviews (customer_id, product_id, rating, review_text, image_path)
        VALUES (?, ?, ?, ?, ?)
    """, (session["customer_id"], product_id, rating, review_text, image_path))

    conn.commit()
    conn.close()

    flash("Product review added successfully.", "success")
    return redirect(redirect_target)

@app.route("/add-store-review/<int:shop_id>", methods=["POST"])
def add_store_review(shop_id):
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    redirect_target = request.referrer or url_for("view_shop_products", shop_id=shop_id)

    rating = request.form.get("rating", "").strip()
    review_text = request.form.get("review_text", "").strip()
    image_file = request.files.get("review_image")

    try:
        rating = int(rating)
    except ValueError:
        flash("Please select a valid store rating from 1 to 5.", "error")
        return redirect(redirect_target)

    if rating < 1 or rating > 5:
        flash("Store rating must be between 1 and 5.", "error")
        return redirect(redirect_target)

    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT 1
        FROM orders
        WHERE customer_id = ?
          AND shopkeeper_id = ?
          AND status = 'Completed'
        LIMIT 1
    """, (session["customer_id"], shop_id))
    completed_order = cur.fetchone()

    if not completed_order:
        conn.close()
        flash("You can review this store only after a completed pickup.", "error")
        return redirect(redirect_target)

    cur.execute("""
        SELECT 1
        FROM store_reviews
        WHERE customer_id = ? AND shopkeeper_id = ?
        LIMIT 1
    """, (session["customer_id"], shop_id))
    already_reviewed = cur.fetchone()

    if already_reviewed:
        conn.close()
        flash("You have already reviewed this store.", "error")
        return redirect(redirect_target)

    image_path = save_review_image(image_file)
    if image_file and image_file.filename.strip() != "" and image_path is None:
        conn.close()
        flash("Only png, jpg, jpeg, or webp images are allowed for store reviews.", "error")
        return redirect(redirect_target)

    cur.execute("""
        INSERT INTO store_reviews (customer_id, shopkeeper_id, rating, review_text, image_path)
        VALUES (?, ?, ?, ?, ?)
    """, (session["customer_id"], shop_id, rating, review_text, image_path))

    conn.commit()
    conn.close()

    flash("Store review added successfully.", "success")
    return redirect(redirect_target)

@app.route("/product/<int:product_id>")
def product_detail(product_id):
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT
            p.*,
            s.shop_name,
            s.shop_details,
            s.location,
            COALESCE(ROUND(AVG(pr.rating), 1), 0) AS avg_rating,
            COUNT(pr.id) AS review_count
        FROM products p
        JOIN shopkeepers s ON p.shopkeeper_id = s.id
        LEFT JOIN product_reviews pr ON p.id = pr.product_id
        WHERE p.id = ?
        GROUP BY p.id
    """, (product_id,))
    product = cur.fetchone()

    if not product:
        conn.close()
        return redirect(url_for("shop_list"))

    cur.execute("""
        SELECT
            pr.*,
            c.name AS customer_name
        FROM product_reviews pr
        JOIN customers c ON pr.customer_id = c.id
        WHERE pr.product_id = ?
        ORDER BY pr.id DESC
    """, (product_id,))
    product_reviews = cur.fetchall()

    cur.execute("""
        SELECT 1
        FROM orders o
        JOIN order_items oi ON o.id = oi.order_id
        WHERE o.customer_id = ?
          AND o.shopkeeper_id = ?
          AND oi.product_id = ?
          AND o.status = 'Completed'
        LIMIT 1
    """, (session["customer_id"], product["shopkeeper_id"], product_id))
    can_review_product = cur.fetchone() is not None

    cur.execute("""
        SELECT 1
        FROM product_reviews
        WHERE customer_id = ? AND product_id = ?
        LIMIT 1
    """, (session["customer_id"], product_id))
    already_reviewed_product = cur.fetchone() is not None

    conn.close()

    return render_template(
        "product_detail.html",
        product=product,
        product_reviews=product_reviews,
        can_review_product=can_review_product,
        already_reviewed_product=already_reviewed_product
    )

@app.route("/add-to-cart/<int:product_id>", methods=["POST"])
def add_to_cart(product_id):
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    quantity = request.form.get("quantity", "").strip()

    try:
        qty_value = float(quantity)
    except ValueError:
        flash("Please enter a valid quantity.", "error")
        return redirect(url_for("product_detail", product_id=product_id))

    if qty_value <= 0:
        flash("Quantity must be greater than 0.", "error")
        return redirect(url_for("product_detail", product_id=product_id))

    conn = get_connection()
    cur = conn.cursor()

    cur.execute("SELECT * FROM products WHERE id = ?", (product_id,))
    product = cur.fetchone()
    conn.close()

    if not product:
        flash("Product not found.", "error")
        return redirect(url_for("shop_list"))

    if qty_value > float(product["stock"]):
        flash("Entered quantity is greater than available stock.", "error")
        return redirect(url_for("product_detail", product_id=product_id))

    cart = get_cart()

    if cart["shop_id"] and int(cart["shop_id"]) != int(product["shopkeeper_id"]):
        flash("Your cart already contains items from another shop. Please clear the cart first.", "error")
        return redirect(url_for("product_detail", product_id=product_id))

    cart["shop_id"] = int(product["shopkeeper_id"])
    items = cart.get("items", {})

    product_key = str(product_id)
    existing_qty = float(items.get(product_key, 0))
    new_total_qty = existing_qty + qty_value

    if new_total_qty > float(product["stock"]):
        flash("Total cart quantity exceeds available stock.", "error")
        return redirect(url_for("product_detail", product_id=product_id))

    items[product_key] = new_total_qty
    cart["items"] = items
    save_cart(cart)

    flash("Item added to cart successfully.", "success")
    return redirect(url_for("product_detail", product_id=product_id))


@app.route("/cart")
def cart_page():
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    cart = get_cart()
    items_dict = cart.get("items", {})
    shop = None
    cart_items = []
    total_amount = 0

    conn = get_connection()
    cur = conn.cursor()

    if cart.get("shop_id"):
        cur.execute("SELECT * FROM shopkeepers WHERE id = ?", (cart["shop_id"],))
        shop = cur.fetchone()

    for product_id, quantity in items_dict.items():
        cur.execute("SELECT * FROM products WHERE id = ?", (int(product_id),))
        product = cur.fetchone()

        if product:
            subtotal = float(product["price"]) * float(quantity)
            total_amount += subtotal

            cart_items.append({
                "product": product,
                "quantity": quantity,
                "subtotal": subtotal
            })

    conn.close()

    return render_template(
        "cart.html",
        cart_items=cart_items,
        shop=shop,
        total_amount=round(total_amount, 2)
    )


@app.route("/remove-from-cart/<int:product_id>", methods=["POST"])
def remove_from_cart(product_id):
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    cart = get_cart()
    items = cart.get("items", {})

    product_key = str(product_id)
    if product_key in items:
        del items[product_key]

    if not items:
        cart = {"shop_id": None, "items": {}}
    else:
        cart["items"] = items

    save_cart(cart)
    flash("Item removed from cart.", "success")
    return redirect(url_for("cart_page"))


@app.route("/clear-cart", methods=["POST"])
def clear_cart():
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    save_cart({"shop_id": None, "items": {}})
    flash("Cart cleared successfully.", "success")
    return redirect(url_for("cart_page"))


@app.route("/place-cart-order", methods=["POST"])
def place_cart_order():
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    cart = get_cart()
    items_dict = cart.get("items", {})
    shop_id = cart.get("shop_id")
    comment = request.form.get("comment", "").strip()

    if not items_dict or not shop_id:
        flash("Your cart is empty.", "error")
        return redirect(url_for("cart_page"))

    conn = get_connection()
    cur = conn.cursor()

    validated_items = []

    for product_id, quantity in items_dict.items():
        cur.execute(
            "SELECT * FROM products WHERE id = ? AND shopkeeper_id = ?",
            (int(product_id), int(shop_id))
        )
        product = cur.fetchone()

        if not product:
            conn.close()
            flash("One of the cart items is no longer available.", "error")
            return redirect(url_for("cart_page"))

        if float(quantity) > float(product["stock"]):
            conn.close()
            flash(f"Not enough stock for {product['product_name']}.", "error")
            return redirect(url_for("cart_page"))

        validated_items.append((int(product_id), float(quantity)))

    cur.execute("""
        INSERT INTO orders (customer_id, shopkeeper_id, status, comment)
        VALUES (?, ?, ?, ?)
    """, (
        session["customer_id"],
        int(shop_id),
        "Pending",
        comment
    ))

    order_id = cur.lastrowid

    for product_id, quantity in validated_items:
        cur.execute("""
            INSERT INTO order_items (order_id, product_id, quantity)
            VALUES (?, ?, ?)
        """, (order_id, product_id, quantity))

    conn.commit()
    conn.close()

    save_cart({"shop_id": None, "items": {}})
    flash("Preorder placed successfully from cart.", "success")
    return redirect(url_for("customer_orders"))

@app.route("/public-product/<int:product_id>")
def public_product_detail(product_id):
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT
            p.id,
            p.shopkeeper_id,
            p.product_name,
            p.price,
            p.image_url,
            p.description,
            p.stock,
            s.shop_name,
            s.shop_details,
            s.location,
            COALESCE(ROUND(AVG(pr.rating), 1), 0) AS avg_rating,
            COUNT(pr.id) AS review_count
        FROM products p
        JOIN shopkeepers s ON p.shopkeeper_id = s.id
        LEFT JOIN product_reviews pr ON p.id = pr.product_id
        WHERE p.id = ?
        GROUP BY
            p.id, p.shopkeeper_id, p.product_name, p.price, p.image_url,
            p.description, p.stock, s.shop_name, s.shop_details, s.location
    """, (product_id,))
    product = cur.fetchone()

    if not product:
        conn.close()
        return redirect(url_for("public_products"))

    cur.execute("""
        SELECT
            pr.*,
            c.name AS customer_name
        FROM product_reviews pr
        JOIN customers c ON pr.customer_id = c.id
        WHERE pr.product_id = ?
        ORDER BY pr.id DESC
    """, (product_id,))
    product_reviews = cur.fetchall()

    conn.close()

    return render_template(
        "public_product_detail.html",
        product=product,
        product_reviews=product_reviews
    )

@app.route("/shopkeeper-reviews")
def shopkeeper_reviews():
    if "shopkeeper_id" not in session:
        return redirect(url_for("shopkeeper_login"))

    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT
            sr.*,
            c.name AS customer_name
        FROM store_reviews sr
        JOIN customers c ON sr.customer_id = c.id
        WHERE sr.shopkeeper_id = ?
        ORDER BY sr.id DESC
    """, (session["shopkeeper_id"],))
    store_reviews = cur.fetchall()

    cur.execute("""
        SELECT
            pr.*,
            c.name AS customer_name,
            p.product_name
        FROM product_reviews pr
        JOIN customers c ON pr.customer_id = c.id
        JOIN products p ON pr.product_id = p.id
        WHERE p.shopkeeper_id = ?
        ORDER BY pr.id DESC
    """, (session["shopkeeper_id"],))
    product_reviews = cur.fetchall()

    conn.close()

    return render_template(
        "shopkeeper_reviews.html",
        shop_name=session["shop_name"],
        store_reviews=store_reviews,
        product_reviews=product_reviews
    )

@app.route("/shopkeeper-analytics")
def shopkeeper_analytics():
    if "shopkeeper_id" not in session:
        return redirect(url_for("shopkeeper_login"))

    shopkeeper_id = session["shopkeeper_id"]

    conn = get_connection()
    cur = conn.cursor()

    # shop info
    cur.execute("SELECT shop_name, location FROM shopkeepers WHERE id = ?", (shopkeeper_id,))
    shop = cur.fetchone()

    # total orders
    cur.execute("""
        SELECT COUNT(DISTINCT o.id) AS total_orders
        FROM orders o
        WHERE o.shopkeeper_id = ?
    """, (shopkeeper_id,))
    total_orders = cur.fetchone()["total_orders"]

    # total quantity sold
    cur.execute("""
        SELECT COALESCE(SUM(oi.quantity), 0) AS total_items_sold
        FROM order_items oi
        JOIN orders o ON oi.order_id = o.id
        WHERE o.shopkeeper_id = ?
          AND o.status IN ('Ready', 'Completed', 'Pending')
    """, (shopkeeper_id,))
    total_items_sold = cur.fetchone()["total_items_sold"]

    # status breakdown
    cur.execute("""
        SELECT o.status, COUNT(*) AS count
        FROM orders o
        WHERE o.shopkeeper_id = ?
        GROUP BY o.status
    """, (shopkeeper_id,))
    status_rows = cur.fetchall()

    status_labels = []
    status_counts = []
    for row in status_rows:
        status_labels.append(row["status"])
        status_counts.append(row["count"])

    # top-selling products
    cur.execute("""
        SELECT
            p.product_name,
            COALESCE(SUM(oi.quantity), 0) AS total_qty,
            p.stock
        FROM products p
        LEFT JOIN order_items oi ON p.id = oi.product_id
        LEFT JOIN orders o ON oi.order_id = o.id
        WHERE p.shopkeeper_id = ?
        GROUP BY p.id, p.product_name, p.stock
        ORDER BY total_qty DESC, p.product_name ASC
        LIMIT 5
    """, (shopkeeper_id,))
    top_products = cur.fetchall()

    product_labels = [row["product_name"] for row in top_products]
    product_quantities = [float(row["total_qty"]) for row in top_products]

    # low stock + demand
    cur.execute("""
        SELECT
            p.product_name,
            p.stock,
            COALESCE(SUM(oi.quantity), 0) AS total_qty
        FROM products p
        LEFT JOIN order_items oi ON p.id = oi.product_id
        LEFT JOIN orders o ON oi.order_id = o.id
        WHERE p.shopkeeper_id = ?
        GROUP BY p.id, p.product_name, p.stock
        ORDER BY total_qty DESC
    """, (shopkeeper_id,))
    product_stats = cur.fetchall()

    suggestions = []

    if top_products and top_products[0]["total_qty"] > 0:
        suggestions.append(
            f"{top_products[0]['product_name']} is your highest-selling product."
        )

    for row in product_stats:
        if row["total_qty"] >= 5 and row["stock"] <= 5:
            suggestions.append(
                f"{row['product_name']} stock is low but demand is high. Refill soon."
            )

    if total_orders == 0:
        suggestions.append("You have no orders yet. Add more products and encourage first-time preorders.")

    if len(status_rows) > 0:
        pending_count = 0
        for row in status_rows:
            if row["status"] == "Pending":
                pending_count = row["count"]
                break
        if pending_count >= 5:
            suggestions.append("You have many pending orders. Try preparing fast-moving items earlier.")

    if not suggestions:
        suggestions.append("Your shop performance looks stable. Keep updating stock and customer reviews regularly.")

    conn.close()

    return render_template(
        "shopkeeper_analytics.html",
        shop=shop,
        total_orders=total_orders,
        total_items_sold=total_items_sold,
        status_labels=status_labels,
        status_counts=status_counts,
        product_labels=product_labels,
        product_quantities=product_quantities,
        top_products=top_products,
        suggestions=suggestions
    )

@app.route("/customer-settings")
def customer_settings():
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT id, name, phone_number
        FROM customers
        WHERE id = ?
    """, (session["customer_id"],))
    customer = cur.fetchone()

    conn.close()

    if not customer:
        session.clear()
        return redirect(url_for("home"))

    return render_template("customer_settings.html", customer=customer)


@app.route("/delete-customer-account", methods=["POST"])
def delete_customer_account():
    if "customer_id" not in session:
        return redirect(url_for("customer_login"))

    customer_id = session["customer_id"]

    conn = get_connection()
    cur = conn.cursor()

    # delete order items for this customer's orders
    cur.execute("SELECT id FROM orders WHERE customer_id = ?", (customer_id,))
    customer_order_ids = [row["id"] for row in cur.fetchall()]

    for order_id in customer_order_ids:
        cur.execute("DELETE FROM order_items WHERE order_id = ?", (order_id,))

    # delete customer reviews
    cur.execute("DELETE FROM product_reviews WHERE customer_id = ?", (customer_id,))
    cur.execute("DELETE FROM store_reviews WHERE customer_id = ?", (customer_id,))

    # delete customer orders
    cur.execute("DELETE FROM orders WHERE customer_id = ?", (customer_id,))

    # delete customer account
    cur.execute("DELETE FROM customers WHERE id = ?", (customer_id,))

    conn.commit()
    conn.close()

    session.clear()
    flash("Your customer account has been deleted successfully.", "success")
    return redirect(url_for("home"))


@app.route("/shopkeeper-settings")
def shopkeeper_settings():
    if "shopkeeper_id" not in session:
        return redirect(url_for("shopkeeper_login"))

    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT id, username, shop_name, shop_details, location
        FROM shopkeepers
        WHERE id = ?
    """, (session["shopkeeper_id"],))
    shopkeeper = cur.fetchone()

    conn.close()

    if not shopkeeper:
        session.clear()
        return redirect(url_for("home"))

    return render_template("shopkeeper_settings.html", shopkeeper=shopkeeper)


@app.route("/update-shop-name", methods=["POST"])
def update_shop_name():
    if "shopkeeper_id" not in session:
        return redirect(url_for("shopkeeper_login"))

    new_shop_name = request.form.get("shop_name", "").strip()

    if not new_shop_name:
        flash("Shop name cannot be empty.", "error")
        return redirect(url_for("shopkeeper_settings"))

    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        UPDATE shopkeepers
        SET shop_name = ?
        WHERE id = ?
    """, (new_shop_name, session["shopkeeper_id"]))

    conn.commit()
    conn.close()

    session["shop_name"] = new_shop_name
    flash("Shop name updated successfully.", "success")
    return redirect(url_for("shopkeeper_settings"))


@app.route("/delete-shopkeeper-account", methods=["POST"])
def delete_shopkeeper_account():
    if "shopkeeper_id" not in session:
        return redirect(url_for("shopkeeper_login"))

    shopkeeper_id = session["shopkeeper_id"]

    conn = get_connection()
    cur = conn.cursor()

    # get this shopkeeper's product ids
    cur.execute("SELECT id FROM products WHERE shopkeeper_id = ?", (shopkeeper_id,))
    product_ids = [row["id"] for row in cur.fetchall()]

    # get this shopkeeper's order ids
    cur.execute("SELECT id FROM orders WHERE shopkeeper_id = ?", (shopkeeper_id,))
    order_ids = [row["id"] for row in cur.fetchall()]

    # delete review rows linked to this shopkeeper's products
    for product_id in product_ids:
        cur.execute("DELETE FROM product_reviews WHERE product_id = ?", (product_id,))

    # delete order items linked to this shopkeeper's orders
    for order_id in order_ids:
        cur.execute("DELETE FROM order_items WHERE order_id = ?", (order_id,))

    # delete store reviews for this shop
    cur.execute("DELETE FROM store_reviews WHERE shopkeeper_id = ?", (shopkeeper_id,))

    # delete orders for this shop
    cur.execute("DELETE FROM orders WHERE shopkeeper_id = ?", (shopkeeper_id,))

    # delete products for this shop
    cur.execute("DELETE FROM products WHERE shopkeeper_id = ?", (shopkeeper_id,))

    # delete shopkeeper account
    cur.execute("DELETE FROM shopkeepers WHERE id = ?", (shopkeeper_id,))

    conn.commit()
    conn.close()

    session.clear()
    flash("Your shopkeeper account has been deleted successfully.", "success")
    return redirect(url_for("home"))

if __name__ == "__main__":
    app.run(debug=True)