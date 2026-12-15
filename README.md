# ТИМиМО · КАИРО

Локальный прототип 0.16.0. [Протокол сквозной проверки E на PostgreSQL](docs/acceptance.md). Откройте [рабочую область](http://127.0.0.1:8000/) после запуска сервера. Вход и безопасность аккаунта доступны на /auth/. Проверка состояния — /health/. Карта API — /api/v1/. [Интерфейс и браузерные тесты](docs/workspace.md) · [Задачи, проверка и приёмка](docs/tasks.md) · [Метрика принятых задач](docs/metrics.md) · [MCP через stdio](docs/mcp.md) · [Резервное копирование и восстановление](docs/recovery.md).

[REST API v1](docs/api.md) · [OpenAPI](docs/openapi.yaml) · [Аудит и закрытые файлы](docs/audit-storage.md) · [Очередь и Cron](docs/jobs.md) · [Реестр и связи](docs/objects.md) · [Вход, почта и TOTP](docs/auth.md) · [Управление модулями](docs/modules.md) · [Организации и роли](docs/access.md) · [Решения и контракты](docs/architecture.md) · [Схема и восстановление](docs/data.md) · [Угрозы и роли](SECURITY.md) · [Timeweb и VPS](docs/hosting.md) · [План Core](ROADMAP.md) · [Протокол](CHANGELOG.md)

## Запуск в PowerShell

Python 3.11 или 3.10. Первые три команды нужны для чистой установки. В текущей рабочей папке окружение уже подготовлено.

~~~powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pip check

$p = ".venv\Scripts\python.exe"
& $p scripts/init_local.py
& $p manage.py check
& $p manage.py migrate
& $p -m pytest -q
# При первом запуске в пустой БД создать оператора интерактивно
# & $p manage.py createsuperuser
& $p manage.py runserver 127.0.0.1:8000 --noreload
~~~

Открыть [проверку состояния](http://127.0.0.1:8000/health/). Ожидается {"status": "ok"}. Остановка Ctrl+C. Открыть [страницу входа](http://127.0.0.1:8000/auth/). Локальные ключи находятся в private/, письма с кодами в private/mail/. Не передавайте содержимое этих файлов другим пользователям. Файл .env не загружается. Для постоянной среды потребуется отдельная конфигурация и стабильный секрет. Не использовать реальные данные.

## Локальное обновление

Остановить сервер и Cron. Сохранить исходники, создать и проверить [зашифрованный снимок](docs/recovery.md). Установить зависимости новой версии в новом окружении, сохранить прежние ключи и выполнить scripts/init_local.py, выполнить manage.py migrate --plan и manage.py makemigrations --check --dry-run. Применить migrate на копии, выполнить тесты и только затем обновить рабочую БД. При сбое сохранить проблемный файл отдельно, вернуть прежний код, окружение и копию под исходным именем, проверить showmigrations и /health/. Для серверных данных см. [план восстановления](docs/data.md).

## Обработка событий

В отдельном окне PowerShell запустить одну ограниченную партию командой .venv\Scripts\python manage.py run_jobs --limit 50 --seconds 40. Для регулярной обработки использовать [пример Cron](deploy/cron.example). Команды диагностики и правила повторной доставки описаны в [инструкции оператора](docs/jobs.md).

## REST API

После запуска открыть [карту v1](http://127.0.0.1:8000/api/v1/). После входа доступны [организации](http://127.0.0.1:8000/api/v1/organizations/) и [OpenAPI JSON](http://127.0.0.1:8000/api/v1/schema/). Для проверки без запуска сервера использовать [снимок YAML](docs/openapi.yaml). [Аутентификация, фильтры, примеры и коды ошибок](docs/api.md).
