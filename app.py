from __future__ import annotations

import csv
import io
import os
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from flask_login import (
    LoginManager,
    UserMixin,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas


BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "billing.db")

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{DB_PATH}"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SECRET_KEY"] = "change-me"
app.config["UPLOAD_FOLDER"] = os.path.join(BASE_DIR, "static", "uploads")
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024


db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"


ROLE_ADMIN = "Admin"
ROLE_STAFF = "Staff"
ROLE_VIEWER = "Viewer"


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default=ROLE_STAFF)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


class Customer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    address = db.Column(db.Text, nullable=False)
    country_id = db.Column(db.Integer, db.ForeignKey("country.id"))
    port_id = db.Column(db.Integer, db.ForeignKey("port.id"))
    gstin = db.Column(db.String(32))
    email = db.Column(db.String(120))
    phone = db.Column(db.String(40))

    country = db.relationship("Country")
    port = db.relationship("Port")


class HSCode(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), unique=True, nullable=False)
    description = db.Column(db.String(200), nullable=False)


class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    hs_code_id = db.Column(db.Integer, db.ForeignKey("hs_code.id"))
    unit = db.Column(db.String(20), default="KG")
    rate = db.Column(db.Numeric(12, 2), default=0)

    hs_code = db.relationship("HSCode")


class Country(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)


class Port(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)


class Invoice(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(50), unique=True, nullable=False)
    invoice_type = db.Column(db.String(30), nullable=False)
    invoice_date = db.Column(db.Date, default=date.today)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False)
    currency = db.Column(db.String(3), nullable=False, default="INR")
    exchange_rate = db.Column(db.Numeric(12, 4), default=1)
    gst_rate = db.Column(db.Numeric(5, 2), default=0)
    freight = db.Column(db.Numeric(12, 2), default=0)
    insurance = db.Column(db.Numeric(12, 2), default=0)
    packing = db.Column(db.Numeric(12, 2), default=0)
    discount = db.Column(db.Numeric(12, 2), default=0)
    notes = db.Column(db.Text)
    created_by_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    customer = db.relationship("Customer")
    created_by = db.relationship("User")


class InvoiceItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("invoice.id"), nullable=False)
    product_name = db.Column(db.String(150), nullable=False)
    hs_code = db.Column(db.String(20))
    quantity = db.Column(db.Numeric(12, 3), default=0)
    unit = db.Column(db.String(20), default="KG")
    rate = db.Column(db.Numeric(12, 2), default=0)

    invoice = db.relationship("Invoice", backref=db.backref("items", lazy=True))


class Setting(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(50), unique=True, nullable=False)
    value = db.Column(db.Text, nullable=False)


@login_manager.user_loader
def load_user(user_id: str) -> Optional[User]:
    return db.session.get(User, int(user_id))


def init_db() -> None:
    db.create_all()
    seed_defaults()


def seed_defaults() -> None:
    if not User.query.first():
        admin = User(username="admin", role=ROLE_ADMIN)
        admin.set_password("admin123")
        db.session.add(admin)

    defaults = {
        "company_name": "SAI EXPORTS AGENCY",
        "company_address": "",
        "company_gstin": "",
        "company_iec": "",
        "company_bank": "",
        "gst_rate": "18",
        "logo_path": "",
        "default_exchange_rate": "83.00",
    }
    for key, value in defaults.items():
        if not Setting.query.filter_by(key=key).first():
            db.session.add(Setting(key=key, value=value))
    db.session.commit()


def get_setting(key: str, default: str = "") -> str:
    setting = Setting.query.filter_by(key=key).first()
    return setting.value if setting else default


def set_setting(key: str, value: str) -> None:
    setting = Setting.query.filter_by(key=key).first()
    if setting:
        setting.value = value
    else:
        db.session.add(Setting(key=key, value=value))
    db.session.commit()


def role_required(*roles: str):
    def decorator(fn):
        from functools import wraps

        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                return login_manager.unauthorized()
            if current_user.role not in roles:
                abort(403)
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def is_domestic_invoice(invoice_type: str, customer: Customer) -> bool:
    if invoice_type.lower().startswith("export"):
        return False
    if invoice_type.lower().startswith("import"):
        return False
    if not customer.country:
        return False
    return customer.country.name.strip().lower() == "india"


def next_invoice_number() -> str:
    prefix = f"INV-{date.today().year}-"
    last = Invoice.query.filter(Invoice.number.like(f"{prefix}%")).order_by(Invoice.id.desc()).first()
    if not last:
        return f"{prefix}0001"
    try:
        last_seq = int(last.number.split("-")[-1])
    except ValueError:
        last_seq = last.id
    return f"{prefix}{last_seq + 1:04d}"


def decimal(value: str | Decimal | None) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    return Decimal(str(value))


def invoice_totals(invoice: Invoice):
    subtotal = sum((item.quantity or 0) * (item.rate or 0) for item in invoice.items)
    freight = decimal(invoice.freight)
    insurance = decimal(invoice.insurance)
    packing = decimal(invoice.packing)
    discount = decimal(invoice.discount)
    taxable = Decimal(subtotal) + freight + insurance + packing - discount
    gst_amount = taxable * (decimal(invoice.gst_rate) / Decimal("100"))
    grand_total = taxable + gst_amount
    return {
        "subtotal": Decimal(subtotal),
        "taxable": taxable,
        "gst_amount": gst_amount,
        "grand_total": grand_total,
    }


def generate_invoice_pdf(invoice: Invoice) -> bytes:
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4

    company_name = get_setting("company_name")
    company_address = get_setting("company_address")
    company_gstin = get_setting("company_gstin")
    company_iec = get_setting("company_iec")
    company_bank = get_setting("company_bank")
    logo_path = get_setting("logo_path")

    # Start y position from top with proper margin
    y = height - 25 * mm

    # Draw logo if exists
    if logo_path:
        abs_logo = os.path.join(BASE_DIR, logo_path) if not logo_path.startswith(BASE_DIR) else logo_path
        if os.path.exists(abs_logo):
            c.drawImage(abs_logo, 20 * mm, height - 35 * mm, width=30 * mm, height=20 * mm, mask="auto")

    # Company details - use fixed y positions that descend properly
    c.setFont("Helvetica-Bold", 14)
    c.drawString(60 * mm, y, company_name)
    y -= 6 * mm
    
    c.setFont("Helvetica", 9)
    for line in company_address.splitlines():
        c.drawString(60 * mm, y, line)
        y -= 4 * mm
    
    c.drawString(60 * mm, y, f"GSTIN: {company_gstin} | IEC: {company_iec}")
    y -= 4 * mm
    c.drawString(60 * mm, y, f"Bank: {company_bank}")
    y -= 8 * mm

    # Invoice type and details
    c.setFont("Helvetica-Bold", 12)
    c.drawString(20 * mm, y, f"INVOICE TYPE: {invoice.invoice_type}")
    y -= 8 * mm

    c.setFont("Helvetica", 9)
    c.drawString(20 * mm, y, f"Invoice No: {invoice.number}")
    c.drawString(120 * mm, y, f"Date: {invoice.invoice_date.strftime('%Y-%m-%d')}")
    y -= 10 * mm

    # Buyer section
    c.setFont("Helvetica-Bold", 9)
    c.drawString(20 * mm, y, "Buyer")
    y -= 4 * mm
    
    c.setFont("Helvetica", 9)
    c.drawString(20 * mm, y, invoice.customer.name)
    y -= 4 * mm
    
    # Handle multi-line address
    addr_lines = invoice.customer.address.splitlines()
    for line in addr_lines:
        c.drawString(20 * mm, y, line)
        y -= 4 * mm
    
    if invoice.customer.country:
        c.drawString(20 * mm, y, f"Country: {invoice.customer.country.name}")
        y -= 4 * mm
    
    if invoice.customer.port:
        c.drawString(20 * mm, y, f"Port: {invoice.customer.port.name}")
        y -= 8 * mm

    # Items table header
    c.setFont("Helvetica-Bold", 9)
    c.drawString(20 * mm, y, "Items")
    y -= 6 * mm
    
    table_x = 20 * mm
    col_widths = [55 * mm, 25 * mm, 20 * mm, 18 * mm, 25 * mm, 25 * mm]
    headers = ["Product", "HS Code", "Qty", "Unit", "Rate", "Amount"]

    c.setFont("Helvetica-Bold", 8)
    x = table_x
    for idx, header in enumerate(headers):
        c.drawString(x + 2, y, header)
        x += col_widths[idx]
    
    # Draw header underline
    c.setStrokeColor(colors.black)
    c.setLineWidth(0.5)
    c.line(table_x, y - 2, table_x + sum(col_widths), y - 2)
    y -= 6 * mm

    # Table rows
    c.setFont("Helvetica", 8)
    row_height = 6 * mm
    min_y = 30 * mm  # Minimum y position before new page
    
    for item in invoice.items:
        if y < min_y:
            c.showPage()
            y = height - 25 * mm
        
        amount = Decimal(item.quantity or 0) * Decimal(item.rate or 0)
        row = [
            item.product_name[:30] if len(item.product_name) > 30 else item.product_name,
            item.hs_code or "",
            f"{item.quantity}",
            item.unit,
            f"{item.rate}",
            f"{amount:.2f}",
        ]
        x = table_x
        for idx, value in enumerate(row):
            c.drawString(x + 2, y, str(value))
            x += col_widths[idx]
        y -= row_height

    # Totals section - positioned at right side
    totals_y = y - 5 * mm
    totals = invoice_totals(invoice)
    
    c.setFont("Helvetica-Bold", 9)
    c.drawRightString(160 * mm, totals_y, f"Subtotal: {totals['subtotal']:.2f} {invoice.currency}")
    totals_y -= 5 * mm
    c.drawRightString(160 * mm, totals_y, f"GST ({invoice.gst_rate}%): {totals['gst_amount']:.2f} {invoice.currency}")
    totals_y -= 5 * mm
    c.drawRightString(160 * mm, totals_y, f"Grand Total: {totals['grand_total']:.2f} {invoice.currency}")

    # Signature section
    y = min(totals_y - 15 * mm, 40 * mm)
    c.setFont("Helvetica", 9)
    c.drawString(20 * mm, y, "Authorized Signature")
    c.line(20 * mm, y - 3 * mm, 70 * mm, y - 3 * mm)

    c.showPage()
    c.save()
    buffer.seek(0)
    return buffer.getvalue()


@app.before_request
def ensure_db():
    if not os.path.exists(DB_PATH):
        init_db()


@app.route("/")
@login_required
def dashboard():
    invoices = Invoice.query.order_by(Invoice.id.desc()).limit(5).all()
    return render_template("dashboard.html", invoices=invoices)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            login_user(user)
            return redirect(url_for("dashboard"))
        flash("Invalid credentials", "error")
    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))


@app.route("/users")
@role_required(ROLE_ADMIN)
def users():
    return render_template("users.html", users=User.query.all())


@app.route("/users/new", methods=["GET", "POST"])
@role_required(ROLE_ADMIN)
def user_new():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        role = request.form.get("role", ROLE_STAFF)
        if not username or not password:
            flash("Username and password required", "error")
        elif User.query.filter_by(username=username).first():
            flash("Username already exists", "error")
        else:
            user = User(username=username, role=role)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            return redirect(url_for("users"))
    return render_template("user_form.html")


@app.route("/users/<int:user_id>/delete", methods=["POST"])
@role_required(ROLE_ADMIN)
def user_delete(user_id: int):
    user = db.session.get(User, user_id)
    if not user:
        abort(404)
    if user.id == current_user.id:
        flash("You cannot delete your own account", "error")
        return redirect(url_for("users"))
    db.session.delete(user)
    db.session.commit()
    return redirect(url_for("users"))


@app.route("/customers")
@login_required
def customers():
    items = Customer.query.order_by(Customer.name).all()
    return render_template("customers.html", customers=items)


@app.route("/customers/new", methods=["GET", "POST"])
@role_required(ROLE_ADMIN, ROLE_STAFF)
def customer_new():
    if request.method == "POST":
        customer = Customer(
            name=request.form.get("name", "").strip(),
            address=request.form.get("address", "").strip(),
            country_id=request.form.get("country_id") or None,
            port_id=request.form.get("port_id") or None,
            gstin=request.form.get("gstin", "").strip(),
            email=request.form.get("email", "").strip(),
            phone=request.form.get("phone", "").strip(),
        )
        db.session.add(customer)
        db.session.commit()
        return redirect(url_for("customers"))
    return render_template(
        "customer_form.html",
        countries=Country.query.order_by(Country.name).all(),
        ports=Port.query.order_by(Port.name).all(),
    )


@app.route("/customers/<int:customer_id>/delete", methods=["POST"])
@role_required(ROLE_ADMIN)
def customer_delete(customer_id: int):
    customer = db.session.get(Customer, customer_id)
    if not customer:
        abort(404)
    db.session.delete(customer)
    db.session.commit()
    return redirect(url_for("customers"))


@app.route("/products")
@login_required
def products():
    return render_template("products.html", products=Product.query.order_by(Product.name).all())


@app.route("/products/new", methods=["GET", "POST"])
@role_required(ROLE_ADMIN, ROLE_STAFF)
def product_new():
    if request.method == "POST":
        product = Product(
            name=request.form.get("name", "").strip(),
            hs_code_id=request.form.get("hs_code_id") or None,
            unit=request.form.get("unit", "KG").strip(),
            rate=decimal(request.form.get("rate")),
        )
        db.session.add(product)
        db.session.commit()
        return redirect(url_for("products"))
    return render_template("product_form.html", hs_codes=HSCode.query.order_by(HSCode.code).all())


@app.route("/products/<int:product_id>/delete", methods=["POST"])
@role_required(ROLE_ADMIN)
def product_delete(product_id: int):
    product = db.session.get(Product, product_id)
    if not product:
        abort(404)
    db.session.delete(product)
    db.session.commit()
    return redirect(url_for("products"))


@app.route("/invoices")
@login_required
def invoices():
    items = Invoice.query.order_by(Invoice.id.desc()).all()
    return render_template("invoices.html", invoices=items)


@app.route("/invoices/new", methods=["GET", "POST"])
@role_required(ROLE_ADMIN, ROLE_STAFF)
def invoice_new():
    if request.method == "POST":
        customer_id = int(request.form.get("customer_id"))
        customer = db.session.get(Customer, customer_id)
        invoice_type = request.form.get("invoice_type")
        currency = request.form.get("currency")
        exchange_rate = decimal(request.form.get("exchange_rate"))
        gst_rate = Decimal("0")
        if is_domestic_invoice(invoice_type, customer):
            gst_rate = decimal(get_setting("gst_rate", "0"))

        invoice = Invoice(
            number=next_invoice_number(),
            invoice_type=invoice_type,
            invoice_date=datetime.strptime(request.form.get("invoice_date"), "%Y-%m-%d").date(),
            customer_id=customer_id,
            currency=currency,
            exchange_rate=exchange_rate,
            gst_rate=gst_rate,
            freight=decimal(request.form.get("freight")),
            insurance=decimal(request.form.get("insurance")),
            packing=decimal(request.form.get("packing")),
            discount=decimal(request.form.get("discount")),
            notes=request.form.get("notes", "").strip(),
            created_by_id=current_user.id,
        )
        db.session.add(invoice)
        db.session.flush()

        product_names = request.form.getlist("product_name")
        hs_codes = request.form.getlist("hs_code")
        quantities = request.form.getlist("quantity")
        units = request.form.getlist("unit")
        rates = request.form.getlist("rate")

        for idx in range(len(product_names)):
            name = product_names[idx].strip()
            if not name:
                continue
            item = InvoiceItem(
                invoice_id=invoice.id,
                product_name=name,
                hs_code=hs_codes[idx].strip(),
                quantity=decimal(quantities[idx]),
                unit=units[idx].strip(),
                rate=decimal(rates[idx]),
            )
            db.session.add(item)

        db.session.commit()
        return redirect(url_for("invoice_view", invoice_id=invoice.id))

    return render_template(
        "invoice_form.html",
        customers=Customer.query.order_by(Customer.name).all(),
        products=Product.query.order_by(Product.name).all(),
        invoice_number=next_invoice_number(),
        today=date.today().strftime("%Y-%m-%d"),
        default_exchange_rate=get_setting("default_exchange_rate", "1"),
    )


@app.route("/invoices/<int:invoice_id>")
@login_required
def invoice_view(invoice_id: int):
    invoice = db.session.get(Invoice, invoice_id)
    if not invoice:
        abort(404)
    totals = invoice_totals(invoice)
    return render_template("invoice_view.html", invoice=invoice, totals=totals)


@app.route("/invoices/<int:invoice_id>/delete", methods=["POST"])
@role_required(ROLE_ADMIN)
def invoice_delete(invoice_id: int):
    invoice = db.session.get(Invoice, invoice_id)
    if not invoice:
        abort(404)
    db.session.delete(invoice)
    db.session.commit()
    return redirect(url_for("invoices"))


@app.route("/invoices/<int:invoice_id>/pdf")
@login_required
def invoice_pdf(invoice_id: int):
    invoice = db.session.get(Invoice, invoice_id)
    if not invoice:
        abort(404)
    pdf_bytes = generate_invoice_pdf(invoice)
    return send_file(
        io.BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{invoice.number}.pdf",
    )


@app.route("/reports")
@login_required
def reports():
    report_type = request.args.get("type", "monthly")
    if request.args.get("format") == "csv":
        return reports_csv(report_type)

    monthly = db.session.execute(
        db.text(
            """
            SELECT strftime('%Y-%m', invoice_date) as month,
                   SUM(CASE WHEN invoice.currency = 'USD'
                       THEN rate * quantity * invoice.exchange_rate
                       ELSE rate * quantity END) as total
            FROM invoice_item
            JOIN invoice ON invoice.id = invoice_item.invoice_id
            WHERE invoice.invoice_type LIKE 'Export%'
            GROUP BY month
            ORDER BY month DESC
            """
        )
    ).all()

    buyer = db.session.execute(
        db.text(
            """
            SELECT customer.name as buyer,
                   SUM(CASE WHEN invoice.currency = 'USD'
                       THEN rate * quantity * invoice.exchange_rate
                       ELSE rate * quantity END) as total
            FROM invoice_item
            JOIN invoice ON invoice.id = invoice_item.invoice_id
            JOIN customer ON customer.id = invoice.customer_id
            GROUP BY buyer
            ORDER BY total DESC
            """
        )
    ).all()

    country = db.session.execute(
        db.text(
            """
            SELECT country.name as country,
                   SUM(CASE WHEN invoice.currency = 'USD'
                       THEN rate * quantity * invoice.exchange_rate
                       ELSE rate * quantity END) as total
            FROM invoice_item
            JOIN invoice ON invoice.id = invoice_item.invoice_id
            JOIN customer ON customer.id = invoice.customer_id
            LEFT JOIN country ON country.id = customer.country_id
            GROUP BY country
            ORDER BY total DESC
            """
        )
    ).all()

    hs_summary = db.session.execute(
        db.text(
            """
            SELECT hs_code as hs,
                   SUM(CASE WHEN invoice.currency = 'USD'
                       THEN rate * quantity * invoice.exchange_rate
                       ELSE rate * quantity END) as total
            FROM invoice_item
            JOIN invoice ON invoice.id = invoice_item.invoice_id
            GROUP BY hs
            ORDER BY total DESC
            """
        )
    ).all()

    return render_template(
        "reports.html",
        monthly=monthly,
        buyer=buyer,
        country=country,
        hs_summary=hs_summary,
    )


def reports_csv(report_type: str):
    output = io.StringIO()
    writer = csv.writer(output)

    if report_type == "buyer":
        writer.writerow(["Buyer", "Total"])
        rows = db.session.execute(
            db.text(
                """
                SELECT customer.name as buyer,
                       SUM(CASE WHEN invoice.currency = 'USD'
                           THEN rate * quantity * invoice.exchange_rate
                           ELSE rate * quantity END) as total
                FROM invoice_item
                JOIN invoice ON invoice.id = invoice_item.invoice_id
                JOIN customer ON customer.id = invoice.customer_id
                GROUP BY buyer
                ORDER BY total DESC
                """
            )
        ).all()
        for row in rows:
            writer.writerow(row)
        filename = "buyer_report.csv"
    elif report_type == "country":
        writer.writerow(["Country", "Total"])
        rows = db.session.execute(
            db.text(
                """
                SELECT country.name as country,
                       SUM(CASE WHEN invoice.currency = 'USD'
                           THEN rate * quantity * invoice.exchange_rate
                           ELSE rate * quantity END) as total
                FROM invoice_item
                JOIN invoice ON invoice.id = invoice_item.invoice_id
                JOIN customer ON customer.id = invoice.customer_id
                LEFT JOIN country ON country.id = customer.country_id
                GROUP BY country
                ORDER BY total DESC
                """
            )
        ).all()
        for row in rows:
            writer.writerow(row)
        filename = "country_report.csv"
    elif report_type == "hs":
        writer.writerow(["HS Code", "Total"])
        rows = db.session.execute(
            db.text(
                """
                SELECT hs_code as hs,
                       SUM(CASE WHEN invoice.currency = 'USD'
                           THEN rate * quantity * invoice.exchange_rate
                           ELSE rate * quantity END) as total
                FROM invoice_item
                JOIN invoice ON invoice.id = invoice_item.invoice_id
                GROUP BY hs
                ORDER BY total DESC
                """
            )
        ).all()
        for row in rows:
            writer.writerow(row)
        filename = "hs_report.csv"
    else:
        writer.writerow(["Month", "Total"])
        rows = db.session.execute(
            db.text(
                """
                SELECT strftime('%Y-%m', invoice_date) as month,
                       SUM(CASE WHEN invoice.currency = 'USD'
                           THEN rate * quantity * invoice.exchange_rate
                           ELSE rate * quantity END) as total
                FROM invoice_item
                JOIN invoice ON invoice.id = invoice_item.invoice_id
                WHERE invoice.invoice_type LIKE 'Export%'
                GROUP BY month
                ORDER BY month DESC
                """
            )
        ).all()
        for row in rows:
            writer.writerow(row)
        filename = "monthly_export_report.csv"

    output.seek(0)
    return send_file(
        io.BytesIO(output.getvalue().encode("utf-8")),
        mimetype="text/csv",
        as_attachment=True,
        download_name=filename,
    )


@app.route("/settings", methods=["GET", "POST"])
@role_required(ROLE_ADMIN)
def settings():
    if request.method == "POST":
        set_setting("company_name", request.form.get("company_name", ""))
        set_setting("company_address", request.form.get("company_address", ""))
        set_setting("company_gstin", request.form.get("company_gstin", ""))
        set_setting("company_iec", request.form.get("company_iec", ""))
        set_setting("company_bank", request.form.get("company_bank", ""))
        set_setting("gst_rate", request.form.get("gst_rate", "0"))
        set_setting("default_exchange_rate", request.form.get("default_exchange_rate", "1"))

        file = request.files.get("logo")
        if file and file.filename:
            filename = secure_filename(file.filename)
            save_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
            file.save(save_path)
            rel_path = os.path.relpath(save_path, BASE_DIR)
            set_setting("logo_path", rel_path)
        flash("Settings updated", "success")
        return redirect(url_for("settings"))

    settings_map = {s.key: s.value for s in Setting.query.all()}
    return render_template("settings.html", settings=settings_map)


@app.route("/hs-codes", methods=["GET", "POST"])
@role_required(ROLE_ADMIN)
def hs_codes():
    if request.method == "POST":
        code = request.form.get("code", "").strip()
        description = request.form.get("description", "").strip()
        if code and description:
            db.session.add(HSCode(code=code, description=description))
            db.session.commit()
        return redirect(url_for("hs_codes"))
    return render_template("hs_codes.html", hs_codes=HSCode.query.order_by(HSCode.code).all())


@app.route("/hs-codes/<int:code_id>/delete", methods=["POST"])
@role_required(ROLE_ADMIN)
def hs_code_delete(code_id: int):
    code = db.session.get(HSCode, code_id)
    if not code:
        abort(404)
    db.session.delete(code)
    db.session.commit()
    return redirect(url_for("hs_codes"))


@app.route("/countries", methods=["GET", "POST"])
@role_required(ROLE_ADMIN)
def countries():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if name:
            db.session.add(Country(name=name))
            db.session.commit()
        return redirect(url_for("countries"))
    return render_template("countries.html", countries=Country.query.order_by(Country.name).all())


@app.route("/countries/<int:country_id>/delete", methods=["POST"])
@role_required(ROLE_ADMIN)
def country_delete(country_id: int):
    country = db.session.get(Country, country_id)
    if not country:
        abort(404)
    db.session.delete(country)
    db.session.commit()
    return redirect(url_for("countries"))


@app.route("/ports", methods=["GET", "POST"])
@role_required(ROLE_ADMIN)
def ports():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if name:
            db.session.add(Port(name=name))
            db.session.commit()
        return redirect(url_for("ports"))
    return render_template("ports.html", ports=Port.query.order_by(Port.name).all())


@app.route("/ports/<int:port_id>/delete", methods=["POST"])
@role_required(ROLE_ADMIN)
def port_delete(port_id: int):
    port = db.session.get(Port, port_id)
    if not port:
        abort(404)
    db.session.delete(port)
    db.session.commit()
    return redirect(url_for("ports"))


@app.errorhandler(403)
def forbidden(_):
    return render_template("403.html"), 403


if __name__ == "__main__":
    with app.app_context():
        init_db()
    app.run(debug=True)
