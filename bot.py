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

# Original art. Painted at double size, then shrunk for smooth edges. Every card is randomised.
hsv = lambda hue, sat, val: tuple(int(c * 255) for c in colorsys.hsv_to_rgb(hue % 1, sat, val))
P = lambda *pts: [(x * 2, y * 2) for x, y in pts]
box = lambda x, y, rx, ry=None: (2 * (x - rx), 2 * (y - (ry or rx)), 2 * (x + rx), 2 * (y + (ry or rx)))
done = lambda img: img.resize((W, H), Image.Resampling.LANCZOS)

def canvas(*colours):
    img = vgrad((2 * W, 2 * H), [(i / (len(colours) - 1), c) for i, c in enumerate(colours)])
    return img, ImageDraw.Draw(img, "RGBA")

def dot(d, x, y, rad, colour):
    d.ellipse(box(x, y, rad), fill=colour)

def stroke(d, pts, colour, width):
    d.line(P(*pts), fill=colour, width=int(width * 2), joint="curve")

def spline(pts, steps=60):
    p, out = [pts[0], *pts, pts[-1]], []
    for a, b, c, e in zip(p, p[1:], p[2:], p[3:]):
        for i in range(steps):
            t = i / steps
            out.append(tuple(.5 * (2 * b[k] + (c[k] - a[k]) * t + (2 * a[k] - 5 * b[k] + 4 * c[k] - e[k]) * t * t
                                   + (3 * b[k] - a[k] - 3 * c[k] + e[k]) * t ** 3) for k in (0, 1)))
    return out + [pts[-1]]

def blossom(d, x, y, rad, r):
    start = r.uniform(0, math.tau)
    for k in range(5):
        a = start + k * math.tau / 5
        dot(d, x + rad * .62 * math.cos(a), y + rad * .62 * math.sin(a), rad * .52, (255, 190, 210, 235))
    dot(d, x, y, rad * .3, (214, 52, 110))
    dot(d, x, y, rad * .12, (255, 222, 120))

def dragon(r):
    base = r.choice([(160, 4, 20), (4, 66, 54), (14, 22, 74), (66, 6, 76)])
    img, d = canvas(base, mix(base, (0, 0, 0), .75))
    glow(img, box(975, 290, 290), (255, 150, 40), 150, 160)
    for _ in range(11):
        x, y = r.randint(660, 1280), r.randint(40, 720)
        for k in range(7):
            dot(d, x + k * 24 - 72, y + r.randint(-12, 6), r.randint(14, 30), (255, 216, 140, 24))
    j = lambda: r.randint(-22, 22)
    path = spline([(700, 700), (890, 545 + j()), (1100, 540 + j()), (1215, 385), (1190 + j(), 205),
                   (1060, 130 + j()), (955, 190), (955, 295), (868, 315)])
    n = len(path)
    rad = lambda i: 6 + 32 * min(1, i / (n * .55))
    def way(i):
        a, b = path[max(i - 4, 0)], path[min(i + 4, n - 1)]
        length = math.hypot(b[0] - a[0], b[1] - a[1]) or 1
        return (b[0] - a[0]) / length, (b[1] - a[1]) / length
    gold, dark, flame = (240, 182, 50), (88, 36, 2), (255, 84, 26)
    for i in range(20, n - 20, 13):  # dorsal flames
        (x, y), (tx, ty), w = path[i], way(i), rad(i)
        nx, ny = -ty, tx
        d.polygon(P((x + nx * w * .7 - tx * w * .5, y + ny * w * .7 - ty * w * .5), (x + nx * w * 1.9 - tx * w * .8, y + ny * w * 1.9 - ty * w * .8),
                    (x + nx * w * .7 + tx * w * .5, y + ny * w * .7 + ty * w * .5)), fill=flame, outline=dark)
    for i in (int(n * .28), int(n * .55), int(n * .8)):  # legs and claws
        (x, y), (tx, ty), w = path[i], way(i), rad(i)
        knee = (x + ty * w * 1.7, y - tx * w * 1.7)
        foot = (knee[0] + tx * w, knee[1] + ty * w)
        stroke(d, [(x, y), knee, foot], (206, 140, 26), w * .55)
        heading = math.atan2(foot[1] - knee[1], foot[0] - knee[0])
        for turn in (-1, -.35, .35, 1):
            stroke(d, [foot, (foot[0] + w * .8 * math.cos(heading + turn), foot[1] + w * .8 * math.sin(heading + turn))], (255, 240, 200), 4)
    for i, (x, y) in enumerate(path):
        dot(d, x, y, rad(i) + 3, dark)
    for i, (x, y) in enumerate(path):
        dot(d, x, y, rad(i), gold)
    for i in range(0, n, 6):  # belly plates and scales
        (x, y), (tx, ty), w = path[i], way(i), rad(i)
        nx, ny = -ty, tx
        stroke(d, [(x - nx * w * .35, y - ny * w * .35), (x - nx * w * .92, y - ny * w * .92)], (255, 232, 160), 5)
        back = math.degrees(math.atan2(-ty, -tx))
        for off in (-.05, .38, .74):
            d.arc(box(x + nx * w * off, y + ny * w * off, max(3, w * .25)), back - 85, back + 85, fill=dark, width=4)
    (hx, hy), (fx, fy) = path[-1], way(n - 1)
    at = lambda u, v: (hx + u * fx - v * fy, hy + u * fy + v * fx)
    shape = lambda colour, *pts: d.polygon(P(*[at(u, v) for u, v in pts]), fill=colour, outline=dark)
    for tip in ((-112, 66), (-130, 14), (-108, -58)):
        shape(flame, (-8, tip[1] * .4 + 20), tip, (-30, tip[1] * .2 - 14))
    for shift in (0, 24):
        stroke(d, [at(shift - 8, 40), at(shift - 48, 74), at(shift - 108, 82)], (255, 236, 196), 9)
        stroke(d, [at(shift - 48, 74), at(shift - 58, 112)], (255, 236, 196), 7)
    shape((170, 12, 18), (0, 4), (112, 16), (100, -44), (0, -30))
    shape(gold, (-34, 38), (6, 52), (44, 36), (90, 30), (112, 42), (132, 24), (122, 6), (70, 4), (10, -2), (-34, -26))
    shape((222, 158, 36), (-28, -18), (22, -26), (62, -44), (104, -40), (98, -56), (50, -60), (-4, -52), (-34, -34))
    for u in (40, 62, 84, 108):
        shape((255, 250, 235), (u, 5), (u + 12, 5), (u + 6, -12))
        shape((255, 250, 235), (u - 4, -42), (u + 6, -42), (u + 1, -27))
    stroke(d, [at(14, -18), at(58, -28), at(96, -18), at(122, -26)], (240, 60, 60), 7)
    dot(d, *at(40, 26), 13, (255, 255, 240))
    dot(d, *at(44, 26), 7, (20, 4, 0))
    dot(d, *at(46, 30), 2, (255, 255, 255))
    stroke(d, [at(18, 42), at(42, 45), at(66, 34)], dark, 7)
    for pts in (((116, 36), (156, 70), (128, 116), (52, 122)), ((104, -46), (146, -80), (98, -118), (24, -102))):
        stroke(d, spline([at(u, v) for u, v in pts], 20), (255, 228, 160), 4)
    px, py = at(178, -12)
    glow(img, box(px, py, 58), (255, 250, 220), 40, 220)
    dot(d, px, py, 25, (255, 248, 222))
    dot(d, px - 8, py - 8, 8, (255, 255, 255))
    return done(img)

def tide(r):
    img, d = canvas(*r.choice([((248, 228, 192), (232, 156, 116)), ((250, 214, 170), (212, 108, 108)), ((208, 224, 228), (118, 154, 190))]))
    dot(d, r.randint(940, 1130), 215, 125, (212, 40, 32))
    d.polygon(P((600, 580), (930, 252), (975, 270), (1012, 250), (1340, 580)), fill=(42, 62, 102))
    d.polygon(P((846, 335), (930, 252), (975, 270), (1012, 250), (1098, 335), (1052, 322), (1014, 355), (975, 318), (930, 360), (894, 325)), fill=(248, 246, 240))
    for row, colour in enumerate([(70, 122, 170), (36, 84, 142), (16, 52, 108), (8, 30, 74)]):
        base, phase = 500 + row * 66, r.uniform(0, 6)
        crest = [(x, base - 54 * abs(math.sin(x / 130 + phase)) ** 1.6) for x in range(-20, 1320, 8)]
        d.polygon(P(*crest, (1320, 800), (-20, 800)), fill=colour)
        stroke(d, crest, (236, 244, 248), 5)
        for x, y in crest[::2]:
            if y < base - 40:
                for _ in range(6):
                    dot(d, x + r.randint(-26, 26), y + r.randint(-18, 8), r.randint(2, 6), (245, 250, 252))
        for x in range(-20 + row % 2 * 30, 1320, 60):
            for rad in (28, 18, 8):
                d.arc(box(x, base + 38, rad), 180, 360, fill=(160, 198, 226, 100), width=4)
    return done(img)

def torii(r):
    img, d = canvas(r.choice([(36, 14, 76), (10, 24, 72), (78, 8, 58)]), (216, 76, 112), (255, 178, 130))
    glow(img, box(975, 240, 190), (255, 210, 190), 90, 190)
    dot(d, 975, 240, 135, (255, 236, 214))
    red, dark = (192, 30, 26), (54, 8, 12)
    d.polygon(P((866, 250), (894, 250), (886, 525), (854, 525)), fill=red)
    d.polygon(P((1056, 250), (1084, 250), (1096, 525), (1064, 525)), fill=red)
    d.polygon(P((782, 190), (840, 212), (975, 220), (1110, 212), (1168, 190), (1154, 230), (1100, 244), (850, 244), (796, 230)), fill=dark)
    d.rectangle(P((812, 244), (1138, 266)), fill=red)
    d.rectangle(P((832, 302), (1118, 325)), fill=red)
    d.rectangle(P((960, 266), (990, 302)), fill=dark)
    water = ImageOps.flip(img.crop((0, 544, 2 * W, 1040))).filter(ImageFilter.GaussianBlur(4))
    img.paste(Image.blend(water, Image.new("RGB", water.size, (16, 8, 40)), .42), (0, 1040))
    for _ in range(700):
        x, y, n = r.randrange(2 * W), r.randrange(1040, 2 * H - 3), r.randint(20, 110)
        img.paste(img.crop((x, y, x + n, y + 3)), (x + r.randint(-14, 14), y))
    for pts, width in (([(1290, 60), (1160, 105), (1060, 72), (940, 110)], 13), ([(1160, 105), (1140, 180), (1085, 225)], 8)):
        line = spline(pts, 20)
        stroke(d, line, (40, 10, 14), width)
        for x, y in line[::3]:
            blossom(d, x + r.randint(-24, 24), y + r.randint(-22, 22), r.randint(10, 19), r)
    for _ in range(110):
        d.ellipse(box(r.randint(600, 1270), r.randint(80, 740), r.randint(3, 7), r.randint(2, 4)), fill=(255, 192, 212, r.randint(120, 240)))
    return done(img)

def koi(r):
    img, d = canvas((6, 74, 82), (2, 24, 40))
    for _ in range(14):
        x, y = r.randint(0, 1280), r.randint(0, 768)
        for k in (30, 56, 86):
            d.ellipse(box(x, y, k, k * .65), outline=(170, 240, 230, 34), width=4)
    for cx, cy, turn, size in ((930, 225, r.uniform(.2, .9), 1.2), (1085, 370, r.uniform(3.3, 4.0), 1.05), (770, 600, r.uniform(-.5, .3), .9)):
        phase, c, q = r.uniform(0, 6), math.cos(turn), math.sin(turn)
        at = lambda u, v: (cx + (u * c - v * q) * size, cy + (u * q + v * c) * size)
        spine = [(u, 20 * math.sin(u / 58 + phase)) for u in range(-100, 91, 4)]
        width = lambda u: 36 * math.sin(math.pi * ((u + 100) / 190 * .82 + .1)) ** .9
        for u, v in spine:
            x, y = at(u, v)
            dot(d, x + 20, y + 28, width(u) * size, (0, 10, 18, 22))
        tu, tv = spine[0]
        d.polygon(P(at(tu + 8, tv), at(tu - 72, tv - 46), at(tu - 48, tv), at(tu - 72, tv + 46)), fill=(255, 232, 214, 165))
        for side in (-1, 1):
            d.polygon(P(at(32, side * 28), at(-10, side * 80), at(2, side * 24)), fill=(255, 232, 214, 150))
        for u, v in spine:
            dot(d, *at(u, v), width(u) * size, (238, 232, 222))
        colour = r.choice([(232, 88, 20), (212, 36, 28), (238, 150, 28)])
        for u, v in r.sample(spine[6:-6], 4):
            dot(d, *at(u, v + r.randint(-8, 8)), width(u) * size * r.uniform(.45, .75), colour)
        stroke(d, [at(u, v) for u, v in spine[4:-10]], (255, 255, 255, 80), 5)
        for side in (-1, 1):
            dot(d, *at(72, spine[-6][1] + side * 15), 5 * size, (16, 16, 20))
    for _ in range(7):
        x, y, rad, a = r.randint(740, 1280), r.choice((r.randint(30, 130), r.randint(440, 740))), r.randint(34, 70), r.randrange(360)
        d.pieslice(box(x, y, rad), a, a + 328, fill=(36, 122, 76), outline=(130, 196, 130))
        for k in range(30, 300, 45):
            stroke(d, [(x, y), (x + rad * .85 * math.cos(math.radians(a + k)), y + rad * .85 * math.sin(math.radians(a + k)))], (130, 196, 130, 150), 2)
    blossom(d, 1190, 150, 42, r)
    return done(img)

def ink(r):
    img, d = canvas((244, 236, 216), (220, 206, 178))
    dot(d, r.randint(920, 1140), 185, 72, (198, 44, 30))
    for base, tone in ((450, (146, 154, 148)), (560, (86, 96, 96)), (690, (26, 34, 38))):
        peaks = [(r.randint(620, 1320), r.randint(110, 270), r.randint(45, 110)) for _ in range(4)] + [(r.randint(0, 500), 120, 100)]
        ridge = [(x, base - max(t * math.exp(-((x - m) / s) ** 2) for m, t, s in peaks) + r.uniform(-6, 6)) for x in range(-10, 1300, 7)]
        d.polygon(P(*ridge, (1300, 800), (-10, 800)), fill=tone)
        glow(img, box(640, base + 25, 820, 48), (236, 228, 208), 70, 215)
    for _ in range(7):
        x, y, s = r.randint(760, 1120), r.randint(90, 270), r.randint(8, 16)
        for side in (-1, 1):
            stroke(d, [(x + side * s * 2, y - s * .2), (x + side * s, y - s * .7), (x, y)], (34, 36, 40), 3)
    for x in (1224, 1262):
        for y in range(90, 760, 96):
            stroke(d, [(x + (y % 5), y), (x + (y % 7), y + 88)], (38, 76, 52), 15)
            a = r.uniform(2.4, 3.9)
            for spread in (-.3, 0, .3):
                tip = (x + 92 * math.cos(a + spread), y + 92 * math.sin(a + spread))
                mid = (x + 44 * math.cos(a + spread), y + 44 * math.sin(a + spread))
                d.polygon(P((x, y), (mid[0] + 7, mid[1] - 9), tip, (mid[0] - 7, mid[1] + 9)), fill=(30, 68, 44, 225))
    return done(img)

def burst(r):
    hue = r.random()
    img, d = canvas(hsv(hue, .92, .34), hsv(hue + .09, .95, .07))
    cx, cy = 975, 285
    polar = lambda a, n: (cx + n * math.cos(a), cy + n * math.sin(a))
    for _ in range(190):
        a, wide = r.uniform(0, math.tau), r.uniform(.003, .014)
        d.polygon(P(polar(a, r.uniform(180, 340)), polar(a - wide, 1500), polar(a + wide, 1500)), fill=(255, 255, 255, r.randint(30, 130)))
    glow(img, box(cx, cy, 185), hsv(hue + .1, .8, 1), 110, 235)
    glow(img, box(cx, cy, 80), (255, 255, 240), 60, 245)
    for _ in range(8):
        a, line = r.uniform(0, math.tau), [(cx, cy)]
        for n in range(45, 320, 38):
            line.append(polar(a + r.uniform(-.17, .17), n))
        stroke(d, line, (*hsv(hue + .5, .5, 1), 90), 11)
        stroke(d, line, (255, 255, 255), 3)
    for _ in range(46):
        x, y = polar(r.uniform(0, math.tau), r.uniform(130, 420))
        s = r.randint(5, 24)
        rock = [(x + r.uniform(-s, s), y - s), (x + s, y + r.uniform(-s, s) * .5), (x + r.uniform(-s, s), y + s), (x - s, y)]
        d.polygon(P(*rock), fill=(22, 12, 24))
        stroke(d, [rock[3], rock[0], rock[1]], hsv(hue + .1, .45, 1), 2)
    return done(img)

THEMES = {"GOLD DRAGON": dragon, "GREAT TIDE": tide, "TORII DUSK": torii, "KOI POND": koi, "INK PEAKS": ink, "POWER BURST": burst}

def rounded(size, radius):
    mask = Image.new("L", size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius, fill=255)
    return mask

def tcard(u):
    r = random.Random()
    theme = r.choice([t for t in THEMES if t != LAST.get(u["id"])])
    LAST[u["id"]] = theme
    art = THEMES[theme](r)
    art = Image.blend(art, ImageChops.overlay(art, Image.effect_noise((W, H), 18).convert("RGB")), .3)
    panel_box = (52, 52, 700, 716)  # frosted glass panel, leaving the art visible
    glass = art.crop(panel_box).filter(ImageFilter.GaussianBlur(24))
    art.paste(Image.blend(glass, Image.new("RGB", glass.size, (8, 8, 20)), .42), panel_box[:2], rounded(glass.size, 36))
    chip = vgrad((104, 80), GOLD)
    c = ImageDraw.Draw(chip)
    for line in ((0, 27, 34, 27), (0, 53, 34, 53), (70, 27, 104, 27), (70, 53, 104, 53), (34, 0, 34, 80), (70, 0, 70, 80)):
        c.line(line, fill=(120, 82, 24), width=2)
    art.paste(chip, (100, 104), rounded(chip.size, 16))
    d = ImageDraw.Draw(art, "RGBA")
    d.rounded_rectangle(panel_box, 36, outline=(255, 255, 255, 80), width=2)
    safe = name(u).encode("ascii", "ignore").decode().strip()[:18] or "Telegram user"
    for x, y, n, alpha, text in ((232, 108, 70, 255, "TCARD"), (100, 252, 58, 255, safe), (102, 372, 24, 170, "TELEGRAM ID"),
                                 (100, 526, 40, 235, "@" + u["username"] if u.get("username") else ""),
                                 (100, 586, 30, 190, f"Joined about {era(u['id'])}"),
                                 (100, 656, 26, 170, f"USER INFO - ID BOT  |  {HANDLE}")):
        d.text((x, y), text, font=font(n), fill=(255, 255, 255, alpha))
    number = Image.new("L", art.size)
    ImageDraw.Draw(number).text((100, 408), str(u["id"]), font=font(88), fill=255, stroke_width=2, stroke_fill=255)
    foil(art, number, 3)
    d = ImageDraw.Draw(art, "RGBA")
    d.text((W - 58, 66), theme, font=font(28), fill=(0, 0, 0, 210), anchor="ra")
    d.text((W - 60, 64), theme, font=font(28), fill=(255, 255, 255, 220), anchor="ra")
    q = qrcode.QRCode(border=2)
    q.add_data(f"https://t.me/{u['username']}" if u.get("username") else f"tg://user?id={u['id']}")
    qr = q.make_image(fill_color=(12, 12, 24), back_color="white").get_image().convert("RGB")
    d.rounded_rectangle((1008, 504, 1220, 716), 22, fill="white")
    art.paste(qr.resize((190, 190), Image.Resampling.NEAREST), (1019, 515))
    sheen = Image.new("L", art.size)
    ImageDraw.Draw(sheen).polygon([(330, 0), (640, 0), (250, H), (0, H), (0, 500)], fill=20)
    art.paste((255, 255, 255), mask=sheen.filter(ImageFilter.GaussianBlur(40)))
    size = (W + 96, H + 96)  # the finished card resting on a soft backdrop with a shadow
    table = Image.blend(art.resize(size).filter(ImageFilter.GaussianBlur(36)), Image.new("RGB", size), .55)
    shadow = Image.new("L", size)
    ImageDraw.Draw(shadow).rounded_rectangle((52, 72, W + 52, H + 72), 46, fill=190)
    table.paste((0, 0, 0), mask=shadow.filter(ImageFilter.GaussianBlur(24)))
    table.paste(art, (48, 48), rounded(art.size, 46))
    ImageDraw.Draw(table, "RGBA").rounded_rectangle((48, 48, W + 47, H + 47), 46, outline=(255, 255, 255, 120), width=2)
    out = BytesIO()
    ImageEnhance.Color(table).enhance(1.12).save(out, "JPEG", quality=93)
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
    png = await asyncio.to_thread(tcard, u)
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
