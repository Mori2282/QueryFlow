# Ресурсы и сторонние компоненты

## Ресурсы в Git

| Ресурс | Происхождение и условия |
|---|---|
| Inter Variable и JetBrains Mono Variable | Пакеты Fontsource, SIL Open Font License 1.1. В репозитории сохранены точные тексты лицензий поставщика. [Inter](../frontend/public/licenses/inter-OFL.txt) · [JetBrains Mono](../frontend/public/licenses/jetbrains-mono-OFL.txt) |
| Два WebP Spatial Edition | Иллюстрации для QueryFlow созданы через ImageGen и оптимизированы с сохранением прозрачности. [Происхождение и промпты](design/DESIGN_SYSTEM.md#происхождение-графики) · [Условия использования ImageGen](https://openai.com/policies/terms-of-use/) |
| Карты отклика Living Glass | Два PNG основаны на альфе и яркости соответствующих WebP Spatial Edition. Внешние изображения для карт не использовались. [ADR 0009](decisions/0009-living-glass-splash.md) |
| Фирменный знак, пиктограммы и иконка приложения | Оригинальный SVG Spatial Edition растеризуется штатным Tauri CLI. ICO содержит размеры 16, 24, 32, 48, 64 и 256 px. [Пиктограммы](../frontend/src/components/Icon.tsx) · [SVG](../frontend/src-tauri/icons/queryflow.svg) · [ICO](../frontend/src-tauri/icons/icon.ico) |
| Нативные скриншоты и короткая запись | Снимки собственных экранов QueryFlow с изолированным тестовым профилем. [Галерея](screenshots/README.md) |

Исходные визуальные референсы и промежуточные захваты остаются в локальной рабочей копии. Лицензия на исходники самого QueryFlow требует отдельного решения владельца проекта.

## Зависимости

Версии фиксируются в `frontend/package-lock.json`, `frontend/src-tauri/Cargo.lock` и `backend/uv.lock`. Метаданные установленных прямых зависимостей проверены перед baseline. React, TanStack Query, Zustand и Vite используют MIT, TypeScript — Apache-2.0, Tauri и прямые Rust-crates объявляют MIT или Apache-2.0. FastAPI, Pydantic, Alembic и SQLAlchemy используют MIT, Uvicorn — BSD-3-Clause. Лицензии транзитивных зависимостей определяются по их собственным дистрибутивам.

PyInstaller используется как инструмент упаковки с исключением для сгенерированных приложений. Проверка полного набора notices для содержимого Windows-установщика относится к выпуску. [Лицензия PyInstaller](https://pyinstaller.org/en/stable/license.html).
