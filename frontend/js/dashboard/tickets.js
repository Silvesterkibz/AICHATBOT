// dashboard/tickets.js - the Tickets page and the ticket pop-up.
import { el, formatDate } from "../utils.js";
import { icon } from "../icons.js";
import { state } from "./state.js";
import { content, call, toast, attempt, primary, secondary, textButton, statusBadge, pageTitle, selectBox, emptyState, table, fill, openModal, setOpenCount } from "./ui.js";
import { refreshPage } from "./nav.js";

// ===========================================================================
// Tickets: shared helpers
// ===========================================================================

/** All tickets this user may see (admins: all; support: theirs + the queue). */
export async function loadTickets() {
  const tickets = await call("/api/tickets");
  setOpenCount(tickets.filter((t) => t.status !== "Resolved").length);
  state.newestKnownTicket = Math.max(state.newestKnownTicket, 0, ...tickets.map((t) => t.id));
  return tickets;
}

export const daysWaiting = (t) => t.status === "Resolved" ? 0 : Math.floor((Date.now() - new Date(t.created_at)) / 86400000);
export const emailProblem = (t) => Boolean(t.last_email && /failed|not set up/.test(t.last_email));

/** Small labels that only appear when something needs attention. */
export function ticketFlags(t) {
  return [
    t.priority === "High" ? el("span", { class: "flag email" }, "High") : null,
    daysWaiting(t) >= 2 ? el("span", { class: "flag waiting" }, `Waiting ${daysWaiting(t)} days`) : null,
    emailProblem(t) ? el("span", { class: "flag email" }, "Email not sent") : null,
  ];
}

function ticketTable(tickets) {
  const rows = tickets.map((t) => el("tr", { class: "clickable", onclick: () => attempt(() => openTicket(t.id)) },
    el("td", {},
      el("button", { class: "text-button", type: "button" }, t.subject || "(no message)"), ...ticketFlags(t),
      el("small", {}, `${t.reference} · ${t.customer_name}`)),
    el("td", {}, statusBadge(t.status)),
    el("td", {}, t.assigned_to === null ? el("span", { class: "muted" }, "Unassigned")
      : t.assigned_to === state.me.id ? "You" : t.assigned_name),
    el("td", { class: "muted" }, formatDate(t.created_at))));
  return table(["REQUEST / CUSTOMER", "STATUS", "ASSIGNED TO", "CREATED"], rows);
}

// ===========================================================================
// Tickets page
// ===========================================================================

const PAGE_SIZE = 25;

// One row of filter buttons. Each filter is a name + a test for a ticket.
const ADMIN_FILTERS = [
  ["All", () => true],
  ["Open", (t) => t.status === "Open"],
  ["In progress", (t) => t.status === "In progress"],
  ["Resolved", (t) => t.status === "Resolved"],
  ["Unassigned", (t) => t.assigned_to === null && t.status !== "Resolved"],
  ["Assigned to me", (t) => t.assigned_to === state.me.id],
];
const SUPPORT_FILTERS = [
  ["TICKETS", (t) => t.assigned_to === state.me.id && t.status !== "Resolved"],
  ["OPEN", (t) => t.assigned_to === null && t.status !== "Resolved"],
  ["RESOLVED", (t) => t.assigned_to === state.me.id && t.status === "Resolved"],
];
const ticketView = { filter: null, search: "", page: 0 };

export async function showTickets() {
  const tickets = await loadTickets();
  const isAdmin = state.me.role === "admin";
  const filters = isAdmin ? ADMIN_FILTERS : SUPPORT_FILTERS;
  if (!filters.some(([name]) => name === ticketView.filter)) ticketView.filter = filters[0][0];

  const filterRow = el("div", { class: "filters" });
  const listBox = el("div");

  function draw() {
    fill(filterRow, ...filters.map(([name, test]) => el("button", {
      type: "button",
      class: ticketView.filter === name ? "selected" : "",
      "aria-pressed": ticketView.filter === name ? "true" : "false",
      onclick: () => { ticketView.filter = name; ticketView.page = 0; draw(); },
    }, name, el("span", { class: "n" }, String(tickets.filter(test).length)))));

    const test = filters.find(([name]) => name === ticketView.filter)[1];
    const words = ticketView.search.toLowerCase();
    const visible = tickets.filter((t) => test(t) &&
      `${t.reference} ${t.subject} ${t.customer_name} ${t.customer_email}`.toLowerCase().includes(words));

    if (!visible.length) {
      fill(listBox, emptyState("inbox", "Nothing here."));
      return;
    }
    // 25 tickets per page.
    const pages = Math.ceil(visible.length / PAGE_SIZE);
    ticketView.page = Math.min(ticketView.page, pages - 1);
    const start = ticketView.page * PAGE_SIZE;
    const goTo = (label, page, disabled) => el("button", { class: "secondary", type: "button", disabled,
      onclick: () => { ticketView.page = page; draw(); } }, label);
    fill(listBox, 
      ticketTable(visible.slice(start, start + PAGE_SIZE)),
      pages > 1 ? el("div", { class: "pager" },
        goTo("← Previous", ticketView.page - 1, ticketView.page === 0),
        el("span", {}, `${start + 1}–${Math.min(start + PAGE_SIZE, visible.length)} of ${visible.length}`),
        goTo("Next →", ticketView.page + 1, ticketView.page >= pages - 1)) : null);
  }

  const searchInput = el("input", { placeholder: "Search…", value: ticketView.search, "aria-label": "Search tickets" });
  searchInput.addEventListener("input", () => { ticketView.search = searchInput.value; ticketView.page = 0; draw(); });

  fill(content, 
    pageTitle("TICKETS", isAdmin ? "Tickets" : "My tickets", null,
      isAdmin ? el("a", { class: "secondary", href: "/api/admin/tickets.csv", download: "" }, icon("download", 16), "Export CSV") : null,
      secondary("Refresh", refreshPage, "refresh")),
    el("div", { class: "tools" }, filterRow, el("label", { class: "search" }, icon("search", 17), searchInput)),
    listBox,
  );
  draw();
}

// ===========================================================================
// Ticket pop-up
// ===========================================================================

export async function openTicket(ticketId) {
  if (state.me.role === "admin" && !state.staffList.length) {
    state.staffList = (await call("/api/staff")).filter((p) => p.is_active);
  }
  const t = await call(`/api/tickets/${ticketId}`);
  const isAdmin = state.me.role === "admin";
  const canEdit = isAdmin || t.assigned_to === state.me.id;

  const afterChange = async (message) => {
    toast(message);
    await openTicket(ticketId);   // redraw the pop-up with fresh data
    await refreshPage();          // and the page behind it
  };

  // --- Main button: take it, or give it back ---
  let mainButton = null;
  if (t.assigned_to === null) {
    mainButton = primary("Take this ticket", () => attempt(async () => {
      await call(`/api/tickets/${ticketId}/take`, { method: "POST" });
      await afterChange("The ticket is now assigned to you.");
    }), "check");
  } else if (canEdit) {
    mainButton = secondary("Return to queue", () => attempt(async () => {
      await call(`/api/tickets/${ticketId}/release`, { method: "POST" });
      await afterChange("The ticket is back in the queue.");
    }), "undo");
  }

  // --- One message box: email the customer, or keep it as an internal note ---
  let messageBox = null;
  if (canEdit) {
    const text = el("textarea", { maxlength: "3000", "aria-label": "Message",
      placeholder: "Write a reply to the customer, or a note for the team…" });
    const send = (path, body, message) => attempt(async () => {
      if (!text.value.trim()) return toast("Write something first.", "error");
      await call(path, { method: "POST", body });
      await afterChange(message);
    });
    messageBox = el("div", { class: "ticket-block" }, text,
      el("div", { class: "message-actions" },
        primary("Email customer", () => send(`/api/tickets/${ticketId}/reply`, { text: text.value },
          `Reply emailed to ${t.customer_email}.`), "send"),
        secondary("Save as internal note", () => send(`/api/tickets/${ticketId}/notes`, { text: text.value },
          "Note saved."))));
  }

  // --- One row: status (+ priority and assignee for admins), one Save button ---
  let updateRow = null;
  if (canEdit) {
    const status = selectBox([["Open", "Open"], ["In progress", "In progress"], ["Resolved", "Resolved"]], t.status);
    const priority = isAdmin ? selectBox([["Low", "Low"], ["Normal", "Normal"], ["High", "High"]], t.priority) : null;
    const assignee = isAdmin ? selectBox([["", "Unassigned"], ...state.staffList.map((p) => [p.id, p.name])], t.assigned_to) : null;
    updateRow = el("form", { onsubmit: (event) => {
      event.preventDefault();
      attempt(async () => {
        const changes = {};   // only send what changed
        if (status.value !== t.status) changes.status = status.value;
        if (priority && priority.value !== t.priority) changes.priority = priority.value;
        if (assignee && String(assignee.value) !== String(t.assigned_to ?? "")) {
          changes.assigned_to = assignee.value === "" ? null : Number(assignee.value);
        }
        if (!Object.keys(changes).length) return toast("Nothing changed.");
        const result = await call(`/api/tickets/${ticketId}`, { method: "PATCH", body: changes });
        await afterChange(changes.status !== "Resolved" ? "Saved."
          : result.email_set_up ? "Saved. The customer will be emailed that it is resolved."
          : "Saved. No email was sent: email is not set up yet.");
      });
    } },
      el("div", { class: isAdmin ? "form-grid three" : "form-grid" },
        el("label", {}, "Status", status),
        priority ? el("label", {}, "Priority", priority) : null,
        assignee ? el("label", {}, "Assigned to", assignee) : null),
      el("button", { class: "secondary" }, "Save"));
  }

  // --- Folded sections: only opened when needed ---
  const folded = (title, count, ...children) => count ? el("details", {}, el("summary", {}, `${title} (${count})`), ...children) : null;

  openModal(`Ticket ${t.reference}`,
    el("div", { class: "ticket-meta" }, statusBadge(t.status), ...ticketFlags(t),
      el("small", {}, `${t.assigned_name ? "Assigned to " + t.assigned_name : "Unassigned"} · ${formatDate(t.created_at)}`)),
    mainButton ? el("div", { class: "message-actions" }, mainButton) : null,
    el("div", { class: "ticket-block" },
      el("h3", {}, "From"),
      el("p", {}, el("strong", {}, t.customer_name), ` · ${t.customer_email}`, t.customer_phone ? ` · ${t.customer_phone}` : "")),
    el("div", { class: "ticket-block" }, el("h3", {}, "Request"), el("p", { class: "pre" }, t.message)),
    !canEdit && t.assigned_to !== null ? el("p", { class: "info" }, "This ticket is assigned to someone else.") : null,
    messageBox,
    updateRow,
    folded("Chat before the request", t.chat_transcript.length,
      el("div", { class: "transcript" }, t.chat_transcript.map((m) =>
        el("p", {}, el("b", {}, m.role === "user" ? "Visitor: " : "Chatbot: "), m.content)))),
    folded("Other requests from this customer", t.other_tickets.length,
      el("ul", { class: "other-tickets" }, t.other_tickets.map((other) => el("li", {},
        statusBadge(other.status), textButton(other.reference, () => attempt(() => openTicket(other.id))),
        el("span", { class: "muted" }, formatDate(other.created_at)))))),
    folded("History", t.history.length,
      el("div", { class: "ticket-history" }, el("ol", {}, t.history.map((h) => el("li", {},
        el("strong", {}, `${h.action} · ${h.by_name}`),
        el("time", { datetime: h.created_at }, formatDate(h.created_at)),
        h.details ? el("p", { class: "pre" }, h.details) : null))))),
  );
}
