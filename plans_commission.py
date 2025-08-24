from datetime import datetime
from config import config, TIMEZONE
from storage import FileStorageManager
from logging_setup import logger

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