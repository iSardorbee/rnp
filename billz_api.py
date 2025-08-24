import asyncio
import aiohttp
from datetime import datetime, timedelta
from typing import List, Optional
from config import config, TIMEZONE
from storage import FileStorageManager
from utils import sanitize_string
from logging_setup import logger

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
        """Kunlik savdo ma'lumotlarini qayta ishlash (top sotuvchilarsiz)"""
        transactions = data.get("rows", [])
        
        # Ma'lumotlar tuzilmasi
        shops_data = {}
        total_sales = 0
        total_transactions = 0
        total_customers = set()
        
        for transaction in transactions:
            # Ma'lumotlarni tekshirish va tozalash
            shop_name = transaction.get("shop_name", "")
            shop_id_trans = transaction.get("shop_id", "")
            customer_id = transaction.get("customer_id", "")
            
            # Shop name ni to'g'irlash - bo'sh yoki None bo'lsa default qo'yish
            if not shop_name or shop_name.strip() == "":
                shop_name = "Noma'lum filial"
            else:
                shop_name = sanitize_string(shop_name)
            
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
                        "shop_name": shop_name,
                        "sales_amount": 0,
                        "transactions_count": 0,
                        "customers_count": set()
                    }
                
                shops_data[shop_name]["sales_amount"] += amount
                shops_data[shop_name]["transactions_count"] += 1
                if customer_id:
                    shops_data[shop_name]["customers_count"].add(customer_id)
        
        # Set larni songa aylantirish
        for shop in shops_data.values():
            shop["customers_count"] = len(shop["customers_count"])
        
        # Filiallarni savdo bo'yicha saralash
        shops_list = list(shops_data.values())
        shops_list.sort(key=lambda x: x.get("sales_amount", 0), reverse=True)
        
        return {
            "date": date,
            "total_sales": total_sales,
            "total_transactions": total_transactions,
            "total_customers": len(total_customers),
            "shops": shops_list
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