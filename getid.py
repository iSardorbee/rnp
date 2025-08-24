import asyncio
import aiohttp
from datetime import datetime
import pytz
import os
from dotenv import load_dotenv

# .env faylini yuklash
load_dotenv()

# Konfiguratsiya
BILLZ_API_URL = os.getenv("BILLZ_API_URL", "https://api-admin.billz.ai")
BILLZ_SECRET_TOKEN = os.getenv("BILLZ_SECRET_TOKEN")
TIMEZONE = pytz.timezone("Asia/Tashkent")

class BillzSellersAPI:
    """Faqat sotuvchilar ma'lumotini olish uchun sodda API"""
    
    def __init__(self):
        self.access_token = None
        self.session = None
    
    async def __aenter__(self):
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=30)
        )
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.session:
            await self.session.close()
    
    async def authenticate(self) -> bool:
        """API ga kirish"""
        try:
            url = f"{BILLZ_API_URL}/v1/auth/login"
            payload = {"secret_token": BILLZ_SECRET_TOKEN}
            headers = {
                "accept": "application/json",
                "Content-Type": "application/json"
            }
            
            async with self.session.post(url, json=payload, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    self.access_token = data['data']['access_token']
                    print("API ga muvaffaqiyatli ulandi")
                    return True
                else:
                    print(f"Autentifikatsiya xatosi: {response.status}")
                    return False
        except Exception as e:
            print(f"Autentifikatsiya xatosi: {e}")
            return False
    
    async def get_shop_list(self) -> list:
        """Do'konlar ro'yxati"""
        try:
            url = f"{BILLZ_API_URL}/v1/shop"
            params = {"limit": 100, "only_allowed": "true"}
            headers = {
                "Authorization": f"Bearer {self.access_token}",
                "accept": "application/json"
            }
            
            async with self.session.get(url, params=params, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    return data.get("shops", [])
                else:
                    print(f"Do'konlar olishda xato: {response.status}")
                    return []
        except Exception as e:
            print(f"Do'konlar olishda xato: {e}")
            return []
    
    async def get_sellers_data(self) -> list:
        """Sotuvchilar ID va ismlarini olish"""
        try:
            # Do'konlar ro'yxatini olish
            shops = await self.get_shop_list()
            if not shops:
                print("Do'konlar topilmadi")
                return []
            
            shop_ids_str = ','.join([shop['id'] for shop in shops])
            
            # Joriy oyning birinchi kunidan bugunga qadar
            today = datetime.now(TIMEZONE)
            start_date = today.replace(day=1).strftime("%Y-%m-%d")
            end_date = today.strftime("%Y-%m-%d")
            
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
            
            async with self.session.get(url, params=params, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    transactions = data.get("rows", [])
                    
                    # Sotuvchilar ma'lumotini yig'ish
                    sellers = {}
                    
                    for transaction in transactions:
                        seller_ids = transaction.get("seller_ids", [])
                        seller_names = transaction.get("seller_names", [])
                        
                        for i, seller_id in enumerate(seller_ids):
                            if seller_id not in sellers:
                                seller_name = seller_names[i] if i < len(seller_names) else "Noma'lum"
                                sellers[seller_id] = {
                                    "id": seller_id,
                                    "name": seller_name.strip()
                                }
                    
                    # List ga aylantirish va tartibga solish
                    sellers_list = list(sellers.values())
                    sellers_list.sort(key=lambda x: x['name'])
                    
                    return sellers_list
                else:
                    print(f"Tranzaksiyalar olishda xato: {response.status}")
                    return []
        except Exception as e:
            print(f"Sotuvchilar ma'lumotini olishda xato: {e}")
            return []

async def main():
    """Asosiy funksiya"""
    if not BILLZ_SECRET_TOKEN:
        print("BILLZ_SECRET_TOKEN environment variable o'rnatilmagan!")
        return
    
    print("Sotuvchilar ma'lumoti olinmoqda...")
    
    async with BillzSellersAPI() as api:
        # API ga kirish
        if not await api.authenticate():
            print("API ga kirib bo'lmadi!")
            return
        
        # Sotuvchilar ma'lumotini olish
        sellers = await api.get_sellers_data()
        
        if sellers:
            print(f"\n{len(sellers)} ta sotuvchi topildi:\n")
            print("=" * 60)
            print(f"{'№':<3} {'ID':<40} {'Ism Familiya':<20}")
            print("=" * 60)
            
            for i, seller in enumerate(sellers, 1):
                print(f"{i:<3} {seller['id']:<40} {seller['name']:<20}")
            
            print("=" * 60)
            print(f"Jami: {len(sellers)} ta sotuvchi")
            
            # JSON formatida ham chiqarish
            print("\nJSON format:")
            print("[")
            for i, seller in enumerate(sellers):
                comma = "," if i < len(sellers) - 1 else ""
                print(f'  {{"id": "{seller["id"]}", "name": "{seller["name"]}"}}{comma}')
            print("]")
            
        else:
            print("Sotuvchilar topilmadi")

if __name__ == "__main__":
    asyncio.run(main())