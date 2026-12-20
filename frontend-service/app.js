"use strict";

const byId = id => document.getElementById(id);
const roles = {client: "Клиент", courier: "Курьер", admin: "Администратор"};
const titles = {client: "Мои посылки", courier: "Отправления", admin: "Управление доступом"};
const statuses = Object.fromEntries([...byId("status").options].map(item => [item.value, item.text]));
let registering = false;
let session = null;

// Все запросы идут через шлюз на том же домене, что и страница.
async function request(path, method = "GET", data, token) {
  const headers = {};
  if (token) headers.Authorization = "Bearer " + token;
  let body;
  if (data instanceof URLSearchParams) {
    body = data;
  } else if (data !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(data);
  }

  const response = await fetch(path, {method, headers, body});
  if (response.status === 429) {
    const wait = response.headers.get("Retry-After") || 60;
    throw new Error(`Лимит запросов исчерпан. Повторите через ${wait} с.`);
  }
  const json = response.headers.get("Content-Type")?.includes("application/json");
  // При выходе Auth возвращает 204 без тела, даже если указан тип JSON.
  const result = json && response.status !== 204 ? await response.json() : null;
  if (!response.ok) {
    const errors = {
      "Bad credentials": "Проверьте логин и пароль.",
      "Account inactive": "Аккаунт не активирован. Обратитесь к администратору.",
      "username already exists": "Этот логин уже занят.",
      "Cannot change own access": "Нельзя менять свои права.",
      "Unknown or inactive client": "Клиент не найден или его аккаунт неактивен.",
      "user not found": "Пользователь не найден.",
      "Not your shipment": "У вас нет доступа к этой посылке.",
      "shipment not found": "Посылка не найдена.",
      "notification not found": "Уведомление не найдено.",
    };
    const defaults = {
      401: "Сессия истекла. Войдите снова.",
      403: "Доступ запрещён.",
      409: "При создании нужен логин клиента. Сменить владельца нельзя.",
      422: "Проверьте формат логина, пароля и номера посылки.",
      503: "Сервис временно недоступен. Повторите позже.",
    };
    const error = new Error(errors[result?.detail] || defaults[response.status] || "Запрос не выполнен.");
    error.status = response.status;
    throw error;
  }
  return {result, status: response.status, backend: response.headers.get("X-Backend")};
}

function message(text, isError = false) {
  const element = byId(session ? "message" : "entry-message");
  element.classList.toggle("error", isError);
  element.textContent = text;
}

// Один запрос за раз, чтобы два клика не отправили один refresh повторно.
async function run(action) {
  const buttons = document.querySelectorAll("main button");
  buttons.forEach(button => button.disabled = true);
  message("");
  try {
    await action();
  } catch (error) {
    if (error.status === 401 && session) leave();
    if (session) resetResult("Запрос не выполнен");
    const text = error instanceof TypeError ? "Нет связи с сервером. Проверьте подключение." : error.message;
    message(text, true);
  } finally {
    buttons.forEach(button => button.disabled = false);
  }
}

function showPassword(visible) {
  byId("password").type = visible ? "text" : "password";
  byId("show-password").setAttribute("aria-label", visible ? "Скрыть пароль" : "Показать пароль");
  byId("show-password").setAttribute("aria-pressed", String(visible));
  byId("slash").setAttribute("visibility", visible ? "visible" : "hidden");
}

function entryMode(register) {
  registering = register;
  byId("login-tab").setAttribute("aria-pressed", String(!register));
  byId("register-tab").setAttribute("aria-pressed", String(register));
  byId("role-field").hidden = !register;
  byId("entry-title").textContent = register ? "Создать аккаунт" : "Войти в кабинет";
  byId("submit-label").textContent = register ? "Зарегистрироваться" : "Войти";
  const password = byId("password");
  password.value = "";
  password.autocomplete = register ? "new-password" : "current-password";
  password.placeholder = register ? "Не менее 8 символов" : "Введите пароль";
  password.minLength = register ? 8 : 1;
  showPassword(false);
  message("");
}

byId("help").onclick = () => byId("guide").showModal();
byId("login-tab").onclick = () => entryMode(false);
byId("register-tab").onclick = () => entryMode(true);
byId("show-password").onclick = () => showPassword(byId("password").type === "password");
byId("role").onchange = () => {
  byId("role-hint").textContent = byId("role").value === "client"
    ? "Клиент может войти сразу после регистрации."
    : "Курьер сможет войти после одобрения администратора.";
};

// JWT разбирается только для отображения кабинета. Права проверяет каждый API.
function saveSession(pair) {
  const payload = pair.access_token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
  const claims = JSON.parse(atob(payload));
  session = {token: pair.access_token, refresh: pair.refresh_token, role: claims.role, expires: claims.exp};
  byId("identity").textContent = roles[session.role] + " · " + claims.sub;
}

function enter() {
  const role = session.role;
  byId("password").value = "";
  byId("welcome").hidden = true;
  byId("workspace").hidden = false;
  byId("workspace-title").textContent = titles[role];
  byId("access-form").hidden = role !== "admin";
  byId("parcel-form").hidden = role === "admin";
  byId("courier-fields").hidden = role !== "courier";
  byId("delete").hidden = role !== "courier";
  byId("inbox").hidden = role !== "client";
  byId("history").hidden = role !== "client";
  byId("parcel-title").textContent = role === "courier" ? "Создать или обновить" : "Поиск посылки";
  byId("parcel-submit").textContent = role === "courier" ? "Сохранить" : "Проверить статус";
  const hints = {
    client: "Введите трек-номер или откройте уведомления.",
    courier: "Для новой посылки укажите логин клиента. Для обновления выберите новый статус.",
    admin: "Чтобы подтвердить курьера, укажите его логин, выберите роль и активируйте аккаунт.",
  };
  resetResult("Результат");
  append(byId("output"), "p", hints[role]);
  message("");
}

function leave() {
  session = null;
  byId("workspace").hidden = true;
  byId("welcome").hidden = false;
  byId("parcel-form").reset();
  byId("access-form").reset();
  resetResult("Результат");
  byId("identity").textContent = "";
  byId("message").textContent = "";
  entryMode(false);
}

byId("account-form").onsubmit = event => {
  event.preventDefault();
  run(async () => {
    const username = byId("username").value.trim();
    if (!username) throw new Error("Укажите логин.");
    const password = byId("password").value;
    if (registering) {
      const role = byId("role").value;
      await request("/auth/register", "POST", {username, password, role});
      entryMode(false);
      message(role === "client" ? "Аккаунт создан. Теперь можно войти." : "Аккаунт создан. Дождитесь одобрения администратора.");
      byId("password").focus();
      return;
    }
    const form = new URLSearchParams({username, password});
    const {result} = await request("/auth/token", "POST", form);
    saveSession(result);
    enter();
  });
};

async function refreshSession() {
  const {result} = await request("/auth/refresh", "POST", {refresh_token: session.refresh});
  saveSession(result);
}

byId("refresh").onclick = () => run(async () => {
  await refreshSession();
  message("Сессия обновлена.");
});

byId("logout").onclick = () => run(async () => {
  await authorized("/auth/logout", "POST", {});
  leave();
});

async function authorized(path, method, data) {
  if (session.expires * 1000 <= Date.now() + 5000) await refreshSession();
  return request(path, method, data, session.token);
}

// Приватные данные входа и обновления токенов в блок ответа API не попадают.
function resetResult(title, response) {
  byId("output").replaceChildren();
  byId("result-title").textContent = title;
  byId("details").hidden = !response;
  byId("details").open = false;
  byId("json").textContent = response ? JSON.stringify(response, null, 2) : "";
}

function append(parent, tag, text) {
  const element = document.createElement(tag);
  element.textContent = text;
  parent.append(element);
  return element;
}

function record(title, caption) {
  const row = append(byId("output"), "div", "");
  row.className = "record";
  append(row, "strong", title);
  append(row, "small", caption);
  return row;
}

const date = value => new Date(value).toLocaleString("ru-RU", {dateStyle: "medium", timeStyle: "short"});

async function parcel(action) {
  const number = byId("tracking").value.trim();
  const path = "/shipments/" + encodeURIComponent(number);
  if (action === "delete") {
    if (!confirm(`Удалить посылку ${number} и её историю?`)) return;
    const response = await authorized(path, "DELETE");
    resetResult("Посылка удалена", response);
    append(byId("output"), "p", number);
    byId("parcel-form").reset();
    return;
  }
  if (action === "history") {
    const response = await authorized(path + "/history");
    resetResult("История · " + number, response);
    for (const item of response.result) record(statuses[item.status], date(item.updated_at));
    return;
  }

  let response;
  if (session.role === "courier") {
    const body = {status: byId("status").value};
    const owner = byId("client").value.trim();
    if (owner) body.client_id = owner;
    response = await authorized(path, "POST", body);
  } else {
    response = await authorized(path);
  }
  const item = response.result;
  resetResult("Посылка " + item.tracking_no, response);
  record(statuses[item.status], "Обновлено " + date(item.updated_at));
  record("Клиент · " + item.client_id, item.source === "cache" ? "Источник — Redis" : "Источник — PostgreSQL");
}

byId("parcel-form").onsubmit = event => {
  event.preventDefault();
  run(() => parcel(event.submitter?.value));
};

async function inbox() {
  const response = await authorized("/notifications");
  resetResult("Последние уведомления", response);
  if (!response.result.length) append(byId("output"), "p", "Новых уведомлений пока нет.");
  for (const item of response.result) {
    const row = record(item.message, date(item.created_at));
    if (item.read_at) {
      append(row, "small", "Прочитано");
      continue;
    }
    row.classList.add("unread");
    const button = append(row, "button", "Отметить прочитанным");
    button.className = "link";
    button.onclick = () => run(async () => {
      const updated = await authorized(`/notifications/${item.id}/read`, "PATCH");
      row.classList.remove("unread");
      button.remove();
      append(row, "small", "Прочитано");
      byId("json").textContent = JSON.stringify(updated, null, 2);
    });
  }
}
byId("inbox").onclick = () => run(inbox);

async function setAccess() {
  const account = byId("account").value.trim();
  if (!account) throw new Error("Укажите логин пользователя.");
  const role = byId("access-role").value;
  const is_active = byId("active").checked;
  const response = await authorized("/admin/users/" + encodeURIComponent(account) + "/access", "PUT", {role, is_active});
  resetResult("Права сохранены", response);
  record(account, roles[role] + (is_active ? " · Активен" : " · Заблокирован"));
}

byId("access-form").onsubmit = event => {
  event.preventDefault();
  run(setAccess);
};
