// dashboard/main.js - starts the staff dashboard: sidebar menu, sign-out,
// the 60-second check for new tickets and the inactivity warning.
import { api, el } from "../utils.js";
import { icon, fillIcons } from "../icons.js";
import { state } from "./state.js";
import { call, toast, attempt, setOpenCount } from "./ui.js";
import { setPages, openPage } from "./nav.js";
import { showTickets } from "./tickets.js";
import { showOverview } from "./overview.js";
import { showChatbot } from "./chatbot.js";
import { showStaff } from "./staff.js";

const nav = document.getElementById("nav");
const idleRoot = document.getElementById("idle-root");
const IDLE_MINUTES = 15;   // the server signs people out after 15 quiet minutes

// ===========================================================================
// Sidebar menu
// ===========================================================================

const PAGES = {
  overview: { label: "Overview", icon: "dashboard", adminOnly: true, show: showOverview },
  tickets: { label: "Tickets", icon: "inbox", adminOnly: false, show: showTickets },
  chatbot: { label: "Chatbot", icon: "message", adminOnly: true, show: showChatbot },
  staff: { label: "Staff", icon: "users", adminOnly: true, show: showStaff },
};

function buildMenu() {
  for (const [name, page] of Object.entries(PAGES)) {
    if (page.adminOnly && state.me.role !== "admin") continue;
    const label = name === "tickets" && state.me.role !== "admin" ? "My tickets" : page.label;
    nav.append(el("button", { type: "button", "data-page": name, onclick: () => openPage(name) },
      icon(page.icon, 19), label,
      name === "tickets" ? el("span", { class: "count", id: "open-count", hidden: true }) : null));
  }
}
setPages(PAGES);

// ===========================================================================
// Automatic check for new tickets (every minute)
// ===========================================================================

// Uses api() directly (not call()) and a "quiet" server check, so this does NOT
// count as activity: an unattended dashboard still signs out after 15 minutes.
setInterval(async () => {
  try {
    const summary = await api("/api/tickets/summary");
    setOpenCount(summary.not_resolved);
    if (summary.newest_id > state.newestKnownTicket) {
      if (state.newestKnownTicket) toast("A new request has arrived. Click Refresh to see it.");
      state.newestKnownTicket = summary.newest_id;
    }
  } catch (error) {
    if (error.status === 401) location.href = "/login.html";
  }
}, 60000);

// ===========================================================================
// Inactivity warning (the server signs people out after 15 quiet minutes)
// ===========================================================================

setInterval(() => {
  const quietMinutes = (Date.now() - state.lastActivity) / 60000;
  if (quietMinutes >= IDLE_MINUTES) {
    location.href = "/login.html";
  } else if (quietMinutes >= IDLE_MINUTES - 2 && !idleRoot.firstChild) {
    idleRoot.append(el("div", { class: "idle-warning", role: "alertdialog", "aria-label": "Inactivity warning" },
      el("p", {}, "You will be signed out in about 2 minutes because of inactivity."),
      el("button", { class: "primary", type: "button", onclick: () => attempt(async () => {
        await call("/api/auth/me");   // a normal request resets the 15-minute timer
        idleRoot.replaceChildren();
      }) }, "Stay signed in"),
      el("button", { class: "secondary", type: "button", onclick: () => signOut() }, "Sign out")));
  }
}, 20000);

// ===========================================================================
// Start
// ===========================================================================

async function signOut() {
  await api("/api/auth/logout", { method: "POST" }).catch(() => {});
  location.href = "/login.html";
}

document.getElementById("logout").addEventListener("click", (event) => {
  event.preventDefault();
  signOut();
});

fillIcons();

try {
  state.me = await call("/api/auth/me");
} catch {
  location.href = "/login.html";
}

if (state.me) {
  if (state.me.must_change_password) location.href = "/change-password.html";
  document.getElementById("profile-initial").textContent = state.me.name.slice(0, 1).toUpperCase();
  document.getElementById("profile-name").textContent = state.me.name;
  document.getElementById("profile-role").textContent = state.me.role === "admin" ? "Admin" : "Support staff";
  buildMenu();
  openPage(state.me.role === "admin" ? "overview" : "tickets");
}
