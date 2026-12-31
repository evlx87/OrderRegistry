"""Тесты конфигурации проекта и служебных модулей."""
import os
import sys
import tempfile
from unittest import mock

from django.test import TestCase

import manage
from config import settings as project_settings


class SettingsHelperTests(TestCase):
    def test_parse_allowed_hosts(self):
        self.assertEqual(
            project_settings._parse_allowed_hosts('127.0.0.1,localhost'),
            ['127.0.0.1', 'localhost'])
        self.assertEqual(project_settings._parse_allowed_hosts(''), [])
        self.assertEqual(
            project_settings._parse_allowed_hosts(' a ,, b '),
            ['a', 'b'])

    def test_get_databases_sqlite_fallback(self):
        with mock.patch.dict(os.environ, {'DB_ENGINE': ''}):
            databases = project_settings._get_databases()
        self.assertEqual(
            databases['default']['ENGINE'],
            'django.db.backends.sqlite3')
        self.assertEqual(
            databases['default']['NAME'],
            project_settings.BASE_DIR / 'db.sqlite3')

    def test_get_databases_from_env(self):
        env = {
            'DB_ENGINE': 'django.db.backends.postgresql',
            'DB_NAME': 'test_db',
            'DB_USER': 'tester',
            'DB_PASSWORD': 'secret',
            'DB_HOST': 'db.example.com',
            'DB_PORT': '5432',
        }
        with mock.patch.dict(os.environ, env):
            databases = project_settings._get_databases()
        self.assertEqual(
            databases['default'],
            {
                'ENGINE': 'django.db.backends.postgresql',
                'NAME': 'test_db',
                'USER': 'tester',
                'PASSWORD': 'secret',
                'HOST': 'db.example.com',
                'PORT': '5432',
            })

    def test_logging_handlers(self):
        self.assertEqual(
            project_settings._logging_handlers(True), ['console'])
        self.assertEqual(
            project_settings._logging_handlers(False),
            ['daily_file', 'console'])

    def test_ensure_logs_dir_existing(self):
        # Каталог logs/ уже существует — ошибки быть не должно.
        project_settings._ensure_logs_dir(project_settings.LOGS_DIR)
        self.assertTrue(os.path.isdir(project_settings.LOGS_DIR))

    def test_ensure_logs_dir_creates_missing(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            new_dir = os.path.join(tmp_dir, 'logs_new')
            project_settings._ensure_logs_dir(new_dir)
            self.assertTrue(os.path.isdir(new_dir))


class ManageCommandTests(TestCase):
    def test_main_executes_command_line(self):
        argv = ['manage.py', 'check']
        with mock.patch.object(sys, 'argv', argv), \
                mock.patch(
                    'django.core.management.execute_from_command_line'
                ) as mocked_execute:
            manage.main()
        mocked_execute.assert_called_once_with(argv)

    def test_main_raises_friendly_import_error(self):
        with mock.patch.dict(
                sys.modules, {'django.core.management': None}):
            with self.assertRaisesRegex(
                    ImportError, "Couldn't import Django"):
                manage.main()


class AsgiWsgiTests(TestCase):
    def test_asgi_application(self):
        from config import asgi
        self.assertTrue(callable(asgi.application))

    def test_wsgi_application(self):
        from config import wsgi
        self.assertTrue(callable(wsgi.application))
