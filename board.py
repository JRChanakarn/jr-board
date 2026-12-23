#!/usr/bin/env python3
"""กระดานงานทีม AI (SeedWebs) - ใช้ได้ทั้ง agent ใน OpenBot และ Claude Code ข้างนอก

ตัวอย่าง:
  board.py list                      ดูงานทั้งหมดที่ยังไม่เสร็จ
  board.py list --all                รวมงานที่เสร็จแล้ว
  board.py show KEY                  ดูรายละเอียด + ประวัติ
  board.py add KEY "ชื่องาน" --agent Takumi --project SeedWebs.app --status in_progress \
        --detail "รายละเอียด" --link https://... --by "Claude Code"
  board.py move KEY review --by "Claude Code" -m "เปิด PR #123 แล้ว"
  board.py move KEY waiting_owner -m "ทำไมต้องรอ" --need "Junior ต้องทำอะไร (บังคับ)"
  board.py note KEY "ข้อความอัปเดต" --by "Claude Code"
  board.py set KEY --detail "..." --link ... --agent ... --project ... --title ...
  board.py render [--out PATH]       สร้างไฟล์ HTML ของกระดาน (ค่าเริ่มต้น board.html ข้างสคริปต์)

สถานะ: todo, in_progress, review, waiting_owner, blocked, done
"""
import argparse, datetime, html, json, os, sqlite3, sys

DB = os.path.expanduser("~/OpenBot/Shared/Data/agent-data.db")
HERE = os.path.dirname(os.path.abspath(__file__))
STATUSES = ["todo", "in_progress", "review", "waiting_owner", "blocked", "done"]
LABEL = {"todo": "📋 รอเริ่ม", "in_progress": "⚙️ กำลังทำ", "review": "🔍 รอตรวจ",
         "waiting_owner": "⏳ รอคุณ", "blocked": "⛔ ติดปัญหา", "done": "✅ เสร็จ"}


def db():
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    cols = {r[1] for r in c.execute("PRAGMA table_info(agent_tasks)")}
    if cols and "chat_session" not in cols:
        # เก็บรหัสแชท Claude Code ที่อัปเดตการ์ดล่าสุด เพื่อให้หน้าเว็บกดเปิดแชทนั้นต่อได้
        c.execute("ALTER TABLE agent_tasks ADD COLUMN chat_session TEXT")
        c.execute("ALTER TABLE agent_tasks ADD COLUMN chat_cwd TEXT")
        c.commit()
    if cols and "need" not in cols:
        # สิ่งที่ Junior ต้องทำ เมื่อการ์ดอยู่สถานะ "รอคุณ"
        c.execute("ALTER TABLE agent_tasks ADD COLUMN need TEXT")
        c.commit()
    return c


def remember_chat(c, key):
    """ถ้าสั่งจาก Claude Code ข้างนอก (ไม่ใช่ใน OpenBot) จำรหัสแชทกับโฟลเดอร์ไว้ที่การ์ด"""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if sid and os.environ.get("CLAUDE_CODE_ENTRYPOINT", "") != "openbot":
        c.execute("UPDATE agent_tasks SET chat_session=?, chat_cwd=? WHERE task_key=?", (sid, os.getcwd(), key))


def now():
    return datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")


def log(c, key, by, frm, to, msg):
    c.execute("INSERT INTO agent_task_events (task_key,at,by_who,from_status,to_status,message) VALUES (?,?,?,?,?,?)",
              (key, now(), by, frm, to, msg))


def get(c, key):
    r = c.execute("SELECT * FROM agent_tasks WHERE task_key=?", (key,)).fetchone()
    if not r:
        sys.exit(f"ไม่พบงาน {key} (ดูรายชื่อด้วย: board.py list --all)")
    return r


def cmd_list(a):
    c = db()
    q = "SELECT * FROM agent_tasks"
    w, p = [], []
    if not a.all:
        w.append("status!='done'")
    if a.agent:
        w.append("agent=?"); p.append(a.agent)
    if a.status:
        w.append("status=?"); p.append(a.status)
    if w:
        q += " WHERE " + " AND ".join(w)
    q += " ORDER BY status, updated_at DESC"
    for r in c.execute(q, p):
        print(f"[{r['status']:<13}] {r['task_key']:<32} {r['agent']:<14} {r['title']}")


def cmd_show(a):
    c = db(); r = get(c, a.key)
    for k in r.keys():
        if r[k] not in (None, ""):
            print(f"{k}: {r[k]}")
    print("\nประวัติ:")
    for e in c.execute("SELECT * FROM agent_task_events WHERE task_key=? ORDER BY at", (a.key,)):
        st = f"{e['from_status'] or ''}→{e['to_status']}" if e['to_status'] else ""
        print(f"  {e['at']}  {e['by_who'] or ''}  {st}  {e['message'] or ''}")


def cmd_add(a):
    if a.status not in STATUSES:
        sys.exit(f"สถานะต้องเป็น: {', '.join(STATUSES)}")
    if a.status == "waiting_owner" and not a.need:
        sys.exit(NEED_MSG)
    c = db(); t = now()
    c.execute("""INSERT INTO agent_tasks (task_key,title,agent,status,project,note,detail,link,source,created_at,updated_at,done_at)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                 ON CONFLICT(task_key) DO UPDATE SET title=excluded.title, agent=excluded.agent, status=excluded.status,
                 project=COALESCE(excluded.project,project), note=COALESCE(excluded.note,note),
                 detail=COALESCE(excluded.detail,detail), link=COALESCE(excluded.link,link), updated_at=excluded.updated_at""",
              (a.key, a.title, a.agent, a.status, a.project, a.note, a.detail, a.link, a.by, t, t,
               t if a.status == "done" else None))
    if a.need:
        c.execute("UPDATE agent_tasks SET need=? WHERE task_key=?", (a.need, a.key))
    log(c, a.key, a.by, None, a.status, "สร้างงาน" + (f" / รอคุณ: {a.need}" if a.need else ""))
    remember_chat(c, a.key)
    c.commit(); print(f"เพิ่ม {a.key} แล้ว")


def cmd_move(a):
    if a.status not in STATUSES:
        sys.exit(f"สถานะต้องเป็น: {', '.join(STATUSES)}")
    c = db(); r = get(c, a.key); t = now()
    if a.status == "waiting_owner" and not (a.need or (r["status"] == "waiting_owner" and r["need"])):
        sys.exit(NEED_MSG)
    c.execute("UPDATE agent_tasks SET status=?, updated_at=?, done_at=?, note=COALESCE(?,note) WHERE task_key=?",
              (a.status, t, t if a.status == "done" else None, a.message, a.key))
    if a.need:
        c.execute("UPDATE agent_tasks SET need=? WHERE task_key=?", (a.need, a.key))
    log(c, a.key, a.by, r["status"], a.status, " / ".join(x for x in (a.message, f"รอคุณ: {a.need}" if a.need else "") if x) or None)
    remember_chat(c, a.key)
    c.commit(); print(f"{a.key}: {r['status']} → {a.status}")


def cmd_note(a):
    c = db(); get(c, a.key)
    c.execute("UPDATE agent_tasks SET note=?, updated_at=? WHERE task_key=?", (a.message, now(), a.key))
    log(c, a.key, a.by, None, None, a.message)
    remember_chat(c, a.key)
    c.commit(); print("บันทึกแล้ว")


def cmd_set(a):
    c = db(); get(c, a.key)
    fields = {k: getattr(a, k) for k in ("title", "agent", "project", "detail", "link", "need") if getattr(a, k) is not None}
    if not fields:
        sys.exit("ไม่มีอะไรให้แก้")
    sets = ", ".join(f"{k}=?" for k in fields) + ", updated_at=?"
    c.execute(f"UPDATE agent_tasks SET {sets} WHERE task_key=?", (*fields.values(), now(), a.key))
    log(c, a.key, a.by, None, None, "แก้ " + ", ".join(fields) + (f" / รอคุณ: {a.need}" if a.need else ""))
    remember_chat(c, a.key)
    c.commit(); print("แก้แล้ว")


NEED_MSG = ('ย้ายไป waiting_owner ต้องบอกด้วยว่า Junior ต้องทำอะไร: --need "สิ่งที่ต้องทำ 1 ประโยค ขึ้นต้นด้วยคำกริยา" '
            'เช่น --need "พิมพ์ อนุญาต deploy ใน thread งานนี้" หรือ --need "เลือกว่าจะลด 1,000 ทุกรุ่นหรือเฉพาะ 572 รุ่น"')


def th_time(s):
    if not s:
        return ""
    d = datetime.datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S") + datetime.timedelta(hours=7)
    return d.strftime("%d/%m %H:%M")


LIVE_JS = """
const opts=Object.entries(L).map(([k,v])=>`<option value="${k}">${v}</option>`).join('');
const _open=open_;
open_=function(k){_open(k);const t=T[k];md.insertAdjacentHTML('beforeend',`<div class="ed"><b>อัปเดตงานนี้</b>
<div class="edrow"><select id="st">${opts}</select><input id="msg" placeholder="ข้อความสั้นๆ (ไม่ใส่ก็ได้)"><button id="sv">บันทึก</button></div><div id="res" class="sub"></div></div>`);
 document.getElementById('st').value=t.status;
 document.getElementById('sv').onclick=async()=>{const r=await fetch('/api/move',{method:'POST',headers:{'Content-Type':'application/json'},
  body:JSON.stringify({key:k,status:document.getElementById('st').value,message:document.getElementById('msg').value})});
  const j=await r.json();document.getElementById('res').textContent=j.ok?'บันทึกแล้ว กำลังโหลดใหม่…':('ไม่สำเร็จ: '+j.error);if(j.ok)setTimeout(()=>location.reload(),500);};
};
document.querySelectorAll('.card').forEach(b=>b.onclick=()=>open_(b.dataset.k));
setInterval(()=>{if(!ov.classList.contains('show')&&document.activeElement.id!=='q')location.reload()},20000);
"""
LIVE_CSS = """.ed{margin-top:16px;padding:12px 14px;border:1px solid var(--line);border-radius:10px;background:rgba(56,189,248,.06)}
.edrow{display:flex;gap:8px;margin-top:8px;flex-wrap:wrap}
.edrow select,.edrow input,.edrow button{font:inherit;font-size:13.5px;padding:7px 10px;border-radius:8px;border:1px solid var(--line);background:var(--bg);color:inherit}
.edrow input{flex:1;min-width:160px}
.edrow button{background:var(--acc);color:#04121c;border:0;font-weight:700;padding:7px 18px;cursor:pointer}"""


def render_html(live=False):
    c = db()
    tasks = [dict(r) for r in c.execute("SELECT * FROM agent_tasks ORDER BY updated_at DESC")]
    events = {}
    for e in c.execute("SELECT * FROM agent_task_events ORDER BY at"):
        events.setdefault(e["task_key"], []).append(
            {"at": th_time(e["at"]), "by": e["by_who"] or "", "from": e["from_status"] or "",
             "to": e["to_status"] or "", "msg": e["message"] or ""})
    for t in tasks:
        t["events"] = events.get(t["task_key"], [])
        t["updated_th"] = th_time(t["updated_at"])
    agents = []
    ap = os.path.join(HERE, "agents-status.json")
    if os.path.exists(ap):
        try:
            agents = json.load(open(ap, encoding="utf-8"))
        except Exception:
            agents = []
    stamp = (datetime.datetime.utcnow() + datetime.timedelta(hours=7)).strftime("%d/%m/%Y %H:%M")
    cols = [s for s in STATUSES if s != "blocked" or any(t["status"] == "blocked" for t in tasks)]

    def esc(x):
        return html.escape(str(x or ""))

    COLOR = {"todo": "#94a3b8", "in_progress": "#22d3ee", "review": "#c084fc",
             "waiting_owner": "#fb7185", "blocked": "#fbbf24", "done": "#4ade80"}

    def hue(name):
        return sum(ord(ch) for ch in str(name)) * 47 % 360

    def avatar(name, size=22):
        n = str(name or "?").strip()
        ini = "?" if n.startswith("ยังไม่") else n[:1].upper()
        bg = "#334155" if n.startswith("ยังไม่") else f"radial-gradient(circle at 30% 30%,hsl({hue(n)} 90% 65%),hsl({hue(n)} 75% 32%))"
        return (f'<span class="av" style="width:{size}px;height:{size}px;font-size:{max(10, size // 2 - 1)}px;background:{bg}">'
                f'{esc(ini)}</span>')

    board = []
    for s in cols:
        items = [t for t in tasks if t["status"] == s]
        cards = "".join(
            f'<button class="card{" owner" if s == "waiting_owner" else ""}" data-k="{esc(t["task_key"])}">'
            + (f'<span class="tag">{esc(t["project"])}</span>' if t["project"] else "")
            + f'<b>{esc(t["title"])}</b>'
            + (f'<div class="note">{esc(t["note"])}</div>' if t["note"] else "")
            + f'<div class="foot">{avatar(t["agent"])}<span class="who">{esc(t["agent"])}</span>'
            f'<span class="upd">{esc(t["updated_th"])}</span></div></button>' for t in items)
        board.append(f'<section class="col {s}" style="--c:{COLOR[s]}"><h3><span class="cd"></span>{LABEL[s]}'
                     f'<span class="n">{len(items)}</span></h3>'
                     f'{cards or "<div class=empty>ว่าง</div>"}</section>')
    agent_html = "".join(
        f'<div class="ag{" on" if a.get("working") else ""}"><span class="orb">{avatar(a.get("name"), 34)}</span>'
        f'<div><div class="agn">{esc(a.get("name"))}</div><div class="agl"><span class="dot"></span>{esc(a.get("label"))}</div></div></div>'
        for a in agents)
    people = {}
    for t in tasks:
        p = people.setdefault(t["agent"], {s: 0 for s in STATUSES})
        p[t["status"]] += 1
    rows = "".join(
        f'<tr><td><span class="pn">{avatar(n, 24)}{esc(n)}</span></td><td>{v["todo"]}</td><td>{v["in_progress"]}</td><td>{v["review"]}</td>'
        f'<td>{v["waiting_owner"]}</td><td>{v["done"]}</td></tr>' for n, v in sorted(people.items()))
    cnt = {s: sum(1 for t in tasks if t["status"] == s) for s in STATUSES}
    total = max(1, len(tasks))
    CIRC = 138.23

    def ring(k):
        off = CIRC * (1 - cnt[k] / total)
        return (f'<svg class="ring" viewBox="0 0 54 54"><circle class="bg" cx="27" cy="27" r="22"/>'
                f'<circle class="fg" cx="27" cy="27" r="22" stroke-dasharray="{CIRC}" stroke-dashoffset="{off:.1f}"/></svg>')
    stats = "".join(
        f'<div class="st" style="--c:{COLOR[k]}">{ring(k)}<div><div class="sv">{cnt[k]}</div><div class="sl">{LABEL[k]}</div></div></div>'
        for k in ("in_progress", "review", "waiting_owner", "todo", "done"))
    data = json.dumps({t["task_key"]: t for t in tasks}, ensure_ascii=False).replace("</", "<\\/")
    labels = json.dumps(LABEL, ensure_ascii=False)
    colors = json.dumps(COLOR)
    fav = "data:image/svg+xml," + "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='6' fill='%2302030a'/%3E%3Cpolygon points='16,3 28,10 28,22 16,29 4,22 4,10' fill='none' stroke='%2322d3ee' stroke-width='2'/%3E%3Ctext x='16' y='20.5' font-size='10' text-anchor='middle' fill='%23f0abfc' font-family='Menlo' font-weight='700'%3EAI%3C/text%3E%3C/svg%3E"

    stats = "".join(
        f'<div class="st" style="--c:{COLOR[k]}"><div class="sv">{cnt[k]}</div><div class="sl">{LABEL[k]}</div></div>'
        for k in ("waiting_owner", "in_progress", "review", "todo", "done"))
    waiting = [t for t in tasks if t["status"] in ("waiting_owner", "blocked")]
    wait_html = ("".join(
        f'<button class="wi card" data-k="{esc(t["task_key"])}" style="--c:{COLOR[t["status"]]}"><b>{esc(t["title"])}</b>'
        f'<span>{esc(t["note"])}</span></button>' for t in waiting))
    names = sorted({t["agent"] for t in tasks})
    chips = '<button class="chip on" data-a="">ทั้งหมด</button>' + "".join(
        f'<button class="chip" data-a="{esc(n)}">{esc(n)}</button>' for n in names)

    CLEAN_CSS = """
:root{color-scheme:dark;--bg:#0b0f17;--panel:#121826;--card:#182032;--line:#253048;--fg:#e8edf6;--mut:#93a0b8;--acc:#38bdf8}
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,"SF Pro Text","Noto Sans Thai",sans-serif;font-size:14px;color:var(--fg);background:var(--bg)}
.wrap{padding:22px 26px 50px;max-width:1600px;margin:0 auto}
header{display:flex;align-items:center;gap:14px;margin-bottom:18px;flex-wrap:wrap}
.logo{width:40px;height:40px;border-radius:10px;display:grid;place-items:center;font-weight:800;color:#fff;background:linear-gradient(135deg,#0ea5e9,#8b5cf6)}
h1{margin:0;font-size:21px}
.sub{color:var(--mut);font-size:12.5px;margin-top:2px}
.live{margin-left:auto;display:flex;align-items:center;gap:7px;font-size:12.5px;color:var(--mut);background:var(--panel);border:1px solid var(--line);padding:6px 12px;border-radius:999px}
.pulse{width:8px;height:8px;border-radius:50%;background:#22c55e}
.stats{display:grid;grid-template-columns:repeat(5,1fr);gap:10px}
.st{background:var(--panel);border:1px solid var(--line);border-left:4px solid var(--c);border-radius:10px;padding:12px 16px}
.sv{font-size:28px;font-weight:800;color:var(--c);line-height:1.1}.sl{font-size:13px;color:var(--mut);margin-top:2px}
.wait{margin-top:16px;background:rgba(251,113,133,.08);border:1px solid rgba(251,113,133,.4);border-radius:12px;padding:12px 14px}
.wait h2{margin:0 0 10px;color:#fda4af}
.wlist{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:8px}
.wi{margin:0!important}
.wi span{display:block;color:var(--mut);font-size:12.5px;margin-top:3px}
h2{font-size:15px;margin:26px 0 10px;font-weight:700;display:flex;align-items:center;gap:8px}
.tools{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:12px}
.chip{font:inherit;font-size:13px;color:var(--fg);background:var(--panel);border:1px solid var(--line);border-radius:999px;padding:5px 12px;cursor:pointer}
.chip.on{background:var(--acc);border-color:var(--acc);color:#04121c;font-weight:700}
#q{margin-left:auto;font:inherit;font-size:13px;color:var(--fg);background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:6px 10px;width:220px}
.agents{display:flex;flex-wrap:wrap;gap:8px}
.ag{display:flex;align-items:center;gap:9px;background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:7px 12px 7px 8px}
.ag.on{border-color:rgba(34,197,94,.5)}
.agn{font-weight:700;font-size:13.5px}.agl{font-size:12px;color:var(--mut)}
.dot{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:5px;background:#4b5563}
.on .dot{background:#22c55e}
.orb{display:contents}
.av{display:inline-grid;place-items:center;border-radius:50%;color:#fff;font-weight:700;flex:none}
.board{display:grid;grid-template-columns:repeat(var(--cols),minmax(230px,1fr));gap:12px;align-items:start;overflow-x:auto}
.col{background:var(--panel);border:1px solid var(--line);border-top:3px solid var(--c);border-radius:12px;padding:10px;min-height:140px}
.col h3{display:flex;align-items:center;gap:8px;margin:2px 4px 10px;font-size:14.5px}
.cd{display:none}
.n{margin-left:auto;font-size:12.5px;font-weight:700;color:var(--c);background:rgba(255,255,255,.05);border-radius:999px;padding:1px 9px}
.card{display:block;width:100%;text-align:left;font:inherit;color:inherit;cursor:pointer;background:var(--card);border:1px solid var(--line);border-left:3px solid var(--c);border-radius:9px;padding:11px 12px;margin-bottom:8px;line-height:1.5;transition:border-color .15s,background .15s}
.card:hover{border-color:var(--c);background:#1d2740}
.card b{display:block;font-size:14px;margin:5px 0 3px}
.tag{display:inline-block;font-size:11.5px;padding:1px 8px;border-radius:5px;background:rgba(255,255,255,.07);color:var(--mut)}
.note{color:var(--mut);font-size:12.5px;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.foot{display:flex;align-items:center;gap:7px;margin-top:9px}
.who{font-weight:600;font-size:12.5px}.upd{margin-left:auto;font-size:11.5px;color:var(--mut)}
.col.done .card{opacity:.7}
.empty{color:var(--mut);font-size:13px;text-align:center;padding:24px 0;border:1px dashed var(--line);border-radius:9px}
.hide{display:none!important}
.tbl{background:var(--panel);border:1px solid var(--line);border-radius:12px;overflow:hidden}
table{border-collapse:collapse;width:100%;font-size:13.5px}
td,th{padding:9px 14px;border-bottom:1px solid var(--line);text-align:left}
th{color:var(--mut);font-weight:600;font-size:12.5px}td+td,th+th{text-align:center}
tr:last-child td{border-bottom:0}
.pn{display:inline-flex;align-items:center;gap:9px;font-weight:600}
#ov{display:none;position:fixed;inset:0;background:rgba(0,0,0,.6);align-items:flex-start;justify-content:center;padding:50px 12px;overflow:auto;z-index:9}
#ov.show{display:flex}
#md{background:var(--panel);border:1px solid var(--line);border-radius:14px;max-width:620px;width:100%;padding:22px 24px;font-size:14px;line-height:1.6}
#md h4{margin:0 0 8px;font-size:19px}
#md .x{float:right;cursor:pointer;background:none;border:0;color:var(--mut);font-size:20px}
.pill{display:inline-block;font-size:13px;padding:2px 10px;border-radius:999px;color:var(--c);background:color-mix(in srgb,var(--c) 15%,transparent)}
#md dl{display:grid;grid-template-columns:100px 1fr;gap:7px 12px;margin:16px 0}
#md dt{color:var(--mut)}#md dd{margin:0;white-space:pre-wrap;word-break:break-word}
#md a{color:var(--acc)}
.evh{font-weight:700;margin-bottom:6px}
.ev{border-left:2px solid var(--line);padding:3px 0 9px 12px;font-size:13px}
.ev b{color:var(--acc);font-weight:600}
@media(max-width:900px){.stats{grid-template-columns:repeat(2,1fr)}.board{grid-template-columns:1fr}#q{margin-left:0;width:100%}}
"""

    FX_JS = """
(()=>{const q=document.getElementById('q');let who=localStorage.getItem('bw')||'';
const ap=()=>{const s=(q.value||'').toLowerCase();
 document.querySelectorAll('.chip').forEach(c=>c.classList.toggle('on',c.dataset.a===who));
 document.querySelectorAll('.board .card').forEach(c=>{const t=T[c.dataset.k]||{};const ok=(!who||t.agent===who)&&(!s||(t.title+' '+(t.note||'')+' '+(t.project||'')+' '+t.agent).toLowerCase().includes(s));c.classList.toggle('hide',!ok)});
 document.querySelectorAll('.col').forEach(col=>{const n=col.querySelectorAll('.card:not(.hide)').length;col.querySelector('.n').textContent=n});};
document.querySelectorAll('.chip').forEach(c=>c.onclick=()=>{who=c.dataset.a;localStorage.setItem('bw',who);ap()});
q.value=sessionStorage.getItem('bq')||'';q.oninput=()=>{sessionStorage.setItem('bq',q.value);ap()};
if(!document.querySelector(`.chip[data-a="${CSS.escape(who)}"]`))who='';ap();})();
"""
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>JR Board</title><link rel="icon" href="{fav}"><style>
{CLEAN_CSS}
{LIVE_CSS if live else ''}
</style></head><body>
<div class="wrap">
<header><div class="logo">AI</div><div><h1>JR Board</h1><div class="sub">กระดานงานทีม AI · อัปเดต {stamp} · กดการ์ดเพื่อดูรายละเอียด</div></div>
{'<div class="live"><span class="pulse"></span>อัปเดตเองทุก 20 วิ</div>' if live else ''}</header>
<div class="stats">{stats}</div>
{('<div class="wait"><h2>⏳ รอคุณตัดสินใจ (' + str(len(waiting)) + ')</h2><div class="wlist">' + wait_html + '</div></div>') if waiting else ''}
{('<h2>🤖 ทีม AI ตอนนี้</h2><div class="agents">' + agent_html + '</div>') if agents else ''}
<h2>📌 กระดานงาน</h2>
<div class="tools">{chips}<input id="q" placeholder="🔍 ค้นหางาน…"></div>
<div class="board" style="--cols:{len(cols)}">{''.join(board)}</div>
<h2>👥 นับงานตามคน</h2><div class="tbl"><table><tr><th>ใคร</th><th>รอเริ่ม</th><th>กำลังทำ</th><th>รอตรวจ</th><th>รอคุณ</th><th>เสร็จ</th></tr>{rows}</table></div>
</div>
<div id="ov"><div id="md"></div></div>
<script>
const T={data},L={labels},C={colors};
const e=s=>String(s??'').replace(/[&<>"]/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[c]));
const ov=document.getElementById('ov'),md=document.getElementById('md');
function open_(k){{const t=T[k];if(!t)return;
 const link=t.link?(/^https?:/.test(t.link)?`<a href="${{e(t.link)}}" target="_blank" rel="noopener">${{e(t.link)}}</a>`:e(t.link)):'';
 const row=(a,b)=>b?`<dt>${{a}}</dt><dd>${{b}}</dd>`:'';
 const ev=(t.events||[]).map(x=>`<div class="ev"><b>${{e(x.at)}}</b> ${{e(x.by)}} ${{x.to?e((L[x.from]||x.from||'')+' → '+(L[x.to]||x.to)):''}}<br>${{e(x.msg)}}</div>`).join('')||'<div class="sub">ยังไม่มีประวัติ</div>';
 md.innerHTML=`<button class="x" onclick="ov.classList.remove('show')">✕</button><h4>${{e(t.title)}}</h4><span class="pill" style="--c:${{C[t.status]||'#38bdf8'}}">${{e(L[t.status]||t.status)}}</span>
 <dl>${{row('ผู้รับผิดชอบ',e(t.agent))}}${{row('โปรเจกต์',e(t.project))}}${{row('รายละเอียด',e(t.detail))}}${{row('ล่าสุด',e(t.note))}}${{row('ลิงก์',link)}}${{row('ที่มา',e(t.source))}}${{row('อัปเดต',e(t.updated_th))}}${{row('รหัสงาน',e(t.task_key))}}</dl>
 <div class="evh">ประวัติ</div>${{ev}}`;ov.classList.add('show');}}
document.querySelectorAll('.card').forEach(b=>b.onclick=()=>open_(b.dataset.k));
ov.onclick=ev=>{{if(ev.target===ov)ov.classList.remove('show')}};
document.addEventListener('keydown',ev=>{{if(ev.key==='Escape')ov.classList.remove('show')}});
{FX_JS}
{LIVE_JS if live else ''}
</script></body></html>"""


def cmd_render(a):
    out = a.out or os.path.join(HERE, "board.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(render_html())
    print(out)


def main():
    p = argparse.ArgumentParser(description="กระดานงานทีม AI")
    sp = p.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("list"); s.add_argument("--all", action="store_true"); s.add_argument("--agent"); s.add_argument("--status"); s.set_defaults(f=cmd_list)
    s = sp.add_parser("show"); s.add_argument("key"); s.set_defaults(f=cmd_show)
    s = sp.add_parser("add"); s.add_argument("key"); s.add_argument("title")
    s.add_argument("--agent", default="ยังไม่มอบหมาย"); s.add_argument("--status", default="todo")
    for o in ("project", "note", "detail", "link", "need"):
        s.add_argument("--" + o)
    s.add_argument("--by", default="Claude Code"); s.set_defaults(f=cmd_add)
    s = sp.add_parser("move"); s.add_argument("key"); s.add_argument("status"); s.add_argument("-m", "--message"); s.add_argument("--need", help="ถ้าย้ายไป waiting_owner ต้องใส่: Junior ต้องทำอะไร"); s.add_argument("--by", default="Claude Code"); s.set_defaults(f=cmd_move)
    s = sp.add_parser("note"); s.add_argument("key"); s.add_argument("message"); s.add_argument("--by", default="Claude Code"); s.set_defaults(f=cmd_note)
    s = sp.add_parser("set"); s.add_argument("key")
    for o in ("title", "agent", "project", "detail", "link", "need"):
        s.add_argument("--" + o)
    s.add_argument("--by", default="Claude Code"); s.set_defaults(f=cmd_set)
    s = sp.add_parser("render"); s.add_argument("--out"); s.set_defaults(f=cmd_render)
    a = p.parse_args(); a.f(a)
    if a.cmd in ("add", "move", "note", "set"):
        cmd_render(argparse.Namespace(out=None))


if __name__ == "__main__":
    main()
