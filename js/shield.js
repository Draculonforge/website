const byId = (id) => document.getElementById(id);
const editor = byId("editor");
const statusLine = byId("status");
const sections = {
  games: [
    "Weekly Games",
    "Use a cancellation date to skip one session or a resume date to put a game on hold. Enter one note per line.",
  ],
  rotation: [
    "Saturday rotation",
    "Choose a Saturday and a repeat interval in whole weeks, expressed in days.",
  ],
  community: [
    "Council & play-by-post",
    "Enter one play-by-post game per line. Edit staff names, roles and contacts in Discord Markdown. This listing does not grant access.",
  ],
  events: [
    "Special Events",
    "Schedule an announcement, a reminder in minutes before the start, or both. Enable to queue delivery.",
  ],
  rules: [
    "My Automations",
    "Games and council posts use the latest saved listings. Custom posts require a title and message. Start sets the first delivery and weekday.",
  ],
};
const labels = {
  dm: "Dungeon Master",
  cancel: "Cancel session on",
  resume: "Resume on",
  announce: "Announce at",
  kind: "Announcement type",
  start: "Start",
  channel: "Discord channel",
};
let state,
  dirty = false;
function add(parent, tag, text = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  parent.append(el);
  return el;
}
function button(parent, text, action) {
  const b = add(parent, "button", text);
  b.type = "button";
  b.onclick = action;
  return b;
}
function row(section, group, item) {
  const box = add(group, "fieldset");
  box.dataset.id = item.id || "";
  add(box, "legend", item.title || item.kind || sections[section][0]);
  const fields = add(box, "div");
  fields.className = "fields";
  for (const [key, type] of Object.entries(state.fields[section])) {
    const list = Array.isArray(type);
    const optional = !list && type.endsWith("?");
    const name =
      labels[key] ||
      key.replaceAll("_", " ").replace(/^./, (s) => s.toUpperCase());
    const label = add(fields, "label", name + (optional ? " (optional)" : ""));
    const input = add(
      label,
      list ? "select" : type.startsWith("textarea") ? "textarea" : "input",
    );
    input.name = key;
    if (list)
      for (const value of type) add(input, "option", value).value = value;
    else if (input.tagName === "TEXTAREA") {
      label.className = "wide";
      input.rows = key === "council_description" ? 20 : 4;
    } else input.type = type.replace("?", "");
    if (type === "checkbox") input.checked = !!item[key];
    else {
      input.required = !optional;
      if (input.type === "number") input.min = 1;
      if (item[key] != null) input.value = item[key];
    }
  }
  if (!["community", "rotation"].includes(section))
    button(box, "Remove", () => {
      box.remove();
      dirty = true;
    });
}
function render() {
  editor.hidden = false;
  byId("login").hidden = true;
  statusLine.textContent =
    "Signed in as " +
    state.user +
    " • " +
    (state.active ? "Delivery enabled" : "Delivery disabled on server");
  for (const id of ["links", "sections", "log"]) byId(id).replaceChildren();
  for (const [key, [title, help]] of Object.entries(sections)) {
    add(byId("links"), "a", title).href = "#" + key;
    const section = add(byId("sections"), "section");
    section.id = key;
    add(section, "h2", title);
    add(section, "p", help);
    const group = add(section, "div");
    for (const item of state.data[key]) row(key, group, item);
    if (!["community", "rotation"].includes(key))
      button(
        section,
        "Add " + { games: "game", rules: "automation", events: "event" }[key],
        () => {
          row(key, group, { id: crypto.randomUUID() });
          dirty = true;
          group.lastChild.querySelector("input,select").focus();
        },
      );
  }
  add(byId("links"), "a", "History").href = "#history";
  for (const h of state.history)
    add(
      byId("log"),
      "li",
      [
        new Date(h.due * 1000).toLocaleString("en-US", {
          timeZone: "America/Chicago",
        }),
        h.channel,
        h.label,
        h.result,
      ].join(" • "),
    );
  if (!state.history.length) add(byId("log"), "li", "No deliveries recorded.");
}
function collect() {
  const data = {};
  for (const section of Object.keys(sections)) {
    data[section] = Array.from(
      byId(section).querySelectorAll("fieldset"),
      (box) => {
        const item = {};
        if (box.dataset.id) item.id = box.dataset.id;
        for (const field of box.querySelectorAll("[name]")) {
          if (field.type === "checkbox") item[field.name] = field.checked;
          else if (field.value.trim())
            item[field.name] =
              field.type === "number"
                ? field.valueAsNumber
                : field.value.trim();
        }
        return item;
      },
    );
  }
  return data;
}
async function request(path, body) {
  return fetch(
    "/shield/" + path,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {},
  );
}
editor.oninput = () => (dirty = true);
window.onbeforeunload = (e) => {
  if (dirty) {
    e.preventDefault();
    e.returnValue = true;
  }
};
editor.onsubmit = async (e) => {
  e.preventDefault();
  editor.inert = true;
  try {
    const res = await request("data", {
      version: state.version,
      data: collect(),
    });
    if (!res.ok) {
      statusLine.textContent =
        res.status === 400 || res.status === 409
          ? (await res.json()).error
          : "Unable to save. Check staff access and sign in again.";
    } else {
      state = await res.json();
      dirty = false;
      render();
      statusLine.textContent = "Changes saved. " + statusLine.textContent;
    }
  } catch {
    statusLine.textContent = "Save unconfirmed. Check your connection.";
  } finally {
    editor.inert = false;
    statusLine.scrollIntoView();
  }
};
byId("logout").onclick = async () => {
  if (dirty && !confirm("Discard unsaved changes?")) return;
  try {
    if ((await request("logout", {})).ok) {
      dirty = false;
      location.reload();
      return;
    }
  } catch {}
  alert("Sign out failed. Please retry.");
};
async function init() {
  try {
    const res = await request("data");
    if ([401, 403].includes(res.status)) {
      statusLine.textContent =
        "Staff entrance • An authorized Discord role is required.";
      byId("login").hidden = false;
      return;
    }
    if (!res.ok) throw Error();
    state = await res.json();
    render();
  } catch {
    statusLine.textContent =
      "Administration service unavailable. Editing is locked.";
  }
}
init();
