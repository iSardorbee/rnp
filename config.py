import os
import pytz
from dataclasses import dataclass
from typing import Optional
from dotenv import load_dotenv

# .env faylini yuklash
load_dotenv()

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
    TIMEZONE = pytz.timezone(config.timezone)
except Exception as e:
    print(f"❌ Konfiguratsiya xatosi: {e}")
    print("📝 .env faylini tekshiring:")
    print("TELEGRAM_BOT_TOKEN=your_bot_token")
    print("BILLZ_SECRET_TOKEN=your_secret_token")
    print("ADMIN_CHAT_ID=your_admin_id")
    exit(1)