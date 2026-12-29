"""Centinela TKA — vigía privado, colector de códigos, respaldos y alertas.
Reutiliza la app/token de ORA TKA (#7990). No canjea códigos: TKA bot es el principal.
Sin secretos en código: todo por .env en mini-1."""
import asyncio, io, json, os, shutil, time, zipfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import aiohttp
from aiohttp import web
import discord
from discord import app_commands
from discord.ext import tasks

from logic import (Store, parse_codes_from_text, normalize_code, is_vip, transition,
                   format_summary, format_code_message, parse_concierge, format_concierge_message,
                   parse_news, format_news_message, format_health, format_svs_message,
                   extract_svs_events, format_ts, split_message)

BASE = Path(__file__).resolve().parent
TOKEN = os.getenv("DISCORD_TOKEN", "")
OWNER_ID = int(os.getenv("OWNER_ID", "0") or 0)
GUILD_ID = int(os.getenv("GUILD_ID", "1325826176991887500"))
GIFTS_DB_CHANNEL = int(os.getenv("GIFTS_DB_CHANNEL_ID", "0") or 0)
PRIVATE_CHANNEL = int(os.getenv("CENTINELA_PRIVATE_CHANNEL_ID", "0") or 0)  # solo si Brandon autoriza
CODE_LOG_CHANNEL = int(os.getenv("CODE_LOG_CHANNEL_ID", "1334924748819267685") or 0)  # #alliance-log
SUMMARY_HOUR = int(os.getenv("SUMMARY_HOUR", "9"))
WATCH = [s.strip() for s in os.getenv("WATCH_BOTS",
    "TKA bot,VoxBot,Emilia,Lingua TKA,Cadena TKA,Whiteout Survival,Magnus").split(",") if s.strip()]
HEALTH = {}
for pair in os.getenv("CENTINELA_HEALTH_URLS", "").split(","):
    if "=" in pair:
        k, v = pair.split("=", 1); HEALTH[k.strip()] = v.strip()
CODE_SOURCES = [s.strip() for s in os.getenv("CODE_SOURCES",
    "https://www.whiteoutsurvival.wiki/article/en/giftcodes-2,https://www.pocketgamer.com/whiteout-survival/codes/").split(",") if s.strip()]
NEWS_SOURCES = [s.strip() for s in os.getenv("NEWS_SOURCES",
    "https://www.whiteoutsurvival.wiki/news").split(",") if s.strip()]
# El Sneak Peek oficial ya no vive en wiki/sneak-peek (404 desde 2026-12-25);
# sin esta fuente el bloque Chief Concierge no se vigila (WOS2027 no se detectó).
CONCIERGE_SOURCES = [s.strip() for s in os.getenv("CONCIERGE_SOURCES",
    "https://whiteoutsurvival.dev/sneak-peek").split(",") if s.strip()]
REPOS = ["bot", "lingua-tka", "cadena-tka", "voxbot", "centinela-tka"]
API_TOKEN = os.getenv("CENTINELA_API_TOKEN", "")
API_PORT = int(os.getenv("CENTINELA_API_PORT", "8791"))
TZ = ZoneInfo("America/Mexico_City")
store = Store(str(BASE / "centinela.db"))
SOURCE_STATUS = {}  # host -> bool, último intento
BACKUPS = BASE / "respaldos"; BACKUPS.mkdir(exist_ok=True)

intents = discord.Intents.default(); intents.members = True; intents.presences = True; intents.message_content = True
bot = discord.Client(intents=intents)
tree = app_commands.CommandTree(bot)
START = time.time()

async def owner_user():
    global OWNER_ID
    if not OWNER_ID:
        info = await bot.application_info()
        OWNER_ID = info.owner.id
    return bot.get_user(OWNER_ID) or await bot.fetch_user(OWNER_ID)

async def dm(text):
    try:
        u = await owner_user()
        for part in split_message(text): await u.send(part)
    except Exception as e:
        print("DM falló:", e, flush=True)
    if PRIVATE_CHANNEL:
        ch = bot.get_channel(PRIVATE_CHANNEL)
        if ch:
            try:
                for part in split_message(text): await ch.send(part)
            except Exception: pass

async def dm_only(text):
    try:
        u = await owner_user()
        for part in split_message(text): await u.send(part)
        return True
    except Exception as e:
        print("DM falló:", e, flush=True); return False

async def publish_to_log(text):
    """Publica en #alliance-log; si falta permiso/canal, avisa DM y no cae."""
    if not CODE_LOG_CHANNEL:
        return False
    ch = bot.get_channel(CODE_LOG_CHANNEL)
    if ch is None:
        try: ch = await bot.fetch_channel(CODE_LOG_CHANNEL)
        except Exception: ch = None
    if ch is None:
        await dm_only("⚠️ Centinela no encontró #alliance-log para publicar códigos/Concierge.")
        return False
    try:
        for part in split_message(text): await ch.send(part)
        return True
    except Exception as e:
        print("publicar en log falló:", e, flush=True)
        await dm_only(f"⚠️ Centinela no pudo publicar en #alliance-log ({type(e).__name__}). Revisa permisos del bot en ese canal.")
        return False

def is_owner(inter):
    return OWNER_ID and inter.user.id == OWNER_ID

async def guard(inter):
    global OWNER_ID
    if not OWNER_ID:
        await owner_user()
    if not is_owner(inter):
        await inter.response.send_message("Solo Brandon.", ephemeral=True); return False
    return True

def guild_bots():
    g = bot.get_guild(GUILD_ID); out = []
    if not g: return out
    for name in WATCH:
        m = discord.utils.find(lambda x, n=name: x.bot and (x.name.lower() == n.lower() or (x.nick or "").lower() == n.lower()), g.members)
        if m:
            out.append((name, m.status != discord.Status.offline))
    return out

def guild_stats():
    g = bot.get_guild(GUILD_ID)
    if not g: return {}
    humans = [m for m in g.members if not m.bot]
    bots = [m for m in g.members if m.bot]
    return {"total": len(g.members), "humans": len(humans), "bots": len(bots),
            "humans_online": sum(1 for m in humans if m.status != discord.Status.offline),
            "bots_online": sum(1 for m in bots if m.status != discord.Status.offline)}

def health_snapshot():
    out = {}
    for name in HEALTH:
        v = store.get_kv(f"health:{name}")
        if v is not None: out[name] = v == "1"
    return out

def health_text():
    return format_health(guild_bots(), guild_stats(), disk_free(), (time.time()-START)/3600,
        len(store.all_codes()), store.codes_since(time.time()-86400), store.unpublished_count(),
        sources=dict(SOURCE_STATUS), health_checks=health_snapshot(),
        last_summary=store.get_kv("last_summary"))

async def fetch_text(session, url):
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=20),
                               headers={"User-Agent": "CentinelaTKA/1.0"}) as r:
            SOURCE_STATUS[url.split("/")[2]] = r.status == 200
            if r.status == 200:
                return await r.text()
    except Exception as e:
        SOURCE_STATUS[url.split("/")[2]] = False
        print("fuente códigos", url, "falló:", type(e).__name__, flush=True)
    return None

async def collect_codes(session):
    items = []; concierge = []
    for url in CODE_SOURCES:
        txt = await fetch_text(session, url)
        if txt:
            items += parse_codes_from_text(txt, source=url.split("/")[2])
            info = parse_concierge(txt, source_url=url)
            if info: concierge.append(info)
    for url in CONCIERGE_SOURCES:
        txt = await fetch_text(session, url)
        if txt:
            info = parse_concierge(txt, source_url=url)
            if info:
                concierge.append(info)
                for code in info.get("codes", []):
                    items.append({"code": code, "source": "Chief Concierge Sneak Peek",
                                  "vip": is_vip(code, info["summary"]),
                                  "expires": info.get("expires"),
                                  "requirement": "Chief Concierge" if is_vip(code, info["summary"]) else None})
    if GIFTS_DB_CHANNEL:
        ch = bot.get_channel(GIFTS_DB_CHANNEL)
        if ch:
            try:
                async for msg in ch.history(limit=50):
                    items += parse_codes_from_text(msg.content, source="#gifts-db")
            except Exception as e:
                print("#gifts-db sin acceso:", e, flush=True)
    return items, concierge

def export_codes_json():
    data = {"generated_at": int(time.time()), "codes": store.all_codes()}
    (BASE / "codigos.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
    return data

async def check_concierge(infos, announce=True):
    """Avisa solo cambios reales del bloque Chief Concierge (hash en SQLite/kv)."""
    if not infos:
        return None
    info = max(infos, key=lambda i: len(i["summary"]))
    prev = store.get_kv("concierge_hash")
    if prev == info["hash"]:
        return None
    store.set_kv("concierge_hash", info["hash"])
    store.set_kv("concierge_info", json.dumps(info, ensure_ascii=False))
    if prev is None:
        print("concierge: línea base guardada, sin aviso inicial", flush=True)
        return None
    if announce:
        await dm_only(format_concierge_message(info))
        await publish_to_log(format_concierge_message(info, lang="en"))
    return info

async def check_news(announce=True):
    infos = []
    async with aiohttp.ClientSession() as s:
        for url in NEWS_SOURCES:
            txt = await fetch_text(s, url)
            if txt:
                info = parse_news(txt, source_url=url)
                if info: infos.append(info)
            else:
                print("fuente novedades no accesible:", url, flush=True)
    if not infos:
        return None
    info = max(infos, key=lambda i: len(i["lines"]))
    prev = store.get_kv("news_hash")
    if prev == info["hash"]:
        return None
    store.set_kv("news_hash", info["hash"])
    store.set_kv("news_info", json.dumps(info, ensure_ascii=False))
    if prev is None:
        print("novedades: línea base guardada, sin publicar viejos", flush=True)
        return None
    if announce:
        await dm_only(format_news_message(info))
        await publish_to_log(format_news_message(info, lang="en"))
    return info

async def check_codes(announce=True):
    async with aiohttp.ClientSession() as s:
        items, concierge = await collect_codes(s)
    baseline = store.get_kv("codes_baseline") is None
    new = store.add_codes(items)
    export_codes_json()
    await check_concierge(concierge, announce=announce and not baseline)
    await check_news(announce=announce and not baseline)
    if baseline:
        store.set_kv("codes_baseline", "1")
        store.mark_published([c["code"] for c in store.all_codes()])  # viejos no se publican
        print(f"códigos: línea base {len(items)} vistos, sin aviso inicial", flush=True)
        return []
    if announce:
        for c in new:
            await dm_only(format_code_message(c))
            if await publish_to_log(format_code_message(c, lang="en")):
                store.mark_published([c["code"]])
    return new

async def publish_unpublished(limit=20):
    rows = store.unpublished_codes(limit)
    done = []
    for c in rows:
        if await publish_to_log(format_code_message(c, lang="en")):
            done.append(c["code"])
    if done:
        store.mark_published(done)
    return done

async def commits():
    out = []
    async with aiohttp.ClientSession() as s:
        for repo in REPOS:
            try:
                async with s.get(f"https://api.github.com/repos/zakponeck/{repo}/commits?per_page=1",
                                 timeout=aiohttp.ClientTimeout(total=15),
                                 headers={"User-Agent": "CentinelaTKA/1.0"}) as r:
                    if r.status == 200:
                        d = (await r.json())[0]
                        out.append((repo, d["sha"][:7], d["commit"]["message"].splitlines()[0][:60]))
            except Exception:
                pass
    return out

def disk_free():
    u = shutil.disk_usage("/")
    return f"{u.free/1e9:.1f}/{u.total/1e9:.1f} GB"

def make_backup():
    stamp = datetime.now(TZ).strftime("%Y%m%d-%H%M")
    path = BACKUPS / f"centinela-{stamp}.zip"
    inventory = {"fecha": stamp, "bots_vigilados": WATCH, "guild": GUILD_ID,
                  "codigos": len(store.all_codes()),
                 "nota": "Sin tokens ni .env, sin datos de jugadores. No canjea ni toca el registro."}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("centinela.db", "codigos.json"):
            p = BASE / name
            if p.exists(): z.write(p, name)
        z.writestr("inventario.json", json.dumps(inventory, ensure_ascii=False, indent=1))
    old = sorted(BACKUPS.glob("centinela-*.zip"))[:-7]
    for p in old: p.unlink()
    return path

async def summary_text():
    gs = guild_stats()
    extra = []
    if gs:
        extra.append(f"**Miembros TKA:** {gs['total']} · {gs['humans_online']}/{gs['humans']} personas en línea · {gs['bots_online']}/{gs['bots']} bots en línea")
    extra.append(f"**Códigos 24 h:** {store.codes_since(time.time()-86400)} nuevos · {store.unpublished_count()} sin publicar")
    raw = store.get_kv("news_info")
    if raw:
        svs = extract_svs_events(json.loads(raw))
        if svs:
            extra.append("**SvS/eventos (fuente):** " + " · ".join(svs[:3]))
    return format_summary(guild_bots(), store.recent_codes(10), await commits(),
                          disk_free(), (time.time() - START) / 3600, extra=extra)

@tasks.loop(minutes=3)
async def watch_loop():
    now = int(time.time())
    for name, online in guild_bots():
        row = store.db.execute("SELECT * FROM bot_state WHERE name=?", (name,)).fetchone()
        prev_o, prev_s, prev_a = (bool(row["online"]), row["since"], row["alerted"]) if row else (online, now, 0)
        alert, since, alerted = transition(prev_o, prev_s, prev_a, online, now)
        store.db.execute("INSERT OR REPLACE INTO bot_state VALUES(?,?,?,?)", (name, int(online), since, alerted))
        store.db.commit()
        if alert == "offline":
            await dm(f"🔴 **{name}** lleva caído +10 min en TKA.")
        elif alert == "online":
            await dm(f"🟢 **{name}** volvió en TKA.")
    if HEALTH:
        async with aiohttp.ClientSession() as s:
            for name, url in HEALTH.items():
                ok = False
                try:
                    async with s.get(url, timeout=aiohttp.ClientTimeout(total=15)) as r:
                        ok = r.status < 500
                except Exception:
                    ok = False
                key = f"health:{name}"; prev = store.get_kv(key)
                if prev == "1" and not ok:
                    await dm(f"🔴 Health check **{name}** falló.")
                elif prev == "0" and ok:
                    await dm(f"🟢 Health check **{name}** volvió.")
                store.set_kv(key, "1" if ok else "0")

@tasks.loop(minutes=int(os.getenv("CODE_CHECK_MINUTES","3")))
async def codes_loop():
    await check_codes()

@tasks.loop(minutes=1)
async def daily_loop():
    now = datetime.now(TZ)
    today = now.strftime("%Y-%m-%d")
    if now.hour == SUMMARY_HOUR and now.minute == 0 and store.get_kv("last_summary") != today:
        store.set_kv("last_summary", today)
        make_backup()
        await dm(await summary_text())

# API HTTP local para que TKA bot consuma códigos en el futuro (solo localhost + token env)
async def api_codes(request):
    if not API_TOKEN or request.headers.get("Authorization") != f"Bearer {API_TOKEN}":
        return web.json_response({"error": "no autorizado"}, status=401)
    return web.json_response(export_codes_json())

async def start_api():
    if not API_TOKEN:
        print("API local apagada: falta CENTINELA_API_TOKEN", flush=True); return
    app = web.Application()
    app.router.add_get("/codigos", api_codes)
    runner = web.AppRunner(app); await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", API_PORT).start()
    print(f"API local códigos en 127.0.0.1:{API_PORT}/codigos", flush=True)

group = app_commands.Group(name="centinela", description="Centinela TKA privado")

@group.command(name="estado", description="Estado de bots vigilados")
async def estado(inter):
    if not await guard(inter): return
    await inter.response.send_message(health_text(), ephemeral=True)

@group.command(name="resumen", description="Resumen diario ahora")
async def resumen(inter):
    if not await guard(inter): return
    await inter.response.defer(ephemeral=True)
    await inter.followup.send(await summary_text(), ephemeral=True)

@group.command(name="codigos", description="Códigos recientes; accion=publicar manda no publicados a #alliance-log")
@app_commands.describe(accion="publicar (opcional)")
async def codigos(inter, accion: str = ""):
    if not await guard(inter): return
    await inter.response.defer(ephemeral=True)
    new = await check_codes()
    if accion.strip().lower() == "publicar":
        done = await publish_unpublished()
        await inter.followup.send(f"📣 Publicados en #alliance-log: {len(done)}" +
            (": " + ", ".join(f"`{c}`" for c in done) if done else " (nada pendiente)"), ephemeral=True)
        return
    rows = store.recent_codes(20)
    txt = "\n".join(f"`{c['code']}`{' 👑VIP' if c['vip'] else ''} · {c['source']} · {format_ts(c['first_seen'])}" +
                    (f" · expira {c['expires']}" if c['expires'] else "") for c in rows) or "Ninguno todavía"
    await inter.followup.send(f"🎁 **Códigos** ({len(new)} nuevos ahora)\n{txt}", ephemeral=True)

@group.command(name="codigo", description="Agregar código manual")
@app_commands.describe(accion="agregar", codigo="código", expira="expiración opcional")
async def codigo(inter, accion: str, codigo: str, expira: str = ""):
    if not await guard(inter): return
    c = normalize_code(codigo)
    new = store.add_codes([{"code": c, "source": "manual Brandon", "vip": is_vip(c), "expires": expira or None}])
    export_codes_json()
    if new:
        if await publish_to_log(format_code_message(new[0], lang="en")):
            store.mark_published([c])
    await inter.response.send_message(
        f"{'✅ Agregado y publicado en #alliance-log' if new else 'ℹ️ Ya estaba'} `{c}`{' 👑VIP' if is_vip(c) else ''}. No canjeado.", ephemeral=True)

@group.command(name="concierge", description="Última información Chief Concierge conocida")
async def concierge(inter):
    if not await guard(inter): return
    await inter.response.defer(ephemeral=True)
    await check_codes()
    raw = store.get_kv("concierge_info")
    if not raw:
        await inter.followup.send("👑 Sin información Chief Concierge todavía en las fuentes.", ephemeral=True)
        return
    parts = split_message(format_concierge_message(json.loads(raw)))
    await inter.followup.send(parts[0], ephemeral=True)
    for part in parts[1:]:
        await inter.followup.send(part, ephemeral=True)

@group.command(name="novedades", description="Última actualización/información Whiteout Survival conocida")
async def novedades(inter):
    if not await guard(inter): return
    await inter.response.defer(ephemeral=True)
    await check_codes()
    raw = store.get_kv("news_info")
    if not raw:
        await inter.followup.send("📰 Sin novedades todavía en las fuentes.", ephemeral=True)
        return
    await inter.followup.send(format_news_message(json.loads(raw)), ephemeral=True)

@group.command(name="salud", description="Panel de salud Centinela/mini-1/bots/fuentes")
async def salud(inter):
    if not await guard(inter): return
    await inter.response.defer(ephemeral=True)
    await check_codes(announce=False)
    await inter.followup.send(health_text(), ephemeral=True)

@group.command(name="svs", description="SvS y eventos: último conocido de las fuentes")
async def svs(inter):
    if not await guard(inter): return
    await inter.response.defer(ephemeral=True)
    await check_codes()
    raw = store.get_kv("news_info")
    await inter.followup.send(format_svs_message(json.loads(raw) if raw else None), ephemeral=True)

@group.command(name="respaldo", description="Crear respaldo ahora")
async def respaldo(inter):
    if not await guard(inter): return
    p = make_backup()
    await inter.response.send_message(f"💾 Respaldo `{p.name}` en mini-1 (sin tokens/.env).", ephemeral=True)

@group.command(name="ayuda", description="Ayuda de Centinela")
async def ayuda(inter):
    if not await guard(inter): return
    await inter.response.send_message(
        "🛡️ `/centinela estado|resumen|codigos|codigos publicar|codigo agregar|concierge|novedades|respaldo`\n"
        "Vigilo bots, junto códigos, publico nuevos en #alliance-log y aviso Concierge por DM/log. "
        "No canjeo códigos ni toco el registro: eso es TKA bot.", ephemeral=True)

tree.add_command(group)

@bot.event
async def on_ready():
    await owner_user()
    await tree.sync()
    export_codes_json()
    for loop in (watch_loop, codes_loop, daily_loop):
        if not loop.is_running(): loop.start()
    await start_api()
    print(f"Centinela listo como {bot.user}, owner {OWNER_ID}", flush=True)

if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("Falta DISCORD_TOKEN en .env")
    bot.run(TOKEN)
