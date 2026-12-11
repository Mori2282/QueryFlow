# Сборка и распространение Windows x64

## Артефакты и команды

Откройте **Developer PowerShell for VS 2022** с целевой архитектурой x64. Требуются MSVC v143, Windows SDK, Rust 1.100.1 MSVC, Node.js 24 с npm 11 и uv с CPython 3.13 x64. [Подготовка Windows](setup.md)

Из корня QueryFlow выполните команду сборки.

```powershell
./scripts/build-windows.ps1
```

Скрипт синхронизирует lock-файлы, проверяет backend, контракты и frontend, собирает PyInstaller sidecar, запускает Rust-тесты включая тест готового EXE и вызывает Tauri bundling. Артефакты версии 0.1.0 появляются в `dist/windows/release/`.

| Файл | Назначение |
|---|---|
| `QueryFlow_0.1.0_x64-setup.exe` | NSIS для установки текущему пользователю |
| `queryflow.exe`, `queryflow-backend.exe` | Пара для запуска из одной папки на Windows с WebView2 |

Скрипт выводит размеры и SHA-256 установщика. Сборка использует сеть для загрузки недостающих пакетов и штатных инструментов NSIS. Локальные бинарники и промежуточные файлы находятся в игнорируемых каталогах.

Две сборки для проверки обновления с изолированным идентификатором:

```powershell
./scripts/build-windows.ps1 -Smoke -SmokeVersion 0.1.0
./scripts/build-windows.ps1 -Smoke -SmokeVersion 0.1.1
```

Проверочные установщики имеют собственное имя `QueryFlow Phase 1B3 Smoke`. Их данные находятся в `%APPDATA%\io.github.mori2282.queryflow.phase1b3`, отдельно от данных обычной установки.

## Установка и эксплуатация

Запустите `QueryFlow_0.1.0_x64-setup.exe`, завершите установку и откройте QueryFlow из меню «Пуск». В Windows Settings → Apps будет запись QueryFlow с версией. Установка NSIS настроена на текущего пользователя. Если WebView2 Evergreen отсутствует, установщик скачивает bootstrapper Microsoft. В этом случае нужен интернет. На машине с установленным WebView2 локальный установщик содержит компоненты QueryFlow. [Режимы установки WebView2](https://v2.tauri.app/distribute/windows-installer/)

Установщик этой итерации без цифровой подписи. Windows SmartScreen может показать предупреждение. Python, Node.js, Rust, Visual Studio, Git и uv относятся к среде сборки. Запуск установленной пары использует встроенный Python и системный WebView2.

SQLite и файл геометрии окна находятся в каталоге Tauri `%APPDATA%\io.github.mori2282.queryflow`. Обновление и переустановка используют этот каталог повторно. При интерактивном удалении сохраняйте данные, если планируете вернуться к приложению. Диагностика `storage_unavailable` означает, что каталог или файл SQLite недоступен либо миграция завершилась ошибкой. Исходная БД остаётся на месте.

## Устройство упаковки

Dev-запуск `npm.cmd run tauri -- dev` использует `backend/.venv`. Release разрешает `queryflow-backend.exe` в Tauri resource directory. Конфигурация `tauri.production.conf.json` включает `externalBin`. Во время сборки используется файл с суффиксом `x86_64-pc-windows-msvc`, а в установленной папке имя без суффикса. Если EXE отсутствует, окно сообщает об этом через диагностику backend. [Tauri externalBin](https://v2.tauri.app/develop/sidecar/)

`backend/queryflow-backend.spec` собирает PyInstaller 6.22.3 в режиме `onefile`. У `onedir` меньше работы при запуске, но для установки следовало бы доставлять всё дерево вспомогательных DLL и Python-модулей. Для `onefile` измеряется время авторизованного health с тем же лимитом запуска. Alembic-файлы включены в `app/migrations` и находятся относительно `app/storage.py` через `__file__` во frozen-процессе. Режим `console=True` сохраняет stdin/stdout. Rust использует `CREATE_NO_WINDOW` и присоединяет приостановленный процесс к Windows Job Object перед запуском. Дочерний процесс bootloader остаётся в том же Job Object. [PyInstaller runtime paths](https://pyinstaller.org/en/stable/runtime-information.html)
