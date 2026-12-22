import type { ConnectionKind, Locale } from "../api/contracts";
import { describeError } from "../api/desktop";

export const connectionKinds = ["postgresql", "sql_server", "sqlite"] as const;
export const connectionNames: Record<ConnectionKind, string> = {
  postgresql: "PostgreSQL",
  sql_server: "Microsoft SQL Server",
  sqlite: "SQLite",
};

const en = {
  title: "Connection profiles",
  empty: "Save a profile manually or use a discovery result.",
  find: "Find a profile",
  allKinds: "All sources",
  noMatches: "No profiles match the filters.",
  offline: "Connection profiles require the local QueryFlow service.",
  add: "Create profile",
  edit: "Edit profile",
  close: "Close",
  technology: "Source",
  name: "Profile name",
  host: "Server address",
  port: "Port",
  instance: "Instance name",
  database: "Database",
  username: "Username",
  auth: "Authentication",
  password: "Password",
  passwordAuth: "Database account",
  integrated: "Windows",
  tls: "TLS verification",
  advanced: "Advanced settings",
  full: "Certificate and server name",
  ca: "Certificate chain",
  timeout: "Connection timeout (s)",
  file: "Local SQLite file",
  choose: "Choose SQLite file",
  fileReadOnly: "Read-only access.",
  save: "Save profile",
  saved: "Profile saved.",
  delete: "Delete profile",
  confirmDelete: "Delete this profile and its saved password?",
  cancel: "Cancel",
  unverified: "Unverified",
  seed: "Review the parameters from discovery.",
  credentials: "Password storage",
  storageMode: "Storage mode",
  sessionHint:
    "A session password takes precedence. Any password already stored in Windows stays there until it is removed.",
  windows: "Windows Credential Manager",
  session: "This session only",
  saveSecret: "Save password",
  removeSecret: "Remove password",
  secretStatus: {
    missing: "No password saved",
    stored: "Saved in Windows",
    session: "Available in this session",
    not_required: "Password not required",
    unavailable: "Windows Credential Manager unavailable",
  },
  retry: "Retry",
  errors: {
    validation_error: "Check the address, authentication and required fields.",
    profile_limit: "The limit of 100 profiles was reached.",
    profile_conflict:
      "This profile changed. Close the editor and reopen it before saving.",
    profile_not_found: "This profile no longer exists.",
    profile_file_selection_required: "Choose the SQLite file again.",
    profile_invalid_sqlite: "Choose an accessible local SQLite file.",
    credential_store_unavailable:
      "Windows Credential Manager is unavailable. You can explicitly use a password for this session.",
    profile_credential_not_required: "This profile does not use a password.",
    file_picker_busy: "A file dialog is already open.",
    file_picker_unavailable: "The file dialog is unavailable.",
    storage_unavailable: "Local storage is unavailable.",
    backend_timeout:
      "The local service did not respond. Reload the profile before trying again.",
  },
  failed: "The local service could not complete the operation.",
};

const ru: typeof en = {
  title: "Профили подключений",
  empty: "Сохраните профиль вручную или используйте результат обнаружения.",
  find: "Найти профиль",
  allKinds: "Все источники",
  noMatches: "Нет профилей по этим фильтрам.",
  offline: "Для работы с профилями нужен локальный сервис QueryFlow.",
  add: "Создать профиль",
  edit: "Изменить профиль",
  close: "Закрыть",
  technology: "Источник",
  name: "Название профиля",
  host: "Адрес сервера",
  port: "Порт",
  instance: "Имя экземпляра",
  database: "База данных",
  username: "Пользователь",
  auth: "Аутентификация",
  password: "Пароль",
  passwordAuth: "Учётная запись СУБД",
  integrated: "Windows",
  tls: "Проверка TLS",
  advanced: "Дополнительные параметры",
  full: "Сертификат и имя сервера",
  ca: "Цепочка сертификата",
  timeout: "Таймаут подключения, с",
  file: "Локальный файл SQLite",
  choose: "Выбрать файл SQLite",
  fileReadOnly: "Доступ только для чтения.",
  save: "Сохранить профиль",
  saved: "Профиль сохранён.",
  delete: "Удалить профиль",
  confirmDelete: "Удалить профиль и сохранённый пароль?",
  cancel: "Отмена",
  unverified: "Не проверено",
  seed: "Проверьте параметры, полученные при обнаружении.",
  credentials: "Хранение пароля",
  storageMode: "Способ хранения",
  sessionHint:
    "Пароль сеанса имеет приоритет. Ранее сохранённый пароль остаётся в Windows до удаления.",
  windows: "Диспетчер учётных данных Windows",
  session: "Только текущий сеанс",
  saveSecret: "Сохранить пароль",
  removeSecret: "Удалить пароль",
  secretStatus: {
    missing: "Пароль не сохранён",
    stored: "Сохранён в Windows",
    session: "Доступен в этом сеансе",
    not_required: "Пароль не требуется",
    unavailable: "Хранилище Windows недоступно",
  },
  retry: "Повторить",
  errors: {
    validation_error: "Проверьте адрес, аутентификацию и обязательные поля.",
    profile_limit: "Достигнут лимит в 100 профилей.",
    profile_conflict:
      "Профиль изменился. Закройте форму и откройте её снова перед сохранением.",
    profile_not_found: "Профиль больше не существует.",
    profile_file_selection_required: "Выберите файл SQLite заново.",
    profile_invalid_sqlite: "Выберите доступный локальный файл SQLite.",
    credential_store_unavailable:
      "Хранилище Windows недоступно. Можно явно выбрать пароль на текущий сеанс.",
    profile_credential_not_required: "Этот профиль не использует пароль.",
    file_picker_busy: "Диалог выбора файла уже открыт.",
    file_picker_unavailable: "Диалог выбора файла недоступен.",
    storage_unavailable: "Локальное хранилище недоступно.",
    backend_timeout:
      "Локальный сервис не ответил. Обновите профиль перед повторной попыткой.",
  },
  failed: "Локальный сервис не смог выполнить операцию.",
};

export const connectionLabels = { en, ru } satisfies Record<Locale, typeof en>;
export type ConnectionLabels = typeof en;

export function connectionError(text: ConnectionLabels, error: unknown) {
  const { code } = describeError(error);
  return Object.hasOwn(text.errors, code)
    ? text.errors[code as keyof typeof text.errors]
    : text.failed;
}
