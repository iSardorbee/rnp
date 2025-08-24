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
from typing import Dict, List, Optional, Union
import math
from dataclasses import dataclass
from pathlib import Path

# .env faylini yuklash
load_dotenv()

# ===================== CONFIGURATION CLASS =====================
@dataclass
class Config:
    """Konfiguratsiya sozlamalari"""
    telegram_bot_token: str
    billz_api_url: str
    billz_secret_token: str
    admin_chat_id: Optional[int] = None
    timezone: str = "Asia/Tashkent"
    plans_file: str = "sellers_plans.json"
    authorized_users_file: str = "authorized_users.json"
    cache_file: str = "cache_data.json"
    log_level: str = "INFO"
    max_retries: int = 3
    request_timeout: int = 30
    cache_ttl: int = 300  # 5 daqiqa
    
    @classmethod
    def from_env(cls) -> 'Config':
        """Environment variable'lardan konfiguratsiya yaratish"""
        telegram_token = os.getenv("TELEGRAM_BOT_TOKEN")
        billz_token = os.getenv("BILLZ_SECRET_TOKEN")
        admin_id = os.getenv("ADMIN_CHAT_ID")
        
        # Majburiy parametrlarni tekshirish
        if not telegram_token:
            raise ValueError("TELEGRAM_BOT_TOKEN environment variable kerak!")
        if not billz_token:
            raise ValueError("BILLZ_SECRET_TOKEN environment variable kerak!")
        
        return cls(
            telegram_bot_token=telegram_token,
            billz_api_url=os.getenv("BILLZ_API_URL", "https://api-admin.billz.ai"),
            billz_secret_token=billz_token,
            admin_chat_id=int(admin_id) if admin_id and admin_id.isdigit() else None,
            timezone=os.getenv("TIMEZONE", "Asia/Tashkent"),
            log_level=os.getenv("LOG_LEVEL", "INFO"),
        )
    
    def validate(self):
        """Konfiguratsiya parametrlarini tekshirish"""
        if not self.telegram_bot_token or len(self.telegram_bot_token) < 10:
            raise ValueError("Noto'g'ri TELEGRAM_BOT_TOKEN")
        if not self.billz_secret_token or len(self.billz_secret_token) < 10:
            raise ValueError("Noto'g'ri BILLZ_SECRET_TOKEN")

# Konfiguratsiyani yuklash
try:
    config = Config.from_env()
    config.validate()
except Exception as e:
    print(f"❌ Konfiguratsiya xatosi: {e}")
    print("📝 .env faylini tekshiring:")
    print("TELEGRAM_BOT_TOKEN=your_bot_token")
    print("BILLZ_SECRET_TOKEN=your_secret_token")
    print("ADMIN_CHAT_ID=your_admin_id")
    exit(1)

# Global o'zgaruvchilar
TIMEZONE = pytz.timezone(config.timezone)

# ===================== LOGGING SETUP =====================
def setup_logging():
    """Logging sozlash"""
    log_format = '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    logging.basicConfig(
        level=getattr(logging, config.log_level.upper(), logging.INFO),
        format=log_format,
        handlers=[
            logging.FileHandler('bot.log', encoding='utf-8'),
            logging.StreamHandler()
        ]
    )
    return logging.getLogger(__name__)

logger = setup_logging()

# ===================== FILE STORAGE MANAGER =====================
class FileStorageManager:
    """Fayl asosida ma'lumot saqlash"""
    
    def __init__(self):
        self.data_dir = Path("data")
        self.data_dir.mkdir(exist_ok=True)
        
        self.authorized_users_file = self.data_dir / config.authorized_users_file
        self.cache_file = self.data_dir / config.cache_file
        self.plans_file = self.data_dir / config.plans_file
        
        # Keshlar
        self._cache = {}
        self._cache_times = {}
        
    async def save_json(self, file_path: Path, data: dict) -> bool:
        """JSON fayl saqlash"""
        try:
            # Backup yaratish
            if file_path.exists():
                backup_path = file_path.with_suffix(f'.backup_{int(datetime.now().timestamp())}.json')
                file_path.rename(backup_path)
                
                # Eski backup'larni tozalash (5 tadan ko'p bo'lsa)
                backup_files = sorted(file_path.parent.glob(f"{file_path.stem}.backup_*.json"))
                if len(backup_files) > 5:
                    for old_backup in backup_files[:-5]:
                        old_backup.unlink()
            
            # Yangi faylni saqlash
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            
            return True
        except Exception as e:
            logger.error(f"JSON saqlashda xato {file_path}: {e}")
            return False
    
    async def load_json(self, file_path: Path, default: dict = None) -> dict:
        """JSON fayl yuklash"""
        try:
            if file_path.exists():
                with open(file_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            return default or {}
        except json.JSONDecodeError as e:
            logger.error(f"JSON parse xato {file_path}: {e}")
            return default or {}
        except Exception as e:
            logger.error(f"Fayl yuklashda xato {file_path}: {e}")
            return default or {}
    
    async def save_cache(self, key: str, data: dict, ttl: int = None):
        """Ma'lumotlarni keshga saqlash"""
        try:
            ttl = ttl or config.cache_ttl
            expires_at = datetime.now().timestamp() + ttl
            
            cache_data = await self.load_json(self.cache_file, {})
            cache_data[key] = {
                "data": data,
                "expires_at": expires_at,
                "created_at": datetime.now().timestamp()
            }
            
            await self.save_json(self.cache_file, cache_data)
            
            # Memory keshga ham saqlash
            self._cache[key] = data
            self._cache_times[key] = expires_at
            
        except Exception as e:
            logger.error(f"Keshga saqlashda xato: {e}")
    
    async def get_cache(self, key: str) -> Optional[dict]:
        """Keshdan ma'lumot olish"""
        try:
            # Memory keshdan tekshirish
            if key in self._cache and key in self._cache_times:
                if datetime.now().timestamp() < self._cache_times[key]:
                    return self._cache[key]
                else:
                    # Muddati tugagan
                    del self._cache[key]
                    del self._cache_times[key]
            
            # Fayldan tekshirish
            cache_data = await self.load_json(self.cache_file, {})
            
            if key in cache_data:
                item = cache_data[key]
                if datetime.now().timestamp() < item["expires_at"]:
                    # Memory keshga ham saqlash
                    self._cache[key] = item["data"]
                    self._cache_times[key] = item["expires_at"]
                    return item["data"]
                else:
                    # Muddati tugagan, olib tashlash
                    del cache_data[key]
                    await self.save_json(self.cache_file, cache_data)
            
            return None
        except Exception as e:
            logger.error(f"Keshdan olishda xato: {e}")
            return None
    
    async def clear_expired_cache(self):
        """Muddati tugagan keshni tozalash"""
        try:
            cache_data = await self.load_json(self.cache_file, {})
            current_time = datetime.now().timestamp()
            
            expired_keys = [
                key for key, item in cache_data.items()
                if item.get("expires_at", 0) <= current_time
            ]
            
            for key in expired_keys:
                del cache_data[key]
                # Memory keshdan ham olib tashlash
                self._cache.pop(key, None)
                self._cache_times.pop(key, None)
            
            if expired_keys:
                await self.save_json(self.cache_file, cache_data)
                logger.info(f"{len(expired_keys)} ta kesh elementi tozalandi")
                
        except Exception as e:
            logger.error(f"Kesh tozalashda xato: {e}")

# ===================== USER MANAGER =====================
class UserManager:
    """Foydalanuvchilar boshqaruvchisi"""
    
    def __init__(self, storage: FileStorageManager):
        self.storage = storage
        self._users_cache = None
        self._cache_time = None
    
    async def get_authorized_users(self) -> List[int]:
        """Ruxsat berilgan foydalanuvchilar"""
        # Kesh tekshirish (5 daqiqa)
        if (self._users_cache is not None and 
            self._cache_time and 
            (datetime.now() - self._cache_time).total_seconds() < 300):
            return self._users_cache
        
        try:
            users_data = await self.storage.load_json(self.storage.authorized_users_file, {})
            users = []
            
            # Admin ID ni qo'shish
            if config.admin_chat_id:
                users.append(config.admin_chat_id)
            
            # Fayldan foydalanuvchilarni qo'shish
            for user_id, user_info in users_data.items():
                if user_info.get("is_active", True):
                    try:
                        users.append(int(user_id))
                    except ValueError:
                        continue
            
            # Takrorlanishni olib tashlash
            users = list(set(users))
            
            # Keshga saqlash
            self._users_cache = users
            self._cache_time = datetime.now()
            
            return users
        except Exception as e:
            logger.error(f"Foydalanuvchilarni olishda xato: {e}")
            return [config.admin_chat_id] if config.admin_chat_id else []
    
    async def is_user_authorized(self, user_id: int) -> bool:
        """Foydalanuvchi ruxsatini tekshirish"""
        authorized_users = await self.get_authorized_users()
        return user_id in authorized_users
    
    async def add_user(self, user_id: int, username: str = None, full_name: str = None) -> bool:
        """Yangi foydalanuvchi qo'shish"""
        try:
            users_data = await self.storage.load_json(self.storage.authorized_users_file, {})
            
            users_data[str(user_id)] = {
                "username": username,
                "full_name": full_name,
                "added_at": datetime.now(TIMEZONE).isoformat(),
                "is_active": True
            }
            
            success = await self.storage.save_json(self.storage.authorized_users_file, users_data)
            
            if success:
                # Keshni yangilash
                self._users_cache = None
                logger.info(f"Yangi foydalanuvchi qo'shildi: {user_id}")
            
            return success
        except Exception as e:
            logger.error(f"Foydalanuvchi qo'shishda xato: {e}")
            return False
    
    async def remove_user(self, user_id: int) -> bool:
        """Foydalanuvchini o'chirish"""
        try:
            users_data = await self.storage.load_json(self.storage.authorized_users_file, {})
            
            if str(user_id) in users_data:
                users_data[str(user_id)]["is_active"] = False
                success = await self.storage.save_json(self.storage.authorized_users_file, users_data)
                
                if success:
                    self._users_cache = None
                    logger.info(f"Foydalanuvchi o'chirildi: {user_id}")
                
                return success
            return False
        except Exception as e:
            logger.error(f"Foydalanuvchi o'chirishda xato: {e}")
            return False

# ===================== PLANS MANAGER =====================
class PlansManager:
    """Planlar boshqaruvchisi"""
    
    def __init__(self, storage: FileStorageManager):
        self.storage = storage
        self._cache = {}
        self._cache_time = None
    
    def _is_cache_valid(self) -> bool:
        """Kesh yaroqliligini tekshirish"""
        if not self._cache_time:
            return False
        return (datetime.now() - self._cache_time).total_seconds() < 300  # 5 daqiqa
    
    async def load_plans(self) -> tuple:
        """Planlarni yuklash (kesh bilan)"""
        if self._is_cache_valid():
            return (
                self._cache.get("seller_settings", {}),
                self._cache.get("default_settings", {}),
                self._cache.get("bonus_settings", {})
            )
        
        try:
            plans_data = await self.storage.load_json(self.storage.plans_file, {})
            
            if plans_data:
                self._cache = plans_data
                self._cache_time = datetime.now()
                
                return (
                    plans_data.get("seller_settings", {}),
                    plans_data.get("default_settings", self._get_default_settings()),
                    plans_data.get("bonus_settings", self._get_default_bonus_settings())
                )
            else:
                logger.info("Plans fayli bo'sh, standart qiymatlar ishlatiladi")
                return self._get_default_data()
                
        except Exception as e:
            logger.error(f"Plans faylini yuklashda xato: {e}")
            return self._get_default_data()
    
    def _get_default_settings(self) -> dict:
        """Standart sozlamalar"""
        return {
            "default_plan": 8000000,
            "default_customer_price": 60000,
            "default_commission_rate": 8.0,
            "default_plan_bonus": 1000000
        }
    
    def _get_default_bonus_settings(self) -> dict:
        """Standart bonus sozlamalari"""
        return {
            "plan_completion_bonus": True,
            "over_plan_bonus_rate": 0.1,
            "min_plan_completion": 100.0
        }
    
    def _get_default_data(self) -> tuple:
        """Standart ma'lumotlar"""
        return {}, self._get_default_settings(), self._get_default_bonus_settings()
    
    async def save_plans(self, seller_settings: dict, default_settings: dict, bonus_settings: dict) -> bool:
        """Planlarni saqlash"""
        try:
            plans_data = {
                "seller_settings": seller_settings,
                "default_settings": default_settings,
                "bonus_settings": bonus_settings,
                "last_updated": datetime.now(TIMEZONE).isoformat(),
                "version": "2.0"
            }
            
            success = await self.storage.save_json(self.storage.plans_file, plans_data)
            
            if success:
                # Keshni yangilash
                self._cache = plans_data
                self._cache_time = datetime.now()
                logger.info("Planlar muvaffaqiyatli saqlandi")
            
            return success
            
        except Exception as e:
            logger.error(f"Planlarni saqlashda xato: {e}")
            return False
    
    async def get_seller_settings(self, seller_id: str) -> dict:
        """Sotuvchi sozlamalarini olish"""
        seller_settings, default_settings, _ = await self.load_plans()
        
        if seller_id in seller_settings:
            # Default qiymatlar bilan birlashtirish
            result = default_settings.copy()
            result.update(seller_settings[seller_id])
            return {
                "monthly_plan": result.get("monthly_plan", default_settings["default_plan"]),
                "customer_price": result.get("customer_price", default_settings["default_customer_price"]),
                "commission_rate": result.get("commission_rate", default_settings["default_commission_rate"]),
                "plan_bonus": result.get("plan_bonus", default_settings["default_plan_bonus"])
            }
        else:
            return {
                "monthly_plan": default_settings["default_plan"],
                "customer_price": default_settings["default_customer_price"],
                "commission_rate": default_settings["default_commission_rate"],
                "plan_bonus": default_settings["default_plan_bonus"]
            }
    
    async def update_seller_plan(self, seller_id: str, **kwargs) -> bool:
        """Sotuvchi planini yangilash"""
        try:
            seller_settings, default_settings, bonus_settings = await self.load_plans()
            
            if seller_id not in seller_settings:
                seller_settings[seller_id] = {}
            
            # Yangi qiymatlarni qo'shish
            for key, value in kwargs.items():
                if key in ["monthly_plan", "customer_price", "commission_rate", "plan_bonus"]:
                    seller_settings[seller_id][key] = value
            
            return await self.save_plans(seller_settings, default_settings, bonus_settings)
        except Exception as e:
            logger.error(f"Sotuvchi planini yangilashda xato: {e}")
            return False

# ===================== UTILITY FUNCTIONS =====================
def validate_seller_data(seller_data: dict) -> bool:
    """Sotuvchi ma'lumotlarini tekshirish"""
    required_fields = ['id', 'name']
    for field in required_fields:
        if not seller_data.get(field):
            return False
    
    # Raqamli maydonlarni tekshirish
    numeric_fields = ['sales_amount', 'sales_count']
    for field in numeric_fields:
        value = seller_data.get(field, 0)
        if not isinstance(value, (int, float)) or value < 0:
            return False
    
    return True

def sanitize_string(text: str, max_length: int = 100) -> str:
    """Stringni tozalash va uzunligini cheklash"""
    if not isinstance(text, str):
        return str(text)[:max_length]
    return text.strip()[:max_length]

def generate_progress_bar(completion_percent: float, length: int = 10) -> str:
    """Xavfsiz progress bar yaratish"""
    completion_percent = max(0, min(completion_percent, 999))
    
    filled = int(completion_percent / 100 * length)
    empty = max(0, length - filled)
    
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

def split_message(text: str, max_length: int = 4000) -> List[str]:
    """Uzun xabarlarni xavfsiz bo'lib yuborish"""
    if len(text) <= max_length:
        return [text]
    
    messages = []
    lines = text.split('\n')
    current_message = ""
    
    for line in lines:
        test_message = current_message + line + '\n'
        if len(test_message) <= max_length:
            current_message = test_message
        else:
            if current_message:
                messages.append(current_message.strip())
            
            # Agar bitta qator juda uzun bo'lsa
            if len(line) > max_length:
                words = line.split(' ')
                temp_line = ""
                for word in words:
                    if len(temp_line + word + ' ') <= max_length:
                        temp_line += word + ' '
                    else:
                        if temp_line:
                            messages.append(temp_line.strip())
                        temp_line = word + ' '
                current_message = temp_line + '\n'
            else:
                current_message = line + '\n'
    
    if current_message:
        messages.append(current_message.strip())
    
    return messages

# ===================== COMMISSION CALCULATOR =====================
class CommissionCalculator:
    """Komissiya hisoblagichi"""
    
    def __init__(self, plans_manager: PlansManager):
        self.plans_manager = plans_manager
    
    async def calculate_seller_commission_with_bonus(self, sales_count: int, sales_amount: float, seller_id: str) -> dict:
        """Sotuvchi komissiyasi va bonusini hisoblash"""
        try:
            # Qiymatlarni tekshirish
            sales_count = max(0, int(sales_count or 0))
            sales_amount = max(0, float(sales_amount or 0))
            
            seller_settings = await self.plans_manager.get_seller_settings(seller_id)
            
            customer_price = seller_settings["customer_price"]
            commission_rate = seller_settings["commission_rate"]
            monthly_plan = seller_settings["monthly_plan"]
            plan_bonus = seller_settings["plan_bonus"]
            
            # Mijoz xarajati
            customer_cost = sales_count * customer_price
            
            # Sof foyda
            net_profit = max(0, sales_amount - customer_cost)
            
            # Komissiya hisoblash
            commission_amount = max(0, net_profit * (commission_rate / 100))
            
            # Plan bajarilishi
            plan_completion = (sales_amount / monthly_plan * 100) if monthly_plan > 0 else 0
            
            # Bonus hisoblash
            bonus_amount = plan_bonus if plan_completion >= 100 else 0
            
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
                "plan_completion": round(plan_completion, 1),
                "plan_bonus": plan_bonus,
                "bonus_amount": bonus_amount,
                "total_salary": total_salary,
                "plan_difference": sales_amount - monthly_plan
            }
            
        except Exception as e:
            logger.error(f"Komissiya hisoblashda xato: {e}")
            return self._get_empty_commission_data()
    
    def _get_empty_commission_data(self) -> dict:
        """Bo'sh komissiya ma'lumoti"""
        return {
            "sales_count": 0,
            "sales_amount": 0,
            "customer_price": 60000,
            "customer_cost": 0,
            "net_profit": 0,
            "commission_rate": 8.0,
            "commission_amount": 0,
            "monthly_plan": 8000000,
            "plan_completion": 0.0,
            "plan_bonus": 1000000,
            "bonus_amount": 0,
            "total_salary": 0,
            "plan_difference": -8000000
        }

# ===================== BILLZ API CLIENT =====================
class BillzAPI:
    """Optimizatsiya qilingan BILLZ API mijozi"""
    
    def __init__(self, storage: FileStorageManager):
        self.access_token = None
        self.token_expires = None
        self.storage = storage
        self.session = None
        self.request_count = 0
        self.last_request = datetime.now()
        
    async def __aenter__(self):
        """Async context manager enter"""
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=config.request_timeout),
            headers={"User-Agent": "BILLZ-TG-Bot/2.0"}
        )
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit"""
        if self.session:
            await self.session.close()
    
    async def _rate_limit(self):
        """Rate limiting - sekundiga max 5 request"""
        current_time = datetime.now()
        time_diff = (current_time - self.last_request).total_seconds()
        
        if time_diff < 0.2:  # 200ms minimal interval
            await asyncio.sleep(0.2 - time_diff)
        
        self.last_request = datetime.now()
        self.request_count += 1
    
    async def _make_request(self, method: str, url: str, **kwargs) -> Optional[dict]:
        """HTTP so'rov yuborish (retry bilan)"""
        await self._rate_limit()
        
        for attempt in range(config.max_retries):
            try:
                async with getattr(self.session, method.lower())(url, **kwargs) as response:
                    if response.status == 200:
                        return await response.json()
                    elif response.status == 401:
                        logger.warning("Token muddati tugagan, qayta autentifikatsiya")
                        if await self.authenticate():
                            # Token yangilandi, so'rovni qayta yuborish
                            headers = kwargs.get('headers', {})
                            headers['Authorization'] = f"Bearer {self.access_token}"
                            kwargs['headers'] = headers
                            continue
                        else:
                            logger.error("Qayta autentifikatsiya muvaffaqiyatsiz")
                            return None
                    else:
                        response_text = await response.text()
                        logger.error(f"API xato: {response.status} - {response_text}")
                        
                        if attempt < config.max_retries - 1:
                            await asyncio.sleep(2 ** attempt)  # Exponential backoff
                            continue
                        return None
                        
            except asyncio.TimeoutError:
                logger.error(f"Timeout xato (attempt {attempt + 1})")
                if attempt < config.max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
                    continue
                return None
            except aiohttp.ClientError as e:
                logger.error(f"Tarmoq xato: {e} (attempt {attempt + 1})")
                if attempt < config.max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
                    continue
                return None
            except Exception as e:
                logger.error(f"Noma'lum xato: {e}")
                return None
        
        return None
    
    async def authenticate(self) -> bool:
        """BILLZ API ga autentifikatsiya"""
        if not self.session:
            return False
            
        try:
            url = f"{config.billz_api_url}/v1/auth/login"
            payload = {"secret_token": config.billz_secret_token}
            headers = {
                "accept": "application/json",
                "Content-Type": "application/json"
            }
            
            data = await self._make_request('post', url, json=payload, headers=headers)
            
            if data and 'data' in data and 'access_token' in data['data']:
                self.access_token = data['data']['access_token']
                self.token_expires = datetime.now() + timedelta(days=14)
                logger.info("BILLZ API ga muvaffaqiyatli ulandi")
                return True
            else:
                logger.error("Autentifikatsiya javobi noto'g'ri formatda")
                return False
                
        except Exception as e:
            logger.error(f"Autentifikatsiya xatosi: {e}")
            return False
    
    async def ensure_authenticated(self) -> bool:
        """Token holatini tekshirish va yangilash"""
        if not self.access_token or (self.token_expires and datetime.now() >= self.token_expires):
            return await self.authenticate()
        return True
    
    async def get_shop_list(self) -> List[dict]:
        """Do'konlar ro'yxatini olish (kesh bilan)"""
        cache_key = "shop_list"
        cached_data = await self.storage.get_cache(cache_key)
        
        if cached_data:
            return cached_data
        
        if not await self.ensure_authenticated():
            return []
        
        try:
            url = f"{config.billz_api_url}/v1/shop"
            params = {"limit": 100, "only_allowed": "true"}
            headers = {
                "Authorization": f"Bearer {self.access_token}",
                "accept": "application/json"
            }
            
            data = await self._make_request('get', url, params=params, headers=headers)
            
            if data:
                shops = data.get("shops", [])
                # Keshga saqlash
                await self.storage.save_cache(cache_key, shops, ttl=3600)  # 1 soat
                logger.info(f"{len(shops)} ta do'kon topildi")
                return shops
            else:
                logger.error("Do'konlar ma'lumoti bo'sh")
                return []
                
        except Exception as e:
            logger.error(f"Do'konlar ro'yxatini olishda xato: {e}")
            return []
    
    async def get_daily_sales(self, date: str = None, shop_id: str = None) -> Optional[dict]:
        """Kunlik savdo ma'lumotlari (optimizatsiya qilingan)"""
        if not date:
            date = datetime.now(TIMEZONE).strftime("%Y-%m-%d")
        
        # Kesh kaliti
        cache_key = f"daily_sales_{date}_{shop_id or 'all'}"
        cached_data = await self.storage.get_cache(cache_key)
        
        if cached_data:
            return cached_data
        
        if not await self.ensure_authenticated():
            return None
        
        try:
            # Do'kon ID larini olish
            if not shop_id:
                shops = await self.get_shop_list()
                if not shops:
                    return None
                shop_ids_str = ','.join([shop['id'] for shop in shops])
            else:
                shop_ids_str = shop_id
            
            url = f"{config.billz_api_url}/v1/transaction-report-table"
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
            
            data = await self._make_request('get', url, params=params, headers=headers)
            
            if not data:
                return None
            
            # Ma'lumotlarni qayta ishlash
            result = await self._process_daily_sales_data(data, date)
            
            # Keshga saqlash (bugungi kun uchun qisqa muddat)
            cache_ttl = 300 if date == datetime.now(TIMEZONE).strftime("%Y-%m-%d") else 3600
            await self.storage.save_cache(cache_key, result, ttl=cache_ttl)
            
            return result
            
        except Exception as e:
            logger.error(f"Kunlik ma'lumotlarda xato: {e}")
            return None
    
    async def _process_daily_sales_data(self, data: dict, date: str) -> dict:
        """Kunlik savdo ma'lumotlarini qayta ishlash"""
        transactions = data.get("rows", [])
        
        # Ma'lumotlar tuzilmasi
        shops_data = {}
        sellers_data = {}
        total_sales = 0
        total_transactions = 0
        total_customers = set()
        
        for transaction in transactions:
            # Ma'lumotlarni tekshirish va tozalash
            seller_ids = transaction.get("seller_ids", [])
            seller_names = transaction.get("seller_names", [])
            shop_name = sanitize_string(transaction.get("shop_name", ""))
            shop_id_trans = transaction.get("shop_id", "")
            customer_id = transaction.get("customer_id", "")
            
            # Summani hisoblash
            total_price = float(transaction.get("total_price", 0)) if transaction.get("total_price") else 0
            gross_sales = float(transaction.get("gross_sales", 0)) if transaction.get("gross_sales") else 0
            order_type = str(transaction.get("order_type", "")).lower()
            returned_measurement = float(transaction.get("returned_measurement_value", 0)) if transaction.get("returned_measurement_value") else 0
            
            amount = total_price if total_price != 0 else gross_sales
            
            # Qaytarilgan tovarlarni filtrlash
            is_return = (
                "возврат" in order_type or
                "return" in order_type or
                returned_measurement > 0 or
                amount < 0
            )
            
            if not is_return and amount > 0:
                # Umumiy statistika
                total_sales += amount
                total_transactions += 1
                if customer_id:
                    total_customers.add(customer_id)
                
                # Filial statistikasi
                if shop_name not in shops_data:
                    shops_data[shop_name] = {
                        "shop_id": shop_id_trans,
                        "sales_amount": 0,
                        "transactions_count": 0,
                        "customers_count": set()
                    }
                
                shops_data[shop_name]["sales_amount"] += amount
                shops_data[shop_name]["transactions_count"] += 1
                if customer_id:
                    shops_data[shop_name]["customers_count"].add(customer_id)
                
                # Sotuvchilar statistikasi
                for i, seller_id in enumerate(seller_ids):
                    seller_name = sanitize_string(seller_names[i] if i < len(seller_names) else "Noma'lum")
                    
                    if seller_id not in sellers_data:
                        sellers_data[seller_id] = {
                            "id": seller_id,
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
            "total_customers": len(total_customers),
            "shops": list(shops_data.values()),
            "sellers": list(sellers_data.values())
        }
    
    async def get_monthly_sellers_stats(self, year: int = None, month: int = None, shop_id: str = None) -> Optional[dict]:
        """Oylik sotuvchilar statistikasi (optimizatsiya qilingan)"""
        if not year:
            year = datetime.now(TIMEZONE).year
        if not month:
            month = datetime.now(TIMEZONE).month
        
        # Kesh kaliti
        cache_key = f"monthly_stats_{year}_{month:02d}_{shop_id or 'all'}"
        cached_data = await self.storage.get_cache(cache_key)
        
        if cached_data:
            return cached_data
        
        if not await self.ensure_authenticated():
            return None
        
        # Sana oralig'ini hisoblash
        start_date = datetime(year, month, 1).strftime("%Y-%m-%d")
        
        if month == 12:
            next_month = datetime(year + 1, 1, 1)
        else:
            next_month = datetime(year, month + 1, 1)
        
        end_date = (next_month - timedelta(days=1)).strftime("%Y-%m-%d")
        year_month = f"{year}-{month:02d}"
        
        try:
            # Do'kon ID larini olish
            if not shop_id:
                shops = await self.get_shop_list()
                if not shops:
                    return None
                shop_ids_str = ','.join([shop['id'] for shop in shops])
            else:
                shop_ids_str = shop_id
            
            url = f"{config.billz_api_url}/v1/transaction-report-table"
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
            
            data = await self._make_request('get', url, params=params, headers=headers)
            
            if not data:
                return None
            
            # Ma'lumotlarni qayta ishlash
            result = await self._process_monthly_sales_data(data, year_month, start_date, end_date)
            
            # Keshga saqlash (joriy oy uchun qisqa muddat)
            current_month = datetime.now(TIMEZONE).strftime("%Y-%m")
            cache_ttl = 600 if year_month == current_month else 3600  # 10 min vs 1 soat
            await self.storage.save_cache(cache_key, result, ttl=cache_ttl)
            
            return result
            
        except Exception as e:
            logger.error(f"Oylik statistika xatosi: {e}")
            return None
    
    async def _process_monthly_sales_data(self, data: dict, year_month: str, start_date: str, end_date: str) -> dict:
        """Oylik savdo ma'lumotlarini qayta ishlash"""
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
            shop_name = sanitize_string(transaction.get("shop_name", ""))
            shop_id_trans = transaction.get("shop_id", "")
            
            # Summani hisoblash
            total_price = float(transaction.get("total_price", 0)) if transaction.get("total_price") else 0
            gross_sales = float(transaction.get("gross_sales", 0)) if transaction.get("gross_sales") else 0
            order_type = str(transaction.get("order_type", "")).lower()
            returned_measurement = float(transaction.get("returned_measurement_value", 0)) if transaction.get("returned_measurement_value") else 0
            
            amount = total_price if total_price != 0 else gross_sales
            
            # Qaytarilgan tovarlarni filtrlash
            is_return = (
                "возврат" in order_type or
                "return" in order_type or
                returned_measurement > 0 or
                amount < 0
            )
            
            if not is_return and amount > 0:
                for i, seller_id in enumerate(seller_ids):
                    seller_name = sanitize_string(seller_names[i] if i < len(seller_names) else "Noma'lum")
                    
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
    
    async def get_high_discount_transactions(self, date: str = None, min_discount: float = 10) -> Optional[dict]:
        """Yuqori chegirma tranzaksiyalari"""
        if not date:
            date = datetime.now(TIMEZONE).strftime("%Y-%m-%d")
        
        cache_key = f"high_discounts_{date}_{min_discount}"
        cached_data = await self.storage.get_cache(cache_key)
        
        if cached_data:
            return cached_data
        
        if not await self.ensure_authenticated():
            return None
        
        try:
            shops = await self.get_shop_list()
            if not shops:
                return None
            
            shop_ids_str = ','.join([shop['id'] for shop in shops])
            
            url = f"{config.billz_api_url}/v1/transaction-report-table"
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
            
            data = await self._make_request('get', url, params=params, headers=headers)
            
            if not data:
                return None
            
            transactions = data.get("rows", [])
            high_discount_transactions = []
            
            for transaction in transactions:
                discount_percent = float(transaction.get("discount_percent", 0))
                
                if discount_percent >= min_discount:
                    seller_names = transaction.get("seller_names", [])
                    seller_name = sanitize_string(seller_names[0] if seller_names else "Noma'lum")
                    
                    # Vaqtni formatlash
                    created_time = ""
                    if transaction.get("created_at"):
                        try:
                            dt = datetime.fromisoformat(transaction["created_at"].replace('Z', '+00:00'))
                            created_time = dt.strftime("%H:%M")
                        except:
                            created_time = "N/A"
                    
                    # Mahsulotlar ro'yxati
                    products = transaction.get("product_names", [])
                    products_str = ", ".join(products[:2])
                    if len(products) > 2:
                        products_str += "..."
                    
                    high_discount_transactions.append({
                        "id": transaction.get("id", ""),
                        "discount_percent": round(discount_percent, 1),
                        "seller_name": seller_name,
                        "shop_name": sanitize_string(transaction.get("shop_name", "")),
                        "created_at": created_time,
                        "customer_id": transaction.get("customer_id", ""),
                        "total_price": float(transaction.get("total_price", 0)),
                        "products": products_str
                    })
            
            high_discount_transactions.sort(key=lambda x: x["discount_percent"], reverse=True)
            
            result = {
                "date": date,
                "transactions": high_discount_transactions,
                "total_count": len(high_discount_transactions)
            }
            
            # Keshga saqlash
            await self.storage.save_cache(cache_key, result, ttl=1800)  # 30 daqiqa
            
            return result
            
        except Exception as e:
            logger.error(f"Chegirma ma'lumotlarida xato: {e}")
            return None

# ===================== GLOBAL INSTANCES =====================
storage_manager = FileStorageManager()
user_manager = UserManager(storage_manager)
plans_manager = PlansManager(storage_manager)
commission_calculator = CommissionCalculator(plans_manager)
processed_start_commands = set()

# Bot va Dispatcher
bot = Bot(token=config.telegram_bot_token)
dp = Dispatcher()

# ===================== COMMAND HANDLERS =====================

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    """Start komandasi (optimizatsiya qilingan)"""
    user_id = message.from_user.id
    user_name = sanitize_string(message.from_user.first_name or "Foydalanuvchi")
    
    # Takroriy start komandalarini oldini olish
    command_key = f"{user_id}_{message.message_id}"
    if command_key in processed_start_commands:
        return
    
    processed_start_commands.add(command_key)
    
    # Kesh tozalash (1000 dan oshsa)
    if len(processed_start_commands) > 1000:
        processed_start_commands.clear()
        logger.info("Start commands keshi tozalandi")
    
    # Ruxsat tekshirish
    if not await user_manager.is_user_authorized(user_id):
        await message.answer(
            "❌ Kechirasiz, sizda ushbu botdan foydalanish huquqi yo'q.\n\n"
            f"📋 Sizning ID: `{user_id}`\n"
            f"👤 Ism: {user_name}\n\n"
            "📞 Admin bilan bog'lanib, ID ingizni ruxsat berilganlar ro'yxatiga qo'shishni so'rang.",
            parse_mode='Markdown'
        )
        return
    
    # Menyuni ko'rsatish
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Kunlik savdo", callback_data="daily_sales")],
        [InlineKeyboardButton(text="💰 Oylik hisoblash", callback_data="monthly_commission")],
        [InlineKeyboardButton(text="🏆 Top sotuvchilar", callback_data="top_sellers")],
        [InlineKeyboardButton(text="🔻 10%+ skidka", callback_data="high_discounts")],
        [InlineKeyboardButton(text="🎂 Tug'ilgan kunlar", callback_data="birthdays")]
    ])
    
    await message.answer(
        f"👋 Assalomu alaykum, {user_name}!\n\n"
        "📊 BILLZ HISOBOT BOTI v2.0\n\n"
        "Tanlang:",
        reply_markup=keyboard
    )

# ===================== CALLBACK HANDLERS =====================

@dp.callback_query(lambda c: c.data == "daily_sales")
async def show_daily_sales(callback: types.CallbackQuery):
    """Kunlik savdo hisoboti"""
    await callback.answer()
    
    if not await user_manager.is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("📊 Kunlik savdo ma'lumotlari yuklanmoqda...")
    
    try:
        async with BillzAPI(storage_manager) as api:
            daily_data = await api.get_daily_sales()
            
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
                )
                
                # O'rtacha chek
                if daily_data['total_transactions'] > 0:
                    avg_check = daily_data['total_sales'] / daily_data['total_transactions']
                    message += f"📊 O'rtacha chek: {avg_check:,.0f} so'm\n\n"
                
                # Filiallar bo'yicha
                if daily_data.get('shops'):
                    message += "🏪 FILIALLAR BO'YICHA:\n"
                    for i, shop in enumerate(daily_data['shops'][:10], 1):
                        avg_check = shop['sales_amount'] / max(shop['transactions_count'], 1)
                        shop_name = shop.get('shop_name', 'Nomalum filial')
                        message += (
                            f"{i}. {shop_name}\n"
                            f"   💰 {shop['sales_amount']:,.0f} so'm\n"
                            f"   🛒 {shop['transactions_count']} ta | 👥 {shop['customers_count']} mijoz\n"
                            f"   📊 O'rtacha: {avg_check:,.0f} so'm\n\n"
                        )
                
                keyboard = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🏆 Top sotuvchilar", callback_data="daily_top_sellers")],
                    [InlineKeyboardButton(text="📈 Hozirgi hafta", callback_data="weekly_sales")],
                    [InlineKeyboardButton(text="📊 Oylik", callback_data="monthly_sales")],
                    [InlineKeyboardButton(text="🔄 Yangilash", callback_data="daily_sales")],
                    [InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="back_to_menu")]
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
                await callback.message.answer("❌ Kunlik ma'lumotlar topilmadi yoki API xatosi")
                
    except Exception as e:
        await loading_message.delete()
        logger.error(f"Kunlik savdoda xato: {e}")
        await callback.message.answer("❌ Xatolik yuz berdi. Iltimos, qayta urinib ko'ring.")

@dp.callback_query(lambda c: c.data == "daily_top_sellers")
async def show_daily_top_sellers(callback: types.CallbackQuery):
    """Kunlik top sotuvchilar (alohida)"""
    await callback.answer()
    
    if not await user_manager.is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("🏆 Bugungi top sotuvchilar yuklanmoqda...")
    
    try:
        async with BillzAPI(storage_manager) as api:
            daily_data = await api.get_daily_sales()
            
            if daily_data and daily_data.get('sellers'):
                top_sellers = sorted(daily_data['sellers'], key=lambda x: x['sales_amount'], reverse=True)[:10]
                today_date = datetime.now(TIMEZONE).strftime("%d.%m.%Y")
                
                message = (
                    f"🏆 BUGUNGI TOP SOTUVCHILAR\n"
                    f"📅 Sana: {today_date}\n"
                    f"➖➖➖➖➖➖➖➖➖➖➖\n\n"
                )
                
                for i, seller in enumerate(top_sellers, 1):
                    avg_check = seller['sales_amount'] / max(seller['transactions_count'], 1)
                    seller_shop = seller.get('shop_name', 'Nomalum filial')
                    
                    message += (
                        f"{i}. {seller['name']}\n"
                        f"   🏪 {seller_shop}\n"
                        f"   💰 {seller['sales_amount']:,.0f} so'm\n"
                        f"   🛒 {seller['transactions_count']} ta | 👥 {seller.get('customers_count', 0)} mijoz\n"
                        f"   📊 O'rtacha: {avg_check:,.0f} so'm\n\n"
                    )
                
                keyboard = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="📊 Kunlik hisobot", callback_data="daily_sales")],
                    [InlineKeyboardButton(text="🏆 Haftalik top", callback_data="top_sellers_weekly")],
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
                await callback.message.answer("❌ Bugun sotuvchilar ma'lumoti topilmadi")
                
    except Exception as e:
        await loading_message.delete()
        logger.error(f"Kunlik top sotuvchilarda xato: {e}")
        await callback.message.answer("❌ Xatolik yuz berdi. Iltimos, qayta urinib ko'ring.")

@dp.callback_query(lambda c: c.data == "weekly_sales")
async def show_weekly_sales(callback: types.CallbackQuery):
    """Haftalik savdo hisoboti"""
    await callback.answer()
    
    if not await user_manager.is_user_authorized(callback.from_user.id):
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
        
        async with BillzAPI(storage_manager) as api:
            for i in range(7):
                date = (today - timedelta(days=i)).strftime("%Y-%m-%d")
                daily_data = await api.get_daily_sales(date)
                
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
        logger.error(f"Haftalik savdoda xato: {e}")
        await callback.message.answer("❌ Xatolik yuz berdi. Iltimos, qayta urinib ko'ring.")

@dp.callback_query(lambda c: c.data == "monthly_sales")
async def show_monthly_sales(callback: types.CallbackQuery):
    """Oylik savdo hisoboti"""
    await callback.answer()
    
    if not await user_manager.is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("📊 Oylik ma'lumotlar yuklanmoqda...")
    
    try:
        async with BillzAPI(storage_manager) as api:
            monthly_data = await api.get_monthly_sellers_stats()
            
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
                    seller_shop = seller.get('shop_name', 'Nomalum filial')
                    message += (
                        f"{i}. {seller['name']}\n"
                        f"   🏪 {seller_shop}\n"
                        f"   💰 {seller['sales_amount']:,.0f} so'm\n"
                        f"   🛒 {seller['sales_count']} ta\n"
                        f"   📊 O'rtacha: {avg_transaction:,.0f} so'm\n\n"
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
        logger.error(f"Oylik savdoda xato: {e}")
        await callback.message.answer("❌ Xatolik yuz berdi. Iltimos, qayta urinib ko'ring.")

@dp.callback_query(lambda c: c.data == "monthly_commission")
async def show_monthly_commission(callback: types.CallbackQuery):
    """Oylik komissiya hisoboti"""
    await callback.answer()
    
    if not await user_manager.is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("💰 Oylik hisoboti yuklanmoqda...")
    
    try:
        async with BillzAPI(storage_manager) as api:
            monthly_data = await api.get_monthly_sellers_stats()
            
            if monthly_data and monthly_data.get("sellers"):
                sellers = monthly_data["sellers"]
                
                # Umumiy statistika hisoblash
                total_commission = 0
                total_bonus = 0
                total_salary = 0
                plan_achievers = 0
                
                for seller in sellers:
                    commission_info = await commission_calculator.calculate_seller_commission_with_bonus(
                        seller.get('sales_count', 0), 
                        seller.get('sales_amount', 0), 
                        seller.get('id', '')
                    )
                    
                    total_commission += commission_info['commission_amount']
                    total_bonus += commission_info['bonus_amount']
                    total_salary += commission_info['total_salary']
                    
                    if commission_info['plan_completion'] >= 100:
                        plan_achievers += 1
                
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
                    commission_info = await commission_calculator.calculate_seller_commission_with_bonus(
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
                        f"{i}. {status_emoji} {seller.get('name', 'Nomalum')}\n"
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
        logger.error(f"Oylik komissiyada xato: {e}")
        await callback.message.answer("❌ Xatolik yuz berdi. Iltimos, qayta urinib ko'ring.")

@dp.callback_query(lambda c: c.data == "high_discounts")
async def show_high_discounts(callback: types.CallbackQuery):
    """10%+ chegirma tranzaksiyalari"""
    await callback.answer()
    
    if not await user_manager.is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("🔻 10%+ chegirma tranzaksiyalari yuklanmoqda...")
    
    try:
        async with BillzAPI(storage_manager) as api:
            discount_data = await api.get_high_discount_transactions()
            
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
                    message += (
                        f"{i}. 🔻 {transaction['discount_percent']:.1f}% chegirma\n"
                        f"   💰 {transaction['total_price']:,.0f} so'm\n"
                        f"   👤 {transaction['seller_name']}\n"
                        f"   🏪 {transaction['shop_name']}\n"
                        f"   ⏰ {transaction['created_at']}\n"
                        f"   🛍️ {transaction['products']}\n\n"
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
        logger.error(f"Chegirma ma'lumotlarida xato: {e}")
        await callback.message.answer("❌ Xatolik yuz berdi. Iltimos, qayta urinib ko'ring.")

@dp.callback_query(lambda c: c.data == "top_sellers")
async def show_top_sellers(callback: types.CallbackQuery):
    """Top sotuvchilar menyusi"""
    await callback.answer()
    
    if not await user_manager.is_user_authorized(callback.from_user.id):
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

@dp.callback_query(lambda c: c.data.startswith("detailed_list_"))
async def show_detailed_list(callback: types.CallbackQuery):
    """Batafsil sotuvchilar ro'yxati"""
    await callback.answer()
    
    if not await user_manager.is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    page = int(callback.data.split("_")[-1])
    sellers_per_page = 6
    
    loading_message = await callback.message.answer("📋 Batafsil ro'yxat yuklanmoqda...")
    
    try:
        async with BillzAPI(storage_manager) as api:
            monthly_data = await api.get_monthly_sellers_stats()
            
            if monthly_data and monthly_data.get("sellers"):
                sellers = monthly_data["sellers"]
                total_pages = (len(sellers) + sellers_per_page - 1) // sellers_per_page
                
                start_idx = (page - 1) * sellers_per_page
                end_idx = start_idx + sellers_per_page
                page_sellers = sellers[start_idx:end_idx]
                
                message = (
                    f"📋 BATAFSIL RO'YXAT (Sahifa {page}/{total_pages})\n"
                    f"📅 Oy: {monthly_data['year_month']}\n"
                    f"➖➖➖➖➖➖➖➖➖➖➖\n"
                )
                
                for i, seller in enumerate(page_sellers, start_idx + 1):
                    commission_info = await commission_calculator.calculate_seller_commission_with_bonus(
                        seller.get('sales_count', 0), 
                        seller.get('sales_amount', 0), 
                        seller.get('id', '')
                    )
                    
                    completion = commission_info['plan_completion']
                    status_emoji = "🏆" if completion >= 100 else "📈"
                    progress_bar = generate_progress_bar(completion, 8)
                    
                    message += (
                        f"\n{i}. {status_emoji} {seller.get('name', 'Nomalum')}\n"
                        f"   🏪 {seller.get('shop_name', 'Nomalum')}\n"
                        f"   📊 {seller.get('sales_amount', 0):,.0f} / {commission_info['monthly_plan']:,.0f}\n"
                        f"   📈 {progress_bar}\n"
                        f"   🛒 {seller.get('sales_count', 0):,} × {commission_info['customer_price']:,.0f}\n"
                        f"   💰 Mijoz xarajati: {commission_info['customer_cost']:,.0f}\n"
                        f"   💵 Sof foyda: {commission_info['net_profit']:,.0f}\n"
                        f"   🎯 Komissiya ({commission_info['commission_rate']}%): {commission_info['commission_amount']:,.0f}\n"
                    )
                    
                    if commission_info['bonus_amount'] > 0:
                        message += f"   🎁 + Plan bonusi: {commission_info['bonus_amount']:,.0f}\n"
                        message += f"   💎 JAMI MAOSH: {commission_info['total_salary']:,.0f} so'm\n"
                    else:
                        message += f"   💼 JAMI MAOSH: {commission_info['total_salary']:,.0f} so'm\n"
                    
                    # Plan farqini ko'rsatish
                    plan_diff = commission_info['plan_difference']
                    if plan_diff > 0:
                        message += f"   📈 Plan ustida: +{plan_diff:,.0f} so'm\n"
                    else:
                        message += f"   📉 Plangacha: {abs(plan_diff):,.0f} so'm\n"
                
                # Sahifalash tugmalari
                keyboard_buttons = []
                nav_buttons = []
                
                if page > 1:
                    nav_buttons.append(InlineKeyboardButton(text="◀️ Oldingi", callback_data=f"detailed_list_{page-1}"))
                
                nav_buttons.append(InlineKeyboardButton(text=f"{page}/{total_pages}", callback_data="current_page"))
                
                if page < total_pages:
                    nav_buttons.append(InlineKeyboardButton(text="Keyingi ▶️", callback_data=f"detailed_list_{page+1}"))
                
                if nav_buttons:
                    keyboard_buttons.append(nav_buttons)
                
                keyboard_buttons.append([InlineKeyboardButton(text="🔙 Asosiy hisobot", callback_data="monthly_commission")])
                keyboard_buttons.append([InlineKeyboardButton(text="🏠 Bosh menyu", callback_data="back_to_menu")])
                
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
                await callback.message.answer("❌ Ma'lumot topilmadi")
                
    except Exception as e:
        await loading_message.delete()
        logger.error(f"Batafsil ro'yxatda xato: {e}")
        await callback.message.answer("❌ Xatolik yuz berdi. Iltimos, qayta urinib ko'ring.")

@dp.callback_query(lambda c: c.data == "previous_month_commission")
async def show_previous_month_commission(callback: types.CallbackQuery):
    """O'tgan oy komissiyasi"""
    await callback.answer()
    
    if not await user_manager.is_user_authorized(callback.from_user.id):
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
        
        async with BillzAPI(storage_manager) as api:
            monthly_data = await api.get_monthly_sellers_stats(prev_year, prev_month)
            
            if monthly_data and monthly_data.get("sellers"):
                sellers = monthly_data["sellers"]
                
                total_commission = 0
                total_bonus = 0
                total_salary = 0
                plan_achievers = 0
                
                for seller in sellers:
                    commission_info = await commission_calculator.calculate_seller_commission_with_bonus(
                        seller.get('sales_count', 0), 
                        seller.get('sales_amount', 0), 
                        seller.get('id', '')
                    )
                    
                    total_commission += commission_info['commission_amount']
                    total_bonus += commission_info['bonus_amount']
                    total_salary += commission_info['total_salary']
                    
                    if commission_info['plan_completion'] >= 100:
                        plan_achievers += 1
                
                message = (
                    f"📅 O'tgan oy: {monthly_data['year_month']}\n"
                    f"💰 OYLIK MAOSH HISOBOTI\n"
                    f"➖➖➖➖➖➖➖➖➖➖➖\n"
                    f"📊 UMUMIY NATIJALAR:\n"
                    f"👥 Sotuvchilar: {len(sellers)} ta\n"
                    f"🏆 Plan bajarganlar: {plan_achievers} ta ({plan_achievers/len(sellers)*100:.1f}%)\n"
                    f"💰 Jami savdo: {sum(s.get('sales_amount', 0) for s in sellers):,.0f} so'm\n"
                    f"🎯 Jami komissiya: {total_commission:,.0f} so'm\n"
                    f"🎁 Jami bonus: {total_bonus:,.0f} so'm\n"
                    f"💎 JAMI MAOSH FONDI: {total_salary:,.0f} so'm\n\n"
                    f"🏆 TOP 10 SOTUVCHI:\n"
                )
                
                for i, seller in enumerate(sellers[:10], 1):
                    commission_info = await commission_calculator.calculate_seller_commission_with_bonus(
                        seller.get('sales_count', 0), 
                        seller.get('sales_amount', 0), 
                        seller.get('id', '')
                    )
                    
                    completion = commission_info['plan_completion']
                    status_emoji = "🏆" if completion >= 100 else "📈"
                    
                    message += (
                        f"{i}. {status_emoji} {seller.get('name', 'Nomalum')}\n"
                        f"   💰 {seller.get('sales_amount', 0):,.0f} so'm ({completion:.1f}%)\n"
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
        logger.error(f"O'tgan oy komissiyasida xato: {e}")
        await callback.message.answer("❌ Xatolik yuz berdi. Iltimos, qayta urinib ko'ring.")

@dp.callback_query(lambda c: c.data == "current_page")
async def current_page(callback: types.CallbackQuery):
    """Joriy sahifa - hech narsa qilmaydi"""
    await callback.answer("Joriy sahifa", show_alert=False)

@dp.callback_query(lambda c: c.data == "top_sellers_daily")
async def show_top_sellers_daily(callback: types.CallbackQuery):
    """Kunlik top sotuvchilar"""
    await callback.answer()
    
    if not await user_manager.is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("🏆 Kunlik top sotuvchilar yuklanmoqda...")
    
    try:
        async with BillzAPI(storage_manager) as api:
            daily_data = await api.get_daily_sales()
            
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
        logger.error(f"Kunlik top sotuvchilarda xato: {e}")
        await callback.message.answer("❌ Xatolik yuz berdi. Iltimos, qayta urinib ko'ring.")

@dp.callback_query(lambda c: c.data == "top_sellers_monthly")
async def show_top_sellers_monthly(callback: types.CallbackQuery):
    """Oylik top sotuvchilar"""
    await callback.answer()
    
    if not await user_manager.is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    loading_message = await callback.message.answer("🏆 Oylik top sotuvchilar yuklanmoqda...")
    
    try:
        async with BillzAPI(storage_manager) as api:
            monthly_data = await api.get_monthly_sellers_stats()
            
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
        logger.error(f"Oylik top sotuvchilarda xato: {e}")
        await callback.message.answer("❌ Xatolik yuz berdi. Iltimos, qayta urinib ko'ring.")

@dp.callback_query(lambda c: c.data == "birthdays")
async def show_birthdays(callback: types.CallbackQuery):
    """Tug'ilgan kunlar (placeholder)"""
    await callback.answer()
    
    if not await user_manager.is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    await callback.message.answer(
        "🎂 TUG'ILGAN KUNLAR\n\n"
        "Bu funksiya hozircha ishlab chiqilmoqda...",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🏠 Bosh menyu", callback_data="back_to_menu")]
        ])
    )

@dp.callback_query(lambda c: c.data == "back_to_menu")
async def back_to_menu(callback: types.CallbackQuery):
    """Bosh menyuga qaytish"""
    await callback.answer()
    
    if not await user_manager.is_user_authorized(callback.from_user.id):
        await callback.message.answer("❌ Sizga ruxsat berilmagan!")
        return
    
    user_name = sanitize_string(callback.from_user.first_name or "Foydalanuvchi")
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Kunlik savdo", callback_data="daily_sales")],
        [InlineKeyboardButton(text="💰 Oylik hisoblash", callback_data="monthly_commission")],
        [InlineKeyboardButton(text="🏆 Top sotuvchilar", callback_data="top_sellers")],
        [InlineKeyboardButton(text="🔻 10%+ skidka", callback_data="high_discounts")],
        [InlineKeyboardButton(text="🎂 Tug'ilgan kunlar", callback_data="birthdays")]
    ])
    
    await callback.message.answer(
        f"👋 Assalomu alaykum, {user_name}!\n\n"
        "📊 BILLZ HISOBOT BOTI v2.0\n\n"
        "Tanlang:",
        reply_markup=keyboard
    )

# ===================== ADMIN COMMANDS =====================

@dp.message(Command("add_user"))
async def cmd_add_user(message: types.Message):
    """Foydalanuvchi qo'shish (faqat admin uchun)"""
    if message.from_user.id != config.admin_chat_id:
        await message.answer("❌ Bu komanda faqat admin uchun!")
        return
    
    try:
        # /add_user 123456789 formatida
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("❌ Noto'g'ri format! \n\nTo'g'ri format: `/add_user 123456789`", parse_mode='Markdown')
            return
        
        user_id = int(parts[1])
        success = await user_manager.add_user(user_id)
        
        if success:
            await message.answer(f"✅ Foydalanuvchi {user_id} muvaffaqiyatli qo'shildi!")
        else:
            await message.answer("❌ Foydalanuvchi qo'shishda xato!")
            
    except ValueError:
        await message.answer("❌ Noto'g'ri user ID!")
    except Exception as e:
        await message.answer(f"❌ Xato: {e}")

@dp.message(Command("remove_user"))
async def cmd_remove_user(message: types.Message):
    """Foydalanuvchini olib tashlash (faqat admin uchun)"""
    if message.from_user.id != config.admin_chat_id:
        await message.answer("❌ Bu komanda faqat admin uchun!")
        return
    
    try:
        # /remove_user 123456789 formatida
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("❌ Noto'g'ri format! \n\nTo'g'ri format: `/remove_user 123456789`", parse_mode='Markdown')
            return
        
        user_id = int(parts[1])
        success = await user_manager.remove_user(user_id)
        
        if success:
            await message.answer(f"✅ Foydalanuvchi {user_id} muvaffaqiyatli olib tashlandi!")
        else:
            await message.answer("❌ Foydalanuvchi topilmadi yoki xato!")
            
    except ValueError:
        await message.answer("❌ Noto'g'ri user ID!")
    except Exception as e:
        await message.answer(f"❌ Xato: {e}")

@dp.message(Command("list_users"))
async def cmd_list_users(message: types.Message):
    """Ruxsat berilgan foydalanuvchilar ro'yxati (faqat admin uchun)"""
    if message.from_user.id != config.admin_chat_id:
        await message.answer("❌ Bu komanda faqat admin uchun!")
        return
    
    try:
        users = await user_manager.get_authorized_users()
        
        if users:
            message_text = "👥 RUXSAT BERILGAN FOYDALANUVCHILAR:\n\n"
            for i, user_id in enumerate(users, 1):
                message_text += f"{i}. `{user_id}`\n"
            
            message_text += f"\n📊 Jami: {len(users)} ta foydalanuvchi"
            await message.answer(message_text, parse_mode='Markdown')
        else:
            await message.answer("📭 Ruxsat berilgan foydalanuvchilar yo'q")
            
    except Exception as e:
        await message.answer(f"❌ Xato: {e}")

@dp.message(Command("clear_cache"))
async def cmd_clear_cache(message: types.Message):
    """Keshni tozalash (faqat admin uchun)"""
    if message.from_user.id != config.admin_chat_id:
        await message.answer("❌ Bu komanda faqat admin uchun!")
        return
    
    try:
        await storage_manager.clear_expired_cache()
        
        # Kesh faylini to'liq tozalash
        if storage_manager.cache_file.exists():
            storage_manager.cache_file.unlink()
        
        # Memory keshni ham tozalash
        storage_manager._cache.clear()
        storage_manager._cache_times.clear()
        
        await message.answer("✅ Barcha keshlar tozalandi!")
        
    except Exception as e:
        await message.answer(f"❌ Kesh tozalashda xato: {e}")

@dp.message(Command("status"))
async def cmd_status(message: types.Message):
    """Bot holati (faqat admin uchun)"""
    if message.from_user.id != config.admin_chat_id:
        await message.answer("❌ Bu komanda faqat admin uchun!")
        return
    
    try:
        # Foydalanuvchilar soni
        users_count = len(await user_manager.get_authorized_users())
        
        # Kesh fayli hajmi
        cache_size = 0
        if storage_manager.cache_file.exists():
            cache_size = storage_manager.cache_file.stat().st_size / 1024  # KB
        
        # Plans fayli hajmi
        plans_size = 0
        if storage_manager.plans_file.exists():
            plans_size = storage_manager.plans_file.stat().st_size / 1024  # KB
        
        # Memory da kesh elementlari soni
        memory_cache_count = len(storage_manager._cache)
        
        status_text = (
            f"🤖 BOT HOLATI\n"
            f"➖➖➖➖➖➖➖➖➖➖➖\n"
            f"👥 Ruxsat berilgan foydalanuvchilar: {users_count} ta\n"
            f"💾 Kesh fayli: {cache_size:.1f} KB\n"
            f"📊 Plans fayli: {plans_size:.1f} KB\n"
            f"🧠 Memory kesh: {memory_cache_count} element\n"
            f"🕐 Ishga tushgan vaqt: {datetime.now(TIMEZONE).strftime('%d.%m.%Y %H:%M')}\n"
            f"🌐 Timezone: {config.timezone}\n"
            f"📡 API URL: {config.billz_api_url}\n"
        )
        
        await message.answer(status_text)
        
    except Exception as e:
        await message.answer(f"❌ Status olishda xato: {e}")

# ===================== ERROR HANDLER =====================

@dp.message()
async def handle_unauthorized(message: types.Message):
    """Ruxsatsiz foydalanuvchilar uchun"""
    user_id = message.from_user.id
    user_name = sanitize_string(message.from_user.first_name or "Unknown")
    
    if not await user_manager.is_user_authorized(user_id):
        await message.answer(
            "❌ Kechirasiz, sizda ushbu botdan foydalanish huquqi yo'q.\n\n"
            f"📋 Sizning ID: `{user_id}`\n"
            f"👤 Ism: {user_name}\n\n"
            "📞 Botdan foydalanish uchun admin bilan bog'laning.\n"
            "Admin sizning ID ingizni ruxsat berilganlar ro'yxatiga qo'shishi kerak.",
            parse_mode='Markdown'
        )

# ===================== CLEANUP TASK =====================

async def cleanup_task():
    """Davriy tozalash vazifasi"""
    while True:
        try:
            await asyncio.sleep(3600)  # Har soat
            await storage_manager.clear_expired_cache()
            logger.info("Davriy kesh tozalash amalga oshirildi")
        except Exception as e:
            logger.error(f"Davriy tozalashda xato: {e}")

# ===================== MAIN FUNCTION =====================

async def main():
    """Asosiy funksiya"""
    logger.info("Bot ishga tushmoqda...")
    
    # Processed commands ni tozalash
    processed_start_commands.clear()
    
    # BILLZ API ga ulanishni tekshirish
    try:
        async with BillzAPI(storage_manager) as api:
            success = await api.authenticate()
            if not success:
                logger.error("BILLZ API ga ulanib bo'lmadi! Iltimos, .env faylini tekshiring.")
                return
    except Exception as e:
        logger.error(f"API ulanish xatosi: {e}")
        return
    
    # Admin ID ni tekshirish
    if config.admin_chat_id:
        await user_manager.add_user(config.admin_chat_id, "Admin", "Bot Admin")
        logger.info(f"Admin foydalanuvchi qo'shildi: {config.admin_chat_id}")
    else:
        logger.warning("ADMIN_CHAT_ID o'rnatilmagan!")
    
    # Davriy tozalash vazifasini ishga tushirish
    cleanup_task_obj = asyncio.create_task(cleanup_task())
    
    try:
        logger.info("Bot tayyor!")
        await dp.start_polling(bot)
    finally:
        cleanup_task_obj.cancel()
        try:
            await cleanup_task_obj
        except asyncio.CancelledError:
            pass

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Bot to'xtatildi")
    except Exception as e:
        logger.error(f"Bot ishga tushirishda xatolik: {e}")
    finally:
        logger.info("Bot yakunlandi")