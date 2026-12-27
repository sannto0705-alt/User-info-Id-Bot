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
async def drop(chat, mid):  # delete the real bubble untouched, so the app can animate it
    if mid: await api("deleteMessage", chat_id=chat, message_id=int(mid))

async def replace(chat, slot, method="sendMessage", **p):
    old = await db("HGET", slot, chat)
    keep_first = slot == "anchor"  # the keyboard must never disappear, so send its successor first
    if old and not keep_first:
        await drop(chat, old)
        await asyncio.sleep(.7)  # let the animation play before the chat moves
    msg = await api(method, chat_id=chat, **p)
    if msg:
        await db("HSET", slot, chat, msg["message_id"])
        if keep_first: await drop(chat, old)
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
W, H = 1280, 808  # real card proportions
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

def face_of(safe, photo, size, tint):
    if photo: return ImageOps.fit(Image.open(BytesIO(photo)).convert("RGB"), (size, size))
    img = Image.new("RGB", (size, size), tint)
    ImageDraw.Draw(img).text((size / 2, size / 2), safe[0].upper(), font=type_(size * 3 // 5), fill=PAPER, anchor="mm")
    return img

def words(text, size, fill, outline=None, width=0, lean=0, room=1200):
    f = type_(size)
    while size > 20 and f.getlength(text) > room:
        size -= 4
        f = type_(size)
    l, t, right, b = f.getbbox(text, stroke_width=width)
    art, d = piece(int(right - l) + 8, int(b - t) + 8)
    d.text((4 - l, 4 - t), text, font=f, fill=fill, stroke_width=width, stroke_fill=outline)
    if not lean: return art
    return art.transform((art.width + int(art.height * lean), art.height), Image.Transform.AFFINE,
                         (1, lean, -lean * art.height, 0, 1, 0), Image.Resampling.BICUBIC)

def put(img, art, x, y):
    img.paste(art, (int(x), int(y)), art)

def halftone(img, tone, colour, gap=11):  # print dots whose size follows the tone
    d, px = ImageDraw.Draw(img), tone.resize((W // gap + 2, H // gap + 2)).load()
    for j in range(H // gap + 1):
        for i in range(W // gap + 1):
            x, y, n = i * gap + j % 2 * gap // 2, j * gap, px[i, j] / 255 * gap * .62
            if n > .9: d.ellipse((x - n, y - n, x + n, y + n), fill=colour)

def cross_stitch(art, cell=8):
    small = art.resize((W // cell, H // cell), Image.Resampling.BILINEAR)
    out, px = Image.new("RGB", (W, H), (14, 12, 14)), small.load()
    d = ImageDraw.Draw(out)
    for y in range(small.height):
        for x in range(small.width):
            c, X, Y = px[x, y], x * cell, y * cell
            d.line((X + 1, Y + 1, X + 7, Y + 7), fill=tuple(v * 6 // 10 for v in c), width=4)
            d.line((X + 7, Y + 1, X + 1, Y + 7), fill=c, width=4)
            d.line((X + 6, Y + 2, X + 4, Y + 4), fill=tuple(min(255, v + 45) for v in c))
    return out

def stitch_card(img, i, r):
    art = Image.new("RGB", (W, H), (20, 14, 20))
    d = ImageDraw.Draw(art)
    for x in range(-H, W, 90):
        d.line((x, H, x + H, 0), fill=(40, 34, 46), width=34)
    d.ellipse((760, 30, 1220, 490), fill=r.choice([(194, 24, 34), (216, 96, 22), (158, 20, 78)]))
    for _ in range(14):
        x, y = r.randint(0, W), r.randint(0, H)
        for n in (62, 38, 16):
            d.arc((x - n, y - n, x + n, y + n), r.randint(0, 180), r.randint(280, 420), fill=(116, 124, 136), width=10)
    for row, colour in enumerate([(138, 16, 30), (100, 10, 26), (62, 8, 22)]):
        pts = [(x, 590 + row * 76 - 44 * abs(math.sin(x / 110 + row * 2))) for x in range(0, W + 40, 20)]
        d.polygon(pts + [(W, H), (0, H)], fill=colour)
        d.line(pts, fill=(214, 196, 164), width=12)
    d.line([(1290, 70), (1100, 170), (990, 130), (860, 230)], fill=(108, 68, 46), width=22)
    for bx, by in ((1180, 130), (1070, 190), (990, 120), (900, 220), (1240, 230)):
        for k in range(5):
            x, y = bx + 24 * math.cos(k * 1.257), by + 24 * math.sin(k * 1.257)
            d.ellipse((x - 20, y - 20, x + 20, y + 20), fill=(244, 196, 206))
        d.ellipse((bx - 12, by - 12, bx + 12, by + 12), fill=(176, 20, 56))
    img.paste(cross_stitch(art))
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle((48, 452, 930, 770), 24, fill=(12, 8, 10, 228))
    for x in range(70, 900, 30):
        d.line((x, 466, x + 16, 466), fill=PAPER, width=4)
        d.line((x, 756, x + 16, 756), fill=PAPER, width=4)
    d.rectangle((56, 56, 402, 402), fill=PAPER)
    img.paste(i["face"].resize((322, 322)), (68, 68))
    put(img, words("TCARD", 128, PAPER, INK, 7), 440, 60)
    put(img, words(i["safe"], 84, PAPER, room=820), 84, 486)
    put(img, words(i["id"], 112, (240, 70, 70)), 84, 590)
    put(img, words(f"{i['handle']}  /  SINCE {i['era']}", 32, PAPER, room=820), 86, 714)
    d.rectangle((988, 528, 1224, 764), fill=PAPER)
    img.paste(i["qr"].resize((216, 216), Image.Resampling.NEAREST), (998, 538))

def halftone_card(img, i, r):
    acid = r.choice([(40, 255, 70), (255, 40, 150), (0, 224, 255), (255, 148, 0)])
    img.paste((6, 8, 7), (0, 0, W, H))
    tone = Image.new("L", (W, H))
    d = ImageDraw.Draw(tone)
    for _ in range(5):
        x, y, big, spin = r.randint(0, W), r.randint(0, H), r.randint(230, 480), r.uniform(0, 6)
        d.polygon([(x + (big if k % 2 == 0 else big * .34) * math.cos(spin + k * math.pi / 5),
                    y + (big if k % 2 == 0 else big * .34) * math.sin(spin + k * math.pi / 5)) for k in range(10)], fill=r.randint(120, 230))
    halftone(img, tone.filter(ImageFilter.GaussianBlur(30)), acid)
    d = ImageDraw.Draw(img, "RGBA")
    for _ in range(80):
        x, y = r.randint(0, W), r.randint(0, H)
        d.line((x, y, x + r.randint(-20, 60), y + r.randint(10, 130)), fill=(255, 255, 255, r.randint(20, 80)))
    put(img, words(i["safe"].upper(), 170, acid, (6, 8, 7), 12, .2, room=690).rotate(90, expand=True), 1070, 30)
    put(img, words("TCARD", 150, (255, 255, 255), acid, 7, .22), 48, 36)
    d.rectangle((54, 252, 378, 576), fill=acid)
    img.paste(i["face"].resize((304, 304)), (64, 262))
    put(img, words(i["handle"], 66, (255, 255, 255), INK, 6, room=380), 410, 300)
    put(img, words(f"SINCE {i['era']}", 42, acid, INK, 4), 412, 408)
    put(img, words(i["id"], 156, acid, (255, 255, 255), 5, .22, room=920), 52, 596)
    d.rectangle((810, 300, 1042, 532), fill=acid)
    img.paste(i["qr"].resize((212, 212), Image.Resampling.NEAREST), (820, 310))

def comic_card(img, i, r):
    ink = r.choice([(184, 16, 30), (20, 82, 170), (110, 30, 140), (0, 120, 96)])
    cream, black = (246, 234, 208), (14, 12, 14)
    img.paste(cream, (0, 0, W, H))
    halftone(img, Image.linear_gradient("L").resize((W, H)).point(lambda v: v // 2), ink, 12)
    def frame(pts, layer):
        mask = Image.new("L", (W, H))
        ImageDraw.Draw(mask).polygon(pts, fill=255)
        img.paste(layer, mask=mask)
        ImageDraw.Draw(img).line(pts + pts[:2], fill=black, width=11, joint="curve")
    layer = Image.new("RGB", (W, H), black)
    layer.paste(i["face"].resize((520, 520)), (10, 20))
    frame([(30, 30), (492, 30), (440, 536), (30, 536)], layer)
    layer = Image.new("RGB", (W, H), ink)
    d = ImageDraw.Draw(layer)
    for _ in range(130):
        a, wide = r.uniform(0, math.tau), r.uniform(.006, .02)
        at = lambda ang, n: (880 + n * math.cos(ang), 164 + n * math.sin(ang))
        d.polygon([at(a, r.uniform(170, 320)), at(a - wide, 900), at(a + wide, 900)], fill=cream)
    frame([(520, 30), (1250, 30), (1250, 298), (492, 298)], layer)
    tag = words(i["safe"], 112, (255, 255, 255), black, 9, .12, room=640)
    put(img, tag, 878 - tag.width / 2, 164 - tag.height / 2)
    frame([(490, 322), (1250, 322), (1250, 536), (469, 536)], Image.new("RGB", (W, H), cream))
    put(img, words("TELEGRAM ID", 34, ink), 516, 338)
    put(img, words(i["id"], 144, black, room=710), 514, 386)
    frame([(30, 562), (1250, 562), (1250, 778), (30, 778)], Image.new("RGB", (W, H), black))
    put(img, words("TCARD", 92, cream, ink, 6, .2), 60, 584)
    put(img, words(i["handle"], 54, cream, room=430), 370, 594)
    put(img, words(f"ON TELEGRAM SINCE {i['era']}", 30, cream), 372, 690)
    d = ImageDraw.Draw(img)
    d.polygon([(910 + (125 if k % 2 == 0 else 88) * math.cos(k * math.pi / 12), 668 + (96 if k % 2 == 0 else 66) * math.sin(k * math.pi / 12))
               for k in range(24)], fill=(255, 224, 60), outline=black)
    d.text((910, 668), "IT'S ME!", font=type_(52), fill=black, anchor="mm")
    img.paste(i["qr"].resize((192, 192), Image.Resampling.NEAREST), (1042, 574))

def sticker_card(img, i, r):
    dark, mid, light = r.choice([((14, 52, 36), (64, 132, 88), (232, 224, 182)), ((38, 18, 68), (124, 72, 176), (242, 216, 192)),
                                 ((72, 26, 8), (196, 92, 30), (250, 232, 192))])
    img.paste(dark, (0, 0, W, H))
    d, phase = ImageDraw.Draw(img), r.uniform(0, 6)
    for k in range(-8, 48):
        pts = [(x, k * 22 + 100 * math.sin(x / 250 + phase + k * .05) + 36 * math.sin(x / 95 + k * .11)) for x in range(0, W + 20, 16)]
        d.line(pts, fill=light if 15 < k < 23 else mid, width=13 if 15 < k < 23 else 3)
    photo, _ = piece(320, 320)
    photo.paste(i["face"].resize((320, 320)))
    stick(img, photo, 232, 300, r.uniform(-7, 4), 9)
    stick(img, words("TCARD", 150, light, dark, 8, .15), 640, 130, r.uniform(-6, 6), 8)
    stick(img, words(i["safe"], 100, (255, 255, 255), dark, 9, room=560), 720, 278, r.uniform(-4, 4), 7)
    note, n = piece(760, 250, (*light, 255))
    n.rectangle((14, 14, 745, 235), outline=dark, width=7)
    n.rectangle((28, 28, 731, 221), outline=mid, width=3)
    n.text((380, 56), "ONE OF ONE  -  ID NOTE", font=type_(38), fill=mid, anchor="mm")
    put(note, words(i["id"], 126, dark, room=660), 56, 88)
    stick(img, note, 790, 460, r.uniform(-4, 4), 7)
    fangs, f = piece(230, 190)
    for k in range(6):
        x, long = 8 + k * 36, 78 if k in (0, 5) else 42
        f.polygon([(x, 6), (x + 32, 6), (x + 16, 6 + long)], fill=(255, 255, 255))
        f.polygon([(x, 184), (x + 32, 184), (x + 16, 184 - long)], fill=(255, 255, 255))
    stick(img, fangs, 1125, 152, r.uniform(-18, 18), 8)
    heart, h = piece(128, 112)
    for row, line in enumerate(["0110110", "1111111", "1111111", "0111110", "0011100", "0001000"]):
        for col, bit in enumerate(line):
            if bit == "1": h.rectangle((col * 18, row * 18, col * 18 + 17, row * 18 + 17), fill=(255, 62, 90))
    stick(img, heart, 112, 100, r.uniform(-14, 14), 7)
    stick(img, words(i["handle"], 66, light, dark, 12, room=520), 330, 640, r.uniform(-5, 2), 7)
    stick(img, words(f"SINCE {i['era']}", 40, dark, light, 10), 760, 680, r.uniform(-4, 8), 6)
    code_art, _ = piece(214, 214, (255, 255, 255, 255))
    code_art.paste(i["qr"].resize((194, 194), Image.Resampling.NEAREST), (10, 10))
    stick(img, code_art, 1122, 668, r.uniform(-4, 4), 6)

DESIGNS = {"STITCHED": stitch_card, "HALFTONE": halftone_card, "COMIC PANEL": comic_card, "STICKER DROP": sticker_card}

def tcard(u, photo=None):
    r = random.Random()
    edition = r.choice([k for k in DESIGNS if k != LAST.get(u["id"])])
    LAST[u["id"]] = edition
    safe = name(u).encode("ascii", "ignore").decode().strip()[:18] or "Telegram user"
    q = qrcode.QRCode(border=2)
    q.add_data(f"https://t.me/{u['username']}" if u.get("username") else f"tg://user?id={u['id']}")
    info = {"safe": safe, "id": str(u["id"]), "era": era(u["id"]), "handle": "@" + u["username"] if u.get("username") else safe,
            "face": face_of(safe, photo, 520, (96, 40, 60)),
            "qr": q.make_image(fill_color=INK, back_color="white").get_image().convert("RGB")}
    img = Image.new("RGB", (W, H))
    DESIGNS[edition](img, info, r)
    ImageDraw.Draw(img, "RGBA").text((W - 24, H - 8), HANDLE, font=type_(20), fill=(255, 255, 255, 170), anchor="rd")
    img = Image.blend(img, ImageChops.overlay(img, Image.effect_noise((W, H), 20).convert("RGB")), .28)
    table = Image.new("RGB", (W + 56, H + 56), (11, 11, 15))
    mask = Image.new("L", (W, H))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), 46, fill=255)
    table.paste(img, (28, 28), mask)
    ImageDraw.Draw(table, "RGBA").rounded_rectangle((28, 28, W + 27, H + 27), 46, outline=(255, 255, 255, 110), width=3)
    out = BytesIO()
    table.save(out, "JPEG", quality=93)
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
    if cmd == "/tcard": return await send_tcard(chat, u, BACK)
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

async def send_tcard(chat, u, markup=None):
    await api("sendChatAction", chat_id=chat, action="upload_photo")
    jpg = await asyncio.to_thread(tcard, u, await avatar(u["id"]))
    extra = {"reply_markup": markup} if markup else {}
    await replace(chat, f"tcard:{u['id']}", "sendPhoto", file=("photo", "tcard.jpg", jpg),
                  caption=f"🪪 {LAST[u['id']].title()} edition", **extra)

async def group(m, u, chat, text, cmd):
    head = text.split()[0] if text else ""
    if not head.startswith("/") or ("@" in head and head.split("@")[1].lower() != ME["username"].lower()): return
    log(u, "Group command")
    if cmd == "/id":
        out = f"👥 Chat ID  {code(chat)}\n🙋 Your ID  {code(u['id'])}"
        if m.get("is_topic_message"): out += f"\n🧵 Topic ID  {code(m['message_thread_id'])}"
        other = m.get("reply_to_message", {}).get("from")
        if other: out += f"\n↩️ Replied user  {code(other['id'])}"
        await screen(chat, panel("⚡ Quick scan", out), slot=f"quick:{u['id']}")
    elif cmd == "/me": await screen(chat, card(u), slot=f"me:{u['id']}")
    elif cmd == "/tcard": await send_tcard(chat, u)
    elif cmd == "/insights":
        n = await api("getChatMemberCount", chat_id=chat)
        admins = await api("getChatAdministrators", chat_id=chat) or []
        rows = "\n".join(f"👑 {e(name(a['user']))}  {code(a['user']['id'])}" for a in admins[:30])
        await screen(chat, panel("📊 Chat insights", f"👥 Members  {n}\n{rows}"), slot="insights")
    elif cmd in ("/saved", "/export", "/forget"):
        await screen(chat, "🔒 Saved IDs are private.", kb([{"text": "💬 Open in private", "url": f"https://t.me/{ME['username']}?start=hi"}]), "dm")
    elif cmd in ("/start", "/help"):
        await screen(chat, panel("👋 Group commands", "/id  chat and user IDs\n/me  your ID card\n/tcard  your TCARD\n/insights  members and admins"), slot="help")

async def on_message(m):
    u, chat = m.get("from"), m["chat"]["id"]
    if not u: return
    text = m.get("text", "")
    parts = text.split(maxsplit=1)
    cmd = parts[0].split("@")[0] if parts else ""
    arg = parts[1] if len(parts) > 1 else ""
    if m["chat"]["type"] != "private": return await group(m, u, chat, text, cmd)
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
            await asyncio.sleep(.7)
        else:  # keep lookup history, remove only the used My ID button
            rows = [[x for x in row if x.get("callback_data") != "home"]
                    for row in msg.get("reply_markup", {}).get("inline_keyboard", [])]
            await api("editMessageReplyMarkup", chat_id=chat, message_id=msg["message_id"],
                      reply_markup={"inline_keyboard": [row for row in rows if row]})
        return await home(chat, u)
    await send_tcard(chat, u, BACK)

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
    shared = [("id", "🆔 Show ID"), ("tcard", "🪪 My TCARD")]
    for scope, extra in (("all_private_chats", [("start", "🚀 Menu and picker"), ("saved", "⭐ Saved IDs"), ("export", "📤 Export CSV")]),
                         ("all_group_chats", [("me", "🙋 My ID card"), ("insights", "📊 Group insights"), ("help", "👋 Commands")])):
        await api("setMyCommands", scope={"type": scope}, commands=[{"command": c, "description": t} for c, t in shared + extra])
    await api("setMyShortDescription", short_description=f"🀄 {BRAND}: find IDs of users, bots, groups and channels.")
    await api("setMyDescription", description=f"🀄 {BRAND}\n\n🔎 Find the ID of any user, bot, group or channel.\n🐉 Get your TCARD.\n\nTap Start 👇")
    yield
    await http.close()

app = web.Application()
app.add_routes([web.get("/", page), web.get("/api/status", status), web.post("/webhook", hook)])
app.cleanup_ctx.append(life)
web.run_app(app, host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
