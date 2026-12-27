import colorsys, os, re, csv, json, html, math, time, random, asyncio, hashlib
from io import BytesIO, StringIO
from collections import deque, Counter
from aiohttp import web, ClientSession, FormData
import qrcode
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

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
    second = [btn("🪪 TCARD 💳", "tcard")]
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

# ---------- TCARD: streetwear scrapbook, shuffled every time ----------
W, H = 900, 1500
INK, PAPER = (22, 22, 26), (242, 236, 222)
EDITIONS = {"INDIGO": ((30, 50, 92), (164, 28, 42)), "NOIR": ((34, 34, 40), (188, 38, 50)), "WASHED": ((86, 120, 164), (40, 48, 96)),
            "CHERRY": ((116, 24, 38), (28, 42, 76)), "ARMY": ((68, 80, 54), (168, 68, 28))}
mix = lambda a, b, t: tuple(int(x + (y - x) * t) for x, y in zip(a, b))

def type_(n):
    try: return ImageFont.truetype("Anton-Regular.ttf", n)
    except OSError: return ImageFont.load_default(size=n)

def fit(d, text, n, width):
    while n > 16 and d.textlength(text, font=type_(n)) > width: n -= 2
    return type_(n)

def piece(w, h, fill=(0, 0, 0, 0)):
    img = Image.new("RGBA", (w, h), fill)
    return img, ImageDraw.Draw(img)

def weave(size, colour):  # warp, weft and twill lines make flat colour read as cloth
    img = Image.new("RGB", size, colour)
    for sx, sy in ((1, 8), (8, 1)):
        threads = Image.effect_noise((size[0] // sx + 1, size[1] // sy + 1), 55).resize(size)
        img = ImageChops.overlay(img, Image.blend(Image.new("L", size, 128), threads, .6).convert("RGB"))
    twill = Image.new("L", size, 128)
    d = ImageDraw.Draw(twill)
    for k in range(-size[1], size[0], 5):
        d.line((k, 0, k + size[1], size[1]), fill=156, width=2)
    return ImageChops.overlay(img, twill.convert("RGB"))

def plaid(cloth, ink, step):
    img = Image.new("RGB", (W, H), cloth)
    d = ImageDraw.Draw(img, "RGBA")
    for start, width, alpha in ((0, .42, 140), (.6, .07, 205), (.76, .04, 150)):
        for k in range(0, H, step):
            a = k + start * step
            d.rectangle((a, 0, a + width * step, H), fill=(*ink, alpha))
            d.rectangle((0, a, W, a + width * step), fill=(*ink, alpha))
    return ImageChops.overlay(img, weave((W, H), (128, 128, 128)))

def torn(img, layer, pts, r):
    edge = []
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        n = max(2, int(math.hypot(x2 - x1, y2 - y1) // 12))
        edge += [(x1 + (x2 - x1) * i / n + r.uniform(-6, 6), y1 + (y2 - y1) * i / n + r.uniform(-6, 6)) for i in range(n)]
    mask = Image.new("L", img.size)
    ImageDraw.Draw(mask).polygon(edge, fill=255)
    img.paste((4, 6, 14), mask=ImageChops.offset(mask, 5, 9).filter(ImageFilter.GaussianBlur(10)).point(lambda v: v * 3 // 5))
    img.paste((232, 224, 208), mask=mask.filter(ImageFilter.GaussianBlur(4)).point(lambda v: 255 if v > 18 else 0))
    img.paste(layer, mask=mask)

def stick(img, art, x, y, angle=0, border=9, lift=12):  # die-cut edge, tilt and soft shadow
    if border:
        base = Image.new("RGBA", (art.width + border * 4, art.height + border * 4))
        base.paste(art, (border * 2, border * 2))
        grow = base.getchannel("A").filter(ImageFilter.GaussianBlur(border / 2)).point(lambda v: 255 if v > 10 else 0)
        art = Image.new("RGBA", base.size, (248, 246, 240, 255))
        art.putalpha(grow.filter(ImageFilter.SMOOTH))
        art.alpha_composite(base)
    art = art.rotate(angle, expand=True, resample=Image.Resampling.BICUBIC)
    shade = Image.new("L", (art.width + 60, art.height + 60))
    shade.paste(art.getchannel("A"), (30, 30))
    shade = shade.filter(ImageFilter.GaussianBlur(lift * .7)).point(lambda v: v * 11 // 20)
    left, top = int(x - art.width / 2), int(y - art.height / 2)
    sx, sy = left - 30 + lift // 2, top - 30 + lift
    img.paste((3, 4, 10), (sx, sy, sx + shade.width, sy + shade.height), shade)
    img.paste(art, (left, top), art)

def star(colour, size):
    s = size * 2
    pts = lambda out, inn: [(s / 2 + (inn if i % 2 else out) * math.sin(i * math.pi / 5),
                             s / 2 - (inn if i % 2 else out) * math.cos(i * math.pi / 5)) for i in range(10)]
    art, d = piece(s, s)
    mask = Image.new("L", (s, s))
    ImageDraw.Draw(mask).polygon(pts(s * .5, s * .23), fill=255)
    art.paste(weave((s, s), colour), mask=mask)
    ring = pts(s * .4, s * .19)
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        for i in range(0, 8, 2):
            d.line((x1 + (x2 - x1) * i / 8, y1 + (y2 - y1) * i / 8, x1 + (x2 - x1) * (i + 1) / 8, y1 + (y2 - y1) * (i + 1) / 8), fill=PAPER, width=4)
    return art.resize((size, size), Image.Resampling.LANCZOS)

def scribble(img, r):  # faded handwriting
    d = ImageDraw.Draw(img, "RGBA")
    for row in range(1050, H, 42):
        x = r.randint(-20, 30)
        while x < 640:
            n, amp = r.randint(18, 60), r.uniform(5, 10)
            d.line([(x + i * 2.6 + 5 * math.sin(i * 1.05), row + amp * math.sin(i * 1.05 + 1.3) * (1.8 if i % 13 == 0 else 1)) for i in range(n)],
                   fill=(226, 206, 166, 100), width=2, joint="curve")
            x += n * 2.6 + r.randint(16, 32)

def tcard(u, photo=None):
    r = random.Random()
    edition = r.choice([k for k in EDITIONS if k != LAST.get(u["id"])])
    LAST[u["id"]] = edition
    base, accent = EDITIONS[edition]
    safe = name(u).encode("ascii", "ignore").decode().strip()[:18] or "Telegram user"
    handle = "@" + u["username"] if u.get("username") else safe
    img = weave((W, H), base)
    torn(img, plaid(PAPER, accent, 64), [(250, -30), (940, -30), (940, 660), (820, 590), (755, 420), (560, 300), (350, 230)], r)
    torn(img, plaid((250, 230, 206), mix(accent, (255, 255, 255), .3), 34), [(650, -30), (940, -30), (940, 310), (790, 220)], r)
    letter = weave((W, H), mix(base, (8, 10, 28), .45))
    scribble(letter, r)
    torn(img, letter, [(-30, 1070), (260, 1105), (540, 1290), (640, 1530), (-30, 1530)], r)
    for i, ch in enumerate("TCARD"):  # cut-out magazine letters
        paper, ink = r.choice([(PAPER, INK), (accent, PAPER), (INK, PAPER), (PAPER, accent)])
        tile, d = piece(134, 188)
        j = lambda: r.randint(0, 9)
        d.polygon([(j(), j()), (134 - j(), j()), (134 - j(), 188 - j()), (j(), 188 - j())], fill=paper)
        d.text((67, 94), ch, font=type_(150), fill=ink, anchor="mm")
        stick(img, tile, 150 + i * 150, 148 + r.randint(-14, 14), r.uniform(-8, 8), 0, 14)
    card, d = piece(440, 520, (*PAPER, 255))  # instant photo with the user's own picture
    if photo:
        face = ImageOps.fit(Image.open(BytesIO(photo)).convert("RGB"), (396, 396))
    else:
        face = vgrad((396, 396), [(0, mix(base, (255, 255, 255), .3)), (1, accent)])
        ImageDraw.Draw(face).text((198, 198), safe[0].upper(), font=type_(230), fill=PAPER, anchor="mm")
    card.paste(face, (22, 22))
    d.text((220, 468), handle, font=fit(d, handle, 54, 396), fill=INK, anchor="mm")
    stick(img, card, 328, 548, r.uniform(-5, 3), 0, 20)
    tape, d = piece(200, 56)
    d.polygon([(8, 0), (192, 4), (200, 18), (190, 34), (198, 52), (4, 56), (12, 38), (0, 22)], fill=(232, 220, 182, 165))
    stick(img, tape, 328, 292, r.uniform(-7, 7), 0, 3)
    tag, d = piece(330, 220)
    d.rounded_rectangle((0, 0, 329, 219), 22, fill=accent)
    d.rectangle((12, 84, 317, 196), fill=PAPER)
    d.text((165, 43), "HELLO, I'M", font=type_(48), fill=PAPER, anchor="mm")
    d.text((165, 140), safe, font=fit(d, safe, 70, 286), fill=INK, anchor="mm")
    stick(img, tag, 685, 700, r.uniform(-9, 9))
    bubble, d = piece(280, 170)
    d.ellipse((0, 0, 279, 136), fill=PAPER)
    d.polygon([(62, 116), (40, 169), (122, 130)], fill=PAPER)
    line = r.choice(["DM ME", "FIND ME HERE", "IT'S ME", "SAVE MY ID"])
    d.text((140, 68), line, font=fit(d, line, 58, 222), fill=accent, anchor="mm")
    stick(img, bubble, 718, 365, r.uniform(-10, 10), 6)
    ticket, d = piece(790, 224)
    d.rounded_rectangle((0, 0, 789, 223), 20, fill=PAPER)
    for x in (0, 789):
        d.ellipse((x - 27, 85, x + 27, 139), fill=(0, 0, 0, 0))
    d.text((48, 16), "TELEGRAM ID PASS", font=type_(40), fill=accent)
    d.text((48, 72), str(u["id"]), font=fit(d, str(u["id"]), 118, 520), fill=INK)
    for y in range(12, 214, 20):
        d.line((598, y, 598, y + 10), fill=(140, 132, 120), width=3)
    x = 622
    while x < 750:
        bar = r.choice((2, 3, 6))
        d.rectangle((x, 30, x + bar, 164), fill=INK)
        x += bar + r.choice((3, 5))
    d.text((687, 193), "ADMIT ONE", font=type_(28), fill=INK, anchor="mm")
    stick(img, ticket, 450, 968, r.uniform(-3, 3), 0, 16)
    news, d = piece(430, 340, (222, 216, 202, 255))
    d.text((215, 34), "THE DAILY ID", font=type_(46), fill=INK, anchor="mm")
    d.line((16, 66, 414, 66), fill=INK, width=4)
    head = r.choice(["LOCAL LEGEND SPOTTED", "NEW PROFILE JUST DROPPED", "MAIN CHARACTER ARRIVES"])
    d.text((215, 101), head, font=fit(d, head, 50, 396), fill=INK, anchor="mm")
    d.text((215, 142), f"On Telegram since about {era(u['id'])}", font=type_(24), fill=(74, 68, 60), anchor="mm")
    for col in (18, 226):
        for y in range(172, 326, 13):
            d.line((col, y, col + r.randint(140, 186), y), fill=(126, 120, 108), width=4)
    stick(img, news, 252, 1262, r.uniform(-7, -3), 0, 14)
    q = qrcode.QRCode(border=2)
    q.add_data(f"https://t.me/{u['username']}" if u.get("username") else f"tg://user?id={u['id']}")
    qr = q.make_image(fill_color=INK, back_color="white").get_image().convert("RGB")
    code_art, d = piece(272, 334, (255, 255, 255, 255))
    code_art.paste(qr.resize((236, 236), Image.Resampling.NEAREST), (18, 18))
    d.text((136, 294), "SCAN ME", font=type_(56), fill=accent, anchor="mm")
    stick(img, code_art, 704, 1258, r.uniform(-3, 4), 0, 16)
    label, d = piece(660, 72)
    d.rounded_rectangle((0, 0, 659, 71), 10, fill=INK)
    for x in range(16, 640, 22):
        d.line((x, 9, x + 12, 9), fill=PAPER, width=2)
        d.line((x, 62, x + 12, 62), fill=PAPER, width=2)
    text = f"{BRAND}  |  {HANDLE}"
    d.text((330, 36), text, font=fit(d, text, 34, 600), fill=PAPER, anchor="mm")
    stick(img, label, 450, 1454, r.uniform(-1.5, 1.5), 0, 8)
    stick(img, star(accent, 150), 80, 345, r.randint(-30, 30))
    stick(img, star(mix(base, (255, 255, 255), .5), 118), 832, 852, r.randint(-30, 30))
    for k in (0, 1):
        bolt, d = piece(90, 170)
        d.polygon([(48, 0), (8, 95), (40, 95), (22, 169), (84, 62), (50, 62), (80, 0)], fill=accent)
        stick(img, bolt.resize((62, 118)), 776 + k * 56, 500 + k * 34, r.randint(-14, 14), 6)
    swirl, d = piece(150, 150)
    d.ellipse((0, 0, 149, 149), fill=accent)
    d.line([(75 + a * .52 * math.cos(a / 10), 75 + a * .52 * math.sin(a / 10)) for a in range(8, 135)], fill=PAPER, width=11, joint="curve")
    stick(img, swirl, 56, 778, r.randint(0, 359), 6)
    mark, d = piece(120, 140)
    d.text((60, 70), "?!", font=type_(120), fill=accent, anchor="mm")
    stick(img, mark, 612, 505, r.randint(-14, 14), 7)
    img = Image.blend(img, ImageChops.overlay(img, Image.effect_noise((W, H), 22).convert("RGB")), .3)
    img.paste((6, 6, 14), mask=Image.radial_gradient("L").resize((W, H)).point(lambda v: max(0, v - 150)))
    out = BytesIO()
    ImageEnhance.Color(img).enhance(1.08).save(out, "JPEG", quality=93)
    return out.getvalue()

async def avatar(uid):
    ph = await api("getUserProfilePhotos", user_id=uid, limit=1) or {}
    if not ph.get("photos"): return None
    f = await api("getFile", file_id=ph["photos"][0][-1]["file_id"])
    if not f: return None
    try:
        async with http.get(f"https://api.telegram.org/file/bot{TOKEN}/{f['file_path']}") as res:
            return await res.read() if res.status == 200 else None
    except Exception as ex:
        print("avatar:", type(ex).__name__)

def vgrad(size, stops):
    col = Image.new("RGB", (1, 256))
    for y in range(256):
        t = y / 255
        for (p, a), (q, b) in zip(stops, stops[1:]):
            if p <= t <= q:
                col.putpixel((0, y), mix(a, b, (t - p) / (q - p)))
                break
    return col.resize(size)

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
    if d != "tcard":
        if "photo" in msg:
            await drop(chat, msg["message_id"])  # the TCARD leaves with its button
        else:  # keep lookup history, remove only the used My ID button
            rows = [[x for x in row if x.get("callback_data") != "home"]
                    for row in msg.get("reply_markup", {}).get("inline_keyboard", [])]
            await api("editMessageReplyMarkup", chat_id=chat, message_id=msg["message_id"],
                      reply_markup={"inline_keyboard": [row for row in rows if row]})
        return await home(chat, u)
    await api("sendChatAction", chat_id=chat, action="upload_photo")
    png = await asyncio.to_thread(tcard, u, await avatar(u["id"]))
    await replace(chat, "tcard", "sendPhoto", file=("photo", "tcard.jpg", png), caption=f"🪪 {LAST[u['id']].title()} edition", reply_markup=BACK)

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
    yield
    await http.close()

app = web.Application()
app.add_routes([web.get("/", page), web.get("/api/status", status), web.post("/webhook", hook)])
app.cleanup_ctx.append(life)
web.run_app(app, host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
