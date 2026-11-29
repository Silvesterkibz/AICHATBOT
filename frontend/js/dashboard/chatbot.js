// dashboard/chatbot.js - the Chatbot page (admins): unanswered questions,
// "Try a question" and the knowledge topics editor.
import { el, formatDate } from "../utils.js";
import { content, call, toast, attempt, primary, secondary, textButton, pageTitle, emptyState, table, sectionHead, fill, openModal, closeModal } from "./ui.js";

// ===========================================================================
// Chatbot page (admin): unanswered questions, try a question, knowledge topics
// ===========================================================================

/** The Add / Edit topic pop-up. `topic` is empty for a new topic. */
function openTopic(topic = {}) {
  const isNew = !topic.id;
  const title = el("input", { required: true, maxlength: "150", value: topic.title || "" });
  const source = el("input", { maxlength: "300", value: topic.source || "", placeholder: "e.g. IIM website, Membership page" });
  const questions = el("textarea", { maxlength: "10000", class: "topic-questions",
    placeholder: "Can students join?\nIs there a student membership?\nHow do I join as a student?" });
  questions.value = topic.questions || "";
  const text = el("textarea", { required: true, maxlength: "20000", class: "topic-text",
    placeholder: "Start with the direct answer in one sentence, then the details." });
  text.value = topic.text || "";
  const error = el("p", { class: "error", hidden: true, role: "alert" });
  const saveButton = el("button", { class: "primary" }, "Save");

  const after = async (message) => {
    closeModal();
    toast(message);
    await showChatbot();
  };

  openModal(isNew ? "Add a knowledge topic" : `Edit: ${topic.title}`,
    el("form", { onsubmit: async (event) => {
      event.preventDefault();
      saveButton.disabled = true;
      try {
        const body = { title: title.value, source: source.value, questions: questions.value, text: text.value };
        if (isNew) await call("/api/admin/knowledge", { method: "POST", body });
        else await call(`/api/admin/knowledge/${topic.id}`, { method: "PUT", body });
        await after(isNew ? "Topic added. The chatbot uses it now." : "Topic saved. The chatbot uses it now.");
      } catch (problem) {
        error.textContent = problem.message;
        error.hidden = false;
      } finally {
        saveButton.disabled = false;
      }
    } },
      el("div", { class: "form-grid" }, el("label", {}, "Title", title), el("label", {}, "Source", source)),
      el("label", {}, "Questions visitors ask (one per line)", questions),
      el("label", {}, "Answer", text), error,
      el("div", { class: "modal-actions" },
        isNew ? null : topic.is_active
          ? secondary("Turn off", () => confirm(`Turn off "${topic.title}"? The chatbot stops using it.`) && attempt(async () => {
              await call(`/api/admin/knowledge/${topic.id}`, { method: "PATCH", body: { is_active: false } });
              await after("Topic turned off.");
            }))
          : secondary("Turn on", () => attempt(async () => {
              await call(`/api/admin/knowledge/${topic.id}`, { method: "PATCH", body: { is_active: true } });
              await after("Topic turned on.");
            })),
        saveButton)));
}

export async function showChatbot() {
  const [questions, knowledge] = await Promise.all([call("/api/admin/unanswered"), call("/api/admin/knowledge")]);

  // --- Unanswered questions ---
  const questionRows = questions.map((q) => el("tr", {},
    el("td", { style: "white-space:normal" }, q.question),
    el("td", {}, `${q.times_asked}×`),
    el("td", { class: "muted" }, formatDate(q.last_asked)),
    el("td", { class: "row-actions" },
      textButton("Add knowledge", () => openTopic({ title: q.question, questions: q.question })),
      textButton("Handled", () => attempt(async () => {
        await call("/api/admin/unanswered/handled", { method: "POST", body: { question: q.question } });
        toast("Marked as handled.");
        await showChatbot();
      })))));

  // --- Try a question ---
  const questionInput = el("input", { maxlength: "1000", required: true, placeholder: "Type a question a visitor might ask" });
  const results = el("div");
  const testForm = el("form", { class: "test-form", onsubmit: (event) => {
    event.preventDefault();
    attempt(async () => {
      const test = await call("/api/admin/knowledge/test", { method: "POST", body: { question: questionInput.value } });
      const used = test.matches.filter((m) => m.used);
      fill(results,
        el("p", { class: test.goes_to_person || !used.length ? "error" : "success" },
          test.goes_to_person ? "Personal account question: always handed to a person."
            : used.length ? `Best match: ${used[0].title}` +
              (used.length > 1 ? ` (the AI also sees: ${[...new Set(used.slice(1).map((m) => m.title))].join(", ")})` : "")
            : "Nothing close enough: the chatbot would hand this to a person."),
        el("small", {}, "Closest matches: " +
          test.matches.map((m) => `${m.title}${m.matched ? ` (“${m.matched}”)` : ""} ${m.score.toFixed(2)}`).join(" · ") +
          ` (needs ${test.min_relevance.toFixed(2)} or more)`));
    });
  } }, el("label", {}, "Try a question", questionInput), el("button", { class: "secondary" }, "Test"));

  // --- Knowledge topics ---
  const busy = (button, action) => attempt(async () => {
    button.disabled = true;
    try { await action(); } finally { button.disabled = false; }
  });
  const rebuildButton = secondary("Rebuild", () => busy(rebuildButton, async () => {
    const result = await call("/api/admin/knowledge/rebuild", { method: "POST" });
    toast(`Knowledge rebuilt: ${result.topics} topics, ${result.questions} questions, ${result.chunks} chunks.`);
    await showChatbot();
  }), "refresh");
  const importButton = knowledge.not_imported.length ? secondary(`Import files (${knowledge.not_imported.length})`,
    () => busy(importButton, async () => {
      const result = await call("/api/admin/knowledge/import", { method: "POST" });
      toast(`Imported ${result.imported} topic(s).`);
      await showChatbot();
    }), "download") : null;

  const questionCount = (topic) => topic.questions.split("\n").filter((line) => line.trim()).length;
  const topicRows = knowledge.topics.map((topic) => el("tr", {},
    el("td", {}, el("strong", {}, topic.title), topic.source ? el("small", {}, topic.source) : null),
    el("td", {}, questionCount(topic)
      ? String(questionCount(topic))
      : el("span", { class: "badge open", title: "Add questions so visitors find this topic" }, "None")),
    el("td", {}, String(topic.chunks)),
    el("td", { class: "muted" }, formatDate(topic.updated_at), el("small", {}, topic.updated_by || "Imported file")),
    el("td", {}, el("span", { class: topic.is_active ? "badge resolved" : "badge" }, topic.is_active ? "On" : "Off")),
    el("td", {}, textButton("Edit", () => openTopic(topic)))));

  fill(content,
    pageTitle("CHATBOT", "Chatbot", null, primary("Add topic", () => openTopic(), "plus")),

    sectionHead("Unanswered questions"),
    questionRows.length ? table(["QUESTION", "ASKED", "LAST ASKED", ""], questionRows)
      : emptyState("help", "Nothing to review."),

    el("section", { class: "panel mt" }, testForm, results),

    sectionHead(`Knowledge (${knowledge.topics.filter((t) => t.is_active).length} on)`,
      el("div", { class: "row-actions" }, importButton, rebuildButton)),
    topicRows.length ? table(["TOPIC", "QUESTIONS", "CHUNKS", "UPDATED", "STATUS", ""], topicRows)
      : emptyState("book", "No knowledge yet.", "Add a topic so the chatbot can answer questions."),
  );
}
