"""Тесты приложения orders: модели, формы, представления, команды."""
import io
import json
import os
import tempfile
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import openpyxl
import pandas as pd
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError
from django.core.management import call_command
from django.db import IntegrityError
from django.test import RequestFactory
from django.test import TestCase
from django.test import override_settings
from django.urls import reverse

from orders.apps import _register_sqlite_unicode_lower
from orders.forms import OrderForm
from orders.forms import add_bootstrap_class
from orders.models import Order
from orders.models import order_scan_upload_to
from orders.views import EXPORT_FIELD_MAP
from orders.views import ExportToExcelView
from orders.views import OrderDetailView
from orders.views import apply_document_search
from orders.views import full_text_search_available
from orders.views import get_display_username
from orders.views import is_ajax_request

EXCEL_COLUMNS = [
    'Вид документа',
    'Номер документа',
    'Дата издания',
    'Наименование документа',
    'Подписант',
    'Ответственный исполнитель',
    'Передан на исполнение',
    'Передан на хранение',
    'Номер геральдического бланка',
    'Примечание',
]


def make_order(**kwargs):
    """Создаёт тестовый приказ с заполненными обязательными полями."""
    defaults = {
        'document_number': '1',
        'document_title': 'Тестовый приказ',
        'signed_by': 'Иванов И.И.',
    }
    defaults.update(kwargs)
    return Order.objects.create(**defaults)


def write_excel(path, rows, columns=None):
    """Записывает строки в Excel-файл через pandas."""
    frame = pd.DataFrame(rows, columns=columns or EXCEL_COLUMNS)
    frame.to_excel(path, index=False)


def valid_order_data(**overrides):
    """Корректные данные формы приказа."""
    data = {
        'doc_type': 'order',
        'document_number': '100',
        'issue_date': '2023-05-10',
        'document_title': 'О проведении мероприятия',
        'signed_by': 'Иванов И.И.',
        'responsible_executor': 'Петров П.П.',
        'transferred_to_execution': 'Отдел кадров',
        'transferred_for_storage': 'Архив',
        'heraldic_blank_number': 'ГБ-000123',
        'note': 'Примечание',
        'is_active': 'on',
    }
    data.update(overrides)
    return data


class OrderModelTests(TestCase):
    def test_str_returns_document_number(self):
        order = make_order(document_number='42-к')
        self.assertEqual(str(order), '42-к')

    def test_default_values(self):
        order = make_order()
        self.assertEqual(order.doc_type, Order.DOC_TYPE_ORDER)
        self.assertTrue(order.is_active)
        self.assertFalse(order.scan)


class OrderScanUploadToTests(TestCase):
    def test_path_with_issue_date(self):
        instance = SimpleNamespace(
            issue_date=date(2023, 5, 10),
            document_number='7',
            doc_type='order',
        )
        path = order_scan_upload_to(instance, 'scan.pdf')
        expected = os.path.join(
            'orders_scan', '2023', '05', 'order_7_10.05.2023.pdf')
        self.assertEqual(path, expected)

    def test_path_without_issue_date(self):
        instance = SimpleNamespace(
            issue_date=None,
            document_number='7',
            doc_type='decree',
        )
        path = order_scan_upload_to(instance, 'scan.pdf')
        expected = os.path.join(
            'orders_scan', 'unknown_date', '00',
            'decree_7_dd.00.unknown_date.pdf')
        self.assertEqual(path, expected)

    def test_missing_doc_type_uses_default_prefix(self):
        instance = SimpleNamespace(
            issue_date=None, document_number='7')
        path = order_scan_upload_to(instance, 'scan.pdf')
        self.assertIn('doc_7_', path)


class SqliteUnicodeLowerTests(TestCase):
    def test_register_skips_non_sqlite(self):
        connection = SimpleNamespace(vendor='postgresql', connection=None)
        # Для других СУБД функция не регистрируется, ошибок нет.
        _register_sqlite_unicode_lower(sender=None, connection=connection)

    def test_register_creates_function_for_sqlite(self):
        raw_connection = mock.Mock()
        connection = SimpleNamespace(vendor='sqlite',
                                     connection=raw_connection)
        _register_sqlite_unicode_lower(sender=None, connection=connection)
        raw_connection.create_function.assert_called_once()
        call_args = raw_connection.create_function.call_args
        self.assertEqual(call_args.args[0], 'UNICODE_LOWER')
        # Зарегистрированная функция понимает Unicode.
        lower_function = call_args.args[2]
        self.assertEqual(lower_function('АБВ'), 'абв')
        self.assertIsNone(lower_function(None))


class AddBootstrapClassTests(TestCase):
    def test_adds_class_to_empty_attrs(self):
        field = SimpleNamespace(widget=SimpleNamespace(attrs={}))
        add_bootstrap_class(field)
        self.assertEqual(field.widget.attrs['class'], 'form-control')

    def test_appends_class_to_existing(self):
        field = SimpleNamespace(
            widget=SimpleNamespace(attrs={'class': 'my-class'}))
        add_bootstrap_class(field)
        self.assertEqual(
            field.widget.attrs['class'], 'my-class form-control')

    def test_skips_when_class_present(self):
        field = SimpleNamespace(
            widget=SimpleNamespace(
                attrs={'class': 'my-class form-control extra'}))
        add_bootstrap_class(field)
        self.assertEqual(
            field.widget.attrs['class'], 'my-class form-control extra')


class OrderFormTests(TestCase):
    def test_bootstrap_classes_applied(self):
        form = OrderForm()
        self.assertEqual(
            form.fields['document_number'].widget.attrs['class'],
            'form-control')
        self.assertEqual(
            form.fields['is_active'].widget.attrs['class'],
            'form-check-input')

    def test_valid_data(self):
        form = OrderForm(data=valid_order_data())
        self.assertTrue(form.is_valid(), form.errors)

    def test_required_fields_validated(self):
        form = OrderForm(data={})
        self.assertFalse(form.is_valid())
        for field in ('document_number', 'document_title', 'signed_by'):
            self.assertIn(field, form.errors)

    def test_clean_issue_date_keeps_old_on_edit(self):
        order = make_order(document_number='55',
                           issue_date=date(2022, 2, 2))
        data = valid_order_data(document_number='55')
        data.pop('issue_date')
        form = OrderForm(data=data, instance=order)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['issue_date'], date(2022, 2, 2))

    def test_clean_issue_date_empty_for_new_object(self):
        data = valid_order_data()
        data.pop('issue_date')
        form = OrderForm(data=data)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.cleaned_data['issue_date'])

    def test_clean_issue_date_uses_submitted_value(self):
        data = valid_order_data(issue_date='2021-01-01')
        form = OrderForm(data=data)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['issue_date'], date(2021, 1, 1))


class ViewHelpersTests(TestCase):
    def test_is_ajax_request(self):
        ajax_request = RequestFactory().get(
            '/', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        plain_request = RequestFactory().get('/')
        self.assertTrue(is_ajax_request(ajax_request))
        self.assertFalse(is_ajax_request(plain_request))

    def test_get_display_username(self):
        anonymous = SimpleNamespace(
            user=SimpleNamespace(is_authenticated=False))
        authenticated = SimpleNamespace(
            user=SimpleNamespace(is_authenticated=True, username='ivan'))
        self.assertEqual(get_display_username(anonymous), 'Anonymous')
        self.assertEqual(get_display_username(authenticated), 'ivan')

    def test_full_text_search_available_is_false_on_sqlite(self):
        self.assertFalse(full_text_search_available())

    def test_apply_document_search_substring(self):
        make_order(document_number='1', document_title='Альфа-документ')
        make_order(document_number='2', document_title='Бета-документ')
        result = apply_document_search(Order.objects.all(), 'альфа')
        self.assertEqual([order.pk for order in result],
                         [Order.objects.get(document_number='1').pk])

    @mock.patch('orders.views.full_text_search_available',
                return_value=True)
    def test_apply_document_search_postgres_branch(self, _available):
        # Ветка PostgreSQL конструирует запрос без обращения к БД:
        # queryset намеренно не вычисляется.
        result = apply_document_search(Order.objects.all(), 'тест')
        self.assertIn('rank', result.query.annotations)

    @mock.patch('orders.views.sqlite_unicode_search_available',
                return_value=False)
    def test_apply_document_search_other_db_branch(self, _available):
        # Ветка «другая СУБД» использует стандартный Lower(); queryset
        # намеренно не вычисляется.
        result = apply_document_search(Order.objects.all(), 'тест')
        self.assertIn('title_lower', result.query.annotations)


class IndexViewTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_index_anonymous_context(self):
        make_order(document_number='1', issue_date=date(2023, 5, 10))
        response = self.client.get(reverse('orders:index'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'orders/index.html')
        context = response.context
        self.assertEqual(context['page_title'], 'Приказы')
        self.assertEqual(context['search'], '')
        self.assertEqual(context['filter_doc_num'], '')
        self.assertEqual(context['selected_year'], date.today().year)
        self.assertEqual(context['selected_doc_type'], '')
        self.assertEqual(context['years'], [(2023, 2023)])
        self.assertEqual(context['export_field_map'], EXPORT_FIELD_MAP)
        self.assertEqual(
            context['organization_name'], settings.ORGANIZATION_NAME)
        self.assertIn('orders', context)

    def test_index_authenticated(self):
        get_user_model().objects.create_user(
            username='viewer', password='TestPass123!')
        self.client.login(username='viewer', password='TestPass123!')
        response = self.client.get(reverse('orders:index'))
        self.assertEqual(response.status_code, 200)

    def test_index_year_filter(self):
        make_order(document_number='1', issue_date=date(2023, 5, 10))
        make_order(document_number='2', issue_date=date(2024, 5, 10))
        response = self.client.get(
            reverse('orders:index'), {'filter_year': '2023'})
        numbers = [order.document_number
                   for order in response.context['orders']]
        self.assertEqual(numbers, ['1'])

    def test_index_year_filter_invalid(self):
        make_order(document_number='1', issue_date=date(2023, 5, 10))
        with self.assertLogs('user_actions_logger', level='WARNING'):
            response = self.client.get(
                reverse('orders:index'), {'filter_year': 'abc'})
        self.assertEqual(len(response.context['orders']), 1)

    def test_index_year_alias_param(self):
        make_order(document_number='1', issue_date=date(2023, 5, 10))
        make_order(document_number='2', issue_date=date(2024, 5, 10))
        response = self.client.get(reverse('orders:index'), {'year': '2024'})
        numbers = [order.document_number
                   for order in response.context['orders']]
        self.assertEqual(numbers, ['2'])

    def test_index_search(self):
        make_order(document_number='1', document_title='Альфа')
        make_order(document_number='2', document_title='Бета')
        response = self.client.get(
            reverse('orders:index'), {'search': 'Альфа'})
        numbers = [order.document_number
                   for order in response.context['orders']]
        self.assertEqual(numbers, ['1'])

    def test_index_q_param_logged(self):
        with self.assertLogs('user_actions_logger', level='INFO') as logs:
            self.client.get(reverse('orders:index'), {'q': 'запрос'})
        self.assertTrue(
            any('запрос' in message for message in logs.output))

    def test_index_doc_num_and_type_filters(self):
        make_order(document_number='10-к', doc_type='order')
        make_order(document_number='20-р', doc_type='decree')
        response = self.client.get(reverse('orders:index'), {
            'filter_doc_num': '10',
            'filter_doc_type': 'order',
        })
        numbers = [order.document_number
                   for order in response.context['orders']]
        self.assertEqual(numbers, ['10-к'])

    def test_index_doc_type_alias_param(self):
        make_order(document_number='10-к', doc_type='order')
        make_order(document_number='20-р', doc_type='decree')
        response = self.client.get(
            reverse('orders:index'), {'doc_type': 'decree'})
        numbers = [order.document_number
                   for order in response.context['orders']]
        self.assertEqual(numbers, ['20-р'])

    def test_year_choices_cached(self):
        make_order(document_number='1', issue_date=date(2023, 5, 10))
        url = reverse('orders:index')
        self.client.get(url)
        self.assertEqual(cache.get('order_years_list'), [(2023, 2023)])
        # Второй запрос использует кэш.
        response = self.client.get(url)
        self.assertEqual(response.context['years'], [(2023, 2023)])


class OrderDetailViewTests(TestCase):
    def test_detail_renders(self):
        order = make_order(document_number='1', issue_date=date(2023, 5, 10),
                           scan='orders_scan/2023/05/scan.pdf',
                           is_active=False,
                           transferred_to_execution='Отдел')
        response = self.client.get(
            reverse('orders:detail_order', args=[order.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, 'orders/includes/inc__modal_order_detail.html')

    def test_detail_without_optional_fields(self):
        order = make_order(document_number='2', issue_date=None)
        response = self.client.get(
            reverse('orders:detail_order', args=[order.pk]))
        self.assertEqual(response.status_code, 200)

    def test_detail_not_found(self):
        with self.assertLogs('user_actions_logger', level='WARNING'):
            response = self.client.get(
                reverse('orders:detail_order', args=[999]))
        self.assertEqual(response.status_code, 404)

    def test_detail_server_error(self):
        order = make_order()
        with mock.patch.object(OrderDetailView, 'get_object',
                               side_effect=RuntimeError('boom')), \
                self.assertLogs('orders', level='ERROR'):
            response = self.client.get(
                reverse('orders:detail_order', args=[order.pk]))
        self.assertEqual(response.status_code, 500)


class AddOrderViewTests(TestCase):
    def setUp(self):
        self.media_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_dir.cleanup)
        self.media_override = override_settings(
            MEDIA_ROOT=self.media_dir.name)
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)

    def test_form_renders(self):
        response = self.client.get(reverse('orders:add_order'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'orders/add_order.html')

    def test_create_redirects(self):
        response = self.client.post(
            reverse('orders:add_order'), data=valid_order_data())
        self.assertRedirects(response, reverse('orders:index'))
        order = Order.objects.get(document_number='100')
        self.assertEqual(order.document_title, 'О проведении мероприятия')

    def test_create_ajax(self):
        response = self.client.post(
            reverse('orders:add_order'), data=valid_order_data(),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'success': True})
        self.assertEqual(Order.objects.count(), 1)

    def test_create_with_scan(self):
        scan = SimpleUploadedFile('scan.pdf', b'%PDF-1.4')
        response = self.client.post(
            reverse('orders:add_order'),
            data=valid_order_data(scan=scan),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        order = Order.objects.get(document_number='100')
        self.assertEqual(
            order.scan.name,
            'orders_scan/2023/05/order_100_10.05.2023.pdf')

    def test_create_invalid_ajax(self):
        data = valid_order_data(document_title='')
        with self.assertLogs('user_actions_logger', level='WARNING'):
            response = self.client.post(
                reverse('orders:add_order'), data=data,
                HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertFalse(body['success'])
        self.assertIn('document_title', body['errors'])

    def test_create_invalid_form(self):
        data = valid_order_data(document_title='')
        response = self.client.post(
            reverse('orders:add_order'), data=data)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'orders/add_order.html')
        self.assertIn('document_title', response.context['form'].errors)

    def test_create_integrity_error(self):
        with mock.patch.object(OrderForm, 'save',
                               side_effect=IntegrityError('dup')), \
                self.assertLogs('orders', level='WARNING'):
            response = self.client.post(
                reverse('orders:add_order'), data=valid_order_data(),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json()['success'])

    def test_create_unexpected_error(self):
        with mock.patch.object(OrderForm, 'save',
                               side_effect=RuntimeError('boom')), \
                self.assertLogs('orders', level='ERROR'):
            response = self.client.post(
                reverse('orders:add_order'), data=valid_order_data(),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json()['success'])


class OrderEditViewTests(TestCase):
    def test_edit_form_renders(self):
        order = make_order(document_number='5')
        response = self.client.get(
            reverse('orders:edit_order', args=[order.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, 'orders/includes/inc__modal_edit_order.html')

    def test_edit_with_scan(self):
        order = make_order(document_number='6',
                           scan='orders_scan/2023/05/scan.pdf')
        response = self.client.get(
            reverse('orders:edit_order', args=[order.pk]))
        self.assertEqual(response.status_code, 200)

    def test_edit_not_found(self):
        with self.assertLogs('user_actions_logger', level='WARNING'):
            response = self.client.get(
                reverse('orders:edit_order', args=[999]))
        self.assertEqual(response.status_code, 404)

    def test_edit_valid(self):
        order = make_order(document_number='5',
                           document_title='Старый заголовок',
                           issue_date=date(2020, 1, 1))
        data = valid_order_data(document_number='5',
                                document_title='Новый заголовок')
        data.pop('issue_date')
        response = self.client.post(
            reverse('orders:edit_order', args=[order.pk]), data=data)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'orders/empty.html')
        order.refresh_from_db()
        self.assertEqual(order.document_title, 'Новый заголовок')
        # Дата не передана — сохранена старая.
        self.assertEqual(order.issue_date, date(2020, 1, 1))

    def test_edit_invalid(self):
        order = make_order(document_number='5')
        data = valid_order_data(document_number='5', document_title='')
        with self.assertLogs('user_actions_logger', level='WARNING'):
            response = self.client.post(
                reverse('orders:edit_order', args=[order.pk]), data=data)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, 'orders/includes/inc__modal_edit_order.html')

    def test_edit_integrity_error(self):
        order = make_order(document_number='5')
        with mock.patch.object(OrderForm, 'save',
                               side_effect=IntegrityError('dup')), \
                self.assertLogs('orders', level='WARNING'):
            response = self.client.post(
                reverse('orders:edit_order', args=[order.pk]),
                data=valid_order_data(document_number='5'))
        self.assertEqual(response.status_code, 200)

    def test_edit_unexpected_error(self):
        order = make_order(document_number='5')
        with mock.patch.object(OrderForm, 'save',
                               side_effect=RuntimeError('boom')), \
                self.assertLogs('orders', level='ERROR'):
            response = self.client.post(
                reverse('orders:edit_order', args=[order.pk]),
                data=valid_order_data(document_number='5'))
        self.assertEqual(response.status_code, 200)


class DeleteOrderViewTests(TestCase):
    def test_delete_form_renders(self):
        order = make_order(document_number='5')
        response = self.client.get(
            reverse('orders:delete_order', args=[order.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, 'orders/includes/inc__modal_delete_order.html')

    def test_delete_form_not_found(self):
        with self.assertLogs('user_actions_logger', level='WARNING'):
            response = self.client.get(
                reverse('orders:delete_order', args=[999]))
        self.assertEqual(response.status_code, 404)

    def test_delete_post_ajax(self):
        order = make_order(document_number='5')
        with self.assertLogs('user_actions_logger', level='INFO'):
            response = self.client.post(
                reverse('orders:delete_order', args=[order.pk]),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body['success'])
        self.assertEqual(body['redirect_url'], reverse('orders:index'))
        self.assertEqual(Order.objects.count(), 0)

    def test_delete_post_redirects(self):
        order = make_order(document_number='5')
        response = self.client.post(
            reverse('orders:delete_order', args=[order.pk]))
        self.assertRedirects(response, reverse('orders:index'))
        self.assertEqual(Order.objects.count(), 0)

    def test_delete_post_not_found_ajax(self):
        with self.assertLogs('user_actions_logger', level='WARNING'):
            response = self.client.post(
                reverse('orders:delete_order', args=[999]),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 404)
        self.assertFalse(response.json()['success'])

    def test_delete_post_not_found_html(self):
        with self.assertLogs('user_actions_logger', level='WARNING'):
            response = self.client.post(
                reverse('orders:delete_order', args=[999]))
        self.assertEqual(response.status_code, 404)

    def test_delete_post_error_ajax(self):
        order = make_order(document_number='5')
        with mock.patch.object(Order, 'delete',
                               side_effect=RuntimeError('boom')), \
                self.assertLogs('orders', level='ERROR'):
            response = self.client.post(
                reverse('orders:delete_order', args=[order.pk]),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 500)
        self.assertFalse(response.json()['success'])

    def test_delete_post_error_html(self):
        order = make_order(document_number='5')
        with mock.patch.object(Order, 'delete',
                               side_effect=RuntimeError('boom')), \
                self.assertLogs('orders', level='ERROR'):
            response = self.client.post(
                reverse('orders:delete_order', args=[order.pk]))
        self.assertEqual(response.status_code, 500)


class ExportToExcelViewTests(TestCase):
    def test_export_requires_fields(self):
        with self.assertLogs('user_actions_logger', level='WARNING'):
            response = self.client.get(reverse('orders:export_to_excel'))
        self.assertEqual(response.status_code, 400)

    def test_export_rejects_unknown_fields(self):
        with self.assertLogs('user_actions_logger', level='WARNING'):
            response = self.client.get(
                reverse('orders:export_to_excel'),
                {'fields': ['unknown_field']})
        self.assertEqual(response.status_code, 400)

    def test_export_creates_workbook(self):
        make_order(document_number='1', issue_date=date(2023, 5, 10),
                   doc_type='order', responsible_executor='Иванов И.И.')
        make_order(document_number='2', issue_date=None,
                   doc_type='decree', responsible_executor=None)
        response = self.client.get(
            reverse('orders:export_to_excel'),
            {'fields': ['doc_type', 'document_number', 'issue_date',
                        'responsible_executor']})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['Content-Type'],
            'application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.sheet')
        self.assertIn('orders_export.xlsx',
                      response['Content-Disposition'])
        workbook = openpyxl.load_workbook(io.BytesIO(response.content))
        rows = list(workbook.active.values)
        self.assertEqual(
            rows[0],
            ('Вид документа', 'Номер документа', 'Дата издания',
             'Ответственный исполнитель'))
        # Сортировка по убыванию id: приказ №2 новее приказа №1.
        self.assertEqual(rows[1], ('Распоряжение', '2', None, None))
        self.assertEqual(
            rows[2], ('Приказ', '1', '10.05.2023', 'Иванов И.И.'))

    def test_export_without_doc_type_field(self):
        make_order(document_number='1')
        response = self.client.get(
            reverse('orders:export_to_excel'),
            {'fields': ['document_number']})
        self.assertEqual(response.status_code, 200)
        workbook = openpyxl.load_workbook(io.BytesIO(response.content))
        rows = list(workbook.active.values)
        self.assertEqual(rows[0], ('Номер документа',))

    def test_export_respects_filters(self):
        make_order(document_number='1', issue_date=date(2023, 5, 10))
        make_order(document_number='2', issue_date=date(2024, 5, 10))
        response = self.client.get(
            reverse('orders:export_to_excel'),
            {'fields': ['document_number'], 'filter_year': '2023'})
        workbook = openpyxl.load_workbook(io.BytesIO(response.content))
        rows = list(workbook.active.values)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1], ('1',))

    def test_export_server_error(self):
        with mock.patch.object(ExportToExcelView,
                               'get_filtered_queryset',
                               side_effect=RuntimeError('boom')), \
                self.assertLogs('orders', level='ERROR'):
            response = self.client.get(
                reverse('orders:export_to_excel'),
                {'fields': ['document_number']})
        self.assertEqual(response.status_code, 500)


class LogActionViewTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_log_cancel_requires_ajax(self):
        response = self.client.post(reverse('orders:log_cancel'))
        self.assertEqual(response.status_code, 400)

    def test_log_cancel_post_ajax(self):
        with self.assertLogs('user_actions_logger', level='INFO') as logs:
            response = self.client.post(
                reverse('orders:log_cancel'),
                {'form_type': 'addOrderForm', 'form_data': 'a=1'},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.json(), {'status': 'logged'})
        self.assertTrue(
            any('Anonymous' in message for message in logs.output))

    def test_log_cancel_post_ajax_authenticated(self):
        get_user_model().objects.create_user(
            username='operator', password='TestPass123!')
        self.client.login(username='operator', password='TestPass123!')
        with self.assertLogs('user_actions_logger', level='INFO') as logs:
            self.client.post(
                reverse('orders:log_cancel'),
                {'form_type': 'editForm'},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertTrue(
            any('operator' in message for message in logs.output))

    def test_log_cancel_get_ajax_defaults(self):
        with self.assertLogs('user_actions_logger', level='INFO'):
            response = self.client.get(
                reverse('orders:log_cancel'),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.json(), {'status': 'logged'})

    def test_log_cancel_invalid_method(self):
        response = self.client.put(
            reverse('orders:log_cancel'),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 400)

    def test_log_ui_click_ajax(self):
        with self.assertLogs('user_actions_logger', level='INFO') as logs:
            response = self.client.get(
                reverse('orders:log_ui_click'),
                {'action_type': 'Открытие окна'},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.json(), {'status': 'logged'})
        self.assertTrue(
            any('Открытие окна' in message for message in logs.output))

    def test_log_ui_click_default_action(self):
        with self.assertLogs('user_actions_logger', level='INFO'):
            self.client.get(
                reverse('orders:log_ui_click'),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    def test_log_ui_click_requires_ajax(self):
        response = self.client.get(reverse('orders:log_ui_click'))
        self.assertEqual(response.status_code, 400)

    def test_log_ui_click_rejects_post(self):
        response = self.client.post(
            reverse('orders:log_ui_click'),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 405)


class MakeExcelTemplateCommandTests(TestCase):
    def test_creates_template(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            out = io.StringIO()
            call_command('make_excel_template', '--output-dir', tmp_dir,
                         stdout=out)
            path = os.path.join(tmp_dir, 'orders_import_template.xlsx')
            self.assertTrue(os.path.isfile(path))
            workbook = openpyxl.load_workbook(path)
            sheet = workbook.active
            self.assertEqual(sheet.title, 'Orders Import Template')
            headers = [cell.value for cell in sheet[1]]
            self.assertEqual(headers, EXCEL_COLUMNS)
            self.assertIn('Шаблон успешно создан', out.getvalue())

    def test_save_error_reported(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            blocker = os.path.join(tmp_dir, 'blocker')
            with open(blocker, 'w', encoding='utf-8') as file:
                file.write('not a directory')
            err = io.StringIO()
            call_command('make_excel_template',
                         '--output-dir', os.path.join(blocker, 'sub'),
                         stderr=err)
            self.assertIn('Ошибка при сохранении шаблона', err.getvalue())


class MakeJsonCommandTests(TestCase):
    def test_creates_template_in_json_dir(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            json_dir = os.path.join(tmp_dir, 'json_subdir')
            with override_settings(JSON_FILES_DIR=json_dir):
                out = io.StringIO()
                call_command('make_json', stdout=out)
                path = os.path.join(json_dir, 'order_template.json')
                self.assertTrue(os.path.isfile(path))
                with open(path, encoding='utf-8') as file:
                    data = json.load(file)
            self.assertEqual(data['document_number'], '1234567890')
            self.assertIn('order_template.json', out.getvalue())


class CreateJsonCommandTests(TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_dir.cleanup)
        self.json_dir = Path(self.tmp_dir.name) / 'json'
        self.json_dir.mkdir()
        self.scans_dir = Path(self.tmp_dir.name) / 'scans'
        self.scans_dir.mkdir()

    def test_transforms_items(self):
        items = [
            {
                'Номердокумента': '42',
                'Датаиздания': '10.05.2023',
                'Названиедокумента,кемподписандокумент': 'Заголовок 42',
                'Ответственныйисполнитель': 'Исполнитель',
                'Подписавшийдокумент': 'Подписант',
                'Комупередан(ответственныйзаисполнениеприказа)': 'Отдел',
                'Комупереданонахранение': 'Архив',
                'Номергербовогобланка/Примечание': 'ГБ-42',
            },
            {'Номердокумента': '43', 'Датаиздания': 'не-дата'},
            {'Датаиздания': '10.05.2023'},
            {'Номердокумента': '44'},
        ]
        output_path = self.json_dir / 'output.json'
        with open(output_path, 'w', encoding='utf-8') as file:
            json.dump(items, file, ensure_ascii=False)
        (self.scans_dir / '42.pdf').write_bytes(b'%PDF-1.4')

        out = io.StringIO()
        with override_settings(JSON_FILES_DIR=str(self.json_dir)):
            call_command('create_json', str(self.scans_dir), stdout=out)
            result_path = self.json_dir / 'orders2024.json'
            with open(result_path, encoding='utf-8') as file:
                data = json.load(file)

        # Элемент без номера документа пропущен.
        self.assertEqual(len(data), 3)
        first = data[0]['fields']
        self.assertEqual(first['document_number'], '42')
        self.assertEqual(first['issue_date'], '2023-05-10')
        self.assertEqual(first['scan'], '42.pdf')
        second = data[1]['fields']
        self.assertIsNone(second['issue_date'])
        self.assertIsNone(second['scan'])
        third = data[2]['fields']
        self.assertIsNone(third['issue_date'])
        self.assertIn('missing', out.getvalue())
        self.assertIn('Invalid date', out.getvalue())
        self.assertIn('orders2024.json', out.getvalue())

    def test_missing_input_file(self):
        with override_settings(JSON_FILES_DIR=self.tmp_dir.name):
            with self.assertRaises(CommandError):
                call_command('create_json', str(self.scans_dir))


class LoadOrdersCommandTests(TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_dir.cleanup)
        self.root = Path(self.tmp_dir.name)
        self.excel_path = self.root / 'orders.xlsx'
        self.pdf_dir = self.root / 'pdfs'
        self.pdf_dir.mkdir()
        self.media_dir = self.root / 'media'
        self.media_dir.mkdir()
        self.media_override = override_settings(
            MEDIA_ROOT=str(self.media_dir))
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)

    def run_command(self, excel_path=None, pdf_dir=None):
        out, err = io.StringIO(), io.StringIO()
        call_command(
            'load_orders',
            str(excel_path or self.excel_path),
            str(pdf_dir or self.pdf_dir),
            stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    @staticmethod
    def excel_row(number='1', doc_type='Приказ',
                  issue_date=pd.Timestamp('2023-05-10'), **overrides):
        row = {
            'Номер документа': number,
            'Вид документа': doc_type,
            'Дата издания': issue_date,
            'Наименование документа': 'Тестовый документ',
            'Подписант': 'Иванов И.И.',
            'Ответственный исполнитель': 'Петров П.П.',
            'Передан на исполнение': 'Отдел',
            'Передан на хранение': 'Архив',
            'Номер геральдического бланка': 'ГБ-1',
            'Примечание': 'Примечание',
        }
        row.update(overrides)
        return row

    def test_creates_order_with_scan(self):
        write_excel(self.excel_path, [self.excel_row()])
        (self.pdf_dir / 'Приказ 1.pdf').write_bytes(b'%PDF-1.4')

        out, _ = self.run_command()

        order = Order.objects.get(document_number='1')
        self.assertEqual(order.doc_type, Order.DOC_TYPE_ORDER)
        self.assertEqual(order.issue_date, date(2023, 5, 10))
        self.assertEqual(order.document_title, 'Тестовый документ')
        expected_scan = 'orders_scan/2023/05/order_1_10.05.2023.pdf'
        self.assertTrue(
            (self.root / 'media' / expected_scan).is_file())
        self.assertEqual(
            order.scan.name.replace(os.sep, '/'), expected_scan)
        self.assertIn('найден и скопирован', out)
        self.assertIn('создано 1 новых приказов', out)

    def test_updates_existing_order(self):
        write_excel(self.excel_path, [self.excel_row()])
        self.run_command()

        updated_row = self.excel_row(
            **{'Наименование документа': 'Обновлённый документ'})
        write_excel(self.excel_path, [updated_row])
        out, _ = self.run_command()

        self.assertEqual(Order.objects.count(), 1)
        order = Order.objects.get(document_number='1')
        self.assertEqual(order.document_title, 'Обновлённый документ')
        self.assertIn('обновлено 1 существующих приказов', out)

    def test_creates_and_updates_mixed(self):
        write_excel(self.excel_path, [
            self.excel_row(number='1'),
            self.excel_row(number='2', doc_type='Распоряжение'),
        ])
        self.run_command()
        write_excel(self.excel_path, [
            self.excel_row(number='1',
                           **{'Наименование документа':
                              'Новый заголовок'}),
            self.excel_row(number='3'),
        ])
        out, _ = self.run_command()
        self.assertEqual(Order.objects.count(), 3)
        self.assertIn('обновлено 1', out)
        self.assertIn('создано 1', out)
        decree = Order.objects.get(document_number='2')
        self.assertEqual(decree.doc_type, Order.DOC_TYPE_DECREE)

    def test_unknown_doc_type_defaults_to_order(self):
        write_excel(self.excel_path,
                    [self.excel_row(doc_type='Приговор')])
        (self.pdf_dir / 'Приговор 1.pdf').write_bytes(b'%PDF-1.4')
        self.run_command()
        order = Order.objects.get(document_number='1')
        self.assertEqual(order.doc_type, Order.DOC_TYPE_ORDER)

    def test_missing_doc_type_column(self):
        columns = [col for col in EXCEL_COLUMNS if col != 'Вид документа']
        row = self.excel_row()
        row.pop('Вид документа')
        write_excel(self.excel_path, [row], columns=columns)
        (self.pdf_dir / 'Приказ 1.pdf').write_bytes(b'%PDF-1.4')
        self.run_command()
        order = Order.objects.get(document_number='1')
        self.assertEqual(order.doc_type, Order.DOC_TYPE_ORDER)

    def test_empty_doc_type_cell_defaults_to_order(self):
        write_excel(self.excel_path,
                    [self.excel_row(doc_type=None)])
        (self.pdf_dir / 'Приказ 1.pdf').write_bytes(b'%PDF-1.4')
        self.run_command()
        order = Order.objects.get(document_number='1')
        self.assertEqual(order.doc_type, Order.DOC_TYPE_ORDER)

    def test_row_without_number_skipped(self):
        write_excel(self.excel_path,
                    [self.excel_row(number=None)])
        _, err = self.run_command()
        self.assertIn('Пропущена строка без номера документа', err)
        self.assertEqual(Order.objects.count(), 0)

    def test_invalid_date_becomes_null(self):
        write_excel(self.excel_path,
                    [self.excel_row(issue_date='не дата')])
        _, err = self.run_command()
        order = Order.objects.get(document_number='1')
        self.assertIsNone(order.issue_date)
        self.assertIn('Не удалось распознать дату', err)

    def test_missing_date_becomes_null(self):
        write_excel(self.excel_path, [self.excel_row(issue_date=None)])
        self.run_command()
        order = Order.objects.get(document_number='1')
        self.assertIsNone(order.issue_date)

    def test_to_datetime_exception_becomes_null(self):
        write_excel(self.excel_path, [self.excel_row()])
        with mock.patch('pandas.to_datetime',
                        side_effect=RuntimeError('boom')):
            _, err = self.run_command()
        order = Order.objects.get(document_number='1')
        self.assertIsNone(order.issue_date)
        self.assertIn('Критическая ошибка парсинга даты', err)

    def test_nan_cells_become_empty_strings(self):
        row = self.excel_row(**{
            'Примечание': None,
            'Номер геральдического бланка': None,
        })
        write_excel(self.excel_path, [row])
        self.run_command()
        order = Order.objects.get(document_number='1')
        self.assertEqual(order.note, '')
        self.assertEqual(order.heraldic_blank_number, '')

    def test_scan_not_found(self):
        write_excel(self.excel_path, [self.excel_row()])
        _, err = self.run_command()
        order = Order.objects.get(document_number='1')
        self.assertFalse(order.scan)
        self.assertIn('не найден', err)

    def test_copy_error_counted(self):
        write_excel(self.excel_path, [self.excel_row()])
        (self.pdf_dir / 'Приказ 1.pdf').write_bytes(b'%PDF-1.4')
        # Препятствие: по пути назначения лежит файл, а не каталог.
        blocked = self.media_dir / 'orders_scan' / '2023' / '05'
        blocked.parent.mkdir(parents=True)
        blocked.write_bytes(b'blocker')

        _, err = self.run_command()

        order = Order.objects.get(document_number='1')
        self.assertFalse(order.scan)
        self.assertIn('Ошибка копирования файла', err)
        self.assertIn('Обнаружено 1 ошибок при копировании файлов', err)

    def test_excel_file_not_found(self):
        _, err = self.run_command(
            excel_path=self.root / 'missing.xlsx')
        self.assertIn('Файл Excel не найден', err)
        self.assertEqual(Order.objects.count(), 0)

    def test_pdf_dir_not_found(self):
        write_excel(self.excel_path, [self.excel_row()])
        _, err = self.run_command(pdf_dir=self.root / 'missing_dir')
        self.assertIn('Директория со сканами не найдена', err)

    def test_excel_read_error(self):
        self.excel_path.write_bytes('это не Excel'.encode('utf-8'))
        _, err = self.run_command()
        self.assertIn('Ошибка при чтении Excel', err)
        self.assertEqual(Order.objects.count(), 0)
