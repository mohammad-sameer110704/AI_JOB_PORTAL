import os
from datetime import timedelta
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    SECRET_KEY = "change-this-secret-key"
    DB_HOST = "localhost"
    DB_USER = "root"
    DB_PASSWORD = "your_mysql_password"
    DB_NAME = "job_portal"

    # Email (Day 6)
    MAIL_ENABLED = True               # set False to turn emails off
    MAIL_USER = "yourname@gmail.com"  # the Gmail address that sends the emails
    MAIL_PASSWORD = "abcdefghijklmnop"  # 16-character app password, no spaces
