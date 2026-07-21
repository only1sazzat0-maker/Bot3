import os
import sqlite3
import uuid
import json
import time
import threading
import random
import string
import requests
import telebot
from telebot import types
from datetime import datetime

# --- Configuration ---
API_TOKEN    = "8885032469:AAHTgN2_qyCniiruAKDtzDlWgMj-jOqnx_8"
G2BULK_KEY   = "e5519a3551c85a68d49c39c1c2acbf9cbdcd2d75761f85e3add3ec6ae5a127d6"  
ADMIN_ID     = 8766653823
BASE_URL     = "https://api.g2bulk.com/v1"
FF_CODE      = "freefire_bd"
DB_PATH      = "users.db"
FF_FILE      = "prices_ff.json"

# --- ZiniPay Configuration ---
ZINIPAY_API_KEY = "a345b7cda077ec8c676faeb3ed74cb76e41c0886fbda4e69"
ZINIPAY_BASE_URL = "https://api.zinipay.com"
ZINIPAY_REDIRECT_URL = "https://t.me/freefiretopup_bd_bot"

bot = telebot.TeleBot(API_TOKEN)

def HEADERS():
    return {"X-API-Key": G2BULK_KEY, "Content-Type": "application/json"}

# --- Utility ---
def f_num(n):
    try:
        n = float(n)
        return int(n) if n == int(n) else n
    except: 
        return n

def generate_serial():
    return "#" + "".join(random.choices(string.ascii_uppercase + string.digits, k=8))

# --- Default FF Packages ---
DEFAULT_FF = {
    "ff_25d":    {"name": "25 Diamond",         "price": 21,   "api_name": "25",                "stock_out": False},
    "ff_50d":    {"name": "50 Diamond",         "price": 35,   "api_name": "50",                "stock_out": False},
    "ff_115d":   {"name": "115 Diamond",        "price": 78,   "api_name": "115",               "stock_out": False},
    "ff_240d":   {"name": "240 Diamond",        "price": 156,  "api_name": "240",               "stock_out": False},
    "ff_610d":   {"name": "610 Diamond",        "price": 390,  "api_name": "610",               "stock_out": False},
    "ff_1240d":  {"name": "1240 Diamond",       "price": 785,  "api_name": "1240",              "stock_out": False},
    "ff_2530d":  {"name": "2530 Diamond",       "price": 1590, "api_name": "2530",              "stock_out": False},
    "ff_weekly": {"name": "Weekly Membership",  "price": 157,  "api_name": "Weekly Membership", "stock_out": False},
    "ff_monthly":{"name": "Monthly Membership", "price": 780,  "api_name": "Monthly Membership","stock_out": False},
}

def load_pkgs(path, default):
    if os.path.exists(path):
        with open(path) as f:
            d = json.load(f)
        for k in d:
            d[k].setdefault("stock_out", False)
        return d
    return {k: dict(v) for k, v in default.items()}

def save_pkgs(path, pkgs):
    with open(path, "w") as f: 
        json.dump(pkgs, f)

FF_PKG = load_pkgs(FF_FILE, DEFAULT_FF)

# --- Database Setup ---
def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, name TEXT, balance REAL DEFAULT 0)")
    c.execute("""CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER, game TEXT DEFAULT 'Free Fire',
        package TEXT, player_id TEXT, player_name TEXT,
        price REAL, status TEXT, order_ref TEXT, date TEXT,
        serial_no TEXT, fail_reason TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS deposits (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER, amount REAL, method TEXT,
        trx_id TEXT, status TEXT, date TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS pending_payments (
        user_id INTEGER PRIMARY KEY,
        amount REAL, invoice_id TEXT, created_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS pending_manual_payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER, amount REAL, method TEXT, 
        trx_id TEXT, status TEXT, date TEXT)""")
    
    # Update older databases safely
    for col in [("game", "TEXT DEFAULT 'Free Fire'"), ("order_ref", "TEXT"), ("serial_no", "TEXT"), ("fail_reason", "TEXT")]:
        try: c.execute(f"ALTER TABLE orders ADD COLUMN {col[0]} {col[1]}")
        except: pass
    
    conn.commit()
    conn.close()

def get_balance(uid):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT balance FROM users WHERE user_id=?", (uid,))
    r = c.fetchone()
    conn.close()
    return r[0] if r else 0

def update_balance(uid, amount, name="Unknown"):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO users (user_id, name, balance) VALUES (?,?,0)", (uid, name))
    c.execute("UPDATE users SET balance = balance + ? WHERE user_id=?", (amount, uid))
    conn.commit()
    conn.close()

def get_total_orders():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT COUNT(id) FROM orders")
    count = c.fetchone()[0]
    conn.close()
    return count + 1

def log_order(uid, game, package, player_id, player_name, price, status, order_ref="", serial_no="", fail_reason=""):
    date_str = datetime.now().strftime("%d-%m-%Y %I:%M %p")
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""INSERT INTO orders (user_id, game, package, player_id, player_name, price, status, order_ref, date, serial_no, fail_reason) 
                 VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
              (uid, game, package, player_id, player_name, price, status, order_ref, date_str, serial_no, fail_reason))
    order_db_id = c.lastrowid
    conn.commit()
    conn.close()
    return order_db_id

def update_order_status(serial_no, status, fail_reason="", order_ref=""):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("UPDATE orders SET status=?, fail_reason=?, order_ref=? WHERE serial_no=?", (status, fail_reason, order_ref, serial_no))
    conn.commit()
    conn.close()

def get_order_by_serial(serial_no):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT * FROM orders WHERE serial_no=?", (serial_no,))
    row = c.fetchone()
    conn.close()
    return row

def get_user_name(uid):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT name FROM users WHERE user_id=?", (uid,))
    r = c.fetchone()
    conn.close()
    return r[0] if r else f"User_{uid}"

def log_deposit(uid, amount, method, trx, status):
    date_str = datetime.now().strftime("%d-%m-%Y %I:%M %p")
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""INSERT INTO deposits (user_id, amount, method, trx_id, status, date) 
                 VALUES (?,?,?,?,?,?)""",
              (uid, amount, method, trx, status, date_str))
    conn.commit()
    conn.close()

def save_pending_payment(uid, amount, invoice_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO pending_payments (user_id, amount, invoice_id, created_at) VALUES (?,?,?,?)",
              (uid, amount, invoice_id, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def get_pending_payment(uid):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT amount, invoice_id FROM pending_payments WHERE user_id=?", (uid,))
    r = c.fetchone()
    conn.close()
    return r if r else None

def delete_pending_payment(uid):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("DELETE FROM pending_payments WHERE user_id=?", (uid,))
    conn.commit()
    conn.close()

def save_pending_manual(uid, amount, method, trx_id):
    date_str = datetime.now().strftime("%d-%m-%Y %I:%M %p")
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""INSERT INTO pending_manual_payments (user_id, amount, method, trx_id, status, date) 
                 VALUES (?,?,?,?,?,?)""",
              (uid, amount, method, trx_id, "Pending", date_str))
    conn.commit()
    conn.close()
    return c.lastrowid

def get_pending_manual_payments():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""SELECT id, user_id, amount, method, trx_id, date 
                 FROM pending_manual_payments WHERE status='Pending' ORDER BY id DESC""")
    rows = c.fetchall()
    conn.close()
    return rows

def update_manual_payment_status(payment_id, status):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("UPDATE pending_manual_payments SET status=? WHERE id=?", (status, payment_id))
    conn.commit()
    conn.close()

def create_zinipay_invoice(uid, amount, name="Customer"):
    try:
        payload = {
            "cus_name": str(name)[:45],
            "cus_email": f"user{uid}@example.com",
            "amount": float(amount),
            "metadata": {"order_id": f"ORD-{uid}-{int(time.time())}", "customer_id": str(uid)},
            "redirect_url": ZINIPAY_REDIRECT_URL,
            "cancel_url": ZINIPAY_REDIRECT_URL
        }
        response = requests.post(f"{ZINIPAY_BASE_URL}/v1/payment/create", json=payload,
            headers={"zini-api-key": ZINIPAY_API_KEY, "Content-Type": "application/json"}, timeout=30)
        data = response.json()
        if data.get("status") is True and data.get("payment_url"):
            return data["payment_url"], data["payment_url"].split('/')[-1], "Success"
        return None, None, data.get("message", "Error")
    except Exception as e:
        return None, None, str(e)

def verify_zinipay_payment(invoice_id):
    try:
        response = requests.post(f"{ZINIPAY_BASE_URL}/v1/payment/verify", json={"invoice_id": invoice_id},
            headers={"zini-api-key": ZINIPAY_API_KEY, "Content-Type": "application/json"}, timeout=30)
        if response.status_code == 200: return response.json()
    except: pass
    return None

def poll_zinipay_payment(uid, invoice_id, amount, chat_id):
    def _run():
        for _ in range(60):
            time.sleep(10)
            try:
                data = verify_zinipay_payment(invoice_id)
                if data and data.get("status") == "COMPLETED":
                    pending = get_pending_payment(uid)
                    if pending and pending[1] == invoice_id:
                        update_balance(uid, amount)
                        log_deposit(uid, amount, "ZiniPay Auto", invoice_id, "Complete")
                        delete_pending_payment(uid)
                        bot.send_message(chat_id, f"✅ Payment Successful!\n💰 {f_num(amount)} TK added.\nNew Balance: {f_num(get_balance(uid))} TK")
                        return
                elif data and data.get("status") in ["FAILED", "CANCELED"]:
                    delete_pending_payment(uid)
                    return
            except: pass
    threading.Thread(target=_run, daemon=True).start()

# --- Format Order Messages ---
def get_order_msg(order_no, serial, t_name, uid, game, p_name, p_id, pkg, price, date_str, status, reason=""):
    msg = (f"Topup Number: {order_no}\n"
           f"📋 Serial NO: {serial}\n"
           f"👤 User: {t_name}\n"
           f"🆔 User ID: `{uid}`\n"
           f"🎮 Game: {game}\n"
           f"👤 Player Name: {p_name}\n"
           f"🆔 Player ID: {p_id}\n"
           f"💎 Package: {pkg}\n"
           f"💰 Price: {f_num(price)} TK\n"
           f"📅 Time: {date_str}\n"
           f"📌 Status: {status}")
    if reason:
        msg += f" ({reason})"
    return msg

# --- Check Order API Polling ---
def poll_order(order_id, chat_id, serial, pkg_name, price, uid, order_no, t_name, p_name, p_id, date_str):
    def _run():
        for _ in range(40):
            time.sleep(4)
            try:
                res = requests.post(f"{BASE_URL}/games/order/status", json={"order_id": order_id}, headers=HEADERS(), timeout=10).json()
                status = str(res.get("status", "")).upper()
                if status == "COMPLETED":
                    update_order_status(serial, "Complete")
                    user_msg = f"✅ Order Complete!\n💎 {pkg_name} successfully added.\n📋 Serial NO: {serial}"
                    bot.send_message(chat_id, user_msg)
                    
                    admin_msg = get_order_msg(order_no, serial, t_name, uid, "Free Fire", p_name, p_id, pkg_name, price, date_str, "Complete")
                    bot.send_message(ADMIN_ID, admin_msg, parse_mode="Markdown")
                    return
                elif status in ("FAILED", "REFUNDED"):
                    fail_reason = res.get('message', 'Failed by server')
                    update_order_status(serial, "Canceled", fail_reason)
                    update_balance(uid, price)
                    
                    user_msg = (f"❌ Order Failed!\n📋 Serial NO: {serial}\n"
                                f"Reason: {fail_reason}\n{f_num(price)} TK Refunded to your balance.")
                    bot.send_message(chat_id, user_msg)
                    
                    admin_msg = get_order_msg(order_no, serial, t_name, uid, "Free Fire", p_name, p_id, pkg_name, price, date_str, "Canceled", fail_reason)
                    bot.send_message(ADMIN_ID, admin_msg, parse_mode="Markdown")
                    return
            except: pass
    threading.Thread(target=_run, daemon=True).start()

# --- Background Worker for "Looking" Orders ---
def retry_looking_orders():
    while True:
        time.sleep(60) 
        try:
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            c.execute("SELECT * FROM orders WHERE status='Looking'")
            looking_orders = c.fetchall()
            conn.close()
            
            for row in looking_orders:
                db_id, uid, game, pkg_name, p_id, p_name, price, status, order_ref, date_str, serial, reason = row
                
                api_pkg = None
                for k, v in FF_PKG.items():
                    if v['name'] == pkg_name:
                        api_pkg = v['api_name']
                        break
                
                if not api_pkg: continue

                hdrs = {**HEADERS(), "X-Idempotency-Key": str(uuid.uuid4())}
                payload = {"catalogue_name": api_pkg, "player_id": p_id}
                
                res = requests.post(f"{BASE_URL}/games/{FF_CODE}/order", json=payload, headers=hdrs, timeout=15).json()
                t_name = get_user_name(uid)
                order_no = "Looking_Retry" 

                if res.get("success"):
                    new_order_id = (res.get("order") or {}).get("order_id") or res.get("order_id")
                    update_order_status(serial, "Processing", "", str(new_order_id or ""))
                    
                    bot.send_message(uid, f"⏳ Your pending order ({serial}) is now Processing...")
                    if new_order_id:
                        poll_order(new_order_id, uid, serial, pkg_name, price, uid, order_no, t_name, p_name, p_id, date_str)
                else:
                    msg = res.get("message", "").lower()
                    if "balance" in msg or "fund" in msg:
                        pass 
                    else:
                        fail_reason = res.get("message", "API Error")
                        update_order_status(serial, "Canceled", fail_reason)
                        update_balance(uid, price) 
                        
                        user_msg = (f"❌ Order Failed!\n📋 Serial NO: {serial}\n"
                                    f"Reason: {fail_reason}\n{f_num(price)} TK Refunded.")
                        bot.send_message(uid, user_msg)
                        admin_msg = get_order_msg(order_no, serial, t_name, uid, "Free Fire", p_name, p_id, pkg_name, price, date_str, "Canceled", fail_reason)
                        bot.send_message(ADMIN_ID, admin_msg, parse_mode="Markdown")
        except Exception as e:
            print(f"Retry Thread Error: {e}")

threading.Thread(target=retry_looking_orders, daemon=True).start()

# --- Keyboards ---
def main_menu():
    m = types.ReplyKeyboardMarkup(row_width=2, resize_keyboard=True)
    m.add(types.KeyboardButton("💎 ID Code Topup"))
    m.add(types.KeyboardButton("💰 Balance"), types.KeyboardButton("➕ Add Balance"))
    m.add(types.KeyboardButton("📜 History"),  types.KeyboardButton("📞 Support"))
    return m

def ff_pkg_menu():
    m = types.ReplyKeyboardMarkup(row_width=2, resize_keyboard=True)
    buttons = []
    for v in FF_PKG.values():
        if v.get("stock_out"):
            buttons.append(types.KeyboardButton(f"🚫 {v['name']} (Stock Out)"))
        else:
            buttons.append(types.KeyboardButton(f"💎 {v['name']} - {f_num(v['price'])} TK"))
    m.add(*buttons)
    m.add(types.KeyboardButton("🔙 Main Menu"))
    return m

def confirm_menu():
    m = types.ReplyKeyboardMarkup(row_width=2, resize_keyboard=True)
    m.add(types.KeyboardButton("✅ Confirm Order"), types.KeyboardButton("❌ Cancel Order"))
    return m

def payment_menu():
    m = types.ReplyKeyboardMarkup(row_width=2, resize_keyboard=True)
    m.add(types.KeyboardButton("💳 Auto payment")) # Update Button Name
    m.add(types.KeyboardButton("💵 Bkash"), types.KeyboardButton("💵 Nagad"))
    m.add(types.KeyboardButton("🔙 Main Menu"))
    return m

def history_menu():
    m = types.ReplyKeyboardMarkup(row_width=2, resize_keyboard=True)
    m.add(types.KeyboardButton("📦 Order History"), types.KeyboardButton("💵 Add Money History"))
    m.add(types.KeyboardButton("🔙 Main Menu"))
    return m

def support_keyboard():
    m = types.InlineKeyboardMarkup(row_width=1)
    m.add(types.InlineKeyboardButton("📢 Join Channel",    url="https://t.me/freefiretopup_bd"))
    m.add(types.InlineKeyboardButton("👨‍💻 Support Admin", url="https://t.me/sazzat_20"))
    return m

def admin_menu():
    m = types.ReplyKeyboardMarkup(row_width=2, resize_keyboard=True)
    m.add(types.KeyboardButton("⚙️ FF Price Change"), types.KeyboardButton("📦 Stock Out Manage"))
    m.add(types.KeyboardButton("📊 Stats"), types.KeyboardButton("📋 Pending Payments"))
    m.add(types.KeyboardButton("🔍 Check Order (Serial)"), types.KeyboardButton("🔙 Main Menu"))
    return m

def build_stock_markup():
    mk = types.InlineKeyboardMarkup(row_width=1)
    for k, v in FF_PKG.items():
        icon = "❌" if v.get("stock_out") else "✅"
        mk.add(types.InlineKeyboardButton(f"{icon} {v['name']}", callback_data=f"sff_{k}"))
    return mk

# --- Callback Handlers ---
@bot.callback_query_handler(func=lambda c: c.data.startswith("sff_"))
def cb_ff_stock(call):
    if call.from_user.id != ADMIN_ID: return
    key = call.data[4:]
    if key in FF_PKG:
        FF_PKG[key]["stock_out"] = not FF_PKG[key].get("stock_out", False)
        save_pkgs(FF_FILE, FF_PKG)
        state = "❌ Stock Out" if FF_PKG[key]["stock_out"] else "✅ Available"
        bot.answer_callback_query(call.id, f"{FF_PKG[key]['name']}: {state}")
        try: bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=build_stock_markup())
        except: pass

@bot.callback_query_handler(func=lambda c: c.data.startswith("approve_") or c.data.startswith("reject_"))
def handle_admin_payment_approval(call):
    if call.from_user.id != ADMIN_ID: return
    parts = call.data.split("_")
    action, payment_id = parts[0], int(parts[1])
    
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT user_id, amount, method, trx_id FROM pending_manual_payments WHERE id=? AND status='Pending'", (payment_id,))
    row = c.fetchone()
    if not row:
        bot.answer_callback_query(call.id, "❌ Not found or already processed.")
        conn.close()
        return
    
    uid, amount, method, trx_id = row
    if action == "approve":
        update_balance(uid, amount)
        log_deposit(uid, amount, method, trx_id, "Complete")
        update_manual_payment_status(payment_id, "Approved")
        bot.send_message(uid, f"✅ Payment Approved!\n💰 {f_num(amount)} TK Added.\nBalance: {f_num(get_balance(uid))} TK")
        bot.answer_callback_query(call.id, "Approved!")
    else:
        update_manual_payment_status(payment_id, "Rejected")
        bot.send_message(uid, "❌ Payment Rejected by Admin.")
        bot.answer_callback_query(call.id, "Rejected!")
    conn.close()

# --- Main Message Handlers ---
@bot.message_handler(commands=["start"])
def start(m):
    update_balance(m.from_user.id, 0, m.from_user.first_name)
    bot.send_message(m.chat.id, "👋 Welcome! Select an option below.", reply_markup=main_menu())

@bot.message_handler(commands=["admin"])
def admin_cmd(m):
    if m.from_user.id == ADMIN_ID:
        bot.send_message(m.chat.id, "📊 Admin Panel:", reply_markup=admin_menu())

@bot.message_handler(func=lambda m: True)
def handle(m):
    uid  = m.from_user.id
    text = m.text
    
    if text == "🔙 Main Menu":
        bot.send_message(m.chat.id, "🏠 Main Menu:", reply_markup=main_menu())
    
    elif text == "💎 ID Code Topup":
        bot.send_message(m.chat.id, "🔥 Select Free Fire Package:", reply_markup=ff_pkg_menu())
    
    elif text == "💰 Balance":
        bot.send_message(m.chat.id, f"💰 Balance: {f_num(get_balance(uid))} TK")
    
    elif text == "➕ Add Balance":
        bot.send_message(m.chat.id, "💳 Select Payment Method:", reply_markup=payment_menu())
    
    elif text == "💳 Auto payment":
        msg = bot.send_message(m.chat.id, "💵 Enter Amount to add\n(Min: 10 TK)")
        bot.register_next_step_handler(msg, process_zinipay_payment)
    
    elif text in ["💵 Bkash", "💵 Nagad"]:
        method = text.replace("💵 ", "")
        # প্রথমে টাকার পরিমাণ চাইবে
        msg = bot.send_message(m.chat.id, f"💵 {method} এ কত টাকা এড করতে চান?\n(Min: 10 TK)")
        bot.register_next_step_handler(msg, process_manual_payment_step1, method)
    
    elif text == "📜 History":
        bot.send_message(m.chat.id, "📜 Select History Type:", reply_markup=history_menu())
    
    elif text == "📦 Order History":
        show_history(m, "orders")
    
    elif text == "💵 Add Money History":
        show_history(m, "deposits")
    
    elif text == "📞 Support":
        bot.send_message(m.chat.id, "👨‍💻 Contact Admin for help:", reply_markup=support_keyboard())
    
    elif text.startswith("💎 ") and " - " in text:
        name = text.split(" - ")[0].replace("💎 ", "")
        pid  = next((k for k, v in FF_PKG.items() if v["name"] == name and not v.get("stock_out")), None)
        if pid:
            msg = bot.send_message(m.chat.id, f"🎯 Send Player UID for {FF_PKG[pid]['name']}:")
            bot.register_next_step_handler(msg, ff_get_uid, pid)
        else:
            bot.send_message(m.chat.id, "❌ Package not found or out of stock.", reply_markup=ff_pkg_menu())
    
    elif text.startswith("🚫 "):
        bot.send_message(m.chat.id, "⚠️ This package is Stock Out. Select another.")
    
    elif text == "📊 Stats" and uid == ADMIN_ID:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM users")
        tu = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM orders")
        to = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM pending_manual_payments WHERE status='Pending'")
        pending_count = c.fetchone()[0]
        conn.close()
        bot.send_message(ADMIN_ID, f"📊 Stats:\n\n👥 Users: {tu}\n📦 Total Orders: {to}\n⏳ Pending Payments: {pending_count}")
    
    elif text == "📋 Pending Payments" and uid == ADMIN_ID:
        show_pending_payments(m)
    
    elif text == "⚙️ FF Price Change" and uid == ADMIN_ID:
        lines = "\n".join([f"{k}: {v['name']} = {f_num(v['price'])} TK" for k, v in FF_PKG.items()])
        msg = bot.send_message(ADMIN_ID, f"🔥 FF Prices:\n\n{lines}\n\nFormat: ff_25d 22")
        bot.register_next_step_handler(msg, change_ff_price)
    
    elif text == "📦 Stock Out Manage" and uid == ADMIN_ID:
        bot.send_message(ADMIN_ID, "📦 Stock Out Management\n✅ = Available | ❌ = Stock Out\nClick to toggle:", reply_markup=build_stock_markup())
        
    elif text == "🔍 Check Order (Serial)" and uid == ADMIN_ID:
        msg = bot.send_message(ADMIN_ID, "📋 Enter Serial No (e.g., #A7K9M2P1):")
        bot.register_next_step_handler(msg, admin_check_serial)

# --- Check Serial ---
def admin_check_serial(m):
    if m.text == "🔙 Main Menu": return start(m)
    serial = m.text.strip()
    order = get_order_by_serial(serial)
    if order:
        db_id, uid, game, pkg_name, p_id, p_name, price, status, order_ref, date_str, s_no, reason = order
        t_name = get_user_name(uid)
        msg = get_order_msg(f"DB_ID:{db_id}", s_no, t_name, uid, game, p_name, p_id, pkg_name, price, date_str, status, reason)
        bot.send_message(m.chat.id, f"🔍 Check Result:\n\n{msg}", parse_mode="Markdown")
    else:
        bot.send_message(m.chat.id, "❌ Order not found!")

# --- Manual Payments ---
def process_manual_payment_step1(m, method):
    if m.text == "🔙 Main Menu": return start(m)
    
    try:
        amount = float(m.text.strip())
        if amount < 10: 
            return bot.send_message(m.chat.id, "❌ Minimum 10 TK required.", reply_markup=main_menu())
    except ValueError:
        msg = bot.send_message(m.chat.id, "❌ Send valid amount:")
        return bot.register_next_step_handler(msg, process_manual_payment_step1, method)
    
    # টাকার পরিমাণ দেওয়ার পর এই মেসেজটি দেখাবে
    msg = bot.send_message(m.chat.id, f"📌 {method} Personal: 01778153825\n\nউপরে দেওয়া নাম্বারে {f_num(amount)} TK সেন্ড মানি করে Trx ID দিন:")
    bot.register_next_step_handler(msg, process_manual_payment_step2, method, amount)

def process_manual_payment_step2(m, method, amount):
    if m.text == "🔙 Main Menu": return start(m)
    
    trx_id = m.text.strip()
    uid = m.from_user.id
    payment_id = save_pending_manual(uid, amount, method, trx_id)
    
    bot.send_message(m.chat.id, f"✅ Payment Request Submitted!\n💰 Amount: {f_num(amount)} TK\n💳 Method: {method}\n🆔 TrxID: {trx_id}\n⏳ Admin will verify soon.", reply_markup=main_menu())
    
    admin_msg = (f"📋 *New Payment Request*\n\n👤 User: {m.from_user.first_name}\n🆔 User ID: `{uid}`\n"
                 f"💰 Amount: {f_num(amount)} TK\n💳 Method: {method}\n🆔 TrxID: `{trx_id}`\n📅 Time: {datetime.now().strftime('%d-%m-%Y %I:%M %p')}")
    markup = types.InlineKeyboardMarkup(row_width=2)
    # Complete এবং Cancel বাটন
    markup.add(types.InlineKeyboardButton("✅ Complete", callback_data=f"approve_{payment_id}"),
               types.InlineKeyboardButton("❌ Cancel", callback_data=f"reject_{payment_id}"))
    bot.send_message(ADMIN_ID, admin_msg, reply_markup=markup, parse_mode="Markdown")

def show_pending_payments(m):
    payments = get_pending_manual_payments()
    if not payments: return bot.send_message(ADMIN_ID, "📭 No pending payments.")
    msg = "📋 *Pending Payments:*\n\n"
    for pid, uid, amount, method, trx_id, date in payments:
        name = get_user_name(uid)
        msg += f"🆔 #{pid} | 👤 {name} (`{uid}`)\n💰 {f_num(amount)} TK | 💳 {method}\n🆔 {trx_id}\n📅 {date}\n" + "─"*20 + "\n"
    bot.send_message(ADMIN_ID, msg, parse_mode="Markdown")

# --- ZiniPay (Auto Payment) ---
def process_zinipay_payment(m):
    if m.text == "🔙 Main Menu": return start(m)
    try:
        amount = float(m.text.strip())
        if amount < 10: return bot.send_message(m.chat.id, "❌ Min 10 TK required.", reply_markup=main_menu())
    except:
        return bot.register_next_step_handler(bot.send_message(m.chat.id, "❌ Valid amount:"), process_zinipay_payment)
    
    uid = m.from_user.id
    msg = bot.send_message(m.chat.id, "⏳ Loading Gateway...")
    url, inv, err = create_zinipay_invoice(uid, amount, m.from_user.first_name or "User")
    
    if url:
        markup = types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("💳 Pay Now", url=url))
        bot.delete_message(m.chat.id, msg.message_id)
        bot.send_message(m.chat.id, f"📢 *Auto Payment*\n\n💰 Amount: {f_num(amount)} TK\n\nClick below to pay.", reply_markup=markup, parse_mode="Markdown")
        poll_zinipay_payment(uid, inv, amount, m.chat.id)
    else:
        bot.edit_message_text(f"❌ Gateway Error: `{err}`", m.chat.id, msg.message_id, parse_mode="Markdown")

# --- FREE FIRE Flow ---
def ff_get_uid(m, pid):
    if m.text == "🔙 Main Menu": return start(m)
    player_id = m.text.strip()
    bot.send_message(m.chat.id, "🔍 Checking Player Name...")
    p_name = "Player"
    try:
        r = requests.post(f"{BASE_URL}/games/checkPlayerId", json={"game": FF_CODE, "user_id": player_id}, headers=HEADERS(), timeout=10).json()
        if r.get("name"): p_name = r["name"]
    except: pass
    
    pkg = FF_PKG[pid]
    text = (f"📋 Order Details:\n\n🎮 Game: Free Fire\n👤 Name: {p_name}\n🆔 UID: {player_id}\n"
            f"💎 Package: {pkg['name']}\n💰 Price: {f_num(pkg['price'])} TK\n\nConfirm Order:")
    bot.send_message(m.chat.id, text, reply_markup=confirm_menu())
    bot.register_next_step_handler(m, place_order, pid, player_id, p_name)

def place_order(m, pid, player_id, p_name):
    if m.text in ["❌ Cancel Order", "🔙 Main Menu"]:
        return bot.send_message(m.chat.id, "❌ Order Canceled.", reply_markup=main_menu())
    if m.text != "✅ Confirm Order": return
    
    pkg = FF_PKG[pid]
    uid = m.from_user.id
    t_name = m.from_user.first_name or f"User_{uid}"
    price = pkg["price"]
    
    if get_balance(uid) < price:
        needed = f_num(price - get_balance(uid))
        return bot.send_message(m.chat.id, f"❌ Insufficient Balance! Need {needed} TK more.", reply_markup=main_menu())
    
    serial = generate_serial()
    order_no = get_total_orders()
    date_str = datetime.now().strftime("%d-%m-%Y %I:%M %p")
    
    hdrs = {**HEADERS(), "X-Idempotency-Key": str(uuid.uuid4())}
    payload = {"catalogue_name": pkg["api_name"], "player_id": player_id}
    
    try:
        res = requests.post(f"{BASE_URL}/games/{FF_CODE}/order", json=payload, headers=hdrs, timeout=15).json()
        
        if res.get("success"):
            order_id = (res.get("order") or {}).get("order_id") or res.get("order_id")
            update_balance(uid, -price)
            log_order(uid, "Free Fire", pkg["name"], player_id, p_name, price, "Processing", str(order_id or ""), serial)
            
            user_msg = f"⏳ Order Processing...\n📋 Serial NO: {serial}\nPlease wait."
            bot.send_message(m.chat.id, user_msg, reply_markup=main_menu())
            
            admin_msg = get_order_msg(order_no, serial, t_name, uid, "Free Fire", p_name, player_id, pkg["name"], price, date_str, "Processing")
            bot.send_message(ADMIN_ID, admin_msg, parse_mode="Markdown")
            
            if order_id: poll_order(order_id, m.chat.id, serial, pkg["name"], price, uid, order_no, t_name, p_name, player_id, date_str)
            
        else:
            msg = res.get("message", "").lower()
            if "balance" in msg or "fund" in msg:
                update_balance(uid, -price) 
                log_order(uid, "Free Fire", pkg["name"], player_id, p_name, price, "Looking", "", serial, "Admin API balance low")
                
                user_msg = f"⏳ Order Processing...\n📋 Serial NO: {serial}\nPlease wait."
                bot.send_message(m.chat.id, user_msg, reply_markup=main_menu())
                
                admin_msg = get_order_msg(order_no, serial, t_name, uid, "Free Fire", p_name, player_id, pkg["name"], price, date_str, "Looking", "API Balance Low")
                bot.send_message(ADMIN_ID, admin_msg, parse_mode="Markdown")
            else:
                fail_reason = res.get('message', 'API Error')
                log_order(uid, "Free Fire", pkg["name"], player_id, p_name, price, "Canceled", "", serial, fail_reason)
                
                user_msg = f"❌ Order Failed!\n📋 Serial NO: {serial}\nReason: {fail_reason}\nNo balance deducted."
                bot.send_message(m.chat.id, user_msg, reply_markup=main_menu())
                
                admin_msg = get_order_msg(order_no, serial, t_name, uid, "Free Fire", p_name, player_id, pkg["name"], price, date_str, "Canceled", fail_reason)
                bot.send_message(ADMIN_ID, admin_msg, parse_mode="Markdown")
                
    except Exception as e:
        bot.send_message(m.chat.id, "❌ Server Error! Try again later.", reply_markup=main_menu())

# --- History Output Formatting ---
def show_history(m, table):
    uid = m.from_user.id
    t_name = m.from_user.first_name or f"User_{uid}"
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    if table == "orders":
        c.execute("SELECT serial_no, date, package, player_id, player_name, price, status, fail_reason FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 10", (uid,))
        rows = c.fetchall()
        if rows:
            msg = "📦 Your Last 10 Orders:\n\n"
            for row in rows:
                serial, date, pkg, pid, pname, price, status, reason = row
                reason_str = f" ({reason})" if status.lower() in ["canceled", "cancel", "failed"] and reason else ""
                msg += (f"Serial NO: {serial}\nDate: {date}\nPackage: {pkg}\nPlayer ID: {pid}\n"
                        f"Player Name: {pname}\nPrice: ৳ {f_num(price)}\nStatus: {status}{reason_str}\n" + "─"*15 + "\n")
            bot.send_message(uid, msg)
        else:
            bot.send_message(uid, "📭 No orders found.")
    else:
        c.execute("SELECT amount, method, trx_id, status, date FROM deposits WHERE user_id=? ORDER BY id DESC LIMIT 10", (uid,))
        rows = c.fetchall()
        if rows:
            msg = "💵 Add Money History:\n\n"
            for row in rows:
                amount, method, trx, status, date = row
                emoji = "✅" if status.lower() in ["complete", "approved"] else "⏳" if status.lower() == "pending" else "❌"
                msg += (f"👤 User: {t_name}\n🆔 ID: `{uid}`\n"
                        f"{emoji} {method}: {f_num(amount)} TK\n🆔 TrxID: {trx}\n📅 {date}\n" + "─"*15 + "\n")
            bot.send_message(uid, msg, parse_mode="Markdown")
        else:
            bot.send_message(uid, "📭 No deposit history found.")
    conn.close()

def change_ff_price(m):
    if m.text == "🔙 Main Menu": return start(m)
    parts = m.text.strip().split()
    if len(parts) != 2: return bot.register_next_step_handler(bot.send_message(m.chat.id, "❌ Format: ff_25d 22"), change_ff_price)
    
    key, val = parts[0], parts[1]
    try:
        price = float(val)
        if key in FF_PKG:
            FF_PKG[key]["price"] = price
            save_pkgs(FF_FILE, FF_PKG)
            bot.send_message(m.chat.id, f"✅ {FF_PKG[key]['name']} price updated to: {f_num(price)} TK")
        else:
            bot.send_message(m.chat.id, "❌ Package not found.")
    except:
        bot.send_message(m.chat.id, "❌ Invalid price.")

if __name__ == "__main__":
    init_db()
    print("🚀 Bot Started Successfully...")
    bot.infinity_polling()
