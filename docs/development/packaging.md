# Сборка и распространение Windows x64

## Артефакты и команды

Откройте **Developer PowerShell for VS 2022** с целевой архитектурой x64. Требуются MSVC v143, Windows SDK, Rust 1.100.1 MSVC, Node.js 24 с npm 11 и uv с CPython 3.13 x64. [Подготовка Windows](setup.md)

Из корня QueryFlow выполните команду сборки.

```powershell
./scripts/build-windows.ps1
```

Скрипт синхронизирует lock-файлы, проверяет backend, контракты и frontend, собирает PyInstaller sidecar, запускает Rust-тесты включая тест готового EXE и вызывает Tauri bundling. Артефакты версии 0.2.3 появляются в `dist/windows/release/`.

| Файл | Назначение |
|---|---|
| `QueryFlow_0.2.3_x64-setup.exe` | NSIS для установки и обновления QueryFlow текущего пользователя |
| `queryflow.exe`, `queryflow-backend.exe` | Пара для запуска из одной папки на Windows с WebView2 |

Скрипт выводит размеры и SHA-256 установщика. Сборка использует сеть для загрузки недостающих пакетов и штатных инструментов NSIS. Локальные бинарники и промежуточные файлы находятся в игнорируемых каталогах.

Связанные DLL PostgreSQL и Python-модуль `pyodbc` включены в sidecar. Для профилей SQL Server установите Microsoft ODBC Driver 18 x64 отдельно. После сборки выполните `./scripts/test-postgres.ps1 -Packaged` на хосте с существующим PostgreSQL 17 и OpenSSL. Скрипт проверяет SQLite, PostgreSQL и сценарий недоступности SQL Server с упакованным бинарником. [Тестовые источники](../connectors/guide.md#тестовые-источники)

Проверенные установщики.

| Версия | Байты | SHA-256 |
|---|---:|---|
| 0.2.3 · Schema Explorer | 28 166 549 | `BB51CCBED8EDE89C755019B922E3B19477633D70D103213391C36BC7B3E268B1` |
| 0.2.3 · Database Connectors | 28 059 310 | `485B748738CC97AFF9F4766918707651B39273A6815E8BEC93966D9342E17B9F` |
| 0.2.3 · Connection Manager | 24 376 079 | `1CB088AC09125752A70CD331B382D583B7F1E48D8A79D8502F7F6BC531D59D02` |
| 0.2.3 · материалы и акценты Data Sources | 24 248 180 | `1A224DC8888224D05BC9D9B272EE9F985C84F09554075AFF6CB9C674C3E77861` |
| 0.2.3 · полировка Data Sources | 24 434 451 | `24EB0B15DEF4F8B7741198B0320863C9BD0D27FA9A57E865F122EE02E29B1242` |
| 0.2.3 | 24 249 614 | `7D30577C268F535059C3A65CED27D3C1FA6703C50DCD221EA6E45788CC1077E9` |
| 0.2.1 | 24 162 049 | `AD0936C0F05194DA46E117256471467C10822CDA4CE98D96C740F2EC535258BB` |
| 0.2.0 | 24 123 664 | `2561F2B62A4F838F5985DB7E3F7B9B0E8CB79654B2A0F227145EBCBAFC83EE45` |

Команды стенда для проверки обновления с изолированным идентификатором:

```powershell
./scripts/build-windows.ps1 -Smoke -SmokeVersion 0.1.0
./scripts/build-windows.ps1 -Smoke -SmokeVersion 0.1.1
```

Для локальных регрессий используйте отдельный dev-профиль или распакованную сборку. Проверочные установщики с собственной идентичностью предназначены для отдельного стенда. Пользователь получает принятые изменения обновлением QueryFlow под прежним именем и с прежним идентификатором.

## Установка и эксплуатация

Запустите `QueryFlow_0.2.3_x64-setup.exe` и завершите установку. При обновлении существующие ярлыки ведут в тот же каталог установки. При первой установке NSIS добавляет QueryFlow в меню «Пуск». На последнем экране доступна опция создания ярлыка на рабочем столе. В Windows Settings → Apps отображается QueryFlow с текущей версией. Установка выполняется для текущего пользователя. Если WebView2 Evergreen отсутствует, установщик скачает bootstrapper Microsoft. В этом случае нужен интернет. [Режимы установки WebView2](https://v2.tauri.app/distribute/windows-installer/)

Установщик этой итерации без цифровой подписи. Windows SmartScreen может показать предупреждение. Python, Node.js, Rust, Visual Studio, Git и uv относятся к среде сборки. Запуск установленной пары использует встроенный Python и системный WebView2.

SQLite и файл геометрии окна находятся в каталоге Tauri `%APPDATA%\io.github.mori2282.queryflow`. Обновление и переустановка используют этот каталог повторно. При интерактивном удалении сохраняйте данные, если планируете вернуться к приложению. Диагностика `storage_unavailable` означает, что каталог или файл SQLite недоступен либо миграция завершилась ошибкой. Исходная БД остаётся на месте.

## Проверка установленного приложения

Из `frontend/` запустите `node --test tests/packaged-startup.test.mjs`, затем откройте установленное приложение из процесса с переменной `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS='--remote-debugging-address=127.0.0.1 --remote-debugging-port=9231'`. Используйте отдельную тестовую среду. Обычный запуск не требует DevTools или Node.js. Переменная `QUERYFLOW_QA_PACKAGED_MODE` выбирает `welcome`, `overview`, `toggle`, `disabled`, `reduced`, `slow`, `failure`, `record` или `discovery`. Последний режим использует профиль с завершённым знакомством и проверяет отказ без согласия, выбор одного метода и фактический снимок упакованного backend.

## Устройство упаковки

Dev-запуск `npm.cmd run tauri -- dev` использует `backend/.venv`. Release разрешает `queryflow-backend.exe` в Tauri resource directory. Конфигурация `tauri.production.conf.json` включает `externalBin`. Во время сборки используется файл с суффиксом `x86_64-pc-windows-msvc`, а в установленной папке имя без суффикса. Если EXE отсутствует, окно сообщает об этом через диагностику backend. [Tauri externalBin](https://v2.tauri.app/develop/sidecar/)

Tauri помещает `icons/icon.ico` в QueryFlow.exe, установщик и деинсталлятор. Окно использует кадры из того же ресурса. NSIS устанавливает копию ICO под именем `queryflow-spatial.ico` и обновляет значок ярлыков QueryFlow. После записи установщик уведомляет Windows, чтобы обновить кэш значков Проводника и панели задач. AppUserModelID остаётся общим для окна и ярлыков. Для регенерации ICO и PNG выполните `node scripts/export-windows-icon.mjs` из корня проекта. [Windows SHChangeNotify](https://learn.microsoft.com/en-us/windows/win32/api/shlobj_core/nf-shlobj_core-shchangenotify)

`backend/queryflow-backend.spec` собирает PyInstaller 6.22.3 в режиме `onefile`. У `onedir` меньше работы при запуске, но для установки следовало бы доставлять всё дерево вспомогательных DLL и Python-модулей. Для `onefile` измеряется время авторизованного health с тем же лимитом запуска. Alembic-файлы включены в `app/migrations` и находятся относительно `app/storage.py` через `__file__` во frozen-процессе. Режим `console=True` сохраняет stdin/stdout. Rust использует `CREATE_NO_WINDOW` и присоединяет приостановленный процесс к Windows Job Object перед запуском. Дочерний процесс bootloader остаётся в том же Job Object. [PyInstaller runtime paths](https://pyinstaller.org/en/stable/runtime-information.html)
