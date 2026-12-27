import os, time, json, html, hashlib, asyncio, random
from collections import deque, Counter
from aiohttp import web, ClientSession, FormData
import csv, re, qrcode
from io import BytesIO, StringIO
from contextvars import ContextVar
from PIL import Image, ImageDraw, ImageFont

TOKEN = os.environ["BOT_TOKEN"]
API = f"https://api.telegram.org/bot{TOKEN}/"
URL = os.environ.get("RENDER_EXTERNAL_URL", "")
SECRET = hashlib.sha256(TOKEN.encode()).hexdigest()
START, ME, users, stats, feed = time.time(), {}, set(), Counter(), deque(maxlen=12)
http = None

async def api(method, **p):
    async with http.post(API + method, json=p) as r:
        d = await r.json()
    if not d["ok"]:
        print(method, d.get("description"))
    return d.get("result")

e = lambda v: html.escape(str(v))
code = lambda v: f"<code>{e(v)}</code>"
name = lambda u: " ".join(filter(None, [u.get("first_name"), u.get("last_name")])) or u.get("title") or "—"
at = lambda u: "@" + u["username"] if u.get("username") else "—"

LINE = "━━━━━━━━━━━━━━"
PARTY = "5046509860389126442"  # 🎉 full-screen message effect
BRAND = "USER INFO • ID BOT"
HANDLE = "@userinfoxid1bot"
SIGN = f"\n\n💎 <b>{BRAND}</b>\n{HANDLE}"
AURA = "🦊🐉🦋🐬🌙⭐🔥🌊🍀💎👑🚀🎧🎯🔮⚡"

def panel(title, body, tip=""):
    return f"{title}\n{LINE}\n<blockquote>{body}</blockquote>" + (f"\n<i>{tip}</i>" if tip else "") + SIGN

def aura(i):
    return "".join(AURA[x % len(AURA)] for x in hashlib.sha256(str(i).encode()).digest()[:3])

async def send(chat, text, kb=None, effect=None):
    p = {"chat_id": chat, "text": text, "parse_mode": "HTML"}
    if kb: p["reply_markup"] = kb
    if effect:
        r = await api("sendMessage", message_effect_id=effect, **p)
        if r: return r
    return await api("sendMessage", **p)

def edit(chat, mid, text, kb=None):
    p = {"chat_id": chat, "message_id": mid, "text": text, "parse_mode": "HTML"}
    if kb: p["reply_markup"] = kb
    return api("editMessageText", **p)

async def reveal(chat, text, kb):
    m = await send(chat, "🔮 <b>Reading your profile</b>\n▰▱▱▱▱")
    if not m: return await send(chat, text, kb)
    for step in ("🧬 <b>Crafting your card</b>\n▰▰▰▱▱", "💎 <b>Polishing</b>\n▰▰▰▰▰"):
        await asyncio.sleep(0.4)
        await edit(chat, m["message_id"], step)
    await asyncio.sleep(0.3)
    await edit(chat, m["message_id"], text, kb)

def copy(i):
    return {"text": "📋 Copy ID", "style": "success", "copy_text": {"text": str(i)}}

def menu(uid):
    def b(t, d, style=None):
        x = {"text": t, "callback_data": d}
        if style: x["style"] = style
        return x
    return {"inline_keyboard": [
        [copy(uid)],
        [b("💎 Full profile", "full", "primary"), b("🖼 My photos", "photos")],
        [b("🧬 Raw data", "json"), b("✨ Refresh", "me")],
        [{"text": "🚀 Share my ID", "style": "primary", "switch_inline_query": ""}, b("🧭 Guide", "help")],
        [b("🎨 Neon card", "neon", "success"), b("🧮 ID trivia", "trivia")],
        [{"text": "➕ Add me to a group", "url": f"https://t.me/{ME['username']}?startgroup=true"}]]}

def pick_user(text, rid, is_bot, qty=1):
    return {"text": text, "request_users": {"request_id": rid, "user_is_bot": is_bot, "max_quantity": qty, "request_photo": qty > 1,
            "request_name": True, "request_username": True}}

def pick_chat(text, rid, channel, forum=None, mine=False):
    r = {"request_id": rid, "chat_is_channel": channel, "request_title": True, "request_username": True}
    if forum is not None: r["chat_is_forum"] = forum
    if mine: r["chat_is_created"] = True
    return {"text": text, "request_chat": r}

PICKER = {"resize_keyboard": True, "is_persistent": True, "keyboard": [
    [pick_user("👤 User", 1, False), {"text": "🙋 My ID"}, pick_user("👽 Bot", 2, True)],
    [pick_chat("👥 Group", 3, False), pick_chat("📢 Channel", 4, True), pick_chat("💬 Forum", 5, False, True)],
    [pick_chat("👥 My Group", 6, False, mine=True), pick_chat("📢 My Channel", 7, True, mine=True),
     pick_chat("💬 My Forum", 8, False, True, True)],
    [pick_user("🧺 Pick up to 10", 9, False, 10)]]}

HELP = panel("🧭 <b>Your guide</b>",
    "🎯 Pick any person or chat from the buttons below\n📨 Forward a message to trace its source\n"
    "📇 Share a contact\n🌍 Type @publicchannel\n🎞 Drop a sticker or file for its file ID\n👥 /id or /insights inside a group\n⭐ /saved, /forget name, /export\n🔗 Paste a t.me link",
    "Go on, try one 👇")

def card(u):
    return panel(f"💎 <b>{e(name(u))}</b>  {aura(u['id'])}",
        f"🆔 ID  {code(u['id'])}\n🔗 Username  {e(at(u))}\n"
        f"🌐 Language  {e(u.get('language_code', '—').upper())}\n"
        f"👑 Telegram Premium  {'Active ✨' if u.get('is_premium') else 'Not active'}\n"
        f"🎭 Account  {'Bot' if u.get('is_bot') else 'Human'}\n📅 Joined  ≈ {era(u['id'])} (rough guess)",
        f"👆 Tap the ID to copy · Updated {time.strftime('%H:%M:%S', time.gmtime())} UTC")

def info(title, i, c):
    history.setdefault(WHO.get(), {})[i] = (name(c), at(c))
    return panel(title, f"🏷 {e(name(c))}\n🆔 {code(i)}\n🔗 {e(at(c))}", "👆 Tap the ID to copy")

async def full(u):
    c = await api("getChat", chat_id=u["id"]) or {}
    ph = await api("getUserProfilePhotos", user_id=u["id"], limit=1) or {}
    out = [f"🖼 Profile photos: {ph.get('total_count', 0)}"]
    labels = {"bio": "📝 Bio", "birthdate": "🎂 Birthday", "active_usernames": "🔗 All usernames",
              "personal_chat": "📢 Personal channel", "emoji_status_custom_emoji_id": "😎 Emoji status",
              "accent_color_id": "🎨 Accent color", "has_private_forwards": "🔒 Private forwards",
              "business_intro": "💼 Business intro", "business_location": "📍 Business location"}
    for k, label in labels.items():
        v = c.get(k)
        if v is None: continue
        if k == "birthdate": v = "/".join(str(v[x]) for x in ("day", "month", "year") if x in v)
        elif k == "personal_chat": v = f"{v.get('title')} ({v['id']})"
        elif k == "active_usernames": v = ", ".join("@" + x for x in v)
        elif k == "business_intro": v = v.get("title") or v.get("message", "")
        elif k == "business_location": v = v.get("address", "")
        elif v is True: v = "Yes"
        out.append(f"{label}: {e(v)}")
    return card(u).replace(SIGN, "") + "\n\n🧬 <b>Deep profile</b>\n<blockquote expandable>" + "\n".join(out) + "</blockquote>" + SIGN

def log(user, what):
    users.add(user["id"]); stats[what] += 1
    feed.appendleft({"t": int(time.time()), "what": what})  # no identities: page is public

async def on_message(m):
    u, chat = m.get("from"), m["chat"]["id"]
    if not u: return
    text = m.get("text", "")
    cmd = text.split()[0].split("@")[0] if text else ""
    if await extra(m, u, chat, text, cmd): return
    one = lambda i: {"inline_keyboard": [[copy(i), {"text": "⭐ Save", "callback_data": f"save:{i}"}]]}
    if m["chat"]["type"] != "private":
        if cmd != "/id": return
        log(u, "Group lookup")
        out = f"👥 Chat ID  {code(chat)}\n🙋 Your ID  {code(u['id'])}"
        if m.get("is_topic_message"): out += f"\n🧵 Topic ID  {code(m['message_thread_id'])}"
        r = m.get("reply_to_message", {}).get("from")
        if r: out += f"\n↩️ Replied user  {code(r['id'])}"
        return await send(chat, panel("⚡ <b>Quick scan</b>", out))
    if "users_shared" in m:
        log(u, "User/bot picked")
        for x in m["users_shared"]["users"]:
            await send(chat, info("🎯 <b>Target acquired</b>", x["user_id"], x), one(x["user_id"]))
        return
    if "chat_shared" in m:
        log(u, "Chat picked")
        x = m["chat_shared"]
        return await send(chat, info("🎯 <b>Chat locked in</b>", x["chat_id"], x), one(x["chat_id"]))
    await api("setMessageReaction", chat_id=chat, message_id=m["message_id"],
              reaction=[{"type": "emoji", "emoji": random.choice(["⚡", "👀", "🔥", "🎉", "🫡"])}])
    await api("sendChatAction", chat_id=chat, action="typing")
    if "forward_origin" in m:
        log(u, "Forward checked")
        o = m["forward_origin"]
        src = o.get("sender_user") or o.get("sender_chat") or o.get("chat")
        if not src: return await send(chat, "🕶 <b>Incognito sender</b>\nThey’ve hidden their account, so Telegram shares no ID.")
        return await send(chat, info("🕵️ <b>Source traced</b>", src["id"], src), one(src["id"]))
    if "contact" in m:
        log(u, "Contact checked")
        i = m["contact"].get("user_id")
        if not i: return await send(chat, "📇 This contact has no Telegram ID attached.")
        return await send(chat, panel("📇 <b>Contact unlocked</b>", f"🆔 {code(i)}"), one(i))
    if cmd in ("/start", "/id") or text == "🙋 My ID":
        log(u, "ID card")
        if cmd == "/start":
            await send(chat, panel(f"✨ <b>Welcome to {BRAND}, {e(u.get('first_name', 'friend'))}</b> ✨",
                "🪪 Your personal ID card\n🎯 Find any user, bot, group or channel\n📨 Trace forwarded messages",
                "Your lounge is open 🥂"), PICKER, PARTY)
        return await reveal(chat, card(u), menu(u["id"]))
    if text.startswith("@"):
        log(u, "Username search")
        c = await api("getChat", chat_id=text.split()[0])
        if not c: return await send(chat, "🔭 <b>Nothing in sight</b>\n@search finds public channels and groups. For a person, tap 👤 User.")
        return await send(chat, info("🌍 <b>Found it</b>", c["id"], c), one(c["id"]))
    emo = [x["custom_emoji_id"] for x in m.get("entities", []) if x["type"] == "custom_emoji"]
    if emo: return await send(chat, panel("✨ <b>Emoji IDs</b>", "\n".join(map(code, emo))))
    for k in ("sticker", "photo", "video", "animation", "document", "audio", "voice", "video_note"):
        if k in m:
            f = m[k][-1] if k == "photo" else m[k]
            log(u, "File ID")
            return await send(chat, panel(f"🎞 <b>{k.replace('_', ' ').title()} decoded</b>",
                f"📦 file_id\n{code(f['file_id'])}\n\n🔑 unique_id\n{code(f['file_unique_id'])}"))
    await send(chat, HELP, PICKER)

async def on_callback(q):
    u, d = q["from"], q["data"]
    toast = {"full": "💎 Unlocking your profile…", "photos": "🖼 Opening your gallery…",
             "json": "🧬 Decoding…", "me": "✨ Fresh as new", "help": "🧭 Here you go"}
    await api("answerCallbackQuery", callback_query_id=q["id"], text=toast.get(d, "✨"))
    if not q.get("message"): return
    chat, mid = q["message"]["chat"]["id"], q["message"]["message_id"]
    log(u, "Button tap")
    if await extra_tap(u, d, chat, q["message"]): return
    if d == "photos":
        ph = await api("getUserProfilePhotos", user_id=u["id"], limit=5) or {}
        if not ph.get("photos"): return await send(chat, "🖼 Your gallery is empty or hidden.")
        for n, p in enumerate(ph["photos"], 1):
            await api("sendPhoto", chat_id=chat, photo=p[-1]["file_id"], caption=f"✨ {n} of {len(ph['photos'])}")
        return
    if d == "json":
        c = await api("getChat", chat_id=u["id"])
        raw = json.dumps({"user": u, "chat": c}, indent=2, ensure_ascii=False)
        return await send(chat, f"🧬 <b>Raw data</b>\n<pre>{e(raw[:3500])}</pre>")
    text = await full(u) if d == "full" else HELP if d == "help" else card(u)
    await edit(chat, mid, text, menu(u["id"]))

async def on_inline(q):
    u = q["from"]; log(u, "Inline share")
    await api("answerInlineQuery", inline_query_id=q["id"], cache_time=0, is_personal=True, results=[{
        "type": "article", "id": "me", "title": "🪪 Send my ID card", "description": str(u["id"]),
        "input_message_content": {"message_text": card(u), "parse_mode": "HTML"}}])

WHO, history, mem, tasks = ContextVar("who", default=0), {}, {}, set()
OWNER = os.environ.get("OWNER_ID", "")
DB_URL = os.environ.get("UPSTASH_REDIS_REST_URL")
DB_KEY = os.environ.get("UPSTASH_REDIS_REST_TOKEN")
GREEN = "#39ff14"

async def db(cmd, key, *a):
    if DB_URL:
        async with http.post(DB_URL, json=[cmd, key, *a], headers={"Authorization": f"Bearer {DB_KEY}"}) as r:
            return (await r.json()).get("result")
    if cmd == "SADD": mem.setdefault(key, set()).add(a[0])
    elif cmd == "SMEMBERS": return list(mem.get(key, ()))
    elif cmd == "HSET": mem.setdefault(key, {})[a[0]] = a[1]
    elif cmd == "HDEL": mem.get(key, {}).pop(a[0], None)
    elif cmd == "HGETALL": return [x for kv in mem.get(key, {}).items() for x in kv]

async def saved(uid):
    r = await db("HGETALL", f"saved:{uid}") or []
    return dict(zip(r[::2], r[1::2]))

async def upload(method, field, filename, data, chat):
    f = FormData()
    f.add_field("chat_id", str(chat))
    f.add_field(field, data, filename=filename)
    async with http.post(API + method, data=f) as r:
        await r.read()

def era(i):
    for limit, years in ((10**8, "2013-2015"), (4 * 10**8, "2016-2017"), (8 * 10**8, "2018-2019"),
                         (22 * 10**8, "2019-2021"), (59 * 10**8, "2021-2022"), (7 * 10**9, "2023"), (8 * 10**9, "2024")):
        if i < limit: return years
    return "2025 or later"

def neon_card(u):
    img = Image.new("RGB", (1000, 560), "#07122b")
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((24, 24, 976, 536), 44, fill="#0b2436", outline=GREEN, width=6)
    d.line([(30, 480), (220, 400), (430, 485), (680, 420), (970, 490)], fill=GREEN, width=5)
    safe = name(u).encode("ascii", "ignore").decode().strip()[:18] or "Telegram user"
    for y, size, color, t in ((80, 56, "white", safe), (190, 50, GREEN, f"ID {u['id']}"),
                              (275, 34, "white", "@" + u["username"] if u.get("username") else ""),
                              (335, 30, "white", f"Joined about {era(u['id'])}"),
                              (496, 28, GREEN, f"USER INFO - ID BOT  |  {HANDLE}")):
        d.text((70, y), t, font=ImageFont.load_default(size=size), fill=color)
    q = qrcode.QRCode(border=2)
    q.add_data(f"https://t.me/{u['username']}" if u.get("username") else f"tg://user?id={u['id']}")
    qr = q.make_image(fill_color="#07122b", back_color=GREEN).get_image().convert("RGB")
    img.paste(qr.resize((290, 290), Image.Resampling.NEAREST), (640, 90))
    out = BytesIO()
    img.save(out, "PNG")
    return out.getvalue()

def trivia(i):
    t = str(i)
    prime = i > 1 and all(i % n for n in range(2, int(i ** 0.5) + 1))
    return panel("🧮 <b>Your number, decoded</b>",
        f"➕ Digit sum  {sum(map(int, t))}\n💻 Hex  {i:X}\n"
        f"🔢 Prime  {'Yes 🏆' if prime else 'No'}\n🪞 Palindrome  {'Yes 🦄' if t == t[::-1] else 'No'}")

async def broadcast(ids, text, chat):
    ok = 0
    for i in ids:
        ok += bool(await api("sendMessage", chat_id=i, text=text))
        await asyncio.sleep(0.05)
    await send(chat, f"📣 Delivered to {ok} of {len(ids)}")

async def extra(m, u, chat, text, cmd):
    uid = u["id"]
    WHO.set(uid)
    private = m["chat"]["type"] == "private"
    parts = text.split(maxsplit=1)
    arg = parts[1] if len(parts) > 1 else ""
    if cmd == "/insights" and not private:
        n = await api("getChatMemberCount", chat_id=chat)
        admins = await api("getChatAdministrators", chat_id=chat) or []
        rows = "\n".join(f"👑 {e(name(a['user']))}  {code(a['user']['id'])}" for a in admins[:30])
        await send(chat, panel("📊 <b>Chat insights</b>", f"👥 Members  {n}\n{rows}"))
        return True
    if not private: return False
    await db("SADD", "users", uid)
    link = "forward_origin" not in m and re.match(r"(?:https?://)?t\.me/(c/)?(\w+)", text)
    shared = m.get("users_shared", {})
    if shared.get("request_id") == 9:
        for p in shared["users"]:
            history.setdefault(uid, {})[p["user_id"]] = (name(p), at(p))
        await send(chat, panel("🧺 <b>Your haul</b>", "\n".join(
            f"• {e(name(p))} {e(at(p))} {code(p['user_id'])}" for p in shared["users"]), "📤 /export saves these"))
        for p in shared["users"]:
            if p.get("photo"):
                await api("sendPhoto", chat_id=chat, photo=p["photo"][-1]["file_id"], caption=f"{name(p)} · {p['user_id']}")
    elif cmd == "/saved":
        rows = "\n".join(f"⭐ {e(k)}  {code(v)}" for k, v in (await saved(uid)).items())
        await send(chat, panel("📒 <b>Your address book</b>", rows or "Nothing yet. Tap ⭐ Save on any result."))
    elif cmd == "/forget" and arg:
        await db("HDEL", f"saved:{uid}", arg)
        await send(chat, "🗑 Removed.")
    elif cmd == "/export":
        rows = {**history.get(uid, {}), **{int(v): (k, "") for k, v in (await saved(uid)).items()}}
        if not rows:
            await send(chat, "📭 Look something up first.")
            return True
        out = StringIO()
        w = csv.writer(out)
        w.writerow(["id", "name", "username"])
        clean = lambda v: "'" + v if v.startswith(("=", "+", "-", "@")) else v
        for i, (n, un) in rows.items():
            w.writerow([i, clean(n), clean(un.lstrip("@"))])
        await upload("sendDocument", "document", "ids.csv", out.getvalue().encode("utf-8-sig"), chat)
    elif cmd in ("/stats", "/broadcast") and str(uid) == OWNER:
        ids = await db("SMEMBERS", "users") or []
        if cmd == "/stats":
            await send(chat, panel("📈 <b>Owner panel</b>", f"👥 Users  {len(ids)}\n⚡ Actions  {sum(stats.values()) - stats['errors']}\n⚠️ Errors  {stats['errors']}"))
        elif arg:
            t = asyncio.create_task(broadcast(ids, arg, chat))
            tasks.add(t)
            t.add_done_callback(tasks.discard)
    elif link and link[1]:
        cid = int("-100" + link[2])
        await send(chat, panel("🔗 <b>Link decoded</b>", f"🆔 Chat ID  {code(cid)}"), {"inline_keyboard": [[copy(cid)]]})
    elif link:
        c = await api("getChat", chat_id="@" + link[2])
        await send(chat, info("🔗 <b>Link decoded</b>", c["id"], c) if c else "🔭 No public chat at that link.")
    else:
        return False
    return True

async def extra_tap(u, d, chat, msg):
    if d.startswith("save:"):
        i = d[5:]
        found = re.search(r"🏷 (.+)", msg.get("text", ""))
        label = found[1][:40] if found else i
        if (await saved(u["id"])).get(label, i) != i: label += " " + i[-4:]
        await db("HSET", f"saved:{u['id']}", label, i)
        await send(chat, f"⭐ Saved as <b>{e(label)}</b>. See /saved")
    elif d == "neon":
        await upload("sendPhoto", "photo", "id.png", neon_card(u), chat)
    elif d == "trivia":
        await send(chat, trivia(u["id"]))
    else:
        return False
    return True

async def on_join(x):
    c = x["chat"]
    WHO.set(x["from"]["id"])
    was, now = x["old_chat_member"]["status"], x["new_chat_member"]["status"]
    if c["type"] != "private" and was in ("left", "kicked") and now in ("member", "administrator"):
        target = x["from"]["id"] if c["type"] == "channel" else c["id"]
        await send(target, info("🎉 <b>Thanks for adding me</b>", c["id"], c), {"inline_keyboard": [[copy(c["id"])]]})

async def hook(req):
    if req.headers.get("X-Telegram-Bot-Api-Secret-Token") != SECRET:
        return web.Response(status=403)
    up = await req.json()
    try:
        if "message" in up: await on_message(up["message"])
        elif "callback_query" in up: await on_callback(up["callback_query"])
        elif "inline_query" in up: await on_inline(up["inline_query"])
        elif "my_chat_member" in up: await on_join(up["my_chat_member"])
    except Exception as ex:
        stats["errors"] += 1; print("handler error:", type(ex).__name__)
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
    await api("setMyCommands", commands=[{"command": "start", "description": "🚀 Open the ID menu"},
                                         {"command": "id", "description": "🆔 Show ID"}, {"command": "saved", "description": "⭐ Saved IDs"},
        {"command": "export", "description": "📤 Export CSV"}, {"command": "insights", "description": "📊 Group insights"}])
    await api("setMyShortDescription", short_description=f"💎 {BRAND}: find IDs of users, bots, groups and channels.")
    await api("setMyDescription", description=f"💎 {BRAND}\n\n🔎 Find the Telegram ID of any user, bot, group or channel.\n🎨 Get your neon ID card.\n\nTap Start 👇")
    yield
    await http.close()

app = web.Application()
app.add_routes([web.get("/", page), web.get("/api/status", status), web.post("/webhook", hook)])
app.cleanup_ctx.append(life)
web.run_app(app, host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
