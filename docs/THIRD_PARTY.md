# Ресурсы и сторонние компоненты

## Ресурсы в Git

| Ресурс | Происхождение и условия |
|---|---|
| Inter Variable и JetBrains Mono Variable | Пакеты Fontsource, SIL Open Font License 1.1. В репозитории сохранены точные тексты лицензий поставщика. [Inter](../frontend/public/licenses/inter-OFL.txt) · [JetBrains Mono](../frontend/public/licenses/jetbrains-mono-OFL.txt) |
| Два WebP Spatial Edition | Иллюстрации для QueryFlow созданы через ImageGen и оптимизированы с сохранением прозрачности. [Происхождение и промпты](design/DESIGN_SYSTEM.md#происхождение-графики) · [Условия использования ImageGen](https://openai.com/policies/terms-of-use/) |
| Фирменный знак, пиктограммы и иконка приложения | Оригинальная векторная лента QueryFlow растеризуется штатным Tauri CLI. ICO содержит девять кадров от 16 до 256 px. [Пиктограммы](../frontend/src/components/Icon.tsx) · [SVG](../frontend/src-tauri/icons/queryflow.svg) · [Компактный SVG](../frontend/src-tauri/icons/queryflow-small.svg) · [ICO](../frontend/src-tauri/icons/icon.ico) |
| Нативные скриншоты и короткая запись | Снимки собственных экранов QueryFlow с изолированным тестовым профилем. [Галерея](screenshots/README.md) |

Исходные визуальные референсы и промежуточные захваты остаются в локальной рабочей копии. Лицензия на исходники самого QueryFlow требует отдельного решения владельца проекта.

## Зависимости

Версии фиксируются в `frontend/package-lock.json`, `frontend/src-tauri/Cargo.lock` и `backend/uv.lock`. Метаданные установленных прямых зависимостей проверены перед baseline. React, TanStack Query, Zustand и Vite используют MIT, TypeScript — Apache-2.0, Tauri и прямые Rust-crates объявляют MIT или Apache-2.0. FastAPI, Pydantic, Alembic и SQLAlchemy используют MIT, Uvicorn — BSD-3-Clause. Лицензии транзитивных зависимостей определяются по их собственным дистрибутивам.

PyInstaller используется как инструмент упаковки с исключением для сгенерированных приложений. Проверка полного набора notices для содержимого Windows-установщика относится к выпуску. [Лицензия PyInstaller](https://pyinstaller.org/en/stable/license.html).

В Phase 2G метаданные wheel указывают `LGPL-3.0-only` для `psycopg` и `psycopg-binary` 3.3.10 и `MIT-0` для `pyodbc` 5.5.0. В комплекте wheel есть тексты лицензий. Список лицензий DLL из wheel следует учитывать в полном аудите notices перед публикацией установщика. Microsoft ODBC Driver 18 устанавливается отдельно. [psycopg](https://pypi.org/project/psycopg/3.3.10/) · [psycopg-binary](https://pypi.org/project/psycopg-binary/3.3.10/) · [pyodbc](https://pypi.org/project/pyodbc/5.5.0/)

SQLGlot 30.41.0 использует MIT согласно метаданным wheel. Зависимость закреплена в `uv.lock` для AST-проверки SQL. [SQLGlot 30.41.0](https://pypi.org/project/sqlglot/30.41.0/)
