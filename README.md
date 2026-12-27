# QueryFlow

**Universal AI Data Workspace** · Discover. Connect. Ask.

QueryFlow — настольное рабочее пространство для аналитики на Windows. Целевой сценарий помогает бизнес-пользователю найти разрешённый источник данных, подключить его и задать вопрос по-русски или по-английски. Приложение готовит SQL для выбранного диалекта, объясняет его, проверяет политику доступа и после подтверждения показывает результат в таблице или графике.

Проект посвящён Text-to-SQL для систем бизнес-аналитики. Предпочтения, каталог, история и отчёты проектируются для локального хранения. Облачные модели будут доступны после явного согласия с объёмом передаваемых данных.

## Состояние проекта

В Phase 3.4 принят SQL Guard revision 5. Внутренний Query Executor поддерживает локальную SQLite и [выделенную PostgreSQL 17 с политикой DBA](Phase%203/3.5.2-postgres-executor.md). [Исполнение SQL Server](Phase%203/3.5.3-sqlserver-executor.md) проверено только на выделенном стенде с отдельной QA-сборкой. Штатный worker отклоняет исполнение для SQL Server и для PostgreSQL без политики DBA. [Приёмка Guard](Phase%203/3.4R-acceptance.md) · [Границы Query Executor](Phase%203/3.5-query-executor.md)

В блоке A Phase 3 доступен Schema Explorer. Он получает структуру выбранного источника, показывает таблицы, представления и связи и сохраняет разрешённые столбцы на текущий сеанс. SQLite и PostgreSQL проверены на синтетических источниках. Для SQL Server подтверждён повторяемый вход ODBC с TLS и проверены два снимка API упакованного sidecar в сессии читателя. [Отчёты Phase 3](Phase%203/README.md) · [Нативные снимки](docs/screenshots/phase-3/README.md)

В Phase 2G действие «Проверить подключение» запускает фоновую проверку сохранённых профилей SQLite, PostgreSQL и SQL Server. Проверка возвращает текущий результат и освобождает соединение. [Контрольные точки](Phase%202G/README.md) · [Нативные скриншоты](docs/screenshots/phase-2g/README.md)

Phase 2F добавила Connection Manager. Профили можно создавать, редактировать и удалять. Пароль хранится в Windows Credential Manager или в памяти текущего сеанса по явному выбору. [Контрольные точки](Phase%202F/README.md)

В Phase 2E экран Data Sources по явному согласию ищет локальные признаки PostgreSQL, SQL Server, SSMS и 1С. Можно выбрать методы, наблюдать результаты, отменить задание, проверить локальный файл или папку и подготовить черновик ручного подключения. [Phase 2E](Phase%202E/README.md)

QueryFlow 0.2.3 для Windows x64 включает Discovery Engine в основном приложении. При запуске Liquid Infinity сопровождает готовность локального сервиса и загрузку настроек, после чего открывается Welcome или Overview. [Руководство по установке](docs/development/packaging.md)

Phase 2C добавляет Appearance Studio для настройки темы, акцента, стекла, плотности и движения. Интерактивный предпросмотр показывает черновик, а кнопка «Сохранить» применяет его ко всему интерфейсу и сохраняет в SQLite через Tauri IPC. [Темы и персонализация](docs/design/THEME_ENGINE.md) · [Скриншоты студии](docs/screenshots/phase-2c/README.md).

Welcome открывается при первом запуске, затем рабочим экраном становится Overview с состоянием локального backend и SQLite. Data Sources сочетает локальное обнаружение и каталог интеграций. Settings сохраняет цветовой режим и язык. NSIS устанавливает приложение с упакованным Python sidecar для текущего пользователя. [Дизайн-система](docs/design/DESIGN_SYSTEM.md) · [Ход работ](docs/PROGRESS.md).

Первый снимок в Git включает архитектурную подготовку Phase 0, нативный runtime и упаковку Phase 1, оболочку Spatial Edition и четыре экрана Phase 2B. Хронология и результаты проверок этих этапов сохранены в отчёте о ходе работ. [Скриншоты](docs/screenshots/README.md) · [Лицензии ресурсов и зависимостей](docs/THIRD_PARTY.md).

## Установка Windows x64

Соберите локальный установщик командой `./scripts/build-windows.ps1` в x64 Developer PowerShell for VS 2022. Запустите `dist/windows/release/QueryFlow_0.2.3_x64-setup.exe`. Установка обновляет существующий QueryFlow и сохраняет локальный профиль. Откройте QueryFlow из меню «Пуск» или используйте существующий ярлык. Если WebView2 отсутствует, для загрузки bootstrapper нужен интернет. Установщик прототипа без цифровой подписи. [Сборка, установка и диагностика](docs/development/packaging.md)

## Системные требования и стек

Целевые системы — Windows 11 x64 и обслуживаемые конфигурации Windows 10 x64 с WebView2 Evergreen. Для нативной разработки нужны Rust 1.100.1 с целью `x86_64-pc-windows-msvc`, инструменты C++ и Windows SDK. Для отдельных frontend/backend-проверок подойдут Node.js 24 LTS с npm 11 и CPython 3.13 x64 с uv. Docker нужен для будущих интеграционных стендов. Релизный установщик должен доставлять необходимые компоненты QueryFlow конечному пользователю. [Матрица версий и проверок](docs/development/compatibility.md)

| Слой | Каркас | Целевое расширение |
|---|---|---|
| Desktop | Tauri 2, Rust, WebView2 | Узкий IPC, Python sidecar, NSIS |
| Интерфейс | React 19, TypeScript strict, Vite 8 | Obsidian Glass, Tailwind 4, Radix UI/shadcn, TanStack, ECharts, Monaco |
| Backend | FastAPI, Uvicorn, Pydantic 2, SQLAlchemy 2.1, Alembic, WinCred | SQLGlot и адаптеры источников |
| AI | Архитектурный контракт | Ollama и OpenAI-compatible API через абстракцию провайдера |

## Архитектура

Один Python modular monolith содержит бизнес-логику. Rust управляет sidecar и обращается к его авторизованному API. React использует именованные команды Tauri для диагностики, настроек и обнаружения. Хранилище SQLite находится в Tauri `app_data_dir`. Dev использует `.venv`, release использует упакованный EXE. [Обзор, компоненты и поток данных](docs/architecture/overview.md)

## Запуск каркаса

Из корня репозитория в PowerShell запустите frontend.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Откройте [страницу Vite](http://127.0.0.1:1420). Для нативного запуска остановите отдельный Vite и выполните команды ниже из корня проекта в **x64 Native Tools Command Prompt for VS 2022**. [Подготовка MSVC и Windows SDK](docs/development/setup.md#установка-msvc-и-windows-sdk)

```bat
cd backend
uv sync --locked
cd ..\frontend
npm.cmd ci
npm.cmd run tauri -- dev
```

Tauri самостоятельно поднимает Vite и запускает Python. Успешный запуск sidecar подтверждает строка `QueryFlow backend: ready` в терминале. Дождитесь статуса «Готов», измените тему или язык и нажмите «Сохранить». Данные по умолчанию сохраняются в `%APPDATA%\io.github.mori2282.queryflow\queryflow.sqlite3`. Для проверки с отдельной БД задайте `QUERYFLOW_DEV_DATA_PROFILE` перед dev-запуском. [Подробная настройка и проверка сборок](docs/development/setup.md)

## Источники данных, Ollama и Demo Mode

- **PostgreSQL** — для проверки нужны отдельная учётная запись и доверенный сертификат. По умолчанию TLS проверяет цепочку и имя сервера. [Доступ к PostgreSQL](docs/security/database-permissions.md#postgresql)
- **SQL Server** — проверка использует Microsoft ODBC Driver 18 x64 и TLS с доверенным сертификатом. Доступны пароль SQL Server и интегрированная Windows-аутентификация. [Доступ к SQL Server](docs/security/database-permissions.md#sql-server)
- **SQLite** — проверка только для чтения принимает локальный файл из нативного диалога. Для профилей Phase 2F выберите файл заново. [Требования к файлу](docs/connectors/guide.md#тестовые-источники)
- **Ollama** — после появления интеграции потребуется отдельно запущенный Ollama с выбранной моделью. Локальный URL по умолчанию — `http://127.0.0.1:11434`. [Настройка Ollama](docs/development/setup.md#ollama)
- **Demo Mode** — запланированы воспроизводимые синтетические сценарии «Образование» и «Розница». Текущая стартовая страница показывает диагностику backend и реальные локальные настройки.

## Проверки и benchmarks

Из `frontend/` выполните `npm.cmd run check` и `npm.cmd run build`. Из `frontend/src-tauri/` запустите `cargo test --locked`. Из `backend/` выполните `uv run --locked pytest`, `uv run --locked ruff check .`, `uv run --locked ruff format --check .`, `uv run --locked mypy app tests` и `uv run --locked python -m app.export_contracts --check`. Для обновления контрактов Rust и TypeScript используйте ту же команду без `--check`.

Benchmark runner и наборы появятся в Phase 6. Воспроизводимость, формат входных данных и правила сравнения определены в [методике](docs/benchmarks/methodology.md).

## Документация и roadmap

- [Текущий API и будущие контракты](docs/architecture/api.md)
- [Разработка коннекторов](docs/connectors/guide.md) и [модель угроз](docs/security/threat-model.md)
- [Дизайн-система Obsidian Glass](docs/design-system/obsidian-glass.md)
- [Упаковка для Windows](docs/development/packaging.md)
- [Архитектурные решения (ADR)](docs/decisions/README.md)
- [Дорожная карта и критерии MVP](ROADMAP.md) · [Статус проверок](docs/PROGRESS.md) · [История изменений](CHANGELOG.md) · [Правила разработки](AGENTS.md)
