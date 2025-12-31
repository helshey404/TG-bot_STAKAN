import os
from dotenv import load_dotenv

load_dotenv()

TINKOFF_TOKEN = os.getenv('TINKOFF_TOKEN')
TELEGRAM_TOKEN = os.getenv('TELEGRAM_TOKEN')

if not TINKOFF_TOKEN or not TELEGRAM_TOKEN:
    raise ValueError('Не заданы TINKOFF_TOKEN или TELEGRAM_TOKEN в .env файле')