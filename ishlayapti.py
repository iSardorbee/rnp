import asyncio
import aiohttp
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
import pytz
import json
import logging
import os
from dotenv import load_dotenv
from typing import Dict, List, Optional
import math

# .env faylini yuklash
load_dotenv()

# Konfiguratsiya
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
BILLZ_API_URL = os.getenv("BILLZ_API_URL", "https://api-admin.billz.ai")
BILLZ_SECRET_TOKEN = os.getenv("BILLZ_SECRET_TOKEN")
TIMEZONE = pytz.timezone(os.getenv("TIMEZONE", "Asia/Tashkent"))

if not TELEGRAM_BOT_TOKEN or not BILLZ_SECRET_TOKEN:
    raise ValueError("TELEGRAM_BOT_TOKEN va BILLZ_SECRET_TOKEN .env faylida bo'lishi kerak!")

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

bot = Bot(token=TELEGRAM_BOT_TOKEN)
dp = Dispatcher()

def load_authorized_users():
    """Ruxsat berilgan foydalanuvchilarni fayldan yuklash"""
    try:
        if os.path.exists("authorized_users.txt"):
            with open("authorized_users.txt", "r") as f:
                users = [int(line.strip()) for line in f if line.strip().isdigit()]
                print(f"DEBUG: {len(users)} ta ruxsat berilgan foydalanuvchi yuklandi")
                return users
    except Exception as e:
        print(f"DEBUG: Users faylini yuklashda xato: {e}")
    
    return [
        5987654321,  # Admin ID ni o'zgartiring
    ]

def get_admin_id():
    """Admin ID ni .env fayldan olish"""
    admin_id = os.getenv("ADMIN_CHAT_ID")
    if admin_id and admin_id.isdigit():
        return int(admin_id)
    return None

def get_authorized_users():
    """Barcha ruxsat berilgan foydalanuvchilarni olish"""
    users = set()
    
    admin_id = get_admin_id()
    if admin_id:
        users.add(admin_id)
    
    file_users = load_authorized_users()
    users.update(file_users)
    
    return list(users)

def is_user_authorized(user_id):
    """Foydalanuvchi ruxsat berilganmi tekshirish"""
    authorized_users = get_authorized_users()
    return user_id in authorized_users

processed_start_commands = set()
sellers_database = {}
PLANS_FILE = "sellers_plans.json"

def load_plans_from_file():
    """JSON fayldan planlarni yuklash"""
    try:
        if os.path.exists(PLANS_FILE):
            with open(PLANS_FILE, 'r', encoding='utf-8') as f:
                plans_data = json.load(f)
                
            seller_settings = plans_data.get("seller_settings", {})
            default_settings = plans_data.get("default_settings", {})
            bonus_settings = plans_data.get("bonus_settings", {})
            
            print(f"DEBUG: {len(seller_settings)} ta sotuvchi sozlamalari yuklandi")
            return seller_settings, default_settings, bonus_settings
        else:
            print("DEBUG: Plans fayli topilmadi, standart qiymatlar ishlatiladi")
            return {}, {
                "default_plan": 8000000,
                "default_customer_price": 60000,
                "default_plan_bonus": 500000
            }, {"plan_completion_bonus": True, "over_plan_bonus_rate": 0.1}
    except Exception as e:
        print(f"DEBUG: Plans faylini yuklashda xato: {e}")
        return {}, {}, {}

def get_seller_settings(seller_id):
    """Sotuvchi uchun barcha sozlamalarni olish"""
    seller_settings, default_settings, bonus_settings = load_plans_from_file()
    
    if seller_id in seller_settings:
        seller_data = seller_settings[seller_id]
        return {
            "monthly_plan": seller_data.get("monthly_plan", default_settings.get("default_plan", 10000000)),
            "customer_price": seller_data.get("customer_price", default_settings.get("default_customer_price", 60000)),
            "commission_rate": seller_data.get("commission_rate", default_settings.get("default_commission_rate", 8.0)),
            "plan_bonus": seller_data.get("plan_bonus", default_settings.get("default_plan_bonus", 1000000))
        }
    else:
        return {
            "monthly_plan": default_settings.get("default_plan", 10000000),
            "customer_price": default_settings.get("default_customer_price", 60000),
            "commission_rate": default_settings.get("default_commission_rate", 8.0),
            "plan_bonus": default_settings.get("default_plan_bonus", 1000000)
        }

def calculate_seller_commission_with_bonus(sales_count, sales_amount, seller_id):
    """Sotuvchi komissiyasini va bonusini hisoblash"""
    seller_settings = get_seller_settings(seller_id)
    customer_price = seller_settings["customer_price"]
    commission_rate = seller_settings["commission_rate"]
    monthly_plan = seller_settings["monthly_plan"]
    plan_bonus = seller_settings["plan_bonus"]
    
    # Mijoz xarajati
    customer_cost = sales_count * customer_price
    
    # Sof foyda
    net_profit = sales_amount - customer_cost
    
    # Individual komissiya
    commission_amount = max(0, net_profit * (commission_rate / 100))
    
    # Plan bajarilishini hisoblash
    plan_completion = (sales_amount / monthly_plan * 100) if monthly_plan > 0 else 0
    
    # Bonus hisoblash
    bonus_amount = 0
    if plan_completion >= 100:
        bonus_amount = 1000000  # Har doim 1mln
    
    # Jami maosh
    total_salary = commission_amount + bonus_amount
    
    return {
        "sales_count": sales_count,
        "sales_amount": sales_amount,
        "customer_price": customer_price,
        "customer_cost": customer_cost,
        "net_profit": net_profit,
        "commission_rate": commission_rate,
        "commission_amount": commission_amount,
        "monthly_plan": monthly_plan,
        "plan_completion": plan_completion,
        "plan_bonus": plan_bonus,
        "bonus_amount": bonus_amount,
        "total_salary": total_salary,
        "plan_difference": sales_amount - monthly_plan
    }

def generate_progress_bar(completion_percent, length=10):
    """Progress bar yaratish"""
    filled = int(completion_percent / 100 * length)
    empty = length - filled
    
    if completion_percent >= 100:
        bar = "█" * filled + "░" * empty
        color = "🟢"
    elif completion_percent >= 80:
        bar = "█" * filled + "░" * empty
        color = "🟡"
    elif completion_percent >= 50:
        bar = "█" * filled + "░" * empty
        color = "🟠"
    else:
        bar = "█" * filled + "░" * empty
        color = "🔴"
    
    return f"{color} {bar} {completion_percent:.0f}%"

def save_seller(seller_id, name, shop_id, shop_name):
    """Sotuvchi ma'lumotlarini saqlash"""
    if seller_id not in sellers_database:
        sellers_database[seller_id] = {
            "name": name,
            "shop_id": shop_id,
            "shop_name": shop_name,
            "customer_price": 60000,
            "created_date": datetime.now().strftime("%Y-%m-%d")
        }

def split_message(text, max_length=4000):
    """Uzun xabarlarni bo'lib yuborish uchun"""
    if len(text) <= max_length:
        return [text]
    
    messages = []
    lines = text.split('\n')
    current_message = ""
    
    for line in lines:
        if len(current_message + line + '\n') <= max_length:
            current_message += line + '\n'
        else:
            if current_message:
                messages.append(current_message.strip())
            current_message = line + '\n'
    
    if current_message:
        messages.append(current_message.strip())
    
    return messages

class BillzAPI:
    def __init__(self):
        self.access_token = None
        self.token_expires = None
        
    async def authenticate(self):
        """BILLZ API ga autentifikatsiya"""
        async with aiohttp.ClientSession() as session:
            try:
                url = f"{BILLZ_API_URL}/v1/auth/login"
                payload = {"secret_token": BILLZ_SECRET_TOKEN}
                headers = {
                    "accept": "application/json",
                    "Content-Type": "application/json"
                }
                
                async with session.post(url, json=payload, headers=headers) as response:
                    if response.status == 200:
                        data = await response.json()
                        self.access_token = data['data']['access_token']
                        self.token_expires = datetime.now() + timedelta(days=14)
                        logger.info("BILLZ API ga muvaffaqiyatli ulandik")
                        return True
                    else:
                        response_text = await response.text()
                        logger.error(f"Autentifikatsiya xatosi: {response.status} - {response_text}")
                        return False
            except Exception as e:
                logger.error(f"Autentifikatsiya xatosi: {e}")
                return False
    
    async def ensure_authenticated(self):
        """Token muddatini tekshirish"""
        if not self.access_token or (self.token_expires and datetime.now() >= self.token_expires):
            return await self.authenticate()
        return True
    
    async def get_shop_list(self):
        """Do'konlar ro'yxatini olish"""
        if not await self.ensure_authenticated():
            return []
        
        async with aiohttp.ClientSession() as session:
            try:
                url = f"{BILLZ_API_URL}/v1/shop"
                params = {"limit": 100, "only_allowed": "true"}
                headers = {
                    "Authorization": f"Bearer {self.access_token}",
                    "accept": "application/json"
                }
                
                async with session.get(url, params=params, headers=headers) as response:
                    if response.status == 200:
                        data = await response.json()
                        shops = data.get("shops", [])
                        logger.info(f"{len(shops)} ta do'kon topildi")
                        return shops
                    else:
                        logger.error(f"Do'konlar ro'yxatini olishda xato: {response.status}")
                        return []
            except Exception as e:
                logger.error(f"Do'konlar ro'yxatini olishda xato: {e}")
                return []
    
    async def get_daily_sales(self, date=None, shop_id=None):
        """Kunlik savdo ma'lumotlari"""
        if not await self.ensure_authenticated():
            return None
        
        if not date:
            date = datetime.now(TIMEZONE).strftime("%Y-%m-%d")
        
        async with aiohttp.ClientSession() as session:
            try:
                if not shop_id:
                    shops = await self.get_shop_list()
                    if not shops:
                        return None
                    shop_ids_str = ','.join([shop['id'] for shop in shops])
                else:
                    shop_ids_str = shop_id
                
                url = f"{BILLZ_API_URL}/v1/transaction-report-table"
                params = {
                    "start_date": date,
                    "end_date": date,
                    "shop_ids": shop_ids_str,
                    "currency": "UZS",
                    "page": 1,
                    "limit": 10000
                }
                headers = {
                    "Authorization": f"Bearer {self.access_token}",
                    "accept": "application/json"
                }
                
                async with session.get(url, params=params, headers=headers) as response:
                    if response.status == 200:
                        data = await response.json()
                        transactions = data.get("rows", [])
                        
                        # Filiallar bo'yicha guruhlash
                        shops_data = {}
                        sellers_data = {}
                        total_sales = 0
                        total_transactions = 0
                        total_customers = 0
                        
                        for transaction in transactions:
                            seller_ids = transaction.get("seller_ids", [])
                            seller_names = transaction.get("seller_names", [])
                            shop_name = transaction.get("shop_name", "")
                            shop_id_trans = transaction.get("shop_id", "")
                            customer_id = transaction.get("customer_id", "")
                            
                            total_price = float(transaction.get("total_price", 0)) if transaction.get("total_price") else 0
                            gross_sales = float(transaction.get("gross_sales", 0)) if transaction.get("gross_sales") else 0
                            order_type = str(transaction.get("order_type", "")).lower()
                            returned_measurement = float(transaction.get("returned_measurement_value", 0)) if transaction.get("returned_measurement_value") else 0
                            
                            amount = total_price if total_price != 0 else gross_sales
                            
                            # Qaytarilgan tovarlarni hisoblamaydi
                            is_return = (
                                "возврат" in order_type or
                                "return" in order_type or
                                returned_measurement > 0 or
                                amount < 0
                            )
                            
                            if not is_return:
                                # Umumiy statistika
                                total_sales += amount
                                total_transactions += 1
                                if customer_id:
                                    total_customers += 1
                                
                                # Filial statistikasi
                                if shop_name not in shops_data:
                                    shops_data[shop_name] = {
                                        "shop_id": shop_id_trans,
                                        "sales_amount": 0,
                                        "transactions_count": 0,
                                        "customers_count": set(),
                                        "sellers": {}
                                    }
                                
                                shops_data[shop_name]["sales_amount"] += amount
                                shops_data[shop_name]["transactions_count"] += 1
                                if customer_id:
                                    shops_data[shop_name]["customers_count"].add(customer_id)
                                
                                # Sotuvchilar statistikasi
                                for i, seller_id in enumerate(seller_ids):
                                    seller_name = seller_names[i] if i < len(seller_names) else "Noma'lum"
                                    
                                    if seller_id not in sellers_data:
                                        sellers_data[seller_id] = {
                                            "name": seller_name,
                                            "shop_name": shop_name,
                                            "sales_amount": 0,
                                            "transactions_count": 0,
                                            "customers": set()
                                        }
                                    
                                    sellers_data[seller_id]["sales_amount"] += amount
                                    sellers_data[seller_id]["transactions_count"] += 1
                                    if customer_id:
                                        sellers_data[seller_id]["customers"].add(customer_id)
                        
                        # Set larni songa aylantirish
                        for shop in shops_data.values():
                            shop["customers_count"] = len(shop["customers_count"])
                        
                        for seller in sellers_data.values():
                            seller["customers_count"] = len(seller["customers"])
                            del seller["customers"]
                        
                        return {
                            "date": date,
                            "total_sales": total_sales,
                            "total_transactions": total_transactions,
                            "total_customers": total_customers,
                            "shops": list(shops_data.values()),
                            "sellers": list(sellers_data.values())
                        }
                        
                    else:
                        return None
                        
            except Exception as e:
                logger.error(f"Kunlik ma'lumotlarda xato: {e}")
                return None
    
    async def get_monthly_sellers_stats(self, year=None, month=None, shop_id=None):
        """Oylik sotuvchilar statistikasi"""
        if not await self.ensure_authenticated():
            return None
        
        if not year:
            year = datetime.now(TIMEZONE).year
        if not month:
            month = datetime.now(TIMEZONE).month
        
        # Oy boshi va oxiri
        start_date = datetime(year, month, 1).strftime("%Y-%m-%d")
        
        # Keyingi oy boshi
        if month == 12:
            next_month = datetime(year + 1, 1, 1)
        else:
            next_month = datetime(year, month + 1, 1)
        
        end_date = (next_month - timedelta(days=1)).strftime("%Y-%m-%d")
        year_month = f"{year}-{month:02d}"
        
        async with aiohttp.ClientSession() as session:
            try:
                if not shop_id:
                    shops = await self.get_shop_list()
                    if not shops:
                        return None
                    shop_ids_str = ','.join([shop['id'] for shop in shops])
                else:
                    shop_ids_str = shop_id
                
                url = f"{BILLZ_API_URL}/v1/transaction-report-table"
                params = {
                    "start_date": start_date,
                    "end_date": end_date,
                    "shop_ids": shop_ids_str,
                    "currency": "UZS",
                    "page": 1,
                    "limit": 10000
                }
                headers = {
                    "Authorization": f"Bearer {self.access_token}",
                    "accept": "application/json"
                }
                
                async with session.get(url, params=params, headers=headers) as response:
                    if response.status == 200:
                        data = await response.json()
                        transactions = data.get("rows", [])
                        
                        if not transactions:
                            return None
                        
                        # Sotuvchilar oylik statistikasini yig'ish
                        sellers_monthly = {}
                        
                        for transaction in transactions:
                            seller_ids = transaction.get("seller_ids", [])
                            seller_names = transaction.get("seller_names", [])
                            shop_name = transaction.get("shop_name", "")
                            shop_id_trans = transaction.get("shop_id", "")
                            
                            total_price = float(transaction.get("total_price", 0)) if transaction.get("total_price") else 0
                            gross_sales = float(transaction.get("gross_sales", 0)) if transaction.get("gross_sales") else 0
                            order_type = str(transaction.get("order_type", "")).lower()
                            returned_measurement = float(transaction.get("returned_measurement_value", 0)) if transaction.get("returned_measurement_value") else 0
                            
                            amount = total_price if total_price != 0 else gross_sales
                            
                            # Faqat savdolarni hisoblash
                            is_return = (
                                "возврат" in order_type or
                                "return" in order_type or
                                returned_measurement > 0 or
                                amount < 0
                            )
                            
                            if not is_return:
                                for i, seller_id in enumerate(seller_ids):
                                    seller_name = seller_names[i] if i < len(seller_names) else "Noma'lum"
                                    
                                    # Sotuvchi ma'lumotlarini saqlash
                                    save_seller(seller_id, seller_name, shop_id_trans, shop_name)
                                    
                                    if seller_id not in sellers_monthly:
                                        sellers_monthly[seller_id] = {
                                            "id": seller_id,
                                            "name": seller_name,
                                            "shop_name": shop_name,
                                            "sales_count": 0,
                                            "sales_amount": 0
                                        }
                                    
                                    sellers_monthly[seller_id]["sales_count"] += 1
                                    sellers_monthly[seller_id]["sales_amount"] += amount
                        
                        # Listga aylantirish va saralash
                        sellers_list = list(sellers_monthly.values())
                        sellers_list.sort(key=lambda x: x.get("sales_amount", 0), reverse=True)
                        
                        return {
                            "year_month": year_month,
                            "start_date": start_date,
                            "end_date": end_date,
                            "sellers": sellers_list,
                            "total_sellers": len(sellers_list)
                        }
                        
                    else:
                        return None
                        
            except Exception as e:
                logger.error(f"Oylik statistika xatosi: {e}")
                return None
    
    async def get_high_discount_transactions(self, date=None, min_discount=10):
        """10%+ chegirma berilgan tranzaksiyalar"""
        if not await self.ensure_authenticated():
            return None
        
        if not date:
            date = datetime.now(TIMEZONE).strftime("%Y-%m-%d")
        
        async with aiohttp.ClientSession() as session:
            try:
                shops = await self.get_shop_list()
                if not shops:
                    return None
                shop_ids_str = ','.join([shop['id'] for shop in shops])
                
                url = f"{BILLZ_API_URL}/v1/transaction-report-table"
                params = {
                    "start_date": date,
                    "end_date": date,
                    "shop_ids": shop_ids_str,
                    "currency": "UZS",
                    "page": 1,
                    "limit": 10000
                }
                headers = {
                    "Authorization": f"Bearer {self.access_token}",
                    "accept": "application/json"
                }
                
                async with session.get(url, params=params, headers=headers) as response:
                    if response.status == 200:
                        data = await response.json()
                        transactions = data.get("rows", [])
                        
                        high_discount_transactions = []
                        
                        for transaction in transactions:
                            discount_percent = float(transaction.get("discount_percent", 0))
                            
                            if discount_percent >= min_discount:
                                seller_names = transaction.get("seller_names", [])
                                seller_name = seller_names[0] if seller_names else "Noma'lum"
                                
                                high_discount_transactions.append({
                                    "id": transaction.get("id", ""),
                                    "discount_percent": discount_percent,
                                    "seller_name": seller_name,
                                    "shop_name": transaction.get("shop_name", ""),
                                    "created_at": transaction.get("created_at", ""),
                                    "customer_id": transaction.get("customer_id", ""),
                                    "total_price": float(transaction.get("total_price", 0)),
                                    "products": transaction.get("product_names", [])
                                })
                        
                        high_discount_transactions.sort(key=lambda x: x["discount_percent"], reverse=True)
                        
                        return {
                            "date": date,
                            "transactions": high_discount_transactions,
                            "total_count": len(high_discount_transactions)
                        }
                        
                    else:
                        return None
                        
            except Exception as e:
                logger.error(f"Chegirma ma'lumotlarida xato: {e}")
                return None
    
    async def get_customer_birthdays(self, date=None):
        """Tug'ilgan kuni bo'layotgan mijozlar"""
        if not await self.ensure_authenticated():
            return None
        
        if not date:
            date = datetime.now(TIMEZONE).strftime("%Y-%m-%d")
        
        # Ertaga
        tomorrow = (datetime.now(TIMEZONE) + timedelta(days=1)).strftime("%Y-%m-%d")
        
        async with aiohttp.ClientSession() as session:
            try:
                url = f"{BILLZ_API_URL}/v1/customer-purchases-table"
                params = {
                    "start_date": date,
                    "end_date": tomorrow,
                    "currency": "UZS",
                    "page": 1,
                    "limit": 1000
                }
                headers = {
                    "Authorization": f"Bearer {self.access_token}",
                    "accept": "application/json"
                }
                
                async with session.get(url, params=params, headers=headers) as response:
                    if response.status == 200:
                        data = await response.json()
                        customers = data.get("rows", [])
                        
                        birthday_customers = []
                        today = datetime.now(TIMEZONE).strftime("%m-%d")
                        tomorrow_md = (datetime.now(TIMEZONE) + timedelta(days=1)).strftime("%m-%d")
                        
                        for customer in customers:
                            birth_date = customer.get("birth_date", "")
                            if birth_date:
                                try:
                                    birth_md = datetime.strptime(birth_date, "%Y-%m-%d").strftime("%m-%d")
                                    if birth_md == today or birth_md == tomorrow_md:
                                        birthday_type = "Bugun" if birth_md == today else "Ertaga"
                                        birthday_customers.append({
                                            "name": customer.get("name", "Noma'lum"),
                                            "phone": customer.get("phone", ""),
                                            "birth_date": birth_date,
                                            "birthday_type": birthday_type,
                                            "last_purchase": customer.get("last_purchase_date", ""),
                                            "total_purchases": customer.get("total_purchases", 0)
                                        })
                                except:
                                    continue
                        
                        return {
                            "date": date,
                            "customers": birthday_customers,
                            "total_count": len(birthday_customers)
                        }
                        
                    else:
                        return None
                        
            except Exception as e:
                logger.error(f"Tug'ilgan kun ma'lumotlarida xato: {e}")
                return None

# API instance
billz_api = BillzAPI()

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    """Start komandasi"""
    user_id = message.from_user.id
    user_name = message.from_user.first_name or "Foydalanuvchi"
    
    # Bot offline bo'lganda yuborilgan start komandalarini faqat bir marta qayta ishlash
    command_key = f"{user_id}_{message.message_id}"
    if command_key in processed_start_commands:
        return
    processed_start_commands.add(command_key)
    
    # Ruxsat tekshirish
    if not is_user_authorized(user_id):
        await message.answer(
            "❌ Kechirasiz, sizda ushbu botdan foydalanish huquqi yo'q.\n\n"
            f"📋 Sizning ID: `{user_id}`\n"
            "📞 Admin bilan bog'laning.",
            parse_mode='Markdown'
        )
        return
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Kunlik savdo", callback_data="daily_sales")],
        [InlineKeyboardButton(text="💰 Oylik hisoblash", callback_data="monthly_commission")],
        [InlineKeyboardButton(text="🏆 Top sotuvchilar", callback_data="top_sellers")],
        [InlineKeyboardButton(text="🔻 10%+ skidka", callback_data="high_discounts")],
        [InlineKeyboardButton(text="🎂 Tug'ilgan kunlar", callback_data="birthdays")]
    ])
    
    await message.answer(
        f"👋 Assalomu alaykum, {user_name}!\n\n"
        "📊 BILLZ HISOBOT BOTI\n\n"
        "Tanlang:",
        reply_markup=keyboard
    )

@dp.callback_query(lambda c: c.data == "daily_sales")
async def show_daily_sales(callback: types.CallbackQuery):
    """Kunlik savdo hisoboti"""
    await callback.answer()
    
    if not is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("📊 Kunlik savdo ma'lumotlari yuklanmoqda...")
    
    try:
        daily_data = await billz_api.get_daily_sales()
        
        if daily_data:
            today_date = datetime.now(TIMEZONE).strftime("%d.%m.%Y")
            
            message = (
                f"📊 KUNLIK SAVDO HISOBOTI\n"
                f"📅 Sana: {today_date}\n"
                f"➖➖➖➖➖➖➖➖➖➖➖\n\n"
                f"💰 UMUMIY NATIJALAR:\n"
                f"💵 Jami savdo: {daily_data['total_sales']:,.0f} so'm\n"
                f"🛒 Tranzaksiyalar: {daily_data['total_transactions']:,} ta\n"
                f"👥 Mijozlar: {daily_data['total_customers']:,} ta\n"
                f"📊 O'rtacha chek: {daily_data['total_sales']/max(daily_data['total_transactions'],1):,.0f} so'm\n\n"
            )
            
            if daily_data['shops']:
                message += "🏪 FILIALLAR BO'YICHA:\n"
                for i, shop in enumerate(daily_data['shops'][:10], 1):
                    avg_check = shop['sales_amount'] / max(shop['transactions_count'], 1)
                    message += (
                        f"{i}. {shop.get('shop_name', 'Noma\'lum filial')}\n"
                        f"   💰 {shop['sales_amount']:,.0f} so'm\n"
                        f"   🛒 {shop['transactions_count']} ta | 👥 {shop['customers_count']} mijoz\n"
                        f"   📊 O'rtacha: {avg_check:,.0f} so'm\n\n"
                    )
            
            # TOP sotuvchilar
            if daily_data['sellers']:
                top_sellers = sorted(daily_data['sellers'], key=lambda x: x['sales_amount'], reverse=True)[:5]
                message += "\n🏆 TOP 5 SOTUVCHI:\n"
                for i, seller in enumerate(top_sellers, 1):
                    avg_check = seller['sales_amount'] / max(seller['transactions_count'], 1)
                    message += (
                        f"{i}. {seller['name']}\n"
                        f"   💰 {seller['sales_amount']:,.0f} so'm\n"
                        f"   🛒 {seller['transactions_count']} ta\n"
                        f"   📊 O'rtacha: {avg_check:,.0f} so'm\n"
                    )
            
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="📈 Hozirgi hafta", callback_data="weekly_sales")],
                [InlineKeyboardButton(text="📊 Oylik", callback_data="monthly_sales")],
                [InlineKeyboardButton(text="🔄 Yangilash", callback_data="daily_sales")],
                [InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="back_to_menu")]
            ])
            
            await loading_message.delete()
            
            # Xabarni bo'lib yuborish
            messages = split_message(message)
            for i, msg in enumerate(messages):
                if i == len(messages) - 1:  # Oxirgi xabarga tugmalar qo'shish
                    await callback.message.answer(msg, reply_markup=keyboard)
                else:
                    await callback.message.answer(msg)
        else:
            await loading_message.delete()
            await callback.message.answer("❌ Kunlik ma'lumotlar topilmadi")
            
    except Exception as e:
        await loading_message.delete()
        await callback.message.answer(f"❌ Xatolik: {str(e)}")

@dp.callback_query(lambda c: c.data == "weekly_sales")
async def show_weekly_sales(callback: types.CallbackQuery):
    """Haftalik savdo hisoboti"""
    await callback.answer()
    
    if not is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("📈 Haftalik ma'lumotlar yuklanmoqda...")
    
    try:
        # Oxirgi 7 kunlik ma'lumotlar
        today = datetime.now(TIMEZONE)
        weekly_data = {
            "total_sales": 0,
            "total_transactions": 0,
            "total_customers": 0,
            "days": []
        }
        
        for i in range(7):
            date = (today - timedelta(days=i)).strftime("%Y-%m-%d")
            daily_data = await billz_api.get_daily_sales(date)
            
            if daily_data:
                weekly_data["total_sales"] += daily_data["total_sales"]
                weekly_data["total_transactions"] += daily_data["total_transactions"]
                weekly_data["total_customers"] += daily_data["total_customers"]
                
                weekly_data["days"].append({
                    "date": date,
                    "date_formatted": (today - timedelta(days=i)).strftime("%d.%m"),
                    "sales": daily_data["total_sales"],
                    "transactions": daily_data["total_transactions"]
                })
        
        weekly_data["days"].reverse()  # Kronologik tartib
        
        message = (
            f"📈 HAFTALIK SAVDO HISOBOTI\n"
            f"📅 Oxirgi 7 kun\n"
            f"➖➖➖➖➖➖➖➖➖➖➖\n\n"
            f"💰 JAMI NATIJALAR:\n"
            f"💵 Jami savdo: {weekly_data['total_sales']:,.0f} so'm\n"
            f"🛒 Tranzaksiyalar: {weekly_data['total_transactions']:,} ta\n"
            f"👥 Mijozlar: {weekly_data['total_customers']:,} ta\n"
            f"📊 O'rtacha kunlik: {weekly_data['total_sales']/7:,.0f} so'm\n\n"
            f"📅 KUNLIK TAQSIMOT:\n"
        )
        
        for day in weekly_data["days"]:
            message += (
                f"{day['date_formatted']}: {day['sales']:,.0f} so'm "
                f"({day['transactions']} ta)\n"
            )
        
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📊 Bugungi kun", callback_data="daily_sales")],
            [InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="back_to_menu")]
        ])
        
        await loading_message.delete()
        await callback.message.answer(message, reply_markup=keyboard)
        
    except Exception as e:
        await loading_message.delete()
        await callback.message.answer(f"❌ Xatolik: {str(e)}")

@dp.callback_query(lambda c: c.data == "monthly_sales")
async def show_monthly_sales(callback: types.CallbackQuery):
    """Oylik savdo hisoboti"""
    await callback.answer()
    
    if not is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("📊 Oylik ma'lumotlar yuklanmoqda...")
    
    try:
        monthly_data = await billz_api.get_monthly_sellers_stats()
        
        if monthly_data and monthly_data.get("sellers"):
            sellers = monthly_data["sellers"]
            
            total_sales = sum(s.get('sales_amount', 0) for s in sellers)
            total_transactions = sum(s.get('sales_count', 0) for s in sellers)
            
            message = (
                f"📊 OYLIK SAVDO HISOBOTI\n"
                f"📅 Oy: {monthly_data['year_month']}\n"
                f"➖➖➖➖➖➖➖➖➖➖➖\n\n"
                f"💰 UMUMIY NATIJALAR:\n"
                f"👥 Sotuvchilar: {len(sellers)} ta\n"
                f"💵 Jami savdo: {total_sales:,.0f} so'm\n"
                f"🛒 Tranzaksiyalar: {total_transactions:,} ta\n"
                f"📊 O'rtacha sotuvchi: {total_sales/len(sellers):,.0f} so'm\n\n"
                f"🏆 TOP 10 SOTUVCHI:\n"
            )
            
            for i, seller in enumerate(sellers[:10], 1):
                avg_transaction = seller['sales_amount'] / max(seller['sales_count'], 1)
                message += (
                    f"{i}. {seller['name']}\n"
                    f"   💰 {seller['sales_amount']:,.0f} so'm\n"
                    f"   🛒 {seller['sales_count']} ta\n"
                    f"   📊 O'rtacha: {avg_transaction:,.0f} so'm\n"
                )
            
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="📊 Bugungi kun", callback_data="daily_sales")],
                [InlineKeyboardButton(text="💰 Komissiya", callback_data="monthly_commission")],
                [InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="back_to_menu")]
            ])
            
            await loading_message.delete()
            
            messages = split_message(message)
            for i, msg in enumerate(messages):
                if i == len(messages) - 1:
                    await callback.message.answer(msg, reply_markup=keyboard)
                else:
                    await callback.message.answer(msg)
        else:
            await loading_message.delete()
            await callback.message.answer("❌ Oylik ma'lumotlar topilmadi")
            
    except Exception as e:
        await loading_message.delete()
        await callback.message.answer(f"❌ Xatolik: {str(e)}")

@dp.callback_query(lambda c: c.data == "monthly_commission")
async def show_monthly_commission(callback: types.CallbackQuery):
    """Oylik komissiya hisoboti"""
    await callback.answer()
    
    if not is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("💰 Oylik hisoboti yuklanmoqda...")
    
    try:
        monthly_data = await billz_api.get_monthly_sellers_stats()
        
        if monthly_data and monthly_data.get("sellers"):
            sellers = monthly_data["sellers"]
            
            # Umumiy statistika hisoblash
            total_commission = sum(calculate_seller_commission_with_bonus(
                s.get('sales_count', 0), s.get('sales_amount', 0), s.get('id', '')
            )['commission_amount'] for s in sellers)
            
            total_bonus = sum(calculate_seller_commission_with_bonus(
                s.get('sales_count', 0), s.get('sales_amount', 0), s.get('id', '')
            )['bonus_amount'] for s in sellers)
            
            total_salary = sum(calculate_seller_commission_with_bonus(
                s.get('sales_count', 0), s.get('sales_amount', 0), s.get('id', '')
            )['total_salary'] for s in sellers)
            
            plan_achievers = sum(1 for s in sellers if calculate_seller_commission_with_bonus(
                s.get('sales_count', 0), s.get('sales_amount', 0), s.get('id', '')
            )['plan_completion'] >= 100)
            
            sellers_per_page = 8
            
            message = (
                f"📅 Oy: {monthly_data['year_month']}\n"
                f"💰 OYLIK MAOSH HISOBOTI\n"
                f"➖➖➖➖➖➖➖➖➖➖➖\n"
                f"📊 UMUMIY NATIJALAR:\n"
                f"👥 Sotuvchilar: {len(sellers)} ta\n"
                f"🏆 Plan bajarganlar: {plan_achievers} ta ({plan_achievers/len(sellers)*100:.1f}%)\n"
                f"💰 Jami savdo: {sum(s.get('sales_amount', 0) for s in sellers):,.0f} so'm\n"
                f"🎯 Jami komissiya: {total_commission:,.0f} so'm\n"
                f"🎁 Jami bonus: {total_bonus:,.0f} so'm\n"
                f"💎 JAMI MAOSH FONDI: {total_salary:,.0f} so'm\n"
                f"📈 O'rtacha maosh: {total_salary/len(sellers):,.0f} so'm\n\n"
                f"🏆 TOP {min(sellers_per_page, len(sellers))} SOTUVCHI:\n"
                f"➖➖➖➖➖➖➖➖➖➖➖\n"
            )
            
            # TOP sotuvchilarni ko'rsatish
            for i, seller in enumerate(sellers[:sellers_per_page], 1):
                commission_info = calculate_seller_commission_with_bonus(
                    seller.get('sales_count', 0), 
                    seller.get('sales_amount', 0), 
                    seller.get('id', '')
                )
                
                completion = commission_info['plan_completion']
                if completion >= 100:
                    status_emoji = "🏆"
                elif completion >= 90:
                    status_emoji = "⭐"
                elif completion >= 70:
                    status_emoji = "💪"
                else:
                    status_emoji = "📈"
                
                progress_bar = generate_progress_bar(completion, 8)
                
                message += (
                    f"{i}. {status_emoji} {seller.get('name', 'Noma\'lum')}\n"
                    f"   💰 {seller.get('sales_amount', 0):,.0f} / {commission_info['monthly_plan']:,.0f}\n"
                    f"   📈 {progress_bar}\n"
                    f"   🎯 {commission_info['commission_amount']:,.0f}"
                )
                
                if commission_info['bonus_amount'] > 0:
                    message += f" + 🎁 {commission_info['bonus_amount']:,.0f} = 💎 {commission_info['total_salary']:,.0f}\n"
                else:
                    message += f" = 💼 {commission_info['total_salary']:,.0f}\n"
                
                message += "\n"
            
            # Tugmalar
            keyboard_buttons = []
            
            if len(sellers) > sellers_per_page:
                keyboard_buttons.append([
                    InlineKeyboardButton(text="📄 Batafsil ro'yxat", callback_data="detailed_list_1")
                ])
            
            keyboard_buttons.extend([
                [InlineKeyboardButton(text="📊 O'tgan oy", callback_data="previous_month_commission")],
                [InlineKeyboardButton(text="🔄 Yangilash", callback_data="monthly_commission")],
                [InlineKeyboardButton(text="🏠 Bosh menyu", callback_data="back_to_menu")]
            ])
            
            keyboard = InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)
            
            await loading_message.delete()
            
            messages = split_message(message)
            for i, msg in enumerate(messages):
                if i == len(messages) - 1:
                    await callback.message.answer(msg, reply_markup=keyboard)
                else:
                    await callback.message.answer(msg)
            
        else:
            await loading_message.delete()
            await callback.message.answer("❌ Oylik maosh ma'lumotlari topilmadi")
            
    except Exception as e:
        await loading_message.delete()
        await callback.message.answer(f"❌ Xatolik: {str(e)}")

@dp.callback_query(lambda c: c.data == "previous_month_commission")
async def show_previous_month_commission(callback: types.CallbackQuery):
    """O'tgan oy komissiyasi"""
    await callback.answer()
    
    if not is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("💰 O'tgan oy komissiyasi yuklanmoqda...")
    
    try:
        # O'tgan oy
        today = datetime.now(TIMEZONE)
        if today.month == 1:
            prev_year = today.year - 1
            prev_month = 12
        else:
            prev_year = today.year
            prev_month = today.month - 1
        
        monthly_data = await billz_api.get_monthly_sellers_stats(prev_year, prev_month)
        
        if monthly_data and monthly_data.get("sellers"):
            sellers = monthly_data["sellers"]
            
            total_salary = sum(calculate_seller_commission_with_bonus(
                s.get('sales_count', 0), s.get('sales_amount', 0), s.get('id', '')
            )['total_salary'] for s in sellers)
            
            message = (
                f"📅 O'tgan oy: {monthly_data['year_month']}\n"
                f"💰 OYLIK MAOSH HISOBOTI\n"
                f"➖➖➖➖➖➖➖➖➖➖➖\n"
                f"👥 Sotuvchilar: {len(sellers)} ta\n"
                f"💎 Jami maosh fondi: {total_salary:,.0f} so'm\n\n"
                f"🏆 TOP 10 SOTUVCHI:\n"
            )
            
            for i, seller in enumerate(sellers[:10], 1):
                commission_info = calculate_seller_commission_with_bonus(
                    seller.get('sales_count', 0), 
                    seller.get('sales_amount', 0), 
                    seller.get('id', '')
                )
                
                completion = commission_info['plan_completion']
                status_emoji = "🏆" if completion >= 100 else "📈"
                
                message += (
                    f"{i}. {status_emoji} {seller.get('name', 'Noma\'lum')}\n"
                    f"   💰 {seller.get('sales_amount', 0):,.0f} so'm\n"
                    f"   💎 Maosh: {commission_info['total_salary']:,.0f} so'm\n\n"
                )
            
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="📊 Joriy oy", callback_data="monthly_commission")],
                [InlineKeyboardButton(text="🏠 Bosh menyu", callback_data="back_to_menu")]
            ])
            
            await loading_message.delete()
            
            messages = split_message(message)
            for i, msg in enumerate(messages):
                if i == len(messages) - 1:
                    await callback.message.answer(msg, reply_markup=keyboard)
                else:
                    await callback.message.answer(msg)
        else:
            await loading_message.delete()
            await callback.message.answer("❌ O'tgan oy ma'lumotlari topilmadi")
            
    except Exception as e:
        await loading_message.delete()
        await callback.message.answer(f"❌ Xatolik: {str(e)}")

@dp.callback_query(lambda c: c.data.startswith("detailed_list_"))
async def show_detailed_list(callback: types.CallbackQuery):
    """Batafsil sotuvchilar ro'yxati"""
    await callback.answer()
    
    if not is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    page = int(callback.data.split("_")[-1])
    sellers_per_page = 6
    
    try:
        monthly_data = await billz_api.get_monthly_sellers_stats()
        
        if monthly_data and monthly_data.get("sellers"):
            sellers = monthly_data["sellers"]
            total_pages = (len(sellers) + sellers_per_page - 1) // sellers_per_page
            
            start_idx = (page - 1) * sellers_per_page
            end_idx = start_idx + sellers_per_page
            page_sellers = sellers[start_idx:end_idx]
            
            message = (
                f"📋 BATAFSIL RO'YXAT (Sahifa {page}/{total_pages})\n"
                f"➖➖➖➖➖➖➖➖➖➖➖\n"
            )
            
            for i, seller in enumerate(page_sellers, start_idx + 1):
                commission_info = calculate_seller_commission_with_bonus(
                    seller.get('sales_count', 0), 
                    seller.get('sales_amount', 0), 
                    seller.get('id', '')
                )
                
                completion = commission_info['plan_completion']
                status_emoji = "🏆" if completion >= 100 else "📈"
                progress_bar = generate_progress_bar(completion, 8)
                
                message += (
                    f"\n{i}. {status_emoji} {seller.get('name', 'Noma\'lum')}\n"
                    f"   🏪 {seller.get('shop_name', 'Noma\'lum')}\n"
                    f"   📊 {seller.get('sales_amount', 0):,.0f} / {commission_info['monthly_plan']:,.0f}\n"
                    f"   📈 {progress_bar}\n"
                    f"   🛒 {seller.get('sales_count', 0):,} × {commission_info['customer_price']:,.0f}\n"
                    f"   🎯 Komissiya ({commission_info['commission_rate']}%): {commission_info['commission_amount']:,.0f}\n"
                )
                
                if commission_info['bonus_amount'] > 0:
                    message += f"   🎁 + Bonus: {commission_info['bonus_amount']:,.0f}\n"
                    message += f"   💎 JAMI: {commission_info['total_salary']:,.0f} so'm\n"
                else:
                    message += f"   💼 JAMI: {commission_info['total_salary']:,.0f} so'm\n"
            
            # Sahifalash tugmalari
            keyboard_buttons = []
            nav_buttons = []
            
            if page > 1:
                nav_buttons.append(InlineKeyboardButton(text="◀️", callback_data=f"detailed_list_{page-1}"))
            
            nav_buttons.append(InlineKeyboardButton(text=f"{page}/{total_pages}", callback_data="current_page"))
            
            if page < total_pages:
                nav_buttons.append(InlineKeyboardButton(text="▶️", callback_data=f"detailed_list_{page+1}"))
            
            if nav_buttons:
                keyboard_buttons.append(nav_buttons)
            
            keyboard_buttons.append([InlineKeyboardButton(text="🔙 Asosiy hisobot", callback_data="monthly_commission")])
            keyboard_buttons.append([InlineKeyboardButton(text="🏠 Bosh menyu", callback_data="back_to_menu")])
            
            keyboard = InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)
            
            messages = split_message(message)
            for i, msg in enumerate(messages):
                if i == len(messages) - 1:
                    await callback.message.answer(msg, reply_markup=keyboard)
                else:
                    await callback.message.answer(msg)
        else:
            await callback.message.answer("❌ Ma'lumot topilmadi")
            
    except Exception as e:
        await callback.message.answer(f"❌ Xatolik: {str(e)}")

@dp.callback_query(lambda c: c.data == "top_sellers")
async def show_top_sellers(callback: types.CallbackQuery):
    """Top sotuvchilar"""
    await callback.answer()
    
    if not is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Kunlik", callback_data="top_sellers_daily")],
        [InlineKeyboardButton(text="📈 Haftalik", callback_data="top_sellers_weekly")],
        [InlineKeyboardButton(text="📅 Oylik", callback_data="top_sellers_monthly")],
        [InlineKeyboardButton(text="🏠 Bosh menyu", callback_data="back_to_menu")]
    ])
    
    await callback.message.answer(
        "🏆 TOP SOTUVCHILAR\n\n"
        "Qaysi davr uchun ko'rmoqchisiz?",
        reply_markup=keyboard
    )

@dp.callback_query(lambda c: c.data == "top_sellers_daily")
async def show_top_sellers_daily(callback: types.CallbackQuery):
    """Kunlik top sotuvchilar"""
    await callback.answer()
    
    if not is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("🏆 Kunlik top sotuvchilar yuklanmoqda...")
    
    try:
        daily_data = await billz_api.get_daily_sales()
        
        if daily_data and daily_data.get("sellers"):
            sellers = daily_data["sellers"]
            
            # Ganga va Oybek vs Qolgan filiallar
            ganga_oybek_sellers = [s for s in sellers if "Ganga" in s.get("shop_name", "") or "Oybek" in s.get("shop_name", "")]
            other_sellers = [s for s in sellers if s not in ganga_oybek_sellers]
            
            message = (
                f"🏆 KUNLIK TOP SOTUVCHILAR\n"
                f"📅 Sana: {datetime.now(TIMEZONE).strftime('%d.%m.%Y')}\n"
                f"➖➖➖➖➖➖➖➖➖➖➖\n\n"
            )
            
            # Ganga va Oybek TOP-4
            if ganga_oybek_sellers:
                # Eng katta tranzaksiya
                top_amount = sorted(ganga_oybek_sellers, key=lambda x: x["sales_amount"], reverse=True)[:2]
                # Eng ko'p tranzaksiya
                top_count = sorted(ganga_oybek_sellers, key=lambda x: x["transactions_count"], reverse=True)[:2]
                
                message += "🏆 GANGA VA OYBEK NOMINATSIYALARI:\n\n"
                message += "💰 ENG KATTA SAVDO:\n"
                for i, seller in enumerate(top_amount, 1):
                    message += f"{i}. {seller['name']} - {seller['sales_amount']:,.0f} so'm\n"
                
                message += "\n🛒 ENG KO'P TRANZAKSIYA:\n"
                for i, seller in enumerate(top_count, 1):
                    message += f"{i}. {seller['name']} - {seller['transactions_count']} ta\n"
                
                message += "\n"
            
            # Qolgan filiallar TOP-4
            if other_sellers:
                top_amount_other = sorted(other_sellers, key=lambda x: x["sales_amount"], reverse=True)[:2]
                top_count_other = sorted(other_sellers, key=lambda x: x["transactions_count"], reverse=True)[:2]
                
                message += "🏪 QOLGAN FILIALLAR NOMINATSIYALARI:\n\n"
                message += "💰 ENG KATTA SAVDO:\n"
                for i, seller in enumerate(top_amount_other, 1):
                    message += f"{i}. {seller['name']} - {seller['sales_amount']:,.0f} so'm\n"
                
                message += "\n🛒 ENG KO'P TRANZAKSIYA:\n"
                for i, seller in enumerate(top_count_other, 1):
                    message += f"{i}. {seller['name']} - {seller['transactions_count']} ta\n"
            
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="📈 Haftalik", callback_data="top_sellers_weekly")],
                [InlineKeyboardButton(text="📅 Oylik", callback_data="top_sellers_monthly")],
                [InlineKeyboardButton(text="🔙 Orqaga", callback_data="top_sellers")],
                [InlineKeyboardButton(text="🏠 Bosh menyu", callback_data="back_to_menu")]
            ])
            
            await loading_message.delete()
            await callback.message.answer(message, reply_markup=keyboard)
        else:
            await loading_message.delete()
            await callback.message.answer("❌ Kunlik ma'lumotlar topilmadi")
            
    except Exception as e:
        await loading_message.delete()
        await callback.message.answer(f"❌ Xatolik: {str(e)}")

@dp.callback_query(lambda c: c.data == "top_sellers_weekly")
async def show_top_sellers_weekly(callback: types.CallbackQuery):
    """Haftalik top sotuvchilar"""
    await callback.answer()
    
    if not is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("🏆 Haftalik top sotuvchilar yuklanmoqda...")
    
    try:
        # Oxirgi 7 kunlik ma'lumotlarni yig'ish
        today = datetime.now(TIMEZONE)
        weekly_sellers = {}
        
        for i in range(7):
            date = (today - timedelta(days=i)).strftime("%Y-%m-%d")
            daily_data = await billz_api.get_daily_sales(date)
            
            if daily_data and daily_data.get("sellers"):
                for seller in daily_data["sellers"]:
                    seller_id = seller.get("name", "") + "_" + seller.get("shop_name", "")
                    
                    if seller_id not in weekly_sellers:
                        weekly_sellers[seller_id] = {
                            "name": seller["name"],
                            "shop_name": seller["shop_name"],
                            "sales_amount": 0,
                            "transactions_count": 0
                        }
                    
                    weekly_sellers[seller_id]["sales_amount"] += seller["sales_amount"]
                    weekly_sellers[seller_id]["transactions_count"] += seller["transactions_count"]
        
        sellers_list = list(weekly_sellers.values())
        
        if sellers_list:
            # Ganga va Oybek vs Qolgan filiallar
            ganga_oybek_sellers = [s for s in sellers_list if "Ganga" in s.get("shop_name", "") or "Oybek" in s.get("shop_name", "")]
            other_sellers = [s for s in sellers_list if s not in ganga_oybek_sellers]
            
            message = (
                f"🏆 HAFTALIK TOP SOTUVCHILAR\n"
                f"📅 Oxirgi 7 kun\n"
                f"➖➖➖➖➖➖➖➖➖➖➖\n\n"
            )
            
            # Ganga va Oybek TOP-4
            if ganga_oybek_sellers:
                top_amount = sorted(ganga_oybek_sellers, key=lambda x: x["sales_amount"], reverse=True)[:2]
                top_count = sorted(ganga_oybek_sellers, key=lambda x: x["transactions_count"], reverse=True)[:2]
                
                message += "🏆 GANGA VA OYBEK NOMINATSIYALARI:\n\n"
                message += "💰 ENG KATTA SAVDO:\n"
                for i, seller in enumerate(top_amount, 1):
                    message += f"{i}. {seller['name']} - {seller['sales_amount']:,.0f} so'm\n"
                
                message += "\n🛒 ENG KO'P TRANZAKSIYA:\n"
                for i, seller in enumerate(top_count, 1):
                    message += f"{i}. {seller['name']} - {seller['transactions_count']} ta\n"
                
                message += "\n"
            
            # Qolgan filiallar TOP-4
            if other_sellers:
                top_amount_other = sorted(other_sellers, key=lambda x: x["sales_amount"], reverse=True)[:2]
                top_count_other = sorted(other_sellers, key=lambda x: x["transactions_count"], reverse=True)[:2]
                
                message += "🏪 QOLGAN FILIALLAR NOMINATSIYALARI:\n\n"
                message += "💰 ENG KATTA SAVDO:\n"
                for i, seller in enumerate(top_amount_other, 1):
                    message += f"{i}. {seller['name']} - {seller['sales_amount']:,.0f} so'm\n"
                
                message += "\n🛒 ENG KO'P TRANZAKSIYA:\n"
                for i, seller in enumerate(top_count_other, 1):
                    message += f"{i}. {seller['name']} - {seller['transactions_count']} ta\n"
            
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="📊 Kunlik", callback_data="top_sellers_daily")],
                [InlineKeyboardButton(text="📅 Oylik", callback_data="top_sellers_monthly")],
                [InlineKeyboardButton(text="🔙 Orqaga", callback_data="top_sellers")],
                [InlineKeyboardButton(text="🏠 Bosh menyu", callback_data="back_to_menu")]
            ])
            
            await loading_message.delete()
            await callback.message.answer(message, reply_markup=keyboard)
        else:
            await loading_message.delete()
            await callback.message.answer("❌ Haftalik ma'lumotlar topilmadi")
            
    except Exception as e:
        await loading_message.delete()
        await callback.message.answer(f"❌ Xatolik: {str(e)}")

@dp.callback_query(lambda c: c.data == "top_sellers_monthly")
async def show_top_sellers_monthly(callback: types.CallbackQuery):
    """Oylik top sotuvchilar"""
    await callback.answer()
    
    if not is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("🏆 Oylik top sotuvchilar yuklanmoqda...")
    
    try:
        monthly_data = await billz_api.get_monthly_sellers_stats()
        
        if monthly_data and monthly_data.get("sellers"):
            sellers = monthly_data["sellers"]
            
            # Ganga va Oybek vs Qolgan filiallar
            ganga_oybek_sellers = [s for s in sellers if "Ganga" in s.get("shop_name", "") or "Oybek" in s.get("shop_name", "")]
            other_sellers = [s for s in sellers if s not in ganga_oybek_sellers]
            
            message = (
                f"🏆 OYLIK TOP SOTUVCHILAR\n"
                f"📅 Oy: {monthly_data['year_month']}\n"
                f"➖➖➖➖➖➖➖➖➖➖➖\n\n"
            )
            
            # Ganga va Oybek TOP-4
            if ganga_oybek_sellers:
                top_amount = sorted(ganga_oybek_sellers, key=lambda x: x["sales_amount"], reverse=True)[:2]
                top_count = sorted(ganga_oybek_sellers, key=lambda x: x["sales_count"], reverse=True)[:2]
                
                message += "🏆 GANGA VA OYBEK NOMINATSIYALARI:\n\n"
                message += "💰 ENG KATTA SAVDO:\n"
                for i, seller in enumerate(top_amount, 1):
                    message += f"{i}. {seller['name']} - {seller['sales_amount']:,.0f} so'm\n"
                
                message += "\n🛒 ENG KO'P TRANZAKSIYA:\n"
                for i, seller in enumerate(top_count, 1):
                    message += f"{i}. {seller['name']} - {seller['sales_count']} ta\n"
                
                message += "\n"
            
            # Qolgan filiallar TOP-4
            if other_sellers:
                top_amount_other = sorted(other_sellers, key=lambda x: x["sales_amount"], reverse=True)[:2]
                top_count_other = sorted(other_sellers, key=lambda x: x["sales_count"], reverse=True)[:2]
                
                message += "🏪 QOLGAN FILIALLAR NOMINATSIYALARI:\n\n"
                message += "💰 ENG KATTA SAVDO:\n"
                for i, seller in enumerate(top_amount_other, 1):
                    message += f"{i}. {seller['name']} - {seller['sales_amount']:,.0f} so'm\n"
                
                message += "\n🛒 ENG KO'P TRANZAKSIYA:\n"
                for i, seller in enumerate(top_count_other, 1):
                    message += f"{i}. {seller['name']} - {seller['sales_count']} ta\n"
            
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="📊 Kunlik", callback_data="top_sellers_daily")],
                [InlineKeyboardButton(text="📈 Haftalik", callback_data="top_sellers_weekly")],
                [InlineKeyboardButton(text="🔙 Orqaga", callback_data="top_sellers")],
                [InlineKeyboardButton(text="🏠 Bosh menyu", callback_data="back_to_menu")]
            ])
            
            await loading_message.delete()
            await callback.message.answer(message, reply_markup=keyboard)
        else:
            await loading_message.delete()
            await callback.message.answer("❌ Oylik ma'lumotlar topilmadi")
            
    except Exception as e:
        await loading_message.delete()
        await callback.message.answer(f"❌ Xatolik: {str(e)}")

@dp.callback_query(lambda c: c.data == "high_discounts")
async def show_high_discounts(callback: types.CallbackQuery):
    """10%+ chegirma berilgan tranzaksiyalar"""
    await callback.answer()
    
    if not is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("🔻 10%+ chegirma tranzaksiyalari yuklanmoqda...")
    
    try:
        discount_data = await billz_api.get_high_discount_transactions()
        
        if discount_data and discount_data.get("transactions"):
            transactions = discount_data["transactions"]
            
            message = (
                f"🔻 10%+ CHEGIRMA TRANZAKSIYALARI\n"
                f"📅 Sana: {datetime.now(TIMEZONE).strftime('%d.%m.%Y')}\n"
                f"📊 Jami: {len(transactions)} ta tranzaksiya\n"
                f"➖➖➖➖➖➖➖➖➖➖➖\n\n"
            )
            
            # Eng yuqori chegirmalarni ko'rsatish
            for i, transaction in enumerate(transactions[:15], 1):
                created_time = ""
                if transaction.get("created_at"):
                    try:
                        dt = datetime.fromisoformat(transaction["created_at"].replace('Z', '+00:00'))
                        created_time = dt.strftime("%H:%M")
                    except:
                        created_time = "N/A"
                
                products_str = ", ".join(transaction.get("products", [])[:2])  # Faqat 2ta mahsulot
                if len(transaction.get("products", [])) > 2:
                    products_str += "..."
                
                message += (
                    f"{i}. 🔻 {transaction['discount_percent']:.1f}% chegirma\n"
                    f"   💰 {transaction['total_price']:,.0f} so'm\n"
                    f"   👤 {transaction['seller_name']}\n"
                    f"   🏪 {transaction['shop_name']}\n"
                    f"   ⏰ {created_time}\n"
                    f"   🛍️ {products_str}\n\n"
                )
            
            if len(transactions) > 15:
                message += f"... va yana {len(transactions) - 15} ta tranzaksiya"
            
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔄 Yangilash", callback_data="high_discounts")],
                [InlineKeyboardButton(text="🏠 Bosh menyu", callback_data="back_to_menu")]
            ])
            
            await loading_message.delete()
            
            # Xabarni bo'lib yuborish
            messages = split_message(message)
            for i, msg in enumerate(messages):
                if i == len(messages) - 1:
                    await callback.message.answer(msg, reply_markup=keyboard)
                else:
                    await callback.message.answer(msg)
        else:
            await loading_message.delete()
            await callback.message.answer("❌ Bugun 10%+ chegirma berilgan tranzaksiyalar topilmadi")
            
    except Exception as e:
        await loading_message.delete()
        await callback.message.answer(f"❌ Xatolik: {str(e)}")

@dp.callback_query(lambda c: c.data == "birthdays")
async def show_birthdays(callback: types.CallbackQuery):
    """Tug'ilgan kunlar"""
    await callback.answer()
    
    if not is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("🎂 Tug'ilgan kunlar ma'lumotlari yuklanmoqda...")
    
    try:
        birthday_data = await billz_api.get_customer_birthdays()
        
        if birthday_data and birthday_data.get("customers"):
            customers = birthday_data["customers"]
            
            today_birthdays = [c for c in customers if c["birthday_type"] == "Bugun"]
            tomorrow_birthdays = [c for c in customers if c["birthday_type"] == "Ertaga"]
            
            message = (
                f"🎂 TUG'ILGAN KUNLAR\n"
                f"📅 Sana: {datetime.now(TIMEZONE).strftime('%d.%m.%Y')}\n"
                f"👥 Jami: {len(customers)} ta mijoz\n"
                f"➖➖➖➖➖➖➖➖➖➖➖\n\n"
            )
            
            if today_birthdays:
                message += f"🎉 BUGUN TUG'ILGAN KUNI ({len(today_birthdays)} ta):\n"
                for i, customer in enumerate(today_birthdays[:10], 1):
                    age = ""
                    if customer.get("birth_date"):
                        try:
                            birth_year = int(customer["birth_date"][:4])
                            current_year = datetime.now().year
                            age = f" ({current_year - birth_year} yosh)"
                        except:
                            age = ""
                    
                    message += (
                        f"{i}. {customer['name']}{age}\n"
                        f"   📱 {customer.get('phone', 'N/A')}\n"
                        f"   📅 {customer.get('birth_date', 'N/A')}\n"
                        f"   🛒 {customer.get('total_purchases', 0)} ta xarid\n\n"
                    )
                
                if len(today_birthdays) > 10:
                    message += f"... va yana {len(today_birthdays) - 10} ta mijoz\n\n"
            
            if tomorrow_birthdays:
                message += f"🎂 ERTAGA TUG'ILGAN KUNI ({len(tomorrow_birthdays)} ta):\n"
                for i, customer in enumerate(tomorrow_birthdays[:10], 1):
                    age = ""
                    if customer.get("birth_date"):
                        try:
                            birth_year = int(customer["birth_date"][:4])
                            current_year = datetime.now().year
                            age = f" ({current_year - birth_year + 1} yosh)"
                        except:
                            age = ""
                    
                    message += (
                        f"{i}. {customer['name']}{age}\n"
                        f"   📱 {customer.get('phone', 'N/A')}\n"
                        f"   📅 {customer.get('birth_date', 'N/A')}\n"
                        f"   🛒 {customer.get('total_purchases', 0)} ta xarid\n\n"
                    )
                
                if len(tomorrow_birthdays) > 10:
                    message += f"... va yana {len(tomorrow_birthdays) - 10} ta mijoz"
            
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔄 Yangilash", callback_data="birthdays")],
                [InlineKeyboardButton(text="🏠 Bosh menyu", callback_data="back_to_menu")]
            ])
            
            await loading_message.delete()
            
            # Xabarni bo'lib yuborish
            messages = split_message(message)
            for i, msg in enumerate(messages):
                if i == len(messages) - 1:
                    await callback.message.answer(msg, reply_markup=keyboard)
                else:
                    await callback.message.answer(msg)
        else:
            await loading_message.delete()
            await callback.message.answer("❌ Bugun va ertaga tug'ilgan kuni bo'layotgan mijozlar topilmadi")
            
    except Exception as e:
        await loading_message.delete()
        await callback.message.answer(f"❌ Xatolik: {str(e)}")

@dp.callback_query(lambda c: c.data == "current_page")
async def current_page(callback: types.CallbackQuery):
    """Joriy sahifa - hech narsa qilmaydi"""
    await callback.answer("Joriy sahifa")

@dp.callback_query(lambda c: c.data == "back_to_menu")
async def back_to_menu(callback: types.CallbackQuery):
    """Bosh menyuga qaytish"""
    await callback.answer()
    
    if not is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    user_name = callback.from_user.first_name or "Foydalanuvchi"
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Kunlik savdo", callback_data="daily_sales")],
        [InlineKeyboardButton(text="💰 Oylik hisoblash", callback_data="monthly_commission")],
        [InlineKeyboardButton(text="🏆 Top sotuvchilar", callback_data="top_sellers")],
        [InlineKeyboardButton(text="🔻 10%+ skidka", callback_data="high_discounts")],
        [InlineKeyboardButton(text="🎂 Tug'ilgan kunlar", callback_data="birthdays")]
    ])
    
    await callback.message.answer(
        f"👋 Assalomu alaykum, {user_name}!\n\n"
        "📊  HISOBOT BOTI\n\n"
        "Tanlang:",
        reply_markup=keyboard
    )

# Ruxsatsiz foydalanuvchilar uchun universal handler
@dp.message()
async def handle_unauthorized(message: types.Message):
    """Ruxsatsiz foydalanuvchilar uchun"""
    user_id = message.from_user.id
    user_name = message.from_user.first_name or "Unknown"
    
    if not is_user_authorized(user_id):
        await message.answer(
            "❌ Kechirasiz, sizda ushbu botdan foydalanish huquqi yo'q.\n\n"
            f"📋 Sizning ID: `{user_id}`\n"
            f"👤 Ism: {user_name}\n\n"
            "📞 Botdan foydalanish uchun admin bilan bog'laning.\n"
            "Admin sizning ID ingizni ruxsat berilganlar ro'yxatiga qo'shishi kerak.",
            parse_mode='Markdown'
        )

async def main():
    """Asosiy funksiya"""
    logger.info("Bot ishga tushmoqda...")
    
    # Bot ishga tushganda processed_start_commands ni tozalash
    processed_start_commands.clear()
    
    success = await billz_api.authenticate()
    if not success:
        logger.error("BILLZ API ga ulanib bo'lmadi! Iltimos, .env faylini tekshiring.")
        return
    
    logger.info("Bot tayyor!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Bot to'xtatildi")
    except Exception as e:
        logger.error(f"Xatolik: {e}")