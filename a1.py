import os
import json
import logging
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from dotenv import load_dotenv

# .env faylni yuklash
load_dotenv()

# Logging sozlash
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Environment dan token olish
BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN')
if not BOT_TOKEN:
    raise ValueError("TELEGRAM_BOT_TOKEN environment variable bo'sh!")

# Admin ID - bu yerga o'z Telegram ID ingizni kiriting yoki env dan oling
ADMIN_ID = int(os.getenv('ADMIN_ID', '123456789'))  # Default qiymat

# JSON fayllar nomi
USERS_FILE = 'users.json'
ADMINS_FILE = 'admins.json'

class UserManager:
    def __init__(self):
        self.users = set()
        self.admins = set([ADMIN_ID])  # Dastlabki admin
        self.load_data()
    
    def load_data(self):
        """JSON fayllardan ma'lumotlarni yuklash"""
        try:
            # Userlarni yuklash
            if os.path.exists(USERS_FILE):
                with open(USERS_FILE, 'r', encoding='utf-8') as f:
                    users_list = json.load(f)
                    self.users = set(users_list)
                    logger.info(f"Yuklandi: {len(self.users)} ta user")
            else:
                logger.info("Users fayl topilmadi, yangi fayl yaratiladi")
        except Exception as e:
            logger.error(f"Users faylni yuklashda xato: {e}")
        
        try:
            # Adminlarni yuklash
            if os.path.exists(ADMINS_FILE):
                with open(ADMINS_FILE, 'r', encoding='utf-8') as f:
                    admins_list = json.load(f)
                    self.admins = set(admins_list)
                    logger.info(f"Yuklandi: {len(self.admins)} ta admin")
            else:
                logger.info("Admins fayl topilmadi, yangi fayl yaratiladi")
                self.save_admins()
        except Exception as e:
            logger.error(f"Admins faylni yuklashda xato: {e}")
    
    def save_users(self):
        """Userlarni JSON faylga saqlash"""
        try:
            with open(USERS_FILE, 'w', encoding='utf-8') as f:
                json.dump(list(self.users), f, ensure_ascii=False, indent=2)
            logger.info(f"Saqlandi: {len(self.users)} ta user")
        except Exception as e:
            logger.error(f"Users faylni saqlashda xato: {e}")
    
    def save_admins(self):
        """Adminlarni JSON faylga saqlash"""
        try:
            with open(ADMINS_FILE, 'w', encoding='utf-8') as f:
                json.dump(list(self.admins), f, ensure_ascii=False, indent=2)
            logger.info(f"Saqlandi: {len(self.admins)} ta admin")
        except Exception as e:
            logger.error(f"Admins faylni saqlashda xato: {e}")
    
    def add_user(self, user_id):
        """User qo'shish"""
        if user_id not in self.users:
            self.users.add(user_id)
            self.save_users()
            return True
        return False
    
    def remove_user(self, user_id):
        """User o'chirish"""
        if user_id in self.users:
            self.users.remove(user_id)
            self.save_users()
            return True
        return False
    
    def add_admin(self, user_id):
        """Admin qo'shish"""
        if user_id not in self.admins:
            self.admins.add(user_id)
            self.save_admins()
            return True
        return False
    
    def remove_admin(self, user_id):
        """Admin o'chirish"""
        if user_id != ADMIN_ID and user_id in self.admins:  # Asosiy adminni o'chirib bo'lmaydi
            self.admins.remove(user_id)
            self.save_admins()
            return True
        return False
    
    def is_admin(self, user_id):
        """Admin ekanligini tekshirish"""
        return user_id in self.admins
    
    def is_user(self, user_id):
        """User ekanligini tekshirish"""
        return user_id in self.users

# UserManager yaratish
user_manager = UserManager()

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Start komandasi"""
    user_id = update.effective_user.id
    username = update.effective_user.username or "Noma'lum"
    first_name = update.effective_user.first_name or "Noma'lum"
    
    if user_manager.is_admin(user_id):
        await update.message.reply_text("Assalom admin! 👨‍💼\n\nMavjud komandalar:\n"
                                       "/adduser <user_id> - User qo'shish\n"
                                       "/removeuser <user_id> - User o'chirish\n"
                                       "/addadmin <user_id> - Admin qo'shish\n"
                                       "/removeadmin <user_id> - Admin o'chirish\n"
                                       "/users - Barcha userlar ro'yxati\n"
                                       "/admins - Barcha adminlar ro'yxati")
    elif user_manager.is_user(user_id):
        await update.message.reply_text("Salom user! 👋")
    else:
        await update.message.reply_text(f"Xush kelibsiz! 🤝\n"
                                       f"Sizning ma'lumotlaringiz:\n"
                                       f"👤 Ism: {first_name}\n"
                                       f"📱 Username: @{username}\n"
                                       f"🆔 ID: {user_id}\n\n"
                                       f"Siz hali ro'yxatdan o'tmagansiz. Admin bilan bog'laning.")

async def add_user_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """User qo'shish komandasi (faqat adminlar uchun)"""
    user_id = update.effective_user.id
    
    if not user_manager.is_admin(user_id):
        await update.message.reply_text("Bu komanda faqat adminlar uchun!")
        return
    
    if not context.args:
        await update.message.reply_text("Foydalanish: /adduser <user_id>")
        return
    
    try:
        new_user_id = int(context.args[0])
        if user_manager.add_user(new_user_id):
            await update.message.reply_text(f"User {new_user_id} muvaffaqiyatli qo'shildi! ✅")
        else:
            await update.message.reply_text(f"User {new_user_id} allaqachon ro'yxatda mavjud!")
    except ValueError:
        await update.message.reply_text("Noto'g'ri user ID formatı!")

async def remove_user_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """User o'chirish komandasi (faqat adminlar uchun)"""
    user_id = update.effective_user.id
    
    if not user_manager.is_admin(user_id):
        await update.message.reply_text("Bu komanda faqat adminlar uchun!")
        return
    
    if not context.args:
        await update.message.reply_text("Foydalanish: /removeuser <user_id>")
        return
    
    try:
        remove_user_id = int(context.args[0])
        if user_manager.remove_user(remove_user_id):
            await update.message.reply_text(f"User {remove_user_id} muvaffaqiyatli o'chirildi! ❌")
        else:
            await update.message.reply_text(f"User {remove_user_id} ro'yxatda topilmadi!")
    except ValueError:
        await update.message.reply_text("Noto'g'ri user ID formatı!")

async def add_admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin qo'shish komandasi (faqat adminlar uchun)"""
    user_id = update.effective_user.id
    
    if not user_manager.is_admin(user_id):
        await update.message.reply_text("Bu komanda faqat adminlar uchun!")
        return
    
    if not context.args:
        await update.message.reply_text("Foydalanish: /addadmin <user_id>")
        return
    
    try:
        new_admin_id = int(context.args[0])
        if user_manager.add_admin(new_admin_id):
            await update.message.reply_text(f"Admin {new_admin_id} muvaffaqiyatli qo'shildi! 👨‍💼")
        else:
            await update.message.reply_text(f"Admin {new_admin_id} allaqachon ro'yxatda mavjud!")
    except ValueError:
        await update.message.reply_text("Noto'g'ri user ID formatı!")

async def remove_admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin o'chirish komandasi (faqat adminlar uchun)"""
    user_id = update.effective_user.id
    
    if not user_manager.is_admin(user_id):
        await update.message.reply_text("Bu komanda faqat adminlar uchun!")
        return
    
    if not context.args:
        await update.message.reply_text("Foydalanish: /removeadmin <user_id>")
        return
    
    try:
        remove_admin_id = int(context.args[0])
        if remove_admin_id == ADMIN_ID:
            await update.message.reply_text("Asosiy adminni o'chirib bo'lmaydi!")
            return
            
        if user_manager.remove_admin(remove_admin_id):
            await update.message.reply_text(f"Admin {remove_admin_id} muvaffaqiyatli o'chirildi! ❌")
        else:
            await update.message.reply_text(f"Admin {remove_admin_id} ro'yxatda topilmadi!")
    except ValueError:
        await update.message.reply_text("Noto'g'ri user ID formatı!")

async def list_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Userlar ro'yxati (faqat adminlar uchun)"""
    user_id = update.effective_user.id
    
    if not user_manager.is_admin(user_id):
        await update.message.reply_text("Bu komanda faqat adminlar uchun!")
        return
    
    if not user_manager.users:
        await update.message.reply_text("Hozircha userlar yo'q!")
        return
    
    users_list = "\n".join([f"• {uid}" for uid in user_manager.users])
    await update.message.reply_text(f"👥 Userlar ro'yxati ({len(user_manager.users)} ta):\n\n{users_list}")

async def list_admins(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Adminlar ro'yxati (faqat adminlar uchun)"""
    user_id = update.effective_user.id
    
    if not user_manager.is_admin(user_id):
        await update.message.reply_text("Bu komanda faqat adminlar uchun!")
        return
    
    admins_list = "\n".join([f"• {aid}" for aid in user_manager.admins])
    await update.message.reply_text(f"👨‍💼 Adminlar ro'yxati ({len(user_manager.admins)} ta):\n\n{admins_list}")

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Oddiy xabarlarni boshqarish"""
    user_id = update.effective_user.id
    username = update.effective_user.username or "Noma'lum"
    first_name = update.effective_user.first_name or "Noma'lum"
    
    if user_manager.is_admin(user_id):
        await update.message.reply_text("Assalom admin! Sizga qanday yordam bera olaman?")
    elif user_manager.is_user(user_id):
        await update.message.reply_text("Salom! Sizga qanday yordam bera olaman?")
    else:
        await update.message.reply_text(f"Xush kelibsiz! 🤝\n"
                                       f"Sizning ma'lumotlaringiz:\n"
                                       f"👤 Ism: {first_name}\n"
                                       f"📱 Username: @{username}\n"
                                       f"🆔 ID: {user_id}\n\n"
                                       f"Siz hali ro'yxatdan o'tmagansiz. Admin bilan bog'laning.")

def main():
    """Botni ishga tushirish"""
    # Application yaratish
    application = Application.builder().token(BOT_TOKEN).build()
    
    # Komanda handlerlarni qo'shish
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("adduser", add_user_command))
    application.add_handler(CommandHandler("removeuser", remove_user_command))
    application.add_handler(CommandHandler("addadmin", add_admin_command))
    application.add_handler(CommandHandler("removeadmin", remove_admin_command))
    application.add_handler(CommandHandler("users", list_users))
    application.add_handler(CommandHandler("admins", list_admins))
    
    # Oddiy xabarlar uchun handler
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    
    # Botni ishga tushirish
    logger.info("Bot ishga tushmoqda...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == '__main__':
    main()