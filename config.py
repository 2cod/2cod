import os
from dotenv import load_dotenv

# Cargar variables desde .env
load_dotenv()

API_KEY = os.getenv("API_KEY")
API_SECRET = os.getenv("API_SECRET")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_ADMIN_ID = os.getenv("TELEGRAM_ADMIN_ID")

# Validaciones para evitar errores al iniciar el bot
if not API_KEY:
    raise ValueError("API_KEY environment variable not set.")
if not API_SECRET:
    raise ValueError("API_SECRET environment variable not set.")
if not TELEGRAM_TOKEN:
    raise ValueError("TELEGRAM_TOKEN environment variable not set.")
if not TELEGRAM_ADMIN_ID:
    raise ValueError("TELEGRAM_ADMIN_ID environment variable not set.")
