// dashboard/nav.js - opening and refreshing dashboard pages.
import { el } from "../utils.js";
import { state } from "./state.js";
import { content, attempt, fill, closeModal } from "./ui.js";

const nav = document.getElementById("nav");

// The pages (filled in by main.js with setPages, so this file does not need to import them).
let pages = {};

/** main.js gives the list of pages here once, at start-up. */
export function setPages(list) {
  pages = list;
}

export function openPage(name) {
  state.currentPage = name;
  closeModal();
  for (const button of nav.children) {
    const active = button.dataset.page === name;
    button.classList.toggle("active", active);
    button.setAttribute("aria-current", active ? "page" : "false");
  }
  document.getElementById("crumb").textContent = nav.querySelector(`[data-page=${name}]`).childNodes[1].textContent;
  fill(content, el("p", { class: "muted" }, "Loading…"));
  attempt(pages[name].show);
}

export const refreshPage = () => attempt(() => pages[state.currentPage].show());
