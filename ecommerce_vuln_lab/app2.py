
from flask import Flask, render_template, request, redirect, session, flash
import sqlite3
from pathlib import Path
from functools import wraps

app = Flask(__name__)
app.secret_key = "local-training-secret-change-this"

DB = Path(__file__).with_name("shop.db")


def db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE,
            email TEXT UNIQUE,
            password TEXT,
            role TEXT DEFAULT 'customer'
        );

        CREATE TABLE IF NOT EXISTS products(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            category TEXT,
            description TEXT,
            price REAL,
            stock INTEGER,
            emoji TEXT
        );

        CREATE TABLE IF NOT EXISTS orders(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            full_name TEXT,
            address TEXT,
            total REAL,
            status TEXT DEFAULT 'Placed'
        );

        CREATE TABLE IF NOT EXISTS order_items(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER,
            product_id INTEGER,
            quantity INTEGER,
            price REAL
        );

        CREATE TABLE IF NOT EXISTS wishlist(
            user_id INTEGER,
            product_id INTEGER,
            PRIMARY KEY(user_id, product_id)
        );
        """)

        if c.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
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
                VALUES (?, ?, ?, ?, ?, ?)
            """, products)

        if not c.execute(
            "SELECT id FROM users WHERE username='storeadmin'"
        ).fetchone():
            c.execute("""
                INSERT INTO users(username,email,password,role)
                VALUES(?,?,?,?)
            """, (
                "storeadmin",
                "admin@bytebasket.local",
                "AdminDemo123!",
                "admin"
            ))


def current_user():
    if not session.get("user_id"):
        return None

    with db() as c:
        return c.execute(
            "SELECT * FROM users WHERE id=?",
            (session["user_id"],)
        ).fetchone()


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user():
            return redirect("/login")
        return fn(*args, **kwargs)
    return wrapper


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        u = current_user()
        if not u or u["role"] != "admin":
            return redirect("/")
        return fn(*args, **kwargs)
    return wrapper


def get_cart():
    cart = session.get("cart", {})
    items = []
    total = 0

    with db() as c:
        for pid, qty in cart.items():
            p = c.execute(
                "SELECT * FROM products WHERE id=?",
                (int(pid),)
            ).fetchone()

            if p:
                subtotal = p["price"] * int(qty)
                items.append({
                    "p": p,
                    "q": int(qty),
                    "sub": subtotal
                })
                total += subtotal

    return items, total


@app.route("/")
def home():
    q = request.args.get("q", "")
    category = request.args.get("category", "")

    with db() as c:
        products = c.execute("""
            SELECT * FROM products
            WHERE name LIKE ?
            AND category LIKE ?
        """, (f"%{q}%", f"%{category}%")).fetchall()

        cats = c.execute(
            "SELECT DISTINCT category FROM products"
        ).fetchall()

    return render_template(
        "home.html",
        products=products,
        cats=cats
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form["username"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]

        if len(username) < 3 or len(password) < 6:
            flash("Username or password is too short.")
        else:
            try:
                with db() as c:
                    # Intentionally insecure password storage for local lab.
                    c.execute("""
                        INSERT INTO users(username,email,password)
                        VALUES(?,?,?)
                    """, (username, email, password))

                flash("Registration successful!")
                return redirect("/login")

            except sqlite3.IntegrityError:
                flash("Username or email already exists.")

    return render_template("auth.html", mode="Register")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form["username"]
        password = request.form["password"]

        with db() as c:
            # Intentionally vulnerable SQL query for SQLi learning.
            result = c.execute(
                f"SELECT * FROM users WHERE username='{username}' "
                f"AND password='{password}'"
            ).fetchone()

        if result:
            session.clear()
            session["user_id"] = result["id"]
            session["username"] = result["username"]
            session["role"] = result["role"]
            return redirect("/admin" if result["role"] == "admin" else "/")

        flash("Invalid username or password.")

    return render_template("auth.html", mode="Login")


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/")


@app.route("/product/<int:pid>")
def product(pid):
    with db() as c:
        p = c.execute(
            "SELECT * FROM products WHERE id=?",
            (pid,)
        ).fetchone()

    if not p:
        return "Product not found", 404

    return render_template("product.html", p=p)


@app.route("/cart")
def cart():
    items, total = get_cart()
    return render_template("cart.html", items=items, total=total)


@app.route("/cart/add/<int:pid>", methods=["POST"])
def add_cart(pid):
    with db() as c:
        p = c.execute(
            "SELECT * FROM products WHERE id=?",
            (pid,)
        ).fetchone()

    if not p or p["stock"] < 1:
        flash("Product unavailable.")
        return redirect("/")

    cart = session.get("cart", {})
    cart[str(pid)] = min(
        int(cart.get(str(pid), 0)) + 1,
        p["stock"]
    )
    session["cart"] = cart

    flash("Product added to cart!")
    return redirect("/cart")


@app.route("/cart/update", methods=["POST"])
def update_cart():
    cart = session.get("cart", {})

    with db() as c:
        for key, value in request.form.items():
            if key.startswith("qty_"):
                pid = key[4:]

                try:
                    qty = int(value)
                    p = c.execute(
                        "SELECT stock FROM products WHERE id=?",
                        (int(pid),)
                    ).fetchone()

                    if p and qty > 0:
                        cart[pid] = min(qty, p["stock"])
                    else:
                        cart.pop(pid, None)

                except ValueError:
                    cart.pop(pid, None)

    session["cart"] = cart
    return redirect("/cart")


@app.route("/cart/remove/<int:pid>", methods=["POST"])
def remove_cart(pid):
    cart = session.get("cart", {})
    cart.pop(str(pid), None)
    session["cart"] = cart
    return redirect("/cart")


@app.route("/wishlist")
@login_required
def wishlist():
    with db() as c:
        products = c.execute("""
            SELECT p.* FROM products p
            JOIN wishlist w ON p.id=w.product_id
            WHERE w.user_id=?
        """, (session["user_id"],)).fetchall()

    return render_template("wishlist.html", products=products)


@app.route("/wishlist/toggle/<int:pid>", methods=["POST"])
@login_required
def toggle_wishlist(pid):
    with db() as c:
        exists = c.execute("""
            SELECT 1 FROM wishlist
            WHERE user_id=? AND product_id=?
        """, (session["user_id"], pid)).fetchone()

        if exists:
            c.execute("""
                DELETE FROM wishlist
                WHERE user_id=? AND product_id=?
            """, (session["user_id"], pid))
        else:
            c.execute("""
                INSERT OR IGNORE INTO wishlist
                VALUES(?,?)
            """, (session["user_id"], pid))

    return redirect("/wishlist")


@app.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    items, total = get_cart()

    if not items:
        return redirect("/cart")

    if request.method == "POST":
        name = request.form["full_name"].strip()
        address = request.form["address"].strip()

        if not name or not address:
            flash("Enter delivery details.")
            return redirect("/checkout")

        with db() as c:
            for item in items:
                stock = c.execute(
                    "SELECT stock FROM products WHERE id=?",
                    (item["p"]["id"],)
                ).fetchone()

                if not stock or stock["stock"] < item["q"]:
                    flash("Insufficient stock.")
                    return redirect("/cart")

            cur = c.execute("""
                INSERT INTO orders(user_id,full_name,address,total)
                VALUES(?,?,?,?)
            """, (session["user_id"], name, address, total))

            oid = cur.lastrowid

            for item in items:
                c.execute("""
                    INSERT INTO order_items
                    (order_id,product_id,quantity,price)
                    VALUES(?,?,?,?)
                """, (
                    oid,
                    item["p"]["id"],
                    item["q"],
                    item["p"]["price"]
                ))

                c.execute("""
                    UPDATE products SET stock=stock-?
                    WHERE id=?
                """, (item["q"], item["p"]["id"]))

        session["cart"] = {}
        flash("Demo order placed! No payment taken.")
        return redirect("/orders")

    return render_template(
        "checkout.html",
        items=items,
        total=total
    )


@app.route("/orders")
@login_required
def orders():
    with db() as c:
        orders = c.execute("""
            SELECT * FROM orders
            WHERE user_id=?
            ORDER BY id DESC
        """, (session["user_id"],)).fetchall()

        details = {}

        for o in orders:
            details[o["id"]] = c.execute("""
                SELECT oi.*,p.name FROM order_items oi
                JOIN products p ON p.id=oi.product_id
                WHERE oi.order_id=?
            """, (o["id"],)).fetchall()

    return render_template(
        "orders.html",
        orders=orders,
        details=details
    )


@app.route("/profile")
@login_required
def profile():
    return render_template(
        "profile.html",
        u=current_user()
    )


@app.route("/admin")
@admin_required
def admin():
    with db() as c:
        products = c.execute(
            "SELECT * FROM products ORDER BY id DESC"
        ).fetchall()

        orders = c.execute("""
            SELECT o.*,u.username
            FROM orders o
            JOIN users u ON u.id=o.user_id
            ORDER BY o.id DESC
        """).fetchall()

    return render_template(
        "admin.html",
        products=products,
        orders=orders
    )


@app.route("/admin/product", methods=["POST"])
@admin_required
def admin_product():
    try:
        with db() as c:
            c.execute("""
                INSERT INTO products
                (name,category,description,price,stock,emoji)
                VALUES(?,?,?,?,?,?)
            """, (
                request.form["name"],
                request.form["category"],
                request.form["description"],
                float(request.form["price"]),
                int(request.form["stock"]),
                request.form.get("emoji", "🛍️")
            ))

        flash("Product added.")

    except (ValueError, KeyError):
        flash("Invalid product details.")

    return redirect("/admin")


@app.route("/admin/delete/<int:pid>", methods=["POST"])
@admin_required
def admin_delete(pid):
    with db() as c:
        c.execute("DELETE FROM wishlist WHERE product_id=?", (pid,))
        c.execute("DELETE FROM products WHERE id=?", (pid,))

    return redirect("/admin")


@app.route("/admin/order/<int:oid>", methods=["POST"])
@admin_required
def admin_order(oid):
    status = request.form.get("status", "Placed")

    allowed = [
        "Placed", "Processing", "Shipped",
        "Delivered", "Cancelled"
    ]

    if status not in allowed:
        status = "Placed"

    with db() as c:
        c.execute(
            "UPDATE orders SET status=? WHERE id=?",
            (status, oid)
        )

    return redirect("/admin")


@app.route("/security-lab")
def security_lab():
    return render_template("security_lab.html")


if __name__ == "__main__":
    init_db()
    app.run(host="", port=5000, debug=False)
