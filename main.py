import os
if os.path.exists(".env"):
    with open(".env") as f:
        for line in f:
            if line.strip().startswith("BOT_TOKEN="):
                os.environ["BOT_TOKEN"] = line.strip().split("=", 1)[1].strip().strip('"').strip("'")
import json
import sqlite3
import asyncio
import logging
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, Poll
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    PollAnswerHandler,
    ContextTypes,
)

BOT_TOKEN = os.getenv("BOT_TOKEN")
DB_FILE = "quiz_bot.db"
POLL_TIME = 15

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

SUBJECTS = {
    "physics": {
        "name": "⚛️ Physics (भौतिकी)",
        "path": "content/science/physics.json",
        "chapters": [
            ("Part 1: Units, Motion & Laws of Motion", 1, 50),
            ("Part 2: Gravitation, Work, Energy & Matter", 51, 100),
            ("Part 3: Heat, Thermodynamics & Sound Waves", 101, 150),
            ("Part 4: Light, Optics & Human Eye", 151, 200),
            ("Part 5: Electricity, Magnetism & Modern Physics", 201, 250),
        ],
    },
    "chemistry": {
        "name": "🧪 Chemistry (रसायन विज्ञान)",
        "path": "content/science/chemistry.json",
        "chapters": [
            ("Part 1: Matter & Atomic Structure", 1, 50),
            ("Part 2: Periodic Table, Bonding & Radioactivity", 51, 100),
            ("Part 3: Reactions, Acids, Bases & Salts", 101, 150),
            ("Part 4: Metals, Non-Metals & Metallurgy", 151, 200),
            ("Part 5: Carbon Compounds & Everyday Chemistry", 201, 250),
        ],
    },
    "biology": {
        "name": "🧬 Biology (जीव विज्ञान)",
        "path": "content/science/biology.json",
        "chapters": [
            ("Part 1: Cell Biology, Genetics & Classification", 1, 50),
            ("Part 2: Plant Kingdom & Plant Physiology", 51, 100),
            ("Part 3: Digestive, Respiratory & Circulatory", 101, 150),
            ("Part 4: Excretory, Nervous, Endocrine & Skeleton", 151, 200),
            ("Part 5: Human Diseases, Nutrition & Ecology", 201, 250),
        ],
    },
    "history": {
        "name": "🏛️ Indian History (इतिहास)",
        "path": "content/social_science/history.json",
        "chapters": [
            ("Part 1: Indus Valley, Vedic, Buddhism & Jainism", 1, 50),
            ("Part 2: Mahajanapadas, Mauryan & Gupta Empire", 51, 100),
            ("Part 3: Delhi Sultanate, Mughal & Maratha Empire", 101, 150),
            ("Part 4: Revolt of 1857, Reforms & Early INC", 151, 200),
            ("Part 5: Gandhian Era, Revolutionaries & Freedom", 201, 250),
        ],
    },
    "geography": {
        "name": "🌍 Geography (भूगोल)",
        "path": "content/social_science/geography.json",
        "chapters": [
            ("Part 1: Solar System, Universe & Earth's Interior", 1, 50),
            ("Part 2: Atmosphere, Winds, Currents & World Geo", 51, 100),
            ("Part 3: Indian Physiography, Himalayas & Rivers", 101, 150),
            ("Part 4: Indian Climate, Monsoon, Soils & Parks", 151, 200),
            ("Part 5: Minerals, Industries, Transport & Census", 201, 250),
        ],
    },
    "polity": {
        "name": "⚖️ Indian Polity (राजव्यवस्था)",
        "path": "content/social_science/polity.json",
        "chapters": [
            ("Part 1: Constitutional History, Preamble & Citizenship", 1, 50),
            ("Part 2: Fundamental Rights, Writs, DPSP & Duties", 51, 100),
            ("Part 3: Union Executive & Parliament (LS & RS)", 101, 150),
            ("Part 4: Judiciary, State Govt & Emergency", 151, 200),
            ("Part 5: Panchayati Raj, Commissions & Amendments", 201, 250),
        ],
    },
    "economics": {
        "name": "📈 Economics (अर्थशास्त्र)",
        "path": "content/social_science/economics.json",
        "chapters": [
            ("Part 1: Basic Concepts, GDP, Plans & Poverty", 1, 50),
            ("Part 2: Money, Banking, RBI & Inflation", 51, 100),
            ("Part 3: Union Budget, Fiscal Policy & GST", 101, 150),
            ("Part 4: Stock Market, SEBI, Trade & IMF/WTO", 151, 200),
            ("Part 5: Agriculture, MSP, Schemes & Terminology", 201, 250),
        ],
    },
    "computer": {
        "name": "💻 Computer (कंप्यूटर)",
        "path": "content/computer/computer.json",
        "chapters": [
            ("Part 1: Fundamentals, History & Generations", 1, 50),
            ("Part 2: Architecture, CPU, Memory & I/O Devices", 51, 100),
            ("Part 3: Operating Systems, Software & MS Office", 101, 150),
            ("Part 4: Computer Networks, Internet & Security", 151, 200),
            ("Part 5: DBMS, Languages, AI & Full Forms", 201, 250),
        ],
    },
    "hindi": {
        "name": "अ Hindi (हिंदी व्याकरण)",
        "path": "content/hindi.json",
        "chapters": [
            ("Part 1: हिंदी भाषा का विकास, वर्णमाला एवं संधि", 1, 50),
            ("Part 2: समास एवं शब्द भेद (तत्सम-तद्भव)", 51, 100),
            ("Part 3: संज्ञा, सर्वनाम, विशेषण, क्रिया, काल एवं वाच्य", 101, 150),
            ("Part 4: उपसर्ग, प्रत्यय, वर्तनी, पर्यायवाची एवं विलोम", 151, 200),
            ("Part 5: मुहावरे, रस, छंद, अलंकार एवं साहित्य", 201, 250),
        ],
    },
    "english": {
        "name": "🔤 English Grammar",
        "path": "content/english.json",
        "chapters": [
            ("Part 1: Parts of Speech (Noun, Pronoun, Adj, Adv)", 1, 50),
            ("Part 2: Verbs, Tenses & Subject-Verb Agreement", 51, 100),
            ("Part 3: Articles, Prepositions, Voice & Narration", 101, 150),
            ("Part 4: Synonyms, Antonyms & One-Word Sub.", 151, 200),
            ("Part 5: Idioms, Spelling & Error Spotting", 201, 250),
        ],
    },
}

ACTIVE_QUIZZES = {}
POLL_MAP = {}
def init_db():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            full_name TEXT,
            username TEXT,
            total_points INTEGER DEFAULT 0,
            correct_answers INTEGER DEFAULT 0,
            total_attempted INTEGER DEFAULT 0,
            quizzes_played INTEGER DEFAULT 0
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS chapter_scores (
            user_id INTEGER,
            subject_key TEXT,
            chapter_idx INTEGER,
            best_score INTEGER DEFAULT 0,
            total_questions INTEGER DEFAULT 50,
            last_played TEXT,
            PRIMARY KEY (user_id, subject_key, chapter_idx)
        )
        """
    )
    conn.commit()
    conn.close()


def register_user(user):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO users (user_id, full_name, username)
        VALUES (?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            full_name = excluded.full_name,
            username = excluded.username
        """,
        (user.id, user.full_name, user.username or ""),
    )
    conn.commit()
    conn.close()


def record_answer(user, is_correct: bool):
    register_user(user)
    points = 4 if is_correct else -1
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute(
        """
        UPDATE users
        SET total_points = MAX(0, total_points + ?),
            correct_answers = correct_answers + ?,
            total_attempted = total_attempted + 1
        WHERE user_id = ?
        """,
        (points, 1 if is_correct else 0, user.id),
    )
    conn.commit()
    conn.close()


def save_chapter_result(user, subject_key: str, chapter_idx: int, score: int, total_q: int):
    register_user(user)
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("UPDATE users SET quizzes_played = quizzes_played + 1 WHERE user_id = ?", (user.id,))
    cur.execute(
        """
        INSERT INTO chapter_scores (user_id, subject_key, chapter_idx, best_score, total_questions, last_played)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id, subject_key, chapter_idx) DO UPDATE SET
            best_score = MAX(chapter_scores.best_score, excluded.best_score),
            last_played = excluded.last_played
        """,
        (user.id, subject_key, chapter_idx, score, total_q, datetime.now().strftime("%Y-%m-%d %H:%M")),
    )
    conn.commit()
    conn.close()


def load_chapter_questions(subject_key: str, chapter_idx: int):
    subj = SUBJECTS[subject_key]
    primary_path = subj["path"]
    fallback_path = os.path.join("content", os.path.basename(primary_path))

    file_path = primary_path if os.path.exists(primary_path) else fallback_path
    if not os.path.exists(file_path):
        logger.error(f"File not found at {primary_path} or {fallback_path}")
        return None

    with open(file_path, "r", encoding="utf-8") as f:
        all_questions = json.load(f)

    _, start_id, end_id = subj["chapters"][chapter_idx]
    return [q for q in all_questions if start_id <= q["id"] <= end_id]


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    register_user(user)

    keyboard = [
        [InlineKeyboardButton("📚 Start Chapter-Wise Quiz", callback_data="menu_subjects")],
        [
            InlineKeyboardButton("🏆 Global Ranking", callback_data="menu_leaderboard"),
            InlineKeyboardButton("📊 My Rank & Stats", callback_data="menu_mystats"),
        ],
    ]
    text = (
        f"नमस्ते **{user.first_name}**! 🙏\n\n"
        "🎯 **PandeyQuizBot — Chapter-Wise Bilingual Quiz** में आपका स्वागत है।\n"
        "यहाँ 10 विषयों के 50 चैप्टर्स (2,500+ प्रश्न) उपलब्ध हैं।\n\n"
        "📌 **नियम (Rules):**\n"
        "• प्रत्येक प्रश्न के लिए **15 सेकंड** का समय मिलेगा।\n"
        "• सही उत्तर: **+4 अंक** | गलत उत्तर: **-1 अंक**\n"
        "• क्विज़ बीच में रोकने के लिए `/stop` लिखें।"
    )
    if update.message is not None:
        await update.message.reply_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown",
        )
    elif update.callback_query is not None:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown",
        )


async def show_subjects(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = []
    keys = list(SUBJECTS.keys())
    for i in range(0, len(keys), 2):
        row = [InlineKeyboardButton(SUBJECTS[keys[i]]["name"], callback_data=f"subj_{keys[i]}")]
        if i + 1 < len(keys):
            row.append(InlineKeyboardButton(SUBJECTS[keys[i + 1]]["name"], callback_data=f"subj_{keys[i + 1]}"))
        keyboard.append(row)

    keyboard.append([InlineKeyboardButton("🔙 Main Menu", callback_data="home")])
    text = "📚 **अपना विषय चुनें (Select a Subject):**"

    if update.callback_query is not None:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown",
        )
    elif update.message is not None:
        await update.message.reply_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown",
        )


async def show_chapters(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    subject_key = query.data.replace("subj_", "")
    subj = SUBJECTS[subject_key]
    user_id = query.from_user.id

    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute(
        "SELECT chapter_idx, best_score, total_questions FROM chapter_scores WHERE user_id = ? AND subject_key = ?",
        (user_id, subject_key),
    )
    scores = {row[0]: f"⭐ {row[1]}/{row[2]}" for row in cur.fetchall()}
    conn.close()

    keyboard = []
    for idx, (chap_name, _, _) in enumerate(subj["chapters"]):
        badge = f" [{scores[idx]}]" if idx in scores else ""
        keyboard.append([
            InlineKeyboardButton(f"📖 {chap_name}{badge}", callback_data=f"chap_{subject_key}_{idx}")
        ])

    keyboard.append([
        InlineKeyboardButton("🏅 Subject Toppers", callback_data=f"subrank_{subject_key}"),
        InlineKeyboardButton("🔙 Subjects", callback_data="menu_subjects"),
    ])

    await query.edit_message_text(
        f"**{subj['name']}**\n\nनीचे दिए गए किसी भी Chapter (50 Questions) को चुनें:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="Markdown",
    )


async def start_chapter_quiz(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    chat_id = query.message.chat_id
    if chat_id in ACTIVE_QUIZZES and ACTIVE_QUIZZES[chat_id]["running"]:
        await query.message.reply_text(
            "⚠️ इस चैट में पहले से एक क्विज़ चल रहा है! उसे रोकने के लिए `/stop` दबाएँ।",
            parse_mode="Markdown",
        )
        return

    parts = query.data.split("_")
    subject_key = parts[1]
    chapter_idx = int(parts[2])

    try:
        questions = load_chapter_questions(subject_key, chapter_idx)
    except json.JSONDecodeError as e:
        await query.message.reply_text(
            f"❌ `{SUBJECTS[subject_key]['path']}` में JSON Syntax Error है (Line {e.lineno})। कृपया इसे ठीक करें।",
            parse_mode="Markdown",
        )
        return

    if not questions:
        await query.message.reply_text(
            f"❌ `{SUBJECTS[subject_key]['path']}` फाइल नहीं मिली या इस चैप्टर में प्रश्न उपलब्ध नहीं हैं।",
            parse_mode="Markdown",
        )
        return

    chap_name = SUBJECTS[subject_key]["chapters"][chapter_idx][0]
    ACTIVE_QUIZZES[chat_id] = {
        "running": True,
        "subject_key": subject_key,
        "chapter_idx": chapter_idx,
        "chap_name": chap_name,
        "questions": questions,
        "current_idx": 0,
        "scores": {},
        "answered_in_q": set(),
    }

    await query.edit_message_text(
        f"🚀 **क्विज़ शुरू हो रहा है!**\n\n"
        f"📚 **विषय:** {SUBJECTS[subject_key]['name']}\n"
        f"📖 **अध्याय:** {chap_name}\n"
        f"❓ **कुल प्रश्न:** {len(questions)} | ⏱ **समय:** {POLL_TIME} सेकंड/प्रश्न\n\n"
        "तैयार हो जाइए! पहला प्रश्न 3 सेकंड में आ रहा है...",
        parse_mode="Markdown",
    )

    asyncio.create_task(run_quiz_loop(chat_id, context))
async def run_quiz_loop(chat_id: int, context: ContextTypes.DEFAULT_TYPE):
    await asyncio.sleep(3)
    session = ACTIVE_QUIZZES.get(chat_id)
    if not session:
        return

    questions = session["questions"]
    total = len(questions)

    for idx, q in enumerate(questions):
        if not ACTIVE_QUIZZES.get(chat_id) or not ACTIVE_QUIZZES[chat_id]["running"]:
            return

        session["current_idx"] = idx
        session["answered_in_q"] = set()

        q_text = f"Q.{idx + 1}/{total} | {q['question']}"[:298]
        options = [str(opt)[:98] for opt in q["options"]]
        explanation = str(q.get("explanation", ""))[:198]

        try:
            msg = await context.bot.send_poll(
                chat_id=chat_id,
                question=q_text,
                options=options,
                type=Poll.QUIZ,
                correct_option_id=q["answer"],
                explanation=explanation if explanation else None,
                is_anonymous=False,
                open_period=POLL_TIME,
            )
            POLL_MAP[msg.poll.id] = {
                "chat_id": chat_id,
                "q_index": idx,
                "correct_option": q["answer"],
            }
        except Exception as e:
            logger.error(f"Error sending poll: {e}")
            continue

        await asyncio.sleep(POLL_TIME + 1.5)

    if ACTIVE_QUIZZES.get(chat_id) and ACTIVE_QUIZZES[chat_id]["running"]:
        await finish_quiz(chat_id, context, stopped_early=False)


async def handle_poll_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    answer = update.poll_answer
    poll_id = answer.poll_id
    user = answer.user

    if poll_id not in POLL_MAP:
        return

    meta = POLL_MAP[poll_id]
    chat_id = meta["chat_id"]
    session = ACTIVE_QUIZZES.get(chat_id)
    if not session or not session["running"]:
        return

    if user.id in session["answered_in_q"]:
        return
    session["answered_in_q"].add(user.id)

    selected = answer.option_ids[0] if answer.option_ids else -1
    is_correct = selected == meta["correct_option"]

    if user.id not in session["scores"]:
        session["scores"][user.id] = {"user": user, "correct": 0, "wrong": 0}

    if is_correct:
        session["scores"][user.id]["correct"] += 1
    else:
        session["scores"][user.id]["wrong"] += 1

    record_answer(user, is_correct)


async def finish_quiz(chat_id: int, context: ContextTypes.DEFAULT_TYPE, stopped_early: bool = False):
    session = ACTIVE_QUIZZES.pop(chat_id, None)
    if not session:
        return

    total_asked = (session["current_idx"] + 1) if stopped_early else len(session["questions"])
    scores = session["scores"]

    status_title = (
        "🛑 **क्विज़ बीच में रोक दिया गया!**"
        if stopped_early
        else "🎉 **अध्याय क्विज़ समाप्त (Chapter Completed)!**"
    )
    lines = [
        status_title,
        f"📚 **विषय:** {SUBJECTS[session['subject_key']]['name']}",
        f"📖 **अध्याय:** {session['chap_name']}",
        f"📝 **पूछे गए प्रश्न:** {total_asked}/{len(session['questions'])}\n",
        "🏆 **इस क्विज़ की रैंकिंग (Quiz Leaderboard):**",
    ]

    if not scores:
        lines.append("*किसी भी प्रतिभागी ने उत्तर नहीं दिया।*")
    else:
        ranked = sorted(
            scores.values(),
            key=lambda x: (x["correct"] * 4 - x["wrong"], x["correct"]),
            reverse=True,
        )
        medals = ["🥇", "🥈", "🥉"]
        for rank_idx, entry in enumerate(ranked):
            u = entry["user"]
            pts = max(0, entry["correct"] * 4 - entry["wrong"])
            medal = medals[rank_idx] if rank_idx < 3 else f"#{rank_idx + 1}"
            lines.append(
                f"{medal} **{u.full_name}** — ✅ {entry['correct']} | ❌ {entry['wrong']} | 🎯 **{pts} pts**"
            )
            save_chapter_result(
                u,
                session["subject_key"],
                session["chapter_idx"],
                entry["correct"],
                len(session["questions"]),
            )

    keyboard = [
        [
            InlineKeyboardButton("🔄 Replay Chapter", callback_data=f"chap_{session['subject_key']}_{session['chapter_idx']}"),
            InlineKeyboardButton("📖 Next Chapter", callback_data=f"subj_{session['subject_key']}"),
        ],
        [InlineKeyboardButton("🏆 Global Ranking", callback_data="menu_leaderboard")],
    ]
    await context.bot.send_message(
        chat_id=chat_id,
        text="\n".join(lines),
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="Markdown",
    )


async def stop_quiz(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    if chat_id in ACTIVE_QUIZZES and ACTIVE_QUIZZES[chat_id]["running"]:
        ACTIVE_QUIZZES[chat_id]["running"] = False
        await finish_quiz(chat_id, context, stopped_early=True)
    else:
        await update.message.reply_text("ℹ️ अभी कोई सक्रिय क्विज़ नहीं चल रहा है। नया क्विज़ शुरू करने के लिए /start दबाएँ।")


async def show_global_leaderboard(update: Update, context: ContextTypes.DEFAULT_TYPE):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute(
        """
        SELECT user_id, full_name, total_points, correct_answers, total_attempted
        FROM users
        WHERE total_attempted > 0
        ORDER BY total_points DESC, correct_answers DESC
        LIMIT 15
        """
    )
    rows = cur.fetchall()
    conn.close()

    lines = ["🏆 **GLOBAL LEADERBOARD (Top 15 Rankers)** 🏆\n"]
    if not rows:
        lines.append("*अभी तक किसी ने क्विज़ नहीं खेला है। पहले टॉपर बनें!*")
    else:
        medals = ["🥇", "🥈", "🥉"]
        for i, (_, name, pts, corr, att) in enumerate(rows):
            acc = round((corr / att) * 100, 1) if att > 0 else 0
            badge = medals[i] if i < 3 else f"**#{i + 1}**"
            lines.append(f"{badge} {name} — **{pts} pts** (✅ {corr}/{att} | {acc}%)")

    keyboard = [
        [InlineKeyboardButton("📊 My Rank & Stats", callback_data="menu_mystats")],
        [InlineKeyboardButton("🔙 Main Menu", callback_data="home")],
    ]
    text = "\n".join(lines)
    if update.callback_query is not None:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown",
        )
    elif update.message is not None:
        await update.message.reply_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown",
        )


async def show_subject_leaderboard(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    subject_key = query.data.replace("subrank_", "")
    subj_name = SUBJECTS[subject_key]["name"]

    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute(
        """
        SELECT u.full_name, SUM(cs.best_score) as total_best, COUNT(cs.chapter_idx) as chaps
        FROM chapter_scores cs
        JOIN users u ON cs.user_id = u.user_id
        WHERE cs.subject_key = ?
        GROUP BY cs.user_id
        ORDER BY total_best DESC
        LIMIT 10
        """,
        (subject_key,),
    )
    rows = cur.fetchall()
    conn.close()

    lines = [f"🏅 **Top Rankers — {subj_name}**\n"]
    if not rows:
        lines.append("*इस विषय में अभी तक कोई रिकॉर्ड नहीं है।*")
    else:
        medals = ["🥇", "🥈", "🥉"]
        for i, (name, total_best, chaps) in enumerate(rows):
            badge = medals[i] if i < 3 else f"**#{i + 1}**"
            lines.append(f"{badge} {name} — **{total_best}/250** ({chaps} Chapters)")

    keyboard = [[InlineKeyboardButton("🔙 Back to Chapters", callback_data=f"subj_{subject_key}")]]
    await query.edit_message_text(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="Markdown",
    )


async def show_my_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    register_user(user)

    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute(
        "SELECT total_points, correct_answers, total_attempted, quizzes_played FROM users WHERE user_id = ?",
        (user.id,),
    )
    pts, corr, att, played = cur.fetchone()

    cur.execute("SELECT COUNT(*) + 1 FROM users WHERE total_points > ?", (pts,))
    global_rank = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM users WHERE total_attempted > 0")
    total_players = max(1, cur.fetchone()[0])

    cur.execute("SELECT COUNT(*) FROM chapter_scores WHERE user_id = ?", (user.id,))
    chapters_done = cur.fetchone()[0]
    conn.close()

    accuracy = round((corr / att) * 100, 2) if att > 0 else 0.0
    text = (
        f"📊 **आपका रैंकिंग कार्ड (Your Profile & Rank)**\n\n"
        f"👤 **नाम:** {user.full_name}\n"
        f"🌍 **Global Rank:** #{global_rank} (कुल {total_players} छात्रों में)\n"
        f"🎯 **कुल अंक (Total Points):** {pts} pts\n"
        f"✅ **सही उत्तर:** {corr} / {att} ({accuracy}% Accuracy)\n"
        f"📖 **पूर्ण किए गए अध्यायों की संख्या:** {chapters_done} / 50\n"
        f"🎮 **खेले गए क्विज़:** {played}"
    )

    keyboard = [
        [InlineKeyboardButton("🏆 Global Leaderboard", callback_data="menu_leaderboard")],
        [InlineKeyboardButton("🔙 Main Menu", callback_data="home")],
    ]
    if update.callback_query is not None:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown",
        )
    elif update.message is not None:
        await update.message.reply_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown",
        )


def main():
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("quiz", show_subjects))
    app.add_handler(CommandHandler("rank", show_global_leaderboard))
    app.add_handler(CommandHandler("stats", show_my_stats))
    app.add_handler(CommandHandler("stop", stop_quiz))

    app.add_handler(CallbackQueryHandler(start, pattern="^home$"))
    app.add_handler(CallbackQueryHandler(show_subjects, pattern="^menu_subjects$"))
    app.add_handler(CallbackQueryHandler(show_chapters, pattern="^subj_"))
    app.add_handler(CallbackQueryHandler(start_chapter_quiz, pattern="^chap_"))
    app.add_handler(CallbackQueryHandler(show_global_leaderboard, pattern="^menu_leaderboard$"))
    app.add_handler(CallbackQueryHandler(show_subject_leaderboard, pattern="^subrank_"))
    app.add_handler(CallbackQueryHandler(show_my_stats, pattern="^menu_mystats$"))

    app.add_handler(PollAnswerHandler(handle_poll_answer))

    print("✅ PandeyQuizBot (Chapter-Wise + Ranking) is running...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
