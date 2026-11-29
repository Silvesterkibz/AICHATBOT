// dashboard/staff.js - the Staff page (admins): staff table, "Add staff" and "Manage".
import { el } from "../utils.js";
import { state } from "./state.js";
import { content, call, toast, attempt, primary, secondary, textButton, pageTitle, selectBox, table, fill, openModal, closeModal } from "./ui.js";
import { loadTickets } from "./tickets.js";

// ===========================================================================
// Staff page (admin): table + "Manage" pop-up
// ===========================================================================

function showTemporaryPassword(email, password, isNew) {
  openModal(isNew ? "Staff member added" : "Password reset",
    el("p", {}, `Temporary password for ${email}:`),
    el("div", { class: "temp-password" }, password),
    el("p", { class: "info" }, "Give it to them privately. They must change it when they sign in. It will not be shown again."),
    el("div", { class: "modal-actions" }, primary("Done", closeModal)));
}

function openAddStaff() {
  const name = el("input", { required: true, maxlength: "100", autocomplete: "off" });
  const email = el("input", { required: true, type: "email", maxlength: "254", autocomplete: "off" });
  const role = selectBox([["support", "Support staff"], ["admin", "Admin"]], "support");
  const error = el("p", { class: "error", hidden: true, role: "alert" });
  openModal("Add a staff member",
    el("form", { onsubmit: async (event) => {
      event.preventDefault();
      try {
        const result = await call("/api/staff", { method: "POST", body: { name: name.value, email: email.value, role: role.value } });
        state.staffList = [];          // the Assign menu needs reloading
        await showStaff();
        showTemporaryPassword(result.email, result.temporary_password, true);
      } catch (problem) {
        error.textContent = problem.message;
        error.hidden = false;
      }
    } },
      el("div", { class: "form-grid" }, el("label", {}, "Full name", name), el("label", {}, "Email", email)),
      el("label", {}, "Role", role), error,
      el("div", { class: "modal-actions" }, el("button", { class: "primary" }, "Add"))));
}

function openManage(person) {
  const change = (changes, message) => attempt(async () => {
    await call(`/api/staff/${person.id}`, { method: "PATCH", body: changes });
    state.staffList = [];
    closeModal();
    toast(message);
    await showStaff();
  });
  openModal(`Manage ${person.name}`,
    el("p", {}, `${person.email} · ${person.role === "admin" ? "Admin" : "Support staff"} · ${person.is_active ? "Active" : "Disabled"}`),
    el("div", { class: "modal-actions", style: "justify-content:flex-start;flex-wrap:wrap" },
      secondary(person.role === "admin" ? "Make support staff" : "Make admin",
        () => change({ role: person.role === "admin" ? "support" : "admin" }, "Role changed.")),
      secondary("Reset password", () => confirm(`Give ${person.name} a new temporary password? They will be signed out.`)
        && attempt(async () => {
          const result = await call(`/api/staff/${person.id}/reset-password`, { method: "POST" });
          showTemporaryPassword(result.email, result.temporary_password, false);
        })),
      person.is_active
        ? secondary("Disable", () => confirm(`Disable ${person.name}? They are signed out and their open tickets go back to the queue.`)
            && change({ is_active: false }, `${person.name} is disabled.`))
        : secondary("Enable", () => change({ is_active: true }, `${person.name} is enabled.`))));
}

export async function showStaff() {
  const [people, tickets] = await Promise.all([call("/api/staff"), loadTickets()]);

  const staffRows = people.map((person) => {
    const active = tickets.filter((t) => t.assigned_to === person.id && t.status !== "Resolved").length;
    const isMe = person.id === state.me.id;
    return el("tr", {},
      el("td", {}, el("strong", {}, person.name + (isMe ? " (you)" : "")), el("small", {}, person.email)),
      el("td", {}, person.role === "admin" ? "Admin" : "Support"),
      el("td", {}, person.is_active ? (person.must_change_password ? "Temporary password" : "Active")
        : el("span", { class: "badge open" }, "Disabled")),
      el("td", {}, String(active)),
      el("td", {}, isMe ? null : textButton("Manage", () => openManage(person))));
  });

  fill(content, 
    pageTitle("STAFF", "Staff", null,
      primary("Add staff member", openAddStaff, "plus")),
    table(["NAME", "ROLE", "STATUS", "OPEN TICKETS", ""], staffRows)
  );
}
