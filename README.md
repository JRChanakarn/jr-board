# กระดานงานทีม AI (SeedWebs)

กระดานรวมงานของ agent ทุกตัว (OpenBot + Claude Code ข้างนอก) ให้ Junior เห็นว่าใครทำอะไร ถึงไหน
ข้อมูลเก็บใน `~/OpenBot/Shared/Data/agent-data.db` ตาราง `agent_tasks` และ `agent_task_events`
**แก้ผ่าน `board.py` เท่านั้น** ห้ามแก้ไฟล์ฐานข้อมูลตรง ห้ามลบหรือย้ายไฟล์ .db

## กติกาสำหรับ Claude Code / agent
- เริ่มงานใหม่ที่ Junior สั่ง: `add` (ถ้ายังไม่มีการ์ด) แล้วตั้งเป็น `in_progress`
- เปิด PR / ส่งให้ตรวจ: `move KEY review -m "PR #..."`
- ต้องรอ Junior ตัดสินใจหรืออนุญาต: `move KEY waiting_owner -m "รออะไร"`
- ติดปัญหา: `move KEY blocked -m "ติดอะไร"`
- เสร็จ: `move KEY done -m "ผลลัพธ์สั้นๆ"`
- ใส่ `--by` เป็นชื่อตัวเอง (เช่น `"Claude Code (jodjam)"`) และ `--agent` เป็นผู้รับผิดชอบ
- `KEY` ตั้งเป็นภาษาอังกฤษตัวเล็กมีขีด เช่น `jodjam-712-device-test` ดูของเดิมก่อนด้วย `list --all` จะได้ไม่ซ้ำ
- ห้ามใส่รหัสผ่าน key หรือ token ลงกระดาน

## คำสั่ง
```bash
B=~/OpenBot/Shared/board/board.py
python3 $B list                     # งานที่ยังไม่เสร็จ
python3 $B list --all --agent Takumi
python3 $B show KEY                 # รายละเอียด + ประวัติ
python3 $B add KEY "ชื่องาน" --agent "Claude Code" --status in_progress \
  --project jodjam --detail "ทำอะไร เพื่ออะไร" --link https://github.com/... --by "Claude Code"
python3 $B move KEY review -m "เปิด PR #123" --by "Claude Code"
python3 $B note KEY "อัปเดตความคืบหน้า" --by "Claude Code"
python3 $B set KEY --detail "..." --link "..."
python3 $B render                   # สร้าง board.html ใหม่ (add/move/note/set ทำให้อัตโนมัติ)
```
สถานะ: `todo` `in_progress` `review` `waiting_owner` `blocked` `done`

## ดูกระดาน
- **หน้าสด:** http://127.0.0.1:8787 (เฉพาะเครื่องนี้) รีเฟรชเองทุก 20 วินาที กดการ์ดแล้วเปลี่ยนสถานะ/จดข้อความได้
  รันเป็นบริการเบื้องหลังผ่าน `~/Library/LaunchAgents/com.seedwebs.aiboard.plist` (เปิดเองตอนเปิดเครื่อง) log อยู่ที่ `server.log`
  ปิด: `launchctl bootout gui/$(id -u)/com.seedwebs.aiboard`
- เปิด `~/OpenBot/Shared/board/board.html` ในเบราว์เซอร์ (อัปเดตทุกครั้งที่มีการแก้) กดการ์ดเพื่อดูรายละเอียดและประวัติ
- ใน OpenBot: หน้า Dashboard "กระดานงานทีม AI" (Kanna ซิงก์ให้)

## ปุ่มเปิดแชท (เพิ่ม 21 ธ.ค. 2569)
- ถ้ารัน board.py จาก Claude Code ข้างนอก (ไม่ใช่ใน OpenBot) กระดานจะจำรหัสแชท (`CLAUDE_CODE_SESSION_ID`) กับโฟลเดอร์ที่รันไว้ที่การ์ดเอง ไม่ต้องทำอะไรเพิ่ม
- หน้าเว็บจะมีปุ่ม "🖥️ เปิดแชท Claude Code" ที่เปิด Terminal แล้วรัน `claude --resume <รหัส>` ในโฟลเดอร์นั้น
- ดังนั้นควรรัน board.py จากโฟลเดอร์โปรเจกต์ที่ทำงานอยู่ และอัปเดตการ์ดจากแชทที่ทำงานนั้นจริง

## การ์ด "รอคุณ" ต้องบอกว่า Junior ต้องทำอะไร (เพิ่ม 21 ธ.ค. 2569)
- ย้ายไป waiting_owner ต้องใส่ `--need "สิ่งที่ Junior ต้องทำ 1 ประโยค"` ไม่งั้น board.py จะไม่ยอม
- ตัวอย่าง: `board.py move KEY waiting_owner -m "ทำไมต้องรอ" --need "พิมพ์ อนุญาต deploy ใน thread งานนี้" --by "ชื่อคุณ"`
- แก้ทีหลังได้ด้วย `board.py set KEY --need "..."`
- ใช้ waiting_owner เฉพาะตอนที่ Junior ต้องลงมือเองจริงๆ ถ้ารอ AI ตัวอื่นให้ใช้ in_progress และใส่ชื่อ AI ที่ทำ ถ้ารองานอื่นจบก่อนให้ใช้ todo แล้วบอกในโน้ตว่ารออะไร
- ถ้าการ์ดเดียวมีทั้งงานที่รอ Junior และงานที่รอคนอื่น ให้แยกเป็น 2 การ์ด
