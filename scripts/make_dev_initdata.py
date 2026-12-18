"""Lokal API sinovi uchun imzolangan initData:  python -m scripts.make_dev_initdata 111111111"""
import json
import sys

from backend.initdata import sign_init_data
from config.settings import get_settings

uid = int(sys.argv[1]) if len(sys.argv) > 1 else 111111111
print(sign_init_data({"id": uid, "first_name": "Dev", "username": "dev"}, get_settings().bot_token))
