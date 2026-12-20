"""Sends a short "what's due" digest to your Telegram chat. Read-only: it only runs `moodle.py tasks`.

  python tools/notify_telegram.py --dry-run         print the digest, send nothing
  python tools/notify_telegram.py                   refresh tasks, send the digest
  python tools/notify_telegram.py --urgent-only     send only if something is due within 48h or late (quiet otherwise)
  python tools/notify_telegram.py --no-refresh      reuse .tmp/moodle/tasks.json instead of calling Moodle
  python tools/notify_telegram.py --find-chat-id    after you message your bot once, prints your chat id

Needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env (see .env.example). Never prints either.
If the Moodle token has expired, it sends you a one-line reminder to renew it instead of a digest.
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TASKS = os.path.join(ROOT, ".tmp", "moodle", "tasks.json")
URGENT_HOURS = 48
MAX_SHOWN = 8
TG_LIMIT = 4000  # Telegram's hard limit is 4096 characters


def load_env():
    env = {}
    path = os.path.join(ROOT, ".env")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8-sig"):
            k, sep, v = line.partition("=")
            if sep:
                env[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        env[k] = os.environ.get(k) or env.get(k, "")
    return env


def tg(token, method, **params):
    """Calls the Telegram Bot API. Errors never include the URL, because the URL holds the bot token."""
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = urllib.parse.urlencode(params).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            desc = json.load(e).get("description", "")
        except Exception:
            desc = ""
        sys.exit(f"Telegram refused ({e.code}): {desc}")
    except Exception as e:
        sys.exit(f"Could not reach Telegram: {type(e).__name__}")


def refresh():
    """Runs moodle.py tasks. Returns an error string if it failed (e.g. expired token), else None."""
    p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "moodle.py"), "tasks"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)
    if p.returncode == 0:
        return None
    err = (p.stdout + p.stderr).lower()
    if "invalidtoken" in err or "no moodle_token" in err or "accessexception" in err:
        return "token"
    return "other"


def clock(ts):
    return time.strftime("%a %d %b, %I:%M %p", time.localtime(ts)).replace(" 0", " ")


def build(tasks, now):
    open_tasks = [t for t in tasks if t.get("status") != "submitted"]
    dated = sorted((t for t in open_tasks if t.get("due")), key=lambda t: t["due"])
    undated = [t for t in open_tasks if not t.get("due")]
    late = [t for t in dated if t["due"] < now]
    soon = [t for t in dated if now <= t["due"] <= now + URGENT_HOURS * 3600]
    urgent = bool(late or soon)

    lines = ["What's due", ""]
    shown = 0
    for t in dated + undated:
        if shown >= MAX_SHOWN:
            break
        if t in late:
            mark = "LATE: "
        elif t in soon:
            mark = "⚠️ "
        else:
            mark = ""
        when = clock(t["due"]) if t.get("due") else "no deadline"
        lines.append(f"{mark}{when}")
        lines.append(f"  {(t.get('course') or '')[:40]}: {t['name']}")
        lines.append("")
        shown += 1
    rest = len(dated) + len(undated) - shown
    if rest > 0:
        lines.append(f"+{rest} more (see DUE.md)")
    if not (dated or undated):
        lines = ["Nothing open on Moodle right now."]
    return "\n".join(lines).strip()[:TG_LIMIT], urgent


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--urgent-only", action="store_true")
    ap.add_argument("--no-refresh", action="store_true")
    ap.add_argument("--find-chat-id", action="store_true")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    env = load_env()
    token, chat = env["TELEGRAM_BOT_TOKEN"], env["TELEGRAM_CHAT_ID"]

    if a.find_chat_id:
        if not token:
            sys.exit("Put TELEGRAM_BOT_TOKEN in .env first, then message your bot once and rerun this.")
        res = tg(token, "getUpdates").get("result", [])
        chats = {(m["message"]["chat"]["id"], m["message"]["chat"].get("first_name", ""))
                 for m in res if "message" in m}
        if not chats:
            sys.exit("No messages yet. Send any message to your bot in Telegram, then run this again.")
        for cid, name in sorted(chats):
            print(f"chat id {cid}  ({name})")
        print("Put the right one in .env as TELEGRAM_CHAT_ID.")
        return

    if not a.dry_run and not (token and chat):
        sys.exit("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env (see .env.example), or use --dry-run.")

    if not a.no_refresh:
        problem = refresh()
        if problem == "token":
            msg = ("Moodle token expired. Run on your PC:\n"
                   "powershell -ExecutionPolicy Bypass -File tools\\moodle_get_token.ps1")
            print(msg) if a.dry_run else tg(token, "sendMessage", chat_id=chat, text=msg)
            sys.exit(1)
        if problem:
            sys.exit("moodle.py tasks failed. Run it by hand to see why.")

    if not os.path.exists(TASKS):
        sys.exit("No tasks.json yet. Run: python tools/moodle.py tasks")
    tasks = json.load(open(TASKS, encoding="utf-8"))["tasks"]
    text, urgent = build(tasks, time.time())

    if a.urgent_only and not urgent:
        print("Nothing urgent, so nothing sent.")
        return
    if a.dry_run:
        print(text)
        return
    tg(token, "sendMessage", chat_id=chat, text=text, disable_web_page_preview="true")
    print("Sent.")


if __name__ == "__main__":
    main()
