# Реестр приказов и распоряжений (Order Registry)

Веб-приложение на базе Django 5.2 для автоматизации учета, хранения и поиска организационно-распорядительных документов (приказов и распоряжений).

Приложение предоставляет интерфейс для работы с реестром документов, поддерживает загрузку скан-копий (PDF), массовый импорт исторических данных из Excel, экспорт в Excel и гибкую систему фильтрации.

## ✨ Ключевые возможности

* **Учет документов**: разделение на «Приказы» и «Распоряжения»; карточка документа содержит номер, дату издания, наименование, подписанта, ответственного исполнителя, отметки о передаче на исполнение/хранение, номер геральдического бланка и примечание.
* **Файловое хранилище**: загрузка скан-копий с автоматическим именованием файлов (формат: `тип_номер_дата.pdf`) и распределением по папкам `год/месяц/`.
* **Импорт данных**: массовая загрузка реестра из Excel с автоматическим подбором сканов из указанной папки (`load_orders`).
* **Экспорт**: выгрузка реестра в Excel с возможностью выбора конкретных полей для отчета.
* **Поиск и фильтрация**:
  * полнотекстовый поиск по наименованию документа с ранжированием результатов (PostgreSQL, `SearchVector`/`SearchRank`);
  * регистронезависимый поиск подстроки для SQLite (через кастомную Unicode-функцию `UNICODE_LOWER`, корректно работает с кириллицей);
  * фильтрация по году, виду документа и точному номеру.
* **Аутентификация**: стандартный механизм аутентификации Django с кастомной моделью пользователя (`users.User`); страница входа — `/accounts/login/`. Все действия пользователей (вход, поиск, просмотр, скачивание, создание/редактирование) попадают в журнал.
* **Логирование**: подробный журнал действий пользователей и системных ошибок с ежедневной ротацией (см. раздел «Логирование»).
* **Интерфейс**: адаптивный UI на Bootstrap 5 (`django-bootstrap5`), модальные окна с AJAX-взаимодействием (jQuery).

> **Примечание.** В настоящее время представления реестра доступны без аутентификации (обработчик `Anonymous` учитывается в логах); ограничение доступа через `login_required` — в планах развития.

## 🛠 Технологический стек

* Python 3.11+
* Django 5.2.8
* PostgreSQL (рекомендуется для продакшена) / SQLite (для разработки и тестов)
* Pandas & OpenPyXL (обработка Excel)
* django-bootstrap5, django-widget-tweaks (формы и разметка)
* python-dotenv (конфигурация через `.env`)
* Bootstrap 5, jQuery (frontend)

## 🚀 Установка и запуск

### 1. Клонирование репозитория

```bash
git clone https://github.com/evlx87/OrderRegistry.git
cd OrderRegistry
```

### 2. Создание и активация виртуального окружения

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# Linux / macOS
source .venv/bin/activate
```

### 3. Установка зависимостей

```bash
pip install -r requirements.txt
```

Дополнительно для разработки (тесты, проверка стиля кода):

```bash
pip install -r requirements-dev.txt
```

### 4. Настройка переменных окружения

Скопируйте пример конфигурации и заполните его:

```bash
# Windows
copy env.sample .env

# Linux / macOS
cp env.sample .env
```

Пример `.env`:

```dotenv
SECRET_KEY="очень-длинный-случайный-ключ-генерируйте-новый!"
DEBUG=True

# Разрешённые хосты (через запятую без пробелов)
ALLOWED_HOSTS="127.0.0.1,localhost"

# База данных. Если DB_ENGINE пустой или не задан — используется SQLite.
DB_ENGINE="django.db.backends.postgresql"
DB_NAME="order_registry_db"
DB_USER="your_postgres_user"
DB_PASSWORD="your_postgres_password"
DB_HOST="localhost"
DB_PORT=5432

# Название вашей организации (отображается в шапке)
ORGANIZATION_NAME="ООО «Рога и Копыта»"
```

Критические настройки:

* `SECRET_KEY`: обязательно смените на свой уникальный ключ.
* `DB_ENGINE`: пустое значение — приложение автоматически переключается на SQLite (`db.sqlite3` в корне проекта), внешний сервер БД не нужен.
* `ORGANIZATION_NAME`: название, отображаемое в шапке сайта.

### 5. Подготовка базы данных

Примените миграции:

```bash
python manage.py migrate
```

⚠️ **Важно: создание таблицы кэша.** Проект использует кэширование в базе данных
(список лет для фильтрации и т.д., бэкенд `DatabaseCache`). Таблицу необходимо
создать отдельной командой:

```bash
python manage.py createcachetable
```

Без этого шага приложение выдаст ошибку вида `relation "orders_cache_table" does not exist` (PostgreSQL) или `no such table: orders_cache_table` (SQLite).

### 6. Суперпользователь и запуск

Создайте суперпользователя — это будет администратор системы (доступен `/admin/`):

```bash
python manage.py createsuperuser
```

Запустите сервер:

```bash
python manage.py runserver
```

Откройте в браузере: [http://127.0.0.1:8000](http://127.0.0.1:8000)

## 💻 Команды управления (Management Commands)

В проекте реализованы кастомные команды для автоматизации рутинных задач.
Они запускаются через `python manage.py <команда>`.

### 1. `load_orders` — массовый импорт из Excel

Основная команда для переноса базы приказов из Excel-таблицы в приложение с одновременным прикреплением скан-копий.

**Синтаксис:**

```bash
python manage.py load_orders <путь_к_excel> <путь_к_папке_со_сканами>
```

**Аргументы:**

* `excel_path`: путь к файлу `.xlsx`.
* `pdf_dir`: путь к папке, где лежат PDF-файлы сканов.

**Как это работает:**

* Читает Excel и сопоставляет столбцы с полями модели `Order`; некорректные значения (пустые даты, NaN) в БД не попадают.
* Ищет файл скана в указанной папке по шаблонам имени (`Приказ <номер>.pdf`, `<тип> <номер>.pdf` и т.п.).
* Если приказ с таким номером уже есть — обновляет его данные, если нет — создает новый.
* Файлы сканов копируются в `media/orders_scan/YYYY/MM/`.
* Ошибки по отдельным строкам не прерывают импорт: проблемные записи пропускаются, а в конце выводится сводка (создано/обновлено/пропущено).

**Пример:**

```bash
python manage.py load_orders data/registry_2023.xlsx C:/Archive/Scans2023/
```

### 2. `make_excel_template` — создание шаблона для импорта

Генерирует пустой Excel-файл с правильными заголовками, который можно заполнить данными и затем загрузить через `load_orders`.

**Синтаксис:**

```bash
python manage.py make_excel_template [--output-dir OUTPUT_DIR]
```

**Опции:**

* `--output-dir`: (необязательно) папка для сохранения файла; по умолчанию — корень проекта.

**Пример:**

```bash
python manage.py make_excel_template --output-dir ./documents
```

### 3. `create_json` — конвертация данных (legacy)

Служебная команда для преобразования специфичного JSON-формата (из старых систем) в формат, пригодный для фикстур или дальнейшей обработки. Также проверяет наличие сканов.

**Синтаксис:**

```bash
python manage.py create_json <папка_со_сканами>
```

**Логика:**

* Берет данные из `json/output.json` (директория задается в настройках, `JSON_FILES_DIR`).
* Преобразует даты, проверяет наличие файлов сканов в указанной папке.
* Сохраняет результат в `json/orders2024.json`.
* При отсутствии входного файла выводит понятное сообщение вместо traceback.

### 4. `make_json` — генерация JSON-шаблона

Создает файл-пример `json/order_template.json` с одним объектом. Полезно, чтобы понять структуру данных модели.

**Синтаксис:**

```bash
python manage.py make_json
```

## ✅ Тесты и качество кода

Код проекта покрыт тестами на **100%** (строки и ветвления) и соответствует стандарту PEP8.

### Установка инструментов разработки

```bash
pip install -r requirements-dev.txt
```

Состав: `flake8` (проверка стиля) и `coverage` (покрытие тестами).

### Запуск тестов

Тесты работают на SQLite в памяти и **не требуют внешнего сервера БД**
(отдельная конфигурация `config/test_settings.py`):

```bash
python manage.py test --settings=config.test_settings
```

Текущее состояние: **111 тестов**, все проходят.

### Покрытие тестами

```bash
coverage run manage.py test --settings=config.test_settings
coverage report
```

Ожидаемый результат — 100% покрытие строк и ветвлений всего кода проекта
(миграции и сами тесты исключены из отчета; конфигурация — `.coveragerc`).

### Проверка стиля кода (PEP8)

```bash
flake8 .
```

Конфигурация — в файле `setup.cfg` (максимальная длина строки 79 символов).

## 📝 Логирование

Система ведет подробные логи в директории `logs/` (создается автоматически).

1. **`logs/orders_logs.log`** — основной файл логов:
   * ротация ежедневно в полночь (`TimedRotatingFileHandler`);
   * хранится 30 дневных архивов;
   * в режиме `DEBUG=True` логи выводятся только в консоль.
2. **Логгеры и уровни**:
   * `user_actions_logger` (INFO): действия пользователей — вход, поиск, просмотр карточки, скачивание, создание/редактирование/удаление; для анонимных пользователей имя записывается как `Anonymous`;
   * `orders` (WARNING+): системные ошибки и сбои — ошибки валидации, проблемы с БД, отсутствующие файлы;
   * `orders_app`, `django` (INFO): служебные сообщения приложения и фреймворка.

## 🐳 Деплой в продакшн

Для стабильности, безопасности и производительности рекомендуется: PostgreSQL (БД), Gunicorn (WSGI-сервер) и Nginx (фронтенд-сервер/реверс-прокси).

### 1. Настройка продакшн-окружения

Убедитесь, что файл `.env` настроен для продакшена:

| Параметр | Значение | Описание |
|---|---|---|
| `DEBUG` | `False` | Отключите режим отладки из соображений безопасности |
| `SECRET_KEY` | новый сильный ключ | Используйте уникальный сгенерированный ключ |
| `ALLOWED_HOSTS` | `server_ip, yourdomain.com` | Список разрешенных IP-адресов или доменных имен |
| `DB_*` | PostgreSQL | Настройте подключение к промышленной БД |

### 2. Сбор статических файлов

В продакшене Django не должен раздавать статические файлы самостоятельно — это делает Nginx. Соберите все статические файлы:

```bash
python manage.py collectstatic
```

Файлы будут собраны в `STATIC_ROOT` (см. `config/settings.py`).

### 3. Настройка Gunicorn (WSGI-сервер)

#### Установка

```bash
pip install gunicorn
```

#### Тестовый запуск

```bash
# config — имя основного проекта Django
gunicorn config.wsgi:application --bind 0.0.0.0:8000
```

#### Настройка systemd (рекомендуется)

Создайте файл сервиса `/etc/systemd/system/orders.service`:

```ini
[Unit]
Description=Gunicorn instance for Order Registry
After=network.target

[Service]
User=www-data
WorkingDirectory=/path/to/project/OrderRegistry
Environment="PATH=/path/to/project/OrderRegistry/.venv/bin"
ExecStart=/path/to/project/OrderRegistry/.venv/bin/gunicorn config.wsgi:application \
  --workers 3 \
  --bind unix:/run/gunicorn/orders.sock

[Install]
WantedBy=multi-user.target
```

Активируйте сервис:

```bash
sudo systemctl daemon-reload
sudo systemctl start orders
sudo systemctl enable orders
```

### 4. Настройка Nginx (реверс-прокси и статика)

Создайте конфигурационный файл `/etc/nginx/sites-available/orders_registry.conf`:

```nginx
server {
    listen 80;
    server_name yourdomain.com;

    client_max_body_size 50M; # Максимальный размер загружаемого файла (сканы)

    # 1. Раздача статических файлов (CSS, JS)
    location /static/ {
        alias /path/to/project/OrderRegistry/static/;
    }

    # 2. Раздача медиа-файлов (сканы приказов)
    location /media/ {
        alias /path/to/project/OrderRegistry/media/;
    }

    # 3. Перенаправление остальных запросов на Gunicorn
    location / {
        include proxy_params;
        proxy_pass http://unix:/run/gunicorn/orders.sock;
    }
}
```

Активация и перезагрузка:

```bash
sudo ln -s /etc/nginx/sites-available/orders_registry.conf /etc/nginx/sites-enabled/
sudo nginx -t # Проверка синтаксиса
sudo systemctl restart nginx
```

## 🗂 Структура проекта

| Директория/файл | Описание |
|---|---|
| `config/` | Основной проект Django: `settings.py`, `urls.py`, `wsgi.py`, `asgi.py`, `test_settings.py` (конфигурация для тестов) |
| `orders/` | Основное приложение: модели, представления, формы, URL-маршруты, шаблоны, команды управления (`management/commands/`) и тесты |
| `users/` | Приложение пользователей: кастомная модель `User` (наследник `AbstractUser`), админка, шаблон страницы входа |
| `static/` | Статические файлы frontend (JS, CSS, изображения) |
| `media/` | Медиа-файлы: скан-копии приказов (`media/orders_scan/YYYY/MM/`) |
| `logs/` | Логи приложения (`orders_logs.log` и ротационные архивы) |
| `json/` | Служебные JSON-файлы команд импорта/конвертации (создается автоматически) |
| `manage.py` | Точка входа Django |
| `env.sample` | Пример файла переменных окружения |
| `requirements.txt` | Production-зависимости Python |
| `requirements-dev.txt` | Зависимости для разработки (flake8, coverage) |
| `setup.cfg` | Конфигурация flake8 (PEP8) |
| `.coveragerc` | Конфигурация coverage (исключения и порог 100%) |

## 🤝 Вклад в проект (Contributing)

Мы приветствуем улучшения и дополнения к функционалу.

* Форкните репозиторий.
* Создайте ветку от `main` (`git checkout -b feature/AmazingFeature`).
* Убедитесь, что тесты проходят и стиль соответствует PEP8:
  `python manage.py test --settings=config.test_settings` и `flake8 .`
* Зафиксируйте изменения (`git commit -m 'Add some AmazingFeature'`).
* Отправьте ветку в удаленный репозиторий (`git push origin feature/AmazingFeature`).
* Откройте **Pull Request** в ветку `main`.

## 📜 Лицензия

Проект распространяется под лицензией **MIT**. Подробности в файле [LICENSE](LICENSE).