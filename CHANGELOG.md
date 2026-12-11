# История изменений

## Снимок перед Phase 2C

- Собраны и проверены нативный Windows runtime, Python sidecar, типизированный IPC, SQLite, PyInstaller и NSIS.
- Реализованы Spatial Edition, Welcome, Overview, Data Sources и Settings. Данные и настройки проверены в Windows WebView2.
- Хронология работ и состав проверок зафиксированы в [отчёте](docs/PROGRESS.md).

## Phase 0 — архитектура и подготовка

- Спроектированы modular monolith, жизненный цикл Tauri/Python sidecar, границы доступа к данным и стратегия упаковки.
- Добавлены независимые каркасы React/Vite и FastAPI и конфигурация окна Tauri.
- Добавлены правила разработки, технические руководства, ADR, дорожная карта и базовые команды проверки.
