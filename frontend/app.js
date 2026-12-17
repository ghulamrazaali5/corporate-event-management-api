/* Demo frontend for the Corporate Event Management API (plain JavaScript). */

// Served by FastAPI on port 8000 -> same origin. Opened from elsewhere -> call the API directly.
const API_BASE = location.port === "8000" ? "" : "http://127.0.0.1:8000";

const CATEGORY_LABELS = {
  product_launch: "Product launch",
  workshop: "Workshop / training",
  team_building: "Team building",
  conference: "Conference",
};

const state = {
  token: localStorage.getItem("token"),
  me: null,
  events: [],
  myRegistrations: [],
  tab: "events",
  signupMode: false,
};

const $ = (selector) => document.querySelector(selector);

/* ----------------------------- helpers --------------------------------- */

/** Build a DOM element. Text is added as text nodes, so user input is never run as HTML. */
function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key === "class") el.className = value;
    else if (value === true) el.setAttribute(key, "");
    else if (value !== false && value != null) el.setAttribute(key, value);
  }
  el.append(...children.flat().filter((child) => child != null && child !== false));
  return el;
}

/** Parse an API date. Dates without a timezone are UTC. */
function parseDate(iso) {
  return new Date(/(Z|[+-]\d\d:\d\d)$/.test(iso) ? iso : iso + "Z");
}

const formatDate = (iso) =>
  parseDate(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

function toLocalInput(iso) {
  const d = parseDate(iso);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

let toastTimer;
function toast(message, isError = false) {
  const el = $("#toast");
  el.textContent = message;
  el.className = "show" + (isError ? " error" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.className = ""), 3500);
}

/** Turn an API error body into a readable sentence. */
function errorText(data, status) {
  if (!data || !data.detail) return `Request failed (${status})`;
  if (typeof data.detail === "string") return data.detail;
  return data.detail.map((e) => `${e.loc.slice(1).join(".")}: ${e.msg}`).join("; ");
}

/** Call the API. Returns parsed JSON (or null for 204) and throws Error on failure. */
async function api(path, { method = "GET", body, form } = {}) {
  const headers = {};
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  let payload;
  if (form) {
    payload = new URLSearchParams(form);
  } else if (body) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  const response = await fetch(API_BASE + path, { method, headers, body: payload });
  if (response.status === 204) return null;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && state.token) logout(); // token expired
    throw new Error(errorText(data, response.status));
  }
  return data;
}

/** Run an async action and show any error as a toast. */
async function attempt(action, successMessage) {
  try {
    await action();
    if (successMessage) toast(successMessage);
  } catch (error) {
    toast(error.message, true);
  }
}

/* ------------------------------ auth ----------------------------------- */

function setSignupMode(on) {
  state.signupMode = on;
  $("#authTitle").textContent = on ? "Create account" : "Log in";
  $("#authSubmit").textContent = on ? "Create account" : "Log in";
  $("#authHint").textContent = on ? "Already registered?" : "New here?";
  $("#authToggle").textContent = on ? "Log in" : "Create an account";
  $("#nameRow").hidden = $("#deptRow").hidden = !on;
  $("#authForm [name=full_name]").required = on;
}

$("#authToggle").addEventListener("click", () => setSignupMode(!state.signupMode));

$("#authForm").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = Object.fromEntries(new FormData(event.target));
  attempt(async () => {
    if (state.signupMode) {
      await api("/auth/register", {
        method: "POST",
        body: { ...form, department: form.department || null },
      });
    }
    const login = await api("/auth/login", {
      method: "POST",
      form: { username: form.email, password: form.password },
    });
    state.token = login.access_token;
    localStorage.setItem("token", state.token);
    event.target.reset();
    await start();
  });
});

function logout() {
  state.token = null;
  state.me = null;
  localStorage.removeItem("token");
  showScreen();
}

$("#logout").addEventListener("click", logout);

function showScreen() {
  const loggedIn = Boolean(state.token && state.me);
  $("#auth").hidden = loggedIn;
  $("#app").hidden = !loggedIn;
  $("#userbox").hidden = !loggedIn;
  if (loggedIn) $("#username").textContent = state.me.full_name;
}

/* ------------------------------ data ----------------------------------- */

async function loadData() {
  const category = $("#categoryFilter").value;
  const query = category ? `?category=${category}` : "";
  [state.events, state.myRegistrations] = await Promise.all([
    api("/events" + query),
    api("/users/me/registrations"),
  ]);
  render();
}

async function start() {
  if (!state.token) return showScreen();
  try {
    state.me = await api("/users/me");
    showScreen();
    await loadData();
  } catch (error) {
    toast(error.message, true);
    showScreen();
  }
}

/* ----------------------------- rendering -------------------------------- */

function render() {
  const list = $("#list");
  list.replaceChildren();
  $("#categoryFilter").hidden = state.tab !== "events";
  $("#newEvent").hidden = state.tab !== "events";

  if (state.tab === "events") {
    if (!state.events.length) {
      list.append(h("p", { class: "empty" }, "No events yet. Select New event to create the first one."));
    }
    state.events.forEach((event) => list.append(eventCard(event)));
  } else {
    if (!state.myRegistrations.length) {
      list.append(h("p", { class: "empty" }, "You are not registered for any event. Open All events to join one."));
    }
    state.myRegistrations.forEach((reg) => list.append(registrationCard(reg)));
  }
}

function eventCard(event) {
  const myReg = state.myRegistrations.find((reg) => reg.event_id === event.id);
  const canManage = state.me.id === event.created_by || state.me.role === "admin";
  const isFull = event.spots_left === 0;
  const percent = Math.round((event.registered_count / event.max_capacity) * 100);
  const attendees = h("ul", { class: "attendees", hidden: true });

  return h("article", { class: `card ${event.category}` },
    h("h3", {}, event.title),
    h("div", { class: "badge" }, CATEGORY_LABELS[event.category]),
    h("p", { class: "meta" }, `${formatDate(event.event_date)} at ${event.location}`),
    event.description && h("p", {}, event.description),
    h("div", { class: "seats" }, h("div", { style: `width:${percent}%` })),
    h("div", { class: "muted" },
      `${event.registered_count} of ${event.max_capacity} registered, ${event.spots_left} spots left`),
    h("div", { class: "row" },
      myReg
        ? h("button", { class: "ghost", onclick: () => cancelRegistration(myReg.id) }, "Cancel registration")
        : h("button", { disabled: isFull, onclick: () => registerFor(event.id) }, isFull ? "Event full" : "Register"),
      h("button", { class: "ghost", onclick: () => toggleAttendees(event.id, attendees) }, "Attendees"),
      canManage && h("button", { class: "ghost", onclick: () => openDialog(event) }, "Edit"),
      canManage && h("button", { class: "danger", onclick: () => deleteEvent(event) }, "Delete")),
    attendees);
}

function registrationCard(reg) {
  return h("article", { class: `card ${reg.event.category}` },
    h("h3", {}, reg.event.title),
    h("div", { class: "badge" }, CATEGORY_LABELS[reg.event.category]),
    h("p", { class: "meta" }, `${formatDate(reg.event.event_date)} at ${reg.event.location}`),
    h("div", { class: "row" },
      h("button", { class: "ghost", onclick: () => cancelRegistration(reg.id) }, "Cancel registration")));
}

/* ----------------------------- actions ---------------------------------- */

const registerFor = (eventId) =>
  attempt(async () => {
    await api(`/events/${eventId}/registrations`, { method: "POST" });
    await loadData();
  }, "You are registered.");

const cancelRegistration = (registrationId) =>
  attempt(async () => {
    await api(`/registrations/${registrationId}`, { method: "DELETE" });
    await loadData();
  }, "Registration cancelled.");

const deleteEvent = (event) => {
  if (!confirm(`Delete "${event.title}" and all its registrations?`)) return;
  attempt(async () => {
    await api(`/events/${event.id}`, { method: "DELETE" });
    await loadData();
  }, "Event deleted.");
};

function toggleAttendees(eventId, listEl) {
  if (!listEl.hidden) {
    listEl.hidden = true;
    return;
  }
  attempt(async () => {
    const regs = await api(`/events/${eventId}/registrations`);
    listEl.replaceChildren(
      ...(regs.length
        ? regs.map((reg) => h("li", {}, `${reg.employee.full_name} (${reg.employee.email})`))
        : [h("li", { class: "muted" }, "No one has registered yet.")]));
    listEl.hidden = false;
  });
}

/* --------------------------- event dialog ------------------------------- */

const dialog = $("#eventDialog");
const eventForm = $("#eventForm");
let editingId = null;

function openDialog(event = null) {
  editingId = event ? event.id : null;
  $("#dialogTitle").textContent = event ? "Edit event" : "New event";
  eventForm.reset();
  if (event) {
    for (const field of ["title", "description", "category", "location", "max_capacity"]) {
      eventForm.elements[field].value = event[field] ?? "";
    }
    eventForm.elements.event_date.value = toLocalInput(event.event_date);
  }
  dialog.showModal();
}

$("#newEvent").addEventListener("click", () => openDialog());
$("#cancelDialog").addEventListener("click", () => dialog.close());

eventForm.addEventListener("submit", (submitEvent) => {
  submitEvent.preventDefault();
  const form = Object.fromEntries(new FormData(eventForm));
  const body = {
    ...form,
    description: form.description || null,
    event_date: new Date(form.event_date).toISOString(),
    max_capacity: Number(form.max_capacity),
  };
  attempt(async () => {
    await api(editingId ? `/events/${editingId}` : "/events", {
      method: editingId ? "PUT" : "POST",
      body,
    });
    dialog.close();
    await loadData();
  }, editingId ? "Event updated." : "Event created.");
});

/* ------------------------------ tabs ------------------------------------ */

document.querySelectorAll(".tab").forEach((button) =>
  button.addEventListener("click", () => {
    state.tab = button.dataset.tab;
    document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t === button));
    render();
  }));

$("#categoryFilter").addEventListener("change", () => attempt(loadData));

start();
