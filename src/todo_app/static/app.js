"use strict";

const state = {
  tree: [],
  selectedId: null,
  collapsed: new Set(JSON.parse(localStorage.getItem("collapsed") || "[]")),
  token: localStorage.getItem("token") || "",
  query: "",
  hideCompleted: false,
  dialogParentId: null,
};

const $ = (sel) => document.querySelector(sel);

// --- API helper ---

async function api(path, options = {}, retried = false) {
  const headers = { Authorization: `Bearer ${state.token}`, ...(options.headers || {}) };
  if (options.body) headers["Content-Type"] = "application/json";
  const resp = await fetch(path, { ...options, headers });
  if (resp.status === 401) {
    if (retried) throw new Error("unauthorized");
    await askToken();
    return api(path, options, true);
  }
  if (resp.status === 409) {
    const body = await resp.json();
    throw { conflict: body.detail };
  }
  if (!resp.ok) {
    const body = await resp.json().catch(() => ({}));
    const msg = typeof body.detail === "string" ? body.detail : resp.statusText;
    alert(msg);
    throw new Error(msg);
  }
  return resp.status === 204 ? null : resp.json();
}

function askToken() {
  return new Promise((resolve) => {
    const dialog = $("#token-dialog");
    dialog.returnValue = "";
    dialog.showModal();
    dialog.addEventListener("close", () => {
      state.token = $("#token-input").value.trim();
      localStorage.setItem("token", state.token);
      resolve();
    }, { once: true });
  });
}

// --- strategy conflict dialog ---

function askStrategy(verb, counts) {
  const dialog = $("#strategy-dialog");
  if (verb === "complete") {
    $("#strategy-title").textContent = "Task has open subtasks";
    $("#strategy-message").textContent =
      `${counts.open_descendants} open subtask(s) underneath. Complete them too, ` +
      "or move the open branches out to top level first?";
    $("#strategy-cascade").textContent = "Complete everything";
    $("#strategy-detach").textContent = "Move open subtasks out, then complete";
  } else {
    $("#strategy-title").textContent = "Task has subtasks";
    $("#strategy-message").textContent =
      `Deleting this also affects ${counts.descendants} subtask(s) and ` +
      `${counts.notes} note(s) in the subtree.`;
    $("#strategy-cascade").textContent = "Delete everything";
    $("#strategy-detach").textContent = "Move subtasks to top level, delete only this";
  }
  return new Promise((resolve) => {
    const done = (value) => { dialog.close(); resolve(value); };
    $("#strategy-cascade").onclick = () => done("cascade");
    $("#strategy-detach").onclick = () => done("detach");
    dialog.querySelector("[data-close]").onclick = () => done(null);
    dialog.showModal();
  });
}

// --- data loading ---

async function load() {
  const params = new URLSearchParams();
  if (state.query) params.set("query", state.query);
  if (state.hideCompleted) params.set("include_completed", "false");
  state.tree = await api(`/api/tasks?${params}`);
  renderTree();
  if (state.selectedId) {
    const exists = findNode(state.tree, state.selectedId);
    if (exists) await renderDetail(state.selectedId);
    else closeDetail();
  }
}

function findNode(nodes, id) {
  for (const n of nodes) {
    if (n.id === id) return n;
    const hit = findNode(n.children, id);
    if (hit) return hit;
  }
  return null;
}

// --- tree rendering ---

function renderTree() {
  const root = $("#tree");
  root.replaceChildren(...state.tree.map(renderNode));
  $("#empty").hidden = state.tree.length > 0;
}

function renderNode(node) {
  const li = document.createElement("li");
  const row = document.createElement("div");
  row.className = "node-row" + (node.status === "done" ? " done" : "") +
    (node.id === state.selectedId ? " selected" : "");

  const twist = document.createElement("button");
  twist.className = "twist" + (node.children.length ? "" : " leaf");
  twist.textContent = state.collapsed.has(node.id) ? "▶" : "▼";
  twist.onclick = () => {
    state.collapsed.has(node.id) ? state.collapsed.delete(node.id) : state.collapsed.add(node.id);
    localStorage.setItem("collapsed", JSON.stringify([...state.collapsed]));
    renderTree();
  };

  const checkbox = document.createElement("input");
  checkbox.type = "checkbox";
  checkbox.checked = node.status === "done";
  checkbox.title = node.status === "done" ? "Reopen" : "Complete";
  checkbox.onclick = (e) => { e.preventDefault(); toggleComplete(node); };

  const title = document.createElement("span");
  title.className = "node-title";
  title.textContent = node.title;
  title.onclick = () => selectTask(node.id);

  const badges = document.createElement("span");
  badges.className = "badges";
  if (node.priority) {
    badges.append(badge(node.priority, `prio-${node.priority}`));
  }
  if (node.due_date) {
    const overdue = node.status === "open" && node.due_date < new Date().toISOString().slice(0, 10);
    badges.append(badge(`due ${node.due_date}`, overdue ? "overdue" : ""));
  }
  if (node.note_count) {
    badges.append(badge(`${node.note_count} 📝`));
  }

  row.append(twist, checkbox, title, badges);
  li.append(row);

  if (node.children.length && !state.collapsed.has(node.id)) {
    const ul = document.createElement("ul");
    ul.append(...node.children.map(renderNode));
    li.append(ul);
  }
  return li;
}

function badge(text, cls = "") {
  const span = document.createElement("span");
  span.className = `badge ${cls}`;
  span.textContent = text;
  return span;
}

// --- complete / reopen ---

async function toggleComplete(node) {
  try {
    if (node.status === "done") {
      await api(`/api/tasks/${node.id}/reopen`, { method: "POST" });
    } else {
      await api(`/api/tasks/${node.id}/complete`, { method: "POST" });
    }
  } catch (err) {
    if (!err.conflict) return;
    const strategy = await askStrategy("complete", err.conflict);
    if (!strategy) return;
    await api(`/api/tasks/${node.id}/complete`, {
      method: "POST",
      body: JSON.stringify({ strategy }),
    });
  }
  await load();
}

// --- detail panel ---

async function selectTask(id) {
  state.selectedId = id;
  await renderDetail(id);
  renderTree();
}

function closeDetail() {
  state.selectedId = null;
  $("#detail").hidden = true;
  renderTree();
}

async function renderDetail(id) {
  const task = await api(`/api/tasks/${id}`);
  const form = $("#detail-form");
  form.title.value = task.title;
  form.description.value = task.description || "";
  form.priority.value = task.priority || "";
  form.due_date.value = task.due_date || "";
  $("#detail-meta").textContent =
    `#${task.id} · ${task.status}` +
    (task.completed_at ? ` · completed ${task.completed_at.slice(0, 10)}` : "") +
    ` · created ${task.created_at.slice(0, 10)}`;

  const notes = $("#notes");
  notes.replaceChildren(...task.notes.map((note) => renderNote(note)));
  $("#detail").hidden = false;
}

function renderNote(note) {
  const li = document.createElement("li");
  const content = document.createElement("p");
  content.className = "note-content";
  content.textContent = note.content;

  const foot = document.createElement("div");
  foot.className = "note-foot";
  const date = document.createElement("span");
  date.className = "note-date";
  date.textContent = note.updated_at.slice(0, 16).replace("T", " ");

  const edit = document.createElement("button");
  edit.textContent = "Edit";
  edit.onclick = () => {
    const area = document.createElement("textarea");
    area.rows = 2;
    area.value = note.content;
    const save = document.createElement("button");
    save.textContent = "Save";
    save.onclick = async () => {
      await api(`/api/notes/${note.id}`, { method: "PATCH", body: JSON.stringify({ content: area.value }) });
      await renderDetail(state.selectedId);
      await load();
    };
    const cancel = document.createElement("button");
    cancel.textContent = "Cancel";
    cancel.className = "ghost";
    cancel.onclick = () => renderDetail(state.selectedId);
    li.replaceChildren(area, save, cancel);
    area.focus();
  };

  const del = document.createElement("button");
  del.textContent = "Delete";
  del.className = "danger-link";
  del.onclick = async () => {
    await api(`/api/notes/${note.id}`, { method: "DELETE" });
    await renderDetail(state.selectedId);
    await load();
  };

  foot.append(date, edit, del);
  li.append(content, foot);
  return li;
}

// --- create / save / delete ---

function openTaskDialog(parentId) {
  state.dialogParentId = parentId ?? null;
  $("#task-dialog-title").textContent = parentId ? "New subtask" : "New task";
  const form = $("#task-form");
  form.reset();
  $("#task-dialog").showModal();
}

async function submitTaskDialog() {
  const form = $("#task-form");
  const payload = {
    title: form.title.value,
    parent_id: state.dialogParentId,
    description: form.description.value || null,
    priority: form.priority.value || null,
    due_date: form.due_date.value || null,
  };
  const created = await api("/api/tasks", { method: "POST", body: JSON.stringify(payload) });
  if (payload.parent_id) state.collapsed.delete(payload.parent_id);
  await load();
  await selectTask(created.id);
}

async function saveDetail(event) {
  event.preventDefault();
  const form = $("#detail-form");
  await api(`/api/tasks/${state.selectedId}`, {
    method: "PATCH",
    body: JSON.stringify({
      title: form.title.value,
      description: form.description.value || null,
      priority: form.priority.value || null,
      due_date: form.due_date.value || null,
    }),
  });
  await load();
  await renderDetail(state.selectedId);
}

async function deleteSelected() {
  const id = state.selectedId;
  try {
    if (!confirm("Delete this task?")) return;
    await api(`/api/tasks/${id}`, { method: "DELETE" });
  } catch (err) {
    if (!err.conflict) return;
    const strategy = await askStrategy("delete", err.conflict);
    if (!strategy) return;
    await api(`/api/tasks/${id}?strategy=${strategy}`, { method: "DELETE" });
  }
  closeDetail();
  await load();
}

// --- wiring ---

$("#new-task").onclick = () => openTaskDialog(null);
$("#add-subtask").onclick = () => openTaskDialog(state.selectedId);
$("#task-form").onsubmit = (e) => {
  if (e.submitter && e.submitter.value === "create") submitTaskDialog();
};
$("#task-dialog [data-close]").onclick = () => $("#task-dialog").close();
$("#detail-form").onsubmit = saveDetail;
$("#detail-close").onclick = closeDetail;
$("#delete-task").onclick = deleteSelected;

$("#note-form").onsubmit = async (e) => {
  e.preventDefault();
  const content = $("#note-input").value;
  await api(`/api/tasks/${state.selectedId}/notes`, { method: "POST", body: JSON.stringify({ content }) });
  $("#note-input").value = "";
  await renderDetail(state.selectedId);
  await load();
};

let filterTimer;
$("#filter").oninput = (e) => {
  clearTimeout(filterTimer);
  filterTimer = setTimeout(() => {
    state.query = e.target.value.trim();
    load();
  }, 250);
};

$("#hide-completed").onchange = (e) => {
  state.hideCompleted = e.target.checked;
  load();
};

(async function init() {
  if (!state.token) await askToken();
  await load();
})();
