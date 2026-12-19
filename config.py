import os
from datetime import timedelta
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    SECRET_KEY = "546f427eb963435829349da4d24362a0d773ecf1fb3633ea8e31fe27cc88633c"
    DB_HOST = "localhost"
    DB_USER = "root"
    DB_PASSWORD = "root"
    DB_NAME = "job_portal"

    # Email (Day 6)
    MAIL_ENABLED = True               # set False to turn emails off
    MAIL_USER = "mdsameersonu5016@gmail.com"  # the Gmail address that sends the emails
    MAIL_PASSWORD = "gpmlkcehvpkudycz"  # 16-character app password, no spaces
