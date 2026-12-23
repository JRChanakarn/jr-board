#!/usr/bin/env python3
"""เว็บกระดานงานทีม AI แบบสด เปิดที่ http://127.0.0.1:8787 (เฉพาะเครื่องนี้)"""
import datetime, json, os, re, subprocess, sys, threading, time
from urllib.parse import parse_qs, urlparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import board  # noqa: E402

PORT = int(os.environ.get("BOARD_PORT", "8787"))
PROTO = os.path.join(board.HERE, "proto")
CT = {"html": "text/html; charset=utf-8", "js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8"}


def board_data():
    """ข้อมูลกระดานแบบ JSON ให้หน้า prototype ใช้"""
    c = board.db()
    tasks = [dict(r) for r in c.execute("SELECT * FROM agent_tasks ORDER BY updated_at DESC")]
    ev = {}
    for e in c.execute("SELECT * FROM agent_task_events ORDER BY at"):
        ev.setdefault(e["task_key"], []).append({"at": board.th_time(e["at"]), "by": e["by_who"] or "",
                                                 "from": e["from_status"] or "", "to": e["to_status"] or "",
                                                 "msg": e["message"] or ""})
    for t in tasks:
        t["events"] = ev.get(t["task_key"], [])
        t["updated_th"] = board.th_time(t["updated_at"])
    agents = []
    ap = os.path.join(board.HERE, "agents-status.json")
    if os.path.exists(ap):
        try:
            agents = json.load(open(ap, encoding="utf-8"))
        except Exception:
            agents = []
    cols = [s for s in board.STATUSES if s != "blocked" or any(t["status"] == "blocked" for t in tasks)]
    stamp = (datetime.datetime.utcnow() + datetime.timedelta(hours=7)).strftime("%d/%m/%Y %H:%M")
    return {"tasks": tasks, "labels": board.LABEL, "cols": cols, "agents": agents, "stamp": stamp}


# ---------- ข้อมูล GitHub (issue / PR + CI) ผ่าน gh ที่ล็อกอินไว้ในเครื่อง ----------
GH_RE = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+)/(issues|pull)/(\d+)")
_gh_cache, _gh_lock = {}, threading.Lock()


GH_BIN = next((b for b in ("/opt/homebrew/bin/gh", "/usr/local/bin/gh") if os.path.exists(b)), "gh")


def _gh(args):
    r = subprocess.run([GH_BIN, *args], capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or "gh error").strip()[:300])
    return json.loads(r.stdout or "null")


def _checks(roll):
    out = []
    for c in roll or []:
        if c.get("__typename") == "StatusContext":
            st = (c.get("state") or "").upper()
            out.append({"name": c.get("context"), "state": {"SUCCESS": "pass", "FAILURE": "fail", "ERROR": "fail"}.get(st, "pending"), "url": c.get("targetUrl")})
        else:
            if c.get("status") != "COMPLETED":
                st = "pending"
            else:
                st = {"SUCCESS": "pass", "FAILURE": "fail", "TIMED_OUT": "fail", "CANCELLED": "fail", "ACTION_REQUIRED": "fail",
                      "SKIPPED": "skip", "NEUTRAL": "skip"}.get(c.get("conclusion") or "", "pending")
            out.append({"name": (c.get("workflowName") + " / " if c.get("workflowName") else "") + (c.get("name") or ""), "state": st, "url": c.get("detailsUrl")})
    return out


def _pr(repo, n):
    d = _gh(["pr", "view", str(n), "-R", repo, "--json", "number,title,state,isDraft,url,headRefName,reviewDecision,statusCheckRollup"])
    d["checks"] = _checks(d.pop("statusCheckRollup", None))
    return d


def gh_info(url):
    m = GH_RE.match(url or "")
    if not m:
        raise ValueError("ไม่ใช่ลิงก์ issue/PR ของ GitHub")
    owner, name, kind, n = m.groups()
    repo = f"{owner}/{name}"
    key = (repo, kind, n)
    with _gh_lock:
        hit = _gh_cache.get(key)
        if hit and time.time() - hit[0] < 60:
            return hit[1]
    f = "number,title,state,url,author,labels,assignees,body,comments,updatedAt"
    if kind == "pull":
        d = _gh(["pr", "view", n, "-R", repo, "--json", f + ",isDraft,headRefName,reviewDecision,statusCheckRollup"])
        d["checks"] = _checks(d.pop("statusCheckRollup", None))
        prs = []
    else:
        d = _gh(["issue", "view", n, "-R", repo, "--json", f + ",closedByPullRequestsReferences"])
        nums = [p["number"] for p in d.pop("closedByPullRequestsReferences", []) or []]
        try:
            tl = _gh(["api", f"repos/{repo}/issues/{n}/timeline?per_page=100"])
            for ev in tl or []:
                src = (ev.get("source") or {}).get("issue") or {}
                if ev.get("event") == "cross-referenced" and src.get("pull_request") and \
                        (src.get("repository") or {}).get("full_name", "").lower() == repo.lower() and src["number"] not in nums:
                    nums.append(src["number"])
        except Exception:
            pass
        prs = []
        for pn in nums[-3:]:
            try:
                prs.append(_pr(repo, pn))
            except Exception:
                pass
    runs = []
    if not prs and kind == "issues":
        try:
            runs = _gh(["run", "list", "-R", repo, "-L", "5", "--json", "workflowName,headBranch,status,conclusion,url,createdAt"])
        except Exception:
            runs = []
    d["body"] = (d.get("body") or "")[:1500]
    d["comments"] = [{"by": (c.get("author") or {}).get("login", ""), "at": c.get("createdAt", ""), "body": (c.get("body") or "")[:600]}
                     for c in (d.get("comments") or [])[-3:]]
    d["labels"] = [l.get("name") for l in d.get("labels") or []]
    d["assignees"] = [a.get("login") for a in d.get("assignees") or []]
    d["author"] = (d.get("author") or {}).get("login", "")
    allc = d.get("checks") or [c for p in prs for c in p.get("checks") or []]
    ci = "none" if not allc else "fail" if any(c["state"] == "fail" for c in allc) else \
        "pending" if any(c["state"] == "pending" for c in allc) else "pass"
    out = {"ok": True, "ci": ci, "kind": kind, "repo": repo, "item": d, "prs": prs, "runs": runs,
           "fetched": (datetime.datetime.utcnow() + datetime.timedelta(hours=7)).strftime("%H:%M:%S")}
    with _gh_lock:
        _gh_cache[key] = (time.time(), out)
    return out


# ---------- เปิดแชท Claude Code ที่อัปเดตการ์ดล่าสุด ----------
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _sh(s):
    return "'" + s.replace("'", "'\\''") + "'"


OTTY_CLI = "/Applications/Otty.app/Contents/MacOS/otty-cli"
OTTY_ID = "io.appmakes.otty"


def _otty_pane(sid):
    """หาแท็บ Otty ที่รันแชท Claude Code session นี้อยู่ (ไม่มีหรือ Otty ปิดอยู่ คืน None)"""
    if not os.path.exists(OTTY_CLI):
        return None
    try:
        p = subprocess.run([OTTY_CLI, "pane", "list", "--json", "--timeout", "2000"],
                           capture_output=True, text=True, timeout=5)
        for x in json.loads(p.stdout or "{}").get("data") or []:
            if x.get("agent_session_id") == sid and isinstance(x.get("id"), str):
                return x["id"]
    except Exception:
        pass
    return None


def open_chat(key, force=False):
    c = board.db()
    r = c.execute("SELECT agent, title, chat_session, chat_cwd FROM agent_tasks WHERE task_key=?", (key,)).fetchone()
    if not r:
        return {"ok": False, "error": "ไม่พบงาน"}
    sid, cwd = r["chat_session"] or "", r["chat_cwd"] or ""
    if not sid:
        # agent ใน OpenBot: ไม่มีลิงก์เปิดแชทตรง เปิดแอปให้ก่อน
        subprocess.Popen(["open", "-a", "OpenBot"])
        return {"ok": True, "mode": "openbot"}
    if not UUID_RE.fullmatch(sid) or not os.path.isdir(cwd):
        return {"ok": False, "error": "ข้อมูลแชทที่เก็บไว้ไม่ถูกต้อง หรือโฟลเดอร์งานถูกย้ายไปแล้ว"}
    # 1) ถ้ามีแท็บ Otty ที่รันแชทนี้อยู่แล้ว กระโดดไปแท็บนั้นเลย
    pane = _otty_pane(sid)
    if pane:
        subprocess.run([OTTY_CLI, "pane", "focus", pane, "--timeout", "2000", "-q"], capture_output=True, timeout=5)
        subprocess.Popen(["open", "-b", OTTY_ID])
        return {"ok": True, "mode": "focus"}
    import glob
    tr = glob.glob(os.path.expanduser(f"~/.claude/projects/*/{sid}.jsonl"))
    age = time.time() - max(os.path.getmtime(f) for f in tr) if tr else None
    if age is not None and age < 600 and not force:
        return {"ok": False, "busy": True, "mins": int(age // 60),
                "error": "แชทนี้เพิ่งมีความเคลื่อนไหว อาจยังเปิดอยู่ในหน้าต่างอื่น"}
    cmd = f"claude --resume {sid}"
    # 2) เปิดแท็บใหม่ใน Otty
    if os.path.exists(OTTY_CLI):
        title = (r["title"] or key)[:60]
        for i in range(2):
            p = subprocess.run([OTTY_CLI, "tab", "new", "--cwd", cwd, "--title", title, "--command", cmd,
                                "--timeout", "3000", "-q"], capture_output=True, timeout=8)
            if p.returncode == 0:
                subprocess.Popen(["open", "-b", OTTY_ID])
                return {"ok": True, "mode": "claude", "cmd": cmd}
            if i == 0:  # Otty ยังไม่เปิด: เปิดแอปแล้วลองใหม่
                subprocess.run(["open", "-b", OTTY_ID])
                time.sleep(3)
        return {"ok": False, "error": "เปิดแท็บใน Otty ไม่สำเร็จ"}
    # 3) ไม่มี Otty: ใช้ Terminal แทน
    full = f"cd {_sh(cwd)} && {cmd}"
    script = f'tell application "Terminal"\n activate\n do script "{full.replace(chr(92), chr(92)*2).replace(chr(34), chr(92)+chr(34))}"\nend tell'
    subprocess.Popen(["osascript", "-e", script])
    return {"ok": True, "mode": "claude", "cmd": full}


class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        b = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            # หน้าหลัก = แบบ Pinboard (ผู้ใช้เลือก 21 ธ.ค. 2569)
            self._send(200, open(os.path.join(board.HERE, "pinboard.html"), encoding="utf-8").read(), "text/html; charset=utf-8")
        elif self.path == "/classic":
            self._send(200, board.render_html(live=True), "text/html; charset=utf-8")
        elif self.path == "/api/board":
            self._send(200, json.dumps(board_data(), ensure_ascii=False), "application/json; charset=utf-8")
        elif self.path in ("/proto", "/proto/"):
            self.send_response(302)
            self.send_header("Location", "/proto/index.html")
            self.end_headers()
        elif re.fullmatch(r"/proto/[a-z0-9-]+\.(html|js|css)", self.path):
            f = os.path.join(PROTO, self.path[7:])
            if os.path.isfile(f):
                self._send(200, open(f, encoding="utf-8").read(), CT[f.rsplit(".", 1)[1]])
            else:
                self._send(404, "not found", "text/plain")
        elif self.path.startswith("/api/gh?"):
            try:
                u = parse_qs(urlparse(self.path).query).get("url", [""])[0]
                self._send(200, json.dumps(gh_info(u), ensure_ascii=False), "application/json; charset=utf-8")
            except Exception as e:
                self._send(200, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False), "application/json; charset=utf-8")
        elif self.path == "/health":
            self._send(200, "ok", "text/plain")
        else:
            self._send(404, "not found", "text/plain")

    def do_POST(self):
        if self.path not in ("/api/move", "/api/open-chat"):
            return self._send(404, "not found", "text/plain")
        # กันเว็บอื่นยิงเข้ามา: รับเฉพาะคำขอจากหน้านี้เอง
        origin = self.headers.get("Origin", "")
        if origin and origin not in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"):
            return self._send(403, json.dumps({"ok": False, "error": "origin"}), "application/json")
        try:
            n = int(self.headers.get("Content-Length", "0"))
            d = json.loads(self.rfile.read(n) or b"{}")
            if self.path == "/api/open-chat":
                return self._send(200, json.dumps(open_chat(d.get("key"), d.get("force")), ensure_ascii=False), "application/json; charset=utf-8")
            key, status, msg = d.get("key"), d.get("status"), (d.get("message") or "").strip() or None
            agent = (d.get("agent") or "").strip()[:40]
            if status not in board.STATUSES:
                raise ValueError("สถานะไม่ถูกต้อง")
            c = board.db()
            r = c.execute("SELECT status, agent FROM agent_tasks WHERE task_key=?", (key,)).fetchone()
            if not r:
                raise ValueError("ไม่พบงาน")
            t = board.now()
            c.execute("UPDATE agent_tasks SET status=?, updated_at=?, done_at=?, note=COALESCE(?,note) WHERE task_key=?",
                      (status, t, t if status == "done" else None, msg, key))
            need = d.get("need")
            if need is not None:
                need = need.strip()[:300]
                old = c.execute("SELECT need FROM agent_tasks WHERE task_key=?", (key,)).fetchone()["need"] or ""
                if need != old:
                    c.execute("UPDATE agent_tasks SET need=? WHERE task_key=?", (need or None, key))
                    board.log(c, key, "Junior (หน้าเว็บ)", None, None, f"แก้ 'คุณต้องทำ': {need or '(ลบออก)'}")
            if agent and agent != r["agent"]:
                c.execute("UPDATE agent_tasks SET agent=? WHERE task_key=?", (agent, key))
                board.log(c, key, "Junior (หน้าเว็บ)", None, None, f"มอบหมายให้ {agent} (เดิม {r['agent']})")
            if status != r["status"] or msg:
                board.log(c, key, "Junior (หน้าเว็บ)", r["status"], status, msg)
            c.commit()
            with open(os.path.join(board.HERE, "board.html"), "w", encoding="utf-8") as f:
                f.write(board.render_html())
            self._send(200, json.dumps({"ok": True}), "application/json")
        except Exception as e:
            self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False), "application/json")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"กระดานงานทีม AI: http://127.0.0.1:{PORT}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
