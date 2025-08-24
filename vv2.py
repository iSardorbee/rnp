import asyncio
import aiohttp
import json
import os
from datetime import datetime, timedelta, date
from typing import Dict, List, Optional
import logging
from dataclasses import dataclass
from dotenv import load_dotenv

from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder

# .env faylini yuklash
load_dotenv()

# Konfiguratsiya .env faylidan
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKENv1")  # v1 versiyasidan
BILLZ_SECRET_TOKEN = os.getenv("BILLZ_SECRET_TOKEN")
BILLZ_API_BASE_URL = os.getenv("BILLZ_API_URL", "https://api-admin.billz.ai")

# Konfiguratsiya tekshiruvi
if not BOT_TOKEN or not BILLZ_SECRET_TOKEN:
    print("❌ TELEGRAM_BOT_TOKENv1 va BILLZ_SECRET_TOKEN .env faylida bo'lishi kerak!")
    exit(1)

# Logging sozlamalari
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# States
class BotStates(StatesGroup):
    main_menu = State()
    selecting_shop = State()
    selecting_seller = State()
    selecting_month = State()

@dataclass
class Shop:
    id: str
    name: str

@dataclass
class Seller:
    id: str
    name: str
    shop_id: str
    shop_name: str

@dataclass
class DailyStat:
    date: str
    sales_amount: float
    customers_count: int
    average_check: float
    transactions_count: int = 0  # Yangi maydon

@dataclass
class MonthlyStat:
    seller_name: str
    shop_name: str
    total_sales: float
    total_customers: int
    average_check: float
    daily_stats: List[DailyStat]

class BillzAPI:
    def __init__(self):
        self.base_url = BILLZ_API_BASE_URL
        self.secret_token = BILLZ_SECRET_TOKEN
        self.access_token = None
        self.session = None
    
    async def __aenter__(self):
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
        await self.authenticate()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.session:
            await self.session.close()
    
    async def authenticate(self) -> bool:
        """BILLZ API ga autentifikatsiya"""
        try:
            url = f"{self.base_url}/v1/auth/login"
            payload = {"secret_token": self.secret_token}
            headers = {
                "accept": "application/json",
                "Content-Type": "application/json"
            }
            
            async with self.session.post(url, json=payload, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    if data and 'data' in data and 'access_token' in data['data']:
                        self.access_token = data['data']['access_token']
                        logger.info("BILLZ API ga muvaffaqiyatli ulandi")
                        return True
                else:
                    logger.error(f"Autentifikatsiya xatosi: {response.status}")
                    return False
        except Exception as e:
            logger.error(f"Autentifikatsiya xatosi: {e}")
            return False
    
    def get_headers(self):
        """API so'rovlar uchun header"""
        return {
            "Authorization": f"Bearer {self.access_token}",
            "accept": "application/json"
        }
    
    async def get_shops(self) -> List[Shop]:
        """Filiallar ro'yxatini olish"""
        try:
            headers = self.get_headers()
            params = {"limit": 100, "only_allowed": "true"}
            
            async with self.session.get(
                f"{self.base_url}/v1/shop",
                headers=headers,
                params=params
            ) as response:
                if response.status == 200:
                    data = await response.json()
                    shops = []
                    
                    shop_list = data.get("shops", [])
                    for shop_data in shop_list:
                        shops.append(Shop(
                            id=str(shop_data.get("id")),
                            name=shop_data.get("name", "Noma'lum filial")
                        ))
                    
                    logger.info(f"{len(shops)} ta filial topildi")
                    return shops
                else:
                    logger.error(f"Filiallar xatosi: {response.status}")
                    return []
        except Exception as e:
            logger.error(f"Filiallar xatosi: {e}")
            return []
    
    async def get_monthly_sellers_stats(self, year: int = None, month: int = None, shop_id: str = None) -> Optional[dict]:
        """Oylik sotuvchilar statistikasi"""
        if not year:
            year = datetime.now().year
        if not month:
            month = datetime.now().month
        
        # Sana oralig'ini hisoblash
        start_date = datetime(year, month, 1).strftime("%Y-%m-%d")
        if month == 12:
            next_month = datetime(year + 1, 1, 1)
        else:
            next_month = datetime(year, month + 1, 1)
        end_date = (next_month - timedelta(days=1)).strftime("%Y-%m-%d")
        
        try:
            headers = self.get_headers()
            
            # Agar shop_id berilmagan bo'lsa, barcha filiallar
            if not shop_id:
                shops = await self.get_shops()
                if not shops:
                    return None
                shop_ids_str = ','.join([shop.id for shop in shops])
            else:
                shop_ids_str = shop_id
            
            url = f"{self.base_url}/v1/transaction-report-table"
            params = {
                "start_date": start_date,
                "end_date": end_date,
                "shop_ids": shop_ids_str,
                "currency": "UZS",
                "page": 1,
                "limit": 10000
            }
            
            async with self.session.get(url, headers=headers, params=params) as response:
                if response.status == 200:
                    data = await response.json()
                    return await self._process_monthly_sales_data(data, f"{year}-{month:02d}", start_date, end_date)
                else:
                    logger.error(f"Oylik statistika xatosi: {response.status}")
                    return None
        except Exception as e:
            logger.error(f"Oylik statistika xatosi: {e}")
            return None
    
    async def _process_monthly_sales_data(self, data: dict, year_month: str, start_date: str, end_date: str) -> dict:
        """Oylik ma'lumotlarni qayta ishlash"""
        transactions = data.get("rows", [])
        
        if not transactions:
            return {
                "year_month": year_month,
                "start_date": start_date,
                "end_date": end_date,
                "sellers": [],
                "total_sellers": 0
            }
        
        sellers_monthly = {}
        
        for transaction in transactions:
            seller_ids = transaction.get("seller_ids", [])
            seller_names = transaction.get("seller_names", [])
            shop_name = transaction.get("shop_name", "Noma'lum filial")
            shop_id_trans = transaction.get("shop_id", "")
            
            # Summani hisoblash
            total_price = float(transaction.get("total_price", 0)) if transaction.get("total_price") else 0
            gross_sales = float(transaction.get("gross_sales", 0)) if transaction.get("gross_sales") else 0
            order_type = str(transaction.get("order_type", "")).lower()
            
            amount = total_price if total_price != 0 else gross_sales
            
            # Qaytarilgan tovarlarni filtrlash
            is_return = "возврат" in order_type or "return" in order_type or amount < 0
            
            if not is_return and amount > 0:
                for i, seller_id in enumerate(seller_ids):
                    seller_name = seller_names[i] if i < len(seller_names) else "Noma'lum"
                    
                    if seller_id not in sellers_monthly:
                        sellers_monthly[seller_id] = {
                            "id": seller_id,
                            "name": seller_name,
                            "shop_name": shop_name,
                            "shop_id": shop_id_trans,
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
    
    async def get_seller_daily_stats(self, seller_id: str, shop_id: str, year: int, month: int) -> List[DailyStat]:
        """Sotuvchi kunlik statistikasi"""
        try:
            logger.info(f"Kunlik statistika olish: seller_id={seller_id}, shop_id={shop_id}, {year}-{month}")
            
            # Oyning boshi va oxiri
            start_date = datetime(year, month, 1)
            if month == 12:
                end_date = datetime(year + 1, 1, 1) - timedelta(days=1)
            else:
                end_date = datetime(year, month + 1, 1) - timedelta(days=1)
            
            logger.info(f"Sana oralig'i: {start_date.strftime('%Y-%m-%d')} - {end_date.strftime('%Y-%m-%d')}")
            
            headers = self.get_headers()
            
            # Birinchi avval butun oy uchun ma'lumot olishga harakat qilamiz
            params = {
                "start_date": start_date.strftime("%Y-%m-%d"),
                "end_date": end_date.strftime("%Y-%m-%d"),
                "shop_ids": shop_id,
                "currency": "UZS",
                "page": 1,
                "limit": 10000
            }
            
            logger.info(f"API so'rov: {self.base_url}/v1/transaction-report-table")
            logger.info(f"Params: {params}")
            
            async with self.session.get(
                f"{self.base_url}/v1/transaction-report-table",
                headers=headers,
                params=params
            ) as response:
                logger.info(f"API javob: {response.status}")
                
                if response.status == 200:
                    data = await response.json()
                    transactions = data.get("rows", [])
                    logger.info(f"Jami tranzaksiyalar: {len(transactions)}")
                    
                    # Ushbu sotuvchi uchun tranzaksiyalarni filtrlash
                    seller_transactions = []
                    for transaction in transactions:
                        seller_ids = transaction.get("seller_ids", [])
                        if seller_id in seller_ids:
                            seller_transactions.append(transaction)
                    
                    logger.info(f"Sotuvchi uchun tranzaksiyalar: {len(seller_transactions)}")
                    
                    # Kunlik ma'lumotlarni guruhlash
                    daily_data = {}
                    
                    for transaction in seller_transactions:
                        # Sana olish
                        created_at = transaction.get("created_at", "") or transaction.get("date", "")
                        
                        if not created_at:
                            continue
                        
                        try:
                            # Sana parse qilish
                            trans_date = None
                            
                            if ' ' in created_at:
                                # 2025-07-21 18:29:34 format
                                trans_date = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S").date()
                            elif 'T' in created_at:
                                # ISO format
                                if created_at.endswith('Z'):
                                    trans_date = datetime.fromisoformat(created_at.replace('Z', '+00:00')).date()
                                else:
                                    trans_date = datetime.fromisoformat(created_at).date()
                            else:
                                # Simple date
                                trans_date = datetime.strptime(created_at, "%Y-%m-%d").date()
                            
                            if trans_date:
                                date_key = trans_date.strftime("%d.%m.%Y")
                                
                                if date_key not in daily_data:
                                    daily_data[date_key] = {
                                        "total_amount": 0,
                                        "customers": set(),
                                        "transactions_count": 0
                                    }
                                
                                # Summani hisoblash
                                amount = float(transaction.get("total_price", 0)) if transaction.get("total_price") else float(transaction.get("gross_sales", 0))
                                order_type = str(transaction.get("order_type", "")).lower()
                                
                                # Qaytarilgan tovarlarni chiqarib tashlash
                                if "возврат" not in order_type and "return" not in order_type and amount > 0:
                                    daily_data[date_key]["total_amount"] += amount
                                    daily_data[date_key]["transactions_count"] += 1  # Har bir valid tranzaksiya
                                    customer_id = transaction.get("customer_id")
                                    if customer_id:
                                        daily_data[date_key]["customers"].add(customer_id)
                                    
                                    logger.info(f"✅ Qo'shildi: {date_key} - {amount:.0f} so'm, tranzaksiya #{daily_data[date_key]['transactions_count']}")
                                else:
                                    logger.info(f"❌ Filtrlandi: {order_type}, amount={amount}")
                                    
                        except Exception as date_error:
                            logger.error(f"Sana parse xatosi: {date_error}, created_at: {created_at}")
                            continue
                    
                    logger.info(f"Kunlik ma'lumotlar: {daily_data}")
                    logger.info(f"Sotuvchi uchun {len(daily_data)} kun ma'lumoti topildi")
                    
                    # DailyStat obyektlarini yaratish
                    daily_stats = []
                    current_date = start_date
                    
                    while current_date <= end_date:
                        date_key = current_date.strftime("%d.%m.%Y")
                        
                        if date_key in daily_data:
                            customers_count = len(daily_data[date_key]["customers"])
                            total_amount = daily_data[date_key]["total_amount"]
                            transactions_count = daily_data[date_key]["transactions_count"]
                            average_check = total_amount / transactions_count if transactions_count > 0 else 0
                            
                            logger.info(f"{date_key}: amount={total_amount:.0f}, transactions={transactions_count}, customers={customers_count}")
                            
                            daily_stats.append(DailyStat(
                                date=date_key,
                                sales_amount=total_amount,
                                customers_count=customers_count,
                                average_check=average_check,
                                transactions_count=transactions_count
                            ))
                        else:
                            # Hech qanday savdo bo'lmagan kun
                            daily_stats.append(DailyStat(
                                date=date_key,
                                sales_amount=0,
                                customers_count=0,
                                average_check=0,
                                transactions_count=0
                            ))
                        
                        current_date += timedelta(days=1)
                    
                    # Faol kunlarni sanash
                    active_days_count = len([d for d in daily_stats if d.sales_amount > 0])
                    logger.info(f"Jami {len(daily_stats)} kunlik statistika yaratildi, {active_days_count} faol kun")
                    
                    return daily_stats
                
                else:
                    response_text = await response.text()
                    logger.error(f"API xato: {response.status}, {response_text}")
                    return []
            
        except Exception as e:
            logger.error(f"Kunlik statistika umumiy xatosi: {e}")
            import traceback
            logger.error(f"Traceback: {traceback.format_exc()}")
            return []

# Bot obyektlari
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

def format_currency(amount: float) -> str:
    """Summani formatlash"""
    return f"{amount:,.0f}".replace(",", " ") + " so'm"

async def create_shops_keyboard(shops: List[Shop]) -> InlineKeyboardMarkup:
    """Filiallar uchun keyboard"""
    builder = InlineKeyboardBuilder()
    for shop in shops:
        builder.button(text=shop.name, callback_data=f"shop_{shop.id}")
    builder.adjust(1)
    return builder.as_markup()

async def create_sellers_keyboard(sellers: List[Seller]) -> InlineKeyboardMarkup:
    """Sotuvchilar uchun keyboard"""
    builder = InlineKeyboardBuilder()
    for seller in sellers:
        builder.button(text=seller.name, callback_data=f"seller_{seller.id}")
    builder.button(text="🔙 Filialga qaytish", callback_data="back_to_shops")
    builder.adjust(1)
    return builder.as_markup()

async def create_months_keyboard() -> InlineKeyboardMarkup:
    """Oylar uchun keyboard"""
    builder = InlineKeyboardBuilder()
    
    months = [
        ("Yanvar", 1), ("Fevral", 2), ("Mart", 3), ("Aprel", 4),
        ("May", 5), ("Iyun", 6), ("Iyul", 7), ("Avgust", 8),
        ("Sentabr", 9), ("Oktabr", 10), ("Noyabr", 11), ("Dekabr", 12)
    ]
    
    current_month = datetime.now().month
    current_year = datetime.now().year
    
    for month_name, month_num in months:
        prefix = "🔹 " if month_num == current_month else ""
        builder.button(
            text=f"{prefix}{month_name}",
            callback_data=f"month_{current_year}_{month_num}"
        )
    
    builder.button(text="🔙 Sotuvchiga qaytish", callback_data="back_to_seller")
    builder.adjust(2)
    return builder.as_markup()

# Global variables to store user selections
user_selections = {}

# Handlers
@dp.message(Command("start"))
async def start_handler(message: types.Message, state: FSMContext):
    """Start komandasi"""
    await message.answer(
        "🏪 BILLZ Sotuvchilar Statistikasi\n\n"
        "📡 Filiallar ro'yxatini yuklamoqda...",
    )
    
    try:
        async with BillzAPI() as api:
            shops = await api.get_shops()
            
            if shops:
                await state.set_state(BotStates.selecting_shop)
                keyboard = await create_shops_keyboard(shops)
                await message.answer(
                    "📋 Filiallardan birini tanlang:",
                    reply_markup=keyboard
                )
            else:
                await message.answer(
                    "❌ Filiallar ro'yxatini olishda xatolik yuz berdi.\n"
                    "🔄 Qaytadan urinib ko'ring: /start"
                )
    except Exception as e:
        logger.error(f"Start handler xatosi: {e}")
        await message.answer(
            "❌ Kutilmagan xatolik yuz berdi.\n"
            "🔄 Qaytadan urinib ko'ring: /start"
        )

@dp.message(Command("debug"))
async def debug_handler(message: types.Message):
    """Debug ma'lumotlari"""
    try:
        async with BillzAPI() as api:
            debug_info = f"""
🔧 Debug Ma'lumotlari:

🌐 API URL: {BILLZ_API_BASE_URL}
🔑 Secret Token uzunligi: {len(BILLZ_SECRET_TOKEN)} belgili
🎫 Access Token: {api.access_token[:50] if api.access_token else 'None'}...

🧪 Test so'rovlar yuborilmoqda...
            """
            await message.answer(debug_info)
            
            # Test so'rov - filiallar
            try:
                shops = await api.get_shops()
                await message.answer(f"✅ Filiallar: {len(shops)} ta topildi")
                
                if shops:
                    # Barcha filiallar uchun umumiy ma'lumot
                    await message.answer("🔍 Barcha filiallar birga tekshirilmoqda...")
                    all_monthly_data = await api.get_monthly_sellers_stats()
                    
                    if all_monthly_data and all_monthly_data.get("sellers"):
                        total_sellers = len(all_monthly_data["sellers"])
                        await message.answer(f"✅ Jami sotuvchilar (barcha filial): {total_sellers} ta")
                        
                        # Top 3 sotuvchi
                        top_sellers = all_monthly_data["sellers"][:3]
                        top_info = "🏆 Top 3 sotuvchi:\n"
                        for i, seller in enumerate(top_sellers, 1):
                            top_info += f"{i}. {seller['name']} - {seller['sales_amount']:,.0f} so'm\n"
                        await message.answer(top_info)
                        
                        # Birinchi sotuvchi uchun kunlik test
                        seller = top_sellers[0]
                        seller_id = seller["id"]
                        seller_name = seller["name"]
                        
                        await message.answer(f"🔍 {seller_name} uchun kunlik ma'lumot tekshirilmoqda...")
                        
                        current_date = datetime.now()
                        daily_stats = await api.get_seller_daily_stats(
                            seller_id, seller["shop_id"], current_date.year, current_date.month
                        )
                        
                        active_days = len([d for d in daily_stats if d.sales_amount > 0])
                        await message.answer(f"✅ Kunlik: {len(daily_stats)} kun, {active_days} faol kun")
                    else:
                        await message.answer("❌ Barcha filiallarda ham sotuvchilar yo'q")
                else:
                    await message.answer("❌ Filiallar topilmadi")
                        
            except Exception as e:
                await message.answer(f"❌ Test xatosi: {e}")
                import traceback
                await message.answer(f"Traceback: {traceback.format_exc()}")
                
    except Exception as e:
        await message.answer(f"❌ Debug umumiy xatosi: {e}")

@dp.callback_query(F.data.startswith("shop_"))
async def shop_selected(callback: CallbackQuery, state: FSMContext):
    """Filial tanlanganda"""
    shop_id = callback.data.split("_")[1]
    await callback.message.edit_text("👥 Sotuvchilar ro'yxatini yuklamoqda...")
    
    try:
        async with BillzAPI() as api:
            # Oylik statistikadan sotuvchilarni olish
            monthly_data = await api.get_monthly_sellers_stats(shop_id=shop_id)
            
            if monthly_data and monthly_data.get("sellers"):
                sellers = []
                for seller_data in monthly_data["sellers"]:
                    sellers.append(Seller(
                        id=seller_data["id"],
                        name=seller_data["name"],
                        shop_id=shop_id,
                        shop_name=seller_data["shop_name"]
                    ))
                
                await state.set_state(BotStates.selecting_seller)
                user_selections[callback.from_user.id] = {"shop_id": shop_id}
                keyboard = await create_sellers_keyboard(sellers)
                await callback.message.edit_text(
                    "👤 Sotuvchini tanlang:",
                    reply_markup=keyboard
                )
            else:
                await callback.message.edit_text(
                    "❌ Bu filialda sotuvchilar topilmadi yoki ma'lumot yo'q."
                )
    except Exception as e:
        logger.error(f"Shop selection xatosi: {e}")
        await callback.message.edit_text("❌ Xatolik yuz berdi.")

@dp.callback_query(F.data.startswith("seller_"))
async def seller_selected(callback: CallbackQuery, state: FSMContext):
    """Sotuvchi tanlanganda"""
    seller_id = callback.data.split("_")[1]
    
    if callback.from_user.id not in user_selections:
        user_selections[callback.from_user.id] = {}
    
    user_selections[callback.from_user.id]["seller_id"] = seller_id
    await state.set_state(BotStates.selecting_month)
    
    keyboard = await create_months_keyboard()
    await callback.message.edit_text(
        "📅 Oyni tanlang:",
        reply_markup=keyboard
    )

@dp.callback_query(F.data.startswith("month_"))
async def month_selected(callback: CallbackQuery, state: FSMContext):
    """Oy tanlanganda"""
    _, year, month = callback.data.split("_")
    year, month = int(year), int(month)
    
    user_data = user_selections.get(callback.from_user.id, {})
    seller_id = user_data.get("seller_id")
    shop_id = user_data.get("shop_id")
    
    if not seller_id or not shop_id:
        await callback.message.edit_text("❌ Ma'lumot yo'qoldi. Qaytadan boshlang: /start")
        return
    
    await callback.message.edit_text("📊 Statistikani yuklamoqda...")
    
    try:
        async with BillzAPI() as api:
            # Avval sotuvchi ma'lumotlarini olish
            monthly_data = await api.get_monthly_sellers_stats(year, month, shop_id)
            seller_info = None
            
            if monthly_data and monthly_data.get("sellers"):
                for seller in monthly_data["sellers"]:
                    if seller["id"] == seller_id:
                        seller_info = seller
                        break
            
            if not seller_info:
                await callback.message.edit_text(
                    f"❌ Bu sotuvchi {year}-{month:02d} oyida faol bo'lmagan yoki ma'lumot topilmadi."
                )
                return
            
            # Sotuvchi kunlik statistikasini olish
            daily_stats = await api.get_seller_daily_stats(seller_id, shop_id, year, month)
            
            if daily_stats:
                # Oylik umumiy statistika
                total_sales = sum(stat.sales_amount for stat in daily_stats)
                total_customers = sum(stat.customers_count for stat in daily_stats)
                average_check = total_sales / total_customers if total_customers > 0 else 0
                
                seller_name = seller_info["name"]
                shop_name = seller_info["shop_name"]
                
                month_names = [
                    "", "Yanvar", "Fevral", "Mart", "Aprel", "May", "Iyun",
                    "Iyul", "Avgust", "Sentabr", "Oktabr", "Noyabr", "Dekabr"
                ]
                
                text = f"📊 <b>{seller_name}</b>\n"
                text += f"🏪 <b>{shop_name}</b>\n"
                text += f"📅 <b>{month_names[month]} {year}</b>\n\n"
                text += f"💰 <b>Jami savdo:</b> {format_currency(total_sales)}\n"
                text += f"🛒 <b>Tranzaksiyalar soni:</b> {sum(stat.transactions_count for stat in daily_stats)} ta\n"
                text += f"📊 <b>O'rtacha chek:</b> {format_currency(average_check)}\n\n"
                text += f"📈 <b>Kunlik detalizatsiya:</b>\n\n"
                
                # Kunlik statistikalar (faqat 0 dan yuqori bo'lganlarini ko'rsatish)
                active_days = [day for day in daily_stats if day.sales_amount > 0]
                
                if active_days:
                    # Barcha faol kunlarni ko'rsatish, lekin agar juda ko'p bo'lsa, chegaralash
                    display_days = active_days[-20:] if len(active_days) > 20 else active_days
                    
                    for daily in display_days:
                        text += f"📅 <b>{daily.date}</b>\n"
                        text += f"   💰 {format_currency(daily.sales_amount)}\n"
                        text += f"   🛒 {daily.transactions_count} ta\n"
                        text += f"   📊 {format_currency(daily.average_check)}\n\n"
                    
                    if len(active_days) > len(display_days):
                        text += f"... va yana {len(active_days) - len(display_days)} kun ma'lumoti\n\n"
                    
                    text += f"🔢 Jami faol kunlar: {len(active_days)} kun\n"
                else:
                    text += "❌ Bu oyda savdo amalga oshirilmagan.\n\n"
                
                # Tugmalar
                builder = InlineKeyboardBuilder()
                builder.button(text="📅 Boshqa oy", callback_data="back_to_months")
                builder.button(text="👤 Boshqa sotuvchi", callback_data="back_to_sellers")
                builder.button(text="🏪 Boshqa filial", callback_data="back_to_shops")
                builder.adjust(1)
                
                # Uzun xabarni bo'lib yuborish
                max_length = 4000
                if len(text) > max_length:
                    # Xabarni bo'laklarga ajratish
                    parts = []
                    current_part = ""
                    lines = text.split('\n')
                    
                    for line in lines:
                        if len(current_part + line + '\n') > max_length:
                            if current_part:
                                parts.append(current_part.strip())
                            current_part = line + '\n'
                        else:
                            current_part += line + '\n'
                    
                    if current_part:
                        parts.append(current_part.strip())
                    
                    # Birinchi qismlarni yuborish
                    for i, part in enumerate(parts[:-1]):
                        await callback.message.answer(part, parse_mode="HTML")
                    
                    # Oxirgi qismni tugma bilan yuborish
                    await callback.message.answer(
                        parts[-1],
                        parse_mode="HTML",
                        reply_markup=builder.as_markup()
                    )
                else:
                    await callback.message.edit_text(
                        text,
                        parse_mode="HTML",
                        reply_markup=builder.as_markup()
                    )
            else:
                await callback.message.edit_text(
                    "❌ Kunlik statistikani olishda xatolik yuz berdi.\n"
                    "Iltimos, boshqa oy yoki sotuvchi tanlang."
                )
    except Exception as e:
        logger.error(f"Month selection xatosi: {e}")
        import traceback
        logger.error(f"Full traceback: {traceback.format_exc()}")
        await callback.message.edit_text(
            "❌ Xatolik yuz berdi. Iltimos, qaytadan urinib ko'ring.\n"
            "Agar muammo davom etsa, boshqa oy yoki sotuvchi tanlang."
        )

@dp.callback_query(F.data == "back_to_shops")
async def back_to_shops(callback: CallbackQuery, state: FSMContext):
    """Filiallarga qaytish"""
    await callback.message.edit_text("📋 Filiallar ro'yxatini yuklamoqda...")
    
    try:
        async with BillzAPI() as api:
            shops = await api.get_shops()
            
            if shops:
                await state.set_state(BotStates.selecting_shop)
                keyboard = await create_shops_keyboard(shops)
                await callback.message.edit_text(
                    "📋 Filiallardan birini tanlang:",
                    reply_markup=keyboard
                )
    except Exception as e:
        logger.error(f"Back to shops xatosi: {e}")
        await callback.message.edit_text("❌ Xatolik yuz berdi.")

@dp.callback_query(F.data == "back_to_sellers")
async def back_to_sellers(callback: CallbackQuery, state: FSMContext):
    """Sotuvchilarga qaytish"""
    user_data = user_selections.get(callback.from_user.id, {})
    shop_id = user_data.get("shop_id")
    
    if not shop_id:
        await callback.message.edit_text("❌ Ma'lumot yo'qoldi. Qaytadan boshlang: /start")
        return
    
    await callback.message.edit_text("👥 Sotuvchilar ro'yxatini yuklamoqda...")
    
    try:
        async with BillzAPI() as api:
            monthly_data = await api.get_monthly_sellers_stats(shop_id=shop_id)
            
            if monthly_data and monthly_data.get("sellers"):
                sellers = []
                for seller_data in monthly_data["sellers"]:
                    sellers.append(Seller(
                        id=seller_data["id"],
                        name=seller_data["name"],
                        shop_id=shop_id,
                        shop_name=seller_data["shop_name"]
                    ))
                
                await state.set_state(BotStates.selecting_seller)
                keyboard = await create_sellers_keyboard(sellers)
                await callback.message.edit_text(
                    "👤 Sotuvchini tanlang:",
                    reply_markup=keyboard
                )
    except Exception as e:
        logger.error(f"Back to sellers xatosi: {e}")
        await callback.message.edit_text("❌ Xatolik yuz berdi.")

@dp.callback_query(F.data == "back_to_months")
async def back_to_months(callback: CallbackQuery, state: FSMContext):
    """Oylarga qaytish"""
    await state.set_state(BotStates.selecting_month)
    keyboard = await create_months_keyboard()
    await callback.message.edit_text(
        "📅 Oyni tanlang:",
        reply_markup=keyboard
    )

@dp.callback_query(F.data == "back_to_seller")
async def back_to_seller(callback: CallbackQuery, state: FSMContext):
    """Sotuvchiga qaytish (oy tanlagandan keyin)"""
    await back_to_sellers(callback, state)

# Botni ishga tushirish
async def main():
    """Botni ishga tushirish"""
    try:
        logger.info("Bot ishga tushmoqda...")
        
        # BILLZ API ga ulanishni tekshirish
        try:
            async with BillzAPI() as api:
                logger.info("BILLZ API bilan aloqa o'rnatildi")
        except Exception as e:
            logger.error(f"BILLZ API bilan aloqa o'rnatilmadi: {e}")
            return
        
        await dp.start_polling(bot)
    except Exception as e:
        logger.error(f"Bot ishga tushishda xato: {e}")
    finally:
        try:
            await bot.session.close()
        except:
            pass

if __name__ == "__main__":
    asyncio.run(main())