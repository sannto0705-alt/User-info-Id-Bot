import colorsys, os, re, csv, json, html, math, time, random, asyncio, hashlib
from io import BytesIO, StringIO
from collections import deque, Counter
from aiohttp import web, ClientSession, FormData
import qrcode
from contextvars import ContextVar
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

LANG = ContextVar("lang", default="en")
LANGS = {"hi": 1, "ru": 2, "zh": 3}  # English is the default
TABLE = [row.split("|") for row in """👑 Premium  Yes|👑 प्रीमियम  हाँ|👑 Премиум  Да|👑 高级会员  是
👑 Premium  No|👑 प्रीमियम  नहीं|👑 Премиум  Нет|👑 高级会员  否
🔗 Username|🔗 यूज़रनेम|🔗 Юзернейм|🔗 用户名
🇬🇧 Language|🇮🇳 भाषा|🇷🇺 Язык|🇨🇳 语言
🖼 Photos|🖼 फ़ोटो|🖼 Фото|🖼 头像
🎂 Birthday|🎂 जन्मदिन|🎂 День рождения|🎂 生日
📅 Joined|📅 जुड़े|📅 Регистрация|📅 注册时间
(rough guess)|(अनुमान)|(примерно)|(估计)
📋 Copy ID|📋 ID कॉपी करें|📋 Копировать ID|📋 复制 ID
➕ Add to group|➕ ग्रुप में जोड़ें|➕ Добавить в группу|➕ 添加到群组
⭐ Save|⭐ सेव करें|⭐ Сохранить|⭐ 收藏
🚀 Share|🚀 शेयर करें|🚀 Поделиться|🚀 分享
📤 Share|📤 शेयर करें|📤 Поделиться|📤 分享
My ID|मेरी ID|Мой ID|我的 ID
My Group|मेरा ग्रुप|Моя группа|我的群组
My Channel|मेरा चैनल|Мой канал|我的频道
My Forum|मेरा फ़ोरम|Мой форум|我的论坛
👤 User|👤 यूज़र|👤 Пользователь|👤 用户
🤖 Bot|🤖 बॉट|🤖 Бот|🤖 机器人
👥 Group|👥 ग्रुप|👥 Группа|👥 群组
📢 Channel|📢 चैनल|📢 Канал|📢 频道
💬 Forum|💬 फ़ोरम|💬 Форум|💬 论坛
Tap a button below to pick and get its ID|ID पाने के लिए नीचे बटन दबाएँ|Нажмите кнопку ниже, чтобы узнать ID|点击下方按钮，获取对应的 ID
🎨 Design|🎨 डिज़ाइन|🎨 Дизайн|🎨 设计
🎲 Surprise me|🎲 सरप्राइज़ दें|🎲 Сюрприз|🎲 随机惊喜
⬅️ Back|⬅️ वापस|⬅️ Назад|⬅️ 返回""".split("\n")]
LANG_MENU = {"inline_keyboard": [
    [{"text": "🇬🇧 English", "callback_data": "l:en"}, {"text": "🇮🇳 हिन्दी", "callback_data": "l:hi"}],
    [{"text": "🇷🇺 Русский", "callback_data": "l:ru"}, {"text": "🇨🇳 中文", "callback_data": "l:zh"}],
    [{"text": "⬅️ Back", "callback_data": "hm"}]]}
MY_ID = {"🙋 My ID"} | {"🙋 " + next(r for r in TABLE if r[0] == "My ID")[c] for c in LANGS.values()}

def localise(p):
    column = LANGS.get(LANG.get())
    if not column: return
    def tr(value):
        for row in TABLE:
            value = value.replace(row[0], row[column])
        return value
    for key in ("text", "caption"):
        if key in p: p[key] = tr(p[key])
    if p.get("reply_markup"):
        markup = json.loads(json.dumps(p["reply_markup"]))
        for row in markup.get("inline_keyboard") or markup.get("keyboard") or []:
            for button in row:
                button["text"] = tr(button["text"])
        p["reply_markup"] = markup

async def api(method, file=None, **p):
    localise(p)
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
        second.append({"text": "🚀 Share", "switch_inline_query": "id"})
    await screen(chat, card(u, more), kb([copy(u["id"])], second,
        [btn("🌐 Language", "lang"), {"text": "➕ Add to group", "url": f"https://t.me/{ME['username']}?startgroup=true"}]), slot="home")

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

hsv = lambda hue, sat, val: tuple(int(c * 255) for c in colorsys.hsv_to_rgb(hue % 1, sat, val))

def text(d, x, y, value, size, fill, track=0, bold=0, room=2000):  # clean sans with letter spacing
    f = ImageFont.load_default(size=size)
    while size > 14 and f.getlength(value) + track * len(value) > room:
        size -= 2
        f = ImageFont.load_default(size=size)
    for ch in value:
        d.text((x, y), ch, font=f, fill=fill, stroke_width=bold, stroke_fill=fill)
        x += f.getlength(ch) + track

def details(d, x, y, items, step, dim, bright):
    for k, (title, value) in enumerate(items):
        text(d, x + k * step, y, title, 18, dim, 3)
        text(d, x + k * step, y + 28, value, 32, bright, 1, 1, step - 16)

def round_mask(size, radius):
    big = Image.new("L", (size[0] * 3, size[1] * 3))
    ImageDraw.Draw(big).rounded_rectangle((0, 0, size[0] * 3 - 1, size[1] * 3 - 1), radius * 3, fill=255)
    return big.resize(size, Image.Resampling.LANCZOS)

def portrait(img, face, x, y, size, radius, ring):
    ImageDraw.Draw(img).rounded_rectangle((x - 8, y - 8, x + size + 7, y + size + 7), radius + 8, outline=ring, width=3)
    img.paste(face.resize((size, size), Image.Resampling.LANCZOS), (x, y), round_mask((size, size), radius))

def qr_tile(img, qr, x, y, size):
    img.paste((255, 255, 255), (x, y, x + size, y + size), round_mask((size, size), 18))
    img.paste(qr.resize((size - 16, size - 16), Image.Resampling.NEAREST), (x + 8, y + 8))

def light(img, pts, strength, colour=(255, 255, 255), blur=60):
    mask = Image.new("L", (W, H))
    ImageDraw.Draw(mask).polygon(pts, fill=strength)
    img.paste(colour, mask=mask.filter(ImageFilter.GaussianBlur(blur)))

shade = lambda i, default, sat, val: default if i["hue"] is None else hsv(i["hue"], sat, val)
pick_hue = lambda i, r: r.random() if i["hue"] is None else i["hue"]
COLOURS = {"red": ("🔴", .98), "orange": ("🟠", .07), "green": ("🟢", .37), "blue": ("🔵", .59), "purple": ("🟣", .76), "pink": ("🌸", .91)}

def titanium(img, i, r):
    tint = r.choice([(44, 46, 54), (28, 34, 52), (54, 40, 46), (32, 48, 46)])
    tint = shade(i, tint, 0.45, 0.26)
    base = vgrad((W, H), [(0, mix(tint, (255, 255, 255), .2)), (.5, tint), (1, mix(tint, (0, 0, 0), .5))])
    brush = Image.effect_noise((24, H), 42).resize((W, H), Image.Resampling.BICUBIC)
    img.paste(ImageChops.overlay(base, brush.convert("RGB")))
    light(img, [(620, 0), (900, 0), (460, H), (180, H)], 46)
    chip = vgrad((126, 96), [(0, (240, 242, 246)), (.5, (150, 156, 166)), (1, (216, 220, 228))])
    c = ImageDraw.Draw(chip)
    for line in ((0, 32, 42, 32), (0, 64, 42, 64), (84, 32, 126, 32), (84, 64, 126, 64), (42, 0, 42, 96), (84, 0, 84, 96)):
        c.line(line, fill=(96, 102, 112), width=2)
    img.paste(chip, (80, 178), round_mask(chip.size, 18))
    d, pale, dim = ImageDraw.Draw(img), (236, 240, 246), (160, 168, 182)
    for k in range(3):
        d.arc((222 - k * 13, 206 - k * 14, 246 + k * 13, 244 + k * 14), -45, 45, fill=pale, width=4)
    text(d, 80, 66, "TCARD", 62, pale, 16, 2)
    text(d, 82, 134, "TELEGRAM IDENTITY", 18, dim, 6)
    text(d, 83, 339, i["number"], 100, (8, 8, 12), 5, 1, 1000)
    text(d, 80, 335, i["number"], 100, pale, 5, 1, 1000)
    text(d, 82, 476, i["safe"].upper(), 42, pale, 5, 1, 860)
    text(d, 82, 534, i["handle"], 28, dim, 1, 0, 860)
    details(d, 82, 650, i["items"], 210, dim, pale)
    portrait(img, i["face"], 940, 72, 260, 130, pale)
    qr_tile(img, i["qr"], 1016, 564, 184)

def aurora_glass(img, i, r):
    hue = pick_hue(i, r)
    small = Image.new("RGB", (160, 101), hsv(hue, .8, .3))
    d = ImageDraw.Draw(small)
    for _ in range(8):
        x, y, n = r.randint(0, 160), r.randint(0, 101), r.randint(18, 50)
        d.ellipse((x - n, y - n, x + n, y + n), fill=hsv(hue + r.uniform(-.28, .28), r.uniform(.6, .9), r.uniform(.6, 1)))
    img.paste(small.filter(ImageFilter.GaussianBlur(14)).resize((W, H), Image.Resampling.BICUBIC))
    box = (48, 310, 1232, 760)
    glass = img.crop(box).filter(ImageFilter.GaussianBlur(30))
    glass = Image.blend(glass, Image.new("RGB", glass.size, (10, 10, 24)), .42)
    img.paste(glass, box[:2], round_mask(glass.size, 40))
    d, white, dim = ImageDraw.Draw(img), (255, 255, 255), (206, 208, 226)
    d.rounded_rectangle(box, 40, outline=(255, 255, 255), width=2)
    portrait(img, i["face"], 68, 66, 196, 52, white)
    text(d, 308, 100, i["safe"], 66, white, 1, 1, 640)
    text(d, 310, 188, i["handle"], 34, white, 1, 0, 640)
    d.rounded_rectangle((1010, 64, 1212, 130), 33, fill=white)
    text(d, 1042, 78, "TCARD", 32, (18, 18, 32), 4, 1)
    text(d, 92, 346, "TELEGRAM ID", 20, dim, 7)
    text(d, 90, 388, i["id"], 118, white, 4, 2, 1000)
    details(d, 92, 556, i["items"], 210, dim, white)
    d.line((92, 660, 930, 660), fill=(150, 150, 180), width=2)
    text(d, 92, 694, "USER INFO  |  ID BOT", 24, dim, 6)
    qr_tile(img, i["qr"], 1000, 532, 200)

def ronin(img, i, r):
    red = r.choice([(206, 22, 40), (232, 64, 20), (176, 16, 72)])
    red = shade(i, red, 0.9, 0.82)
    img.paste((12, 9, 12), (0, 0, W, H))
    light(img, [(760, 0), (W, 0), (W, H), (600, H)], 110, mix(red, (0, 0, 0), .55), 120)
    d = ImageDraw.Draw(img)
    d.ellipse((716, 70, 1236, 590), fill=red)
    for k in range(0, W, 6):  # woven cloth grain
        d.line((k, 0, k, H), fill=(8, 6, 8), width=1)
    for k in range(0, H, 6):
        d.line((0, k, W, k), fill=(8, 6, 8), width=1)
    # curved sword: two-tone blade, round guard, wrapped grip
    at = lambda t, side: (724 + 516 * t + (46 * math.sin(math.pi * t) + side) * .72, 610 - 540 * t + (46 * math.sin(math.pi * t) + side) * .69)
    wide = lambda t: 19 * (1 - t ** 7)
    spine = [at(k / 40, 0) for k in range(41)]
    d.polygon(spine + [at(k / 40, -wide(k / 40)) for k in range(40, -1, -1)], fill=(236, 240, 246))
    d.polygon(spine + [at(k / 40, wide(k / 40)) for k in range(40, -1, -1)], fill=(128, 138, 154))
    d.line([at(k / 40, -wide(k / 40) * .5) for k in range(38)], fill=(255, 255, 255), width=3)
    d.line([(724, 610), (604, 736)], fill=(30, 26, 32), width=44)
    for k in range(5):
        x, y = 709 - k * 23, 626 + k * 24
        d.polygon([(x + 11, y - 12), (x + 10, y + 9), (x - 11, y + 12), (x - 10, y - 9)], fill=(232, 222, 206))
    d.ellipse((590, 724, 626, 758), fill=(150, 158, 172))
    d.polygon([(724 + 52 * .72 * math.cos(a / 8) + 14 * .69 * math.sin(a / 8), 610 + 52 * .69 * math.cos(a / 8) - 14 * .72 * math.sin(a / 8))
               for a in range(51)], fill=(176, 184, 198), outline=(60, 64, 76), width=4)
    white, dim = (248, 244, 240), (172, 156, 160)
    d.rectangle((72, 66, 84, 128), fill=red)
    text(d, 108, 68, "TCARD", 56, white, 14, 2)
    text(d, 72, 186, i["safe"], 64, white, 1, 1, 610)
    text(d, 74, 268, i["handle"], 30, red, 1, 1, 610)
    text(d, 74, 340, "TELEGRAM ID", 18, dim, 7)
    text(d, 72, 372, i["id"], 90, white, 3, 2, 640)
    details(d, 74, 494, i["items"][:2], 230, dim, white)
    details(d, 74, 580, i["items"][2:], 230, dim, white)
    qr_tile(img, i["qr"], 72, 662, 126)
    portrait(img, i["face"], 960, 490, 236, 118, white)

def volt(img, i, r):
    acid = r.choice([(46, 255, 104), (0, 228, 255), (255, 56, 156), (255, 132, 0)])
    acid = shade(i, acid, 0.8, 1)
    black, white, dim = (8, 9, 12), (250, 250, 252), (138, 142, 156)
    img.paste(black, (0, 0, W, H))
    tone = Image.new("L", (W, H))
    ImageDraw.Draw(tone).ellipse((-360, 420, 560, 1180), fill=190)
    halftone(img, tone.filter(ImageFilter.GaussianBlur(120)), mix(acid, black, .68), 14)
    d = ImageDraw.Draw(img)
    d.polygon([(846, 0), (W, 0), (W, H), (690, H)], fill=acid)
    d.polygon([(808, 0), (826, 0), (670, H), (652, H)], fill=acid)
    put(img, words("TCARD", 104, white), 64, 50)
    put(img, words(i["safe"].upper(), 108, white, lean=.14, room=620), 62, 206)
    text(d, 66, 340, i["handle"], 34, acid, 1, 1, 620)
    text(d, 66, 420, "TELEGRAM ID", 18, dim, 7)
    put(img, words(i["id"], 156, acid, room=620), 62, 452)
    details(d, 66, 660, i["items"], 148, dim, white)
    portrait(img, i["face"], 838, 90, 370, 40, black)
    qr_tile(img, i["qr"], 1012, 556, 196)

def centred(d, y, value, size, fill, track=0, bold=0, room=1100):
    f = ImageFont.load_default(size=size)
    while size > 14 and f.getlength(value) + track * len(value) > room:
        size -= 2
        f = ImageFont.load_default(size=size)
    text(d, (W - f.getlength(value) - track * (len(value) - 1)) / 2, y, value, size, fill, track, bold)

def holo(img, i, r):
    shift = pick_hue(i, r)
    small = Image.new("RGB", (320, 202))
    d = ImageDraw.Draw(small)
    for x in range(-202, 322, 2):
        d.line((x, 202, x + 202, 0), fill=hsv(shift + x / (330 if i["hue"] is None else 2200) + .07 * math.sin(x / 15), .42, 1), width=4)
    base = small.filter(ImageFilter.GaussianBlur(3)).resize((W, H), Image.Resampling.BICUBIC)
    folds = Image.effect_noise((14, 9), 80).resize((W, H), Image.Resampling.BICUBIC).convert("RGB")
    img.paste(Image.blend(base, ImageChops.overlay(base, folds), .55))
    light(img, [(520, 0), (700, 0), (330, H), (150, H)], 150, blur=36)
    light(img, [(880, 0), (930, 0), (560, H), (510, H)], 120, blur=20)
    d, ink, soft = ImageDraw.Draw(img), (16, 14, 34), (70, 66, 96)
    text(d, 72, 58, "TCARD", 60, ink, 16, 2)
    text(d, 74, 176, i["safe"], 62, ink, 1, 1, 800)
    text(d, 76, 256, i["handle"], 30, soft, 1, 0, 800)
    text(d, 76, 350, "TELEGRAM ID", 20, soft, 7)
    text(d, 72, 388, i["id"], 122, ink, 4, 2, 900)
    details(d, 76, 648, i["items"], 210, soft, ink)
    portrait(img, i["face"], 964, 62, 248, 44, ink)
    qr_tile(img, i["qr"], 1016, 548, 196)

def carbon(img, i, r):
    accent = r.choice([(236, 28, 46), (0, 156, 255), (130, 255, 50), (255, 92, 0)])
    accent = shade(i, accent, 0.85, 1)
    tile = Image.new("RGB", (24, 24))
    d = ImageDraw.Draw(tile)
    for ox, oy, upright in ((0, 0, False), (12, 12, False), (12, 0, True), (0, 12, True)):
        for k in range(12):
            v = 14 + int(36 * math.sin(math.pi * (k + .5) / 12))
            line = (ox + k, oy, ox + k, oy + 11) if upright else (ox, oy + k, ox + 11, oy + k)
            d.line(line, fill=(v, v + 1, v + 5))
    for y in range(0, H, 24):
        for x in range(0, W, 24):
            img.paste(tile, (x, y))
    light(img, [(200, 0), (660, 0), (300, H), (-160, H)], 42, blur=90)
    d, white, dim = ImageDraw.Draw(img), (248, 248, 250), (156, 160, 172)
    d.polygon([(912, 0), (1036, 0), (846, H), (722, H)], fill=accent)
    d.polygon([(1062, 0), (1096, 0), (906, H), (872, H)], fill=accent)
    put(img, words("TCARD", 92, white, lean=.2), 62, 52)
    text(d, 70, 196, i["safe"].upper(), 50, white, 3, 1, 700)
    text(d, 70, 264, i["handle"], 32, accent, 1, 1, 700)
    text(d, 70, 350, "TELEGRAM ID", 18, dim, 7)
    put(img, words(i["id"], 150, white, lean=.18, room=650), 64, 388)
    details(d, 70, 660, i["items"], 165, dim, white)
    portrait(img, i["face"], 930, 76, 270, 20, white)
    qr_tile(img, i["qr"], 1022, 566, 182)

def marble(img, i, r):
    tone = r.choice([(14, 15, 18), (8, 34, 28), (38, 10, 20), (8, 18, 42)])
    tone = shade(i, tone, 0.75, 0.2)
    img.paste(tone, (0, 0, W, H))
    cloud = Image.effect_noise((12, 8), 75).resize((W, H), Image.Resampling.BICUBIC)
    img.paste(mix(tone, (255, 255, 255), .2), mask=cloud.point(lambda v: max(0, v - 100) * 2))
    veins = Image.new("L", (W, H))
    v = ImageDraw.Draw(veins)
    for _ in range(9):
        x, y, a = r.randint(-100, W), r.choice((-20, H + 20)), r.uniform(.5, 1.2)
        way = 1 if y < 0 else -1
        pts = [(x, y)]
        for _ in range(48):
            a += r.uniform(-.34, .34)
            x, y = x + 26 * math.cos(a), y + 26 * math.sin(a) * way
            pts.append((x, y))
        v.line(pts, fill=r.randint(90, 200), width=r.choice((1, 2, 2, 5)), joint="curve")
    img.paste((226, 230, 238), mask=veins.filter(ImageFilter.GaussianBlur(9)))
    img.paste((244, 246, 250), mask=veins.filter(ImageFilter.GaussianBlur(1)).point(lambda p: p * 2 // 3))
    light(img, [(270, 90), (1010, 90), (1010, 730), (270, 730)], 165, (6, 7, 10), 80)
    d, white, dim = ImageDraw.Draw(img), (246, 247, 250), (172, 176, 188)
    centred(d, 42, "TCARD", 42, white, 18, 1)
    portrait(img, i["face"], 545, 112, 190, 95, (214, 218, 228))
    centred(d, 326, i["safe"], 52, white, 1, 1, 760)
    centred(d, 392, i["handle"], 28, dim, 1)
    centred(d, 450, i["id"], 112, white, 8, 2, 860)
    d.line((390, 600, 890, 600), fill=dim, width=2)
    details(d, 272, 634, i["items"], 200, dim, white)
    qr_tile(img, i["qr"], 1076, 590, 162)

def orbit(img, i, r):
    hue = pick_hue(i, r)
    img.paste(vgrad((W, H), [(0, (4, 5, 16)), (1, hsv(hue + .08, .75, .17))]))
    d = ImageDraw.Draw(img)
    for _ in range(520):
        x, y, n, v = r.randrange(W), r.randrange(H), r.choice((1, 1, 1, 2, 3)), r.randint(80, 255)
        d.ellipse((x, y, x + n, y + n), fill=(v, v, v))
    px, py, big = 1140, 770, 440
    halo = Image.new("L", (W, H))
    ImageDraw.Draw(halo).ellipse((px - big - 16, py - big - 16, px + big + 16, py + big + 16), fill=210)
    img.paste(hsv(hue, .6, 1), mask=halo.filter(ImageFilter.GaussianBlur(34)))
    planet = Image.new("RGB", (W, H), hsv(hue + .03, .9, .08))
    p = ImageDraw.Draw(planet)
    for k in range(90):
        t = k / 89
        n, cx, cy = big * (1 - .86 * t), px - big * .5 * t, py - big * .5 * t
        p.ellipse((cx - n, cy - n, cx + n, cy + n), fill=mix(hsv(hue + .03, .9, .08), hsv(hue - .03, .5, 1), t ** 1.7))
    disc = Image.new("L", (W, H))
    ImageDraw.Draw(disc).ellipse((px - big, py - big, px + big, py + big), fill=255)
    img.paste(planet, mask=disc)
    for n in (540, 650, 780):
        d.arc((px - n, py - n, px + n, py + n), 170, 290, fill=hsv(hue, .25, .9), width=2)
    white, dim = (248, 249, 255), (166, 170, 196)
    text(d, 72, 58, "TCARD", 56, white, 18, 2)
    text(d, 74, 180, i["safe"], 60, white, 1, 1, 660)
    text(d, 76, 258, i["handle"], 30, hsv(hue, .4, 1), 1, 1, 660)
    text(d, 76, 348, "TELEGRAM ID", 18, dim, 7)
    text(d, 72, 384, i["id"], 112, white, 4, 2, 690)
    details(d, 76, 660, i["items"], 165, dim, white)
    portrait(img, i["face"], 956, 70, 240, 120, white)
    qr_tile(img, i["qr"], 1024, 560, 184)

DESIGNS = {"TITANIUM": titanium, "AURORA GLASS": aurora_glass, "RONIN": ronin, "VOLT": volt,
           "HOLOGRAPHIC": holo, "CARBON": carbon, "MARBLE": marble, "ORBIT": orbit}

def tcard(u, photo=None, design="", colour=""):
    r = random.Random()
    edition = design if design in DESIGNS else r.choice([k for k in DESIGNS if k != LAST.get(u["id"])])
    LAST[u["id"]] = edition
    safe = name(u).encode("ascii", "ignore").decode().strip()[:18] or "Telegram user"
    q = qrcode.QRCode(border=2)
    q.add_data(f"https://t.me/{u['username']}" if u.get("username") else f"tg://user?id={u['id']}")
    info = {"safe": safe, "id": str(u["id"]), "era": era(u["id"]), "handle": "@" + u["username"] if u.get("username") else safe,
            "face": face_of(safe, photo, 520, (96, 40, 60)),
            "qr": q.make_image(fill_color=INK, back_color="white").get_image().convert("RGB")}
    info["number"] = " ".join(info["id"][k:k + 4] for k in range(0, len(info["id"]), 4))
    info["items"] = [("LANGUAGE", u.get("language_code", "—").upper()), ("PREMIUM", "YES" if u.get("is_premium") else "NO"),
                     ("SINCE", info["era"]), ("ISSUED", time.strftime("%m/%y"))]
    img = Image.new("RGB", (W, H))
    info["hue"] = COLOURS[colour][1] if colour in COLOURS else None
    DESIGNS[edition](img, info, r)
    ImageDraw.Draw(img, "RGBA").text((W - 24, H - 8), HANDLE, font=type_(20), fill=(255, 255, 255, 170), anchor="rd")
    img = Image.blend(img, ImageChops.overlay(img, Image.effect_noise((W, H), 20).convert("RGB")), .12)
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
    LANG.set("en")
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
        if arg == "tcard": return await send_tcard(chat, u, card_menu())
        return await home(chat, u)
    if cmd == "/tcard": return await send_tcard(chat, u, card_menu())
    if cmd == "/id" or text in MY_ID: return await home(chat, u)
    if cmd == "/language": return await screen(chat, "🌐 Language", LANG_MENU)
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

async def prefs(uid):
    design, _, colour = (await db("HGET", "pref", uid) or "|").partition("|")
    return design, colour

async def choose(uid, data):
    design, colour = await prefs(uid)
    if data == "rnd": design = colour = ""
    elif data.startswith("d:"): design = list(DESIGNS)[int(data[2:])]
    else: colour = data[2:]
    await db("HSET", "pref", uid, f"{design}|{colour}")

def card_menu():
    first = [btn("🎨 Design", "pick")]
    if ME.get("supports_inline_queries"): first.append({"text": "📤 Share", "switch_inline_query": ""})
    return kb(first, [HOME])

async def design_menu(uid):
    design, colour = await prefs(uid)
    buttons = [btn(("✅ " if n == design else "") + n.title(), f"d:{k}") for k, n in enumerate(DESIGNS)]
    rows = [buttons[k:k + 2] for k in range(0, len(buttons), 2)]
    rows.append([btn(("✅" if c == colour else "") + icon, f"c:{c}") for c, (icon, _) in COLOURS.items()])
    rows.append([btn("🎲 Surprise me", "rnd"), btn("⬅️ Back", "back")])
    return kb(*rows)

async def send_tcard(chat, u, markup=None):
    await api("sendChatAction", chat_id=chat, action="upload_photo")
    jpg = await asyncio.to_thread(tcard, u, await avatar(u["id"]), *await prefs(u["id"]))
    extra = {"reply_markup": markup} if markup else {}
    msg = await replace(chat, f"tcard:{u['id']}", "sendPhoto", file=("photo", "tcard.jpg", jpg),
                        caption=f"🪪 {LAST[u['id']].title()} edition", **extra)
    if msg and msg.get("photo"):
        await db("HSET", "tcard", u["id"], msg["photo"][-1]["file_id"])  # ready for inline sharing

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
    if d == "lang":
        return await api("editMessageReplyMarkup", chat_id=chat, message_id=msg["message_id"], reply_markup=LANG_MENU)
    if d.startswith("l:"):
        await db("HSET", "lang", u["id"], d[2:])
        LANG.set(d[2:])
        await picker(chat)  # the bottom keyboard changes language too
        return await home(chat, u)
    if d == "hm": return await home(chat, u)
    if d in ("pick", "back"):
        markup = await design_menu(u["id"]) if d == "pick" else card_menu()
        return await api("editMessageReplyMarkup", chat_id=chat, message_id=msg["message_id"], reply_markup=markup)
    if d == "rnd" or d[:2] in ("d:", "c:"):
        await choose(u["id"], d)
        return await send_tcard(chat, u, await design_menu(u["id"]))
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
    await send_tcard(chat, u, card_menu())

async def on_inline(q):
    u = q["from"]
    log(u, "Inline share")
    extra, file_id = {}, await db("HGET", "tcard", u["id"])
    if file_id and q.get("query", "").strip().lower() != "id":
        results = [{"type": "photo", "id": "tcard", "photo_file_id": file_id, "caption": f"🪪 My TCARD\nGet yours: {HANDLE}"}]
    else:
        results = [{"type": "article", "id": "me", "title": "🀄 Send my ID card", "description": str(u["id"]),
                    "input_message_content": {"message_text": card(u), "parse_mode": "HTML"}}]
        if not file_id: extra["button"] = {"text": "🪪 Create my TCARD", "start_parameter": "tcard"}
    await api("answerInlineQuery", inline_query_id=q["id"], cache_time=0, is_personal=True, results=results, **extra)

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
    sender = (up.get("message") or up.get("callback_query") or up.get("inline_query") or up.get("my_chat_member") or {}).get("from", {})
    chosen = await db("HGET", "lang", sender["id"]) if sender else None
    LANG.set(chosen or (sender.get("language_code") or "en")[:2])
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
    for scope, extra in (("all_private_chats", [("start", "🚀 Menu and picker"), ("saved", "⭐ Saved IDs"), ("export", "📤 Export CSV"), ("language", "🌐 Language")]),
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
