import sqlite3
import random
import string
import json
import os
import asyncio
from datetime import datetime, timedelta
from typing import Dict, Tuple, Optional, List
from math import radians, sin, cos, sqrt, atan2

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    filters,
    ConversationHandler,
    ContextTypes
)

# ========== НАСТРОЙКИ ==========
TOKEN = "8783445427:AAHJX_OM6B-iOIkq2L2x6s-BVtpT6LrJ4ys"
ADMIN_ID = 870592714
BOT_USERNAME = "vodovozka_bot"

# Настройки ЮMoney
YMONEY_WALLET = "4100119059386744"  # ЗАМЕНИТЕ НА ВАШ НОМЕР КОШЕЛЬКА!
YMONEY_COMMENT = "Пополнение баланса воды"

SETTINGS_FILE = "bot_settings.json"

def load_settings():
    if os.path.exists(SETTINGS_FILE):
        with open(SETTINGS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {
        "prices": {"delivery": 4500, "rent": 1000, "buy": 4000},
        "subscriptions": [
            {"name": "Абонемент на 3 доставки", "deliveries": 3, "price": 12000, "save": 1500},
            {"name": "Абонемент на 5 доставок", "deliveries": 5, "price": 19000, "save": 3500},
            {"name": "Абонемент на 10 доставок", "deliveries": 10, "price": 35000, "save": 10000}
        ],
        "photos": {"welcome": None, "catalog": None, "balance": None, "topup": None, "referral": None},
        "bonus_percent": 5,
        "bonus_threshold": 1000,
        "referral_bonus": 50,
        "low_balance_warning": 200,
        "warehouse": {"lat": 55.751244, "lon": 37.618423},
        "delivery_base_price": 4500,
        "delivery_price_per_km": 50,
        "delivery_max_distance": 50,
        "live_location_duration": 3600
    }

def save_settings(settings):
    with open(SETTINGS_FILE, 'w', encoding='utf-8') as f:
        json.dump(settings, f, ensure_ascii=False, indent=2)

SETTINGS = load_settings()
PRICES = SETTINGS["prices"]
SUBSCRIPTIONS = SETTINGS["subscriptions"]
BONUS_PERCENT = SETTINGS["bonus_percent"]
BONUS_THRESHOLD = SETTINGS["bonus_threshold"]
REFERRAL_BONUS = SETTINGS["referral_bonus"]
LOW_BALANCE_WARNING = SETTINGS["low_balance_warning"]
WAREHOUSE_LAT = SETTINGS["warehouse"]["lat"]
WAREHOUSE_LON = SETTINGS["warehouse"]["lon"]
DELIVERY_BASE_PRICE = SETTINGS["delivery_base_price"]
DELIVERY_PRICE_PER_KM = SETTINGS["delivery_price_per_km"]
DELIVERY_MAX_DISTANCE = SETTINGS["delivery_max_distance"]
LIVE_LOCATION_DURATION = SETTINGS.get("live_location_duration", 3600)

# Состояния для разговоров (уникальные номера)
AWAITING_TOPUP_AMOUNT = 1
AWAITING_TOPUP_PHOTO = 2
AWAITING_YMONEY_AMOUNT = 3
AWAITING_YMONEY_CODE = 4
ADMIN_AWAITING_PRICE_VALUE = 10
ADMIN_AWAITING_PHOTO_SECTION = 11
ADMIN_AWAITING_USER_ID = 12
ADMIN_AWAITING_BONUS_AMOUNT = 13
ADMIN_AWAITING_BROADCAST_TEXT = 14
AWAITING_DELIVERY_LOCATION = 20
AWAITING_REVIEW_COMMENT = 30
AWAITING_PROFILE_EDIT = 40
AWAITING_PROFILE_PHONE = 41
AWAITING_PROFILE_EMAIL = 42
AWAITING_PROFILE_ADDRESS = 43

# ========== РАСЧЕТ РАССТОЯНИЯ ==========
def calculate_distance_direct(lat1, lon1, lat2, lon2):
    R = 6371
    lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = sin(dlat/2)**2 + cos(lat1) * cos(lat2) * sin(dlon/2)**2
    c = 2 * atan2(sqrt(a), sqrt(1-a))
    return R * c

def calculate_delivery_price(distance_km):
    return round(DELIVERY_BASE_PRICE + (distance_km * DELIVERY_PRICE_PER_KM), 0)

# ========== БАЗА ДАННЫХ ==========
def init_db():
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    
    # Клиенты (расширенная таблица)
    c.execute('''CREATE TABLE IF NOT EXISTS clients (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        full_name TEXT,
        phone TEXT,
        email TEXT,
        address TEXT,
        balance INTEGER DEFAULT 0,
        referral_code TEXT UNIQUE,
        referred_by INTEGER DEFAULT NULL,
        registered_at TEXT,
        last_activity TEXT,
        total_orders INTEGER DEFAULT 0,
        total_spent INTEGER DEFAULT 0,
        loyalty_level TEXT DEFAULT 'bronze',
        birth_date TEXT,
        notes TEXT
    )''')
    
    # Транзакции
    c.execute('''CREATE TABLE IF NOT EXISTS transactions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        amount INTEGER,
        type TEXT,
        description TEXT,
        created_at TEXT
    )''')
    
    # Платежи ЮMoney
    c.execute('''CREATE TABLE IF NOT EXISTS ymoney_payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        amount INTEGER,
        code TEXT,
        status TEXT DEFAULT 'pending',
        created_at TEXT,
        confirmed_at TEXT
    )''')
    
    # Заявки на пополнение (через чек)
    c.execute('''CREATE TABLE IF NOT EXISTS pending_topups (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        amount INTEGER,
        status TEXT DEFAULT 'waiting_photo',
        created_at TEXT
    )''')
    
    # Абонементы
    c.execute('''CREATE TABLE IF NOT EXISTS active_subscriptions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        subscription_name TEXT,
        deliveries_left INTEGER,
        total_deliveries INTEGER,
        price_paid INTEGER,
        activated_at TEXT
    )''')
    
    # Реферальные награды
    c.execute('''CREATE TABLE IF NOT EXISTS referral_rewards (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        referrer_id INTEGER,
        referred_id INTEGER,
        amount INTEGER,
        created_at TEXT
    )''')
    
    # Доставки
    c.execute('''CREATE TABLE IF NOT EXISTS active_deliveries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        client_id INTEGER,
        client_name TEXT,
        client_address TEXT,
        order_text TEXT,
        price INTEGER,
        status TEXT DEFAULT 'waiting',
        started_at TEXT,
        completed_at TEXT,
        client_lat REAL,
        client_lon REAL,
        delivery_distance REAL,
        live_message_id INTEGER DEFAULT NULL,
        is_streaming INTEGER DEFAULT 0
    )''')
    
    # История заказов
    c.execute('''CREATE TABLE IF NOT EXISTS orders_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        order_type TEXT,
        amount INTEGER,
        address TEXT,
        distance REAL,
        status TEXT,
        created_at TEXT,
        completed_at TEXT,
        delivery_id INTEGER
    )''')
    
    # Уведомления
    c.execute('''CREATE TABLE IF NOT EXISTS notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        message TEXT,
        type TEXT,
        is_read INTEGER DEFAULT 0,
        created_at TEXT
    )''')
    
    # Отзывы
    c.execute('''CREATE TABLE IF NOT EXISTS reviews (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        delivery_id INTEGER,
        rating INTEGER,
        comment TEXT,
        created_at TEXT
    )''')
    
    # Рассылки
    c.execute('''CREATE TABLE IF NOT EXISTS broadcasts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        message TEXT,
        sent_count INTEGER DEFAULT 0,
        created_at TEXT
    )''')
    
    conn.commit()
    conn.close()
    print("✅ База данных готова")

# ========== ОСНОВНЫЕ ФУНКЦИИ ==========
def get_user(user_id):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT user_id, username, full_name, phone, email, address, balance, referral_code, referred_by, registered_at, total_orders, total_spent, loyalty_level FROM clients WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    conn.close()
    return row

def get_all_users():
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT user_id, username, full_name, balance, total_orders, total_spent, loyalty_level FROM clients ORDER BY total_spent DESC")
    rows = c.fetchall()
    conn.close()
    return rows

def get_balance(user_id):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT balance FROM clients WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    conn.close()
    return row[0] if row else 0

def update_balance(user_id, delta, type_op, description=""):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    
    c.execute("SELECT balance FROM clients WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    
    if row is None:
        referral_code = generate_referral_code()
        c.execute("INSERT INTO clients (user_id, balance, referral_code, registered_at, last_activity, loyalty_level) VALUES (?, ?, ?, ?, ?, ?)",
                  (user_id, delta if delta > 0 else 0, referral_code, datetime.now().isoformat(), datetime.now().isoformat(), "bronze"))
    else:
        c.execute("UPDATE clients SET balance = balance + ?, last_activity = ? WHERE user_id = ?", (delta, datetime.now().isoformat(), user_id))
    
    c.execute("INSERT INTO transactions (user_id, amount, type, description, created_at) VALUES (?, ?, ?, ?, ?)",
              (user_id, abs(delta), type_op, description, datetime.now().isoformat()))
    
    conn.commit()
    conn.close()
    
    # Обновляем статистику если это покупка
    if type_op == "spend" and delta < 0:
        update_user_stats(user_id, abs(delta))

def update_user_stats(user_id, amount):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("UPDATE clients SET total_orders = total_orders + 1, total_spent = total_spent + ? WHERE user_id = ?", (amount, user_id))
    
    # Определяем уровень лояльности
    c.execute("SELECT total_spent FROM clients WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    total_spent = row[0] if row else 0
    
    if total_spent >= 50000:
        level = "platinum"
    elif total_spent >= 25000:
        level = "gold"
    elif total_spent >= 10000:
        level = "silver"
    else:
        level = "bronze"
    
    c.execute("UPDATE clients SET loyalty_level = ? WHERE user_id = ?", (level, user_id))
    conn.commit()
    conn.close()

def generate_referral_code():
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))

def get_referral_code(user_id):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT referral_code FROM clients WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    conn.close()
    return row[0] if row else None

def get_loyalty_discount(user_id):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT loyalty_level FROM clients WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    conn.close()
    
    if not row:
        return 0
    level = row[0]
    discounts = {"bronze": 0, "silver": 5, "gold": 8, "platinum": 10}
    return discounts.get(level, 0)

def add_notification(user_id, message, notif_type="info"):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("INSERT INTO notifications (user_id, message, type, created_at) VALUES (?, ?, ?, ?)",
              (user_id, message, notif_type, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def get_unread_notifications(user_id):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT id, message, type, created_at FROM notifications WHERE user_id = ? AND is_read = 0 ORDER BY created_at DESC", (user_id,))
    rows = c.fetchall()
    conn.close()
    return rows

def mark_notifications_read(user_id):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def add_review(user_id, delivery_id, rating, comment=""):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("INSERT INTO reviews (user_id, delivery_id, rating, comment, created_at) VALUES (?, ?, ?, ?, ?)",
              (user_id, delivery_id, rating, comment, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def get_user_reviews(user_id):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT delivery_id, rating, comment, created_at FROM reviews WHERE user_id = ? ORDER BY created_at DESC LIMIT 10", (user_id,))
    rows = c.fetchall()
    conn.close()
    return rows

def get_avg_rating(user_id):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT AVG(rating) FROM reviews WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    conn.close()
    return round(row[0], 1) if row and row[0] else 0

def get_referral_stats(user_id):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM clients WHERE referred_by = ?", (user_id,))
    count = c.fetchone()[0] or 0
    c.execute("SELECT SUM(amount) FROM referral_rewards WHERE referrer_id = ?", (user_id,))
    total = c.fetchone()[0] or 0
    conn.close()
    return count, total

def apply_referral_bonus(referred_id, referrer_code):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT user_id FROM clients WHERE referral_code = ?", (referrer_code,))
    row = c.fetchone()
    if not row:
        conn.close()
        return False
    referrer_id = row[0]
    if referrer_id == referred_id:
        conn.close()
        return False
    c.execute("SELECT id FROM referral_rewards WHERE referrer_id = ? AND referred_id = ?", (referrer_id, referred_id))
    if c.fetchone():
        conn.close()
        return False
    c.execute("UPDATE clients SET referred_by = ? WHERE user_id = ?", (referrer_id, referred_id))
    update_balance(referrer_id, REFERRAL_BONUS, "bonus", "🎁 Бонус за приглашение")
    update_balance(referred_id, REFERRAL_BONUS, "bonus", "🎁 Бонус за регистрацию по ссылке")
    c.execute("INSERT INTO referral_rewards (referrer_id, referred_id, amount, created_at) VALUES (?, ?, ?, ?)",
              (referrer_id, referred_id, REFERRAL_BONUS, datetime.now().isoformat()))
    conn.commit()
    conn.close()
    return True

def update_client_field(user_id, field, value):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute(f"UPDATE clients SET {field} = ? WHERE user_id = ?", (value, user_id))
    conn.commit()
    conn.close()

def get_active_subscription(user_id):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT id, subscription_name, deliveries_left FROM active_subscriptions WHERE user_id = ? AND deliveries_left > 0", (user_id,))
    row = c.fetchone()
    conn.close()
    return row

def use_subscription_delivery(user_id):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT id, deliveries_left FROM active_subscriptions WHERE user_id = ? AND deliveries_left > 0", (user_id,))
    row = c.fetchone()
    if row:
        c.execute("UPDATE active_subscriptions SET deliveries_left = ? WHERE id = ?", (row[1] - 1, row[0]))
        conn.commit()
        conn.close()
        return True
    conn.close()
    return False

def activate_subscription(user_id, sub_index):
    if sub_index >= len(SUBSCRIPTIONS):
        return False
    sub = SUBSCRIPTIONS[sub_index]
    if get_balance(user_id) < sub["price"]:
        return False
    update_balance(user_id, -sub["price"], "subscription", f"🎫 Куплен {sub['name']}")
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("INSERT INTO active_subscriptions (user_id, subscription_name, deliveries_left, total_deliveries, price_paid, activated_at) VALUES (?, ?, ?, ?, ?, ?)",
              (user_id, sub["name"], sub["deliveries"], sub["deliveries"], sub["price"], datetime.now().isoformat()))
    conn.commit()
    conn.close()
    return True

def create_delivery(client_id, client_name, client_address, order_text, price, client_lat, client_lon, delivery_distance):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute('''INSERT INTO active_deliveries 
        (client_id, client_name, client_address, order_text, price, status, client_lat, client_lon, delivery_distance, started_at)
        VALUES (?, ?, ?, ?, ?, 'waiting', ?, ?, ?, ?)''',
        (client_id, client_name, client_address, order_text, price, client_lat, client_lon, delivery_distance, datetime.now().isoformat()))
    delivery_id = c.lastrowid
    conn.commit()
    conn.close()
    
    # Запись в историю
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("INSERT INTO orders_history (user_id, order_type, amount, address, distance, status, created_at, delivery_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
              (client_id, "delivery", price, client_address, delivery_distance, "waiting", datetime.now().isoformat(), delivery_id))
    conn.commit()
    conn.close()
    
    return delivery_id

def get_delivery_info(delivery_id):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT client_id, client_name, client_address, order_text, price, status, client_lat, client_lon, delivery_distance, live_message_id, is_streaming FROM active_deliveries WHERE id = ?", (delivery_id,))
    row = c.fetchone()
    conn.close()
    return row

def get_waiting_deliveries():
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT id, client_id, client_name, client_address, order_text, price, client_lat, client_lon, delivery_distance FROM active_deliveries WHERE status = 'waiting' ORDER BY started_at DESC")
    rows = c.fetchall()
    conn.close()
    return rows

def get_active_deliveries():
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT id, client_id, client_name, client_address, order_text, price, client_lat, client_lon, delivery_distance, is_streaming FROM active_deliveries WHERE status = 'in_progress'")
    rows = c.fetchall()
    conn.close()
    return rows

def start_delivery(delivery_id):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("UPDATE active_deliveries SET status = 'in_progress', is_streaming = 1 WHERE id = ?", (delivery_id,))
    c.execute("UPDATE orders_history SET status = 'in_progress' WHERE delivery_id = ?", (delivery_id,))
    conn.commit()
    conn.close()

def complete_delivery(delivery_id):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("UPDATE active_deliveries SET status = 'completed', completed_at = ?, is_streaming = 0 WHERE id = ?", (datetime.now().isoformat(), delivery_id))
    c.execute("UPDATE orders_history SET status = 'completed', completed_at = ? WHERE delivery_id = ?", (datetime.now().isoformat(), delivery_id))
    conn.commit()
    conn.close()

def save_live_message_id(delivery_id, message_id):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("UPDATE active_deliveries SET live_message_id = ? WHERE id = ?", (message_id, delivery_id))
    conn.commit()
    conn.close()

def get_user_transactions(user_id, limit=15):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT amount, type, description, created_at FROM transactions WHERE user_id = ? ORDER BY created_at DESC LIMIT ?", (user_id, limit))
    rows = c.fetchall()
    conn.close()
    return rows

def get_top_customers(limit=10):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT user_id, full_name, total_spent, total_orders, loyalty_level FROM clients ORDER BY total_spent DESC LIMIT ?", (limit,))
    rows = c.fetchall()
    conn.close()
    return rows

def get_inactive_users(days=30):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    cutoff = (datetime.now() - timedelta(days=days)).isoformat()
    c.execute("SELECT user_id, full_name, balance FROM clients WHERE last_activity < ? OR last_activity IS NULL", (cutoff,))
    rows = c.fetchall()
    conn.close()
    return rows

def get_delivery_stats():
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT COUNT(*), AVG(delivery_distance), SUM(price) FROM active_deliveries WHERE status = 'completed'")
    completed = c.fetchone()
    c.execute("SELECT COUNT(*) FROM active_deliveries WHERE status = 'in_progress'")
    in_progress = c.fetchone()
    c.execute("SELECT COUNT(*) FROM active_deliveries WHERE status = 'waiting'")
    waiting = c.fetchone()
    conn.close()
    return {
        "completed": completed[0] or 0,
        "avg_distance": round(completed[1] or 0, 1),
        "total_revenue": completed[2] or 0,
        "in_progress": in_progress[0] or 0,
        "waiting": waiting[0] or 0
    }

def save_ymoney_payment(user_id, amount, code):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("INSERT INTO ymoney_payments (user_id, amount, code, status, created_at) VALUES (?, ?, ?, ?, ?)",
              (user_id, amount, code, 'pending', datetime.now().isoformat()))
    payment_id = c.lastrowid
    conn.commit()
    conn.close()
    return payment_id

def confirm_ymoney_payment(code):
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT id, user_id, amount FROM ymoney_payments WHERE code = ? AND status = 'pending'", (code,))
    row = c.fetchone()
    if row:
        payment_id, user_id, amount = row
        c.execute("UPDATE ymoney_payments SET status = 'confirmed', confirmed_at = ? WHERE id = ?", (datetime.now().isoformat(), payment_id))
        conn.commit()
        conn.close()
        return user_id, amount
    conn.close()
    return None, None

# ========== КЛАВИАТУРЫ ==========
def main_menu_keyboard():
    keyboard = [
        [InlineKeyboardButton("📦 КАТАЛОГ УСЛУГ", callback_data="menu_catalog")],
        [InlineKeyboardButton("💰 МОЙ БАЛАНС", callback_data="menu_balance")],
        [InlineKeyboardButton("💸 ПОПОЛНИТЬ БАЛАНС", callback_data="menu_topup")],
        [InlineKeyboardButton("🔗 РЕФЕРАЛЬНАЯ ССЫЛКА", callback_data="menu_referral")],
        [InlineKeyboardButton("📜 ИСТОРИЯ", callback_data="menu_history")],
        [InlineKeyboardButton("👤 МОЙ ПРОФИЛЬ", callback_data="menu_profile")],
        [InlineKeyboardButton("🔔 УВЕДОМЛЕНИЯ", callback_data="menu_notifications")],
    ]
    return InlineKeyboardMarkup(keyboard)

def topup_choice_keyboard():
    keyboard = [
        [InlineKeyboardButton("💳 ЮMoney (0% комиссии)", callback_data="topup_ymoney")],
        [InlineKeyboardButton("📸 ПО ЧЕКУ (скриншот)", callback_data="topup_photo_start")],
        [InlineKeyboardButton("◀️ НАЗАД", callback_data="main_menu")],
    ]
    return InlineKeyboardMarkup(keyboard)

def catalog_keyboard():
    keyboard = [
        [InlineKeyboardButton("🚚 ДОСТАВКА ВОДЫ", callback_data="order_delivery_start")],
        [InlineKeyboardButton(f"🏠 АРЕНДА КУБА — {PRICES['rent']} ₽", callback_data="order_rent")],
        [InlineKeyboardButton(f"🛒 ПОКУПКА КУБА — {PRICES['buy']} ₽", callback_data="order_buy")],
        [InlineKeyboardButton("🎫 АБОНЕМЕНТЫ", callback_data="show_subscriptions")],
        [InlineKeyboardButton("🏠 ГЛАВНОЕ МЕНЮ", callback_data="main_menu")],
    ]
    return InlineKeyboardMarkup(keyboard)

def address_choice_keyboard():
    keyboard = [
        [InlineKeyboardButton("📍 ОТПРАВИТЬ ГЕОЛОКАЦИЮ", callback_data="address_current")],
        [InlineKeyboardButton("🗺️ ВЫБРАТЬ ТОЧКУ НА КАРТЕ", callback_data="address_manual")],
        [InlineKeyboardButton("◀️ НАЗАД", callback_data="main_menu")],
    ]
    return InlineKeyboardMarkup(keyboard)

def subscriptions_keyboard():
    keyboard = []
    for i, sub in enumerate(SUBSCRIPTIONS):
        keyboard.append([InlineKeyboardButton(f"🎫 {sub['name']} — {sub['price']} ₽", callback_data=f"buy_sub_{i}")])
    keyboard.append([InlineKeyboardButton("◀️ НАЗАД", callback_data="back_to_catalog")])
    keyboard.append([InlineKeyboardButton("🏠 ГЛАВНОЕ МЕНЮ", callback_data="main_menu")])
    return InlineKeyboardMarkup(keyboard)

def back_to_main_button():
    return InlineKeyboardMarkup([[InlineKeyboardButton("🏠 ГЛАВНОЕ МЕНЮ", callback_data="main_menu")]])

def admin_panel_keyboard():
    keyboard = [
        [InlineKeyboardButton("💰 УПРАВЛЕНИЕ ЦЕНАМИ", callback_data="admin_prices")],
        [InlineKeyboardButton("📸 ЗАГРУЗИТЬ ФОТО", callback_data="admin_photos")],
        [InlineKeyboardButton("🗺️ НАСТРОЙКИ ДОСТАВКИ", callback_data="admin_delivery")],
        [InlineKeyboardButton("🚚 АКТИВНЫЕ ДОСТАВКИ", callback_data="admin_active_deliveries")],
        [InlineKeyboardButton("💸 ВЫДАТЬ БОНУС", callback_data="admin_give_bonus")],
        [InlineKeyboardButton("📢 РАССЫЛКА", callback_data="admin_broadcast")],
        [InlineKeyboardButton("👥 CRM КЛИЕНТЫ", callback_data="admin_crm")],
        [InlineKeyboardButton("📊 СТАТИСТИКА", callback_data="admin_stats")],
        [InlineKeyboardButton("🏠 ВЫЙТИ", callback_data="main_menu")],
    ]
    return InlineKeyboardMarkup(keyboard)

def admin_crm_keyboard():
    keyboard = [
        [InlineKeyboardButton("👥 ВСЕ КЛИЕНТЫ", callback_data="crm_all_clients")],
        [InlineKeyboardButton("🏆 ТОП КЛИЕНТЫ", callback_data="crm_top_clients")],
        [InlineKeyboardButton("💤 НЕАКТИВНЫЕ", callback_data="crm_inactive")],
        [InlineKeyboardButton("⭐ ОТЗЫВЫ", callback_data="crm_reviews")],
        [InlineKeyboardButton("📈 ОТЧЕТ ПО ПРОДАЖАМ", callback_data="crm_sales_report")],
        [InlineKeyboardButton("◀️ НАЗАД", callback_data="admin_back")],
    ]
    return InlineKeyboardMarkup(keyboard)

def admin_prices_keyboard():
    keyboard = [
        [InlineKeyboardButton(f"🚚 ДОСТАВКА ({PRICES['delivery']} ₽)", callback_data="edit_price_delivery")],
        [InlineKeyboardButton(f"🏠 АРЕНДА ({PRICES['rent']} ₽)", callback_data="edit_price_rent")],
        [InlineKeyboardButton(f"🛒 ПОКУПКА ({PRICES['buy']} ₽)", callback_data="edit_price_buy")],
        [InlineKeyboardButton("◀️ НАЗАД", callback_data="admin_back")],
    ]
    return InlineKeyboardMarkup(keyboard)

def admin_photos_keyboard():
    keyboard = [
        [InlineKeyboardButton("🏠 ПРИВЕТСТВИЕ", callback_data="photo_welcome")],
        [InlineKeyboardButton("📦 КАТАЛОГ", callback_data="photo_catalog")],
        [InlineKeyboardButton("💰 БАЛАНС", callback_data="photo_balance")],
        [InlineKeyboardButton("💸 ПОПОЛНЕНИЕ", callback_data="photo_topup")],
        [InlineKeyboardButton("🔗 РЕФЕРАЛКА", callback_data="photo_referral")],
        [InlineKeyboardButton("◀️ НАЗАД", callback_data="admin_back")],
    ]
    return InlineKeyboardMarkup(keyboard)

def admin_delivery_keyboard():
    keyboard = [
        [InlineKeyboardButton(f"📍 СКЛАД (lat: {WAREHOUSE_LAT:.4f})", callback_data="edit_warehouse")],
        [InlineKeyboardButton(f"💰 БАЗА: {DELIVERY_BASE_PRICE} ₽", callback_data="edit_base_price")],
        [InlineKeyboardButton(f"➕ ЗА КМ: {DELIVERY_PRICE_PER_KM} ₽", callback_data="edit_km_price")],
        [InlineKeyboardButton(f"📏 МАКС КМ: {DELIVERY_MAX_DISTANCE}", callback_data="edit_max_distance")],
        [InlineKeyboardButton("◀️ НАЗАД", callback_data="admin_back")],
    ]
    return InlineKeyboardMarkup(keyboard)

def active_delivery_actions_keyboard(delivery_id, is_streaming=False):
    if is_streaming:
        keyboard = [
            [InlineKeyboardButton("⏹️ ОСТАНОВИТЬ ТРАНСЛЯЦИЮ", callback_data=f"stop_stream_{delivery_id}")],
            [InlineKeyboardButton("✅ ЗАВЕРШИТЬ ДОСТАВКУ", callback_data=f"complete_delivery_{delivery_id}")],
            [InlineKeyboardButton("⭐ ЗАПРОСИТЬ ОТЗЫВ", callback_data=f"request_review_{delivery_id}")],
            [InlineKeyboardButton("🔄 ОБНОВИТЬ", callback_data=f"refresh_delivery_{delivery_id}")],
            [InlineKeyboardButton("◀️ НАЗАД", callback_data="admin_active_deliveries")],
        ]
    else:
        keyboard = [
            [InlineKeyboardButton("📍 НАЧАТЬ LIVE LOCATION", callback_data=f"start_live_{delivery_id}")],
            [InlineKeyboardButton("✅ ЗАВЕРШИТЬ ДОСТАВКУ", callback_data=f"complete_delivery_{delivery_id}")],
            [InlineKeyboardButton("⭐ ЗАПРОСИТЬ ОТЗЫВ", callback_data=f"request_review_{delivery_id}")],
            [InlineKeyboardButton("◀️ НАЗАД", callback_data="admin_active_deliveries")],
        ]
    return InlineKeyboardMarkup(keyboard)

# ========== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ==========
async def send_new_message(query, text, reply_markup=None, parse_mode="Markdown"):
    try:
        await query.message.delete()
    except:
        pass
    if reply_markup:
        await query.message.chat.send_message(text=text, parse_mode=parse_mode, reply_markup=reply_markup)
    else:
        await query.message.chat.send_message(text=text, parse_mode=parse_mode)

# ========== ОБРАБОТЧИКИ КЛИЕНТА ==========
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    args = context.args
    
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT user_id FROM clients WHERE user_id = ?", (user.id,))
    exists = c.fetchone()
    
    if not exists:
        referral_code = generate_referral_code()
        c.execute("INSERT INTO clients (user_id, username, full_name, referral_code, registered_at, last_activity, loyalty_level) VALUES (?, ?, ?, ?, ?, ?, ?)",
                  (user.id, user.username, user.full_name, referral_code, datetime.now().isoformat(), datetime.now().isoformat(), "bronze"))
        conn.commit()
        
        if args and len(args) > 0:
            apply_referral_bonus(user.id, args[0])
    
    conn.close()
    
    welcome_text = f"💧✨ **ДОБРО ПОЖАЛОВАТЬ, {user.first_name.upper()}!** ✨💧\n\n👇 **ВЫБЕРИ ДЕЙСТВИЕ В МЕНЮ:**"
    
    await update.message.reply_text(welcome_text, parse_mode="Markdown", reply_markup=main_menu_keyboard())

async def main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    await send_new_message(query, "🏠 **ГЛАВНОЕ МЕНЮ**", main_menu_keyboard())

async def show_profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    user_id = update.effective_user.id
    user = get_user(user_id)
    discount = get_loyalty_discount(user_id)
    avg_rating = get_avg_rating(user_id)
    referrals_count, _ = get_referral_stats(user_id)
    
    if not user:
        await send_new_message(query, "❌ Профиль не найден", back_to_main_button())
        return
    
    level_icons = {"bronze": "🥉", "silver": "🥈", "gold": "🥇", "platinum": "💎"}
    level_icon = level_icons.get(user[12], "🥉")
    
    text = (
        f"👤 **МОЙ ПРОФИЛЬ**\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🆔 **ID:** `{user[0]}`\n"
        f"👤 **Имя:** {user[2] or 'Не указано'}\n"
        f"📱 **Телефон:** {user[3] or 'Не указан'}\n"
        f"📧 **Email:** {user[4] or 'Не указан'}\n"
        f"📍 **Адрес:** {user[5] or 'Не указан'}\n\n"
        f"💰 **Баланс:** {user[6]} ₽\n"
        f"📦 **Заказов:** {user[10] or 0}\n"
        f"💎 **Потрачено:** {user[11] or 0} ₽\n"
        f"{level_icon} **Уровень:** {user[12].upper()} (скидка {discount}%)\n"
        f"⭐ **Рейтинг:** {avg_rating}/5\n"
        f"🔗 **Рефералов:** {referrals_count}\n"
        f"📅 **Регистрация:** {user[9][:10] if user[9] else 'Неизвестно'}"
    )
    
    keyboard = [
        [InlineKeyboardButton("📝 РЕДАКТИРОВАТЬ", callback_data="profile_edit")],
        [InlineKeyboardButton("🏠 ГЛАВНОЕ МЕНЮ", callback_data="main_menu")],
    ]
    await send_new_message(query, text, InlineKeyboardMarkup(keyboard))

async def profile_edit_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    keyboard = [
        [InlineKeyboardButton("📱 ИЗМЕНИТЬ ТЕЛЕФОН", callback_data="profile_edit_phone")],
        [InlineKeyboardButton("📧 ИЗМЕНИТЬ EMAIL", callback_data="profile_edit_email")],
        [InlineKeyboardButton("📍 ИЗМЕНИТЬ АДРЕС", callback_data="profile_edit_address")],
        [InlineKeyboardButton("◀️ НАЗАД", callback_data="menu_profile")],
    ]
    await send_new_message(query, "✏️ **РЕДАКТИРОВАНИЕ ПРОФИЛЯ**", InlineKeyboardMarkup(keyboard))

async def profile_edit_field(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    field = query.data.split("_")[2]
    context.user_data['edit_field'] = field
    
    field_names = {"phone": "📱 телефон", "email": "📧 email", "address": "📍 адрес"}
    
    await send_new_message(query, f"✏️ Введи новый {field_names.get(field, field)}:")
    return AWAITING_PROFILE_PHONE if field == "phone" else AWAITING_PROFILE_EMAIL if field == "email" else AWAITING_PROFILE_ADDRESS

async def profile_save_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    phone = update.message.text.strip()
    update_client_field(user_id, "phone", phone)
    await update.message.reply_text("✅ Телефон обновлен!", reply_markup=back_to_main_button())
    return ConversationHandler.END

async def profile_save_email(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    email = update.message.text.strip()
    update_client_field(user_id, "email", email)
    await update.message.reply_text("✅ Email обновлен!", reply_markup=back_to_main_button())
    return ConversationHandler.END

async def profile_save_address(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    address = update.message.text.strip()
    update_client_field(user_id, "address", address)
    await update.message.reply_text("✅ Адрес обновлен!", reply_markup=back_to_main_button())
    return ConversationHandler.END

async def show_notifications(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    user_id = update.effective_user.id
    notifications = get_unread_notifications(user_id)
    
    if not notifications:
        text = "🔔 **УВЕДОМЛЕНИЯ**\n━━━━━━━━━━━━━━━━━━━━━\n\nНовых уведомлений нет"
        await send_new_message(query, text, back_to_main_button())
        return
    
    text = "🔔 **УВЕДОМЛЕНИЯ**\n━━━━━━━━━━━━━━━━━━━━━\n\n"
    for notif_id, message, notif_type, created_at in notifications:
        icon = "📌" if notif_type == "info" else "🎉" if notif_type == "promo" else "⚠️"
        date_short = created_at[5:16].replace("-", ".")
        text += f"{icon} {message}\n   📅 {date_short}\n\n"
    
    mark_notifications_read(user_id)
    await send_new_message(query, text, back_to_main_button())

async def show_balance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    user_id = update.effective_user.id
    bal = get_balance(user_id)
    discount = get_loyalty_discount(user_id)
    level = get_user(user_id)
    level_name = level[12].upper() if level else "BRONZE"
    
    if bal >= 5000:
        status = "🟢 ОТЛИЧНО"
    elif bal >= 2000:
        status = "🟡 ХОРОШО"
    elif bal >= 500:
        status = "🟠 НОРМАЛЬНО"
    else:
        status = "🔴 МАЛО"
    
    text = f"💰 **ТВОЙ БАЛАНС:** `{bal}` ₽\n📊 **Статус:** {status}\n🏆 **Уровень:** {level_name} (скидка {discount}%)"
    
    if bal < LOW_BALANCE_WARNING:
        text += f"\n\n⚠️ Баланс ниже {LOW_BALANCE_WARNING} ₽. Рекомендуем пополнить!"
    
    await send_new_message(query, text, back_to_main_button())

async def show_referral(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    user_id = update.effective_user.id
    code = get_referral_code(user_id)
    count, total_bonus = get_referral_stats(user_id)
    
    if not code:
        await send_new_message(query, "❌ Ошибка: не найден реферальный код.", back_to_main_button())
        return
    
    link = f"https://t.me/{BOT_USERNAME}?start={code}"
    
    text = (
        f"🔗 **РЕФЕРАЛЬНАЯ ПРОГРАММА**\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"👥 **Твоя ссылка:**\n`{link}`\n\n"
        f"📊 **Приглашено друзей:** {count}\n"
        f"💰 **Заработано бонусов:** {total_bonus} ₽\n\n"
        f"🎁 За каждого друга ты и друг получаете +{REFERRAL_BONUS} ₽"
    )
    
    await send_new_message(query, text, back_to_main_button())

async def show_history(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    user_id = update.effective_user.id
    transactions = get_user_transactions(user_id, 15)
    
    if not transactions:
        text = "📜 **ИСТОРИЯ ОПЕРАЦИЙ**\n━━━━━━━━━━━━━━━━━━━━━\n\nПока пусто..."
        await send_new_message(query, text, back_to_main_button())
        return
    
    text = "📜 **ИСТОРИЯ ОПЕРАЦИЙ**\n━━━━━━━━━━━━━━━━━━━━━\n\n"
    for amt, typ, desc, dt in transactions:
        date_short = dt[5:16].replace("-", ".")
        if typ in ("topup", "bonus", "admin_bonus", "ymoney"):
            text += f"✅ `+{amt}` ₽ — {desc}\n   📅 {date_short}\n\n"
        else:
            text += f"🔻 `-{amt}` ₽ — {desc}\n   📅 {date_short}\n\n"
    
    await send_new_message(query, text, back_to_main_button())

async def show_catalog(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    await send_new_message(query, "📦 **КАТАЛОГ УСЛУГ**", catalog_keyboard())

async def handle_order(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    user_id = update.effective_user.id
    data = query.data
    
    if data == "order_rent":
        price = PRICES["rent"]
        name = "🏠 АРЕНДА КУБА"
    elif data == "order_buy":
        price = PRICES["buy"]
        name = "🛒 ПОКУПКА КУБА"
    else:
        return
    
    bal = get_balance(user_id)
    
    if bal >= price:
        update_balance(user_id, -price, "spend", name)
        text = f"✅ **{name}**\n💰 Списано: `{price}` ₽\n💳 Остаток: `{get_balance(user_id)}` ₽"
        await send_new_message(query, text, back_to_main_button())
        await context.bot.send_message(ADMIN_ID, f"💰 Клиент {user_id} оплатил {name} — {price} ₽")
    else:
        text = f"❌ **НЕДОСТАТОЧНО СРЕДСТВ**\n💰 Нужно: `{price}` ₽\n💳 У тебя: `{bal}` ₽"
        await send_new_message(query, text, back_to_main_button())

async def show_subscriptions(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    await send_new_message(query, "🎫 **АБОНЕМЕНТЫ**", subscriptions_keyboard())

async def buy_subscription(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    user_id = update.effective_user.id
    sub_index = int(query.data.split("_")[2])
    sub = SUBSCRIPTIONS[sub_index]
    bal = get_balance(user_id)
    
    if bal >= sub["price"]:
        if activate_subscription(user_id, sub_index):
            text = f"✅ **АБОНЕМЕНТ АКТИВИРОВАН!**\n🎫 {sub['name']}\n📦 {sub['deliveries']} доставок\n💰 Стоимость: {sub['price']} ₽"
        else:
            text = "❌ Ошибка при активации"
    else:
        text = f"❌ **НЕДОСТАТОЧНО СРЕДСТВ**\n💰 Нужно: `{sub['price']}` ₽\n💳 У тебя: `{bal}` ₽"
    
    await send_new_message(query, text, back_to_main_button())

async def back_to_catalog(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    await send_new_message(query, "📦 **КАТАЛОГ УСЛУГ**", catalog_keyboard())

# ========== ПОПОЛНЕНИЕ БАЛАНСА ==========
async def topup_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    text = (
        "💸 **ПОПОЛНЕНИЕ БАЛАНСА**\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "Выбери способ пополнения:\n\n"
        "💳 **ЮMoney** - 0% комиссии, мгновенно\n"
        "📸 **По чеку** - отправь скриншот, админ подтвердит\n\n"
        f"✨ Бонус {BONUS_PERCENT}% при пополнении от {BONUS_THRESHOLD} ₽"
    )
    
    await send_new_message(query, text, topup_choice_keyboard())

# ========== ЮMONEY ПОПОЛНЕНИЕ ==========
async def topup_ymoney_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    text = (
        "💳 **ПОПОЛНЕНИЕ ЧЕРЕЗ ЮMoney**\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "Введи сумму пополнения (от 100 ₽):\n\n"
        f"✨ Бонус {BONUS_PERCENT}% при пополнении от {BONUS_THRESHOLD} ₽"
    )
    
    await send_new_message(query, text)
    return AWAITING_YMONEY_AMOUNT

async def topup_ymoney_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        amount = int(update.message.text.strip())
        if amount < 100:
            await update.message.reply_text("❌ Минимальная сумма пополнения 100 ₽")
            return AWAITING_YMONEY_AMOUNT
    except:
        await update.message.reply_text("❌ Введи корректное число")
        return AWAITING_YMONEY_AMOUNT
    
    context.user_data['ymoney_amount'] = amount
    
    # Генерируем уникальный код для подтверждения
    code = ''.join(random.choices(string.digits, k=4))
    user_id = update.effective_user.id
    
    save_ymoney_payment(user_id, amount, code)
    
    text = (
        f"💳 **ИНСТРУКЦИЯ ПО ОПЛАТЕ**\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"1️⃣ Переведи **{amount} ₽** на кошелек ЮMoney:\n"
        f"`{YMONEY_WALLET}`\n\n"
        f"2️⃣ В **комментарии к переводу** укажи код:\n"
        f"`{code}`\n\n"
        f"3️⃣ После перевода нажми кнопку **«Я ПЕРЕВЕЛ»**\n\n"
        f"⚠️ *Без кода в комментарии зачисление не произойдет!*"
    )
    
    keyboard = [[InlineKeyboardButton("✅ Я ПЕРЕВЕЛ", callback_data="ymoney_paid")]]
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))
    return AWAITING_YMONEY_CODE

async def ymoney_paid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    text = (
        "🔍 **ПРОВЕРКА ПЛАТЕЖА**\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "Введи код из комментария к переводу (4 цифры):"
    )
    
    await send_new_message(query, text)
    return AWAITING_YMONEY_CODE

async def ymoney_verify_code(update: Update, context: ContextTypes.DEFAULT_TYPE):
    code = update.message.text.strip()
    user_id = update.effective_user.id
    amount = context.user_data.get('ymoney_amount', 0)
    
    # Проверяем платеж
    payment_user_id, payment_amount = confirm_ymoney_payment(code)
    
    if payment_user_id == user_id and payment_amount == amount:
        # Начисляем бонус
        bonus = 0
        if amount >= BONUS_THRESHOLD:
            bonus = int(amount * BONUS_PERCENT / 100)
        
        update_balance(user_id, amount, "ymoney", f"💳 Пополнение через ЮMoney: {amount} ₽")
        if bonus > 0:
            update_balance(user_id, bonus, "bonus", f"🎁 Бонус за пополнение {amount} ₽")
        
        add_notification(user_id, f"✅ Баланс пополнен на {amount} ₽! +{bonus} ₽ бонус", "info")
        
        await update.message.reply_text(
            f"✅ **ПЛАТЕЖ ПОДТВЕРЖДЕН!**\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"💰 Зачислено: {amount} ₽\n"
            f"{f'🎁 Бонус: +{bonus} ₽' if bonus else ''}\n"
            f"💳 Новый баланс: {get_balance(user_id)} ₽",
            parse_mode="Markdown",
            reply_markup=back_to_main_button()
        )
        
        await context.bot.send_message(
            ADMIN_ID,
            f"✅ ЮMoney платеж подтвержден!\n👤 ID: {user_id}\n💰 {amount} ₽\n🔑 Код: {code}"
        )
    else:
        await update.message.reply_text(
            "❌ **ПЛАТЕЖ НЕ НАЙДЕН**\n"
            "━━━━━━━━━━━━━━━━━━━━━\n\n"
            "Проверь код или подожди 1-2 минуты.\n\n"
            "Если проблема повторяется - напиши администратору.",
            reply_markup=back_to_main_button()
        )
    
    context.user_data.clear()
    return ConversationHandler.END

# ========== ПОПОЛНЕНИЕ ПО ЧЕКУ ==========
async def topup_photo_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    text = f"💸 **ПОПОЛНЕНИЕ ПО ЧЕКУ**\n━━━━━━━━━━━━━━━━━━━━━\n\nВведи сумму в рублях.\n\n✨ Бонус {BONUS_PERCENT}% при пополнении от {BONUS_THRESHOLD} ₽"
    
    await send_new_message(query, text)
    return AWAITING_TOPUP_AMOUNT

async def topup_photo_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        amount = int(update.message.text.strip())
        if amount <= 0:
            raise ValueError
    except:
        await update.message.reply_text("❌ Введи положительное число")
        return AWAITING_TOPUP_AMOUNT
    
    context.user_data['topup_amount'] = amount
    
    bonus = 0
    if amount >= BONUS_THRESHOLD:
        bonus = int(amount * BONUS_PERCENT / 100)
        bonus_text = f"\n🎁 Бонус: +{bonus} ₽"
    else:
        bonus_text = ""
    
    await update.message.reply_text(f"✅ Сумма: {amount} ₽{bonus_text}\n\n📸 Теперь отправь СКРИНШОТ ЧЕКА")
    return AWAITING_TOPUP_PHOTO

async def topup_photo_save(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message.photo:
        await update.message.reply_text("❌ Отправь фото чека")
        return AWAITING_TOPUP_PHOTO
    
    photo = update.message.photo[-1]
    amount = context.user_data.get('topup_amount', 0)
    user_id = update.effective_user.id
    user = update.effective_user
    
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("INSERT INTO pending_topups (user_id, amount, status, created_at) VALUES (?, ?, ?, ?)",
              (user_id, amount, 'waiting_photo', datetime.now().isoformat()))
    topup_id = c.lastrowid
    conn.commit()
    conn.close()
    
    caption = f"🆕 **НОВАЯ ЗАЯВКА #{topup_id}**\n👤 {user.full_name}\n🆔 {user_id}\n💰 {amount} ₽"
    
    keyboard = [
        [InlineKeyboardButton("✅ ПОДТВЕРДИТЬ", callback_data=f"confirm_topup_{topup_id}")],
        [InlineKeyboardButton("❌ ОТКЛОНИТЬ", callback_data=f"reject_topup_{topup_id}")]
    ]
    
    await context.bot.send_photo(chat_id=ADMIN_ID, photo=photo.file_id, caption=caption, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))
    
    await update.message.reply_text(f"✅ ЗАЯВКА #{topup_id} ОТПРАВЛЕНА!\nОжидай подтверждения.", reply_markup=back_to_main_button())
    
    context.user_data.clear()
    return ConversationHandler.END

# ========== ДОСТАВКА ==========
async def order_delivery_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    text = (
        "🚚 **ДОСТАВКА ВОДЫ**\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "Как ты хочешь указать адрес доставки?"
    )
    
    await send_new_message(query, text, address_choice_keyboard())

async def address_current(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    context.user_data['address_method'] = 'current'
    context.user_data['awaiting_delivery_location'] = True
    
    text = (
        "📍 **ОТПРАВЬ ТЕКУЩУЮ ГЕОЛОКАЦИЮ**\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "Нажми на кнопку внизу и отправь **своё местоположение**.\n\n"
        f"💰 Формула расчёта: {DELIVERY_BASE_PRICE} ₽ + {DELIVERY_PRICE_PER_KM} ₽/км"
    )
    
    location_keyboard = ReplyKeyboardMarkup(
        [[KeyboardButton("📍 ОТПРАВИТЬ ГЕОЛОКАЦИЮ", request_location=True)]],
        resize_keyboard=True, one_time_keyboard=True
    )
    
    try:
        await query.message.delete()
    except:
        pass
    
    await query.message.chat.send_message(text=text, parse_mode="Markdown", reply_markup=location_keyboard)

async def address_manual(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    context.user_data['address_method'] = 'manual'
    context.user_data['awaiting_delivery_location'] = True
    
    text = (
        "🗺️ **ВЫБЕРИ АДРЕС НА КАРТЕ**\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "📱 **На телефоне:**\n"
        "• Нажми на карту пальцем\n"
        "• Передвинь маркер в нужное место\n"
        "• Нажми «Отправить»\n\n"
        "💻 **На компьютере:**\n"
        "• Кликни мышкой в любую точку карты\n\n"
        f"💰 Формула расчёта: {DELIVERY_BASE_PRICE} ₽ + {DELIVERY_PRICE_PER_KM} ₽/км\n"
        f"📏 Максимальное расстояние: {DELIVERY_MAX_DISTANCE} км"
    )
    
    location_keyboard = ReplyKeyboardMarkup(
        [[KeyboardButton("🗺️ ВЫБРАТЬ ТОЧКУ НА КАРТЕ", request_location=True)]],
        resize_keyboard=True, one_time_keyboard=True
    )
    
    try:
        await query.message.delete()
    except:
        pass
    
    await query.message.chat.send_message(text=text, parse_mode="Markdown", reply_markup=location_keyboard)

async def handle_client_location(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.user_data.get('awaiting_delivery_location'):
        await update.message.reply_text("❌ Сначала выбери опцию доставки в меню", reply_markup=ReplyKeyboardRemove())
        return
    
    if not update.message.location:
        await update.message.reply_text("❌ Отправь геолокацию через кнопку")
        return
    
    address_method = context.user_data.get('address_method', 'current')
    
    await update.message.reply_text("⏳ Рассчитываю стоимость...", reply_markup=ReplyKeyboardRemove())
    
    user_lat = update.message.location.latitude
    user_lon = update.message.location.longitude
    user_id = update.effective_user.id
    user_name = update.effective_user.full_name
    
    if address_method == 'manual':
        address_text = f"🗺️ Точка на карте: {user_lat:.6f}, {user_lon:.6f}"
    else:
        address_text = f"📍 Текущее местоположение: {user_lat:.6f}, {user_lon:.6f}"
    
    distance = calculate_distance_direct(WAREHOUSE_LAT, WAREHOUSE_LON, user_lat, user_lon)
    
    if distance > DELIVERY_MAX_DISTANCE:
        await update.message.reply_text(
            f"❌ **ДОСТАВКА НЕВОЗМОЖНА**\n📍 Расстояние: {distance:.1f} км\n🚫 Максимум: {DELIVERY_MAX_DISTANCE} км",
            parse_mode="Markdown", reply_markup=back_to_main_button()
        )
        context.user_data.pop('awaiting_delivery_location', None)
        context.user_data.pop('address_method', None)
        return
    
    delivery_price = calculate_delivery_price(distance)
    bal = get_balance(user_id)
    discount = get_loyalty_discount(user_id)
    
    if discount > 0:
        old_price = delivery_price
        delivery_price = delivery_price * (100 - discount) // 100
        discount_text = f"\n🎁 Скидка {discount}%: {old_price} → {delivery_price} ₽"
    else:
        discount_text = ""
    
    text = (
        f"🚚 **РАСЧЁТ ДОСТАВКИ**\n━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"{address_text}\n📏 Расстояние: {distance:.1f} км\n"
        f"💰 Стоимость: {delivery_price} ₽{discount_text}\n💳 Ваш баланс: {bal} ₽\n"
    )
    
    if bal >= delivery_price:
        sub = get_active_subscription(user_id)
        if sub:
            text += f"\n🎫 У вас есть абонемент! Осталось доставок: {sub[2]}\n💰 Спишется: 0 ₽"
            context.user_data['use_subscription'] = True
            context.user_data['delivery_price'] = 0
        else:
            text += "\n✅ Денег достаточно!"
            context.user_data['use_subscription'] = False
            context.user_data['delivery_price'] = delivery_price
        
        context.user_data['delivery_distance'] = distance
        context.user_data['user_lat'] = user_lat
        context.user_data['user_lon'] = user_lon
        context.user_data['user_address'] = address_text
        
        keyboard = [[InlineKeyboardButton("✅ ПОДТВЕРДИТЬ ДОСТАВКУ", callback_data="confirm_delivery")],
                    [InlineKeyboardButton("🏠 ГЛАВНОЕ МЕНЮ", callback_data="main_menu")]]
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))
    else:
        text += f"\n❌ **НЕДОСТАТОЧНО СРЕДСТВ**\nНе хватает: {delivery_price - bal} ₽"
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=back_to_main_button())
        context.user_data.pop('awaiting_delivery_location', None)
        context.user_data.pop('address_method', None)

async def confirm_delivery(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    user_id = update.effective_user.id
    user_name = update.effective_user.full_name
    distance = context.user_data.get('delivery_distance', 0)
    delivery_price = context.user_data.get('delivery_price', DELIVERY_BASE_PRICE)
    user_lat = context.user_data.get('user_lat', 0)
    user_lon = context.user_data.get('user_lon', 0)
    user_address = context.user_data.get('user_address', "Адрес не указан")
    use_sub = context.user_data.get('use_subscription', False)
    
    if use_sub:
        if use_subscription_delivery(user_id):
            sub = get_active_subscription(user_id)
            remaining = sub[2] - 1 if sub else 0
            price_to_pay = 0
            text = f"✅ **ДОСТАВКА ПО АБОНЕМЕНТУ!**\n📍 {distance:.1f} км\n💰 Списано: 0 ₽\n📦 Осталось доставок: {remaining}"
        else:
            text = "❌ Ошибка: абонемент не найден"
            await send_new_message(query, text, back_to_main_button())
            return
    else:
        bal = get_balance(user_id)
        if bal >= delivery_price:
            update_balance(user_id, -delivery_price, "spend", f"🚚 Доставка воды ({distance:.1f} км)")
            price_to_pay = delivery_price
            text = f"✅ **ДОСТАВКА ПОДТВЕРЖДЕНА!**\n📍 {distance:.1f} км\n💰 Списано: {delivery_price} ₽\n💳 Остаток: {get_balance(user_id)} ₽"
        else:
            text = "❌ **НЕДОСТАТОЧНО СРЕДСТВ**"
            await send_new_message(query, text, back_to_main_button())
            return
    
    delivery_id = create_delivery(user_id, user_name, user_address, f"Доставка воды, {distance:.1f} км", price_to_pay, user_lat, user_lon, distance)
    
    add_notification(user_id, f"✅ Заказ #{delivery_id} подтвержден! Ожидайте курьера.", "info")
    
    await context.bot.send_message(ADMIN_ID, f"🆕 **НОВЫЙ ЗАКАЗ #{delivery_id}**\n👤 {user_name} (ID: {user_id})\n📍 {user_address}\n💰 {price_to_pay} ₽\n📏 {distance:.1f} км")
    
    await send_new_message(query, text + "\n\n🚚 Ожидайте курьера!", back_to_main_button())
    
    context.user_data.clear()

# ========== АДМИН-ПАНЕЛЬ ==========
async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        if update.message:
            await update.message.reply_text("❌ Нет доступа")
        return
    
    if update.callback_query:
        query = update.callback_query
        try:
            await query.answer()
        except:
            pass
        await send_new_message(query, "👨‍💼 **АДМИН-ПАНЕЛЬ**", admin_panel_keyboard())
    else:
        await update.message.reply_text("👨‍💼 **АДМИН-ПАНЕЛЬ**", parse_mode="Markdown", reply_markup=admin_panel_keyboard())

async def admin_crm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    await send_new_message(query, "👥 **CRM КЛИЕНТЫ**", admin_crm_keyboard())

async def crm_all_clients(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    users = get_all_users()
    
    if not users:
        await send_new_message(query, "📋 Пользователей пока нет", admin_crm_keyboard())
        return
    
    text = "👥 **ВСЕ КЛИЕНТЫ**\n━━━━━━━━━━━━━━━━━━━━━\n\n"
    
    for user_id, username, full_name, balance, total_orders, total_spent, loyalty_level in users[:30]:
        level_icon = {"bronze": "🥉", "silver": "🥈", "gold": "🥇", "platinum": "💎"}.get(loyalty_level, "🥉")
        name_display = (full_name or "Без имени")[:25]
        text += f"{level_icon} `{user_id}` | {name_display}\n   💰{balance}₽ | 📦{total_orders} | 💎{total_spent}₽\n\n"
    
    if len(users) > 30:
        text += f"\n📊 *Всего: {len(users)} клиентов*"
    
    keyboard = [[InlineKeyboardButton("◀️ НАЗАД", callback_data="admin_crm")]]
    await send_new_message(query, text, InlineKeyboardMarkup(keyboard))

async def crm_top_clients(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    top_clients = get_top_customers(15)
    
    if not top_clients:
        await send_new_message(query, "📋 Нет данных", admin_crm_keyboard())
        return
    
    text = "🏆 **ТОП КЛИЕНТОВ**\n━━━━━━━━━━━━━━━━━━━━━\n\n"
    
    for i, (user_id, full_name, total_spent, total_orders, loyalty_level) in enumerate(top_clients, 1):
        medal = "🥇" if i == 1 else "🥈" if i == 2 else "🥉" if i == 3 else "📌"
        level_icon = {"bronze": "🥉", "silver": "🥈", "gold": "🥇", "platinum": "💎"}.get(loyalty_level, "🥉")
        name_display = (full_name or f"User_{user_id}")[:20]
        text += f"{medal} {level_icon} **{i}. {name_display}**\n   💰 {total_spent} ₽ | 📦 {total_orders}\n\n"
    
    keyboard = [[InlineKeyboardButton("◀️ НАЗАД", callback_data="admin_crm")]]
    await send_new_message(query, text, InlineKeyboardMarkup(keyboard))

async def crm_inactive(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    inactive = get_inactive_users(30)
    
    if not inactive:
        await send_new_message(query, "✅ Нет неактивных пользователей за 30 дней", admin_crm_keyboard())
        return
    
    text = "💤 **НЕАКТИВНЫЕ (>30 дней)**\n━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
    
    for user_id, full_name, balance in inactive[:20]:
        name_display = (full_name or f"User_{user_id}")[:25]
        text += f"🆔 `{user_id}` | {name_display} | 💰{balance}₽\n"
    
    if len(inactive) > 20:
        text += f"\n📊 *Всего: {len(inactive)}*"
    
    keyboard = [[InlineKeyboardButton("◀️ НАЗАД", callback_data="admin_crm")]]
    await send_new_message(query, text, InlineKeyboardMarkup(keyboard))

async def crm_reviews(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("""SELECT r.id, r.user_id, c.full_name, r.rating, r.comment, r.created_at 
                 FROM reviews r JOIN clients c ON r.user_id = c.user_id 
                 ORDER BY r.created_at DESC LIMIT 20""")
    reviews = c.fetchall()
    conn.close()
    
    if not reviews:
        await send_new_message(query, "⭐ Отзывов пока нет", admin_crm_keyboard())
        return
    
    text = "⭐ **ОТЗЫВЫ КЛИЕНТОВ**\n━━━━━━━━━━━━━━━━━━━━━\n\n"
    
    for rev_id, user_id, full_name, rating, comment, created_at in reviews:
        stars = "⭐" * rating + "☆" * (5 - rating)
        date_short = created_at[5:16].replace("-", ".")
        comment_short = (comment or "Без комментария")[:50]
        text += f"👤 {full_name} (ID:{user_id})\n{stars} {rating}/5\n📅 {date_short}\n💬 {comment_short}\n\n"
    
    keyboard = [[InlineKeyboardButton("◀️ НАЗАД", callback_data="admin_crm")]]
    await send_new_message(query, text, InlineKeyboardMarkup(keyboard))

async def crm_sales_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    delivery_stats = get_delivery_stats()
    
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT SUM(amount) FROM transactions WHERE type = 'spend'")
    total_revenue = c.fetchone()[0] or 0
    c.execute("SELECT SUM(amount) FROM transactions WHERE type = 'topup'")
    total_topups = c.fetchone()[0] or 0
    c.execute("SELECT SUM(amount) FROM transactions WHERE type = 'ymoney'")
    total_ymoney = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(*) FROM clients")
    total_clients = c.fetchone()[0] or 0
    conn.close()
    
    text = (
        f"📈 **ОТЧЕТ ПО ПРОДАЖАМ**\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"👥 **Клиентов:** {total_clients}\n"
        f"💰 **Выручка:** {total_revenue} ₽\n"
        f"💳 **Пополнений:** {total_topups + total_ymoney} ₽\n"
        f"  • ЮMoney: {total_ymoney} ₽\n"
        f"  • По чеку: {total_topups} ₽\n\n"
        f"🚚 **ДОСТАВКИ:**\n"
        f"  • Завершено: {delivery_stats['completed']}\n"
        f"  • В пути: {delivery_stats['in_progress']}\n"
        f"  • Ожидают: {delivery_stats['waiting']}\n"
        f"  • Доход от доставок: {delivery_stats['total_revenue']} ₽"
    )
    
    keyboard = [[InlineKeyboardButton("◀️ НАЗАД", callback_data="admin_crm")]]
    await send_new_message(query, text, InlineKeyboardMarkup(keyboard))

async def admin_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("SELECT COUNT(*), SUM(balance) FROM clients")
    total_clients, total_balance = c.fetchone()
    c.execute("SELECT COUNT(*) FROM clients WHERE loyalty_level = 'platinum'")
    platinum = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(*) FROM clients WHERE loyalty_level = 'gold'")
    gold = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(*) FROM clients WHERE loyalty_level = 'silver'")
    silver = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(*) FROM clients WHERE loyalty_level = 'bronze'")
    bronze = c.fetchone()[0] or 0
    delivery_stats = get_delivery_stats()
    conn.close()
    
    text = (
        f"📊 **СТАТИСТИКА**\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"👥 **Клиентов:** {total_clients or 0}\n"
        f"💰 **Баланс:** {total_balance or 0} ₽\n\n"
        f"🏆 **Лояльность:**\n"
        f"  💎 Платина: {platinum}\n"
        f"  🥇 Золото: {gold}\n"
        f"  🥈 Серебро: {silver}\n"
        f"  🥉 Бронза: {bronze}\n\n"
        f"🚚 **Доставки:**\n"
        f"  • Завершено: {delivery_stats['completed']}\n"
        f"  • В пути: {delivery_stats['in_progress']}\n"
        f"  • Ожидают: {delivery_stats['waiting']}"
    )
    
    await send_new_message(query, text, admin_panel_keyboard())

async def admin_give_bonus_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    text = (
        "💸 **ВЫДАЧА БОНУСА**\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "Введи ID пользователя для начисления бонуса.\n\n"
        "Пользователь может узнать ID в профиле: 👤 МОЙ ПРОФИЛЬ"
    )
    
    await send_new_message(query, text)
    return ADMIN_AWAITING_USER_ID

async def admin_get_user_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        user_id = int(update.message.text.strip())
    except ValueError:
        await update.message.reply_text("❌ Введи корректный числовой ID")
        return ADMIN_AWAITING_USER_ID
    
    user = get_user(user_id)
    
    if not user:
        await update.message.reply_text(f"❌ Пользователь с ID {user_id} не найден")
        return ADMIN_AWAITING_USER_ID
    
    context.user_data['bonus_user_id'] = user_id
    context.user_data['bonus_user_name'] = user[2] or "Неизвестно"
    
    await update.message.reply_text(
        f"👤 **Найден:** {context.user_data['bonus_user_name']} (ID: {user_id})\n"
        f"💰 Баланс: {user[6]} ₽\n\n"
        f"Введи сумму бонуса:",
        parse_mode="Markdown"
    )
    return ADMIN_AWAITING_BONUS_AMOUNT

async def admin_give_bonus_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        amount = int(update.message.text.strip())
        if amount <= 0:
            raise ValueError
    except:
        await update.message.reply_text("❌ Введи положительное число")
        return ADMIN_AWAITING_BONUS_AMOUNT
    
    user_id = context.user_data.get('bonus_user_id')
    user_name = context.user_data.get('bonus_user_name')
    
    update_balance(user_id, amount, "admin_bonus", f"👑 Бонус от администратора: {amount} ₽")
    new_balance = get_balance(user_id)
    add_notification(user_id, f"🎉 Вам начислен бонус {amount} ₽!", "promo")
    
    await update.message.reply_text(
        f"✅ **БОНУС ВЫДАН!**\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 {user_name} (ID: {user_id})\n"
        f"💰 +{amount} ₽\n"
        f"💳 Новый баланс: {new_balance} ₽",
        parse_mode="Markdown",
        reply_markup=admin_panel_keyboard()
    )
    
    await context.bot.send_message(user_id, f"🎉 **Вам начислен бонус!**\n💰 +{amount} ₽\n💳 Баланс: {new_balance} ₽")
    
    context.user_data.clear()
    return ConversationHandler.END

async def admin_broadcast_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    text = (
        "📢 **РАССЫЛКА**\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "Введи текст сообщения для рассылки ВСЕМ пользователям.\n\n"
        "❌ /cancel - отмена"
    )
    
    await send_new_message(query, text)
    return ADMIN_AWAITING_BROADCAST_TEXT

async def admin_send_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message_text = update.message.text
    
    await update.message.reply_text("⏳ Начинаю рассылку...")
    
    users = get_all_users()
    sent = 0
    failed = 0
    
    for user in users:
        try:
            await context.bot.send_message(
                user[0],
                f"📢 **РАССЫЛКА**\n\n{message_text}",
                parse_mode="Markdown"
            )
            sent += 1
            await asyncio.sleep(0.05)
        except:
            failed += 1
    
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("INSERT INTO broadcasts (message, sent_count, created_at) VALUES (?, ?, ?)",
              (message_text, sent, datetime.now().isoformat()))
    conn.commit()
    conn.close()
    
    await update.message.reply_text(
        f"✅ **РАССЫЛКА ЗАВЕРШЕНА**\n"
        f"📤 Отправлено: {sent}\n"
        f"❌ Ошибок: {failed}\n"
        f"👥 Всего: {len(users)}",
        reply_markup=admin_panel_keyboard()
    )
    
    return ConversationHandler.END

async def admin_prices(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    await send_new_message(query, "💰 **УПРАВЛЕНИЕ ЦЕНАМИ**", admin_prices_keyboard())

async def admin_photos(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    await send_new_message(query, "📸 **ЗАГРУЗКА ФОТО**", admin_photos_keyboard())

async def admin_delivery_settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    await send_new_message(query, "🗺️ **НАСТРОЙКИ ДОСТАВКИ**", admin_delivery_keyboard())

async def admin_active_deliveries(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    waiting = get_waiting_deliveries()
    active = get_active_deliveries()
    
    if not waiting and not active:
        await send_new_message(query, "🚚 Нет активных заказов", admin_panel_keyboard())
        return
    
    text = "🚚 **АКТИВНЫЕ ДОСТАВКИ**\n━━━━━━━━━━━━━━━━━━━━━\n\n"
    all_deliveries = []
    
    if waiting:
        text += "**⏳ Ожидают:**\n"
        for d in waiting:
            delivery_id, client_id, client_name, client_address, order_text, price, _, _, distance = d
            text += f"• #{delivery_id} — {client_name} — {price}₽ ({distance:.1f}км)\n"
            all_deliveries.append((delivery_id, client_name, price, False))
        text += "\n"
    
    if active:
        text += "**🟢 В пути:**\n"
        for d in active:
            delivery_id, client_id, client_name, client_address, order_text, price, _, _, distance, is_streaming = d
            text += f"• #{delivery_id} — {client_name} — {price}₽ ({distance:.1f}км)\n"
            all_deliveries.append((delivery_id, client_name, price, True))
    
    keyboard = []
    for d in all_deliveries:
        delivery_id, client_name, price, is_active = d
        icon = "🟢" if is_active else "⏳"
        keyboard.append([InlineKeyboardButton(f"{icon} #{delivery_id} — {client_name}", callback_data=f"select_delivery_{delivery_id}")])
    keyboard.append([InlineKeyboardButton("◀️ НАЗАД", callback_data="admin_back")])
    
    await send_new_message(query, text, InlineKeyboardMarkup(keyboard))

async def admin_select_delivery(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    delivery_id = int(query.data.split("_")[-1])
    delivery_info = get_delivery_info(delivery_id)
    
    if not delivery_info:
        await send_new_message(query, "❌ Заказ не найден", admin_panel_keyboard())
        return
    
    client_id, client_name, client_address, order_text, price, status, _, _, distance, _, is_streaming = delivery_info
    
    text = (
        f"🚚 **ЗАКАЗ #{delivery_id}**\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"👤 {client_name} (ID: {client_id})\n"
        f"📍 {client_address}\n"
        f"💰 {price} ₽\n📏 {distance:.1f} км\n"
        f"📊 Статус: {'🟢 В пути' if status == 'in_progress' else '⏳ Ожидает'}"
    )
    
    await send_new_message(query, text, active_delivery_actions_keyboard(delivery_id, is_streaming))

async def refresh_delivery(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    delivery_id = int(query.data.split("_")[-1])
    await admin_select_delivery(update, context)

async def start_live_location(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    delivery_id = int(query.data.split("_")[-1])
    context.user_data['live_delivery_id'] = delivery_id
    
    text = (
        "📍 **LIVE LOCATION**\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "1️⃣ Нажми «ПОДЕЛИТЬСЯ LIVE LOCATION»\n"
        "2️⃣ Выбери «Поделиться в реальном времени»\n"
        f"3️⃣ Установи время: {LIVE_LOCATION_DURATION // 60} минут\n\n"
        "✅ Клиент увидит твое движение!"
    )
    
    location_keyboard = ReplyKeyboardMarkup(
        [[KeyboardButton("📍 ПОДЕЛИТЬСЯ LIVE LOCATION", request_location=True)]],
        resize_keyboard=True, one_time_keyboard=True
    )
    
    try:
        await query.message.delete()
    except:
        pass
    
    await query.message.chat.send_message(text=text, parse_mode="Markdown", reply_markup=location_keyboard)

async def handle_live_location(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    
    delivery_id = context.user_data.get('live_delivery_id')
    if not delivery_id:
        await update.message.reply_text("❌ Выбери заказ заново")
        return
    
    delivery_info = get_delivery_info(delivery_id)
    if not delivery_info:
        await update.message.reply_text("❌ Заказ не найден")
        return
    
    client_id, client_name, _, _, _, status, _, _, _, _, _ = delivery_info
    
    if status == "waiting":
        start_delivery(delivery_id)
    
    location = update.message.location
    live_period = location.live_period or LIVE_LOCATION_DURATION
    
    sent_message = await context.bot.send_location(
        chat_id=client_id,
        latitude=location.latitude,
        longitude=location.longitude,
        live_period=live_period
    )
    
    save_live_message_id(delivery_id, sent_message.message_id)
    
    await update.message.reply_text(f"✅ LIVE LOCATION запущена!\n👤 Клиент: {client_name}\n⏱️ {live_period//60} минут", reply_markup=ReplyKeyboardRemove())
    context.user_data.clear()

async def stop_location_stream(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    delivery_id = int(query.data.split("_")[-1])
    delivery_info = get_delivery_info(delivery_id)
    
    if delivery_info and delivery_info[9]:
        try:
            await context.bot.stop_message_live_location(chat_id=delivery_info[0], message_id=delivery_info[9])
        except:
            pass
    
    conn = sqlite3.connect('water_bot.db')
    c = conn.cursor()
    c.execute("UPDATE active_deliveries SET is_streaming = 0 WHERE id = ?", (delivery_id,))
    conn.commit()
    conn.close()
    
    await send_new_message(query, f"✅ LIVE LOCATION остановлена", admin_panel_keyboard())

async def admin_complete_delivery(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    delivery_id = int(query.data.split("_")[-1])
    delivery_info = get_delivery_info(delivery_id)
    
    if delivery_info:
        client_id = delivery_info[0]
        live_msg_id = delivery_info[9]
        
        if live_msg_id:
            try:
                await context.bot.stop_message_live_location(chat_id=client_id, message_id=live_msg_id)
            except:
                pass
        
        complete_delivery(delivery_id)
        add_notification(client_id, f"✅ Доставка #{delivery_id} завершена! Спасибо за заказ! 💧", "info")
        
        await context.bot.send_message(client_id, "✅ **ДОСТАВКА ЗАВЕРШЕНА!**\n\n🎉 Спасибо за заказ! 💧", reply_markup=main_menu_keyboard())
        await send_new_message(query, f"✅ Доставка #{delivery_id} завершена!", admin_panel_keyboard())
    else:
        await send_new_message(query, "❌ Заказ не найден", admin_panel_keyboard())

async def request_review(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    delivery_id = int(query.data.split("_")[-1])
    delivery_info = get_delivery_info(delivery_id)
    
    if delivery_info:
        client_id = delivery_info[0]
        
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("⭐ 5", callback_data=f"rate_5_{delivery_id}"),
             InlineKeyboardButton("⭐ 4", callback_data=f"rate_4_{delivery_id}"),
             InlineKeyboardButton("⭐ 3", callback_data=f"rate_3_{delivery_id}"),
             InlineKeyboardButton("⭐ 2", callback_data=f"rate_2_{delivery_id}"),
             InlineKeyboardButton("⭐ 1", callback_data=f"rate_1_{delivery_id}")]
        ])
        
        await context.bot.send_message(client_id, f"⭐ **Оцени доставку #{delivery_id}**\n\nКак тебе наша работа?", reply_markup=keyboard)
        await send_new_message(query, f"✅ Запрос отзыва отправлен", admin_active_deliveries_keyboard())
    else:
        await send_new_message(query, "❌ Заказ не найден", admin_panel_keyboard())

def admin_active_deliveries_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("◀️ НАЗАД", callback_data="admin_active_deliveries")]])

async def handle_rating(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    parts = query.data.split("_")
    rating = int(parts[1])
    delivery_id = int(parts[2])
    user_id = update.effective_user.id
    
    await query.message.delete()
    
    context.user_data['review_delivery_id'] = delivery_id
    context.user_data['review_rating'] = rating
    
    await query.message.chat.send_message(f"⭐ Спасибо за оценку {rating}/5!\n\nНапиши комментарий (или /skip):")
    return AWAITING_REVIEW_COMMENT

async def save_review(update: Update, context: ContextTypes.DEFAULT_TYPE):
    comment = update.message.text
    user_id = update.effective_user.id
    delivery_id = context.user_data.get('review_delivery_id')
    rating = context.user_data.get('review_rating')
    
    if comment != "/skip":
        add_review(user_id, delivery_id, rating, comment)
        await update.message.reply_text(f"✅ Спасибо за отзыв!\n⭐ {rating}/5\n💬 {comment}")
    else:
        add_review(user_id, delivery_id, rating, "")
        await update.message.reply_text(f"✅ Спасибо за оценку {rating}/5!")
    
    context.user_data.clear()
    return ConversationHandler.END

async def admin_back(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    await admin_panel(update, context)

async def admin_handle_topup_action(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except:
        pass
    
    if update.effective_user.id != ADMIN_ID:
        await send_new_message(query, "❌ Нет прав")
        return
    
    data = query.data
    
    if data.startswith("confirm_topup_"):
        topup_id = int(data.split("_")[2])
        
        conn = sqlite3.connect('water_bot.db')
        c = conn.cursor()
        c.execute("SELECT user_id, amount FROM pending_topups WHERE id = ? AND status = 'waiting_photo'", (topup_id,))
        row = c.fetchone()
        
        if not row:
            await send_new_message(query, "❌ Заявка не найдена")
            conn.close()
            return
        
        user_id, amount = row
        
        bonus = 0
        if amount >= BONUS_THRESHOLD:
            bonus = int(amount * BONUS_PERCENT / 100)
        
        update_balance(user_id, amount, "topup", f"Пополнение #{topup_id}")
        if bonus > 0:
            update_balance(user_id, bonus, "bonus", f"Бонус за пополнение {amount} ₽")
        
        c.execute("UPDATE pending_topups SET status = 'confirmed' WHERE id = ?", (topup_id,))
        conn.commit()
        conn.close()
        
        add_notification(user_id, f"✅ Пополнение {amount} ₽ подтверждено!", "info")
        
        await context.bot.send_message(user_id, f"✅ **ПОПОЛНЕНИЕ ПОДТВЕРЖДЕНО!**\n💰 {amount} ₽\n{f'🎁 +{bonus} ₽ бонус' if bonus else ''}")
        await send_new_message(query, f"✅ Подтверждено #{topup_id}")
    
    elif data.startswith("reject_topup_"):
        topup_id = int(data.split("_")[2])
        
        conn = sqlite3.connect('water_bot.db')
        c = conn.cursor()
        c.execute("SELECT user_id, amount FROM pending_topups WHERE id = ? AND status = 'waiting_photo'", (topup_id,))
        row = c.fetchone()
        
        if row:
            user_id, amount = row
            c.execute("UPDATE pending_topups SET status = 'rejected' WHERE id = ?", (topup_id,))
            conn.commit()
            await context.bot.send_message(user_id, f"❌ ЗАЯВКА ОТКЛОНЕНА\n💰 {amount} ₽\nЧек не прошел проверку.")
            await send_new_message(query, f"❌ Отклонено #{topup_id}")
        
        conn.close()

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("❌ Отменено", reply_markup=ReplyKeyboardRemove())
    context.user_data.clear()
    return ConversationHandler.END

# ========== ЗАПУСК ==========
def main():
    init_db()
    app = Application.builder().token(TOKEN).build()
    
    # ConversationHandler для пополнения ЮMoney
    conv_ymoney = ConversationHandler(
        entry_points=[CallbackQueryHandler(topup_ymoney_start, pattern="^topup_ymoney$")],
        states={
            AWAITING_YMONEY_AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, topup_ymoney_amount)],
            AWAITING_YMONEY_CODE: [MessageHandler(filters.TEXT & ~filters.COMMAND, ymoney_verify_code)],
        },
        fallbacks=[CommandHandler("cancel", cancel)]
    )
    
    # ConversationHandler для пополнения по чеку
    conv_topup_photo = ConversationHandler(
        entry_points=[CallbackQueryHandler(topup_photo_start, pattern="^topup_photo_start$")],
        states={
            AWAITING_TOPUP_AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, topup_photo_amount)],
            AWAITING_TOPUP_PHOTO: [MessageHandler(filters.PHOTO, topup_photo_save)],
        },
        fallbacks=[CommandHandler("cancel", cancel)]
    )
    
    # ConversationHandler для выдачи бонуса
    conv_give_bonus = ConversationHandler(
        entry_points=[CallbackQueryHandler(admin_give_bonus_start, pattern="^admin_give_bonus$")],
        states={
            ADMIN_AWAITING_USER_ID: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_get_user_id)],
            ADMIN_AWAITING_BONUS_AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_give_bonus_amount)],
        },
        fallbacks=[CommandHandler("cancel", cancel)]
    )
    
    # ConversationHandler для рассылки
    conv_broadcast = ConversationHandler(
        entry_points=[CallbackQueryHandler(admin_broadcast_start, pattern="^admin_broadcast$")],
        states={
            ADMIN_AWAITING_BROADCAST_TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_send_broadcast)],
        },
        fallbacks=[CommandHandler("cancel", cancel)]
    )
    
    # ConversationHandler для отзывов
    conv_review = ConversationHandler(
        entry_points=[CallbackQueryHandler(handle_rating, pattern="^rate_")],
        states={
            AWAITING_REVIEW_COMMENT: [MessageHandler(filters.TEXT & ~filters.COMMAND, save_review)],
        },
        fallbacks=[CommandHandler("skip", save_review), CommandHandler("cancel", cancel)]
    )
    
    # ConversationHandler для редактирования профиля
    conv_edit_profile = ConversationHandler(
        entry_points=[CallbackQueryHandler(profile_edit_start, pattern="^profile_edit$"),
                      CallbackQueryHandler(profile_edit_field, pattern="^profile_edit_")],
        states={
            AWAITING_PROFILE_PHONE: [MessageHandler(filters.TEXT & ~filters.COMMAND, profile_save_phone)],
            AWAITING_PROFILE_EMAIL: [MessageHandler(filters.TEXT & ~filters.COMMAND, profile_save_email)],
            AWAITING_PROFILE_ADDRESS: [MessageHandler(filters.TEXT & ~filters.COMMAND, profile_save_address)],
        },
        fallbacks=[CommandHandler("cancel", cancel)]
    )
    
    # Регистрация обработчиков
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", admin_panel))
    app.add_handler(CommandHandler("cancel", cancel))
    
    app.add_handler(conv_ymoney)
    app.add_handler(conv_topup_photo)
    app.add_handler(conv_give_bonus)
    app.add_handler(conv_broadcast)
    app.add_handler(conv_review)
    app.add_handler(conv_edit_profile)
    
    # Клиентские кнопки
    app.add_handler(CallbackQueryHandler(main_menu, pattern="^main_menu$"))
    app.add_handler(CallbackQueryHandler(show_profile, pattern="^menu_profile$"))
    app.add_handler(CallbackQueryHandler(show_notifications, pattern="^menu_notifications$"))
    app.add_handler(CallbackQueryHandler(show_balance, pattern="^menu_balance$"))
    app.add_handler(CallbackQueryHandler(show_referral, pattern="^menu_referral$"))
    app.add_handler(CallbackQueryHandler(show_history, pattern="^menu_history$"))
    app.add_handler(CallbackQueryHandler(show_catalog, pattern="^menu_catalog$"))
    app.add_handler(CallbackQueryHandler(topup_menu, pattern="^menu_topup$"))
    app.add_handler(CallbackQueryHandler(handle_order, pattern="^order_rent$|^order_buy$"))
    app.add_handler(CallbackQueryHandler(show_subscriptions, pattern="^show_subscriptions$"))
    app.add_handler(CallbackQueryHandler(buy_subscription, pattern="^buy_sub_"))
    app.add_handler(CallbackQueryHandler(back_to_catalog, pattern="^back_to_catalog$"))
    app.add_handler(CallbackQueryHandler(ymoney_paid, pattern="^ymoney_paid$"))
    
    # Доставка
    app.add_handler(CallbackQueryHandler(order_delivery_start, pattern="^order_delivery_start$"))
    app.add_handler(CallbackQueryHandler(address_current, pattern="^address_current$"))
    app.add_handler(CallbackQueryHandler(address_manual, pattern="^address_manual$"))
    app.add_handler(CallbackQueryHandler(confirm_delivery, pattern="^confirm_delivery$"))
    app.add_handler(MessageHandler(filters.LOCATION & ~filters.User(user_id=ADMIN_ID), handle_client_location))
    
    # Админские кнопки
    app.add_handler(CallbackQueryHandler(admin_panel, pattern="^admin_panel$"))
    app.add_handler(CallbackQueryHandler(admin_crm, pattern="^admin_crm$"))
    app.add_handler(CallbackQueryHandler(crm_all_clients, pattern="^crm_all_clients$"))
    app.add_handler(CallbackQueryHandler(crm_top_clients, pattern="^crm_top_clients$"))
    app.add_handler(CallbackQueryHandler(crm_inactive, pattern="^crm_inactive$"))
    app.add_handler(CallbackQueryHandler(crm_reviews, pattern="^crm_reviews$"))
    app.add_handler(CallbackQueryHandler(crm_sales_report, pattern="^crm_sales_report$"))
    app.add_handler(CallbackQueryHandler(admin_stats, pattern="^admin_stats$"))
    app.add_handler(CallbackQueryHandler(admin_prices, pattern="^admin_prices$"))
    app.add_handler(CallbackQueryHandler(admin_photos, pattern="^admin_photos$"))
    app.add_handler(CallbackQueryHandler(admin_delivery_settings, pattern="^admin_delivery$"))
    app.add_handler(CallbackQueryHandler(admin_active_deliveries, pattern="^admin_active_deliveries$"))
    app.add_handler(CallbackQueryHandler(admin_select_delivery, pattern="^select_delivery_"))
    app.add_handler(CallbackQueryHandler(refresh_delivery, pattern="^refresh_delivery_"))
    app.add_handler(CallbackQueryHandler(start_live_location, pattern="^start_live_"))
    app.add_handler(CallbackQueryHandler(stop_location_stream, pattern="^stop_stream_"))
    app.add_handler(CallbackQueryHandler(admin_complete_delivery, pattern="^complete_delivery_"))
    app.add_handler(CallbackQueryHandler(request_review, pattern="^request_review_"))
    app.add_handler(CallbackQueryHandler(admin_back, pattern="^admin_back$"))
    app.add_handler(CallbackQueryHandler(admin_handle_topup_action, pattern="^(confirm_topup_|reject_topup_)"))
    
    # Геолокация от админа
    app.add_handler(MessageHandler(filters.LOCATION & filters.User(user_id=ADMIN_ID), handle_live_location))
    
    print("=" * 60)
    print("✅ БОТ ЗАПУЩЕН!")
    print(f"📱 Имя: @{BOT_USERNAME}")
    print(f"👨‍💼 ID админа: {ADMIN_ID}")
    print(f"💳 Кошелек ЮMoney: {YMONEY_WALLET}")
    print("=" * 60)
    print("\n🌟 ФУНКЦИИ:")
    print("  • Пополнение через ЮMoney (0% комиссии)")
    print("  • Пополнение по чеку (скриншот)")
    print("  • Программа лояльности (скидки до 10%)")
    print("  • Реферальная программа")
    print("  • Отзывы и оценки")
    print("  • Уведомления")
    print("  • CRM для админа")
    print("  • Доставка с геолокацией")
    print("=" * 60)
    
    app.run_polling()

if __name__ == "__main__":
    main()