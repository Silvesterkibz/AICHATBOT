// dashboard/overview.js - the Overview page (admins): 4 numbers + "Needs attention".
import { el } from "../utils.js";
import { icon } from "../icons.js";
import { state } from "./state.js";
import { content, call, attempt, secondary, textButton, pageTitle, emptyState, sectionHead, fill } from "./ui.js";
import { openPage } from "./nav.js";
import { loadTickets, daysWaiting, emailProblem, openTicket } from "./tickets.js";

// ===========================================================================
// Overview (admin): 4 numbers + "Needs attention"
// ===========================================================================

export async function showOverview() {
  const [stats, tickets] = await Promise.all([call("/api/admin/stats"), loadTickets()]);

  const stat = (label, value, iconName) => el("section", { class: "stat" },
    el("div", {}, el("span", {}, label), icon(iconName, 18)), el("strong", {}, String(value)));

  // Each ticket appears once, with the most important reason.
  const reasonFor = (t) => t.status === "Resolved" ? null
    : emailProblem(t) ? "Email not sent"
    : t.assigned_to === null ? "Unassigned"
    : daysWaiting(t) >= 2 ? `Waiting ${daysWaiting(t)} days`
    : null;
  const attention = tickets.filter(reasonFor).slice(0, 10);

  fill(content, 
    pageTitle("OVERVIEW", `Welcome, ${state.me.name}`, null),
    el("div", { class: "stats" },
      stat("Open", stats.tickets_open, "inbox"),
      stat("In progress", stats.tickets_in_progress, "users"),
      stat("Unassigned", stats.tickets_unassigned, "clock"),
      stat("Resolved", stats.tickets_resolved, "check")),
    sectionHead("Needs attention", textButton("All tickets →", () => openPage("tickets"))),
    attention.length
      ? el("ul", { class: "attention" }, attention.map((t) => el("li", {},
          el("span", { class: "why" }, el("span", { class: "flag waiting" }, reasonFor(t))),
          el("span", { class: "what" }, `${t.reference} · ${t.customer_name} · ${t.subject}`),
          secondary("Open", () => attempt(() => openTicket(t.id))))))
      : emptyState("check", "All caught up."),
  );
}
