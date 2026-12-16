import asyncio, functools, logging, os, traceback
from aiohttp import web
from bson import ObjectId
from pyrogram import Client as Pyro
from pyrogram.errors import FloodWait
from telegram import (Update, InlineKeyboardButton, InlineKeyboardMarkup, InputFile)
from telegram.constants import ChatAction
from telegram.ext import (ApplicationBuilder, CommandHandler, MessageHandler,
                          CallbackQueryHandler, ContextTypes, filters)

import config, database as db
from extractors import get_extractor, by_name, site_list
from extractors.base import ExtractError
from uploader import upload_job
from textparse import parse_txt
from utils import human, ts_name

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s %(message)s", level=logging.INFO)
log = logging.getLogger("coach2tg")

QUALITIES = ["360", "480", "720", "1080"]


# ---------------- guards ----------------
def guard(admin=False):
    def deco(fn):
        @functools.wraps(fn)
        async def w(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
            u = update.effective_user
            await db.touch_user(u)
            c = await db.cfg()
            if c.get("maintenance") and not await db.is_admin(u.id):
                await update.effective_message.reply_text("Under maintenance, try later.")
                return
            if admin:
                if not await db.is_admin(u.id):
                    await update.effective_message.reply_text("Admin only.")
                    return
            elif not await db.is_allowed(u.id):
                await update.effective_message.reply_text(config.NO_ACCESS)
                return
            return await fn(update, ctx)
        return w
    return deco


def kb(rows):
    return InlineKeyboardMarkup(rows)


# ---------------- basics ----------------
@guard()
async def cmd_start(update, ctx):
    u = update.effective_user
    left = await db.usage_left(u.id)
    await update.message.reply_text(
        f"Hi {u.first_name}.\n"
        f"Credits left today: {left if left < 10**8 else 'unlimited'}\n\n"
        "Paste a batch link and I'll pull every video and PDF out of it.\n\n"
        "/link — extract a batch to a .txt of links\n"
        "/upload — extract and upload the files themselves\n"
        "/txt — send a .txt and I'll upload the links inside it\n"
        "/token — save a login token (or OTP login)\n"
        "/creds — saved logins\n"
        "/id — your Telegram ID\n"
        "/cancel — abort"
    )


@guard()
async def cmd_help(update, ctx):
    await cmd_start(update, ctx)


@guard()
async def cmd_id(update, ctx):
    await update.message.reply_text(f"Your ID: `{update.effective_user.id}`",
                                    parse_mode="Markdown")


@guard()
async def cmd_cancel(update, ctx):
    await db.clear_state(update.effective_user.id)
    await update.message.reply_text("Cancelled.")


@guard()
async def cmd_creds(update, ctx):
    rows = await db.list_creds(update.effective_user.id)
    if not rows:
        return await update.message.reply_text("No saved logins. Use /token.")
    btns = [[InlineKeyboardButton(f"🗑 {r['site']}", callback_data=f"delcred:{r['site']}")]
            for r in rows]
    await update.message.reply_text("Saved logins:", reply_markup=kb(btns))


# ---------------- entry points ----------------
@guard()
async def cmd_link(update, ctx):
    await db.set_state(update.effective_user.id, "link", {"mode": "txt"})
    await update.message.reply_text("Send the batch link. I'll return a .txt of all links.")


@guard()
async def cmd_upload(update, ctx):
    await db.set_state(update.effective_user.id, "link", {"mode": "upload"})
    await update.message.reply_text("Send the batch link. I'll upload every file to chat.")


@guard()
async def cmd_txt(update, ctx):
    await db.set_state(update.effective_user.id, "txt", {"mode": "upload"})
    await update.message.reply_text("Send me the .txt file.")


@guard()
async def cmd_token(update, ctx):
    rows, line = [], []
    for name, label in site_list():
        line.append(InlineKeyboardButton(label, callback_data=f"site:{name}"))
        if len(line) == 3:
            rows.append(line); line = []
    if line:
        rows.append(line)
    await update.message.reply_text("Which site?", reply_markup=kb(rows))


# ---------------- state machine ----------------
@guard()
async def on_text(update, ctx):
    uid = update.effective_user.id
    sess = await db.get_state(uid)
    state = sess["state"] if sess else None
    text = update.message.text.strip()

    if state == "link":
        return await step_link(update, ctx, sess["data"]["mode"])
    if state == "phone":
        return await step_phone(update, ctx, sess["data"], text)
    if state == "otp":
        return await step_otp(update, ctx, sess["data"], text)
    if state == "token":
        return await step_token(update, ctx, sess["data"], text)
    if state == "name":
        return await step_name(update, ctx, sess["data"], text)
    if state == "thumb":
        return await step_thumb(update, ctx, sess["data"], text)

    if text.startswith("http"):
        await db.set_state(uid, "link", {"mode": "upload"})
        return await step_link(update, ctx, "upload")
    await update.message.reply_text("Send a batch link, or /help.")


async def step_link(update, ctx, mode):
    uid = update.effective_user.id
    url = update.message.text.strip()
    ex = get_extractor(url)
    left = await db.usage_left(uid)
    if left <= 0:
        return await update.message.reply_text("Daily limit reached.")

    if not ex.needs_auth:
        return await begin_extract(update, ctx, ex, url, "", {}, mode)

    cred = await db.get_cred(uid, ex.name)
    if cred:
        return await begin_extract(update, ctx, ex, url, cred["token"],
                                   cred.get("extra") or {}, mode)

    btns = [
        [InlineKeyboardButton("🔑 Use saved token / paste token", callback_data="auth:token")],
        [InlineKeyboardButton("📱 OTP login", callback_data="auth:otp")],
        [InlineKeyboardButton("🚫 Try without login", callback_data="auth:none")],
    ]
    await db.patch_data(uid, url=url, mode=mode, site=ex.name)
    await update.message.reply_text(
        f"{ex.name} needs a login.\n\nToken method is fastest: log in on the website, "
        "open DevTools → Network → copy the `x-access-token` header value, send it here.",
        reply_markup=kb(btns))


async def step_token(update, ctx, data, token):
    uid = update.effective_user.id
    ex = by_name(data["site"])
    if not ex:
        return await update.message.reply_text("Unknown site, start again.")
    try:
        extra = await ex.check_token(token)
    except ExtractError as e:
        return await update.message.reply_text(f"Rejected: {e}")
    await db.save_cred(uid, ex.name, token, extra)
    await db.clear_state(uid)
    await update.message.reply_text("Token saved.")
    await begin_extract(update, ctx, ex, data["url"], token, extra, data["mode"])


async def step_phone(update, ctx, data, phone):
    uid = update.effective_user.id
    ex = by_name(data["site"])
    try:
        ticket = await ex.send_otp(phone)
    except ExtractError as e:
        return await update.message.reply_text(f"Failed: {e}")
    await db.set_state(uid, "otp", {**data, "ticket": ticket})
    await update.message.reply_text("OTP sent. Send it here.")


async def step_otp(update, ctx, data, otp):
    uid = update.effective_user.id
    ex = by_name(data["site"])
    try:
        res = await ex.verify_otp(data["ticket"]["phone"], otp, data["ticket"])
    except ExtractError as e:
        return await update.message.reply_text(f"Failed: {e}")
    await db.save_cred(uid, ex.name, res["token"], res)
    await db.clear_state(uid)
    await update.message.reply_text("Logged in and saved.")
    await begin_extract(update, ctx, ex, data["url"], res["token"], res, data["mode"])


async def begin_extract(update, ctx, ex, url, token, extra, mode):
    uid = update.effective_user.id
    msg = await update.message.reply_text(f"Scanning with {ex.name}...")
    try:
        items = await ex.extract(url, token, extra)
    except ExtractError as e:
        return await msg.edit_text(f"Failed: {e}")
    except Exception as e:
        log.exception("extract")
        return await msg.edit_text(f"Crashed: {str(e)[:200]}")

    jid = await db.save_job([i.__dict__ for i in items])
    await db.set_state(uid, "name", {"job": jid, "mode": mode,
                                     "url": url, "site": ex.name,
                                     "token": token, "extra": extra})
    pdfs = sum(1 for i in items if i.kind == "pdf")
    await msg.edit_text(
        f"Found {len(items)} items ({len(items)-pdfs} videos, {pdfs} PDFs).\n\n"
        "Send a batch name for the captions.")


async def step_name(update, ctx, data, name):
    uid = update.effective_user.id
    await db.patch_data(uid, name=name[:80])
    await db.set_state(uid, "quality", {**data, "name": name[:80]})
    rows = [[InlineKeyboardButton(f"{q}p", callback_data=f"q:{q}") for q in QUALITIES]]
    await update.message.reply_text(
        f"Batch name: {name}\n\nPick video quality.", reply_markup=kb(rows))


async def step_thumb(update, ctx, data, text):
    uid = update.effective_user.id
    if text.lower().startswith("skip") or not data.get("thumb"):
        await db.patch_data(uid, thumb="")
        return await ask_action(update, ctx, data)
    await update.message.reply_text("Send a photo, or /skip.")


async def ask_action(update, ctx, data):
    uid = update.effective_user.id
    job = await db.get_job(data["job"])
    n = len(job["items"]) if job else 0
    btns = [[
        InlineKeyboardButton("📄 Send as .txt", callback_data="go:txt"),
        InlineKeyboardButton(f"⬆️ Upload {n} files", callback_data="go:upload"),
    ]]
    await db.set_state(uid, "confirm", data)
    await update.message.reply_text("What should I do?", reply_markup=kb(btns))


# ---------------- callbacks ----------------
@guard()
async def on_cb(update, ctx):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    d = q.data
    sess = await db.get_state(uid)
    data = sess["data"] if sess else {}

    if d.startswith("site:"):
        ex = by_name(d.split(":", 1)[1])
        await db.set_state(uid, "choose_auth", {"site": ex.name})
        await q.edit_message_text(
            f"{ex.name}\n\nHow do you want to log in?",
            reply_markup=kb([
                [InlineKeyboardButton("🔑 Token", callback_data="auth:token")],
                [InlineKeyboardButton("📱 OTP", callback_data="auth:otp")],
            ]))
        return

    if d.startswith("auth:"):
        how = d.split(":", 1)[1]
        if how == "none":
            await db.clear_state(uid)
            await q.edit_message_text("Trying without login...")
            ex = get_extractor(data.get("url", ""))
            return await begin_extract(
                type("U", (), {"message": q.message, "effective_user": q.from_user,
                               "effective_message": q.message})(),
                ctx, ex, data.get("url", ""), "", {}, data.get("mode", "txt"))
        await db.set_state(uid, "token" if how == "token" else "phone", data)
        await q.edit_message_text(
            "Paste the `x-access-token` value:" if how == "token"
            else "Send your 10-digit phone number (with country code if not +91):")
        return

    if d.startswith("q:"):
        qual = d.split(":", 1)[1]
        await db.set_state(uid, "thumb", {**data, "quality": qual})
        await q.edit_message_text(
            f"Quality: {qual}p\n\nSend a thumbnail photo, or /skip.")
        return

    if d.startswith("go:"):
        mode = d.split(":", 1)[1]
        await q.edit_message_text("Starting...")
        return await run_job(ctx, q.message, uid, {**data, "mode": mode})

    if d.startswith("delcred:"):
        await db.del_cred(uid, d.split(":", 1)[1])
        await q.edit_message_text("Deleted.")
        return

    if d.startswith("adm:"):
        return await admin_cb(q, d)


# ---------------- thumbnails ----------------
@guard()
async def on_photo(update, ctx):
    uid = update.effective_user.id
    sess = await db.get_state(uid)
    if not sess or sess["state"] != "thumb":
        return
    f = await update.message.photo[-1].get_file()
    path = os.path.join(config.WORKDIR, f"thumb_{uid}.jpg")
    await f.download_to_drive(path)
    await db.patch_data(uid, thumb=path)
    await ask_action(update, ctx, {**sess["data"], "thumb": path})


@guard()
async def cmd_skip(update, ctx):
    uid = update.effective_user.id
    sess = await db.get_state(uid)
    if not sess or sess["state"] != "thumb":
        return await update.message.reply_text("Nothing to skip.")
    await ask_action(update, ctx, {**sess["data"], "thumb": ""})


# ---------------- txt upload ----------------
@guard()
async def on_document(update, ctx):
    uid = update.effective_user.id
    doc = update.message.document
    if not (doc.file_name or "").lower().endswith(".txt"):
        return await update.message.reply_text("Send a .txt file.")
    path = os.path.join(config.WORKDIR, f"{uid}_{ts_name()}.txt")
    await (await doc.get_file()).download_to_drive(path)
    with open(path, "r", errors="ignore") as f:
        items = parse_txt(f.read())
    os.remove(path)
    if not items:
        return await update.message.reply_text("No links in that file.")
    jid = await db.save_job([i.__dict__ for i in items])
    await db.set_state(uid, "name", {"job": jid, "mode": "upload",
                                     "url": "", "site": "txt"})
    pdfs = sum(1 for i in items if i.kind == "pdf")
    await update.message.reply_text(
        f"Parsed {len(items)} links ({len(items)-pdfs} videos, {pdfs} PDFs).\n\n"
        "Send a batch name.")


# ---------------- job runner ----------------
async def run_job(ctx, msg, uid, data):
    job = await db.get_job(data["job"])
    if not job:
        return await msg.edit_text("Job expired, start again.")

    from extractors.base import MediaItem
    items = [MediaItem(**i) for i in job["items"]]
    name = data.get("name") or "Batch"
    quality = data.get("quality") or config.DEFAULT_QUALITY
    thumb = data.get("thumb") or ""
    await db.clear_state(uid)

    # TXT mode: no downloads
    if data.get("mode") == "txt":
        lines = [f"# {name}", f"# {len(items)} items", ""]
        for i, it in enumerate(items, 1):
            tag = "PDF" if it.kind == "pdf" else "VIDEO"
            lines.append(f"{i}. [{tag}] {it.title} | {it.url}")
        body = "\n".join(lines)
        path = os.path.join(config.WORKDIR, f"{name[:40]}_{ts_name()}.txt")
        with open(path, "w") as f:
            f.write(body)
        await ctx.bot.send_document(uid, InputFile(path, filename=os.path.basename(path)),
                                    caption=f"{name}\n{len(items)} links")
        os.remove(path)
        await db.bump_usage(uid)
        await msg.edit_text(f"Done. {len(items)} links sent.")
        return

    total = len(items)

    async def progress(i, n, title, phase, cur, tot):
        try:
            pct = f" {cur*100//tot}%" if tot else ""
            await msg.edit_text(
                f"{name}\n{i}/{n} — {phase}{pct}\n{title[:80]}"
                f"{chr(10)+human(cur)+' / '+human(tot) if tot else ''}")
        except Exception:
            pass

    await ctx.bot.send_chat_action(uid, ChatAction.UPLOAD_VIDEO)
    res = await upload_job(ctx.bot_data["pyro"], uid, items, name, quality, thumb, progress)
    await db.bump_usage(uid)
    await msg.edit_text(
        f"Finished {name}\n"
        f"Sent: {res['sent']}  Failed: {res['failed']}  Too big: {res['skipped']}")

    if config.LOG_CHANNEL:
        try:
            await ctx.bot.send_message(
                config.LOG_CHANNEL,
                f"{uid} · {name} · sent {res['sent']} / {total}")
        except Exception:
            pass


# ---------------- admin ----------------
@guard(admin=True)
async def cmd_admin(update, ctx):
    s = await db.stats()
    c = await db.cfg()
    await update.message.reply_text(
        f"Admin panel\n\nUsers {s['users']} · approved {s['approved']} · "
        f"banned {s['banned']} · jobs {s['jobs']}\n"
        f"Auto-approve: {c.get('auto_approve')} · Maintenance: {c.get('maintenance')}",
        reply_markup=kb([
            [InlineKeyboardButton("Toggle auto-approve", callback_data="adm:auto"),
             InlineKeyboardButton("Toggle maintenance", callback_data="adm:maint")],
            [InlineKeyboardButton("Pending users", callback_data="adm:pending")],
        ]))


async def admin_cb(q, d):
    c = await db.cfg()
    if d == "adm:auto":
        await db.set_cfg("auto_approve", not c.get("auto_approve"))
        return await q.edit_message_text(f"Auto-approve: {not c.get('auto_approve')}")
    if d == "adm:maint":
        await db.set_cfg("maintenance", not c.get("maintenance"))
        return await q.edit_message_text(f"Maintenance: {not c.get('maintenance')}")
    if d == "adm:pending":
        rows = [u async for u in db.users.find({"approved": False, "banned": False}).limit(30)]
        if not rows:
            return await q.edit_message_text("Nobody pending.")
        await q.edit_message_text("Approve with /approve <id>")
        for u in rows:
            await q.message.reply_text(f"{u['_id']} · {u.get('name')} · @{u.get('username')}")


@guard(admin=True)
async def cmd_approve(update, ctx):
    if not ctx.args:
        return await update.message.reply_text("Usage: /approve <id>")
    uid = int(ctx.args[0])
    await db.users.update_one({"_id": uid}, {"$set": {"approved": True}}, upsert=True)
    await update.message.reply_text("Approved.")
    try:
        await ctx.bot.send_message(uid, "You're approved. Send /start")
    except Exception:
        pass


@guard(admin=True)
async def cmd_ban(update, ctx):
    if not ctx.args:
        return await update.message.reply_text("Usage: /ban <id>")
    uid = int(ctx.args[0])
    await db.users.update_one({"_id": uid}, {"$set": {"banned": True}}, upsert=True)
    await update.message.reply_text("Banned.")


@guard(admin=True)
async def cmd_unban(update, ctx):
    if not ctx.args:
        return await update.message.reply_text("Usage: /unban <id>")
    uid = int(ctx.args[0])
    await db.users.update_one({"_id": uid}, {"$set": {"banned": False, "approved": True}}, upsert=True)
    await update.message.reply_text("Unbanned.")


@guard(admin=True)
async def cmd_setlimit(update, ctx):
    if len(ctx.args) < 2:
        return await update.message.reply_text("Usage: /setlimit <id> <n>")
    await db.users.update_one({"_id": int(ctx.args[0])},
                              {"$set": {"limit": int(ctx.args[1])}}, upsert=True)
    await update.message.reply_text("Limit set.")


@guard(admin=True)
async def cmd_stats(update, ctx):
    s = await db.stats()
    await update.message.reply_text(
        f"Users {s['users']} · approved {s['approved']} · banned {s['banned']} · jobs {s['jobs']}")


@guard(admin=True)
async def cmd_broadcast(update, ctx):
    if not ctx.args:
        return await update.message.reply_text("Usage: /broadcast <text>")
    text = update.message.text.split(" ", 1)[1]
    ok = 0
    async for u in db.users.find({"banned": {"$ne": True}}):
        try:
            await ctx.bot.send_message(u["_id"], text)
            ok += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)
    await update.message.reply_text(f"Sent to {ok}.")


# ---------------- health server ----------------
async def health(request):
    return web.Response(text="ok")


async def start_health():
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", config.PORT).start()


# ---------------- main ----------------
async def main():
    await db.init()
    await start_health()

    pyro = Pyro(
        name="coach2tg",
        api_id=config.API_ID,
        api_hash=config.API_HASH,
        session_string=config.SESSION or None,
        bot_token=None if config.SESSION else config.BOT_TOKEN,
        in_memory=True,
        no_updates=True,
    )
    await pyro.start()
    await pyro.get_me()          # <-- fails fast on bad credentials

    app = ApplicationBuilder().token(config.BOT_TOKEN).concurrent_updates(True).build()
    app.bot_data["pyro"] = pyro

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("id", cmd_id))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(CommandHandler("link", cmd_link))
    app.add_handler(CommandHandler("upload", cmd_upload))
    app.add_handler(CommandHandler("txt", cmd_txt))
    app.add_handler(CommandHandler("token", cmd_token))
    app.add_handler(CommandHandler("creds", cmd_creds))
    app.add_handler(CommandHandler("skip", cmd_skip))
    app.add_handler(CommandHandler("admin", cmd_admin))
    app.add_handler(CommandHandler("approve", cmd_approve))
    app.add_handler(CommandHandler("ban", cmd_ban))
    app.add_handler(CommandHandler("unban", cmd_unban))
    app.add_handler(CommandHandler("setlimit", cmd_setlimit))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("broadcast", cmd_broadcast))

    app.add_handler(CallbackQueryHandler(on_cb))
    app.add_handler(MessageHandler(filters.PHOTO, on_photo))
    app.add_handler(MessageHandler(filters.Document.ALL, on_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))

    log.info("bot up")
    await app.initialize()
    await app.start()
    await app.updater.start_polling(drop_pending_updates=True)
    while True:
        await asyncio.sleep(3600)


if __name__ == "__main__":
    asyncio.run(main())
