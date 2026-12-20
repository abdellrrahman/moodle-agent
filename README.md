# Moodle agent

A [Claude Code](https://claude.com/claude-code) agent for university Moodle sites (built for `moodle.fue.edu.eg`, works with any Moodle that exposes the mobile web service). It reads your open tasks and deadlines, syncs missing course files into your own folders, and writes **drafts, step-by-step plans and explanations** for the tasks you pick. It is **read-only**: it never submits, uploads or posts anything to Moodle, and it never answers live quizzes or exams (it makes a study pack instead).

Built on the WAT layout (Workflows, Agents, Tools):

| Path | Role |
|---|---|
| `.claude/agents/moodle-tasks.md` | The agent definition |
| `workflows/moodle_tasks.md` | The SOP the agent follows |
| `tools/moodle.py` | Read-only Moodle client: `check`, `tasks`, `fetch`, `materials`, `sync` |
| `tools/moodle_get_token.ps1` | You run it once; saves a mobile web-service token to `.env` |
| `CLAUDE.md` | Project instructions for Claude Code |

## Setup

1. Python 3 and Claude Code installed.
2. Get a token. Your password goes only to your Moodle site over HTTPS and is never stored:
   ```powershell
   powershell -ExecutionPolicy Bypass -File tools\moodle_get_token.ps1
   ```
   (or copy `.env.example` to `.env` and fill it in). Edit `MOODLE_URL` if your site isn't FUE.
3. Copy `courses.example.json` to `courses.json` and map each Moodle course name to a local folder.
4. Open this folder in Claude Code and ask: "what's due?" or run:
   ```powershell
   python tools/moodle.py check
   python tools/moodle.py tasks
   python tools/moodle.py sync --dry-run
   ```

## Privacy

`.env` (your token), `courses.json`, `drafts/`, `.tmp/` (downloaded course material) and `DUE.md` are git-ignored. Never commit your token. If a token leaks, reset it on your Moodle Security keys page.

## Responsible use

The drafts are starting points to read, rewrite in your own words and understand. Check your course's AI-use rules before submitting anything.

## License

MIT, see [LICENSE](LICENSE).
