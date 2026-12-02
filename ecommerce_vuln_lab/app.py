
from flask import Flask, render_template, request, redirect, session, flash
import mysql.connector
from mysql.connector import IntegrityError
import re
import math
import os
from functools import wraps
from contextlib import contextmanager
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)

app.secret_key = "change-this-to-a-long-random-secret-key"

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=False
)

# MYSQL CONFIGURATION
MYSQL_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "Kimtaehyung23@",
    "database": "bytebasket_db",
    "charset": "utf8mb4",
    "use_unicode": True
}


# DATABASE CREATION
def ensure_database():
    database_name = MYSQL_CONFIG["database"]

    if not re.fullmatch(r"[A-Za-z0-9_]+", database_name):
        raise ValueError("Invalid database name.")

    server_config = {
        "host": MYSQL_CONFIG["host"],
        "user": MYSQL_CONFIG["user"],
        "password": MYSQL_CONFIG["password"]
    }

    conn = mysql.connector.connect(**server_config)
    cursor = conn.cursor()

    try:
        cursor.execute(
            f"CREATE DATABASE IF NOT EXISTS `{database_name}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )
    finally:
        cursor.close()
        conn.close()


# MYSQL CURSOR WRAPPER
class MySQLCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def execute(self, *args, **kwargs):
        self.cursor.execute(*args, **kwargs)
        return self

    def executemany(self, *args, **kwargs):
        self.cursor.executemany(*args, **kwargs)
        return self

    def __getattr__(self, name):
        return getattr(self.cursor, name)


# DATABASE CONNECTION
@contextmanager
def db():
    conn = mysql.connector.connect(**MYSQL_CONFIG)
    raw_cursor = conn.cursor(dictionary=True)
    cursor = MySQLCursor(raw_cursor)

    try:
        yield cursor
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        raw_cursor.close()
        conn.close()


# VALIDATION FUNCTIONS
def validate_username(username):
    return bool(re.fullmatch(r"[A-Za-z0-9_]{3,30}", username))


def validate_email(email):
    return bool(re.fullmatch(
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
        email
    ))


def validate_password(password):
    if not isinstance(password, str):
        return False

    if len(password) < 8 or len(password) > 128:
        return False

    if not re.search(r"[A-Z]", password):
        return False

    if not re.search(r"[a-z]", password):
        return False

    if not re.search(r"[0-9]", password):
        return False

    return True


def validate_text(value, minimum=1, maximum=200):
    return (
        isinstance(value, str)
        and minimum <= len(value.strip()) <= maximum
    )


def is_hashed_password(password):
    return isinstance(password, str) and password.startswith(
        ("scrypt:", "pbkdf2:")
    )


# DATABASE INITIALIZATION
def init_db():
    with db() as c:

        statements = [
            """
            CREATE TABLE IF NOT EXISTS users (
                id INT AUTO_INCREMENT PRIMARY KEY,
                username VARCHAR(30) NOT NULL UNIQUE,
                email VARCHAR(254) NOT NULL UNIQUE,
                password VARCHAR(255) NOT NULL,
                role VARCHAR(20) NOT NULL DEFAULT 'customer'
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """,

            """
            CREATE TABLE IF NOT EXISTS products (
                id INT AUTO_INCREMENT PRIMARY KEY,
                name VARCHAR(80) NOT NULL,
                category VARCHAR(50) NOT NULL,
                description VARCHAR(500) NOT NULL,
                price DECIMAL(10,2) NOT NULL,
                stock INT NOT NULL DEFAULT 0,
                emoji VARCHAR(12)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """,

            """
            CREATE TABLE IF NOT EXISTS orders (
                id INT AUTO_INCREMENT PRIMARY KEY,
                user_id INT NOT NULL,
                full_name VARCHAR(80) NOT NULL,
                address VARCHAR(250) NOT NULL,
                total DECIMAL(12,2) NOT NULL,
                status VARCHAR(30) NOT NULL DEFAULT 'Placed',
                INDEX idx_orders_user_id (user_id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """,

            """
            CREATE TABLE IF NOT EXISTS order_items (
                id INT AUTO_INCREMENT PRIMARY KEY,
                order_id INT NOT NULL,
                product_id INT NOT NULL,
                quantity INT NOT NULL,
                price DECIMAL(10,2) NOT NULL,
                INDEX idx_order_items_order_id (order_id),
                INDEX idx_order_items_product_id (product_id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """,

            """
            CREATE TABLE IF NOT EXISTS wishlist (
                user_id INT NOT NULL,
                product_id INT NOT NULL,
                PRIMARY KEY (user_id, product_id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        ]

        for statement in statements:
            c.execute(statement)

        # DEFAULT PRODUCTS
        product_count = c.execute(
            "SELECT COUNT(*) AS total FROM products"
        ).fetchone()["total"]

        if product_count == 0:
            products = [
                ("Sneakers", "Fashion", "Comfortable sneakers", 1499, 18, "👟"),
                ("Backpack", "Accessories", "College backpack", 999, 24, "🎒"),
                ("Headphones", "Electronics", "Wireless headphones", 2299, 12, "🎧"),
                ("Smart Watch", "Electronics", "Fitness smart watch", 1899, 9, "⌚"),
                ("Sunglasses", "Accessories", "Classic sunglasses", 799, 30, "🕶️"),
                ("Hoodie", "Fashion", "Cotton hoodie", 1199, 15, "🧥")
            ]

            c.executemany("""
                INSERT INTO products
                (name, category, description, price, stock, emoji)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, products)

        # DEFAULT ADMIN
        admin = c.execute("""
            SELECT id, password
            FROM users
            WHERE username=%s
        """, ("storeadmin",)).fetchone()

        if not admin:
            c.execute("""
                INSERT INTO users
                (username, email, password, role)
                VALUES (%s, %s, %s, %s)
            """, (
                "storeadmin",
                "admin@bytebasket.local",
                generate_password_hash("AdminDemo123!"),
                "admin"
            ))

        # PASSWORD HASH MIGRATION
        users = c.execute("""
            SELECT id, password FROM users
        """).fetchall()

        for user in users:
            if not is_hashed_password(user["password"]):
                hashed_password = generate_password_hash(user["password"])

                c.execute("""
                    UPDATE users
                    SET password=%s
                    WHERE id=%s
                """, (
                    hashed_password,
                    user["id"]
                ))


# CURRENT USER
def current_user():
    user_id = session.get("user_id")

    if not user_id:
        return None

    with db() as c:
        return c.execute("""
            SELECT * FROM users
            WHERE id=%s
        """, (user_id,)).fetchone()


# LOGIN REQUIRED
def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user():
            session.clear()
            flash("Please login first.")
            return redirect("/login")

        return fn(*args, **kwargs)

    return wrapper


# ADMIN REQUIRED
def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = current_user()

        if not user:
            session.clear()
            return redirect("/login")

        if user["role"] != "admin":
            flash("Access denied. Admin permission required.")
            return redirect("/")

        return fn(*args, **kwargs)

    return wrapper


# CART FUNCTION
def get_cart():
    cart = session.get("cart", {})

    if not isinstance(cart, dict):
        cart = {}

    items = []
    total = 0
    clean_cart = {}

    with db() as c:
        for pid, qty in cart.items():
            try:
                product_id = int(pid)
                quantity = int(qty)

                if product_id <= 0 or quantity <= 0:
                    continue

            except (ValueError, TypeError):
                continue

            p = c.execute("""
                SELECT * FROM products
                WHERE id=%s
            """, (product_id,)).fetchone()

            if not p or p["stock"] <= 0:
                continue

            quantity = min(quantity, p["stock"])
            subtotal = p["price"] * quantity

            clean_cart[str(product_id)] = quantity

            items.append({
                "p": p,
                "q": quantity,
                "sub": subtotal
            })

            total += subtotal

    session["cart"] = clean_cart
    return items, total


# HOME PAGE
@app.route("/")
def home():
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()

    if len(q) > 80:
        q = ""

    if len(category) > 50:
        category = ""

    with db() as c:
        products = c.execute("""
            SELECT * FROM products
            WHERE name LIKE %s
            AND category LIKE %s
        """, (
            f"%{q}%",
            f"%{category}%"
        )).fetchall()

        cats = c.execute("""
            SELECT DISTINCT category FROM products
        """).fetchall()

    return render_template(
        "home.html",
        products=products,
        cats=cats
    )


# REGISTRATION
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not validate_username(username):
            flash(
                "Username must be 3-30 characters. "
                "Only letters, numbers and underscore allowed."
            )

        elif not validate_email(email):
            flash("Please enter a valid email address.")

        elif not validate_password(password):
            flash(
                "Password must be 8-128 characters "
                "with uppercase, lowercase and a number."
            )

        else:
            try:
                hashed_password = generate_password_hash(password)

                with db() as c:
                    c.execute("""
                        INSERT INTO users
                        (username, email, password)
                        VALUES (%s, %s, %s)
                    """, (
                        username,
                        email,
                        hashed_password
                    ))

                flash("Registration successful!")
                return redirect("/login")

            except IntegrityError:
                flash("Username or email already exists.")

    return render_template("auth.html", mode="Register")


# SECURE LOGIN
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("Username and password are required.")

        elif len(username) > 30 or len(password) > 128:
            flash("Invalid username or password.")

        elif not validate_username(username):
            flash("Invalid username or password.")

        else:
            with db() as c:
                result = c.execute("""
                    SELECT * FROM users
                    WHERE username=%s
                """, (username,)).fetchone()

            if result and check_password_hash(
                result["password"], password
            ):
                session.clear()
                session["user_id"] = result["id"]
                session["username"] = result["username"]

                flash("Login successful!")

                if result["role"] == "admin":
                    return redirect("/admin")

                return redirect("/")

            flash("Invalid username or password.")

    return render_template("auth.html", mode="Login")


# LOGOUT
@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect("/")


# PRODUCT DETAILS
@app.route("/product/<int:pid>")
def product(pid):
    with db() as c:
        p = c.execute("""
            SELECT * FROM products
            WHERE id=%s
        """, (pid,)).fetchone()

    if not p:
        return "Product not found", 404

    return render_template("product.html", p=p)


# CART PAGE
@app.route("/cart")
def cart():
    items, total = get_cart()

    return render_template(
        "cart.html",
        items=items,
        total=total
    )


# ADD TO CART
@app.route("/cart/add/<int:pid>", methods=["POST"])
def add_cart(pid):
    with db() as c:
        p = c.execute("""
            SELECT * FROM products
            WHERE id=%s
        """, (pid,)).fetchone()

    if not p or p["stock"] < 1:
        flash("Product unavailable.")
        return redirect("/")

    cart = session.get("cart", {})

    if not isinstance(cart, dict):
        cart = {}

    try:
        current_quantity = int(cart.get(str(pid), 0))
    except (ValueError, TypeError):
        current_quantity = 0

    cart[str(pid)] = min(current_quantity + 1, p["stock"])
    session["cart"] = cart

    flash("Product added to cart!")
    return redirect("/cart")


# UPDATE CART
@app.route("/cart/update", methods=["POST"])
def update_cart():
    cart = session.get("cart", {})

    if not isinstance(cart, dict):
        cart = {}

    with db() as c:
        for key, value in request.form.items():
            if not key.startswith("qty_"):
                continue

            pid = key[4:]

            try:
                product_id = int(pid)
                qty = int(value)

                if product_id <= 0:
                    raise ValueError

                p = c.execute("""
                    SELECT stock FROM products
                    WHERE id=%s
                """, (product_id,)).fetchone()

                if p and qty > 0 and p["stock"] > 0:
                    cart[pid] = min(qty, p["stock"])
                else:
                    cart.pop(pid, None)

            except (ValueError, TypeError):
                cart.pop(pid, None)

    session["cart"] = cart
    flash("Cart updated.")
    return redirect("/cart")


# REMOVE CART ITEM
@app.route("/cart/remove/<int:pid>", methods=["POST"])
def remove_cart(pid):
    cart = session.get("cart", {})

    if not isinstance(cart, dict):
        cart = {}

    cart.pop(str(pid), None)
    session["cart"] = cart

    flash("Product removed from cart.")
    return redirect("/cart")


# WISHLIST
@app.route("/wishlist")
@login_required
def wishlist():
    user = current_user()

    with db() as c:
        products = c.execute("""
            SELECT p.*
            FROM products p
            JOIN wishlist w ON p.id = w.product_id
            WHERE w.user_id=%s
        """, (user["id"],)).fetchall()

    return render_template("wishlist.html", products=products)


# TOGGLE WISHLIST
@app.route("/wishlist/toggle/<int:pid>", methods=["POST"])
@login_required
def toggle_wishlist(pid):
    user = current_user()

    with db() as c:
        product = c.execute("""
            SELECT id FROM products
            WHERE id=%s
        """, (pid,)).fetchone()

        if not product:
            flash("Product not found.")
            return redirect("/")

        exists = c.execute("""
            SELECT 1 FROM wishlist
            WHERE user_id=%s AND product_id=%s
        """, (
            user["id"],
            pid
        )).fetchone()

        if exists:
            c.execute("""
                DELETE FROM wishlist
                WHERE user_id=%s AND product_id=%s
            """, (
                user["id"],
                pid
            ))
        else:
            c.execute("""
                INSERT IGNORE INTO wishlist
                (user_id, product_id)
                VALUES (%s, %s)
            """, (
                user["id"],
                pid
            ))

    return redirect("/wishlist")


# CHECKOUT
@app.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    items, total = get_cart()

    if not items:
        flash("Your cart is empty.")
        return redirect("/cart")

    if request.method == "POST":
        name = request.form.get("full_name", "").strip()
        address = request.form.get("address", "").strip()

        if not validate_text(name, 2, 80):
            flash("Name must be between 2 and 80 characters.")
            return redirect("/checkout")

        if not validate_text(address, 5, 250):
            flash("Please enter a valid delivery address.")
            return redirect("/checkout")

        with db() as c:
            c.execute("START TRANSACTION")

            for item in items:
                stock = c.execute("""
                    SELECT stock FROM products
                    WHERE id=%s
                    FOR UPDATE
                """, (
                    item["p"]["id"],
                )).fetchone()

                if not stock or stock["stock"] < item["q"]:
                    flash("Insufficient stock.")
                    return redirect("/cart")

            cur = c.execute("""
                INSERT INTO orders
                (user_id, full_name, address, total)
                VALUES (%s, %s, %s, %s)
            """, (
                session["user_id"],
                name,
                address,
                total
            ))

            oid = cur.lastrowid

            for item in items:
                c.execute("""
                    INSERT INTO order_items
                    (order_id, product_id, quantity, price)
                    VALUES (%s, %s, %s, %s)
                """, (
                    oid,
                    item["p"]["id"],
                    item["q"],
                    item["p"]["price"]
                ))

                c.execute("""
                    UPDATE products
                    SET stock = stock - %s
                    WHERE id=%s AND stock >= %s
                """, (
                    item["q"],
                    item["p"]["id"],
                    item["q"]
                ))

        session["cart"] = {}
        flash("Demo order placed! No payment taken.")
        return redirect("/orders")

    return render_template(
        "checkout.html",
        items=items,
        total=total
    )


# USER ORDERS
@app.route("/orders")
@login_required
def orders():
    user = current_user()

    with db() as c:
        orders = c.execute("""
            SELECT * FROM orders
            WHERE user_id=%s
            ORDER BY id DESC
        """, (
            user["id"],
        )).fetchall()

        details = {}

        for o in orders:
            details[o["id"]] = c.execute("""
                SELECT oi.*, p.name
                FROM order_items oi
                JOIN products p ON p.id = oi.product_id
                WHERE oi.order_id=%s
            """, (
                o["id"],
            )).fetchall()

    return render_template(
        "orders.html",
        orders=orders,
        details=details
    )


# USER PROFILE
@app.route("/profile")
@login_required
def profile():
    user = current_user()
    return render_template("profile.html", u=user)


# ADMIN DASHBOARD
@app.route("/admin")
@admin_required
def admin():
    with db() as c:
        products = c.execute("""
            SELECT * FROM products
            ORDER BY id DESC
        """).fetchall()

        orders = c.execute("""
            SELECT o.*, u.username
            FROM orders o
            JOIN users u ON u.id = o.user_id
            ORDER BY o.id DESC
        """).fetchall()

    return render_template(
        "admin.html",
        products=products,
        orders=orders
    )


# ADMIN ADD PRODUCT
@app.route("/admin/product", methods=["POST"])
@admin_required
def admin_product():
    try:
        name = request.form.get("name", "").strip()
        category = request.form.get("category", "").strip()
        description = request.form.get("description", "").strip()
        price = float(request.form.get("price", ""))
        stock = int(request.form.get("stock", ""))
        emoji = request.form.get("emoji", "🛍️").strip()

        if not validate_text(name, 2, 80):
            flash("Product name must be 2-80 characters.")
            return redirect("/admin")

        if not validate_text(category, 2, 50):
            flash("Invalid product category.")
            return redirect("/admin")

        if not validate_text(description, 2, 500):
            flash("Description must be 2-500 characters.")
            return redirect("/admin")

        if not math.isfinite(price) or not 0.01 <= price <= 1000000:
            flash("Invalid product price.")
            return redirect("/admin")

        if not 0 <= stock <= 100000:
            flash("Invalid stock quantity.")
            return redirect("/admin")

        if len(emoji) > 12:
            flash("Invalid product emoji.")
            return redirect("/admin")

        with db() as c:
            c.execute("""
                INSERT INTO products
                (name, category, description, price, stock, emoji)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (
                name,
                category,
                description,
                price,
                stock,
                emoji
            ))

        flash("Product added successfully.")

    except (ValueError, TypeError):
        flash("Please enter valid product details.")

    return redirect("/admin")


# ADMIN DELETE PRODUCT
@app.route("/admin/delete/<int:pid>", methods=["POST"])
@admin_required
def admin_delete(pid):
    with db() as c:
        c.execute("""
            DELETE FROM wishlist
            WHERE product_id=%s
        """, (pid,))

        c.execute("""
            DELETE FROM products
            WHERE id=%s
        """, (pid,))

    flash("Product deleted.")
    return redirect("/admin")


# ADMIN UPDATE ORDER STATUS
@app.route("/admin/order/<int:oid>", methods=["POST"])
@admin_required
def admin_order(oid):
    status = request.form.get("status", "Placed")

    allowed = [
        "Placed",
        "Processing",
        "Shipped",
        "Delivered",
        "Cancelled"
    ]

    if status not in allowed:
        flash("Invalid order status.")
        return redirect("/admin")

    with db() as c:
        cur = c.execute("""
            UPDATE orders
            SET status=%s
            WHERE id=%s
        """, (
            status,
            oid
        ))

        if cur.rowcount == 0:
            flash("Order not found.")
        else:
            flash("Order status updated.")

    return redirect("/admin")


# SECURITY LAB
@app.route("/security-lab")
def security_lab():
    return render_template("security_lab.html")


# APPLICATION START
if __name__ == "__main__":
    ensure_database()
    init_db()

    app.run(
        host="0.0.0.0",
        port=5000,
        debug=False
    )
