import asyncio
import json
import logging
import os
import sqlite3
from pathlib import Path
from datetime import datetime, timedelta, timezone

from pyrogram import Client, filters
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton, BotCommand
from pyrogram.errors import FloodWait

# Logging को content loader से पहले initialize करना जरूरी है।
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
log = logging.getLogger("PandeyQuizBot")

# ---------------------------------------------------------
# TELEGRAM BOT CLIENT
# ---------------------------------------------------------
# Hosting panel के Environment Variables से Telegram credentials लें।
# Panel में BOT_TOKEN या TELEGRAM_BOT_TOKEN दोनों नाम स्वीकार हैं।
API_ID_VALUE = os.getenv("API_ID") or os.getenv("TELEGRAM_API_ID")
API_HASH_VALUE = os.getenv("API_HASH") or os.getenv("TELEGRAM_API_HASH")
BOT_TOKEN_VALUE = (
    os.getenv("BOT_TOKEN")
    or os.getenv("TELEGRAM_BOT_TOKEN")
    or os.getenv("TELEGRAM_TOKEN")
    or os.getenv("TOKEN")
)

if not API_ID_VALUE or not API_HASH_VALUE or not BOT_TOKEN_VALUE:
    raise RuntimeError(
        "Telegram credentials missing. Hosting panel में API_ID, API_HASH "
        "और BOT_TOKEN (या TELEGRAM_BOT_TOKEN) Environment Variables सेट करें।"
    )

try:
    API_ID_VALUE = int(API_ID_VALUE)
except (TypeError, ValueError):
    raise RuntimeError("API_ID Environment Variable में numeric Telegram API ID डालें।")

app = Client(
    "PandeyQuizBot",
    api_id=API_ID_VALUE,
    api_hash=API_HASH_VALUE,
    bot_token=BOT_TOKEN_VALUE,
)


# ---------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------
BASE = Path(__file__).resolve().parent
CONTENT_ROOT_CANDIDATES = [
    BASE / "content" / "content",
    BASE / "content",
]
DB_FILE = BASE / "quizbot.db"

# GitHub में जिस JSON फाइल को upload/commit किया जाएगा, वही उपलब्ध विषय में दिखेगी।
# खाली/गलत JSON वाली फाइल को छोड़कर बाकी सही फाइलें लोड होती रहेंगी।
CONTENT_LAYOUT = {
    "science": {
        "name": "🔬 विज्ञान (Science)",
        "sections": [
            ("physics", "⚙️ भौतिक विज्ञान (Physics)", "physics.json"),
            ("chemistry", "🧪 रसायन विज्ञान (Chemistry)", "chemistry.json"),
            ("biology", "🧬 जीव विज्ञान (Biology)", "biology.json"),
        ],
    },
    "social_science": {
        "name": "🌍 सामाजिक विज्ञान (Social Science)",
        "sections": [
            ("history", "📜 इतिहास (History)", "history.json"),
            ("geography", "🌏 भूगोल (Geography)", "geography.json"),
            ("polity", "🏛️ राजनीति विज्ञान (Polity)", "polity.json"),
            ("economics", "💹 अर्थशास्त्र (Economics)", "economics.json"),
        ],
    },
    "computer": {
        "name": "💻 कंप्यूटर (Computer)",
        "sections": [
            ("computer", "💻 कंप्यूटर", "computer.json"),
        ],
    },
}

def get_content_root():
    for folder in CONTENT_ROOT_CANDIDATES:
        if folder.is_dir():
            return folder
    return CONTENT_ROOT_CANDIDATES[0]

def load_content():
    """उपलब्ध JSON फाइलें पढ़ें; missing या invalid फाइल से पूरा Bot बंद नहीं होगा."""
    root = get_content_root()
    loaded = {}

    for subject_key, subject_info in CONTENT_LAYOUT.items():
        sections = []
        for section_id, section_name, filename in subject_info["sections"]:
            file_path = root / subject_key / filename
            if not file_path.is_file():
                log.info("Content अभी upload नहीं है, छोड़ रहे हैं: %s", file_path)
                continue

            try:
                with file_path.open("r", encoding="utf-8") as f:
                    data = json.load(f)

                chapters = data.get("chapters", []) if isinstance(data, dict) else []
                if not isinstance(chapters, list) or not chapters:
                    log.warning("इस JSON में chapters की सूची खाली/गलत है: %s", file_path)
                    continue

                valid_chapters = []
                for index, chapter in enumerate(chapters, 1):
                    if not isinstance(chapter, dict):
                        continue
                    if not chapter.get("id"):
                        chapter["id"] = str(index)
                    if not chapter.get("name"):
                        chapter["name"] = f"अध्याय {index}"
                    if not isinstance(chapter.get("theory", []), (list, str)):
                        chapter["theory"] = []
                    if not isinstance(chapter.get("questions", []), list):
                        chapter["questions"] = []
                    valid_chapters.append(chapter)

                if valid_chapters:
                    sections.append({
                        "id": section_id,
                        "name": section_name,
                        "chapters": valid_chapters,
                    })
                    log.info(
                        "Loaded %s: %d chapters from %s",
                        section_id, len(valid_chapters), file_path
                    )
            except Exception:
                log.exception("JSON लोड नहीं हो सकी; बाकी कंटेंट जारी रहेगा: %s", file_path)

        if sections:
            loaded[subject_key] = {
                "name": subject_info["name"],
                "sections": sections,
            }

    return loaded

CONTENT = load_content()

def refresh_content():
    """हर विषय सूची खोलते समय फाइलें फिर से पढ़ें, ताकि नई upload दिख सके."""
    global CONTENT
    CONTENT = load_content()
    return CONTENT


# एक ग्रुप में एक समय पर केवल एक लाइव टेस्ट।
# Live test state RAM में रहती है; Bot restart होने पर active quiz समाप्त हो जाएगा।
active_group_tests = {}
last_group_results = {}
user_practice = {}


# ---------------------------------------------------------
# DATABASE
# ---------------------------------------------------------
def db():
    con = sqlite3.connect(DB_FILE, timeout=20)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS answers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                username TEXT,
                subject TEXT NOT NULL,
                chapter TEXT NOT NULL,
                correct INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS participants (
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                username TEXT,
                first_seen TEXT NOT NULL,
                PRIMARY KEY(chat_id, user_id)
            )
        """)
        con.execute(
            "CREATE INDEX IF NOT EXISTS idx_answers_chat_user "
            "ON answers(chat_id, user_id)"
        )


def record_answer(chat_id, user, subject, chapter, correct):
    now = datetime.now(timezone.utc).isoformat()
    display_name = user.first_name or user.username or "विद्यार्थी"

    with db() as con:
        con.execute("""
            INSERT INTO participants(chat_id, user_id, username, first_seen)
            VALUES(?,?,?,?)
            ON CONFLICT(chat_id, user_id)
            DO UPDATE SET username=excluded.username
        """, (chat_id, user.id, display_name, now))

        con.execute("""
            INSERT INTO answers(
                chat_id, user_id, username, subject, chapter, correct, created_at
            ) VALUES(?,?,?,?,?,?,?)
        """, (
            chat_id, user.id, display_name,
            subject, chapter, int(correct), now
        ))


def leaderboard(chat_id, period="all"):
    now = datetime.now(timezone.utc)
    where = "chat_id=?"
    args = [chat_id]

    if period == "day":
        where += " AND created_at>=?"
        args.append((now - timedelta(days=1)).isoformat())
    elif period == "week":
        where += " AND created_at>=?"
        args.append((now - timedelta(days=7)).isoformat())

    with db() as con:
        rows = con.execute(f"""
            SELECT user_id,
                   COALESCE(username, 'विद्यार्थी') AS username,
                   COUNT(*) AS attempted,
                   COALESCE(SUM(correct), 0) AS score
            FROM answers
            WHERE {where}
            GROUP BY user_id
            ORDER BY score DESC, attempted ASC
            LIMIT 10
        """, args).fetchall()
    return rows


# ---------------------------------------------------------
# CONTENT HELPERS
# content.json का format: subject -> name, chapters[]
# हर chapter में id, name, theory, questions[] होने चाहिए।
# ---------------------------------------------------------
def iter_chapters(subject):
    """Nested Subject -> Sections -> Chapters; legacy flat format also supported."""
    item = CONTENT.get(subject, {})
    if item.get("sections"):
        for section in item.get("sections", []):
            for chapter in section.get("chapters", []):
                yield section, chapter
    else:
        for chapter in item.get("chapters", []):
            yield {"id": "general", "name": "सामान्य"}, chapter


def subjects_keyboard():
    rows = []
    for key, item in CONTENT.items():
        rows.append([InlineKeyboardButton(item.get("name", key), callback_data=f"sub:{key}")])
    return InlineKeyboardMarkup(rows)


def sections_keyboard(subject):
    item = CONTENT.get(subject)
    if not item:
        return None
    sections = item.get("sections", [])
    if not sections:
        return chapters_keyboard(subject)
    rows = [[InlineKeyboardButton(sec.get("name", sec["id"]), callback_data=f"sec:{subject}:{sec['id']}")] for sec in sections]
    rows.append([InlineKeyboardButton("⬅️ विषय", callback_data="home")])
    return InlineKeyboardMarkup(rows)


def chapters_keyboard(subject, section_id=None):
    item = CONTENT.get(subject)
    if not item:
        return None
    if item.get("sections"):
        section = next((x for x in item["sections"] if str(x.get("id")) == str(section_id)), None)
        if not section:
            return sections_keyboard(subject)
        chapters = section.get("chapters", [])
        rows = [[InlineKeyboardButton(ch.get("name", ch["id"]), callback_data=f"ch:{subject}:{ch['id']}")] for ch in chapters]
        rows.append([InlineKeyboardButton("⬅️ Sections", callback_data=f"sub:{subject}")])
    else:
        chapters = item.get("chapters", [])
        rows = [[InlineKeyboardButton(ch.get("name", ch["id"]), callback_data=f"ch:{subject}:{ch['id']}")] for ch in chapters]
        rows.append([InlineKeyboardButton("⬅️ विषय", callback_data="home")])
    return InlineKeyboardMarkup(rows)


def find_chapter(subject, chapter_id):
    for _, chapter in iter_chapters(subject):
        if str(chapter.get("id")) == str(chapter_id):
            return chapter
    return None


def chapter_theory_text(chapter):
    parts = []
    theory = chapter.get("theory", [])
    if isinstance(theory, str):
        return theory
    for block in theory:
        title = block.get("title", "महत्वपूर्ण बिंदु")
        body = block.get("content", "")
        parts.append(f"📌 **{title}**\n{body}")
    return "\n\n".join(parts) or "इस अध्याय की थ्योरी शीघ्र जोड़ी जाएगी।"


def split_text(text, limit=3500):
    chunks, current = [], ""
    for paragraph in text.split("\n\n"):
        candidate = paragraph if not current else current + "\n\n" + paragraph
        if len(candidate) > limit and current:
            chunks.append(current)
            current = paragraph
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks or ["थ्योरी उपलब्ध नहीं है।"]

def safe_user_name(user):
    return user.first_name or user.username or "विद्यार्थी"


# ---------------------------------------------------------
# ADMIN CHECK
# ---------------------------------------------------------
async def is_admin(client, chat_id, user_id):
    try:
        member = await client.get_chat_member(chat_id, user_id)
        return str(member.status).lower().split(".")[-1] in ("administrator", "owner", "creator")
    except Exception:
        return False


# ---------------------------------------------------------
# BASIC COMMANDS
# ---------------------------------------------------------
@app.on_message(filters.command("start"))
async def start(_, message):
    text = (
        "📚 **Pandey Quiz Bot में आपका स्वागत है!**\n\n"
        "विषय और अध्याय के अनुसार थ्योरी पढ़ें और अभ्यास Quiz दें।\n\n"
        "शुरू करने के लिए /subjects दबाएँ।"
    )
    await message.reply_text(
        text,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📚 विषय देखें", callback_data="home")],
            [InlineKeyboardButton("📊 मेरी प्रगति", callback_data="mystats")]
        ])
    )


@app.on_message(filters.command(["help", "commands"]))
async def help_cmd(_, message):
    await message.reply_text(
        "**Pandey Quiz Bot — Commands**\n\n"
        "/start — बॉट शुरू करें\n"
        "/subjects — सभी विषय देखें\n"
        "/chapters — अध्याय चुनें\n"
        "/theory — थ्योरी देखने का तरीका\n"
        "/quiz — अभ्यास Quiz शुरू करने का तरीका\n"
        "/groupquiz — पूरे Chapter का Live Quiz शुरू करें (Admin)\n"
        "/quizstop — Live Quiz रोकें (Admin)\n"
        "/quizresult — Live/अंतिम Quiz आँकड़े (Admin)\n"
        "/leaderboard — Top 10 रैंकिंग\n"
        "/mystats — अपनी प्रगति देखें\n\n"
        "**Group Quiz उदाहरण:**\n"
        "`/groupquiz science 1 20`\n"
        "उपलब्ध Chapter के सभी प्रश्न आएँगे; डिफॉल्ट Timer 15 सेकंड प्रति प्रश्न।\n"
        "Timer: 10, 15, 20, 30 या 60 सेकंड।"
    )


@app.on_message(filters.command("subjects"))
async def subjects_cmd(_, message):
    refresh_content()
    if not CONTENT:
        return await message.reply_text("अभी कोई विषय अपलोड नहीं है।")
    await message.reply_text(
        "📚 **अपना विषय चुनें:**",
        reply_markup=subjects_keyboard()
    )


@app.on_message(filters.command("chapters"))
async def chapters_cmd(_, message):
    refresh_content()
    await message.reply_text(
        "पहले विषय चुनें:",
        reply_markup=subjects_keyboard()
    )


@app.on_callback_query(filters.regex(r"^home$"))
async def home_cb(_, query):
    refresh_content()
    if not CONTENT:
        await query.message.edit_text("अभी कोई विषय अपलोड नहीं है।")
        return await query.answer()
    await query.message.edit_text(
        "📚 **अपना विषय चुनें:**",
        reply_markup=subjects_keyboard()
    )
    await query.answer()


@app.on_callback_query(filters.regex(r"^sub:"))
async def subject_cb(_, query):
    refresh_content()
    subject = query.data.split(":", 1)[1]
    item = CONTENT.get(subject)
    if not item:
        return await query.answer("विषय नहीं मिला।", show_alert=True)
    await query.message.edit_text(
        f"**{item.get('name', subject)}**\nअपना Section चुनें:",
        reply_markup=sections_keyboard(subject)
    )
    await query.answer()


@app.on_callback_query(filters.regex(r"^sec:"))
async def section_cb(_, query):
    _, subject, section_id = query.data.split(":", 2)
    await query.message.edit_text(
        "📚 **अपना Chapter चुनें:**",
        reply_markup=chapters_keyboard(subject, section_id)
    )
    await query.answer()


@app.on_callback_query(filters.regex(r"^ch:"))
async def chapter_cb(_, query):
    _, subject, chapter_id = query.data.split(":", 2)
    chapter = find_chapter(subject, chapter_id)
    if not chapter:
        return await query.answer("अध्याय नहीं मिला।", show_alert=True)
    user_practice[query.from_user.id] = {"subject": subject, "chapter": chapter_id, "index": 0, "score": 0}
    pages = split_text(chapter_theory_text(chapter))
    await query.message.edit_text(
        f"📖 **{chapter.get('name', chapter_id)} — Theory (1/{len(pages)})**\n\n{pages[0]}",
        reply_markup=theory_keyboard(subject, chapter_id, 0, len(pages))
    )
    await query.answer()


def theory_keyboard(subject, chapter_id, page, total):
    rows = []
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("⬅️ पिछला", callback_data=f"th:{subject}:{chapter_id}:{page-1}"))
    if page < total - 1:
        nav.append(InlineKeyboardButton("अगला ➡️", callback_data=f"th:{subject}:{chapter_id}:{page+1}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton("📝 पूरे Chapter का Quiz", callback_data=f"practice:{subject}:{chapter_id}")])
    rows.append([InlineKeyboardButton("⬅️ Chapters", callback_data=f"sub:{subject}")])
    return InlineKeyboardMarkup(rows)


@app.on_callback_query(filters.regex(r"^th:"))
async def theory_page_cb(_, query):
    _, subject, chapter_id, page_s = query.data.split(":", 3)
    chapter = find_chapter(subject, chapter_id)
    if not chapter:
        return await query.answer("अध्याय नहीं मिला।", show_alert=True)
    pages = split_text(chapter_theory_text(chapter))
    page = max(0, min(int(page_s), len(pages)-1))
    await query.message.edit_text(
        f"📖 **{chapter.get('name', chapter_id)} — Theory ({page+1}/{len(pages)})**\n\n{pages[page]}",
        reply_markup=theory_keyboard(subject, chapter_id, page, len(pages))
    )
    await query.answer()


# ---------------------------------------------------------
# INDIVIDUAL PRACTICE QUIZ
# ---------------------------------------------------------
async def send_practice_question(chat_id, user_id, message=None):
    state = user_practice.get(user_id)
    if not state:
        return

    chapter = find_chapter(state["subject"], state["chapter"])
    questions = chapter.get("questions", []) if chapter else []
    idx = state["index"]

    if idx >= len(questions):
        result_text = (
            "✅ **अभ्यास पूरा हुआ!**\n"
            f"कुल प्रश्न: {len(questions)}\n"
            f"सही उत्तर: {state['score']}"
        )
        if message:
            await message.edit_text(result_text)
        else:
            await app.send_message(chat_id, result_text)
        user_practice.pop(user_id, None)
        return

    q = questions[idx]
    buttons = [
        [InlineKeyboardButton(
            f"{chr(65+i)}. {option}",
            callback_data=f"ans:{idx}:{i}"
        )]
        for i, option in enumerate(q["options"])
    ]

    question_text = f"**प्रश्न {idx+1}/{len(questions)}**\n\n{q['q']}"
    markup = InlineKeyboardMarkup(buttons)

    if message:
        await message.edit_text(question_text, reply_markup=markup)
    else:
        await app.send_message(chat_id, question_text, reply_markup=markup)


@app.on_callback_query(filters.regex(r"^practice:"))
async def practice_cb(_, query):
    _, subject, chapter_id = query.data.split(":", 2)
    chapter = find_chapter(subject, chapter_id)

    if not chapter or not chapter.get("questions"):
        return await query.answer(
            "इस अध्याय में अभी प्रश्न उपलब्ध नहीं हैं।",
            show_alert=True
        )

    user_practice[query.from_user.id] = {
        "subject": subject,
        "chapter": chapter_id,
        "index": 0,
        "score": 0
    }

    await send_practice_question(
        query.message.chat.id,
        query.from_user.id,
        query.message
    )
    await query.answer()


@app.on_callback_query(filters.regex(r"^ans:"))
async def answer_cb(_, query):
    state = user_practice.get(query.from_user.id)

    if not state:
        return await query.answer(
            "यह अभ्यास Quiz समाप्त हो चुका है।",
            show_alert=True
        )

    try:
        _, qidx, optidx = query.data.split(":")
        qidx, optidx = int(qidx), int(optidx)
    except (ValueError, TypeError):
        return await query.answer("अमान्य उत्तर।", show_alert=True)

    chapter = find_chapter(state["subject"], state["chapter"])
    if not chapter:
        user_practice.pop(query.from_user.id, None)
        return await query.answer("अध्याय नहीं मिला।", show_alert=True)

    questions = chapter.get("questions", [])
    if qidx != state["index"] or qidx >= len(questions):
        return await query.answer(
            "यह प्रश्न पहले ही पूरा हो चुका है।",
            show_alert=True
        )

    q = questions[qidx]
    if optidx < 0 or optidx >= len(q.get("options", [])):
        return await query.answer("विकल्प सही नहीं है।", show_alert=True)

    correct = optidx == int(q["answer"])
    if correct:
        state["score"] += 1

    record_answer(
        query.message.chat.id,
        query.from_user,
        state["subject"],
        state["chapter"],
        correct
    )

    explanation = q.get("explanation", "")
    result = (
        "✅ सही उत्तर!"
        if correct
        else f"❌ गलत उत्तर। सही उत्तर: {q['options'][int(q['answer'])]}"
    )

    state["index"] += 1
    await query.answer("उत्तर दर्ज हो गया।")
    await query.message.edit_text(
        f"{result}\n\n{explanation}\n\nअगला प्रश्न…"
    )
    await send_practice_question(
        query.message.chat.id,
        query.from_user.id,
        query.message
    )


# ---------------------------------------------------------
# GROUP LIVE QUIZ
# Timer समाप्त होते ही अगला प्रश्न आएगा।
# हर सदस्य हर प्रश्न का केवल एक उत्तर दे सकता है।
# ---------------------------------------------------------
@app.on_message(filters.command("groupquiz") & filters.group)
async def groupquiz(_, message):
    if not message.from_user:
        return await message.reply_text("यह कमांड किसी सदस्य के अकाउंट से चलाएँ।")

    if not await is_admin(_, message.chat.id, message.from_user.id):
        return await message.reply_text(
            "यह कमांड केवल ग्रुप एडमिन चला सकते हैं।"
        )

    parts = (message.text or "").split()

    if len(parts) < 3:
        return await message.reply_text(
            "🏁 **Group Live Quiz शुरू करने का तरीका**\n\n"
            "`/groupquiz subject_key chapter_id [सेकंड]`\n\n"
            "उदाहरण:\n"
            "`/groupquiz science 1 20`\n"
            "`/groupquiz science 1 20`\n\n"
            "उस Chapter के सभी प्रश्न एक ही Quiz में आएँगे।\n"
            "Timer: 10, 15, 20, 30 या 60 सेकंड। (डिफ़ॉल्ट 15 सेकंड)"
        )

    subject, chapter_id = parts[1], parts[2]

    if len(parts) > 4:
        return await message.reply_text(
            "अब अलग प्रश्न-संख्या नहीं देनी है। पूरे Chapter के सभी प्रश्न आएँगे।\n"
            "उदाहरण: `/groupquiz science 1 20`"
        )

    try:
        seconds = int(parts[3]) if len(parts) > 3 else 15
    except ValueError:
        return await message.reply_text("Timer में केवल 10, 15, 20, 30 या 60 लिखें।")

    if seconds not in (10, 15, 20, 30, 60):
        return await message.reply_text(
            "Timer केवल 10, 15, 20, 30 या 60 सेकंड हो सकता है।"
        )

    chapter = find_chapter(subject, chapter_id)
    if not chapter or not chapter.get("questions"):
        return await message.reply_text(
            "इस अध्याय के प्रश्न उपलब्ध नहीं हैं। Subject key और chapter ID जाँचें।"
        )

    if message.chat.id in active_group_tests:
        return await message.reply_text(
            "इस ग्रुप में पहले से एक Live Quiz चल रहा है।"
        )

    # एक Chapter के सभी प्रश्न एक ही Quiz में, बिना difficulty या question-count विभाजन के।
    selected_questions = list(chapter["questions"])

    state = {
        "subject": subject,
        "chapter": chapter_id,
        "chapter_name": chapter.get("name", chapter_id),
        "questions": selected_questions,
        "index": 0,
        "seconds": seconds,
        "answers": set(),
        "scores": {},
        "attempted": {},
        "participants": {},
        "running": True,
        "task": None,
        "message_id": None,
        "question_stats": [{"correct": 0, "wrong": 0, "answers": 0} for _ in selected_questions]
    }

    active_group_tests[message.chat.id] = state

    await message.reply_text(
        "🏁 **ग्रुप लाइव Quiz शुरू होने वाला है!**\n\n"
        f"📚 अध्याय: {state['chapter_name']}\n"
        f"📝 कुल प्रश्न: {len(selected_questions)}\n"
        f"⏱ हर प्रश्न का समय: {seconds} सेकंड\n\n"
        "ग्रुप के सभी सदस्य भाग ले सकते हैं।\n"
        "हर प्रश्न का केवल एक उत्तर स्वीकार होगा।\n"
        "Timer समाप्त होते ही अगला प्रश्न आएगा।"
    )

    state["task"] = asyncio.create_task(run_group_question(message.chat.id))


async def run_group_question(chat_id):
    """एक प्रश्न भेजता है, Timer पूरा होने पर अगले प्रश्न पर जाता है."""
    while True:
        state = active_group_tests.get(chat_id)
        if not state or not state["running"]:
            return

        idx = state["index"]
        if idx >= len(state["questions"]):
            await finish_group_test(chat_id)
            return

        q = state["questions"][idx]
        buttons = [
            [InlineKeyboardButton(
                f"{chr(65+i)}. {option}",
                callback_data=f"gans:{idx}:{i}"
            )]
            for i, option in enumerate(q["options"])
        ]

        try:
            msg = await app.send_message(
                chat_id,
                f"⏱ **प्रश्न {idx+1}/{len(state['questions'])}**\n"
                f"समय: {state['seconds']} सेकंड\n\n"
                f"{q['q']}",
                reply_markup=InlineKeyboardMarkup(buttons)
            )
            state["message_id"] = msg.id
        except FloodWait as e:
            await asyncio.sleep(e.value)
            continue
        except Exception:
            log.exception("Group quiz question भेजने में समस्या")
            await finish_group_test(chat_id, reason="तकनीकी समस्या के कारण")
            return

        # Timer समाप्त होने तक इसी प्रश्न पर उत्तर लिए जाएँगे।
        await asyncio.sleep(state["seconds"])

        state = active_group_tests.get(chat_id)
        if not state or not state["running"]:
            return
        if state["index"] != idx:
            return

        # पुराने प्रश्न के बटन बंद कर दें।
        try:
            await app.edit_message_reply_markup(
                chat_id,
                msg.id,
                reply_markup=None
            )
        except Exception:
            pass

        await app.send_message(
            chat_id,
            f"⏰ प्रश्न {idx+1} का समय समाप्त!"
        )

        # Timer पूरा हुआ — उत्तर न देने वाले सदस्य का उत्तर खाली माना जाएगा।
        state["index"] += 1
        state["answers"] = set()

        # Loop अगला प्रश्न भेजेगा। अंतिम प्रश्न के बाद परिणाम आएगा।


@app.on_callback_query(filters.regex(r"^gans:"))
async def group_answer_cb(_, query):
    if not query.message:
        return await query.answer("यह उत्तर इस चैट में उपलब्ध नहीं है।", show_alert=True)

    chat_id = query.message.chat.id
    state = active_group_tests.get(chat_id)

    if not state or not state["running"]:
        return await query.answer(
            "लाइव Quiz समाप्त हो चुका है।",
            show_alert=True
        )

    try:
        _, qidx, optidx = query.data.split(":")
        qidx, optidx = int(qidx), int(optidx)
    except (ValueError, TypeError):
        return await query.answer("अमान्य विकल्प।", show_alert=True)

    if qidx != state["index"]:
        return await query.answer(
            "इस प्रश्न का Timer समाप्त हो गया।",
            show_alert=True
        )

    if optidx < 0 or optidx >= len(state["questions"][qidx]["options"]):
        return await query.answer("विकल्प सही नहीं है।", show_alert=True)

    user_id = query.from_user.id
    if user_id in state["answers"]:
        return await query.answer(
            "आपका उत्तर पहले ही दर्ज हो चुका है।",
            show_alert=True
        )

    q = state["questions"][qidx]
    correct = optidx == int(q["answer"])

    state["answers"].add(user_id)
    state["participants"][user_id] = safe_user_name(query.from_user)
    state["attempted"][user_id] = state["attempted"].get(user_id, 0) + 1
    state["scores"].setdefault(user_id, 0)

    state["question_stats"][qidx]["answers"] += 1
    if correct:
        state["scores"][user_id] += 1
        state["question_stats"][qidx]["correct"] += 1
    else:
        state["question_stats"][qidx]["wrong"] += 1

    record_answer(
        chat_id,
        query.from_user,
        state["subject"],
        state["chapter"],
        correct
    )

    await query.answer(
        "✅ सही उत्तर दर्ज!" if correct else "उत्तर दर्ज हो गया।",
        show_alert=False
    )


async def finish_group_test(chat_id, reason=""):
    state = active_group_tests.get(chat_id)
    if not state:
        return

    state["running"] = False
    active_group_tests.pop(chat_id, None)

    last_group_results[chat_id] = state
    participants = state["participants"]
    scores = state["scores"]
    attempted = state["attempted"]

    if not participants:
        await app.send_message(
            chat_id,
            f"🏁 **ग्रुप Quiz समाप्त!** {reason}\n\n"
            "किसी सदस्य ने उत्तर नहीं दिया।"
        )
        return

    ranking = sorted(
        participants.keys(),
        key=lambda uid: (
            scores.get(uid, 0),
            -attempted.get(uid, 0),
            participants.get(uid, "")
        ),
        reverse=True
    )

    total_questions = len(state["questions"])
    total_answers = sum(attempted.values())
    total_correct = sum(scores.values())
    total_wrong = total_answers - total_correct

    lines = [
        "🏆 **ग्रुप लाइव Quiz का अंतिम परिणाम**",
        "",
        f"📚 अध्याय: {state['chapter_name']}",
        f"📝 कुल प्रश्न: {total_questions}",
        f"👥 भाग लेने वाले सदस्य: {len(participants)}",
        f"📨 कुल उत्तर: {total_answers}",
        f"✅ सही उत्तर: {total_correct}",
        f"❌ गलत उत्तर: {total_wrong}",
        "",
        "🥇 **रैंकिंग — Top 10**"
    ]

    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    for position, uid in enumerate(ranking[:10], 1):
        name = participants.get(uid, "विद्यार्थी")
        score = scores.get(uid, 0)
        tried = attempted.get(uid, 0)
        medal = medals.get(position, f"{position}.")
        lines.append(
            f"{medal} {name} — **{score}/{total_questions}** "
            f"(उत्तर दिए: {tried})"
        )

    lines.extend(["", "📊 **प्रश्नवार सही/गलत आँकड़े**"])
    for i, stat in enumerate(state.get("question_stats", []), 1):
        lines.append(f"प्रश्न {i}: ✅ {stat['correct']} | ❌ {stat['wrong']} | उत्तर {stat['answers']}")

    if reason:
        lines.extend(["", reason])

    await app.send_message(chat_id, "\n".join(lines))


@app.on_message(filters.command("quizstop") & filters.group)
async def quizstop(_, message):
    if not message.from_user:
        return

    if not await is_admin(_, message.chat.id, message.from_user.id):
        return await message.reply_text(
            "यह कमांड केवल ग्रुप एडमिन चला सकते हैं।"
        )

    state = active_group_tests.get(message.chat.id)
    if not state:
        return await message.reply_text("कोई Live Quiz नहीं चल रहा।")

    state["running"] = False

    task = state.get("task")
    if task and task is not asyncio.current_task():
        task.cancel()

    await finish_group_test(message.chat.id, reason="एडमिन ने Quiz रोक दिया।")


# ---------------------------------------------------------
# RESULTS, LEADERBOARD AND USER STATS
# ---------------------------------------------------------
@app.on_message(
    filters.command("leaderboard") &
    (filters.group | filters.private)
)
async def leaderboard_cmd(_, message):
    rows = leaderboard(message.chat.id, "all")

    if not rows:
        return await message.reply_text("अभी कोई स्कोर उपलब्ध नहीं है।")

    lines = ["🏆 **Leaderboard — Top 10**", ""]
    for i, row in enumerate(rows, 1):
        lines.append(
            f"{i}. {row['username']} — "
            f"{row['score']} सही / {row['attempted']} प्रयास"
        )

    await message.reply_text("\n".join(lines))


@app.on_message(filters.command("quizresult") & filters.group)
async def quizresult_cmd(_, message):
    if not message.from_user or not await is_admin(_, message.chat.id, message.from_user.id):
        return await message.reply_text("यह कमांड केवल ग्रुप एडमिन चला सकते हैं।")
    state = active_group_tests.get(message.chat.id) or last_group_results.get(message.chat.id)
    if not state:
        return await message.reply_text("इस ग्रुप में अभी तक कोई Quiz Result उपलब्ध नहीं है।")
    lines = ["📊 **Group Quiz Result / Live Status**", f"अध्याय: {state.get('chapter_name', state.get('chapter'))}"]
    lines.append(f"प्रश्न: {state.get('index', 0)}/{len(state.get('questions', []))}")
    lines.append(f"भाग लेने वाले: {len(state.get('participants', {}))}")
    lines.append("")
    for i, stat in enumerate(state.get("question_stats", []), 1):
        lines.append(f"प्रश्न {i}: ✅ {stat['correct']} | ❌ {stat['wrong']} | उत्तर {stat['answers']}")
    if state.get("participants"):
        lines.extend(["", "🏆 **Top 10**"])
        ranking = sorted(state["participants"], key=lambda uid: state["scores"].get(uid, 0), reverse=True)
        for pos, uid in enumerate(ranking[:10], 1):
            lines.append(f"{pos}. {state['participants'][uid]} — {state['scores'].get(uid, 0)} सही")
    await message.reply_text("\n".join(lines))


@app.on_message(filters.command("mystats"))
async def mystats(_, message):
    if not message.from_user:
        return

    with db() as con:
        row = con.execute("""
            SELECT COUNT(*) AS attempted,
                   COALESCE(SUM(correct), 0) AS score
            FROM answers
            WHERE chat_id=? AND user_id=?
        """, (message.chat.id, message.from_user.id)).fetchone()

    wrong = row["attempted"] - row["score"]
    await message.reply_text(
        "📊 **आपकी प्रगति**\n"
        f"कुल प्रयास: {row['attempted']}\n"
        f"सही उत्तर: {row['score']}\n"
        f"गलत उत्तर: {wrong}"
    )


@app.on_message(filters.command("theory"))
async def theory_cmd(_, message):
    await message.reply_text(
        "थ्योरी देखने के लिए /subjects से विषय और अध्याय चुनें।"
    )


@app.on_message(filters.command("quiz"))
async def quiz_cmd(_, message):
    await message.reply_text(
        "अभ्यास Quiz शुरू करने के लिए /subjects से विषय और अध्याय चुनें।"
    )


# ---------------------------------------------------------
# STARTUP
# ---------------------------------------------------------
async def main():
    init_db()
    await app.start()

    # Telegram ke slash-command menu (/) mein commands register karein.
    command_list = [
        BotCommand("start", "बॉट शुरू करें"),
        BotCommand("help", "सभी कमांड और उनका उपयोग देखें"),
        BotCommand("commands", "सभी कमांड की सूची देखें"),
        BotCommand("subjects", "सभी विषय देखें"),
        BotCommand("chapters", "विषय और अध्याय चुनें"),
        BotCommand("theory", "अध्याय की थ्योरी पढ़ें"),
        BotCommand("quiz", "अभ्यास क्विज शुरू करें"),
        BotCommand("groupquiz", "ग्रुप में लाइव क्विज शुरू करें (Admin)"),
        BotCommand("quizstop", "लाइव क्विज रोकें (Admin)"),
        BotCommand("quizresult", "लाइव क्विज का रिजल्ट देखें (Admin)"),
        BotCommand("leaderboard", "टॉप 10 रैंकिंग देखें"),
        BotCommand("mystats", "अपना स्कोर और प्रगति देखें"),
    ]
    await app.set_bot_commands(command_list)

    me = await app.get_me()
    log.info("Pandey Quiz Bot started as @%s", me.username)
    log.info("Dynamic content root: %s", get_content_root())
    log.info("Available subjects: %s", ", ".join(CONTENT.keys()) or "none")
    log.info("Registered %d Telegram slash commands", len(command_list))
    log.info("Group live quiz enabled: timer auto-advances questions")
    await asyncio.Event().wait()


if __name__ == "__main__":
    app.run(main())
