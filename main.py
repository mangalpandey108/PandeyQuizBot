import asyncio
import json
import logging
import os
import random
import sqlite3
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone

from pyrogram import Client, filters
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from pyrogram.errors import FloodWait

BASE = Path(__file__).parent
CONTENT_FILE = BASE / "content" / "content.json"
DB_FILE = BASE / "quizbot.db"

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
BOT_TOKEN = os.environ["BOT_TOKEN"]

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
log = logging.getLogger("PandeyQuizBot")

app = Client(
    "PandeyQuizBot",
    api_id=API_ID,
    api_hash=API_HASH,
    bot_token=BOT_TOKEN,
    workers=4
)

with CONTENT_FILE.open("r", encoding="utf-8") as f:
    CONTENT = json.load(f)

# One active group test per chat. State is in RAM; scores are persisted in SQLite.
active_group_tests = {}
user_practice = {}

def db():
    con = sqlite3.connect(DB_FILE)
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

def subjects_keyboard():
    rows = []
    for key, item in CONTENT.items():
        rows.append([InlineKeyboardButton(item["name"], callback_data=f"sub:{key}")])
    return InlineKeyboardMarkup(rows)

def chapters_keyboard(subject):
    item = CONTENT.get(subject)
    if not item:
        return None
    rows = [
        [InlineKeyboardButton(ch["name"], callback_data=f"ch:{subject}:{ch['id']}")]
        for ch in item["chapters"]
    ]
    rows.append([InlineKeyboardButton("⬅️ विषय", callback_data="home")])
    return InlineKeyboardMarkup(rows)

def find_chapter(subject, chapter_id):
    for ch in CONTENT.get(subject, {}).get("chapters", []):
        if ch["id"] == chapter_id:
            return ch
    return None

def record_answer(chat_id, user, subject, chapter, correct):
    now = datetime.now(timezone.utc).isoformat()
    with db() as con:
        con.execute(
            "INSERT OR REPLACE INTO participants(chat_id,user_id,username,first_seen) VALUES(?,?,?,?)",
            (chat_id, user.id, user.first_name, now)
        )
        con.execute(
            "INSERT INTO answers(chat_id,user_id,username,subject,chapter,correct,created_at) VALUES(?,?,?,?,?,?,?)",
            (chat_id, user.id, user.first_name, subject, chapter, int(correct), now)
        )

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
            SELECT user_id, COALESCE(username,'विद्यार्थी') AS username,
                   COUNT(*) AS attempted, SUM(correct) AS score
            FROM answers WHERE {where}
            GROUP BY user_id ORDER BY score DESC, attempted ASC LIMIT 10
        """, args).fetchall()
    return rows

@app.on_message(filters.command("start"))
async def start(_, message):
    text = (
        "📚 **Pandey Quiz Bot में आपका स्वागत है!**\n\n"
        "यहाँ GK/GS, हिंदी व्याकरण, English Grammar, गणित, Reasoning और Computer की "
        "अध्यायवार पढ़ाई व टेस्ट उपलब्ध होंगे।\n\n"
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
        "**Pandey Quiz Bot Commands**\n"
        "/start - शुरुआत\n/subjects - सभी विषय\n"
        "/chapters - अध्याय चुनें\n/theory - अध्याय की थ्योरी\n"
        "/quiz - अभ्यास क्विज\n/groupquiz - ग्रुप लाइव टेस्ट शुरू\n"
        "/quizstop - लाइव टेस्ट रोकें (एडमिन)\n"
        "/quizresult - ग्रुप टेस्ट/लीडरबोर्ड\n"
        "/leaderboard - रैंकिंग\n/mystats - मेरी प्रगति\n"
    )

@app.on_message(filters.command("subjects"))
async def subjects_cmd(_, message):
    await message.reply_text("📚 **अपना विषय चुनें:**", reply_markup=subjects_keyboard())

@app.on_message(filters.command("chapters"))
async def chapters_cmd(_, message):
    await message.reply_text("पहले विषय चुनें:", reply_markup=subjects_keyboard())

@app.on_callback_query(filters.regex(r"^home$"))
async def home_cb(_, query):
    await query.message.edit_text("📚 **अपना विषय चुनें:**", reply_markup=subjects_keyboard())

@app.on_callback_query(filters.regex(r"^sub:"))
async def subject_cb(_, query):
    subject = query.data.split(":", 1)[1]
    item = CONTENT.get(subject)
    if not item:
        return await query.answer("विषय नहीं मिला", show_alert=True)
    await query.message.edit_text(
        f"**{item['name']}**\nअपना अध्याय चुनें:",
        reply_markup=chapters_keyboard(subject)
    )

@app.on_callback_query(filters.regex(r"^ch:"))
async def chapter_cb(_, query):
    _, subject, chapter_id = query.data.split(":", 2)
    chapter = find_chapter(subject, chapter_id)
    if not chapter:
        return await query.answer("अध्याय नहीं मिला", show_alert=True)
    user_practice[query.from_user.id] = {
        "subject": subject, "chapter": chapter_id, "index": 0, "score": 0
    }
    theory = chapter.get("theory", "इस अध्याय की थ्योरी शीघ्र जोड़ी जाएगी।")
    await query.message.edit_text(
        f"📖 **{chapter['name']} — थ्योरी**\n\n{theory}",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📝 इस अध्याय का Quiz", callback_data=f"practice:{subject}:{chapter_id}")],
            [InlineKeyboardButton("⬅️ अध्याय", callback_data=f"sub:{subject}")]
        ])
    )

async def send_practice_question(chat_id, user_id, message=None):
    state = user_practice.get(user_id)
    if not state:
        return
    chapter = find_chapter(state["subject"], state["chapter"])
    questions = chapter.get("questions", []) if chapter else []
    idx = state["index"]
    if idx >= len(questions):
        text = f"✅ **अभ्यास पूरा हुआ!**\nकुल प्रश्न: {len(questions)}\nसही उत्तर: {state['score']}"
        if message:
            await message.edit_text(text)
        else:
            await app.send_message(chat_id, text)
        user_practice.pop(user_id, None)
        return
    q = questions[idx]
    buttons = [
        [InlineKeyboardButton(f"{chr(65+i)}. {opt}", callback_data=f"ans:{idx}:{i}")]
        for i, opt in enumerate(q["options"])
    ]
    markup = InlineKeyboardMarkup(buttons)
    text = f"**प्रश्न {idx+1}/{len(questions)}**\n\n{q['q']}"
    if message:
        await message.edit_text(text, reply_markup=markup)
    else:
        await app.send_message(chat_id, text, reply_markup=markup)

@app.on_callback_query(filters.regex(r"^practice:"))
async def practice_cb(_, query):
    _, subject, chapter_id = query.data.split(":", 2)
    chapter = find_chapter(subject, chapter_id)
    if not chapter or not chapter.get("questions"):
        return await query.answer("इस अध्याय में अभी प्रश्न उपलब्ध नहीं हैं।", show_alert=True)
    user_practice[query.from_user.id] = {
        "subject": subject, "chapter": chapter_id, "index": 0, "score": 0
    }
    await send_practice_question(query.message.chat.id, query.from_user.id, query.message)

@app.on_callback_query(filters.regex(r"^ans:"))
async def answer_cb(_, query):
    state = user_practice.get(query.from_user.id)
    if not state:
        return await query.answer("यह क्विज समाप्त हो चुका है।", show_alert=True)
    _, qidx, optidx = query.data.split(":")
    qidx, optidx = int(qidx), int(optidx)
    chapter = find_chapter(state["subject"], state["chapter"])
    questions = chapter["questions"]
    if qidx != state["index"]:
        return await query.answer("यह प्रश्न पहले ही पूरा हो चुका है।", show_alert=True)
    q = questions[qidx]
    correct = optidx == int(q["answer"])
    if correct:
        state["score"] += 1
    record_answer(query.message.chat.id, query.from_user, state["subject"], state["chapter"], correct)
    explanation = q.get("explanation", "")
    result = "✅ सही उत्तर!" if correct else f"❌ गलत उत्तर। सही उत्तर: {q['options'][int(q['answer'])]}"
    state["index"] += 1
    await query.answer("उत्तर दर्ज हो गया")
    await query.message.edit_text(f"{result}\n\n{explanation}\n\nअगला प्रश्न…")
    await send_practice_question(query.message.chat.id, query.from_user.id, query.message)

async def is_admin(client, chat_id, user_id):
    try:
        member = await client.get_chat_member(chat_id, user_id)
        return member.status in ("administrator", "owner")
    except Exception:
        return False

@app.on_message(filters.command("groupquiz") & filters.group)
async def groupquiz(_, message):
    # Syntax: /groupquiz subject_key chapter_id [question_count] [seconds]
    # Example: /groupquiz hindi_grammar sandhi 10 30
    parts = message.text.split()
    if len(parts) < 3:
        return await message.reply_text(
            "उपयोग: `/groupquiz subject_key chapter_id [प्रश्न] [सेकंड]`\n"
            "उदाहरण: `/groupquiz hindi_grammar sandhi 10 30`\n"
            "समय: 15, 30, 45 या 60 सेकंड।"
        )
    subject, chapter_id = parts[1], parts[2]
    count = int(parts[3]) if len(parts) > 3 else 10
    seconds = int(parts[4]) if len(parts) > 4 else 30
    if seconds not in (15, 30, 45, 60):
        return await message.reply_text("समय केवल 15, 30, 45 या 60 सेकंड हो सकता है।")
    if not await is_admin(_, message.chat.id, message.from_user.id):
        return await message.reply_text("यह कमांड केवल ग्रुप एडमिन चला सकते हैं।")
    chapter = find_chapter(subject, chapter_id)
    if not chapter or not chapter.get("questions"):
        return await message.reply_text("इस अध्याय के प्रश्न उपलब्ध नहीं हैं।")
    if message.chat.id in active_group_tests:
        return await message.reply_text("इस ग्रुप में पहले से एक लाइव टेस्ट चल रहा है।")
    questions = random.sample(chapter["questions"], min(max(count, 1), len(chapter["questions"])))
    state = {
        "subject": subject, "chapter": chapter_id, "questions": questions,
        "index": 0, "seconds": seconds, "answers": {}, "scores": {},
        "running": True, "message_id": None
    }
    active_group_tests[message.chat.id] = state
    await message.reply_text(
        f"🏁 **ग्रुप लाइव टेस्ट शुरू!**\nअध्याय: {chapter['name']}\n"
        f"प्रश्न: {len(questions)} | समय: {seconds} सेकंड प्रति प्रश्न\n"
        "हर सदस्य प्रत्येक प्रश्न का एक उत्तर चुन सकता है।"
    )
    await run_group_question(message.chat.id)

async def run_group_question(chat_id):
    state = active_group_tests.get(chat_id)
    if not state or not state["running"]:
        return
    idx = state["index"]
    if idx >= len(state["questions"]):
        await finish_group_test(chat_id)
        return
    q = state["questions"][idx]
    buttons = [
        [InlineKeyboardButton(f"{chr(65+i)}. {opt}", callback_data=f"gans:{idx}:{i}")]
        for i, opt in enumerate(q["options"])
    ]
    msg = await app.send_message(
        chat_id,
        f"⏱ **प्रश्न {idx+1}/{len(state['questions'])}** "
        f"({state['seconds']} सेकंड)\n\n{q['q']}",
        reply_markup=InlineKeyboardMarkup(buttons)
    )
    state["message_id"] = msg.id
    await asyncio.sleep(state["seconds"])
    if not state.get("running") or state["index"] != idx:
        return
    await app.send_message(chat_id, f"⏰ प्रश्न {idx+1} का समय समाप्त!")
    state["index"] += 1
    await run_group_question(chat_id)

@app.on_callback_query(filters.regex(r"^gans:"))
async def group_answer_cb(_, query):
    chat_id = query.message.chat.id
    state = active_group_tests.get(chat_id)
    if not state or not state["running"]:
        return await query.answer("लाइव टेस्ट समाप्त हो चुका है।", show_alert=True)
    _, qidx, optidx = query.data.split(":")
    qidx, optidx = int(qidx), int(optidx)
    if qidx != state["index"]:
        return await query.answer("इस प्रश्न का समय समाप्त हो गया।", show_alert=True)
    key = (qidx, query.from_user.id)
    if key in state["answers"]:
        return await query.answer("आपका उत्तर पहले ही दर्ज हो चुका है।", show_alert=True)
    q = state["questions"][qidx]
    correct = optidx == int(q["answer"])
    state["answers"][key] = optidx
    if correct:
        state["scores"][query.from_user.id] = state["scores"].get(query.from_user.id, 0) + 1
    record_answer(chat_id, query.from_user, state["subject"], state["chapter"], correct)
    await query.answer("✅ उत्तर दर्ज" if correct else "उत्तर दर्ज", show_alert=False)

async def finish_group_test(chat_id):
    state = active_group_tests.pop(chat_id, None)
    if not state:
        return
    state["running"] = False
    scores = state["scores"]
    if not scores:
        await app.send_message(chat_id, "🏁 टेस्ट समाप्त! किसी सदस्य का उत्तर दर्ज नहीं हुआ।")
        return
    names = {}
    # Resolve display names from participants table
    with db() as con:
        rows = con.execute(
            "SELECT user_id, username FROM participants WHERE chat_id=?", (chat_id,)
        ).fetchall()
        names = {r["user_id"]: r["username"] for r in rows}
    ranking = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    lines = ["🏆 **ग्रुप लाइव टेस्ट का परिणाम**", ""]
    for pos, (uid, score) in enumerate(ranking[:10], 1):
        lines.append(f"{pos}. {names.get(uid, 'विद्यार्थी')} — **{score}** अंक")
    lines.append(f"\nकुल प्रश्न: {len(state['questions'])}")
    await app.send_message(chat_id, "\n".join(lines))

@app.on_message(filters.command("quizstop") & filters.group)
async def quizstop(_, message):
    if not await is_admin(_, message.chat.id, message.from_user.id):
        return await message.reply_text("यह कमांड केवल ग्रुप एडमिन चला सकते हैं।")
    state = active_group_tests.get(message.chat.id)
    if not state:
        return await message.reply_text("कोई लाइव टेस्ट नहीं चल रहा।")
    state["running"] = False
    await finish_group_test(message.chat.id)

@app.on_message(filters.command(["leaderboard", "quizresult"]) & (filters.group | filters.private))
async def leaderboard_cmd(_, message):
    rows = leaderboard(message.chat.id, "all")
    if not rows:
        return await message.reply_text("अभी कोई स्कोर उपलब्ध नहीं है।")
    lines = ["🏆 **Leaderboard — Top 10**", ""]
    for i, row in enumerate(rows, 1):
        lines.append(f"{i}. {row['username']} — {row['score']} सही / {row['attempted']} प्रयास")
    await message.reply_text("\n".join(lines))

@app.on_message(filters.command("mystats"))
async def mystats(_, message):
    with db() as con:
        row = con.execute(
            "SELECT COUNT(*) AS attempted, COALESCE(SUM(correct),0) AS score "
            "FROM answers WHERE chat_id=? AND user_id=?",
            (message.chat.id, message.from_user.id)
        ).fetchone()
    await message.reply_text(
        f"📊 **आपकी प्रगति**\nकुल प्रयास: {row['attempted']}\nसही उत्तर: {row['score']}"
    )

@app.on_message(filters.command("theory"))
async def theory_cmd(_, message):
    await message.reply_text("थ्योरी देखने के लिए /subjects से विषय और अध्याय चुनें।")

@app.on_message(filters.command("quiz"))
async def quiz_cmd(_, message):
    await message.reply_text("अभ्यास क्विज शुरू करने के लिए /subjects से विषय और अध्याय चुनें।")

async def main():
    init_db()
    await app.start()
    me = await app.get_me()
    log.info("Pandey Quiz Bot started as @%s", me.username)
    await asyncio.Event().wait()

if __name__ == "__main__":
    app.run(main())
