"""Lógica pura de Centinela TKA: códigos, transiciones y formatos. Sin secretos."""
import hashlib, html, re, sqlite3, time
from datetime import datetime
from zoneinfo import ZoneInfo
TZ = ZoneInfo("America/Mexico_City")

CODE_RE = re.compile(r"\b[A-Z0-9][A-Z0-9_-]{4,24}\b")
STOP = {"WHITEOUT","SURVIVAL","DISCORD","SNEAK","PEEK","GIFT","CODE","CODES","CHIEF","CONCIERGE","EXPIRES","REDEEM","ALLIANCE","STATE","SERVER","UPDATE","WINTER","SUMMER","SPRING","AUTUMN","OFFICIAL","WIKI","HTTPS","HTTP"}

def normalize_code(raw):
    return re.sub(r"[^A-Z0-9_-]", "", (raw or "").strip().upper())

def is_vip(code, context=""):
    c = normalize_code(code)
    ctx = (context or "").lower()
    return c.startswith("VIP") or "chief concierge" in ctx or "concierge" in ctx

def parse_codes_from_text(text, source="manual"):
    """Extrae códigos plausibles de texto/HTML/JSON ya descargado."""
    out = {}
    if not text:
        return []
    _w=text.find("Working"); _e=text.find("Expired",_w) if _w>=0 else -1
    if _w>=0 and _e>_w: text=text[_w:_e]
    # JSON-ish: "code": "ABC123" tiene prioridad
    for m in re.finditer(r'"(?:code|codigo|gift_code)"\s*:\s*"([A-Za-z0-9_-]{5,25})"', text):
        c = normalize_code(m.group(1))
        if c and c not in STOP:
            out[c] = {"code": c, "source": source, "vip": is_vip(c, text[max(0,m.start()-200):m.end()+200]), "expires": _find_expiry(text[m.end():m.end()+300]), "requirement": _find_requirement(text[max(0,m.start()-200):m.end()+300])}
    if out:
        return list(out.values())
    plain = re.sub(r"<[^>]+>", " ", text)
    for m in CODE_RE.finditer(plain.upper()):
        c = m.group(0)
        if c in STOP or c.isdigit() or re.fullmatch(r"20[0-9]{2}-.*|GIFTCODES.*", c) or not any(ch.isdigit() for ch in c):
            continue
        ctx = plain[max(0, m.start()-160):m.end()+160]
        out[c] = {"code": c, "source": source, "vip": is_vip(c, ctx), "expires": _find_expiry(ctx), "requirement": _find_requirement(ctx)}
    return list(out.values())

def _find_requirement(ctx):
    t = ctx or ""
    if re.search(r"chief concierge|concierge service", t, re.I):
        return "Chief Concierge"
    m = re.search(r"(?:furnace|horno)[^0-9]{0,20}(?:level|nivel|lv\.?)?\s*[≥>=]*\s*(\d+)", t, re.I)
    return f"Horno nivel {m.group(1)}+" if m else None

def _find_expiry(ctx):
    m = re.search(r"(20\d{2}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2})?(?:\s*UTC)?)", ctx or "")
    return m.group(1) if m else None

class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS codes(code TEXT PRIMARY KEY, source TEXT, vip INTEGER, expires TEXT, first_seen INTEGER, last_seen INTEGER);
        CREATE TABLE IF NOT EXISTS bot_state(name TEXT PRIMARY KEY, online INTEGER, since INTEGER, alerted INTEGER);
        CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
        """)
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(codes)")}
        if "published" not in cols:
            self.db.execute("ALTER TABLE codes ADD COLUMN published INTEGER DEFAULT 0")
        if "requirement" not in cols:
            self.db.execute("ALTER TABLE codes ADD COLUMN requirement TEXT")
        self.db.commit()
    def add_codes(self, items, now=None):
        """Devuelve solo códigos nuevos (dedupe normalizado)."""
        now = int(now or time.time()); new = []
        for it in items:
            c = normalize_code(it.get("code",""))
            if not c:
                continue
            cur = self.db.execute("SELECT code FROM codes WHERE code=?", (c,))
            if cur.fetchone():
                self.db.execute("UPDATE codes SET last_seen=?, vip=MAX(vip,?), expires=COALESCE(?,expires), requirement=COALESCE(?,requirement) WHERE code=?",
                                (now, 1 if it.get("vip") else 0, it.get("expires"), it.get("requirement"), c))
            else:
                self.db.execute("INSERT INTO codes(code,source,vip,expires,first_seen,last_seen,published,requirement) VALUES(?,?,?,?,?,?,0,?)",
                                (c, it.get("source","?"), 1 if it.get("vip") else 0, it.get("expires"), now, now, it.get("requirement")))
                new.append({**it, "code": c, "first_seen": now, "last_seen": now})
        self.db.commit(); return new
    def unpublished_codes(self, limit=20):
        rows = self.db.execute("SELECT * FROM codes WHERE COALESCE(published,0)=0 ORDER BY first_seen DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
    def mark_published(self, codes):
        for c in codes:
            self.db.execute("UPDATE codes SET published=1 WHERE code=?", (normalize_code(c),))
        self.db.commit()
    def recent_codes(self, limit=20):
        rows = self.db.execute("SELECT * FROM codes ORDER BY first_seen DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
    def all_codes(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM codes ORDER BY first_seen DESC").fetchall()]
    def codes_since(self, since):
        return self.db.execute("SELECT COUNT(*) FROM codes WHERE first_seen>=?", (int(since),)).fetchone()[0]
    def unpublished_count(self):
        return self.db.execute("SELECT COUNT(*) FROM codes WHERE COALESCE(published,0)=0").fetchone()[0]
    def get_kv(self, k, default=None):
        r = self.db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return r["v"] if r else default
    def set_kv(self, k, v):
        self.db.execute("INSERT OR REPLACE INTO kv VALUES(?,?)", (k, str(v))); self.db.commit()

def transition(prev_online, prev_since, prev_alerted, online, now, sustain_s=600):
    """Devuelve (alert, new_since, new_alerted). Sin spam: alerta offline solo tras sustain_s, y vuelta solo si se alertó."""
    if online:
        if not prev_online and prev_alerted:
            return ("online", now, 0)
        return (None, now if not prev_online else prev_since, 0)
    # offline
    since = prev_since if not prev_online else now
    if not prev_alerted and (now - since) >= sustain_s:
        return ("offline", since, 1)
    return (None, since, prev_alerted)

def format_summary(bots, codes, commits, disk, uptime_h, extra=None):
    lines = ["🛡️ **Centinela TKA — resumen**"]
    lines.append("**Bots:** " + (", ".join(f"{n} {'🟢' if o else '🔴'}" for n, o in bots) or "sin datos"))
    if codes:
        lines.append("**Códigos recientes:** " + ", ".join(
            f"`{c['code']}`{' 👑VIP' if c.get('vip') else ''}" for c in codes[:10]))
    else:
        lines.append("**Códigos recientes:** ninguno nuevo")
    if commits:
        lines.append("**Últimos commits:**")
        lines += [f"• {r}: `{s}` {m}" for r, s, m in commits]
    if extra:
        lines += [ln for ln in extra if ln]
    lines.append(f"**Mini-1:** disco libre {disk} · uptime {uptime_h:.1f} h")
    return "\n".join(lines)[:1900]


def _requirement_en(req):
    if not req:
        return req
    return re.sub(r"Horno nivel (\d+)\+", r"Furnace level \1+", req)

def format_code_message(c, lang="es"):
    """lang='en' para #alliance-log; español para DM/comandos de Brandon.
    No se traducen códigos ni nombres propios."""
    req = c.get("requirement") or ("Chief Concierge" if c.get("vip") else None)
    if lang == "en":
        lines = [f"🎁 **New gift code** `{c['code']}`" + (" 👑 VIP/Chief Concierge" if c.get("vip") else "")]
        lines.append(f"Source: {c.get('source','?')}")
        if c.get("first_seen"): lines.append(f"Detected: {format_ts(c['first_seen'])} (Mexico City)")
        if c.get("expires"): lines.append(f"Expires: {c['expires']}")
        if req: lines.append(f"Requirement: {_requirement_en(req)}")
        lines.append("Centinela only reports it; redemption is handled by TKA bot.")
        return "\n".join(lines)
    lines = [f"🎁 **Código nuevo** `{c['code']}`" + (" 👑 VIP/Chief Concierge" if c.get("vip") else "")]
    lines.append(f"Fuente: {c.get('source','?')}")
    if c.get("first_seen"): lines.append(f"Detectado: {format_ts(c['first_seen'])} (hora CDMX)")
    if c.get("expires"): lines.append(f"Expira: {c['expires']}")
    if req: lines.append(f"Requisito: {req}")
    lines.append("Centinela solo avisa; el canje lo hace TKA bot.")
    return "\n".join(lines)

def parse_concierge(text, source_url=""):
    """Extrae bloque Chief Concierge fiel de Sneak Peek/wiki; None si no hay."""
    if not text or "concierge" not in text.lower():
        return None
    # Fuera scripts/estilos: su hash cambia en cada build y generaría avisos falsos.
    text = re.sub(r"<(script|style)\b.*?</\1>", "\n", text, flags=re.I | re.S)
    plain = html.unescape(re.sub(r"<[^>]+>", "\n", text))
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in plain.splitlines()]
    lines = [ln for ln in lines if ln and len(ln) <= 300]
    # Anclar al encabezado y conservar el Sneak Peek COMPLETO (evento, fechas,
    # recompensas y código), no solo las líneas del código. Cortar antes del
    # contenido editorial/FAQ de la página.
    anchored = False
    for i, ln in enumerate(lines):
        if "chief concierge: sneak peek" in ln.lower():
            lines = lines[i:i + 120]
            anchored = True
            break
    if anchored:
        end_markers = ("what sneak peeks cover", "how to read whiteout survival sneak peeks",
                       "frequently asked questions", "preparing for an update",
                       "sneak peek tracker", "reading upcoming update previews")
        picked = []
        for ln in lines:
            if any(m in ln.lower() for m in end_markers):
                break
            picked.append(ln)
    else:
        picked = []
        for i, ln in enumerate(lines):
            low = ln.lower()
            if "concierge" in low or "gift code" in low or "valid until" in low:
                picked += lines[max(0, i-1):i+4]
    # dedupe conservando orden (sin borrar fechas repetidas de secciones distintas:
    # solo duplicados consecutivos)
    ui = {"get alerts", "refresh", "share", "copy code", "redeem", "english verified",
          "updated", "official wiki"}
    uniq = []
    for ln in picked:
        if ln.lower() in ui:
            continue
        if not uniq or uniq[-1] != ln:
            uniq.append(ln)
    if not uniq:
        return None
    summary = "\n".join(uniq)[:3500]
    codes = [c["code"] for c in parse_codes_from_text(summary)
             if c.get("vip") or re.search(r"gift code", summary, re.I)]
    # v2: fuerza una republicación completa tras el arreglo (antes solo salió el código)
    digest = hashlib.sha256(("concierge-v2\n" + summary.lower()).encode()).hexdigest()
    return {"summary": summary, "codes": codes, "source": source_url, "hash": digest,
            "expires": _find_expiry(summary)}

def format_concierge_message(info, lang="es"):
    if lang == "en":
        lines = ["👑 **Chief Concierge Service — new information**", info["summary"]]
        if info.get("codes"):
            lines.append("Codes: " + ", ".join(f"`{c}`" for c in info["codes"]))
        if info.get("expires"):
            lines.append(f"Expires: {info['expires']}")
        if info.get("source"):
            lines.append(f"Source: {info['source']}")
        return "\n".join(lines)
    lines = ["👑 **Chief Concierge Service — información nueva**", info["summary"]]
    if info.get("codes"):
        lines.append("Códigos: " + ", ".join(f"`{c}`" for c in info["codes"]))
    if info.get("expires"):
        lines.append(f"Expira: {info['expires']}")
    if info.get("source"):
        lines.append(f"Fuente: {info['source']}")
    return "\n".join(lines)

def split_message(text, limit=1900):
    """Parte en mensajes Discord sin cortar líneas salvo líneas gigantes."""
    chunks, cur = [], ""
    for ln in text.splitlines():
        while len(ln) > limit:
            if cur:
                chunks.append(cur); cur = ""
            chunks.append(ln[:limit]); ln = ln[limit:]
        if cur and len(cur) + 1 + len(ln) > limit:
            chunks.append(cur); cur = ln
        else:
            cur = f"{cur}\n{ln}" if cur else ln
    if cur:
        chunks.append(cur)
    return chunks or [""]


NEWS_KEYWORDS = ("update", "event", "hero", "generation", "gen ", "transfer", "state of power",
                 "svs", "new content", "releasing", "maintenance", "server", "alliance",
                 "actualización", "evento", "héroe", "transferencia")

def parse_news(text, source_url=""):
    """Extrae novedades relevantes; hash solo de líneas relevantes normalizadas (sin spam por formato)."""
    if not text:
        return []
    _w=text.find("Working"); _e=text.find("Expired",_w) if _w>=0 else -1
    if _w>=0 and _e>_w: text=text[_w:_e]
    plain = html.unescape(re.sub(r"<[^>]+>", "\n", text))
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in plain.splitlines()]
    lines = [ln for ln in lines if 8 <= len(ln) <= 300]
    title = lines[0] if lines else "Whiteout Survival"
    picked = []
    for ln in lines:
        low = ln.lower()
        if any(k in low for k in NEWS_KEYWORDS) or re.search(r"20\d{2}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}/\d{1,2}/20\d{2}", ln):
            if ln not in picked:
                picked.append(ln)
    picked = picked[:14]
    if len(picked) < 2:
        return None
    normalized = "\n".join(re.sub(r"[^a-z0-9 ]", "", ln.lower()) for ln in picked)
    return {"title": title[:160], "lines": picked, "source": source_url,
            "hash": hashlib.sha256(normalized.encode()).hexdigest(),
            "date": _find_expiry(" ".join(picked))}

def format_news_message(info, lang="es"):
    if lang == "en":
        lines = ["📰 **Whiteout Survival — update / new information**", f"**{info['title']}**"]
        lines += [f"• {ln}" for ln in info["lines"][:10]]
        if info.get("date"): lines.append(f"Detected date: {info['date']}")
        if info.get("source"): lines.append(f"Source: {info['source']}")
        lines.append("Faithful summary from the source; check the link for full details.")
        return "\n".join(lines)[:1900]
    lines = ["📰 **Whiteout Survival — actualización / información nueva**", f"**{info['title']}**"]
    lines += [f"• {ln}" for ln in info["lines"][:10]]
    if info.get("date"): lines.append(f"Fecha detectada: {info['date']}")
    if info.get("source"): lines.append(f"Fuente: {info['source']}")
    lines.append("Resumen fiel de la fuente; revisa el enlace para el detalle completo.")
    return "\n".join(lines)[:1900]


def format_ts(ts):
    try:
        return datetime.fromtimestamp(int(ts), TZ).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(ts)

SVS_EVENT_KEYWORDS = ("svs", "state of power", "event", "evento", "transfer", "transferencia",
                      "frostfire", "bear trap", "trampa de osos", "foundry", "canyon", "maintenance",
                      "mantenimiento", "update", "actualización")

def extract_svs_events(info):
    """Líneas SvS/eventos de la última novedad conocida; [] si no hay."""
    if not info:
        return []
    lines = info.get("lines") or []
    picked = [ln for ln in lines if any(k in ln.lower() for k in SVS_EVENT_KEYWORDS)]
    return picked[:10]

def format_svs_message(info, lang="es"):
    picked = extract_svs_events(info)
    if lang == "en":
        lines = ["⚔️ **SvS / events — latest known from sources**"]
        lines += [f"• {ln}" for ln in picked] or ["No SvS/event lines in the latest source yet; Centinela keeps watching without inventing dates."]
        if info and info.get("source"): lines.append(f"Source: {info['source']}")
        return "\n".join(lines)[:1900]
    lines = ["⚔️ **SvS / eventos — último conocido de las fuentes**"]
    lines += [f"• {ln}" for ln in picked] or ["Sin líneas SvS/eventos en la última fuente todavía; Centinela sigue vigilando sin inventar fechas."]
    if info and info.get("date"): lines.append(f"Fecha detectada: {info['date']}")
    if info and info.get("source"): lines.append(f"Fuente: {info['source']}")
    return "\n".join(lines)[:1900]

def format_health(bots, guild_stats, disk, uptime_h, codes_total, codes_24h, unpublished,
                  sources=None, health_checks=None, last_summary=None):
    lines = ["🩺 **Centinela TKA — salud**"]
    lines.append("**Bots vigilados:** " + (", ".join(f"{n} {'🟢' if o else '🔴'}" for n, o in bots) or "sin datos de presencia"))
    if guild_stats:
        lines.append(f"**TKA Discord:** {guild_stats.get('total','?')} miembros · {guild_stats.get('humans_online','?')}/{guild_stats.get('humans','?')} personas en línea · {guild_stats.get('bots_online','?')}/{guild_stats.get('bots','?')} bots en línea")
    lines.append(f"**Códigos:** {codes_total} en libreta · {codes_24h} nuevos 24 h · {unpublished} sin publicar en #alliance-log")
    if sources:
        lines.append("**Fuentes:** " + ", ".join(f"{k} {'🟢' if v else '🔴'}" for k, v in sources.items()))
    if health_checks:
        lines.append("**Health checks:** " + ", ".join(f"{k} {'🟢' if v else '🔴'}" for k, v in health_checks.items()))
    else:
        lines.append("**Health checks HTTP:** no configurados (la caída se vigila por presencia en Discord)")
    if last_summary:
        lines.append(f"**Último resumen diario:** {last_summary}")
    lines.append(f"**Mini-1:** disco libre {disk} · uptime {uptime_h:.1f} h")
    lines.append("No canjea códigos ni toca el registro: eso es TKA bot.")
    return "\n".join(lines)[:1900]
