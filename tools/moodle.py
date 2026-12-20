"""FUE Moodle (moodle.fue.edu.eg) reader for the moodle-tasks agent (lives in C:\\UNI\\Moodle). It submits ONLY through the guarded `submit` command, never on its own.

  python tools/moodle.py check                      who am I, is the token OK
  python tools/moodle.py tasks [--days 45]          open tasks + deadlines -> .tmp/moodle/tasks.json
  python tools/moodle.py fetch <task-key>           brief + attachments -> .tmp/moodle/tasks/<key>/
  python tools/moodle.py materials <courseid>       course files (lectures, sheets) -> .tmp/moodle/materials/<course>/
  python tools/moodle.py submit <key> --file F ...  PREVIEW of an upload (nothing is sent without --yes)
  python tools/moodle.py submit <key> --file F --yes [--final [--accept-statement]]
                                                    upload + save; --final makes it count (see `submit` below)
  python tools/moodle.py sync [--dry-run]           every course: download what you don't have yet into your own
                                                    course folders (courses.json), plus DUE.md

Needs MOODLE_TOKEN (and optional MOODLE_URL) in .env; create it with tools/moodle_get_token.ps1.
Times are shown in the PC's local time (Cairo), 12-hour AM/PM.
"""
import argparse
import html
import json
import mimetypes
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(ROOT, ".tmp", "moodle")


def load_env():
    env = {}
    path = os.path.join(ROOT, ".env")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8-sig"):
            k, sep, v = line.partition("=")
            if sep:
                env[k.strip()] = v.strip().strip('"').strip("'")
    url = os.environ.get("MOODLE_URL") or env.get("MOODLE_URL") or "https://moodle.fue.edu.eg"
    token = os.environ.get("MOODLE_TOKEN") or env.get("MOODLE_TOKEN")
    if not token:
        sys.exit("No MOODLE_TOKEN in .env. Run: powershell -ExecutionPolicy Bypass -File tools\\moodle_get_token.ps1")
    return url.rstrip("/"), token


URL, TOKEN = None, None


def flatten(prefix, value, out):
    if isinstance(value, dict):
        for k, v in value.items():
            flatten(f"{prefix}[{k}]", v, out)
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            flatten(f"{prefix}[{i}]", v, out)
    else:
        out[prefix] = value


def call(fn, **params):
    data = {"wstoken": TOKEN, "wsfunction": fn, "moodlewsrestformat": "json"}
    for k, v in params.items():
        flatten(k, v, data)
    req = urllib.request.Request(f"{URL}/webservice/rest/server.php", data=urllib.parse.urlencode(data).encode())
    with urllib.request.urlopen(req, timeout=60) as r:
        res = json.load(r)
    if isinstance(res, dict) and res.get("exception"):
        raise RuntimeError(f"{fn}: {res.get('errorcode')}: {res.get('message')}")
    return res


def text(h):
    h = re.sub(r"<br\s*/?>|</p>|</li>|</h\d>", "\n", h or "", flags=re.I)
    h = re.sub(r"<li[^>]*>", "- ", h, flags=re.I)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(re.sub(r"<[^>]+>", "", h))).strip()


def when(ts):
    if not ts:
        return "no deadline"
    return datetime.fromtimestamp(ts).strftime("%a %d %b, %I:%M %p").replace(" 0", " ")


def slug(s, n=40):
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")[:n] or "x"


def download(fileurl, dest):
    sep = "&" if "?" in fileurl else "?"
    url = fileurl.replace("/pluginfile.php", "/webservice/pluginfile.php") \
        if "/webservice/pluginfile.php" not in fileurl else fileurl
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    urllib.request.urlretrieve(f"{url}{sep}token={TOKEN}", dest)
    return dest


def nice(c):
    """'Software Engineering(Fa26 - EED462-A - Th)' -> 'Software Engineering (Th)'."""
    full = (c.get("fullname") or c.get("shortname") or "").strip()
    m = re.match(r"(.+?)\s*\((.*?)\s-\s(Th|Pr|Tu)\)$", full)
    return f"{m.group(1)} ({m.group(3)})" if m else full


def me():
    return call("core_webservice_get_site_info")


def courses(uid):
    return call("core_enrol_get_users_courses", userid=uid)


def cmd_check(a):
    s = me()
    cs = courses(s["userid"])
    print(f"OK: {s['fullname']} on {s['sitename']} ({len(s.get('functions', []))} API functions allowed)")
    for c in cs:
        print(f"  course {c['id']:>6}  {c.get('shortname', '')}  {c['fullname']}")


def cmd_tasks(a):
    s = me()
    cs = {c["id"]: c for c in courses(s["userid"])}
    now = int(time.time())
    tasks = {}

    # 1. Assignments, with whether you already submitted.
    if cs:
        for course in call("mod_assign_get_assignments", courseids=list(cs))["courses"]:
            for asg in course["assignments"]:
                due = asg.get("duedate") or 0
                if due and (due < now - 86400 or due > now + a.days * 86400):
                    continue
                try:
                    st = call("mod_assign_get_submission_status", assignid=asg["id"])
                    sub = (st.get("lastattempt") or {}).get("submission") or {}
                    status = sub.get("status", "new")
                except RuntimeError:
                    status = "unknown"
                key = f"assign-{asg['cmid']}"
                tasks[key] = {
                    "key": key, "type": "assignment", "id": asg["id"], "cmid": asg["cmid"],
                    "course": nice(cs.get(course["id"], course)), "courseid": course["id"],
                    "name": asg["name"], "due": due, "due_text": when(due),
                    "cutoff": asg.get("cutoffdate") or 0, "status": status,
                    "brief": text(asg.get("intro")),
                    "files": [f["fileurl"] for f in asg.get("introattachments", [])],
                    "url": f"{URL}/mod/assign/view.php?id={asg['cmid']}",
                }

    # 2. Everything else Moodle thinks needs action (quizzes, forums, lessons, ...).
    ev = call("core_calendar_get_action_events_by_timesort", timesortfrom=now - 86400,
              timesortto=now + a.days * 86400, limitnum=50)
    for e in ev.get("events", []):
        key = f"{e.get('modulename') or 'event'}-{e.get('instance') or e['id']}"
        if e.get("modulename") == "assign":
            key = f"assign-{(e.get('url') or '').split('id=')[-1]}"
            if key in tasks:
                continue
        tasks.setdefault(key, {
            "key": key, "type": e.get("modulename") or e.get("eventtype"), "id": e.get("instance"),
            "course": nice(e.get("course") or {}), "courseid": (e.get("course") or {}).get("id"),
            "name": e.get("activityname") or e["name"], "due": e.get("timesort") or 0,
            "due_text": when(e.get("timesort")), "status": "open" if (e.get("action") or {}).get("actionable") else "",
            "brief": text(e.get("description")), "files": [], "url": e.get("url"),
        })

    out = sorted(tasks.values(), key=lambda t: t["due"] or 1e12)
    os.makedirs(TMP, exist_ok=True)
    json.dump({"fetched": now, "user": s["fullname"], "tasks": out},
              open(os.path.join(TMP, "tasks.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"{len(out)} tasks in the next {a.days} days -> .tmp/moodle/tasks.json")
    for t in out:
        late = " LATE" if t["due"] and t["due"] < now and t["status"] != "submitted" else ""
        status = {"submitted": "DONE", "new": "not started", "draft": "draft saved"}.get(t["status"], t["status"])
        print(f"  {t['due_text']:<22} {t['course'][:34]:<34} {status + late:<16} {t['name']}   [{t['key']}]")


def cmd_fetch(a):
    path = os.path.join(TMP, "tasks.json")
    if not os.path.exists(path):
        sys.exit("Run `python tools/moodle.py tasks` first.")
    t = next((t for t in json.load(open(path, encoding="utf-8"))["tasks"] if t["key"] == a.key), None)
    if not t:
        sys.exit(f"No task {a.key} in tasks.json")
    d = os.path.join(TMP, "tasks", f"{slug(t['course'], 20)}_{slug(t['name'])}")
    os.makedirs(d, exist_ok=True)
    got = []
    for f in t["files"]:
        name = urllib.parse.unquote(f.split("?")[0].rsplit("/", 1)[-1])
        got.append(download(f, os.path.join(d, "files", name)))
    with open(os.path.join(d, "brief.md"), "w", encoding="utf-8") as fh:
        fh.write(f"# {t['name']}\n\nCourse: {t['course']}\nType: {t['type']}\nDue: {t['due_text']}\n"
                 f"Status on Moodle: {t['status']}\nLink: {t['url']}\n\n## Brief (from Moodle)\n\n{t['brief']}\n\n"
                 "## Attached files\n\n" + ("\n".join(f"- files/{os.path.basename(g)}" for g in got) or "- none") + "\n")
    print(d)


def cmd_materials(a):
    cs = {str(c["id"]): c for c in courses(me()["userid"])}
    c = cs.get(str(a.courseid))
    if not c:
        sys.exit(f"Not enrolled in course {a.courseid}. Run `check` for the list.")
    base = os.path.join(TMP, "materials", slug(c.get("shortname") or c["fullname"], 30))
    n = 0
    for sec in call("core_course_get_contents", courseid=c["id"]):
        if a.section is not None and sec.get("section") != a.section:
            continue
        for m in sec.get("modules", []):
            for f in m.get("contents") or []:
                if f.get("type") != "file":
                    continue
                dest = os.path.join(base, f"{sec.get('section', 0):02d}_{slug(sec.get('name') or 'section', 30)}",
                                    f["filename"])
                if not os.path.exists(dest) or os.path.getsize(dest) != f.get("filesize"):
                    download(f["fileurl"], dest)
                    n += 1
    print(f"{n} new files -> {base}")


SKIP_COURSES = ("announcement group", "complains and petitions")
# Where a file goes inside a course folder: first rule that matches the file or section name wins.
# Each category lists the folder names you already use; the first one that exists is used, else the first name.
CATEGORIES = [
    ("exams", ("Exams",), r"midterm|final.?exam|\bexams?\b|quiz|marks|grades"),
    ("answers", ("Sheets Answers", "Sheet Answers"), r"model.?answer|solution|_answer|answers?\b|_sol\b"),
    ("assignments", ("Assignments",), r"assignment|project|submission|thesis|presentation|poster"),
    ("labs", ("Labs",), r"\blab|practical|carla|prelab|setup.?guide|notebook|\.ipynb$|\.m$"),
    ("sheets", ("Sheets",), r"sheet|tutorial|problem.?set|revision|worksheet|mcq"),
    ("lectures", ("Lectures",), r"lec|chapter|slides|\.pptx?$"),
]


def stem(name):
    """'Lecture2 - MPI.pptx' and 'lecture2 mpi.pdf' -> the same key, so a PDF copy counts as having it."""
    base = os.path.splitext(name)[0].lower()
    return re.sub(r"[^a-z0-9\u0600-\u06ff]+", "", base)


def safe(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip().rstrip(".")
    return name[:120] or "_"


def course_name(c):
    full = (c.get("fullname") or c.get("shortname") or "").strip()
    m = re.match(r"(.+?)\s*\(", full)
    return (m.group(1) if m else full).strip()


def place(folder, filename, section):
    """Pick the subfolder of `folder` for this file: by its file name first, then by its Moodle section."""
    def pick(names):
        for n in names:
            if os.path.isdir(os.path.join(folder, n)):
                return os.path.join(folder, n)
        return os.path.join(folder, names[0])
    for text in (filename.lower(), section.lower()):
        for cat, names, pattern in CATEGORIES:
            if re.search(pattern, text):
                return pick(names)
    return pick(("Lectures",))  # nothing matched: course material


def cmd_sync(a):
    """Download every course file you don't have yet into your own course folders, and list what's due."""
    cfg = json.load(open(os.path.join(ROOT, "courses.json"), encoding="utf-8"))
    manifest_path = os.path.join(ROOT, ".sync.json")
    manifest = json.load(open(manifest_path, encoding="utf-8")) if os.path.exists(manifest_path) else {}
    have = {}  # course folder -> set of stems already there (any subfolder, any file type)
    s = me()
    todo, unmapped, planned = [], set(), set()
    for c in courses(s["userid"]):
        name = course_name(c)
        if any(k in name.lower() for k in SKIP_COURSES):
            continue
        folder = cfg.get(name)
        if not folder:
            unmapped.add(name)
            continue
        if folder not in have:
            have[folder] = {stem(f) for _, _, fs in os.walk(folder) for f in fs} if os.path.isdir(folder) else set()
        for sec in call("core_course_get_contents", courseid=c["id"]):
            for m in sec.get("modules", []):
                for f in m.get("contents") or []:
                    if f.get("type") != "file":
                        continue
                    key = f["fileurl"].split("?")[0]
                    stamp = [f.get("timemodified"), f.get("filesize")]
                    known = manifest.get(key)
                    if known and known["stamp"] == stamp and os.path.exists(known["path"]):
                        continue                      # downloaded before and unchanged
                    if not known and stem(f["filename"]) in have[folder]:
                        continue                      # you already have it (maybe as a PDF)
                    dest = known["path"] if known else os.path.join(
                        place(folder, f["filename"], sec.get("name") or ""), safe(f["filename"]))
                    if dest in planned:
                        continue
                    planned.add(dest)
                    todo.append((f["fileurl"], dest, key, stamp, f.get("filesize") or 0, bool(known)))

    total = sum(t[4] for t in todo)
    print(f"{len(todo)} files missing or changed, {total / 1e6:.1f} MB")
    for url, dest, key, stamp, size, upd in todo:
        print(f"  {size / 1e6:6.2f} MB  {'UPDATE ' if upd else ''}{dest}")
    if unmapped:
        print("not in courses.json (skipped):", ", ".join(sorted(unmapped)))
    if a.dry_run:
        return

    def save_manifest():  # after every file, so a stopped sync resumes where it left off
        json.dump(manifest, open(manifest_path, "w", encoding="utf-8"), indent=1, ensure_ascii=False)

    failed = 0
    for url, dest, key, stamp, size, upd in todo:
        try:
            download(url, dest + ".part")
            os.replace(dest + ".part", dest)
            manifest[key] = {"stamp": stamp, "path": dest}
            save_manifest()
        except Exception as e:  # keep going; the next sync retries it
            failed += 1
            print(f"  FAILED {dest}: {e}")

    a.days = 45
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        cmd_tasks(a)
    tasks = json.load(open(os.path.join(TMP, "tasks.json"), encoding="utf-8"))["tasks"]
    now = time.time()
    lines = [f"# What's due (synced {datetime.now().strftime('%a %d %b, %I:%M %p')})", "",
             "| Due | Course | Task | Status |", "|---|---|---|---|"]
    for t in tasks:
        st = {"submitted": "DONE", "new": "not started", "draft": "draft saved"}.get(t["status"], t["status"])
        if t["due"] and t["due"] < now and t["status"] != "submitted":
            st += " (LATE)"
        lines.append(f"| {t['due_text']} | {t['course']} | [{t['name']}]({t['url']}) | {st} |")
    with open(os.path.join(ROOT, "DUE.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"downloaded {len(todo) - failed}, failed {failed}  (deadlines in {os.path.join(ROOT, 'DUE.md')})")


DRAFT_MARK = "DRAFT by Claude, not submitted"
TEXTISH = {".md", ".txt", ".py", ".c", ".cpp", ".java", ".m", ".js", ".html", ".csv", ".tex", ".ipynb"}


def upload_draft(path, itemid=0):
    """Uploads one file into the user's Moodle draft area (webservice/upload.php). Returns the draft itemid."""
    name = os.path.basename(path)
    if any(c in name for c in '"\r\n'):
        sys.exit(f"Rename this file first (quotes or line breaks in the name): {name!r}")
    b = "----moodle" + os.urandom(8).hex()
    parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
             for k, v in (("token", TOKEN), ("filearea", "draft"), ("itemid", str(itemid)))]
    ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
    with open(path, "rb") as fh:
        parts.append((f'--{b}\r\nContent-Disposition: form-data; name="file_1"; filename="{name}"\r\n'
                      f'Content-Type: {ctype}\r\n\r\n').encode() + fh.read() + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    req = urllib.request.Request(f"{URL}/webservice/upload.php", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        res = json.load(r)
    if isinstance(res, dict) and res.get("error"):
        raise RuntimeError(f"upload: {res.get('errorcode')}: {res.get('error')}")
    return res[0]["itemid"]


def cmd_submit(a):
    """Guarded upload to an assignment. Nothing is sent unless --yes. Assignments only, never quizzes/exams.

    Only run with --yes after the student said, in chat, to submit THIS task with THESE files.
    If the assignment has no draft stage, saving is final, so --final is then required as well."""
    path = os.path.join(TMP, "tasks.json")
    if not os.path.exists(path):
        sys.exit("Run `python tools/moodle.py tasks` first.")
    t = next((t for t in json.load(open(path, encoding="utf-8"))["tasks"] if t["key"] == a.key), None)
    if not t:
        sys.exit(f"No task {a.key} in tasks.json")
    if t["type"] != "assignment":
        sys.exit(f"Refusing: {t['type']} is not an assignment. Quizzes and exams are never submitted by the agent.")

    cfg = next(x for c in call("mod_assign_get_assignments", courseids=[t["courseid"]])["courses"]
               for x in c["assignments"] if x["id"] == t["id"])
    st = call("mod_assign_get_submission_status", assignid=t["id"])
    last = st.get("lastattempt") or {}
    status = (last.get("submission") or {}).get("status", "new")
    now = time.time()
    drafts, statement = bool(cfg.get("submissiondrafts")), bool(cfg.get("requiresubmissionstatement"))

    problems = []
    if cfg.get("teamsubmission"):
        problems.append("group assignment: ask the student which part is theirs, and submit it by hand")
    if status == "submitted":
        problems.append("already submitted (locked); change it on Moodle by hand if you must")
    if last.get("locked"):
        problems.append("submissions are locked")
    if cfg.get("allowsubmissionsfromdate") and cfg["allowsubmissionsfromdate"] > now:
        problems.append("submissions are not open yet")
    if cfg.get("cutoffdate") and cfg["cutoffdate"] < now:
        problems.append("past the cut-off date")
    if not a.file:
        problems.append("no --file given")
    for f in a.file:
        if not os.path.isfile(f):
            problems.append(f"file not found: {f}")
            continue
        if os.path.splitext(f)[1].lower() in TEXTISH and \
                DRAFT_MARK in open(f, encoding="utf-8", errors="ignore").read(4000):
            problems.append(f"{os.path.basename(f)} still has the '{DRAFT_MARK}' header: review it, rewrite it "
                            "in your own words, and delete the header first")
    if not drafts and a.yes and not a.final:
        problems.append("this assignment has NO draft stage: saving submits it for good. Add --final to confirm")
    if a.final and statement and not a.accept_statement:
        problems.append("the site requires accepting a submission statement: the student must say yes to it in "
                        "chat, then add --accept-statement")

    print(f"Task:   {t['name']}  ({t['course']})")
    print(f"Due:    {t['due_text']}" + ("  (LATE: will be marked late)" if t["due"] and t["due"] < now else ""))
    print(f"Status: {status}.  Draft stage: {'yes' if drafts else 'NO (saving is final)'}")
    for f in a.file:
        print(f"File:   {f}  ({os.path.getsize(f) / 1024:.0f} KB)" if os.path.isfile(f) else f"File:   {f}  (missing)")
    if problems:
        print("\nNot submitting:")
        for x in problems:
            print(f"  - {x}")
        sys.exit(1)
    if not a.yes:
        print("\nPreview only. Nothing was uploaded. Add --yes once the student confirmed in chat.")
        return

    itemid = 0
    for f in a.file:
        itemid = upload_draft(f, itemid)
    warn = call("mod_assign_save_submission", assignmentid=t["id"], plugindata={"files_filemanager": itemid})
    if warn:
        sys.exit(f"Moodle warnings on save: {warn}")
    action = "saved"
    if a.final and drafts:
        warn = call("mod_assign_submit_for_grading", assignmentid=t["id"],
                    acceptsubmissionstatement=1 if a.accept_statement else 0)
        if warn:
            sys.exit(f"Saved, but final submit refused: {warn}")
        action = "SUBMITTED (final)"
    elif a.final:
        action = "SUBMITTED (final, no draft stage)"
    now_status = ((call("mod_assign_get_submission_status", assignid=t["id"]).get("lastattempt") or {})
                  .get("submission") or {}).get("status", "?")
    os.makedirs(TMP, exist_ok=True)
    with open(os.path.join(TMP, "submit_log.txt"), "a", encoding="utf-8") as lg:
        lg.write(f"{datetime.now().isoformat(timespec='seconds')} {a.key} {action} "
                 f"{[os.path.basename(f) for f in a.file]}\n")
    print(f"\n{action}. Moodle status is now: {now_status}.")
    if action == "saved" and drafts:
        print("It is a DRAFT on Moodle. It only counts after the final submit (rerun with --final).")


def main():
    global URL, TOKEN
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    p = sub.add_parser("tasks"); p.add_argument("--days", type=int, default=45)
    p = sub.add_parser("fetch"); p.add_argument("key")
    p = sub.add_parser("materials"); p.add_argument("courseid"); p.add_argument("--section", type=int)
    p = sub.add_parser("submit"); p.add_argument("key"); p.add_argument("--file", action="append", default=[])
    p.add_argument("--yes", action="store_true"); p.add_argument("--final", action="store_true")
    p.add_argument("--accept-statement", action="store_true")
    p = sub.add_parser("sync"); p.add_argument("--dest"); p.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    URL, TOKEN = load_env()
    {"check": cmd_check, "tasks": cmd_tasks, "fetch": cmd_fetch, "materials": cmd_materials,
     "submit": cmd_submit, "sync": cmd_sync}[a.cmd](a)


if __name__ == "__main__":
    main()
