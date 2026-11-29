# IIM Chatbot

RAG chatbot and support desk for IIM Australia (team capstone project).

- Visitors ask questions on the website. The chatbot answers **only from approved IIM knowledge**.
- If it cannot answer, the visitor leaves a request, which becomes a **ticket**.
- **Admins** and **support staff** sign in to a dashboard to handle tickets.

Contact emails in the knowledge are IIM's public addresses from the official website (iim-africa.org).

## Folders

| Folder | What is in it |
|---|---|
| `backend/` | Python FastAPI server: API, login, tickets, chatbot |
| `backend/app/routes/` | The API addresses, one file per area |
| `backend/app/rag/` | The chatbot: knowledge search (Chroma) and answers (LangChain + OpenAI) |
| `frontend/` | Web pages (HTML + CSS + JavaScript) |
| `frontend/js/` | `utils.js` (shared helpers), `chat.js` (public chat), `login.js`, `change-password.js` |
| `frontend/js/dashboard/` | The staff dashboard, one file per job: `main.js` (start), `ui.js`, `nav.js`, `state.js`, `overview.js`, `tickets.js`, `chatbot.js`, `staff.js` |
| `knowledge/` | Starter knowledge files, imported into the database on the first start |
| `backend/data/` | Created when running: the SQLite database and the Chroma index (never share) |

## Requirements

- **Python 3.12** (3.12.10 is the last 3.12 with a Windows installer).
  Newer versions (3.13+) may not work with Chroma/LangChain yet.

## First-time setup (Windows PowerShell)

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env          # then fill in keys (optional)
python create_admin.py          # create the first admin account
```

## Run it

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload
```

- Website + chatbot: http://127.0.0.1:8000
- Staff sign in: http://127.0.0.1:8000/login.html
- API test page: http://127.0.0.1:8000/docs

The first start downloads a small search model (~80 MB) and imports the knowledge files into the database.

## Settings (backend/.env)

All optional. See `backend/.env.example`.

- `OPENAI_API_KEY` - AI-written answers. Without it, the chatbot shows the best-matching approved text.
- `RESEND_API_KEY`, `EMAIL_FROM` - emails to customers. Without them, emails are skipped (noted in ticket history).

## Updating the knowledge

Admins edit the chatbot's knowledge in the dashboard: **Chatbot** page.

- **Add topic** (top right): a title, where the text comes from, the **questions** visitors ask
  (one per line), and the approved **answer**.
- The questions matter most: a visitor's question is matched against them, and a close match
  gives that topic's whole answer. Add 3 to 6 ways of asking. The QUESTIONS column shows
  "None" for topics that still need them.
- **Edit** on a topic row: change the text, or **Turn off** a topic the chatbot should stop using
  (topics are never deleted, so they can be turned on again).
- **Add knowledge** on an unanswered question: opens a new topic with that question already filled in.

Every save updates the chatbot straight away. The topics live in the `knowledge_topics` table.

The `knowledge/` folder is for importing: its files are copied into the database on the
first start. To bring in more files later, add them to the folder and click **Import files**
(or run `python -m app.rag.knowledge` in `backend/`). A topic that was never edited on the
dashboard follows its file (file changes are copied in at the next start). Once a topic is
edited on the dashboard, its file is ignored, so dashboard edits are never overwritten.

## Changing the look

- Public page and chat: `frontend/css/public.css`
- Staff pages (sign in, dashboard): `frontend/css/desk.css` and `frontend/css/desk-extra.css`

Plain CSS: edit the file, save, and refresh the browser with Ctrl + F5. No build step.
