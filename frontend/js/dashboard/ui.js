import { api, el } from "../utils.js";
import { icon } from "../icons.js";
import { state } from "./state.js";

// Areas of dashboard.html that the pages draw into.
export const content = document.getElementById("content");
const modalRoot = document.getElementById("modal-root");
const toastRoot = document.getElementById("toast-root");

// ===========================================================================
// Talking to the server, messages and errors
// ===========================================================================

/** Call the API. If the session has ended, go back to the sign-in page. */
export async function call(path, options) {
  try {
    const result = await api(path, options);
    state.lastActivity = Date.now();
    return result;
  } catch (error) {
    if (error.status === 401) location.href = "/login.html";
    if (error.status === 403 && /temporary password/.test(error.message)) location.href = "/change-password.html";
    throw error;
  }
}

/**  "success"  "error". */
export function toast(text, kind = "success") {
  const box = el("div", { class: `${kind} toast`, role: kind === "error" ? "alert" : "status" }, text);
  toastRoot.replaceChildren(box);
  setTimeout(() => box.remove(), 6000);
}

/** Run an action; if it fails, show the reason. */
export async function attempt(action) {
  try {
    await action();
  } catch (error) {
    toast(error.message, "error");
  }
}
// ===========================================================================
// Small building blocks (class names come from desk.css)
// ===========================================================================

export const primary = (label, onclick, iconName) =>
  el("button", { class: "primary", type: "button", onclick }, iconName ? icon(iconName, 16) : null, label);
export const secondary = (label, onclick, iconName) =>
  el("button", { class: "secondary", type: "button", onclick }, iconName ? icon(iconName, 16) : null, label);
export const textButton = (label, onclick, extraClass = "") =>
  el("button", { class: `text-button ${extraClass}`, type: "button", onclick }, label);

export const statusBadge = (status) => el("span", { class: "badge " + status.toLowerCase().replace(" ", "") }, status);

export function pageTitle(eyebrow, title, subtitle, ...actions) {
  return el("div", { class: "page-title" },
    el("div", {}, el("div", { class: "eyebrow" }, eyebrow), el("h1", {}, title), subtitle ? el("p", {}, subtitle) : null),
    actions.some(Boolean) ? el("div", { class: "actions" }, actions) : null);
}

export function selectBox(options, value) {
  return el("select", {}, options.map(([optionValue, label]) => {
    const option = el("option", { value: optionValue }, label);
    if (String(optionValue) === String(value ?? "")) option.selected = true;
    return option;
  }));
}

export const emptyState = (iconName, title, text) =>
  el("div", { class: "table-wrap" }, el("div", { class: "empty" }, icon(iconName, 24), el("h3", {}, title), text ? el("p", {}, text) : null));

export const table = (headings, rows) => el("div", { class: "table-wrap" },
  el("table", {}, el("thead", {}, el("tr", {}, headings.map((h) => el("th", {}, h)))), el("tbody", {}, rows)));

export const sectionHead = (title, ...right) => el("div", { class: "section-head mt" }, el("h2", {}, title), ...right);

/** Put new content inside a box. Empty parts (null / false) are skipped.
 * (The browser's own replaceChildren() would show the word "null" for them.) */
export function fill(box, ...children) {
  box.replaceChildren(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
}

// ===========================================================================
// Pop-up window (with keyboard support)
// ===========================================================================

let focusBeforeModal = null;

export function closeModal() {
  if (!modalRoot.firstChild) return;
  modalRoot.replaceChildren();
  document.removeEventListener("keydown", modalKeys);
  // Put the keyboard focus back where it was (e.g. on the ticket that was opened).
  if (focusBeforeModal && document.contains(focusBeforeModal)) focusBeforeModal.focus();
}

/** Escape closes the pop-up; Tab and Shift+Tab stay inside it ("focus trap"). */
function modalKeys(event) {
  if (event.key === "Escape") return closeModal();
  if (event.key !== "Tab") return;
  const focusable = [...modalRoot.querySelectorAll("button, a[href], input, select, textarea, summary")]
    .filter((element) => !element.disabled && element.offsetParent !== null);
  if (!focusable.length) return;
  const [first, last] = [focusable[0], focusable[focusable.length - 1]];
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
}

export function openModal(title, ...children) {
  const alreadyOpen = Boolean(modalRoot.firstChild);
  if (!alreadyOpen) {
    focusBeforeModal = document.activeElement;
    document.addEventListener("keydown", modalKeys);
  }
  const modal = el("section", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": title },
    el("div", { class: "section-head" }, el("h2", {}, title),
      el("button", { class: "icon", type: "button", "aria-label": "Close", onclick: closeModal }, icon("close", 20))),
    ...children);
  modal.addEventListener("click", (event) => event.stopPropagation());
  modalRoot.replaceChildren(el("div", { class: "overlay", onclick: closeModal }, modal));
  if (!alreadyOpen) modal.querySelector("button.primary, textarea, input, select, button.icon")?.focus();
}

export function setOpenCount(number) {
  const badge = document.getElementById("open-count");
  if (!badge) return;
  badge.textContent = String(number);
  badge.hidden = number === 0;
}
