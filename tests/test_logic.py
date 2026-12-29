import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from logic import Store, parse_codes_from_text, transition, format_summary, normalize_code

def test_dedupe(tmp_path):
    s = Store(str(tmp_path/"t.db"))
    assert len(s.add_codes([{"code":" vip1219 ","source":"a","vip":True}])) == 1
    assert s.add_codes([{"code":"VIP1219","source":"b"}]) == []
    assert s.recent_codes()[0]["vip"] == 1

def test_parse_json_and_wiki():
    items = parse_codes_from_text('{"code":"WINTER1219","expires":"2026-12-21"}', "api")
    assert items[0]["code"] == "WINTER1219"
    items = parse_codes_from_text("<p>Chief Concierge code VIP1219 expires 2026-12-21 23:59 UTC</p>", "wiki")
    vip = [i for i in items if i["code"]=="VIP1219"][0]
    assert vip["vip"] and "2026-12-21" in vip["expires"]

def test_transitions_no_spam():
    # cae: sin alerta inmediata, alerta tras 10 min, no repite, vuelta avisa una vez
    a,s,al = transition(True,0,0,False,100); assert a is None
    a,s,al = transition(False,s,al,False,100+601); assert a=="offline"
    a,s,al = transition(False,s,al,False,100+1200); assert a is None
    a,s,al = transition(False,s,al,True,2000); assert a=="online"
    a,s,al = transition(True,s,al,True,2100); assert a is None
    # caída corta sin alerta: vuelta silenciosa
    a,s,al = transition(True,0,0,False,100)
    a,s,al = transition(False,s,al,True,200); assert a is None

def test_summary():
    txt = format_summary([("TKA bot",True),("Lingua TKA",False)],
        [{"code":"VIP1219","vip":1}], [("bot","ff711bf","fix")], "5/10 GB", 3.2)
    assert "VIP1219" in txt and "ff711bf" in txt and "🔴" in txt

def test_normalize():
    assert normalize_code(" winter-1219! ") == "WINTER-1219"

from logic import format_code_message, parse_concierge, format_concierge_message, parse_news, format_news_message

def test_publish_dedupe(tmp_path):
    s = Store(str(tmp_path/"t.db"))
    s.add_codes([{"code":"WINTER1219","source":"wiki","requirement":"Horno nivel 9+"}])
    assert [c["code"] for c in s.unpublished_codes()] == ["WINTER1219"]
    s.mark_published(["winter1219"])
    assert s.unpublished_codes() == []
    msg = format_code_message(s.recent_codes()[0])
    assert "`WINTER1219`" in msg and "Horno nivel 9+" in msg and "wiki" in msg

def test_concierge_parse_and_format():
    html = "<h1>Sneak Peek</h1><p>Chief Concierge Exclusive Gift Code</p><p>VIP1219</p><p>Valid Until: 2026-12-21 23:59 UTC</p><p>Requirement: Must meet Chief Concierge service standards</p>"
    info = parse_concierge(html, "https://www.whiteoutsurvival.wiki/sneak-peek")
    assert info and "VIP1219" in info["codes"] and info["hash"]
    msg = format_concierge_message(info)
    assert "Chief Concierge" in msg and "VIP1219" in msg and "sneak-peek" in msg
    assert parse_concierge("<p>sin eso</p>") is None

def test_news_parse_hash_stable():
    a = parse_news("<h1>Sneak Peek</h1><p>We're releasing an update on 12/21/2026</p><p>New Event: Wintertide</p><p>Gen 11 Hero arrives</p>", "u")
    b = parse_news("<div>  Sneak Peek </div><p>We're releasing an update on 12/21/2026</p><p>New Event: Wintertide</p><p>Gen 11 Hero arrives</p>", "u")
    assert a and a["hash"] == b["hash"]
    assert "actualización" in format_news_message(a)

def test_log_messages_english_dm_spanish():
    c = {"code":"WINTER1219","source":"wiki","vip":0,"expires":"2026-12-21","requirement":"Horno nivel 9+"}
    en = format_code_message(c, lang="en")
    assert "New gift code" in en and "`WINTER1219`" in en and "Source:" in en
    assert "Expires:" in en and "Furnace level 9+" in en and "Código" not in en
    assert "Código nuevo" in format_code_message(c)
    info = parse_concierge("<p>Chief Concierge Exclusive Gift Code</p><p>VIP1219</p><p>Valid Until: 2026-12-21</p>", "https://x/sneak-peek")
    en = format_concierge_message(info, lang="en")
    assert "new information" in en and "Codes:" in en and "Source:" in en and "VIP1219" in en
    assert "información nueva" in format_concierge_message(info)
    news = parse_news("<h1>Sneak Peek</h1><p>We're releasing an update on 12/21/2026</p><p>New Event: Wintertide</p>", "u")
    en = format_news_message(news, lang="en")
    assert "update / new information" in en and "Source:" in en and "actualización" not in en
    assert "actualización" in format_news_message(news)

from logic import format_health, format_svs_message, extract_svs_events
def test_code_message_detected_time_and_counts(tmp_path):
    s = Store(str(tmp_path/"t.db"))
    new = s.add_codes([{"code":"NEWCODE1","source":"wiki"}], now=1766640000)
    assert new[0]["first_seen"] == 1766640000
    assert "Detectado:" in format_code_message(new[0]) and "wiki" in format_code_message(new[0])
    assert "Detected:" in format_code_message(new[0], lang="en")
    assert s.codes_since(1766640000-10) == 1 and s.unpublished_count() == 1

def test_health_and_svs():
    txt = format_health([("TKA bot",True)], {"total":73,"humans":60,"bots":13,"humans_online":20,"bots_online":10},
                        "40/45 GB", 2.0, 30, 2, 1, sources={"wiki":True}, health_checks={})
    assert "73 miembros" in txt and "20/60" in txt and "2 nuevos 24 h" in txt
    info = {"lines":["SvS State of Power starts soon","New Event: Wintertide","Random line"],"source":"u","date":"2026-12-25"}
    assert len(extract_svs_events(info)) == 2
    assert "SvS / eventos" in format_svs_message(info)
    assert "sin inventar" in format_svs_message(None)

def test_concierge_sneak_peek_dev():
    # Regresión 2026-12-29: WOS2027 no se detectó; la fuente wiki/sneak-peek da 404
    # y el bloque vive en whiteoutsurvival.dev/sneak-peek con navegación y scripts.
    from logic import parse_concierge
    html = ("<nav>Gift Codes Discord</nav><script>var x='concierge WOS2027'</script>"
            "<h2>Chief Concierge: Sneak Peek</h2><p>SNEAK PEEK GIFT CODE</p>"
            "<p>WOS2027</p><p>Valid Until: 2026-12-31 23:59:00 (UTC)</p>")
    info = parse_concierge(html, "https://whiteoutsurvival.dev/sneak-peek")
    assert info and info["codes"] == ["WOS2027"] and "2026-12-31" in info["expires"]

def test_concierge_full_sneak_peek():
    from logic import parse_concierge, format_concierge_message, split_message
    html = ("<h2>Chief Concierge: Sneak Peek</h2><p>WOS2027 Valid Until: 2026-12-31 23:59:00 (UTC)</p>"
            "<p>Dear Chief, Glorious Endeavor event is coming soon!</p>"
            "<p>Event Time: 2026/12/31 00:00:00 ~ 2027/01/04 23:59:59 (UTC)</p>"
            "<p>The event includes: [New Year's Prelude], [Silverfrost Shop]</p>"
            "<p>collect Harmony Points and claim rewards</p><p>Silver Shell</p>"
            "<p>Requirement: Furnace Level ≥ 9</p><h3>What sneak peeks cover</h3><p>FAQ noise</p>")
    info = parse_concierge(html, "https://whiteoutsurvival.dev/sneak-peek")
    msg = format_concierge_message(info, lang="en")
    for k in ["Glorious Endeavor", "New Year's Prelude", "Silverfrost Shop",
              "Harmony Points", "Silver Shell", "Furnace Level", "2027/01/04"]:
        assert k in msg, k
    assert "FAQ noise" not in msg
    assert all(len(p) <= 1900 for p in split_message(msg * 3))
