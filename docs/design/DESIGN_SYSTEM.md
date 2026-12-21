# Obsidian Glass · Spatial Edition

Spatial Edition в Phase 2A.1 строится на плавающей навигации, отдельной оптической сцене и компактной полосе фактов. Тёмная тема сочетает Obsidian `#08080B`, Carbon `#111116`, Smoke `#202027` и Amethyst `#A58AFF`. Светлая Moonstone Glass использует Porcelain `#F5F5F7`, Pearl `#FFFFFF`, Silver Mist `#E7E7ED` и Amethyst `#7954D8`. Акцент сосредоточен на фокусе, активной навигации и оптических отражениях.

Phase 2B использует те же материалы в четырёх композициях. Welcome даёт большую оптическую сцену, Overview помещает её в компактную асимметричную сетку, Data Sources отличает технологии цветом и пиктограммой, Settings показывает уменьшенные образцы тем рядом с реальными полями. [Нативные снимки](../screenshots/phase-2b/README.md).

Референсы второй итерации определили характер нейтрального фарфора, слоистость навигации и оптические блики. Графика лежит в выделенной колонке, чтобы текст сохранял читаемость. Основная типографика использует Inter с оптическим разделением заголовка страницы, крупного заголовка панели и технических значений JetBrains Mono. Иконки и фирменный знак остаются векторными.

## Материалы

| Уровень | Применение |
|---|---|
| Base Material | Обсидиановое или фарфоровое поле за рабочим пространством |
| Frosted Surface | Навигация с внутренним бликом, локальным размытием и тенью |
| Smoked Glass | Полоса версии и хранилища, лёгкая плотная подложка |
| Elevated Glass | Диалог со своим светом, рамкой и глубокой тенью |
| Interactive Glass | Контролы, плитка оформления и подвижная подложка текущего маршрута |
| Highlighted Glass | Панель «Локальный контур» с направленным светом и оптической сценой |

## Токены и ресурсы

| Файл | Назначение |
|---|---|
| `frontend/src/styles/tokens.css` | Базовая палитра и семантические поверхности, границы, текст, акценты, статусы, геометрия и типографика |
| `frontend/src/styles/fonts.css` | Локальные латинские и кириллические WOFF2 для Inter и JetBrains Mono |
| `frontend/src/styles/motion.css` | Скорость, кривые, интенсивность и ключевые кадры Fluid Motion |
| `frontend/src/styles/ui.css` | Общие контролы, диалог, индикаторы и состояния |
| `frontend/src/styles/shell.css` | Оболочка, рабочая среда и системная диагностика |
| `frontend/src/styles/core-screens.css` | Композиции Welcome, Overview, Sources и Settings |
| `frontend/public/spatial/` | Два локальных WebP-рендера с независимым освещением для тёмной и светлой тем |

Шрифты поставляются с текстами SIL OFL в `frontend/public/licenses/`, которые Vite переносит в сборку. Системные шрифты Windows используются как fallback. Основные контуры — панель 18 px, крупный акцент 25 px, контрол 11 px. Базовый шаг отступов — 4 px. Рабочая область имеет ограничение ширины 1456 px.

## Компоненты Phase 2A

- `Button`, `IconButton`, `Select` и `Card` со стеклянным вариантом.
- `Badge`, `Spinner`, `Skeleton` и `ErrorState` для реальных состояний.
- Нативный модальный `dialog` для темы и языка, уведомление об успешном сохранении, видимый разделитель и подписи иконок.
- SVG-иконки, фирменный знак, компактная навигация и переход к содержимому с клавиатуры.

Специализированные табы, поля, переключатели, выпадающие меню и слайдеры появятся в сценариях, которым нужны эти контролы. [Правила интерфейса](UI_GUIDELINES.md) · [Темы](THEME_ENGINE.md) · [Движение](MOTION_SYSTEM.md).

## Происхождение графики

Иконка Windows развивает восходящий силуэт Liquid Infinity. Серебристая лента сочетает аметист и ледяной голубой с тёплым бликом на графитовой плитке. Обе темы используют одну иконку. В интерфейсе компактный линейный знак следует цветовому токену темы.

| Ресурс | Назначение |
|---|---|
| [Основной SVG](../../frontend/src-tauri/icons/queryflow.svg) | Стеклянная лента с бликами и центральным переплетением |
| [Компактный SVG](../../frontend/src-tauri/icons/queryflow-small.svg) | Более толстый контур, упрощённые отражения и усиленный контраст для 16, 20, 24 и 32 px |
| [PNG-рендер 1024 px](../../frontend/src-tauri/icons/png/1024x1024.png) | Мастер для бренд-материалов |
| [Размерные PNG](../../frontend/src-tauri/icons/png/) и [ICO](../../frontend/src-tauri/icons/icon.ico) | Девять кадров 16, 20, 24, 32, 40, 48, 64, 128, 256 px |

После правки SVG запустите `node scripts/export-windows-icon.mjs` из корня проекта с установленными зависимостями frontend. Релизная сборка сверяет PNG и ICO с обоими исходниками. [Превью размеров и проверка Windows](../screenshots/liquid-infinity/README.md)

**Liquid Infinity.** В заставке используются те же утверждённые оптические WebP. Отдельная маска по альфа-каналу ограничивает световой перелив контурами стекла. Obsidian использует дымчатый фон и серебряный блик, Moonstone — фарфор и лавандовый свет. Короткий статус отражает загрузку локального сервиса и настроек. Фирменный знак Windows основан на геометрии QueryFlow и хранится в [SVG](../../frontend/src-tauri/icons/queryflow.svg).

Обе иллюстрации для панели созданы встроенным ImageGen с прозрачным фоном, затем закодированы в WebP с сохранением альфа-канала. Исходные задания отражают разные условия света.

**Obsidian**

> Stylized-concept 3D product asset for QueryFlow desktop Spatial Edition. Single monumental asymmetric twisted optical glass infinity ribbon, broad thick precision polished crystal cross section, steep ascending diagonal from lower left to upper right, two open apertures, slightly oblique nearly frontal camera. Physically plausible glossy beveled dielectric optics, smoky transparent internal thickness, bright pearly white elongated studio reflections, controlled spectral amethyst at edges, restrained blue cyan and tiny amber highlights, sculptural dark contrast, elegant continuous geometry. Object centered and fills 86% of square with breathing room and no clipping. Genuine transparent alpha background, no ground or shadow, no typography, logos, props, UI, diagrams or watermark. Intended for compositing over near-black charcoal; absolutely crisp silhouette with understated chromatic dispersion, premium optical instrument photography.

**Moonstone**

> Stylized-concept 3D product asset for QueryFlow desktop Spatial Edition, light Moonstone edition. Isolated single large optical sculpture, a broad asymmetrical continuous infinity ribbon of thick highly polished clear glass with two open apertures, climbing diagonally from lower left to upper right in a slightly oblique frontal product shot. Show wide satin-polished areas, crisp refracted silver and gray internal contours, defined violet seams/edge reflections so its silhouette reads on a white page, restrained amethyst chromatic dispersion and pearl glints. Clever sculptural intersection with real internal reflections, museum-grade high-key studio photography, understated fine art object. Square composition fills 86% of frame with breathing room, no clipping. True transparent alpha background, no ground or shadow, no typography, logos, props, UI, diagrams or watermark.
