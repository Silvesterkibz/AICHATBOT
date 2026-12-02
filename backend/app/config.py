"""
config.py - settings in one place.

Settings come from "environment variables" when they are set (on a hosting
server), otherwise we use sensible defaults for your own computer.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# IIMchatbot/backend/ (this file is backend/app/config.py, so go up 2 levels)
BACKEND_FOLDER = Path(__file__).resolve().parents[1]
PROJECT_FOLDER = BACKEND_FOLDER.parent

# Read secret settings (API keys) from backend/.env if that file exists.
# .env is listed in .gitignore, so secrets are never shared by accident.
load_dotenv(BACKEND_FOLDER / ".env")

# Where the app keeps its data files (the SQLite database and the Chroma search index).
# On a hosting server we set DATA_DIR to the permanent storage volume.
DATA_DIR = Path(os.getenv("DATA_DIR", BACKEND_FOLDER / "data"))

# The SQLite database file.
DATABASE_PATH = DATA_DIR / "iim_chatbot.db"

# --- Login settings ---------------------------------------------------------

# Name of the browser cookie that keeps someone signed in.
SESSION_COOKIE_NAME = "iim_session"

# Sign out after this many minutes without activity ...
IDLE_TIMEOUT_MINUTES = 15
# ... and always after this many hours, even if active.
MAX_SESSION_HOURS = 8

# After this many wrong passwords for one email within the window, pause logins.
MAX_FAILED_LOGINS = 5
FAILED_LOGIN_WINDOW_MINUTES = 15

# Shortest password we accept.
MIN_PASSWORD_LENGTH = 12

# "Secure" cookies are only sent over HTTPS. On your own computer (http://127.0.0.1)
# leave this off. On the hosting server set the environment variable COOKIE_SECURE=1.
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "0") == "1"

# Sign-in attempts allowed from one address (IP) in FAILED_LOGIN_WINDOW_MINUTES.
# Stops one attacker trying many accounts (the per-email lockout alone cannot).
LOGIN_ATTEMPTS_PER_IP = int(os.getenv("LOGIN_ATTEMPTS_PER_IP", "20"))

# The API test pages (/docs, /openapi.json) list every API address. They are OFF unless
# API_DOCS=1 (turn on only on your own computer, never on the hosted site).
API_DOCS = os.getenv("API_DOCS", "0") == "1"

# --- Public form limits -----------------------------------------------------

# How many requests (tickets) one visitor can send ...
TICKETS_PER_IP_PER_HOUR = 3
# ... how many can be sent to one email address per day ...
TICKETS_PER_EMAIL_PER_DAY = 3
# ... and how many the whole website accepts per day (protects against floods).
TICKETS_PER_DAY_TOTAL = 200

# When the app runs behind Cloudflare (tunnel or proxy), the visitor's real IP address
# is in the "CF-Connecting-IP" header. Only trust that header when we are really
# behind Cloudflare (set TRUST_CLOUDFLARE=1 on the server); otherwise anyone could fake it.
TRUST_CLOUDFLARE = os.getenv("TRUST_CLOUDFLARE", "0") == "1"

# --- Chatbot (RAG) ------------------------------------------------------------

# The approved knowledge files (one topic per .md file).
KNOWLEDGE_FOLDER = PROJECT_FOLDER / "knowledge"
# Where Chroma keeps its search index (inside the data folder).
CHROMA_FOLDER = DATA_DIR / "chroma"

# How many knowledge chunks to give the AI for each question.
CHUNKS_PER_QUESTION = 4
# How closely a chunk must match the question (0 = not at all, 1 = identical).
# Chunks below this are ignored. Raise it if the bot answers off-topic questions;
# lower it if it hands off questions it should answer.
MIN_RELEVANCE = float(os.getenv("MIN_RELEVANCE", "0.30"))
# How much the KEYWORD match counts next to the MEANING match (0 = meaning only).
# Keywords break near-ties: "Can students join IIM?" is close in meaning to both
# "Can students join?" and "How do I join IIM?", but only one of them says "students".
KEYWORD_WEIGHT = float(os.getenv("KEYWORD_WEIGHT", "0.25"))

# OpenAI. Without a key the chatbot still works: it shows the best-matching
# approved text directly instead of writing an AI answer.
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-5.4-mini")
# Most AI answers per day (protects the OpenAI budget). After that: direct text answers.
AI_ANSWERS_PER_DAY = int(os.getenv("AI_ANSWERS_PER_DAY", "300"))

# Topics (by short name) whose answer also opens the "Leave a request" form.
CONTACT_TOPICS = {"contact"}

# Chat limits for visitors.
# Questions one visitor address can ask per hour. Real visitors ask 3-10, so they never
# notice. (Offices and campuses share one address, so this is kept generous.)
# There is NO limit for the whole website: one attacker must not be able to block
# everybody. Floods are stopped per address here and by Cloudflare in front.
CHATS_PER_IP_PER_HOUR = int(os.getenv("CHATS_PER_IP_PER_HOUR", "60"))

# Answers to the same question are remembered for this many minutes, so popular
# questions (and floods of the same question) cost almost nothing. The memory is
# cleared whenever the knowledge changes.
ANSWER_CACHE_MINUTES = int(os.getenv("ANSWER_CACHE_MINUTES", "60"))

# Shown when someone reaches a limit, so they can still get help.
PUBLIC_CONTACT_EMAIL = os.getenv("PUBLIC_CONTACT_EMAIL", "info@iim-africa.org")

# --- Emails (Resend) ----------------------------------------------------------

# Without these, tickets still work - emails are just skipped (and noted in the history).
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "")
EMAIL_FROM = os.getenv("EMAIL_FROM", "")            # e.g. "IIM Support <support@smksupport.com.co>"
EMAIL_REPLY_TO = os.getenv("EMAIL_REPLY_TO", "")    # where customer replies should go
