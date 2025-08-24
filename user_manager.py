from datetime import datetime
from typing import List
from config import config, TIMEZONE
from storage import FileStorageManager
from logging_setup import logger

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