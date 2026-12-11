# Development Setup

## Подготовка Windows

1. Проверьте Node.js 24 LTS и npm 11 командами `node --version` и `npm.cmd --version`. Для backend используйте CPython 3.13 x64 и uv 0.13.14 или совместимый патч линейки 0.13. Установите uv по официальной инструкции и проверьте `uv --version`. [Установка uv](https://docs.astral.sh/uv/getting-started/installation/).
2. Для Tauri подготовьте [компоненты MSVC и Windows SDK](#установка-msvc-и-windows-sdk). На новом компьютере установите Rust через rustup и убедитесь, что есть WebView2 Evergreen Runtime. [Требования Tauri](https://v2.tauri.app/start/prerequisites/).
3. Из `frontend/src-tauri/` запустите `rustc --version` и `cargo --version`. `rust-toolchain.toml` выбирает версию и MSVC target. Docker Desktop потребуется только для будущих интеграционных стендов.

## Установка MSVC и Windows SDK

1. Откройте **Visual Studio Installer** из меню «Пуск». У обнаруженной **Visual Studio Community 2022** нажмите **Изменить**. На машине без Visual Studio используйте самостоятельный **Build Tools for Visual Studio**. [Загрузка Build Tools](https://visualstudio.microsoft.com/downloads/#build-tools-for-visual-studio).
2. На вкладке **Рабочие нагрузки** выберите **Разработка классических приложений на C++** (Desktop development with C++). Идентификатор для Community — `Microsoft.VisualStudio.Workload.NativeDesktop`, для самостоятельных Build Tools — `Microsoft.VisualStudio.Workload.VCTools`. [Компоненты Community](https://learn.microsoft.com/en-us/visualstudio/install/workload-component-id-vs-community?view=visualstudio#desktop-development-with-c), [компоненты Build Tools](https://learn.microsoft.com/en-us/visualstudio/install/workload-component-id-vs-build-tools?view=visualstudio#desktop-development-with-c).
3. В **Отдельных компонентах** убедитесь, что выбраны **MSVC v143 — VS 2022 C++ x64/x86 build tools** (`Microsoft.VisualStudio.Component.VC.Tools.x86.x64` в Community 2022) и **Windows 11 SDK (10.0.26100.x)** (`Microsoft.VisualStudio.Component.Windows11SDK.26100`). Нажмите **Изменить** и дождитесь завершения установки. Если установщик попросит перезагрузку, перезагрузите Windows перед проверкой.
4. Откройте новый **x64 Native Tools Command Prompt for VS 2022**. Если ярлыка нет, запустите `VsDevCmd.bat -arch=amd64 -host_arch=amd64` в cmd из каталога `Common7\Tools` своей установки Visual Studio. [Командные оболочки Visual Studio](https://learn.microsoft.com/visualstudio/ide/reference/command-prompt-powershell).

В этом cmd проверьте, что `cl.exe` и `link.exe` указывают на каталог `Hostx64\x64` MSVC, а SDK предоставляет компилятор ресурсов, заголовок и библиотеки для x64.

```bat
where cl.exe
where link.exe
where rc.exe
echo %WindowsSdkDir%
echo %WindowsSDKVersion%
dir "%WindowsSdkDir%Include\%WindowsSDKVersion%\um\Windows.h"
dir "%WindowsSdkDir%Lib\%WindowsSDKVersion%\um\x64\kernel32.lib"
dir "%WindowsSdkDir%Lib\%WindowsSDKVersion%\ucrt\x64\ucrt.lib"
```

## Нативная проверка Phase 1A

Перейдите в корень репозитория в том же x64 Native Tools Command Prompt. Если Rust установлен в локальную папку Phase 0 и отсутствует в PATH, активируйте его только для текущего терминала.

```bat
set "RUSTUP_HOME=%CD%\.phase0-tools\rustup"
set "CARGO_HOME=%CD%\.phase0-tools\cargo"
set "PATH=%CARGO_HOME%\bin;%PATH%"
```

Сначала выполните `uv sync --locked` из `backend/` и вернитесь в корень проекта. Нативный dev-запуск использует `backend/.venv/Scripts/python.exe`. Проверьте закреплённый Rust и выполните проверку Cargo. `rustc -vV` должен показать host `x86_64-pc-windows-msvc`, а `rustup target list --installed` — такой же установленный target.

```bat
cd frontend\src-tauri
rustup show active-toolchain
rustc -vV
rustup target list --installed
cargo check --locked --target x86_64-pc-windows-msvc
cd ..
npm.cmd run tauri -- --version
npm.cmd run tauri -- dev
```

Tauri самостоятельно поднимает Vite на `127.0.0.1:1420`, поэтому перед запуском остановите отдельный экземпляр Vite, если он занимает порт. При приёмке должно открыться окно **QueryFlow**, в терминале появится `QueryFlow backend: ready`, а окно покажет версию приложения и загруженные настройки. Закройте окно кнопкой **X**. Обычное завершение sidecar подтверждает строка `QueryFlow backend: stopped`. При отказе sidecar заголовок окна покажет **Backend unavailable**, а операция «Обновить» выведет сообщение с идентификатором ошибки.

Для production-сборки из корня проекта используйте тот же x64 developer shell.

```powershell
./scripts/build-windows.ps1
```

Скрипт собирает EXE, PyInstaller sidecar и установщик с production-конфигурацией. [Руководство по упаковке](packaging.md)

## Отдельная база для проверки

Локальная БД пользователя находится в `%APPDATA%\io.github.mori2282.queryflow\queryflow.sqlite3`. Для проверки в том же x64 Native Tools Command Prompt из `frontend/` используйте отдельное имя профиля из ASCII-букв, цифр, дефиса или подчёркивания.

```bat
set "QUERYFLOW_DEV_DATA_PROFILE=phase1b2-e2e"
npm.cmd run tauri -- dev
```

Для выбранного имени Tauri использует каталог `dev-profiles\profile-phase1b2-e2e` внутри `app_data_dir`. Измените настройку, закройте окно и повторите запуск с тем же именем. Уберите переменную через `set QUERYFLOW_DEV_DATA_PROFILE=`, чтобы вернуться к штатному каталогу.

## Нативные проверки интерфейса

Запустите из `frontend/` в Developer PowerShell для VS 2022 x64. Выберите отдельный dev-профиль, поскольку тест меняет тему и язык через настоящий IPC и завершает первое знакомство. Порт DevTools нужен только тестовому процессу WebView2 и привязан к loopback.

```powershell
$env:QUERYFLOW_DEV_DATA_PROFILE = "phase2b-review-$(Get-Date -Format 'yyyyMMddHHmmss')"
$env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = '--remote-debugging-address=127.0.0.1 --remote-debugging-port=9231'
npm.cmd run tauri -- dev --no-watch
```

Из второго PowerShell в `frontend/` выполните `npm.cmd run test:native`. Для проверки самого первого запуска задайте `$env:QUERYFLOW_QA_FIRST_LAUNCH = '1'` и запустите приложение с новым профилем. Тест проверяет живой sidecar, навигацию, клавиатуру, каталог, студию оформления, сохранение настроек и матрицу viewport. Для снимков Phase 2B задайте `$env:QUERYFLOW_QA_SCREENSHOTS = '1'`, для снимков студии — `$env:QUERYFLOW_QA_STUDIO_SCREENSHOTS = '1'`.

Для проверки восстановления профиля первый прогон завершите с `QUERYFLOW_QA_STUDIO_PERSIST=1`. Закройте приложение и запустите с тем же `QUERYFLOW_DEV_DATA_PROFILE`. Во втором тестовом сеансе задайте `QUERYFLOW_QA_STUDIO_RESTART=1` и повторите `npm.cmd run test:native`.

Для проверки ошибки записи откройте только тестовую SQLite через отдельное соединение с транзакцией `BEGIN IMMEDIATE` при уже загруженном приложении. Выполните `npm.cmd run test:native` с `QUERYFLOW_QA_STUDIO_WRITE_BLOCKED=1`, затем завершите транзакцию. Для проверки полной недоступности backend в отдельном сеансе используйте `QUERYFLOW_QA_EXPECT_UNAVAILABLE=1`.

После проверки закройте окно приложения и уберите переменные окружения из тестовых сеансов. При обычном запуске DevTools-параметры не требуются.

## Команды каркаса

Frontend, из `frontend/`.

```powershell
npm.cmd ci
npm.cmd run check
npm.cmd run build
npm.cmd run dev
```

Нативные команды и критерии проверки окна описаны в разделе [«Нативная проверка Phase 1A»](#нативная-проверка-phase-1a).

Backend, из `backend/`.

```powershell
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy app tests
uv run --locked pytest
uv run --locked python -m app.export_contracts --check
```

В x64-окружении Visual Studio выполните `cargo test --locked` из `frontend/src-tauri/`. Rust-тесты запускают реальный FastAPI из проектного `.venv` и проверяют аутентификацию, таймауты и остановку. Форматирование по требованию — `npm.cmd run format`, `uv run --locked ruff format .` и `cargo fmt` из native-папки.

## Ollama

Интеграция запланирована в Phase 4. Для будущего режима установите Ollama для Windows, запустите сервис, выберите модель с подходящими требованиями по памяти и подтвердите скачивание. В QueryFlow локальный endpoint по умолчанию будет `http://127.0.0.1:11434`. После установки Ollama можно отдельно проверить `ollama list` и `Invoke-RestMethod http://127.0.0.1:11434/api/tags`. Облачные варианты требуют собственного профиля и согласия на передачу данных. [Локальный API Ollama](https://docs.ollama.com/api/introduction).

## Git

Канонический `origin` — [Mori2282/QueryFlow](https://github.com/Mori2282/QueryFlow). Основная проектная ветка для первого опубликованного коммита — `main`. После её появления изменения ведутся в небольших ветках `codex/*` с проверками перед публикацией. Используйте `git status --short --branch` и `git remote -v` для локальной сверки. Коммит, push и релиз выполняются по явному поручению согласно [AGENTS.md](../../AGENTS.md).
