from flask import Flask, render_template, request, jsonify, redirect, url_for, session, abort, flash
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from werkzeug.utils import secure_filename
from datetime import datetime
import secrets
import os
from types import SimpleNamespace
import random

app = Flask(__name__)
app.secret_key = "supersecretkey"

# -------------------- DATABASE --------------------
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///shipping.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
UPLOAD_FOLDER = "static/uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

db = SQLAlchemy(app)
migrate = Migrate(app, db)

# Example in-memory "database"

# -------------------- MODELS --------------------
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    name = db.Column(db.String(100))
    password = db.Column(db.String(200))  # hashed password if you implement login
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Relationships
    orders = db.relationship("Order", backref="user", lazy=True)
    payments = db.relationship("Payment", backref="user", lazy=True)

    def to_dict(self):
        return {
            "id": self.id,
            "email": self.email,
            "name": self.name,
            "created_at": self.created_at.strftime("%Y-%m-%d %H:%M"),
            "orders_count": len(self.orders)
        }

class Order(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))  # link to User
    sender_name = db.Column(db.String(100))
    sender_email = db.Column(db.String(100))
    receiver_name = db.Column(db.String(100))
    receiver_email = db.Column(db.String(100))
    item_description = db.Column(db.String(200))
    weight = db.Column(db.Float)
    shipping_fee = db.Column(db.Float)
    tracking_code = db.Column(db.String(50), unique=True)
    payment_status = db.Column(db.String(20), default="Pending")
    order_status = db.Column(db.String(20), default="Processing")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "sender_name": self.sender_name,
            "sender_email": self.sender_email,
            "receiver_name": self.receiver_name,
            "receiver_email": self.receiver_email,
            "item_description": self.item_description,
            "weight": self.weight,
            "shipping_fee": self.shipping_fee,
            "tracking_code": self.tracking_code,
            "payment_status": self.payment_status,
            "order_status": self.order_status,
            "created_at": self.created_at.isoformat() if self.created_at else None
        }


class Payment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)  # link to User
    method = db.Column(db.String(50), nullable=False)
    txid = db.Column(db.String(120), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    proof_filename = db.Column(db.String(200), nullable=False)
    notes = db.Column(db.Text)
    status = db.Column(db.String(20), default="Pending")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


# -------------------- ADMIN AUTH --------------------
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "password123"

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")
        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            session["admin_logged_in"] = True
            return redirect(url_for("admin_dashboard"))
        else:
            return render_template("admin_login.html", error="Invalid credentials")
    return render_template("admin_login.html")


@app.route("/admin/logout")
def admin_logout():
    session.pop("admin_logged_in", None)
    return redirect(url_for("admin_login"))


# --- Admin Payments Page ---
@app.route("/admin/payments")
def admin_payments_page():
    if not session.get("admin_logged_in"):
        return redirect("/admin/login")
    return render_template("admin_payments.html")

# --- Admin Users Page ---
@app.route("/admin/users")
def admin_users_page():
    if not session.get("admin_logged_in"):
        return redirect("/admin/login")
    return render_template("admin_users.html")

# API endpoints
@app.route("/api/admin/users")
def api_admin_users():
    if not session.get("admin_logged_in"):
        return jsonify({"error": "Unauthorized"}), 403

    users = User.query.order_by(User.created_at.desc()).all()
    return jsonify([u.to_dict() for u in users])



@app.route("/api/admin/payments")
def api_admin_payments():   # <-- different function name
    if not session.get("admin_logged_in"):
        return jsonify({"error": "Unauthorized"}), 403
    
    payments = Payment.query.order_by(Payment.created_at.desc()).all()
    return jsonify([{
        "id": p.id,
        "user_email": p.user.email,
        "amount": p.amount,
        "method": p.method,
        "status": p.status,
        "created_at": p.created_at.strftime("%Y-%m-%d %H:%M")
    } for p in payments])


@app.route("/api/admin/orders")
def admin_orders():
    if not session.get("admin_logged_in"):
        return jsonify({"error": "Unauthorized"}), 403
    db_orders = Order.query.order_by(Order.created_at.desc()).all()
    return jsonify([o.to_dict() for o in db_orders])



@app.route("/api/admin/order/<int:order_id>/update", methods=["POST"])
def update_order(order_id):
    if not session.get("admin_logged_in"):
        return jsonify({"error": "Unauthorized"}), 403

    order = Order.query.get_or_404(order_id)
    data = request.get_json()
    action = data.get("action")

    if action == "mark_paid":
        order.payment_status = "Paid"
    elif action == "in_transit":
        order.order_status = "In Transit"
    elif action == "delivered":
        order.order_status = "Delivered"
    elif action == "refund":
        order.payment_status = "Refunded"
        order.order_status = "Cancelled"

    # Save tracking update
    update = TrackingUpdate(
        order_id=order.id,
        status=order.order_status,
        location="System Update",
        note=f"Admin set action: {action}"
    )
    db.session.add(update)
    db.session.commit()

    return jsonify({"message": "Order updated", "order": order.to_dict()}), 200

@app.route("/api/admin/users")
def admin_users():
    if not session.get("admin_logged_in"):
        return jsonify({"error": "Unauthorized"}), 403
    
    users = User.query.order_by(User.created_at.desc()).all()
    return jsonify([{
        "id": u.id,
        "email": u.email,
        "created_at": u.created_at.strftime("%Y-%m-%d %H:%M:%S"),
        "orders_count": len(u.orders)
    } for u in users])



# -------------------- ROUTES --------------------
@app.route("/")
@app.route("/index")
def index():
    tracking_code = request.args.get("tracking")
    order_obj = None
    if tracking_code:
        order_model = Order.query.filter_by(tracking_code=tracking_code).first()
        if order_model:
            order_obj = SimpleNamespace(**order_model.to_dict())
    return render_template("index.html", order=order_obj)


@app.route("/about")
def about():
    return render_template("about.html")


@app.route("/order")
def order_page():
    return render_template("order.html")




@app.route("/payment/<tracking_code>")
def payment_page(tracking_code):
    order_model = Order.query.filter_by(tracking_code=tracking_code).first()
    if order_model:
        return render_template("payment.html", order=order_model)
    abort(404)


@app.route("/submit_payment", methods=["POST"])
def submit_payment():
    method_used = request.form.get("method_used")
    txid = request.form.get("txid")
    amount = request.form.get("amount")
    notes = request.form.get("notes")

    proof_file = request.files.get("proof")
    proof_filename = None

    if proof_file:
        filename = secure_filename(proof_file.filename)
        proof_filename = f"{txid}_{filename}"
        proof_path = os.path.join(app.config["UPLOAD_FOLDER"], proof_filename)
        proof_file.save(proof_path)

    # Save payment record
    payment = Payment(
        user_id=session.get("user_id"),  # assumes user login/session
        method=method_used,
        transaction_ref=txid,
        amount=amount,
        status="pending",
        notes=notes,
        proof=proof_filename
    )
    db.session.add(payment)
    db.session.commit()

    return render_template("success.html", message="✅ Payment submitted successfully. Pending admin confirmation.")


# -------------------- ORDER CREATION --------------------
@app.route("/create_order", methods=["POST"])
def create_order():
    data = request.get_json()
    sender_name = data.get("sender_name")
    sender_email = data.get("sender_email")
    receiver_name = data.get("receiver_name")
    receiver_email = data.get("receiver_email")
    item_description = data.get("item_description")
    weight = float(data.get("weight", 0))
    speed = data.get("deliverySpeed", "standard")

    if speed == "express":
        shipping_fee = weight * 300 if weight >= 0.9 else 70
    else:
        shipping_fee = weight * 140 if weight >= 0.5 else 80

    tracking_code = "TRK" + secrets.token_hex(4).upper()

    new_order = Order(
        sender_name=sender_name,
        sender_email=sender_email,
        receiver_name=receiver_name,
        receiver_email=receiver_email,
        item_description=item_description,
        weight=weight,
        shipping_fee=shipping_fee,
        tracking_code=tracking_code
    )
    db.session.add(new_order)
    db.session.commit()

    return jsonify({"tracking_code": tracking_code})


# -------------------- CONFIRM PAGE --------------------
@app.route("/confirm/<tracking_id>")
def confirm(tracking_id):
    order_model = Order.query.filter_by(tracking_code=tracking_id).first()
    if order_model:
        return render_template("confirm.html", order=order_model)
    return render_template("confirm.html", order=None, error="Order not found")


@app.route("/payment", methods=["GET", "POST"])
def payment():
    if request.method == "POST":
        method = request.form.get("method")
        txid = request.form.get("txid")
        amount = request.form.get("amount")
        notes = request.form.get("notes")

        proof = request.files["proof"]
        filename = secure_filename(proof.filename)
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        proof.save(filepath)

        new_payment = Payment(
            user_id=1,  # replace with session user if you implement login
            method=method,
            txid=txid,
            amount=float(amount),
            proof_filename=filename,
            notes=notes
        )
        db.session.add(new_payment)
        db.session.commit()

        flash("Payment submitted successfully! Awaiting admin confirmation.", "success")
        return redirect(url_for("payment"))

    return render_template("payment.html")


# -------------------- TRACKING API --------------------
@app.route("/api/track")
def track_api():
    tracking_number = request.args.get("tracking_number")
    if not tracking_number:
        return jsonify({"error": "Tracking number is required"}), 400

    order = Order.query.filter_by(tracking_code=tracking_number).first()
    if not order:
        return jsonify({"error": "Order not found"}), 404

    history = []
    for update in order.tracking_updates:
        history.append({
            "status": update.status,
            "location": update.location,
            "note": update.note,
            "time": update.timestamp.strftime("%Y-%m-%d %H:%M")
        })

    return jsonify({
        "tracking_number": order.tracking_code,
        "item_description": order.item_description,
        "order_status": order.order_status,
        "payment_status": order.payment_status,
        "history": history
    })


@app.route("/track")
def track_page():
    return render_template("track.html")

# -------------------- PAYMENT SIMULATION --------------------
@app.route("/pay_order/<tracking_code>", methods=["POST"])
def pay_order(tracking_code):
    order_model = Order.query.filter_by(tracking_code=tracking_code).first()
    if not order_model:
        return jsonify({"error": "Order not found"}), 404

    if order_model.payment_status == "Pending":
        order_model.payment_status = "Paid"
        order_model.order_status = "Awaiting Admin Confirmation"
        db.session.commit()
        return jsonify({"message": "Payment submitted. Awaiting admin verification."})
    return jsonify({"message": "Payment already processed."})


# -------------------- ADMIN PANEL --------------------
@app.route("/admin")
def admin_dashboard():
    if not session.get("admin_logged_in"):
        return redirect(url_for("admin_login"))
    return render_template("admin.html")


# -------------------- INIT DB --------------------
if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    app.run(debug=True, port=5002)
