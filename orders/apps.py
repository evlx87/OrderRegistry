"""Конфигурация приложения orders."""
from django.apps import AppConfig
from django.db.backends.signals import connection_created


def _register_sqlite_unicode_lower(sender, connection, **kwargs):
    """Регистрирует для SQLite Unicode-совместимую lower()-функцию.

    Встроенная в SQLite LOWER() работает только с ASCII, из-за чего
    поиск по русскоязычным названиям документов не находит строк,
    отличющихся регистром. Функция Python str.lower() понимает Unicode.
    """
    if connection.vendor != 'sqlite':
        return
    connection.connection.create_function(
        'UNICODE_LOWER', 1,
        lambda value: value.lower() if value else value,
        deterministic=True,
    )


class OrdersConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'orders'

    def ready(self):
        connection_created.connect(_register_sqlite_unicode_lower)
