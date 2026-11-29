# How to write knowledge files

The easiest way to add or change knowledge is the admin dashboard: Chatbot page,
"Add topic" or "Edit". The chatbot answers only from the topics there.

This folder is for IMPORTING many topics at once. Files are copied into the database
on the first start, or when an admin clicks "Import files". Until a topic is edited on
the dashboard, changes to its file are copied in when the server starts. After a
dashboard edit, the file is ignored for that topic (dashboard edits are never overwritten).
Files whose name starts with "_" (like this one) are ignored.

Each file = one topic. Format:

    title: Membership grades
    source: https://link-to-the-approved-page (or "IIM handbook p.4")
    question: What membership grades are there?
    question: Which membership should I choose?
    ---
    The approved answer goes here, in plain sentences.
    It can be several paragraphs. Long text is split into smaller
    "chunks" automatically.

Rules for the team:
- Only add text that IIM has APPROVED.
- Contact details must come from IIM's official website (the public team addresses,
  e.g. membership@iim-africa.org). Never add private staff emails or phone numbers.
- One clear topic per file gives better answers than one huge file.
- Add 3 to 6 "question:" lines: the different ways a visitor might ask about this
  topic, in their words. When a visitor's question is close to one of them, the
  chatbot gives this topic's answer. This is the biggest help for good matching.
- Start the answer with the direct answer in one sentence, then the details.
  For lists, put each item on its own line starting with "- ".
- After adding NEW files here, an admin clicks "Import files" in the dashboard
  (or runs:  python -m app.rag.knowledge  from the backend folder).
- Once a topic has been edited on the dashboard, change it there, not here.

The files below marked "SAMPLE" are placeholders to test the chatbot.
Replace them with the team's approved IIM knowledge chunks.
