import time
from motor.motor_asyncio import AsyncIOMotorClient
import config

_client = AsyncIOMotorClient(config.MONGO_URI)
db = _client[config.DB_NAME]

users    = db.users
sessions = db.sessions
creds    = db.creds
jobs     = db.jobs
settings = db.settings


async def init():
    await users.create_index("_id")
    await creds.create_index([("uid", 1), ("site", 1)], unique=True)
    await jobs.create_index("created")
    await settings.update_one(
        {"_id": "cfg"},
        {"$setOnInsert": {
            "maintenance": False,
            "auto_approve": config.AUTO_APPROVE,
            "default_quality": config.DEFAULT_QUALITY,
            "free_limit": config.FREE_DAILY_LIMIT,
        }},
        upsert=True,
    )


async def cfg():
    d = await settings.find_one({"_id": "cfg"})
    if not d:
        await init()
        d = await settings.find_one({"_id": "cfg"})
    return d


async def set_cfg(k, v):
    await settings.update_one({"_id": "cfg"}, {"$set": {k: v}})


# ---------- users ----------
async def touch_user(u):
    await users.update_one(
        {"_id": u.id},
        {"$set": {"name": u.full_name, "username": u.username},
         "$setOnInsert": {"joined": int(time.time()), "approved": False,
                          "banned": False, "limit": None, "used": 0,
                          "used_day": "", "total": 0}},
        upsert=True,
    )
    return await users.find_one({"_id": u.id})


async def get_user(uid):
    return await users.find_one({"_id": uid})


async def is_admin(uid):
    return uid in config.ADMINS


async def is_allowed(uid):
    if uid in config.ADMINS:
        return True
    u = await users.find_one({"_id": uid})
    if not u or u.get("banned"):
        return False
    c = await cfg()
    return bool(u.get("approved") or c.get("auto_approve"))


async def bump_usage(uid, n=1):
    day = time.strftime("%Y-%m-%d")
    u = await users.find_one({"_id": uid})
    if u and u.get("used_day") != day:
        await users.update_one({"_id": uid}, {"$set": {"used_day": day, "used": 0}})
    await users.update_one({"_id": uid}, {"$inc": {"used": n, "total": n}})


async def usage_left(uid):
    if uid in config.ADMINS:
        return 10**9
    c = await cfg()
    u = await users.find_one({"_id": uid})
    if not u:
        return 0
    cap = u.get("limit")
    if cap is None:
        cap = c.get("free_limit", 15)
    day = time.strftime("%Y-%m-%d")
    used = u.get("used", 0) if u.get("used_day") == day else 0
    return max(0, cap - used)


# ---------- session ----------
async def set_state(uid, state, data=None):
    await sessions.update_one(
        {"_id": uid},
        {"$set": {"state": state, "data": data or {}}},
        upsert=True,
    )


async def get_state(uid):
    return await sessions.find_one({"_id": uid})


async def patch_data(uid, **kw):
    upd = {f"data.{k}": v for k, v in kw.items()}
    await sessions.update_one({"_id": uid}, {"$set": upd})


async def clear_state(uid):
    await sessions.delete_one({"_id": uid})


# ---------- creds ----------
async def save_cred(uid, site, token, extra=None):
    await creds.update_one(
        {"uid": uid, "site": site},
        {"$set": {"token": token, "extra": extra or {}, "ts": int(time.time())}},
        upsert=True,
    )


async def get_cred(uid, site):
    return await creds.find_one({"uid": uid, "site": site})


async def list_creds(uid):
    return [c async for c in creds.find({"uid": uid})]


async def del_cred(uid, site):
    await creds.delete_one({"uid": uid, "site": site})


# ---------- jobs ----------
async def save_job(items):
    r = await jobs.insert_one({"items": items, "created": int(time.time())})
    return str(r.inserted_id)


async def get_job(jid):
    from bson import ObjectId
    return await jobs.find_one({"_id": ObjectId(jid)})


async def stats():
    return {
        "users": await users.count_documents({}),
        "approved": await users.count_documents({"approved": True}),
        "banned": await users.count_documents({"banned": True}),
        "jobs": await jobs.count_documents({}),
    }
