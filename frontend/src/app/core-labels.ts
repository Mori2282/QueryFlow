export const coreMessages = {
  ru: {
    welcome: {
      headline: ["От вопроса", "к данным"],
      description:
        "QueryFlow — локальная рабочая среда для аналитики на Windows. Идея QueryFlow — превратить вопрос на вашем языке в SQL, который вы проверяете перед выполнением.",
      start: "Начать работу",
      overview: "Перейти к обзору",
      saving: "Сохраняем первый запуск",
      continue: "Открыть обзор без сохранения",
      unavailable:
        "Не удалось сохранить первый запуск. Обзор можно открыть сейчас.",
      flow: "Как будет работать Text‑to‑SQL",
      steps: ["Вопрос к данным", "Черновик SQL", "Проверка и результат"],
    },
    overview: {
      subtitle:
        "Состояние локальной среды и быстрый доступ к рабочим разделам.",
      hero: "Локальная рабочая среда",
      intro: "Начните с каталога технологий или настройте QueryFlow под себя.",
      openCatalog: "Открыть каталог",
      system: "Состояние системы",
      connections: "Подключения",
      empty:
        "Здесь будут отображаться подключённые источники, когда станет доступен менеджер подключений.",
      about: "Как устроен QueryFlow",
      quickSettings: "Тема и язык",
    },
    sources: {
      subtitle:
        "Каталог запланированных интеграций. Подключение будет доступно на следующих этапах.",
      categories: "Категории источников",
      search: "Поиск по названию",
      all: "Все",
      database: "Базы данных",
      files: "Файлы и API",
      status: "Запланировано",
      results: "В каталоге",
      empty: "Источники по выбранным фильтрам не найдены.",
      reset: "Сбросить фильтры",
      requirement: "Что потребуется",
      details: "Сведения об интеграции",
    },
    settings: {
      subtitle: "Оформление и язык этой рабочей среды.",
      reset: "Отменить изменения",
      changePending: "Есть несохранённые изменения",
      storage: "Локальные настройки",
      description:
        "Параметры сохраняются на этом устройстве и применяются при следующем запуске.",
      themeDescription: {
        system: "Следует теме Windows",
        dark: "Дымчатое стекло",
        light: "Светлый фарфор",
      },
    },
  },
  en: {
    welcome: {
      headline: ["From questions", "to data"],
      description:
        "QueryFlow is a local analytics workspace for Windows. Its goal is to turn questions in your language into SQL you can review before it runs.",
      start: "Get started",
      overview: "Go to overview",
      saving: "Saving your first launch",
      continue: "Open overview without saving",
      unavailable:
        "First-launch progress could not be saved. You can still open the overview.",
      flow: "How Text‑to‑SQL will work",
      steps: [
        "Ask about your data",
        "Review a SQL draft",
        "Validate and see results",
      ],
    },
    overview: {
      subtitle: "Check the local environment and jump to the tools you need.",
      hero: "Your local workspace",
      intro:
        "Explore the technology catalog or tailor QueryFlow to your workflow.",
      openCatalog: "Open catalog",
      system: "System status",
      connections: "Connections",
      empty:
        "Connected sources will appear here once connection management is available.",
      about: "How QueryFlow works",
      quickSettings: "Theme and language",
    },
    sources: {
      subtitle:
        "A catalog of planned integrations. Connections will become available in later phases.",
      categories: "Source categories",
      search: "Search by name",
      all: "All sources",
      database: "Databases",
      files: "Files and APIs",
      status: "Planned",
      results: "Catalog results",
      empty: "No sources match the selected filters.",
      reset: "Clear filters",
      requirement: "Requirements",
      details: "Integration details",
    },
    settings: {
      subtitle: "Choose how this workspace looks and which language it speaks.",
      reset: "Discard changes",
      changePending: "Unsaved changes",
      storage: "Local preferences",
      description:
        "Preferences are saved on this device and applied the next time you open QueryFlow.",
      themeDescription: {
        system: "Follows Windows",
        dark: "Smoked glass",
        light: "Light porcelain",
      },
    },
  },
};

export type CoreLabels = (typeof coreMessages)[keyof typeof coreMessages];
