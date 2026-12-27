import os, re, csv, json, html, math, time, random, asyncio, hashlib
from io import BytesIO, StringIO
from collections import deque, Counter
from aiohttp import web, ClientSession, FormData
import qrcode
from PIL import Image, ImageDraw, ImageFont

env = lambda k: os.environ.get(k, "").strip()
TOKEN = os.environ["BOT_TOKEN"].strip()
API = f"https://api.telegram.org/bot{TOKEN}/"
URL, OWNER = env("RENDER_EXTERNAL_URL"), env("OWNER_ID")
DB_URL, DB_KEY = env("UPSTASH_REDIS_REST_URL").rstrip("/"), env("UPSTASH_REDIS_REST_TOKEN")
SECRET = hashlib.sha256(TOKEN.encode()).hexdigest()
BRAND, HANDLE = "USER INFO • ID BOT", "@userinfoxid1bot"
START, ME, users, stats, feed = time.time(), {}, set(), Counter(), deque(maxlen=12)
mem, history, locks, tasks, LAST = {}, {}, {}, set(), {}
http = None

async def api(method, file=None, **p):
    if file:
        body = FormData()
        for k, v in p.items():
            body.add_field(k, json.dumps(v) if isinstance(v, dict) else str(v))
        body.add_field(file[0], file[2], filename=file[1])
        kw = {"data": body}
    else:
        kw = {"json": p}
    async with http.post(API + method, **kw) as r:
        d = await r.json()
    if not d["ok"]:
        LAST["error"] = d.get("description")
        print(method, d.get("description"))
    return d.get("result")

async def db(cmd, key, *a):
    a = [str(x) for x in a]
    if DB_URL:
        try:
            async with http.post(DB_URL, json=[cmd, key, *a], headers={"Authorization": f"Bearer {DB_KEY}"}) as r:
                d = await r.json()
            if "error" not in d: return d.get("result")
            print("database:", d["error"])
        except Exception as ex:
            print("database:", type(ex).__name__)
    box = mem.setdefault(key, {})  # memory fallback so a bad database never silences the bot
    if cmd == "HSET": box[a[0]] = a[1]
    elif cmd == "HGET": return box.get(a[0])
    elif cmd == "HDEL": box.pop(a[0], None)
    elif cmd == "HGETALL": return [x for kv in box.items() for x in kv]
    elif cmd == "SADD": box[a[0]] = 1
    elif cmd == "SMEMBERS": return list(box)

e = lambda v: html.escape(str(v))
code = lambda v: f"<code>{e(v)}</code>"
name = lambda u: " ".join(filter(None, [u.get("first_name"), u.get("last_name")])) or u.get("title") or "—"
at = lambda u: "@" + u["username"] if u.get("username") else "—"
btn = lambda t, d, style=None: {"text": t, "callback_data": d, **({"style": style} if style else {})}
kb = lambda *rows: {"inline_keyboard": list(rows)}
copy = lambda i: {"text": "📋 Copy ID", "style": "success", "copy_text": {"text": str(i)}}
HOME = btn("🏠 My ID", "home")
BACK = kb([HOME])

def panel(title, body):
    return f"<b>{title}</b>\n<blockquote>{body}</blockquote>\n🀄 {BRAND} {HANDLE}"

# ---------- one clean screen: send the new bubble, then remove the old one ----------
async def drop(chat, mid):
    if mid: await api("deleteMessage", chat_id=chat, message_id=int(mid))

async def replace(chat, slot, method="sendMessage", **p):
    msg = await api(method, chat_id=chat, **p)
    if msg:
        old = await db("HGET", slot, chat)
        await db("HSET", slot, chat, msg["message_id"])
        await drop(chat, old)
    return msg

def screen(chat, text, markup=None):
    extra = {"reply_markup": markup} if markup else {}
    return replace(chat, "screen", text=text, parse_mode="HTML", **extra)

# ---------- picker ----------
def pick_user(text, rid, is_bot, qty=1):
    return {"text": text, "request_users": {"request_id": rid, "user_is_bot": is_bot,
            "max_quantity": qty, "request_name": True, "request_username": True}}

def pick_chat(text, rid, channel, forum=None, mine=False):
    r = {"request_id": rid, "chat_is_channel": channel, "request_title": True, "request_username": True}
    if forum is not None: r["chat_is_forum"] = forum
    if mine: r["chat_is_created"] = True
    return {"text": text, "request_chat": r}

CAT = {1: "👤 User", 2: "🤖 Bot", 3: "👥 Group", 4: "📢 Channel", 5: "💬 Forum",
       6: "👑 My Group", 7: "👑 My Channel", 8: "👑 My Forum"}
PICKER = {"resize_keyboard": True, "is_persistent": True, "keyboard": [
    [pick_user(CAT[1], 1, False, 10), {"text": "🙋 My ID"}, pick_user(CAT[2], 2, True)],
    [pick_chat(CAT[3], 3, False), pick_chat(CAT[4], 4, True), pick_chat(CAT[5], 5, False, True)],
    [pick_chat("👥 My Group", 6, False, mine=True), pick_chat("📢 My Channel", 7, True, mine=True),
     pick_chat("💬 My Forum", 8, False, True, True)]]}

async def picker(chat):
    ok = await replace(chat, "anchor", text=f"🀄 <b>{BRAND}</b>\n👇 Tap a button below to pick and get its ID",
                       parse_mode="HTML", reply_markup=PICKER)
    if not ok: await screen(chat, f"⚠️ Picker failed: {e(LAST.get('error'))}", BACK)

# ---------- views ----------
def era(i):
    for limit, years in ((10**8, "2013-2015"), (4 * 10**8, "2016-2017"), (8 * 10**8, "2018-2019"),
                         (22 * 10**8, "2019-2021"), (59 * 10**8, "2021-2022"), (7 * 10**9, "2023"), (8 * 10**9, "2024")):
        if i < limit: return years
    return "2025 or later"

def card(u, more=()):
    rows = [f"🆔 ID  {code(u['id'])}", f"🔗 Username  {e(at(u))}",
            f"🌐 Language  {e(u.get('language_code', '—').upper())}",
            f"👑 Premium  {'Yes' if u.get('is_premium') else 'No'}", *more,
            f"📅 Joined  ≈ {era(u['id'])} (rough guess)"]
    return panel(f"💎 {e(name(u))}", "\n".join(rows))

async def home(chat, u):
    c = await api("getChat", chat_id=u["id"]) or {}
    ph = await api("getUserProfilePhotos", user_id=u["id"], limit=1) or {}
    more = [f"🖼 Photos  {ph.get('total_count', 0)}"]
    if c.get("bio"): more.append(f"📝 Bio  {e(c['bio'])}")
    b = c.get("birthdate")
    if b: more.append("🎂 Birthday  " + "/".join(str(b[k]) for k in ("day", "month", "year") if k in b))
    if len(c.get("active_usernames", [])) > 1:
        more.append("🔗 All usernames  " + e(", ".join("@" + x for x in c["active_usernames"])))
    if c.get("personal_chat"):
        more.append(f"📢 Personal channel  {code(c['personal_chat']['id'])}")
    second = [btn("🐉 TCARD", "tcard", "danger")]
    if ME.get("supports_inline_queries"):  # Telegram refuses this button when inline mode is off
        second.append({"text": "🚀 Share", "switch_inline_query": ""})
    await screen(chat, card(u, more), kb([copy(u["id"])], second,
        [btn("🎯 Picker", "picker"), {"text": "➕ Add to group", "url": f"https://t.me/{ME['username']}?startgroup=true"}]))

def kind(c):
    if c.get("is_bot"): return "🤖 Bot"
    if c.get("type") == "channel": return "📢 Channel"
    if c.get("is_forum"): return "💬 Forum"
    if c.get("type") in ("group", "supergroup"): return "👥 Group"
    return "👤 User"

async def show(chat, uid, title, items):
    for i, o in items:
        history.setdefault(uid, {})[i] = (name(o), at(o))
    body = "\n\n".join(f"🏷 {e(name(o))}\n🆔 {code(i)}\n🔗 {e(at(o))}" for i, o in items)
    if len(items) == 1:
        first = [copy(items[0][0]), btn("⭐ Save", f"save:{items[0][0]}")]
    else:
        first = [{"text": "📋 Copy all IDs", "style": "success",
                  "copy_text": {"text": "\n".join(str(i) for i, _ in items)}}]
    await screen(chat, panel(title, body), kb(first, [HOME]))

async def saved(uid):
    r = await db("HGETALL", f"saved:{uid}") or []
    return dict(zip(r[::2], r[1::2]))

async def saved_view(chat, uid):
    rows = "\n".join(f"⭐ {e(k)}  {code(v)}" for k, v in (await saved(uid)).items())
    await screen(chat, panel("📒 Saved IDs", rows or "Nothing yet. Tap ⭐ Save on a result."), BACK)

# ---------- TCARD ----------
GOLD, CREAM, INK = "#e8c170", "#fbf1dc", "#2a0a0c"

def blossom(d, x, y, r):
    for k in range(5):
        a = math.radians(72 * k - 90)
        px, py, s = x + r * .75 * math.cos(a), y + r * .75 * math.sin(a), r * .6
        d.ellipse((px - s, py - s, px + s, py + s), fill="#ffb7c5")
    d.ellipse((x - r * .35, y - r * .35, x + r * .35, y + r * .35), fill="#d4145a")

def tcard(u):
    img = Image.new("RGB", (1000, 600))
    d = ImageDraw.Draw(img)
    for y in range(600):
        t = y / 600
        d.line([(0, y), (1000, y)], fill=(int(150 - 90 * t), int(22 - 12 * t), int(28 - 12 * t)))
    d.ellipse((640, 45, 860, 265), fill="#f3d38b")
    d.polygon([(0, 600), (0, 490), (130, 400), (250, 490), (400, 390), (560, 510), (700, 440), (1000, 540), (1000, 600)], fill="#3a0d12")
    d.polygon([(0, 600), (0, 555), (220, 490), (420, 565), (640, 515), (820, 565), (1000, 510), (1000, 600)], fill="#24070b")
    rnd = random.Random(u["id"])
    for branch in ([(1000, 45), (905, 100), (825, 92), (745, 150), (690, 142)],
                   [(905, 100), (885, 185), (830, 225)], [(825, 92), (785, 50), (715, 55)]):
        d.line(branch, fill="#1c0506", width=10, joint="curve")
        for x, y in branch[1:]:
            for _ in range(3):
                blossom(d, x + rnd.randint(-32, 32), y + rnd.randint(-26, 26), rnd.randint(11, 18))
    for _ in range(14):
        x, y = rnd.randint(450, 960), rnd.randint(220, 310)
        d.ellipse((x, y, x + 9, y + 6), fill="#ffb7c5")
    d.line([(575, 32), (575, 70)], fill=GOLD, width=3)
    d.ellipse((530, 78, 620, 160), fill="#e0342f", outline=GOLD, width=3)
    d.ellipse((555, 78, 595, 160), outline=GOLD, width=2)
    d.rectangle((553, 68, 597, 82), fill=GOLD)
    d.rectangle((553, 156, 597, 170), fill=GOLD)
    d.line([(575, 170), (575, 205)], fill="#f3d38b", width=7)
    d.rectangle((18, 18, 982, 582), outline=GOLD, width=4)
    d.rectangle((32, 32, 968, 568), outline=GOLD, width=2)
    for x, sx in ((32, 1), (968, -1)):
        for y, sy in ((32, 1), (568, -1)):
            d.line([(x + sx * a, y + sy * b) for a, b in ((48, 13), (13, 13), (13, 48), (33, 48), (33, 33))], fill=GOLD, width=3)
    font = lambda s: ImageFont.load_default(size=s)
    d.text((70, 68), "TCARD", font=font(82), fill=GOLD, stroke_width=2, stroke_fill=GOLD)
    d.rounded_rectangle((375, 78, 450, 153), 10, fill="#c8102e", outline=CREAM, width=3)
    d.text((412, 115), "ID", font=font(40), fill=CREAM, anchor="mm")
    safe = name(u).encode("ascii", "ignore").decode().strip()[:18] or "Telegram user"
    for y, size, color, text in ((215, 52, CREAM, safe), (295, 56, GOLD, f"ID {u['id']}"),
                                 (380, 34, CREAM, "@" + u["username"] if u.get("username") else ""),
                                 (430, 30, CREAM, f"Joined about {era(u['id'])}"),
                                 (486, 26, GOLD, f"USER INFO - ID BOT  |  {HANDLE}")):
        d.text((70, y), text, font=font(size), fill=color)
    q = qrcode.QRCode(border=2)
    q.add_data(f"https://t.me/{u['username']}" if u.get("username") else f"tg://user?id={u['id']}")
    qr = q.make_image(fill_color=INK, back_color=CREAM).get_image().convert("RGB")
    d.rectangle((722, 322, 950, 550), fill=GOLD)
    img.paste(qr.resize((220, 220), Image.Resampling.NEAREST), (726, 326))
    out = BytesIO()
    img.save(out, "PNG")
    return out.getvalue()

# ---------- handlers ----------
def log(user, what):
    users.add(user["id"])
    stats[what] += 1
    feed.appendleft({"t": int(time.time()), "what": what})  # no identities: the page is public

async def broadcast(ids, text, chat):
    ok = 0
    for i in ids:
        ok += bool(await api("sendMessage", chat_id=i, text=text))
        await asyncio.sleep(0.05)
    await screen(chat, f"📣 Delivered to {ok} of {len(ids)}", BACK)

async def private(m, u, chat, text, cmd, arg):
    uid = u["id"]
    if "users_shared" in m:
        s = m["users_shared"]
        items = [(p["user_id"], p) for p in s["users"]]
        title = CAT[s["request_id"]] + (f" × {len(items)}" if len(items) > 1 else "")
        return await show(chat, uid, title, items)
    if "chat_shared" in m:
        x = m["chat_shared"]
        return await show(chat, uid, CAT.get(x["request_id"], "💬 Chat"), [(x["chat_id"], x)])
    if "forward_origin" in m:
        o = m["forward_origin"]
        src = o.get("sender_user") or o.get("sender_chat") or o.get("chat")
        if not src: return await screen(chat, "🕶 This sender hides their account, so Telegram shares no ID.", BACK)
        return await show(chat, uid, kind(src), [(src["id"], src)])
    if "contact" in m:
        c = m["contact"]
        if not c.get("user_id"): return await screen(chat, "📇 This contact has no Telegram ID.", BACK)
        return await show(chat, uid, "📇 Contact", [(c["user_id"], c)])
    if cmd == "/start":
        await picker(chat)
        return await home(chat, u)
    if cmd == "/id" or text == "🙋 My ID": return await home(chat, u)
    if cmd == "/saved": return await saved_view(chat, uid)
    if cmd == "/forget" and arg:
        await db("HDEL", f"saved:{uid}", arg)
        return await saved_view(chat, uid)
    if cmd == "/export":
        rows = {**history.get(uid, {}), **{int(v): (k, "—") for k, v in (await saved(uid)).items()}}
        if not rows: return await screen(chat, "📭 Look something up first.", BACK)
        out = StringIO()
        w = csv.writer(out)
        w.writerow(["id", "name", "username"])
        clean = lambda v: "'" + v if v.startswith(("=", "+", "-", "@")) else v
        for i, (n, un) in rows.items():
            w.writerow([i, clean(n), clean(un.strip("@—"))])
        return await replace(chat, "screen", "sendDocument", caption="📤 Save it before your next tap.",
                             file=("document", "ids.csv", out.getvalue().encode("utf-8-sig")), reply_markup=BACK)
    if cmd in ("/stats", "/broadcast") and str(uid) == OWNER:
        ids = await db("SMEMBERS", "users") or []
        if cmd == "/broadcast" and arg:
            t = asyncio.create_task(broadcast(ids, arg, chat))
            tasks.add(t)
            return t.add_done_callback(tasks.discard)
        return await screen(chat, panel("📈 Owner panel", f"👥 Users  {len(ids)}\n⚠️ Errors  {stats['errors']}"), BACK)
    link = re.match(r"(?:https?://)?t\.me/(c/)?(\w+)", text)
    if link and link[1]:
        cid = int("-100" + link[2])
        return await screen(chat, panel("🔗 Private link", f"🆔 {code(cid)}"), kb([copy(cid)], [HOME]))
    handle = "@" + link[2] if link else text.split()[0] if text.startswith("@") else ""
    if handle:
        c = await api("getChat", chat_id=handle)
        if not c:
            return await screen(chat, "🔭 Not found. @search works for public groups and channels. For people, tap 👤 User.", BACK)
        return await show(chat, uid, kind(c), [(c["id"], c)])
    emo = [x["custom_emoji_id"] for x in m.get("entities", []) if x["type"] == "custom_emoji"]
    if emo: return await screen(chat, panel("✨ Emoji IDs", "\n".join(map(code, emo))), BACK)
    for k in ("sticker", "photo", "video", "animation", "document", "audio", "voice", "video_note"):
        if k in m:
            f = m[k][-1] if k == "photo" else m[k]
            return await screen(chat, panel("🎞 File ID", code(f["file_id"])), kb([copy(f["file_id"])], [HOME]))
    await home(chat, u)

async def on_message(m):
    u, chat = m.get("from"), m["chat"]["id"]
    if not u: return
    text = m.get("text", "")
    parts = text.split(maxsplit=1)
    cmd = parts[0].split("@")[0] if parts else ""
    arg = parts[1] if len(parts) > 1 else ""
    if m["chat"]["type"] != "private":
        if cmd == "/id":
            log(u, "Group lookup")
            out = f"👥 Chat ID  {code(chat)}\n🙋 Your ID  {code(u['id'])}"
            if m.get("is_topic_message"): out += f"\n🧵 Topic ID  {code(m['message_thread_id'])}"
            r = m.get("reply_to_message", {}).get("from")
            if r: out += f"\n↩️ Replied user  {code(r['id'])}"
            await screen(chat, panel("⚡ Quick scan", out))
        elif cmd == "/insights":
            n = await api("getChatMemberCount", chat_id=chat)
            admins = await api("getChatAdministrators", chat_id=chat) or []
            rows = "\n".join(f"👑 {e(name(a['user']))}  {code(a['user']['id'])}" for a in admins[:30])
            await screen(chat, panel("📊 Chat insights", f"👥 Members  {n}\n{rows}"))
        return
    log(u, "Lookup")
    await db("SADD", "users", u["id"])
    try:
        await private(m, u, chat, text, cmd, arg)
    finally:
        await drop(chat, m["message_id"])  # keep the chat clean

async def on_callback(q):
    u, d, msg = q["from"], q["data"], q.get("message")
    toast = {}
    if msg and msg["chat"]["type"] == "private":
        chat, mid = msg["chat"]["id"], msg["message_id"]
        log(u, "Button tap")
        current = await db("HGET", "screen", chat)
        if current and current != str(mid): await drop(chat, mid)  # stale bubble
        else: await db("HSET", "screen", chat, mid)
        if d.startswith("save:"):
            i = d[5:]
            found = re.search(r"🏷 (.+)", msg.get("text", ""))
            label = found[1][:40] if found else i
            if (await saved(u["id"])).get(label, i) != i: label += " " + i[-4:]
            await db("HSET", f"saved:{u['id']}", label, i)
            toast = {"text": "⭐ Saved. See /saved"}
        elif d == "tcard":
            await replace(chat, "screen", "sendPhoto", file=("photo", "tcard.png", tcard(u)),
                          caption="🀄 Your TCARD. Save or forward it before your next tap.", reply_markup=BACK)
        elif d == "picker": await picker(chat)
        else: await home(chat, u)
    await api("answerCallbackQuery", callback_query_id=q["id"], **toast)

async def on_inline(q):
    u = q["from"]
    log(u, "Inline share")
    await api("answerInlineQuery", inline_query_id=q["id"], cache_time=0, is_personal=True, results=[{
        "type": "article", "id": "me", "title": "🀄 Send my ID card", "description": str(u["id"]),
        "input_message_content": {"message_text": card(u), "parse_mode": "HTML"}}])

async def on_join(x):
    c = x["chat"]
    was, now = x["old_chat_member"]["status"], x["new_chat_member"]["status"]
    if c["type"] != "private" and was in ("left", "kicked") and now in ("member", "administrator"):
        target = x["from"]["id"] if c["type"] == "channel" else c["id"]
        await screen(target, panel(f"🎉 {kind(c)} added", f"🏷 {e(name(c))}\n🆔 {code(c['id'])}"), kb([copy(c["id"])]))

async def hook(req):
    if req.headers.get("X-Telegram-Bot-Api-Secret-Token") != SECRET:
        return web.Response(status=403)
    up = await req.json()
    m = up.get("message") or up.get("callback_query", {}).get("message") or {}
    async with locks.setdefault(m.get("chat", {}).get("id"), asyncio.Lock()):  # no double bubbles
        try:
            if "message" in up: await on_message(up["message"])
            elif "callback_query" in up: await on_callback(up["callback_query"])
            elif "inline_query" in up: await on_inline(up["inline_query"])
            elif "my_chat_member" in up: await on_join(up["my_chat_member"])
        except Exception as ex:
            stats["errors"] += 1
            print("handler error:", type(ex).__name__)
    return web.Response()

async def status(_):
    return web.json_response({"bot": ME, "uptime": int(time.time() - START), "users": len(users),
        "actions": sum(v for k, v in stats.items() if k != "errors"), "errors": stats["errors"], "feed": list(feed)})

async def page(_):
    return web.FileResponse("index.html")

async def life(app):
    global http
    http = ClientSession()
    ME.update(await api("getMe"))
    if URL:
        await api("setWebhook", url=URL + "/webhook", secret_token=SECRET,
                  allowed_updates=["message", "callback_query", "inline_query", "my_chat_member"])
    await api("setMyCommands", commands=[{"command": c, "description": t} for c, t in (
        ("start", "🚀 Open menu and picker"), ("id", "🆔 Show ID"), ("saved", "⭐ Saved IDs"), ("export", "📤 Export CSV"))])
    await api("setMyShortDescription", short_description=f"🀄 {BRAND}: find IDs of users, bots, groups and channels.")
    await api("setMyDescription", description=f"🀄 {BRAND}\n\n🔎 Find the ID of any user, bot, group or channel.\n🐉 Get your TCARD.\n\nTap Start 👇")
    yield
    await http.close()

app = web.Application()
app.add_routes([web.get("/", page), web.get("/api/status", status), web.post("/webhook", hook)])
app.cleanup_ctx.append(life)
web.run_app(app, host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
