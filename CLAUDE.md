# Moodle agent (FUE, moodle.fue.edu.eg)

This folder is the home of the student's Moodle agent. Follow `workflows/moodle_tasks.md`; the agent itself is `.claude/agents/moodle-tasks.md`.

- `tools/moodle.py`: reads Moodle (check, tasks, fetch, materials, sync). `.env` holds MOODLE_URL and MOODLE_TOKEN; never print them.
- `tools/notify_telegram.py`: sends the due-list to the student's Telegram. `.env` also holds TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID; never print them. Use `--dry-run` when testing.
- `courses.json`: which course folder each Moodle course syncs into. New term = add its courses here.
- `python tools/moodle.py sync --dry-run` lists what's missing; download only after the student says yes.
- `DUE.md`: deadlines, rewritten on every sync. `drafts/`: drafts the agent wrote.
- Token expired (`invalidtoken`): the student runs `powershell -ExecutionPolicy Bypass -File tools\moodle_get_token.ps1`.
- Submitting: only `tools/moodle.py submit`, only when the student asks in chat for that exact task and files. Preview first (no `--yes`), then `--yes` after their yes; `--final` only if they said final. Never quizzes/exams/group work.
- Times in 12-hour AM/PM. Keep lists short and scannable.
