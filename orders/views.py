"""Представления реестра приказов и распоряжений."""
import logging
from datetime import date

import openpyxl
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.messages.views import SuccessMessageMixin
from django.contrib.postgres.search import SearchQuery
from django.contrib.postgres.search import SearchRank
from django.contrib.postgres.search import SearchVector
from django.core.cache import cache
from django.db import IntegrityError
from django.db import connection
from django.db.models import F
from django.db.models import Func
from django.db.models.functions import Lower
from django.http import Http404
from django.http import HttpResponse
from django.http import HttpResponseRedirect
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse_lazy
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET
from django.views.generic import CreateView
from django.views.generic import DeleteView
from django.views.generic import DetailView
from django.views.generic import ListView
from django.views.generic import UpdateView

from orders.forms import OrderForm
from orders.models import Order

# Логгер для действий пользователя (успех/провал)
action_logger = logging.getLogger('user_actions_logger')
# Логгер для критических ошибок (ошибки сервера)
error_logger = logging.getLogger('orders')

EXPORT_FIELD_MAP = {
    'doc_type': 'Вид документа',
    'document_number': 'Номер документа',
    'issue_date': 'Дата издания',
    'document_title': 'Наименование документа',
    'signed_by': 'Подписант',
    'responsible_executor': 'Ответственный исполнитель',
    'transferred_to_execution': 'Передан на исполнение',
    'transferred_for_storage': 'Передан на хранение',
    'heraldic_blank_number': 'Номер геральдического бланка',
    'note': 'Примечание',
}

AJAX_REQUESTED_WITH = 'x-requested-with'
AJAX_REQUEST_VALUE = 'XMLHttpRequest'


def is_ajax_request(request):
    """Проверяет, отправлен ли запрос AJAX-клиентом (XHR)."""
    return request.headers.get(AJAX_REQUESTED_WITH) == AJAX_REQUEST_VALUE


def get_display_username(request):
    """Имя пользователя для логов; для анонимов — 'Anonymous'."""
    if request.user.is_authenticated:
        return request.user.username
    return 'Anonymous'


def full_text_search_available():
    """Полнотекстовый поиск SearchVector доступен только в PostgreSQL."""
    return connection.vendor == 'postgresql'


def sqlite_unicode_search_available():
    """Для SQLite используется Unicode lower() из orders/apps.py."""
    return connection.vendor == 'sqlite'


def apply_document_search(queryset, search_term):
    """Ищет приказы по названию.

    В PostgreSQL используется полнотекстовый поиск с ранжированием;
    в SQLite — поиск подстроки через Unicode lower(); в остальных СУБД
    — регистронезависимый поиск подстроки как лучший доступный вариант.
    """
    if full_text_search_available():
        query = SearchQuery(search_term, search_type='websearch')
        vector = SearchVector('document_title')
        return (
            queryset
            .annotate(rank=SearchRank(vector, query))
            .filter(rank__gte=0.01)
            .order_by('-rank', '-issue_date')
        )
    if sqlite_unicode_search_available():
        title_expression = Func(
            F('document_title'), function='UNICODE_LOWER')
    else:
        title_expression = Lower('document_title')
    return (
        queryset
        .annotate(title_lower=title_expression)
        .filter(title_lower__contains=search_term.lower())
    )


@csrf_exempt
def log_cancel_action(request):
    """Логирует отмену в модальном окне и возвращает пустой ответ.

    Эндпоинт только пишет журнал и не изменяет данные, поэтому
    освобождён от CSRF-токена.
    """
    if not is_ajax_request(request):
        return JsonResponse({'status': 'not an ajax request'}, status=400)

    user = get_display_username(request)

    # Новый вариант: POST с данными формы.
    if request.method == 'POST':
        form_type = request.POST.get('form_type', 'Неизвестная')
        form_data = request.POST.get('form_data', 'Нет данных')
        action_logger.info(
            f"ОТМЕНА (POST): Пользователь '{user}' нажал 'Отмена' "
            f"в модальном окне: {form_type}. "
            f"Введенные данные: {form_data}"
        )
        return JsonResponse({'status': 'logged'})

    # Старый вариант (GET) оставлен для обратной совместимости.
    if request.method == 'GET':
        form_type = request.GET.get('form_type', 'Неизвестная')
        action_logger.info(
            f"ОТМЕНА (GET): Пользователь '{user}' нажал 'Отмена' "
            f"в модальном окне: {form_type} (без данных)."
        )
        return JsonResponse({'status': 'logged'})

    return JsonResponse({'status': 'not logged, invalid method'}, status=400)


class OrderQuerysetMixin:
    """Содержит логику фильтрации и поиска queryset'а.

    Используется в IndexView и ExportToExcelView, чтобы экспорт
    соответствовал тому, что видит пользователь.
    """

    def get_filtered_queryset(self, request):
        """Возвращает queryset приказов с учётом параметров запроса."""
        queryset = Order.objects.all()
        search = request.GET.get('search')
        year = request.GET.get('filter_year') or request.GET.get('year')
        filter_doc_num = request.GET.get('filter_doc_num')
        doc_type = (
            request.GET.get('filter_doc_type')
            or request.GET.get('doc_type')
        )
        # Параметр 'q' используется фронтендом только для логирования.
        search_query_param = request.GET.get('q')

        if search_query_param:
            # ЛОГИРОВАНИЕ: поиск/фильтрация
            action_logger.info(
                f"Пользователь '{get_display_username(request)}' "
                f"выполнил поиск по запросу: '{search_query_param}'. "
            )

        if year:
            try:
                year_int = int(year)
                queryset = queryset.filter(issue_date__year=year_int)
            except (ValueError, TypeError):
                action_logger.warning(
                    f"Неверный формат года '{year}' в фильтре "
                    f"от пользователя '{get_display_username(request)}'."
                )

        if search:
            queryset = apply_document_search(queryset, search)

        if filter_doc_num:
            queryset = queryset.filter(
                document_number__icontains=filter_doc_num)

        if doc_type:
            queryset = queryset.filter(doc_type=doc_type)

        if not search:
            queryset = queryset.order_by('-id')

        return queryset


class IndexView(OrderQuerysetMixin, ListView):
    """Главная страница: список приказов с фильтрами."""

    model = Order
    template_name = 'orders/index.html'
    context_object_name = 'orders'

    def get_year_choices(self):
        """Возвращает кэшированный список лет для фильтра."""
        years_cache_key = 'order_years_list'
        years_list = cache.get(years_cache_key)

        if years_list is None:
            years = Order.objects.dates('issue_date', 'year', order='ASC')
            years_list = [(year.year, year.year) for year in years]
            cache.set(years_cache_key, years_list, timeout=3600)

        return years_list

    def get_queryset(self):
        queryset = self.get_filtered_queryset(self.request)
        # ЛОГИРОВАНИЕ: просмотр реестра
        action_logger.info(
            f"ПРОСМОТР: Пользователь '{get_display_username(self.request)}' "
            f"просмотрел реестр. Параметры фильтрации: "
            f"{self.request.GET.urlencode()}"
        )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['page_title'] = 'Приказы'
        context['search'] = self.request.GET.get('search', '')
        context['filter_doc_num'] = self.request.GET.get(
            'filter_doc_num', '')
        context['selected_year'] = self.request.GET.get(
            'filter_year', date.today().year)
        context['selected_doc_type'] = self.request.GET.get(
            'filter_doc_type', '')
        context['years'] = self.get_year_choices()
        context['order_form'] = OrderForm()
        context['login_form'] = AuthenticationForm()
        context['export_field_map'] = EXPORT_FIELD_MAP
        context['organization_name'] = settings.ORGANIZATION_NAME
        return context


class OrderDetailView(DetailView):
    """Карточка приказа (тело модального окна)."""

    model = Order
    template_name = 'orders/includes/inc__modal_order_detail.html'
    context_object_name = 'order'

    def get(self, request, *args, **kwargs):
        try:
            self.object = self.get_object()
            # ЛОГИРОВАНИЕ: просмотр деталей
            action_logger.info(
                f"ПРОСМОТР: Пользователь "
                f"'{get_display_username(request)}' просмотрел приказ "
                f"ID: {self.object.pk}, "
                f"Номер: {self.object.document_number}."
            )
            context = self.get_context_data(object=self.object)
            return self.render_to_response(context)
        except Http404:
            # ЛОГИРОВАНИЕ: объект не найден.
            # get_object() преобразует DoesNotExist в Http404.
            action_logger.warning(
                f"ПРОВАЛ: Попытка просмотра несуществующего приказа "
                f"с PK={kwargs.get('pk')} "
                f"пользователем "
                f"'{get_display_username(request)}'."
            )
            return HttpResponse('Приказ не найден.', status=404)
        except Exception as exc:  # noqa: BLE001 - логируем и отвечаем 500
            # ЛОГИРОВАНИЕ: критическая ошибка сервера
            error_logger.error(
                f"КРИТИЧЕСКАЯ ОШИБКА: при просмотре деталей приказа "
                f"PK={kwargs.get('pk')} "
                f"пользователем "
                f"'{get_display_username(request)}': {exc}",
                exc_info=True,
            )
            return HttpResponse('Внутренняя ошибка сервера.', status=500)


class AddOrderView(SuccessMessageMixin, CreateView):
    """Создание приказа."""

    model = Order
    form_class = OrderForm
    template_name = 'orders/add_order.html'
    success_url = reverse_lazy('orders:index')

    def get(self, request, *args, **kwargs):
        # ЛОГИРОВАНИЕ: открытие формы создания
        action_logger.info(
            f"ОТКРЫТИЕ: Пользователь "
            f"'{get_display_username(request)}' открыл форму "
            f"для СОЗДАНИЯ приказа."
        )
        return super().get(request, *args, **kwargs)

    def form_valid(self, form):
        try:
            response = super().form_valid(form)

            # ЛОГИРОВАНИЕ: успешное создание
            action_logger.info(
                f"УСПЕХ: Приказ №{self.object.document_number} "
                f"(ID: {self.object.pk}) успешно создан пользователем "
                f"'{self.request.user.username}'. "
                f"Данные: {form.cleaned_data}"
            )

            if is_ajax_request(self.request):
                return JsonResponse({'success': True})
            return response
        except IntegrityError as exc:
            # ЛОГИРОВАНИЕ: ошибка целостности БД (например, дубликат).
            error_logger.warning(
                f"ПРОВАЛ (DB): Пользователь "
                f"'{self.request.user.username}' пытался создать приказ "
                f"с ошибкой целостности данных: {exc}"
            )
            # Передаем ошибку в форму, чтобы показать пользователю.
            form.add_error(
                None,
                "Ошибка сохранения: возможно, приказ с таким номером "
                "уже существует.",
            )
            return self.form_invalid(form)
        except Exception as exc:  # noqa: BLE001 - логируем и 400
            # ЛОГИРОВАНИЕ: критическая ошибка сервера
            error_logger.error(
                f"КРИТИЧЕСКАЯ ОШИБКА: при создании приказа пользователем "
                f"'{self.request.user.username}': {exc}",
                exc_info=True,
            )
            form.add_error(
                None,
                "Произошла внутренняя ошибка сервера при сохранении.",
            )
            return self.form_invalid(form)

    def form_invalid(self, form):
        errors = form.errors.as_data()
        # ЛОГИРОВАНИЕ: ошибка валидации
        action_logger.warning(
            f"ПРОВАЛ (Валидация): Пользователь "
            f"'{self.request.user.username}' не смог создать приказ. "
            f"Ошибки: {errors}. "
            f"Отправленные данные: {form.data}"
        )
        if is_ajax_request(self.request):
            return JsonResponse(
                {'success': False, 'errors': form.errors}, status=400)
        return super().form_invalid(form)


class OrderEditView(UpdateView):
    """Редактирование приказа (модальное окно)."""

    model = Order
    template_name = 'orders/includes/inc__modal_edit_order.html'
    form_class = OrderForm
    context_object_name = 'order'

    def get(self, request, *args, **kwargs):
        try:
            self.object = self.get_object()
            # ЛОГИРОВАНИЕ: открытие формы редактирования
            action_logger.info(
                f"ОТКРЫТИЕ: Пользователь "
                f"'{get_display_username(request)}' открыл форму "
                f"для РЕДАКТИРОВАНИЯ приказа ID: {self.object.pk}."
            )
            form = self.get_form()
            return render(
                request,
                self.template_name,
                self.get_context_data(form=form),
            )
        except Http404:
            # get_object() преобразует DoesNotExist в Http404.
            action_logger.warning(
                f"ПРОВАЛ: Попытка открыть редактирование "
                f"несуществующего приказа с PK={kwargs.get('pk')} "
                f"пользователем "
                f"'{get_display_username(request)}'."
            )
            return HttpResponse('Приказ не найден.', status=404)

    def form_valid(self, form):
        try:
            submitted_data = form.cleaned_data
            form.save()
            # ЛОГИРОВАНИЕ: успешное обновление
            action_logger.info(
                f"УСПЕХ: Приказ №{self.object.document_number} "
                f"(ID: {self.object.pk}) успешно ОБНОВЛЕН пользователем "
                f"'{self.request.user.username}'. "
                f"Измененные данные: {submitted_data}"
            )
            # Пустая страница: форма отправляется из модального окна.
            return render(self.request, 'orders/empty.html')
        except IntegrityError as exc:
            error_logger.warning(
                f"ПРОВАЛ (DB): Пользователь "
                f"'{self.request.user.username}' пытался обновить приказ "
                f"(ID: {self.object.pk}) с ошибкой целостности: {exc}"
            )
            form.add_error(
                None,
                "Ошибка обновления: возможно, приказ с таким номером "
                "уже существует.",
            )
            return self.form_invalid(form)
        except Exception as exc:  # noqa: BLE001 - логируем и 400
            error_logger.error(
                f"КРИТИЧЕСКАЯ ОШИБКА: при обновлении приказа "
                f"ID={self.object.pk} "
                f"пользователем "
                f"'{self.request.user.username}': {exc}",
                exc_info=True,
            )
            form.add_error(
                None,
                "Произошла внутренняя ошибка сервера при сохранении.",
            )
            return self.form_invalid(form)

    def form_invalid(self, form):
        # ЛОГИРОВАНИЕ: ошибка валидации
        errors = form.errors.as_data()
        action_logger.warning(
            f"ПРОВАЛ (Валидация): Пользователь "
            f"'{self.request.user.username}' не смог обновить приказ "
            f"(ID: {self.object.pk}). "
            f"Ошибки: {errors}. "
            f"Отправленные данные: {form.data}"
        )
        return render(
            self.request,
            self.template_name,
            self.get_context_data(form=form),
        )


class DeleteOrderView(DeleteView):
    """Удаление приказа (подтверждение в модальном окне)."""

    model = Order
    template_name = 'orders/includes/inc__modal_delete_order.html'
    success_url = reverse_lazy('orders:index')
    success_message = 'Приказ успешно удален.'

    def get(self, request, *args, **kwargs):
        try:
            self.object = self.get_object()
            # ЛОГИРОВАНИЕ: открытие формы удаления
            action_logger.info(
                f"ОТКРЫТИЕ: Пользователь "
                f"'{get_display_username(request)}' открыл подтверждение "
                f"УДАЛЕНИЯ приказа ID: {self.object.pk}."
            )
            context = self.get_context_data(object=self.object)
            return render(request, self.template_name, context)
        except Http404:
            # get_object() преобразует DoesNotExist в Http404.
            action_logger.warning(
                f"ПРОВАЛ: Попытка открыть форму удаления "
                f"несуществующего приказа с PK={kwargs.get('pk')} "
                f"пользователем "
                f"'{get_display_username(request)}'."
            )
            return HttpResponse('Приказ не найден.', status=404)

    def post(self, request, *args, **kwargs):
        try:
            self.object = self.get_object()
            document_number = self.object.document_number
            pk_to_delete = self.object.pk
            success_url = self.get_success_url()
            self.object.delete()

            # ЛОГИРОВАНИЕ: успешное удаление
            action_logger.info(
                f"УСПЕХ: Пользователь "
                f"'{get_display_username(request)}' подтвердил и выполнил "
                f"УДАЛЕНИЕ приказа №{document_number} "
                f"(ID: {pk_to_delete})."
            )

            if is_ajax_request(request):
                return JsonResponse(
                    {'success': True, 'redirect_url': success_url})
            return HttpResponseRedirect(success_url)
        except Http404:
            # ЛОГИРОВАНИЕ: объект не найден.
            # get_object() преобразует DoesNotExist в Http404.
            action_logger.warning(
                f"ПРОВАЛ: Попытка POST-удаления несуществующего приказа "
                f"с PK={kwargs.get('pk')} "
                f"пользователем "
                f"'{get_display_username(request)}'."
            )
            if is_ajax_request(request):
                return JsonResponse(
                    {'success': False, 'error': 'Приказ не найден.'},
                    status=404,
                )
            return HttpResponse('Приказ не найден.', status=404)
        except Exception as exc:  # noqa: BLE001 - логируем и отвечаем 500
            # ЛОГИРОВАНИЕ: критическая ошибка сервера
            error_logger.error(
                f"КРИТИЧЕСКАЯ ОШИБКА: при удалении приказа "
                f"PK={kwargs.get('pk')} "
                f"пользователем "
                f"'{get_display_username(request)}': {exc}",
                exc_info=True,
            )
            if is_ajax_request(request):
                return JsonResponse(
                    {'success': False, 'error': 'Ошибка сервера.'},
                    status=500,
                )
            return HttpResponse('Внутренняя ошибка сервера.', status=500)


class ExportToExcelView(OrderQuerysetMixin, View):
    """Выгрузка отфильтрованного реестра в Excel."""

    DOC_TYPE_CHOICES = dict(Order.DOC_TYPE_CHOICES)

    def get(self, request, *args, **kwargs):
        selected_fields = request.GET.getlist('fields')
        # ЛОГИРОВАНИЕ: инициализация экспорта
        action_logger.info(
            f"ЭКСПОРТ: Пользователь '{get_display_username(request)}' "
            f"инициировал экспорт. "
            f"Выбраны поля: {', '.join(selected_fields)}."
        )
        if not selected_fields:
            # ЛОГИРОВАНИЕ: экспорт отменен (нет полей)
            action_logger.warning(
                f"ПРОВАЛ: Экспорт отменен. Пользователь "
                f"'{get_display_username(request)}' не выбрал ни одного "
                f"поля для экспорта."
            )
            return HttpResponse(
                'Ошибка: не выбрано ни одного поля для экспорта.',
                status=400,
            )

        try:
            queryset = self.get_filtered_queryset(request)

            headers = []
            valid_field_names = []
            for field_name, field_label in EXPORT_FIELD_MAP.items():
                if field_name in selected_fields:
                    headers.append(field_label)
                    valid_field_names.append(field_name)

            if not valid_field_names:
                # ЛОГИРОВАНИЕ: выбраны только неизвестные поля
                action_logger.warning(
                    f"ПРОВАЛ: Экспорт отменен. Пользователь "
                    f"'{get_display_username(request)}' выбрал только "
                    f"неизвестные поля для экспорта."
                )
                return HttpResponse(
                    'Ошибка: не выбрано ни одного корректного поля '
                    'для экспорта.',
                    status=400,
                )

            orders_data = queryset.values_list(*valid_field_names)

            workbook = openpyxl.Workbook()
            sheet = workbook.active
            sheet.append(headers)

            try:
                doc_type_index = valid_field_names.index('doc_type')
            except ValueError:
                doc_type_index = None

            for order_tuple in orders_data:
                row = list(order_tuple)
                for index, value in enumerate(row):
                    if isinstance(value, date):
                        row[index] = value.strftime('%d.%m.%Y')
                    elif index == doc_type_index and value:
                        row[index] = self.DOC_TYPE_CHOICES.get(value, value)
                    elif value is None:
                        row[index] = ''
                sheet.append(row)

            response = HttpResponse(
                content_type=(
                    'application/vnd.openxmlformats-officedocument.'
                    'spreadsheetml.sheet'
                ),
            )
            response['Content-Disposition'] = (
                'attachment; filename=orders_export.xlsx'
            )
            workbook.save(response)

            # ЛОГИРОВАНИЕ: успешный экспорт
            action_logger.info(
                f"УСПЕХ: Пользователь '{get_display_username(request)}' "
                f"успешно экспортировал {len(orders_data)} приказов."
            )
            return response

        except Exception as exc:  # noqa: BLE001 - логируем и отвечаем 500
            # ЛОГИРОВАНИЕ: критическая ошибка экспорта
            error_logger.error(
                f"КРИТИЧЕСКАЯ ОШИБКА: при экспорте приказов "
                f"пользователем "
                f"'{get_display_username(request)}': {exc}",
                exc_info=True,
            )
            return HttpResponse(
                'Внутренняя ошибка сервера при экспорте.',
                status=500,
            )


@require_GET
def log_ui_click(request):
    """Логирует простые UI-действия, например открытие модальных окон."""
    if not is_ajax_request(request):
        return JsonResponse({'status': 'not an ajax request'}, status=400)

    user = get_display_username(request)
    action_type = request.GET.get('action_type', 'Неизвестное UI-действие')

    # Используем тот же логгер, что и для других действий
    action_logger.info(
        f"UI ДЕЙСТВИЕ: Пользователь '{user}' "
        f"выполнил: {action_type}."
    )
    return JsonResponse({'status': 'logged'})
