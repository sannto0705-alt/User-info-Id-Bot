import os, re, csv, json, html, math, time, random, asyncio, hashlib
from io import BytesIO, StringIO
from collections import deque, Counter
from aiohttp import web, ClientSession, FormData
import qrcode
from functools import lru_cache
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont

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

# ---------- keep history; only replace duplicates and throwaway notes ----------
async def drop(chat, mid):
    if mid: await api("deleteMessage", chat_id=chat, message_id=int(mid))

async def replace(chat, slot, method="sendMessage", **p):
    msg = await api(method, chat_id=chat, **p)
    if msg:
        old = await db("HGET", slot, chat)
        await db("HSET", slot, chat, msg["message_id"])
        await drop(chat, old)
    return msg

async def clear(chat):
    await drop(chat, await db("HGET", "temp", chat))
    await db("HDEL", "temp", chat)

def screen(chat, text, markup=None, slot="temp"):
    extra = {"reply_markup": markup} if markup else {}
    if slot.startswith("r:"):  # every lookup keeps its own result
        return api("sendMessage", chat_id=chat, text=text, parse_mode="HTML", **extra)
    return replace(chat, slot, text=text, parse_mode="HTML", **extra)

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
    second = [btn("🟡 TCARD", "tcard")]
    if ME.get("supports_inline_queries"):  # Telegram refuses this button when inline mode is off
        second.append({"text": "🚀 Share", "switch_inline_query": ""})
    await screen(chat, card(u, more), kb([copy(u["id"])], second,
        [{"text": "➕ Add to group", "url": f"https://t.me/{ME['username']}?startgroup=true"}]), slot="home")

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
    await screen(chat, panel(title, body), kb(first, [HOME]), "r:" + ",".join(str(i) for i, _ in items))

async def saved(uid):
    r = await db("HGETALL", f"saved:{uid}") or []
    return dict(zip(r[::2], r[1::2]))

async def saved_view(chat, uid):
    rows = "\n".join(f"⭐ {e(k)}  {code(v)}" for k, v in (await saved(uid)).items())
    await screen(chat, panel("📒 Saved IDs", rows or "Nothing yet. Tap ⭐ Save on a result."), BACK)

# ---------- TCARD ----------
W, H = 1280, 768
INK, CREAM = "#2a0a0c", "#fbf1dc"
GOLD = [(0, (255, 248, 205)), (.42, (242, 196, 78)), (.58, (160, 100, 24)), (.8, (255, 222, 122)), (1, (172, 112, 32))]
font = lambda n: ImageFont.load_default(size=n)
mix = lambda a, b, t: tuple(int(x + (y - x) * t) for x, y in zip(a, b))

def vgrad(size, stops):
    col = Image.new("RGB", (1, 256))
    for y in range(256):
        t = y / 255
        for (p, a), (q, b) in zip(stops, stops[1:]):
            if p <= t <= q:
                col.putpixel((0, y), mix(a, b, (t - p) / (q - p)))
                break
    return col.resize(size)

def glow(img, box, colour, blur, alpha):
    m = Image.new("L", (img.width // 4, img.height // 4))
    ImageDraw.Draw(m).ellipse([v / 4 for v in box], fill=alpha)
    img.paste(colour, mask=m.filter(ImageFilter.GaussianBlur(blur / 4)).resize(img.size))

def foil(img, mask, depth):  # metallic gold with a soft shadow
    img.paste((28, 0, 6), mask=ImageChops.offset(mask, depth, depth).filter(ImageFilter.GaussianBlur(depth)))
    box = mask.getbbox()
    img.paste(vgrad((box[2] - box[0], box[3] - box[1]), GOLD), box[:2], mask.crop(box))

def flower():
    n, c = 240, 120
    shape = Image.new("L", (n, n))
    ImageDraw.Draw(shape).polygon([(c, c), (68, 84), (60, 40), (84, 10), (c, 24), (156, 10), (180, 40), (172, 84)], fill=255)
    shape = shape.filter(ImageFilter.GaussianBlur(3))
    fade = Image.radial_gradient("L").resize((n, n)).point(lambda v: min(255, int(v * 1.5)))
    petal = Image.composite(Image.new("RGB", (n, n), (255, 222, 232)), Image.new("RGB", (n, n), (228, 20, 92)), fade).convert("RGBA")
    petal.putalpha(shape)
    shade = Image.new("RGBA", (n, n), (96, 0, 34, 0))
    shade.putalpha(shape.filter(ImageFilter.GaussianBlur(8)).point(lambda v: v // 2))
    out = Image.new("RGBA", (n, n))
    for k in range(5):
        out.alpha_composite(shade.rotate(72 * k + 7))
        out.alpha_composite(petal.rotate(72 * k, resample=Image.Resampling.BICUBIC))
    d, rnd = ImageDraw.Draw(out), random.Random(7)
    d.ellipse((c - 20, c - 20, c + 20, c + 20), fill=(160, 0, 54))
    for _ in range(20):
        a, r = rnd.uniform(0, math.tau), rnd.uniform(28, 58)
        x, y = c + r * math.cos(a), c + r * math.sin(a)
        d.line((c, c, x, y), fill=(255, 232, 208), width=3)
        d.ellipse((x - 5, y - 5, x + 5, y + 5), fill=(255, 190, 28))
    return out

def place(img, sprite, x, y, size, angle, blur=0):
    f = sprite.resize((size, size), Image.Resampling.LANCZOS).rotate(angle, resample=Image.Resampling.BICUBIC)
    if blur: f = f.filter(ImageFilter.GaussianBlur(blur))
    img.paste(f, (int(x - size / 2), int(y - size / 2)), f)

def limb(d, rnd, x, y, angle, length, width, tips):
    for i in range(7):
        angle += rnd.uniform(-.28, .28)
        nx, ny = x + math.cos(angle) * length / 7, y + math.sin(angle) * length / 7
        w = width * (1 - i / 10)
        d.line((x, y, nx, ny), fill=(40, 12, 12), width=int(w))
        d.ellipse((nx - w / 2, ny - w / 2, nx + w / 2, ny + w / 2), fill=(40, 12, 12))
        d.line((x, y - w * .25, nx, ny - w * .25), fill=(128, 62, 44), width=max(1, int(w * .16)))
        x, y = nx, ny
        tips.append((x, y))
        if width > 30 and i in (2, 4):
            limb(d, rnd, x, y, angle + rnd.choice((-1, 1)) * rnd.uniform(.6, 1), length * .5, w * .55, tips)

@lru_cache(maxsize=1)
def backdrop():
    s, rnd, size = 2, random.Random(8), (W * 2, H * 2)
    sc = lambda *v: [x * s for x in v]
    img = vgrad(size, [(0, (205, 8, 30)), (.55, (116, 0, 30)), (1, (32, 0, 16))])
    glow(img, sc(760, -20, 1260, 480), (255, 128, 36), 90 * s, 215)
    r = 150 * s
    moon = Image.new("RGB", (2 * r, 2 * r), (255, 236, 178))
    for cell, k in ((44, 2), (14, 1)):
        noise = Image.effect_noise((2 * r // cell, 2 * r // cell), 70).resize(moon.size, Image.Resampling.BICUBIC)
        moon.paste((216, 140, 72), mask=noise.point(lambda v, k=k: max(0, v - 128) * k))
    disc = Image.new("L", moon.size)
    ImageDraw.Draw(disc).ellipse((3, 3, 2 * r - 4, 2 * r - 4), fill=255)
    img.paste(moon, (1010 * s - r, 232 * s - r), disc.filter(ImageFilter.GaussianBlur(3)))
    for y, colour in ((540, (108, 6, 32)), (622, (64, 2, 24)), (694, (28, 0, 12))):
        glow(img, sc(-200, y - 60, 1480, y + 110), (222, 72, 70), 36 * s, 95)
        pts = [y + rnd.uniform(-60, 60) for _ in range(6)]
        for level in range(1, 6):
            pts = [v for a, b in zip(pts, pts[1:]) for v in (a, (a + b) / 2 + rnd.uniform(-60, 60) / 2 ** level)] + [pts[-1]]
        ridge = [(i * size[0] / (len(pts) - 1), v * s) for i, v in enumerate(pts)]
        ImageDraw.Draw(img).polygon(ridge + [size, (0, size[1])], fill=colour)
    d, tips, f = ImageDraw.Draw(img), [], flower()
    limb(d, rnd, 1300 * s, 66 * s, math.pi - .2, 500 * s, 34 * s, tips)
    limb(d, rnd, 1300 * s, 170 * s, math.pi + .12, 260 * s, 22 * s, tips)
    for x, y in rnd.sample(tips, len(tips) // 3):
        place(img, f, x + rnd.randint(-60, 60), y + rnd.randint(-60, 60), rnd.randint(34, 52) * s, rnd.randrange(72), 3 * s)
    for x, y in tips:
        if rnd.random() < .7:
            place(img, f, x + rnd.randint(-36, 36), y + rnd.randint(-30, 30), rnd.randint(42, 80) * s, rnd.randrange(72))
    for x, y, n in ((600, 310, 24), (860, 396, 30), (1160, 380, 46), (790, 60, 36)):
        place(img, f, x * s, y * s, n * s, rnd.randrange(72), 4 * s)
    cx, cy, rx, ry = 700 * s, 200 * s, 68 * s, 82 * s
    glow(img, (cx - 2 * rx, cy - 2 * ry, cx + 2 * rx, cy + 2 * ry), (255, 144, 24), 36 * s, 200)
    d = ImageDraw.Draw(img)
    for i in range(48):
        t = i / 47
        a, b = rx * (1 - .82 * t), ry * (1 - .82 * t)
        d.ellipse((cx - a, cy - b, cx + a, cy + b), fill=mix((130, 0, 14), (255, 196, 72), t ** 1.3))
    for k in (.32, .64, .9):
        d.ellipse((cx - rx * k, cy - ry, cx + rx * k, cy + ry), outline=(154, 8, 12), width=2 * s)
    for i in range(-14, 15):
        d.line(sc(700 + i * .9, 292, 700 + i * 2 + rnd.uniform(-3, 3), rnd.randint(346, 374)),
               fill=mix((255, 218, 112), (184, 112, 24), rnd.random()), width=s)
    metal = Image.new("L", size)
    m = ImageDraw.Draw(metal)
    m.rectangle(sc(698, 40, 702, 110), fill=255)
    for y in (108, 272):
        m.rounded_rectangle(sc(664, y, 736, y + 21), 7 * s, fill=255)
    m.rectangle(sc(22, 22, 1258, 746), outline=255, width=6 * s)
    m.rectangle(sc(40, 40, 1240, 728), outline=255, width=2 * s)
    for x, sx in ((40, 1), (1240, -1)):
        for y, sy in ((40, 1), (728, -1)):
            m.line([((x + sx * a) * s, (y + sy * b) * s) for a, b in ((60, 16), (16, 16), (16, 60), (42, 60), (42, 42))], fill=255, width=4 * s)
    m.text((110 * s, 72 * s), "TCARD", font=font(114 * s), fill=255, stroke_width=3 * s, stroke_fill=255)
    foil(img, metal, 4 * s)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle(sc(506, 94, 602, 190), 14 * s, fill=(214, 10, 40), outline=(255, 222, 140), width=3 * s)
    d.text(tuple(sc(554, 142)), "ID", font=font(50 * s), fill=(255, 244, 222), anchor="mm")
    img = img.resize((W, H), Image.Resampling.LANCZOS)
    grain = Image.effect_noise((W, H), 16).convert("RGB")
    img = Image.blend(img, ImageChops.overlay(img, grain), .45)
    img.paste((8, 0, 4), mask=Image.radial_gradient("L").resize((W, H)).point(lambda v: max(0, v - 130) * 3 // 2))
    return ImageEnhance.Contrast(ImageEnhance.Color(img).enhance(1.15)).enhance(1.08)

def tcard(u):
    img = backdrop().copy()
    d = ImageDraw.Draw(img)
    safe = name(u).encode("ascii", "ignore").decode().strip()[:16] or "Telegram user"
    for y, n, text in ((262, 68, safe), (466, 44, "@" + u["username"] if u.get("username") else ""),
                       (532, 38, f"Joined about {era(u['id'])}")):
        d.text((113, y + 4), text, font=font(n), fill=(28, 0, 8))
        d.text((110, y), text, font=font(n), fill=(255, 244, 226))
    for spots in ([((110, 358), f"ID {u['id']}", 76)], [((110, 650), f"USER INFO - ID BOT  |  {HANDLE}", 32)]):
        mask = Image.new("L", img.size)
        for xy, text, n in spots:
            ImageDraw.Draw(mask).text(xy, text, font=font(n), fill=255, stroke_width=1, stroke_fill=255)
        foil(img, mask, 3)
    frame = Image.new("L", img.size)
    ImageDraw.Draw(frame).rounded_rectangle((926, 426, 1204, 704), 16, fill=255)
    foil(img, frame, 8)
    q = qrcode.QRCode(border=2)
    q.add_data(f"https://t.me/{u['username']}" if u.get("username") else f"tg://user?id={u['id']}")
    qr = q.make_image(fill_color=INK, back_color=CREAM).get_image().convert("RGB")
    img.paste(qr.resize((250, 250), Image.Resampling.NEAREST), (940, 440))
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
        return await replace(chat, "csv", "sendDocument", caption="📤 Your IDs",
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
        return await screen(chat, panel("🔗 Private link", f"🆔 {code(cid)}"), kb([copy(cid)], [HOME]), f"r:{cid}")
    handle = "@" + link[2] if link else text.split()[0] if text.startswith("@") else ""
    if handle:
        c = await api("getChat", chat_id=handle)
        if not c:
            return await screen(chat, "🔭 Not found. @search works for public groups and channels. For people, tap 👤 User.", BACK)
        return await show(chat, uid, kind(c), [(c["id"], c)])
    emo = [x["custom_emoji_id"] for x in m.get("entities", []) if x["type"] == "custom_emoji"]
    if emo: return await screen(chat, panel("✨ Emoji IDs", "\n".join(map(code, emo))), BACK, "r:" + emo[0])
    for k in ("sticker", "photo", "video", "animation", "document", "audio", "voice", "video_note"):
        if k in m:
            f = m[k][-1] if k == "photo" else m[k]
            return await screen(chat, panel("🎞 File ID", code(f["file_id"])), kb([copy(f["file_id"])], [HOME]), "r:" + f["file_unique_id"])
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
            await screen(chat, panel("⚡ Quick scan", out), slot=f"quick:{u['id']}")
        elif cmd == "/insights":
            n = await api("getChatMemberCount", chat_id=chat)
            admins = await api("getChatAdministrators", chat_id=chat) or []
            rows = "\n".join(f"👑 {e(name(a['user']))}  {code(a['user']['id'])}" for a in admins[:30])
            await screen(chat, panel("📊 Chat insights", f"👥 Members  {n}\n{rows}"), slot="insights")
        return
    log(u, "Lookup")
    await db("SADD", "users", u["id"])
    await clear(chat)
    junk = (  # picker notices stay: they show who was picked
        bool(text) and "forward_origin" not in m and not text.startswith("@") and "t.me/" not in text
        and not any(x["type"] == "custom_emoji" for x in m.get("entities", [])))
    try:
        await private(m, u, chat, text, cmd, arg)
    finally:
        if junk: await drop(chat, m["message_id"])

async def on_callback(q):
    u, d, msg = q["from"], q["data"], q.get("message")
    toast = {}
    if d.startswith("save:") and msg:
        i = d[5:]
        found = re.search(r"🏷 (.+)", msg.get("text", ""))
        label = found[1][:40] if found else i
        if (await saved(u["id"])).get(label, i) != i: label += " " + i[-4:]
        await db("HSET", f"saved:{u['id']}", label, i)
        toast = {"text": "⭐ Saved. See /saved"}
    await api("answerCallbackQuery", callback_query_id=q["id"], **toast)
    if toast or not msg or msg["chat"]["type"] != "private": return
    chat = msg["chat"]["id"]
    log(u, "Button tap")
    await clear(chat)
    if d != "tcard": return await home(chat, u)
    await api("sendChatAction", chat_id=chat, action="upload_photo")
    png = await asyncio.to_thread(tcard, u)
    await replace(chat, "tcard", "sendPhoto", file=("photo", "tcard.png", png), caption="🀄 Your TCARD", reply_markup=BACK)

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
        await screen(target, panel(f"🎉 {kind(c)} added", f"🏷 {e(name(c))}\n🆔 {code(c['id'])}"), kb([copy(c["id"])]), "join")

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
    warm = asyncio.create_task(asyncio.to_thread(backdrop))  # paint the TCARD scene once
    yield
    await http.close()

app = web.Application()
app.add_routes([web.get("/", page), web.get("/api/status", status), web.post("/webhook", hook)])
app.cleanup_ctx.append(life)
web.run_app(app, host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
