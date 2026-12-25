"""项目级配置入口：集中声明平台会注入、BlueApps 可能读取的基础变量。"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

RUN_VER = os.getenv("RUN_VER", "open")

APP_CODE = os.getenv("BKPAAS_APP_ID") or os.getenv("BKPAAS_APP_CODE") or "bkflow-embed-lab"
APP_ID = APP_CODE
APP_TOKEN = os.getenv("BKPAAS_APP_SECRET", "")
BK_APP_CODE = APP_CODE
BK_APP_SECRET = APP_TOKEN
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY") or APP_TOKEN or "local-mock-only-insecure-secret-key"

BK_URL = os.getenv("BKPAAS_URL", "")
BK_PAAS_HOST = BK_URL

__all__ = [
    "BASE_DIR",
    "RUN_VER",
    "APP_CODE",
    "APP_ID",
    "APP_TOKEN",
    "BK_APP_CODE",
    "BK_APP_SECRET",
    "SECRET_KEY",
    "BK_URL",
    "BK_PAAS_HOST",
]
