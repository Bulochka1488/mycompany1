import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
COMMISSION_RATE = 0.30  # 30% комиссия

# ID чатов по специальностям
# Чтобы узнать ID чата: добавь бота в чат, напиши /chatid
def get_chat_id(env_var: str) -> int:
    """Безопасно получаем ID чата из .env"""
    value = os.getenv(env_var, "0")
    if not value or value.strip() == "":
        return 0
    try:
        return int(value)
    except ValueError:
        return 0

CHAT_PLUMBER = get_chat_id("CHAT_PLUMBER")
CHAT_WELDER = get_chat_id("CHAT_WELDER")
CHAT_CLEANER = get_chat_id("CHAT_CLEANER")
CHAT_ELECTRICIAN = get_chat_id("CHAT_ELECTRICIAN")

# Канал логов
LOG_CHANNEL_ID = get_chat_id("LOG_CHANNEL_ID")

# Маппинг специальностей к чатам
SPECIALTY_CHATS = {
    "Сантехник": CHAT_PLUMBER,
    "Сварщик": CHAT_WELDER,
    "Клинер": CHAT_CLEANER,
    "Электрик": CHAT_ELECTRICIAN,
}
