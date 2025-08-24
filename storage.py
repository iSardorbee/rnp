import json
from datetime import datetime
from pathlib import Path
from typing import Optional
from config import config
from logging_setup import logger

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