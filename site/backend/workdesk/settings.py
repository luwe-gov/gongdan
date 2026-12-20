import os
from datetime import timedelta

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "api"]
ROOT_URLCONF = "workdesk.urls"
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "rest_framework",
    "workdesk",
]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware", "django.middleware.common.CommonMiddleware"]
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "HOST": os.getenv("DB_HOST", "db"),
        "NAME": os.getenv("DB_NAME", "gongdan"),
        "USER": os.getenv("DB_USER", "gongdan"),
        "PASSWORD": os.getenv("DB_PASSWORD", ""),
        "OPTIONS": {"charset": "utf8mb4"},
    },
}
AUTH_USER_MODEL = "workdesk.User"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
TIME_ZONE = "Asia/Shanghai"
USE_TZ = True
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework_simplejwt.authentication.JWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_THROTTLE_RATES": {"login": "120/min", "login_account": "15/min"},
    "NUM_PROXIES": 1,
    "EXCEPTION_HANDLER": "workdesk.responses.exception_handler",
}
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(hours=12),
}

SLA_WARNING_FRACTION = 0.2
PAUSE_SINGLE_HOURS = 4
PAUSE_TOTAL_HOURS = 8
TICKET_WAIT_HOURS = 2
DATA_UPLOAD_MAX_MEMORY_SIZE = 18 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
CELERY_BROKER_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": os.getenv("REDIS_URL", "redis://redis:6379/0"),
    },
}
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["password_reset"] = "5/min"
SIMPLE_JWT["CHECK_REVOKE_TOKEN"] = True

PASSWORD_RESET_BASE_URL = os.getenv("PASSWORD_RESET_BASE_URL", "")
EMAIL_HOST = os.getenv("SMTP_HOST", "")
EMAIL_PORT = int(os.getenv("SMTP_PORT", "587"))
EMAIL_HOST_USER = os.getenv("SMTP_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("SMTP_PASSWORD", "")
EMAIL_USE_TLS = True
EMAIL_TIMEOUT = 15
DEFAULT_FROM_EMAIL = os.getenv("SMTP_FROM_EMAIL", "helpdesk@example.invalid")
