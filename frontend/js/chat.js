// chat.js - the chat window on the public website.
import { api, el } from "./utils.js";

const openButton = document.getElementById("chat-open");
const chatWindow = document.getElementById("chat-window");
const messagesBox = document.getElementById("chat-messages");
const questionForm = document.getElementById("question-form");
const questionInput = document.getElementById("question");
const sendButton = document.getElementById("question-send");
const requestForm = document.getElementById("request-form");
const errorBox = document.getElementById("chat-error");

// The conversation so far: [{ role: "user" | "assistant", content: "..." }]
const conversation = [];
let busy = false;

const SUGGESTIONS = [
  "What is IIM?",
  "What membership categories are available?",
  "Can students join IIM?",
  "What are the benefits of membership?",
  "How do I contact IIM Australia?",
];

// ---------- Showing messages ----------

function addMessage(role, text) {
  conversation.push({ role, content: text });
  const bubble = el(
    "div",
    { class: role === "user" ? "bubble you" : "bubble bot" },   // styles in css/public.css
    text,
  );
  messagesBox.append(bubble);
  messagesBox.scrollTop = messagesBox.scrollHeight;
}

function showError(message) {
  errorBox.textContent = message;
  errorBox.hidden = !message;
}

// Suggestion buttons already used (or typed) in this chat, so they are not offered again.
const asked = new Set();

/** Show the suggestion buttons that have not been asked yet (after the greeting and
 *  after every answer). When all of them have been asked, nothing is shown. */
function showSuggestions() {
  const left = SUGGESTIONS.filter((text) => !asked.has(text.toLowerCase()));
  if (!left.length) return;
  const box = el("div", { class: "suggestions", id: "suggestions" },
    left.length < SUGGESTIONS.length ? el("p", { class: "suggestions-label" }, "Other questions:") : null,
    left.map((text) =>
      el("button", {
        class: "suggestion",
        onclick: () => ask(text),
      }, text)));
  messagesBox.append(box);
}

// ---------- Asking a question ----------

async function ask(question) {
  question = question.trim();
  if (!question || busy) return;
  busy = true;
  sendButton.disabled = true;
  showError("");
  document.getElementById("suggestions")?.remove();
  requestForm.hidden = true;              // asking again closes an open request form

  const history = conversation.slice(-6); // what was said before this question
  asked.add(question.toLowerCase().replace(/\s+/g, " "));
  addMessage("user", question);
  questionInput.value = "";
  const typing = el("p", { class: "typing" }, "Typing…");
  messagesBox.append(typing);

  try {
    const reply = await api("/api/public/chat", { method: "POST", body: { message: question, history } });
    typing.remove();
    addMessage("assistant", reply.answer);
    if (reply.offer_request) {            // a contact answer: offer the form with a button
      addMessage("assistant", "Or you can leave a request below.");
      messagesBox.lastChild.append(el("button", { class: "bubble-button", type: "button",
        onclick: openRequestForm }, "Leave a request"));
    } else if (reply.needs_handoff) openRequestForm();
    else showSuggestions();               // offer the other questions
    messagesBox.scrollTop = messagesBox.scrollHeight;
  } catch (error) {
    typing.remove();
    showError(error.message);
  } finally {
    busy = false;
    sendButton.disabled = false;
    questionInput.focus();
  }
}

// ---------- Request form ----------

/** Show the request form INSIDE the conversation (one scroll area), under the last
 *  answer. The answer stays at the top of the chat, so the form does not hide it. */
function openRequestForm() {
  messagesBox.append(requestForm);
  requestForm.hidden = false;
  // The last real answer (not the "Or you can leave a request below" prompt).
  const lastAnswer = [...messagesBox.querySelectorAll(".bubble.bot")]
    .filter((bubble) => !bubble.querySelector(".bubble-button")).at(-1) ?? messagesBox.firstChild;
  messagesBox.scrollTop = Math.max(0, lastAnswer.offsetTop - messagesBox.offsetTop - 8);
  requestForm.querySelector("input[name=name]").focus({ preventScroll: true });
}

requestForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (busy) return;
  busy = true;
  showError("");
  const form = Object.fromEntries(new FormData(requestForm));
  const submitButton = requestForm.querySelector("button");
  submitButton.disabled = true;
  try {
    const result = await api("/api/public/tickets", {
      method: "POST",
      body: { ...form, chat_transcript: conversation.slice(-20) },
    });
    requestForm.reset();
    requestForm.hidden = true;
    addMessage("assistant",
      `Thank you! Your request has been sent. Your reference is ${result.reference}. ` +
      "We'll reply by email - please check your spam folder too.");
  } catch (error) {
    showError(error.message);
  } finally {
    busy = false;
    submitButton.disabled = false;
  }
});

// ---------- Buttons ----------

openButton.addEventListener("click", () => {
  chatWindow.hidden = false;
  openButton.hidden = true;
  if (!conversation.length) {
    addMessage("assistant", "Hi! I can answer questions about IIM Australia. How can I help?");
    showSuggestions();
  }
  questionInput.focus();
});

document.getElementById("chat-close").addEventListener("click", () => {
  chatWindow.hidden = true;
  openButton.hidden = false;
  openButton.focus();
});

document.getElementById("request-open").addEventListener("click", openRequestForm);
document.getElementById("request-cancel").addEventListener("click", () => { requestForm.hidden = true; });

questionForm.addEventListener("submit", (event) => {
  event.preventDefault();
  ask(questionInput.value);
});
