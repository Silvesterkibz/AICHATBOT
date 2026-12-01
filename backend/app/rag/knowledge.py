"""
rag/knowledge.py - loading the approved knowledge into Chroma, and searching it.

RAG = "Retrieval-Augmented Generation":
  1. Retrieval:  find the knowledge chunks that best match the question (this file)
  2. Generation: let the AI write an answer using ONLY those chunks (answer.py)

Each topic has:
  - QUESTIONS: the ways visitors ask about it, one per line ("Can students join?").
  - an ANSWER: the approved text.
Both go into the search index. A visitor's question is compared with the topic's
questions (question-to-question matches are very reliable) AND with the answer text.
When one of the questions matches, the chatbot uses that topic's whole answer.

How the search works:
  - Every chunk of text is turned into an "embedding": a list of numbers that
    represents its MEANING. Texts with similar meaning get similar numbers.
  - Chroma stores these numbers. For a question, we make its embedding too and ask
    Chroma for the chunks whose numbers are closest.
  - So "Can I join while studying?" finds the Student membership chunk even though
    the words are different.

Where the knowledge lives:
  - In the database table `knowledge_topics`. Admins add and edit topics on the
    dashboard (Chatbot page); every save rebuilds the search index.
  - The `knowledge/` folder of .md files is for IMPORTING topics: on the first start,
    or with the "Import files" button. While a topic has never been edited on the
    dashboard, it follows its file (changes to the file are copied in when the server
    starts). Once edited on the dashboard, the file is ignored for that topic.

Run this file to import new files and rebuild the index by hand:
    python -m app.rag.knowledge
"""

import math
import os
import re
from difflib import SequenceMatcher

# Turn off Chroma's anonymous usage reporting (must be set before importing chromadb).
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

from pathlib import Path

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app import config
from app.database import create_tables, get_connection, now

COLLECTION_NAME = "iim_knowledge"


class LocalEmbeddings(Embeddings):
    """Makes embeddings with Chroma's small built-in model (all-MiniLM-L6-v2).

    It runs on our own computer, so it is FREE (no OpenAI cost). The model
    (about 80 MB) is downloaded automatically the first time it is used.
    """

    def __init__(self):
        from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
        self._model = DefaultEmbeddingFunction()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[float(number) for number in vector] for vector in self._model(list(texts))]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


_store = None   # created once, then reused


def get_store() -> Chroma:
    """The Chroma collection, saved in the data folder (CHROMA_FOLDER)."""
    global _store
    if _store is None:
        config.CHROMA_FOLDER.mkdir(parents=True, exist_ok=True)
        _store = Chroma(
            collection_name=COLLECTION_NAME,
            embedding_function=LocalEmbeddings(),
            persist_directory=str(config.CHROMA_FOLDER),
            # "cosine" compares the DIRECTION of the number lists - the usual choice
            # for text, and it gives relevance scores between 0 and 1.
            collection_metadata={"hnsw:space": "cosine"},
        )
    return _store


def read_knowledge_file(path: Path) -> tuple[str, str, str, str]:
    """Read one knowledge file. Returns (title, source, questions, text).

    The file starts with 'title:', 'source:' and any number of 'question:' lines,
    then a line '---', then the answer text.
    """
    title, source, questions = path.stem, "", []
    lines = path.read_text(encoding="utf-8").splitlines()
    for number, line in enumerate(lines):
        if line.strip() == "---":
            text = "\n".join(lines[number + 1:]).strip()
            break
        key, _, value = line.partition(":")
        key = key.strip().lower()
        if key == "title":
            title = value.strip()
        elif key == "source":
            source = value.strip()
        elif key == "question":
            questions.append(value)
    else:
        text = "\n".join(lines).strip()   # no '---' line: the whole file is text
    return title, source, clean_questions("\n".join(questions)), text


def clean_questions(text: str) -> str:
    """Tidy the questions box: one per line, no blanks, no repeats, at most 30."""
    questions, seen = [], set()
    for line in (text or "").splitlines():
        question = re.sub(r"\s+", " ", line.strip().lstrip("-•*").strip())[:300]
        if question and question.lower() not in seen:
            seen.add(question.lower())
            questions.append(question)
    return "\n".join(questions[:30])


def tidy_text(text: str) -> str:
    """Make an answer read well in the chat bubble.

    A line that was only WRAPPED in the middle of a sentence is joined to the line
    before it. A line that is its own item ("Training - training@...", "- Student")
    stays on its own line. Blank lines (new paragraphs) are kept.
    """
    paragraphs = []
    for paragraph in re.split(r"\n\s*\n", text.strip()):
        joined = ""
        for line in (line.strip() for line in paragraph.splitlines()):
            if not line:
                continue
            if not joined:
                joined = line
            elif re.match(r"^([-•*]|\d+[.)])\s", line) or joined.endswith(":"):
                joined += "\n" + line          # a list item, or the start of a list
            elif line[0].islower() or joined[-1] in ".,;!?)":
                joined += " " + line            # the same sentence or paragraph continues
            else:
                joined += "\n" + line          # a line of its own (e.g. a contact)
        paragraphs.append(joined)
    return "\n\n".join(paragraphs)


def knowledge_files() -> list[Path]:
    """All .md files in the knowledge folder, except ones starting with '_'."""
    return sorted(p for p in config.KNOWLEDGE_FOLDER.glob("*.md") if not p.name.startswith("_"))


# ---------------------------------------------------------------------------
# Topics in the database
# ---------------------------------------------------------------------------

def make_slug(title: str, connection) -> str:
    """A short unique name from a title: 'Student membership' -> 'student-membership'."""
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60] or "topic"
    slug, number = base, 2
    while connection.execute("SELECT 1 FROM knowledge_topics WHERE slug = ?", (slug,)).fetchone():
        slug, number = f"{base}-{number}", number + 1
    return slug


def import_files() -> list[str]:
    """Add each knowledge FILE whose topic is not in the database yet. Returns the new slugs.

    Topics already in the database are never overwritten, so edits made on the
    dashboard are safe.
    """
    added = []
    with get_connection() as connection:
        for path in knowledge_files():
            slug = path.stem.lower()
            if connection.execute("SELECT 1 FROM knowledge_topics WHERE slug = ?", (slug,)).fetchone():
                continue
            title, source, questions, text = read_knowledge_file(path)
            if not text:
                continue
            connection.execute(
                "INSERT INTO knowledge_topics (slug, title, source, questions, body, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (slug, title, source, questions, text, now(), now()),
            )
            added.append(slug)
    return added


def update_from_files() -> int:
    """Topics imported from a file and NEVER edited on the dashboard follow their file:
    if the file changed, copy its title, source, questions and answer in again.
    Topics edited on the dashboard are never touched. Returns how many topics changed."""
    changed = 0
    files = {path.stem.lower(): path for path in knowledge_files()}
    with get_connection() as connection:
        rows = connection.execute(
            "SELECT id, slug, title, source, questions, body FROM knowledge_topics WHERE updated_by IS NULL"
        ).fetchall()
        for row in rows:
            if row["slug"] not in files:
                continue
            title, source, questions, text = read_knowledge_file(files[row["slug"]])
            if text and (title, source, questions, text) != (row["title"], row["source"] or "", row["questions"], row["body"]):
                connection.execute(
                    "UPDATE knowledge_topics SET title = ?, source = ?, questions = ?, body = ?, updated_at = ? WHERE id = ?",
                    (title, source, questions, text, now(), row["id"]))
                changed += 1
    return changed


def files_not_imported() -> list[str]:
    """Knowledge files whose topic is not in the database (shown as 'Import files')."""
    with get_connection() as connection:
        known = {row["slug"] for row in connection.execute("SELECT slug FROM knowledge_topics")}
    return [path.name for path in knowledge_files() if path.stem.lower() not in known]


def has_topics() -> bool:
    with get_connection() as connection:
        return connection.execute("SELECT COUNT(*) FROM knowledge_topics").fetchone()[0] > 0


# ---------------------------------------------------------------------------
# The search index (Chroma)
# ---------------------------------------------------------------------------

# Goes up by one at every rebuild. answer.py uses it to forget remembered answers
# when the knowledge changes.
index_version = 0


def rebuild_index() -> dict:
    """Delete the old index and load every ACTIVE topic from the database again."""
    global index_version
    index_version += 1
    # Split long answers into pieces of about 800 characters. The 100-character overlap
    # means a sentence cut at a boundary still appears whole in one of the pieces.
    splitter = RecursiveCharacterTextSplitter(chunk_size=800, chunk_overlap=100)

    with get_connection() as connection:
        topics = connection.execute(
            "SELECT id, slug, title, source, questions, body FROM knowledge_topics "
            "WHERE is_active = 1 ORDER BY id"
        ).fetchall()

    documents, ids, chunk_counts, question_count = [], [], {}, 0
    for topic in topics:
        common = {"title": topic["title"], "source": topic["source"] or "", "slug": topic["slug"]}

        # 1. Each question on its own (matched against what the visitor typed).
        for number, question in enumerate(q for q in topic["questions"].splitlines() if q.strip()):
            chunk_id = f"{topic['slug']}-q{number}"
            documents.append(Document(page_content=question,
                                      metadata={**common, "chunk_id": chunk_id, "kind": "question"}))
            ids.append(chunk_id)
            question_count += 1

        # 2. The answer text, in pieces.
        pieces = splitter.split_text(topic["body"])
        for number, piece in enumerate(pieces):
            chunk_id = f"{topic['slug']}-{number}"
            documents.append(Document(
                # Putting the title in the text helps the search find the right topic.
                page_content=f"{topic['title']}\n\n{piece}",
                metadata={**common, "chunk_id": chunk_id, "kind": "text"},
            ))
            ids.append(chunk_id)
        chunk_counts[topic["id"]] = len(pieces)

    store = get_store()
    store.reset_collection()          # remove everything from the old index
    if documents:
        store.add_documents(documents, ids=ids)

    # Remember how many chunks each topic became (0 for disabled topics).
    with get_connection() as connection:
        connection.execute("UPDATE knowledge_topics SET chunks = 0")
        for topic_id, count in chunk_counts.items():
            connection.execute("UPDATE knowledge_topics SET chunks = ? WHERE id = ?", (count, topic_id))
    return {"topics": len(topics), "chunks": sum(chunk_counts.values()), "questions": question_count}


def index_is_empty() -> bool:
    with get_connection() as connection:
        return connection.execute(
            "SELECT COUNT(*) FROM knowledge_topics WHERE is_active = 1 AND chunks > 0"
        ).fetchone()[0] == 0


# ---------------------------------------------------------------------------
# Keyword score (helps with near-ties and small typos)
# ---------------------------------------------------------------------------

# Common words that say nothing about the topic.
STOP_WORDS = set("""a an and are as at be can could do does for from have how i if in is it me my
of on or our please the there this to us we what when where which who why will with you your
about get know tell want would like any some there's what's whats""".split())


def words(text: str) -> list[str]:
    """'Can students join IIM?' -> ['student', 'join', 'iim'] (simple word stems)."""
    result = []
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if word in STOP_WORDS or len(word) < 2:
            continue
        for ending in ("ies", "es", "s"):                 # students -> student
            if len(word) > 4 and word.endswith(ending) and not word.endswith("ss"):
                word = word[: -len(ending)] + ("y" if ending == "ies" else "")
                break
        result.append(word)
    return result


def _same_word(word: str, vocabulary: set[str]) -> bool:
    """Exact match, or a small typo in a longer word ('membrship' ~ 'membership')."""
    if word in vocabulary:
        return True
    return len(word) >= 5 and any(
        abs(len(word) - len(known)) <= 2 and SequenceMatcher(None, word, known).ratio() >= 0.85
        for known in vocabulary)


def keyword_score(question_words: list[str], text: str, rarity: dict[str, float]) -> float:
    """0 to 1: how much of the question's (rare) words appear in the text.
    Rare words count more: 'student' says more than 'IIM', which is everywhere."""
    if not question_words:
        return 0.0
    vocabulary = set(words(text))
    total = sum(rarity.get(word, 1.0) for word in question_words)
    found = sum(rarity.get(word, 1.0) for word in question_words if _same_word(word, vocabulary))
    return found / total


def _word_rarity(topics) -> dict[str, float]:
    """How rare each word is across all topics (like BM25's 'IDF')."""
    count = {}
    for topic in topics:
        for word in set(words(f"{topic['title']} {topic['questions']} {topic['body']}")):
            count[word] = count.get(word, 0) + 1
    total = len(topics)
    return {word: math.log((total + 1) / (n + 0.5)) + 0.1 for word, n in count.items()}


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

def search(question: str, how_many: int = config.CHUNKS_PER_QUESTION, min_relevance: float | None = None) -> list[dict]:
    """Find the knowledge that best matches the question, best first.

    - A match on one of a topic's QUESTIONS gives the topic's whole answer
      (id "<slug>-q", and "matched" says which question matched).
    - A match on the answer TEXT gives that piece of text.
    - Each topic appears once at most when one of its questions matched.
    The score mixes the MEANING match (Chroma) with a KEYWORD match (see KEYWORD_WEIGHT).
    Only results with score >= min_relevance (normally MIN_RELEVANCE) are returned.
    The admin "Try a question" tool passes 0 to see every match and its score.
    """
    if min_relevance is None:
        min_relevance = config.MIN_RELEVANCE
    # Ask for extra results: questions and text pieces of the same topic compete for places.
    results = get_store().similarity_search_with_relevance_scores(question, k=how_many * 4)

    with get_connection() as connection:
        all_topics = {row["slug"]: row for row in connection.execute(
            "SELECT slug, title, questions, body FROM knowledge_topics WHERE is_active = 1")}
    rarity = _word_rarity(list(all_topics.values()))
    question_words = words(question)
    weight = config.KEYWORD_WEIGHT

    def mixed(meaning: float, keyword_text: str) -> float:
        return (1 - weight) * meaning + weight * keyword_score(question_words, keyword_text, rarity)

    topics, pieces = {}, {}      # best question match per topic / text pieces
    for document, score in results:
        meta = document.metadata
        slug = meta.get("slug", "")
        if slug not in all_topics:
            continue                                     # turned off since the last rebuild
        topic = all_topics[slug]
        if meta.get("kind") == "question":
            # Keywords are checked against the topic's title and questions.
            score = mixed(score, f"{topic['title']} {topic['questions']}")
            if slug not in topics or score > topics[slug]["score"]:
                topics[slug] = {"score": score, "matched": document.page_content,
                                "title": meta.get("title", ""), "source": meta.get("source", "")}
        else:
            # Keywords are checked against this piece of text (it starts with the title).
            pieces[meta.get("chunk_id", "")] = {
                "id": meta.get("chunk_id", ""), "title": meta.get("title", ""),
                "source": meta.get("source", ""), "text": document.page_content,
                "score": mixed(score, document.page_content), "matched": "", "slug": slug,
            }

    found = []
    for slug, hit in topics.items():
        # A text piece of the same topic may have scored higher: keep the better score.
        best_piece = max((p["score"] for p in pieces.values() if p["slug"] == slug), default=0)
        found.append({"id": f"{slug}-q", "title": hit["title"], "source": hit["source"],
                      "text": f"{hit['title']}\n\n{all_topics[slug]['body'][:4000]}",
                      "score": max(hit["score"], best_piece), "matched": hit["matched"]})
    # Text pieces of topics that are already included in full are not needed again.
    found += [{k: v for k, v in piece.items() if k != "slug"}
              for piece in pieces.values() if piece["slug"] not in topics]

    found = [item for item in found if item["score"] >= min_relevance]
    found.sort(key=lambda item: item["score"], reverse=True)
    for item in found:
        item["score"] = round(item["score"], 3)
    return found[:how_many]


# Run on its own:  python -m app.rag.knowledge
if __name__ == "__main__":
    create_tables()
    added = import_files()
    print(f"Imported {len(added)} new topic(s) from the knowledge folder: {', '.join(added) or 'none'}")
    print(f"Updated {update_from_files()} topic(s) from changed files.")
    print("Rebuilding the search index (the first time downloads a small model, ~80 MB)...")
    result = rebuild_index()
    print(f"Done: {result['topics']} topics, {result['questions']} questions, {result['chunks']} chunks. Try a search:")
    for hit in search("Can students join?"):
        print(f"  {hit['score']}  {hit['title']}")
