"""Lógica pura de Centinela TKA: códigos, transiciones y formatos. Sin secretos."""
import re, sqlite3, time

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
    # JSON-ish: "code": "ABC123" tiene prioridad
    for m in re.finditer(r'"(?:code|codigo|gift_code)"\s*:\s*"([A-Za-z0-9_-]{5,25})"', text):
        c = normalize_code(m.group(1))
        if c and c not in STOP:
            out[c] = {"code": c, "source": source, "vip": is_vip(c, text[max(0,m.start()-200):m.end()+200]), "expires": _find_expiry(text[m.end():m.end()+300])}
    if out:
        return list(out.values())
    plain = re.sub(r"<[^>]+>", " ", text)
    for m in CODE_RE.finditer(plain.upper()):
        c = m.group(0)
        if c in STOP or c.isdigit() or not any(ch.isdigit() for ch in c):
            continue
        ctx = plain[max(0, m.start()-160):m.end()+160]
        out[c] = {"code": c, "source": source, "vip": is_vip(c, ctx), "expires": _find_expiry(ctx)}
    return list(out.values())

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
                self.db.execute("UPDATE codes SET last_seen=?, vip=MAX(vip,?), expires=COALESCE(?,expires) WHERE code=?",
                                (now, 1 if it.get("vip") else 0, it.get("expires"), c))
            else:
                self.db.execute("INSERT INTO codes VALUES(?,?,?,?,?,?)",
                                (c, it.get("source","?"), 1 if it.get("vip") else 0, it.get("expires"), now, now))
                new.append({**it, "code": c})
        self.db.commit(); return new
    def recent_codes(self, limit=20):
        rows = self.db.execute("SELECT * FROM codes ORDER BY first_seen DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
    def all_codes(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM codes ORDER BY first_seen DESC").fetchall()]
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

def format_summary(bots, codes, commits, disk, uptime_h):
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
    lines.append(f"**Mini-1:** disco libre {disk} · uptime {uptime_h:.1f} h")
    return "\n".join(lines)[:1900]
