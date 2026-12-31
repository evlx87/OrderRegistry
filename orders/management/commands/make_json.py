"""Команда создания JSON-шаблона для модели Order."""
import json
import os

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Create JSON template for Order model'

    def handle(self, *args, **kwargs):
        # Создаем шаблон данных для модели Order.
        order_template = {
            # Номер документа.
            'document_number': '1234567890',
            # Дата издания в формате YYYY-MM-DD.
            'issue_date': '2023-10-01',
            # Название документа.
            'document_title': 'Пример документа',
            # Кем подписан документ.
            'signed_by': 'Иванов И.И.',
            # Ответственный исполнитель.
            'responsible_executor': 'Петров П.П.',
            # Кому передан (ответственный за исполнение приказа).
            'transferred_to_execution': '',
            # Кому передано на хранение.
            'transferred_for_storage': '',
            # Номер гербового бланка.
            'heraldic_blank_number': 'HB12345',
            # Примечание.
            'note': 'Примечание к документу',
            # Действующий (True/False).
            'is_active': True,
            # Путь к файлу скана.
            'scan': 'path/to/scan.pdf',
        }

        # Сохраняем шаблон в JSON-файл в директорию JSON_FILES_DIR.
        os.makedirs(settings.JSON_FILES_DIR, exist_ok=True)
        output_path = os.path.join(
            settings.JSON_FILES_DIR, 'order_template.json')
        with open(output_path, 'w', encoding='utf-8') as json_file:
            json.dump(order_template, json_file,
                      ensure_ascii=False, indent=4)

        self.stdout.write(self.style.SUCCESS(
            f'JSON template created successfully: {output_path}'
        ))
