from flask import Flask, render_template, request, redirect, url_for, session, flash, abort
import sqlite3
from datetime import date, datetime
from functools import wraps
import os

app = Flask(__name__)
app.secret_key = "mahalaxmi-medical-store-local-secret"
DB = os.path.join(os.path.dirname(__file__), "medical_store.db")

def db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    con = db()
    cur = con.cursor()
    cur.executescript("""
    CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY,
        username TEXT UNIQUE,
        password TEXT,
        role TEXT DEFAULT 'viewer'
    );
    CREATE TABLE IF NOT EXISTS medicines(
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, company TEXT,
      batch_no TEXT, purchase_price REAL DEFAULT 0, selling_price REAL DEFAULT 0,
      quantity INTEGER DEFAULT 0, min_stock INTEGER DEFAULT 5, expiry_date TEXT);
    CREATE TABLE IF NOT EXISTS customers(
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, phone TEXT, address TEXT);
    CREATE TABLE IF NOT EXISTS suppliers(
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, phone TEXT, address TEXT);
    CREATE TABLE IF NOT EXISTS purchases(
      id INTEGER PRIMARY KEY AUTOINCREMENT, supplier TEXT, medicine_id INTEGER,
      medicine_name TEXT, quantity INTEGER, unit_cost REAL, total REAL, entry_date TEXT);
    CREATE TABLE IF NOT EXISTS sales(
      id INTEGER PRIMARY KEY AUTOINCREMENT, customer TEXT, medicine_id INTEGER,
      medicine_name TEXT, quantity INTEGER, unit_price REAL, total REAL, entry_date TEXT);
    CREATE TABLE IF NOT EXISTS expenses(
      id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, amount REAL, entry_date TEXT, note TEXT);
    CREATE TABLE IF NOT EXISTS payments(
      id INTEGER PRIMARY KEY AUTOINCREMENT, party TEXT, payment_type TEXT,
      amount REAL, entry_date TEXT, note TEXT);
    """)

    # Migrate existing database without deleting existing records.
    user_columns = [row["name"] for row in cur.execute(
        "PRAGMA table_info(users)"
    ).fetchall()]
    if "role" not in user_columns:
        cur.execute("ALTER TABLE users ADD COLUMN role TEXT DEFAULT 'viewer'")

    # Keep the existing admin login and add a read-only viewer login.
    cur.execute(
        "INSERT OR IGNORE INTO users(username,password,role) VALUES(?,?,?)",
        ("admin", "admin123", "admin")
    )
    cur.execute("UPDATE users SET role='admin' WHERE username='admin'")
    cur.execute(
        "INSERT OR IGNORE INTO users(username,password,role) VALUES(?,?,?)",
        ("viewer", "viewer123", "viewer")
    )

    con.commit()
    con.close()

def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user"):
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper

def require_admin():
    """Block any data-changing request from viewer accounts."""
    if session.get("role") != "admin":
        abort(403)

def rows(sql, args=()):
    con = db()
    result = con.execute(sql, args).fetchall()
    con.close()
    return result

@app.route("/", methods=["GET"])
def home():
    return redirect(url_for("dashboard") if session.get("user") else url_for("login"))

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = rows(
            "SELECT * FROM users WHERE username=? AND password=?",
            (username, password)
        )
        if user:
            session.clear()
            session["user"] = username
            session["role"] = user[0]["role"] or "viewer"
            return redirect(url_for("dashboard"))
        flash("Username किंवा password चुकीचा आहे.", "error")
    return render_template("login.html")
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/dashboard")
@login_required
def dashboard():
    today = date.today().isoformat()
    stats = {
      "medicines": rows("SELECT COUNT(*) n FROM medicines")[0]["n"],
      "customers": rows("SELECT COUNT(*) n FROM customers")[0]["n"],
      "sales": rows("SELECT COALESCE(SUM(total),0) n FROM sales WHERE entry_date=?", (today,))[0]["n"],
      "purchase": rows("SELECT COALESCE(SUM(total),0) n FROM purchases WHERE entry_date=?", (today,))[0]["n"],
      "low": rows("SELECT COUNT(*) n FROM medicines WHERE quantity<=min_stock")[0]["n"],
      "expired": rows("SELECT COUNT(*) n FROM medicines WHERE expiry_date<>'' AND expiry_date<?", (today,))[0]["n"]
    }
    recent = rows("SELECT * FROM sales ORDER BY id DESC LIMIT 6")
    low_items = rows("SELECT * FROM medicines WHERE quantity<=min_stock ORDER BY quantity LIMIT 5")
    return render_template("dashboard.html", stats=stats, recent=recent, low_items=low_items)

@app.route("/medicines", methods=["GET","POST"])
@login_required
def medicines():
    if request.method == "POST":
        require_admin()
    con = db()
    if request.method == "POST":
        f = request.form
        try:
            con.execute("""INSERT INTO medicines(name,company,batch_no,purchase_price,selling_price,quantity,min_stock,expiry_date)
              VALUES(?,?,?,?,?,?,?,?)""",
              (f["name"].strip(), f.get("company",""), f.get("batch_no",""),
               float(f.get("purchase_price") or 0), float(f.get("selling_price") or 0),
               int(f.get("quantity") or 0), int(f.get("min_stock") or 5), f.get("expiry_date","")))
            con.commit()
            flash("Medicine सेव्ह झाले.", "success")
        except Exception as e:
            flash("नोंद सेव्ह झाली नाही: " + str(e), "error")
        con.close()
        return redirect(url_for("medicines"))
    items = con.execute("SELECT * FROM medicines ORDER BY name").fetchall()
    con.close()
    return render_template("table.html", title="Medicine Management", subtitle="औषधे जोडा, शोधा आणि व्यवस्थापित करा",
      section="medicines", items=items, fields=[
      ("name","Medicine Name","text"),("company","Company","text"),("batch_no","Batch No","text"),
      ("purchase_price","Purchase Price","number"),("selling_price","Selling Price","number"),
      ("quantity","Opening Stock","number"),("min_stock","Minimum Stock","number"),("expiry_date","Expiry Date","date")])

@app.route("/medicines/delete/<int:item_id>")
@login_required
def delete_medicine(item_id):
    require_admin()
    con=db()
    con.execute("DELETE FROM medicines WHERE id=?", (item_id,))
    con.commit(); con.close()
    flash("Medicine delete झाले.", "success")
    return redirect(url_for("medicines"))

@app.route("/stock", methods=["GET","POST"])
@login_required
def stock():
    if request.method == "POST":
        require_admin()
    con=db()
    if request.method=="POST":
        mid=int(request.form["medicine_id"]); qty=int(request.form["quantity"]); typ=request.form["type"]
        item=con.execute("SELECT * FROM medicines WHERE id=?", (mid,)).fetchone()
        if not item or qty<=0:
            flash("योग्य medicine आणि quantity निवडा.", "error")
        elif typ=="OUT" and item["quantity"]<qty:
            flash("उपलब्ध stock पेक्षा जास्त OUT करता येणार नाही.", "error")
        else:
            delta=qty if typ=="IN" else -qty
            con.execute("UPDATE medicines SET quantity=quantity+? WHERE id=?", (delta,mid))
            con.commit(); flash("Stock update झाला.", "success")
        con.close(); return redirect(url_for("stock"))
    items=con.execute("SELECT * FROM medicines ORDER BY name").fetchall()
    con.close()
    return render_template("stock.html", items=items)

@app.route("/customers", methods=["GET","POST"])
@login_required
def customers():
    return people_page("customers","Customer Management","Customer")

@app.route("/suppliers", methods=["GET","POST"])
@login_required
def suppliers():
    return people_page("suppliers","Supplier Management","Supplier")

def people_page(table,title,label):
    if request.method == "POST":
        require_admin()
    con=db()
    if request.method=="POST":
        f=request.form
        con.execute(f"INSERT INTO {table}(name,phone,address) VALUES(?,?,?)",
                    (f["name"].strip(),f.get("phone",""),f.get("address","")))
        con.commit(); con.close()
        flash(label+" सेव्ह झाले.", "success")
        return redirect(url_for(table))
    items=con.execute(f"SELECT * FROM {table} ORDER BY name").fetchall()
    con.close()
    return render_template("people.html", title=title, label=label, section=table, items=items)

@app.route("/people/delete/<table>/<int:item_id>")
@login_required
def delete_person(table,item_id):
    require_admin()
    if table not in ("customers","suppliers"): return redirect(url_for("dashboard"))
    con=db(); con.execute(f"DELETE FROM {table} WHERE id=?", (item_id,)); con.commit(); con.close()
    return redirect(url_for(table))

@app.route("/purchases", methods=["GET","POST"])
@login_required
def purchases():
    if request.method == "POST":
        require_admin()
    con=db()
    if request.method=="POST":
        f=request.form; mid=int(f["medicine_id"]); qty=int(f["quantity"]); cost=float(f["unit_cost"])
        med=con.execute("SELECT * FROM medicines WHERE id=?", (mid,)).fetchone()
        if med and qty>0 and cost>=0:
            total=qty*cost
            con.execute("INSERT INTO purchases(supplier,medicine_id,medicine_name,quantity,unit_cost,total,entry_date) VALUES(?,?,?,?,?,?,?)",
              (f.get("supplier",""),mid,med["name"],qty,cost,total,date.today().isoformat()))
            con.execute("UPDATE medicines SET quantity=quantity+?, purchase_price=? WHERE id=?", (qty,cost,mid))
            con.commit(); flash("Purchase सेव्ह झाला आणि stock वाढला.", "success")
        else: flash("योग्य medicine आणि quantity निवडा.", "error")
        con.close(); return redirect(url_for("purchases"))
    meds=con.execute("SELECT * FROM medicines ORDER BY name").fetchall()
    items=con.execute("SELECT * FROM purchases ORDER BY id DESC LIMIT 100").fetchall()
    suppliers_list=con.execute("SELECT * FROM suppliers ORDER BY name").fetchall()
    con.close()
    return render_template("transactions.html", title="Purchase Entry & History", kind="purchase", items=items, meds=meds, parties=suppliers_list)

@app.route("/sales", methods=["GET","POST"])
@login_required
def sales():
    if request.method == "POST":
        require_admin()
    con=db()
    if request.method=="POST":
        f=request.form; mid=int(f["medicine_id"]); qty=int(f["quantity"]); price=float(f["unit_price"])
        med=con.execute("SELECT * FROM medicines WHERE id=?", (mid,)).fetchone()
        if not med or qty<=0 or price<0:
            flash("योग्य माहिती भरा.", "error")
        elif med["quantity"]<qty:
            flash("पुरेसा stock उपलब्ध नाही.", "error")
        else:
            total=qty*price
            con.execute("INSERT INTO sales(customer,medicine_id,medicine_name,quantity,unit_price,total,entry_date) VALUES(?,?,?,?,?,?,?)",
              (f.get("customer",""),mid,med["name"],qty,price,total,date.today().isoformat()))
            con.execute("UPDATE medicines SET quantity=quantity-? WHERE id=?", (qty,mid))
            con.commit(); flash("Sale सेव्ह झाली आणि stock कमी झाला.", "success")
        con.close(); return redirect(url_for("sales"))
    meds=con.execute("SELECT * FROM medicines ORDER BY name").fetchall()
    items=con.execute("SELECT * FROM sales ORDER BY id DESC LIMIT 100").fetchall()
    customers_list=con.execute("SELECT * FROM customers ORDER BY name").fetchall()
    con.close()
    return render_template("transactions.html", title="Sales & Billing", kind="sale", items=items, meds=meds, parties=customers_list)

@app.route("/expenses", methods=["GET","POST"])
@login_required
def expenses():
    if request.method == "POST":
        require_admin()
    con=db()
    if request.method=="POST":
        f=request.form
        con.execute("INSERT INTO expenses(title,amount,entry_date,note) VALUES(?,?,?,?)",
          (f["title"],float(f["amount"]),f.get("entry_date") or date.today().isoformat(),f.get("note","")))
        con.commit(); con.close(); flash("Expense सेव्ह झाला.", "success"); return redirect(url_for("expenses"))
    items=con.execute("SELECT * FROM expenses ORDER BY id DESC LIMIT 100").fetchall()
    con.close(); return render_template("simple_table.html", title="Expense Management", section="expenses", items=items)

@app.route("/payments", methods=["GET","POST"])
@login_required
def payments():
    if request.method == "POST":
        require_admin()
    con=db()
    if request.method=="POST":
        f=request.form
        con.execute("INSERT INTO payments(party,payment_type,amount,entry_date,note) VALUES(?,?,?,?,?)",
          (f["party"],f["payment_type"],float(f["amount"]),f.get("entry_date") or date.today().isoformat(),f.get("note","")))
        con.commit(); con.close(); flash("Payment नोंद सेव्ह झाली.", "success"); return redirect(url_for("payments"))
    items=con.execute("SELECT * FROM payments ORDER BY id DESC LIMIT 100").fetchall()
    con.close(); return render_template("simple_table.html", title="Payment Management", section="payments", items=items)

@app.route("/reports")
@login_required
def reports():
    today=date.today().isoformat()
    sales_total=rows("SELECT COALESCE(SUM(total),0) n FROM sales")[0]["n"]
    purchase_total=rows("SELECT COALESCE(SUM(total),0) n FROM purchases")[0]["n"]
    stock=rows("SELECT * FROM medicines ORDER BY name")
    expired=rows("SELECT * FROM medicines WHERE expiry_date<>'' AND expiry_date<? ORDER BY expiry_date",(today,))
    return render_template("reports.html", sales_total=sales_total, purchase_total=purchase_total, stock=stock, expired=expired)

if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=5000, debug=False)
    
