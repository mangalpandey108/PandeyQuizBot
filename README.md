# Pandey Quiz Bot

Telegram study and quiz bot built with Python, Pyrogram and SQLite.

## Features in this starter
- Subject and chapter menu
- Chapter theory and practice MCQs
- Group live quiz with 15/30/45/60 second timer
- Group leaderboard and personal stats
- SQLite score persistence

## Setup
1. Install Python 3.11.
2. `pip install -r requirements.txt`
3. Set `API_ID`, `API_HASH`, `BOT_TOKEN` as environment variables.
4. Run `python main.py`.

## Group live quiz
Add the bot to a group and promote it to admin. Example:
`/groupquiz hindi_grammar sandhi 10 30`

The `subject_key` and `chapter_id` are visible in `content/content.json`.
Timer must be 15, 30, 45 or 60 seconds.

## Important
The included content is a small starter sample, not a complete syllabus or a 1000-question bank. Expand `content/content.json` chapter by chapter. Use original explanations and questions; do not copy copyrighted book text verbatim.
