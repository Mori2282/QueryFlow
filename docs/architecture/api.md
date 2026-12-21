# API Documentation

## Phase 1B.2

Rust запускает FastAPI на IPv4 loopback. Номер порта назначает Windows, одноразовый токен передаётся дочернему процессу через закрытый stdin. Все запросы требуют точного `Host`, одного заголовка `Authorization: Bearer …` и отсутствия `Origin`. Swagger, ReDoc и HTTP-раздача OpenAPI отключены. Контракт доступен локально командой `uv run --locked python -m app.export_contracts --schema` из `backend/`. [Настройка окружения](../development/setup.md)

| Метод и путь | Успех | Назначение |
|---|---|---|
| `GET /health` | `200`, `{"status":"ok"}` | Готовность процесса и маршрутизации. Доступность SQLite отражается отдельно |
| `GET /api/v1/system/info` | `200`, `SystemInfo` | `app_version` из Tauri, `api_version`, платформа Python и состояние хранилища |
| `GET /api/v1/settings` | `200`, `AppSettings` | Чтение сохранённых настроек |
| `PATCH /api/v1/settings` | `200`, `AppSettings` | Транзакционное обновление переданных полей. Пустой объект возвращает текущие настройки |

| Поле настроек | Допустимые значения | По умолчанию |
|---|---|---|
| `theme` | `system`, `light`, `dark` | `system` |
| `locale` | `ru`, `en` | `ru` |
| `onboarding_completed` | JSON `true` или `false` | `false` |
| `appearance` | [Appearance](#phase-2c--appearance) | Стандартный профиль Spatial Edition |
| `startup_effects` | JSON `true` или `false` | `true` |

Phase 2B использует `onboarding_completed` для выбора Welcome или Overview при запуске. Миграция `0002_onboarding` добавляет поле в единственную строку настроек с сохранением темы и языка. После выбора «Начать работу» Welcome обновляет только это поле через существующий PATCH.

Каждому запросу присваивается `X-Request-ID`. Общий ответ ошибки содержит `code`, `message`, `details` с элементами `field` и `message`, `request_id` и `retryable`. API возвращает `400` при недопустимом Host или Origin, `401` при ошибке авторизации, `422` для недопустимого PATCH, `503` при недоступном хранилище и `500` при непредвиденном отказе. Неизвестные поля и значения `null` в PATCH отклоняются. Ошибки исключают введённые значения, токены, пути и traceback.

IPC предоставляет `get_system_info`, `get_settings` и `update_settings` с аргументом `{ patch: SettingsPatch }`. Команды используют один Rust BackendClient. Таймаут каждого прикладного запроса — 3 секунды. Одновременный запрос получает `backend_busy`. Ошибки Rust имеют тот же формат. Типы Rust и TypeScript генерируются из одной схемы.

Пока sidecar запускается, `backend_unavailable` допускает повторную проверку. При терминальном отказе запуска Rust публикует `backend_startup_failed` с `retryable: false`. Отсутствующий упакованный sidecar сохраняет `backend_unavailable` с `retryable: false`. Отказ после готовности отображается как недоступность сервиса. В диагностическом логе Rust различаются таймаут bootstrap и таймаут HTTP health check. Параметры запуска и секреты в сообщения не включаются.

## Phase 2C — Appearance

PATCH допускает отсутствие поля `appearance`. Если поле передано, оно содержит полный профиль со строгой проверкой каждого значения. Тема и профиль сохраняются в одной транзакции. Экспорт DTO формирует TypeScript-значения по умолчанию и диапазоны из контракта backend.

| Поле | Допустимые значения | По умолчанию |
|---|---|---|
| `accent` | HEX `#RRGGBB`, результат в нижнем регистре | `#a58aff` |
| `opacity`, `glass`, `glow` | Целые проценты 76–100, 0–100, 0–100 | 86, 60, 50 |
| `blur`, `radius` | Целые пиксели 0–20 и 8–26 | 14 и 18 |
| `density` | `compact`, `comfortable`, `spacious` | `comfortable` |
| `motion`, `speed` | `static`, `subtle`, `balanced`, `cinematic` и целые проценты 60–140 | `balanced` и 100 |
| `ambient`, `spotlight`, `parallax`, `page_transitions` | JSON `true` или `false` | Все `true` |

## Phase 2E — задачи Discovery

| Метод и путь | Tauri IPC | Успех |
|---|---|---|
| `POST /api/v1/discovery/jobs` | `start_discovery` принимает `{ selection }` | `202` и снимок нового задания |
| `GET /api/v1/discovery/jobs/{id}` | `get_discovery` принимает `{ id }` | `200` и актуальный снимок |
| `POST /api/v1/discovery/jobs/{id}/cancel` | `cancel_discovery` принимает `{ id }` | `200` и снимок после запроса отмены |
| `POST /api/v1/discovery/jobs/files` | `select_discovery_files` принимает тип выбора и открывает диалог Windows | `202` и снимок задания. При отмене диалога IPC возвращает `null` |

У запуска обязательны `consent`, `mode` и `methods`. Комбинированный и быстрый режимы принимают пустой массив методов, выборочный — непустой набор без дубликатов. Веб-интерфейс периодически получает один снимок с наблюдениями, состояниями методов и счётчиками. После перезапуска sidecar задачи недоступны. Коды `discovery_consent_required`, `discovery_invalid_selection`, `discovery_busy` и `discovery_not_found` возвращаются в общем формате ошибки.

Доступ к файловому заданию из WebView всегда проходит через подтверждение нативного диалога. Путь от Windows передаёт Rust по закрытому каналу. Снимок содержит только имя обнаруженного файла и результат распознавания формата.

## Phase 2F — профили подключений

Префикс маршрутов — `/api/v1/connection-profiles`. Изменения используют ревизию профиля. Устаревший запрос получает `profile_conflict`. Ответы показывают имя выбранного SQLite-файла, а абсолютный путь хранится в sidecar и SQLite приложения.

| Метод и суффикс | Tauri IPC | Успех |
|---|---|---|
| `GET` | `list_connection_profiles` | `200`, список профилей |
| `POST` | `create_connection_profile` | `201`, сохранённый профиль |
| `PUT /{id}` | `update_connection_profile` | `200`, профиль с новой ревизией |
| `DELETE /{id}` | `delete_connection_profile` | `200`, идентификатор удалённого профиля |
| `POST /files` | `select_connection_sqlite_file`, нативный выбор | `201`, идентификатор выбора и имя файла. Отмена диалога возвращает `null` в IPC |
| `GET /{id}/credential` | `get_connection_credential_state` | `200`, состояние хранения |
| `PUT /{id}/credential` | `set_connection_credential` | `200`, состояние после записи в Windows Credential Manager или в текущий сеанс |
| `DELETE /{id}/credential` | `clear_connection_credential` | `200`, состояние после удаления |

Ошибки валидации исключают входные данные. `credential_store_unavailable` обозначает отказ Windows-хранилища. Пароль отсутствует в ответах и профилях. Все профили возвращаются со статусом `unverified`.

## Целевой контракт sidecar

Проектные операции появятся вместе с реализующими их сценариями. Tauri владеет адресом и сессионным токеном sidecar. Оболочка знает фиксированный набор команд, а backend версионирует операции под `/api/v1`. Production-конфигурация отключает Swagger, ReDoc и OpenAPI-маршруты. Перед доступом к данным API проверяет токен; browser origins и произвольная маршрутизация из WebView не разрешаются.

| Назначение | Проектный интерфейс |
|---|---|
| Проверка готовности | Аутентифицированная проверка версии протокола и состояния инициализации |
| Подключение | `profile_id`, типизированные параметры, ссылка на секрет, результат Test Connection |
| Каталог | Снимки по `profile_id`, метаданные по `schema_version`, постраничный ответ |
| Предложение SQL | Вопрос и источник → уточнение, отказ политики либо предложение с `proposal_id`, диалектом, SQL и объяснением |
| Выполнение | Подтверждённый `proposal_id`, ограниченные результаты, статус и отмена по `job_id` |

Ошибки бизнес-уровня возвращают машинный `code`, клиентское сообщение и `request_id`. Детали драйвера с реквизитами соединения исключаются. Операции различают неверный запрос, отсутствие профиля, конфликт версии, запрещённый SQL, недоступность источника и дедлайн. Результат несёт явные признаки усечения и схему типов для столбцов, включая точные десятичные значения и даты. Тесты контракта проверяют ответ backend и преобразование ошибок в Tauri.
