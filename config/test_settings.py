"""Настройки Django для запуска тестов проекта.

Используются SQLite (не требует внешнего сервера БД) и кэш в памяти.
Запуск тестов:

    coverage run manage.py test --settings=config.test_settings
    coverage report

или просто:

    python manage.py test --settings=config.test_settings
"""
import tempfile

from config.settings import *  # noqa: F401,F403

# Тестовая база данных — в памяти, без обращения к внешним СУБД.
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': ':memory:',
    },
}

# Кэш в памяти вместо DatabaseCache (не требует createcachetable).
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
    },
}

# Медиа-файлы тестов не должны попадать в рабочий каталог media/.
MEDIA_ROOT = tempfile.mkdtemp(prefix='order_registry_test_media_')

# В тестах журнал не выводим на консоль и не пишем в файлы;
# assertLogs перехватывает записи самостоятельно.
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'null': {
            'class': 'logging.NullHandler',
        },
    },
    'loggers': {
        'orders_app': {
            'handlers': ['null'],
            'level': 'INFO',
            'propagate': False,
        },
        'user_actions_logger': {
            'handlers': ['null'],
            'level': 'INFO',
            'propagate': False,
        },
        'django': {
            'handlers': ['null'],
            'level': 'INFO',
            'propagate': False,
        },
        'orders': {
            'handlers': ['null'],
            'level': 'INFO',
            'propagate': False,
        },
    },
}
