"""Django 配置入口：按平台环境变量选择 config.{dev,stag,prod}。"""

import os

import pymysql

pymysql.install_as_MySQLdb()

# 平台部署时由 BKPAAS_ENVIRONMENT 指定；本地未设置时默认为 dev。
ENVIRONMENT = os.getenv("BKPAAS_ENVIRONMENT", "dev")
DJANGO_CONF_MODULE = f"config.{ENVIRONMENT}"

try:
    _module = __import__(DJANGO_CONF_MODULE, globals(), locals(), ["*"])
except ImportError as err:
    raise ImportError(f"Could not import config '{DJANGO_CONF_MODULE}': {err}")

for _setting in dir(_module):
    if _setting.isupper():
        locals()[_setting] = getattr(_module, _setting)
