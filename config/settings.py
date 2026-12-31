"""
Django settings for the OrderRegistry project.

For more information on this file, see
https://docs.djangoproject.com/en/5.2/topics/settings/

For the full list of settings and their values, see
https://docs.djangoproject.com/en/5.2/ref/settings/
"""
import os
from pathlib import Path

from dotenv import load_dotenv

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / '.env')

# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.getenv('SECRET_KEY')

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.getenv('DEBUG', 'False') == 'True'


def _parse_allowed_hosts(raw_value):
    """Разбивает строку ALLOWED_HOSTS по запятым, отсеивая пустые."""
    return [host.strip() for host in raw_value.split(',') if host.strip()]


ALLOWED_HOSTS = _parse_allowed_hosts(os.getenv('ALLOWED_HOSTS', ''))

# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.postgres',

    'django_bootstrap5',
    'widget_tweaks',

    'orders',
    'users',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [os.path.join(BASE_DIR, 'templates')],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# Database
# https://docs.djangoproject.com/en/5.2/ref/settings/#databases


def _get_databases():
    """Собирает настройку DATABASES.

    Если DB_ENGINE не задан в .env, используется SQLite (см. README).
    """
    engine = os.getenv('DB_ENGINE')
    if not engine:
        return {
            'default': {
                'ENGINE': 'django.db.backends.sqlite3',
                'NAME': BASE_DIR / 'db.sqlite3',
            },
        }
    return {
        'default': {
            'ENGINE': engine,
            'NAME': os.getenv('DB_NAME'),
            'USER': os.getenv('DB_USER'),
            'PASSWORD': os.getenv('DB_PASSWORD'),
            'HOST': os.getenv('DB_HOST'),
            'PORT': os.getenv('DB_PORT'),
        },
    }


DATABASES = _get_databases()

# Кастомная модель пользователя (приложение users).
AUTH_USER_MODEL = 'users.User'

# Password validation
# https://docs.djangoproject.com/en/5.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': (
            'django.contrib.auth.password_validation.'
            'UserAttributeSimilarityValidator'
        ),
    },
    {
        'NAME': (
            'django.contrib.auth.password_validation.MinimumLengthValidator'
        ),
    },
    {
        'NAME': (
            'django.contrib.auth.password_validation.CommonPasswordValidator'
        ),
    },
    {
        'NAME': (
            'django.contrib.auth.password_validation.'
            'NumericPasswordValidator'
        ),
    },
]

# Internationalization
# https://docs.djangoproject.com/en/5.2/topics/i18n/

LANGUAGE_CODE = 'ru-ru'

TIME_ZONE = 'UTC'

USE_I18N = True

USE_TZ = True

# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.2/howto/static-files/

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [
    os.path.join(BASE_DIR, 'static'),
]

# Default primary key field type
# https://docs.djangoproject.com/en/5.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

MEDIA_ROOT = os.path.join(BASE_DIR, 'media')
MEDIA_URL = '/media/'

LOGIN_REDIRECT_URL = 'orders:index'

JSON_FILES_DIR = os.path.join(BASE_DIR, 'json')

# Настройки кеширования
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.db.DatabaseCache',
        # Имя таблицы для кеша (создаётся командой createcachetable).
        'LOCATION': 'orders_cache_table',
    },
}

# Настройки приложения
ORGANIZATION_NAME = os.environ.get(
    'ORGANIZATION_NAME',
    # Значение по умолчанию
    'Название организации не указано в .env',
)


# Настройки логирования
def _logging_handlers(debug):
    """Список обработчиков: только консоль в режиме отладки."""
    if debug:
        return ['console']
    return ['daily_file', 'console']


def _ensure_logs_dir(path):
    """Создаёт директорию логов, если она ещё не существует."""
    if not os.path.exists(path):
        os.makedirs(path)


# 1. Определение базовой директории для логов
LOGS_DIR = os.path.join(BASE_DIR, 'logs')
_ensure_logs_dir(LOGS_DIR)

# 2. Конфигурация LOGGING
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,

    # 1. Форматтеры
    'formatters': {
        'detailed': {
            # Формат: УРОВЕНЬ ДАТА/ВРЕМЯ модуль.класс.метод Сообщение
            'format': '{levelname} {asctime} {name} {message}',
            'style': '{',
        },
    },

    # 2. Обработчики
    'handlers': {
        'daily_file': {
            'class': 'logging.handlers.TimedRotatingFileHandler',
            # Базовое имя файла, который будет содержать все текущие логи.
            # Ротированные файлы будут выглядеть так:
            # logs/orders_logs.log.2025-11-11
            'filename': BASE_DIR / 'logs/orders_logs.log',
            # Ротация происходит каждый день в полночь.
            'when': 'midnight',
            'interval': 1,
            # Хранить логи за 30 дней.
            'backupCount': 30,
            'formatter': 'detailed',
            'encoding': 'utf-8',
        },
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'detailed',
        },
    },

    # 3. Логгеры
    'loggers': {
        # Логгер для всего приложения
        'orders_app': {
            'handlers': _logging_handlers(DEBUG),
            'level': 'INFO',
            'propagate': False,
        },
        # Логгер для отслеживания действий пользователя
        'user_actions_logger': {
            'handlers': _logging_handlers(DEBUG),
            'level': 'INFO',
            'propagate': False,
        },
        # Логгер для Django
        'django': {
            'handlers': _logging_handlers(DEBUG),
            'level': 'INFO',
            'propagate': True,
        },
        # Используем логгер 'orders' для критических ошибок
        'orders': {
            'handlers': _logging_handlers(DEBUG),
            'level': 'WARNING',
            'propagate': False,
        },
    },
}
