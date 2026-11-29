"""
main.py - the starting point of the backend.

When we run the server, it loads this file and uses the `app` object below.
  1. When the server starts: create the database tables, copy the knowledge files
     into the database (first start only), and build the search index if needed.
  2. Add basic security headers to every response.
  3. Connect the API addresses from the routes/ folder.
  4. Serve the web pages in the frontend/ folder, so one server gives us
     both the website and the API.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from app import config
from app.config import PROJECT_FOLDER
from app.database import create_tables, get_connection
from app.rag.knowledge import has_topics, import_files, index_is_empty, rebuild_index, update_from_files
from app.routes import admin, auth, public, staff, tickets


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Code before `yield` runs once when the server starts."""
    create_tables()
    if not config.COOKIE_SECURE:
        print("Note: COOKIE_SECURE is off. Fine on your own computer; set COOKIE_SECURE=1 when hosted on https.")
    try:
        # First start: copy the knowledge files into the database.
        if not has_topics():
            added = import_files()
            print(f"Imported {len(added)} knowledge topic(s) from the knowledge folder.")
        # Topics never edited on the dashboard follow their knowledge file.
        files_changed = update_from_files()
        if index_is_empty() or files_changed:
            print("Building the chatbot's search index (first time downloads a ~80 MB model)...")
            rebuild_index()
            print("Knowledge loaded.")
    except Exception as error:
        # The rest of the app still works; an admin can retry from the dashboard.
        print(f"Could not load knowledge yet: {type(error).__name__}: {error}")
    yield


app = FastAPI(
    title="IIM Chatbot",
    lifespan=lifespan,
    # The /docs test page is only switched on with API_DOCS=1 (see config.py).
    docs_url="/docs" if config.API_DOCS else None,
    redoc_url=None,
    openapi_url="/openapi.json" if config.API_DOCS else None,
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Basic browser protections on every response."""
    response = await call_next(request)
    response.headers["X-Frame-Options"] = "DENY"               # no showing our pages inside other sites
    response.headers["X-Content-Type-Options"] = "nosniff"     # browsers must trust our file types
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if config.COOKIE_SECURE:
        # HTTPS site: tell browsers to always use https:// for the next year (HSTS).
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"         # never keep API data in a cache
    else:
        # Pages, CSS and JavaScript: the browser must check for a newer version each time,
        # so an update to the website is seen straight away (no stale old dashboard.js).
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/api/health")
def health_check():
    """A tiny test address: checks the server AND that the database answers."""
    with get_connection() as connection:
        connection.execute("SELECT 1")
    return {"status": "ok", "database": "ok"}


# Connect the API addresses from the routes/ folder.
app.include_router(auth.router)     # /api/auth/...    login, logout, me, change password
app.include_router(staff.router)    # /api/staff/...   admins manage staff accounts
app.include_router(public.router)   # /api/public/...  visitors (no login): chatbot + send a request
app.include_router(tickets.router)  # /api/tickets/... staff work on tickets
app.include_router(admin.router)    # /api/admin/...   overview, unanswered questions, knowledge

# Serve the website. This line must come LAST, because "/" matches every address.
# html=True means visiting "/" shows frontend/index.html.
app.mount("/", StaticFiles(directory=PROJECT_FOLDER / "frontend", html=True), name="frontend")
