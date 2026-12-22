# Матрица совместимости и среда Phase 0

Дата проверки — 10 декабря 2026 г. Точные версии прямых зависимостей находятся в манифестах. `frontend/package-lock.json`, `frontend/src-tauri/Cargo.lock` и `backend/uv.lock` фиксируют разрешённые деревья. Результаты повторной проверки нативных требований приведены в [аудите Phase 1A](#аудит-phase-1a).

## Каркас

| Компонент | Выбор | Основание |
|---|---|---|
| Node.js/npm | 24 LTS / 11.x | На хосте 24.11.1 и 11.6.2. Vite 8 требует Node.js ^20.19 или ≥22.12. Для разработки и релиза используется актуальный security patch LTS-линейки. [Node.js LTS](https://nodejs.org/en/about/previous-releases), [Vite](https://vite.dev/guide/) |
| React, Vite, TypeScript | React/React DOM 19.3.1, Vite 8.4.2, React plugin 6.3.1, TypeScript 7.0.2 | React plugin объявляет Vite 8 в peer dependencies. Браузер и конфигурация Vite имеют раздельную проверку TypeScript strict. TypeScript используется через CLI. [React](https://react.dev/versions), [TypeScript 7](https://devblogs.microsoft.com/typescript/announcing-typescript-7-0/), [плагин React](https://www.npmjs.com/package/@vitejs/plugin-react/v/6.3.1) |
| Windows shell | Rust 1.100.1, Tauri CLI/crate 2.13.0, tauri-build 2.8.0, MSVC x64, WebView2 Evergreen | Cargo разрешил совместимое дерево для закреплённого Rust stable. Нативная сборка требует MSVC и Windows SDK. [Релизы Tauri](https://v2.tauri.app/release/), [требования Windows](https://v2.tauri.app/start/prerequisites/) |
| Python | CPython 3.13 x64, uv 0.13.14 | Проверка на 3.13.4. Выбор вместо исходного ориентира 3.12 позволяет работать с имеющимся интерпретатором и сохраняет поддержку wheels выбранных драйверов. Ветка получает обновления безопасности дольше 3.12. [Версии Python](https://devguide.python.org/versions/), [uv lock](https://docs.astral.sh/uv/concepts/projects/sync/) |
| FastAPI | FastAPI 0.166.0, Uvicorn 0.56.0, Pydantic 2.14.4 | Метаданные проектов допускают Python 3.13, зависимости разрешены и установлены через uv. [FastAPI](https://pypi.org/project/fastapi/0.166.0/), [Uvicorn](https://pypi.org/project/uvicorn/0.56.0/), [Pydantic](https://pypi.org/project/pydantic/2.14.4/) |

## Интерфейс Phase 2A

TanStack Query 5.108.7 и Zustand 5.1.0 проверены с React 19.3.1, TypeScript 7.0.2 и Vite 8.4.2. Inter Variable и JetBrains Mono Variable закреплены на Fontsource 5.3.1. Vite собирает четыре WOFF2-подмножества для кириллицы и латиницы вместе с лицензиями. Системные цветовые режимы, `light-dark()`, HTML `dialog` и CSS-переходы проверены в Windows WebView2 Evergreen. [Результаты Phase 2A](../PROGRESS.md#phase-2a--design-system--app-shell).

## Appearance Studio в Phase 2C

Студия использует существующие React, Tauri IPC, WebView2, FastAPI, Pydantic, SQLAlchemy Core и Alembic с теми же lock-файлами. В WebView2 на Windows 11 проверены вложенная цветовая схема для предпросмотра, нативные контролы, система токенов CSS и приоритет системного reduced motion. Миграция SQLite проверена с предыдущими ревизиями и при отказе записи. [Результаты Phase 2C](../PROGRESS.md#phase-2c--appearance-studio).

## Discovery Engine в Phase 2E

Windows-провайдеры используют стандартные библиотеки CPython 3.13 `ctypes` и `winreg`. Для системных диалогов Tauri приложение напрямую использует уже закреплённый `windows` 0.62.2 с COM и Shell API. Новых версий npm и Python-зависимостей этот этап не вводит. [Результаты Phase 2E](../../Phase%202E/README.md)

## Компоненты следующих этапов

| Область | Выбранное семейство или кандидат | Что осталось проверить |
|---|---|---|
| Данные и хранение | SQLAlchemy 2.1.10, Alembic, SQLGlot, keyring, psutil. pandas при появлении сценария обработки | Миграции приложения, платформенные зависимости, лимиты памяти, диалекты и bundled binaries. [SQLAlchemy](https://www.sqlalchemy.org/download.html) |
| SQL Guard | SQLGlot 30.41.0, pure Python wheel | Закреплён в `uv.lock`. Проверен на CPython 3.13 x64 с разборами SQLite, PostgreSQL и T-SQL. [SQLGlot 30.41.0](https://pypi.org/project/sqlglot/30.41.0/) |
| PostgreSQL | `psycopg[binary]` 3.3.10 | На Windows x64 проверен реальный PostgreSQL 17.6 с TLS и отдельной ролью. PyInstaller включает libpq и DLL из wheel. [psycopg-binary](https://pypi.org/project/psycopg-binary/3.3.10/) |
| SQL Server | `pyodbc` 5.5.0, ODBC Driver 18 x64 | Driver 18 обнаружен из CPython 3.13 x64. Проверен вызов драйвера с недоступным loopback-адресом. Для успешного входа требуются тестовый SQL Server и доверенный сертификат. [pyodbc](https://pypi.org/project/pyodbc/5.5.0/) · [Microsoft ODBC Driver](https://learn.microsoft.com/en-us/sql/connect/odbc/download-odbc-driver-for-sql-server) |
| SQLite | `sqlite3` из CPython, SQLAlchemy SQLite dialect | Версия SQLite хоста — 3.49.1. Требуются отдельные тесты миграций, URI read-only и блокировок источника |
| UI | Tailwind CSS 4, Radix UI/shadcn, Lucide, Motion, Zustand, TanStack Query/Table/Virtual, ECharts, React Flow, Monaco, React Hook Form, Zod, i18next | Версии пакетов фиксируются после проверки peer dependencies React 19 и Vite 8. Vitest, React Testing Library, Playwright и позднее Storybook добавляются вместе с соответствующими проверками |
| Модели | Ollama и OpenAI-compatible адаптер на HTTPX. Transformers и Sentence Transformers опциональны при обоснованной задаче | Контракты structured output и взаимодействие с моделью покрываются тестами по выбранным версиям. Облако и крупные веса требуют согласия |
| Упаковка | PyInstaller 6.22.3 и Tauri NSIS x64 | Опубликован Windows x64 wheel PyInstaller для поддерживаемой ветки Python. Требуются сборка sidecar и smoke на чистой Windows. [PyInstaller](https://pypi.org/project/pyinstaller/6.22.3/), [NSIS в Tauri](https://v2.tauri.app/distribute/windows-installer/) |

## Наблюдения на хосте в Phase 0

- Windows 11 25H2 x64, build 26200.9457. WebView2 присутствует. Visual Studio 2022 Community установлена. Компонент MSVC x64/x86 и библиотеки Windows SDK для сборки в стандартном расположении не обнаружены. Rust и uv были получены в изолированную локальную папку для Phase 0. [Идентификация сборок Windows](https://learn.microsoft.com/en-us/windows/release-health/windows11-release-information).
- Docker CLI 29.9.2 и Compose 5.6.1 доступны. Docker Desktop Linux Engine не ответил через локальный named pipe. `psql` 17.6 обнаружен. Зарегистрирован ODBC Driver 17, версия 18 не обнаружена. Ollama не обнаружен в PATH. Подключения к пользовательским БД или AI API в проверку не входят.
- Windows 10 x64 требует отдельного теста на обслуживаемой редакции или с ESU и установленным WebView2 Evergreen. [Жизненный цикл Microsoft Windows](https://learn.microsoft.com/en-us/lifecycle/faq/windows).

## Результаты проверок

Phase 0.

- **Frontend.** Biome и обе проверки TypeScript прошли. Vite собрал production-артефакты и отдал собранный HTML при локальной HTTP-проверке.
- **Backend.** Lock-файл согласован с манифестом, pytest прошёл (1 тест), Ruff и mypy прошли. Запущенный Uvicorn ответил по `GET /health` кодом 200 и JSON `{"status":"ok"}`. SQLAlchemy и PyInstaller импортированы в изолированной проверке CPython 3.13.4.
- **Tauri.** Cargo.lock сформирован, форматирование Rust и валидация конфигурации по схеме Tauri 2.13.0 прошли. Нативная компиляция остановилась на отсутствии линкера MSVC `link.exe`.

## Аудит Phase 1A

| Компонент | Состояние на проверенном хосте |
|---|---|
| ОС | Windows 11 25H2 x64, build 26200.9457 |
| Rust / Cargo | 1.100.1 из локального toolchain. Host и установленная цель — `x86_64-pc-windows-msvc` |
| Tauri | CLI 2.13.0, crate 2.13.0, tauri-build 2.8.0. Конфигурация проходит JSON Schema закреплённого CLI |
| MSVC | Visual Studio Community 2022 17.14.39, MSVC v143 14.44.35207. `cl.exe` и `link.exe` разрешаются из `HostX64\x64` в Developer PowerShell |
| Windows SDK | 10.0.26100.0. Проверены `rc.exe`, `Windows.h`, `kernel32.lib` и `ucrt.lib` для x64 |
| WebView2 Runtime | Зарегистрированная версия 158.0.4370.61. React отобразился в нативном окне dev-сборки |
| Frontend / Backend | Node 24.11.1, npm 11.6.2, CPython 3.13.4. Сборка Vite, проверки типов, Biome, pytest, Ruff и mypy прошли |

`cargo check`, dev-сборка и production-сборка Windows x64 прошли после установки компонентов Windows. Обе сборки штатно закрылись. Production-бинарник показал встроенный React при отключённом Vite. [Порядок установки](setup.md#установка-msvc-и-windows-sdk) · [Результаты и критерии Phase 1A](../PROGRESS.md#phase-1a--native-windows-runtime).

## Phase 1B.1

Dev-sidecar использует CPython 3.13 x64 из `backend/.venv` и существующие FastAPI/Uvicorn. Rust использует закреплённые `reqwest` 0.13.5 с HTTP без TLS, `getrandom` 0.4.4, `serde`, `serde_json` и `windows-sys` 0.61.2. HTTP-клиент обращается только к проверке готовности на IPv4 loopback, а Windows API управляет деревом дочерних процессов. [Запуск и тесты](setup.md#команды-каркаса)

## Phase 1B.2

SQLAlchemy 2.1.10 и Alembic 1.20.1 закреплены в `uv.lock`. SQLite входит в CPython 3.13.4 на проверенном хосте. Node-клиент `@tauri-apps/api` 2.13.0 совпадает с версией Tauri. Его объявления используют `Symbol.asyncDispose`, поэтому TypeScript включает `ESNext.Disposable` при сохранении прежней цели компиляции. Rust и TypeScript получают контракт из OpenAPI FastAPI через скрипт на Python без дополнительных зависимостей генерации. [Требования Tauri](https://v2.tauri.app/start/prerequisites/) · [SQLAlchemy](https://www.sqlalchemy.org/download.html).

## Phase 1B.3

Windows x64 сборка использует CPython 3.13.4 и PyInstaller 6.22.3 из группы `packaging` в `uv.lock`. Cargo.lock фиксирует Tauri single-instance 2.5.5 и window-state 2.5.1. Tauri 2.13.0 использовал NSIS 3.13 и nsis_tauri_utils 0.6.1. Установщик разворачивает приложение текущему пользователю и при необходимости скачивает WebView2 Evergreen. Проверена Windows 11 25H2 с WebView2 158.0.4370.61. [Выпуски Tauri](https://v2.tauri.app/release/) · [Требования PyInstaller](https://pyinstaller.org/en/stable/) · [Инструкция сборки](packaging.md).
