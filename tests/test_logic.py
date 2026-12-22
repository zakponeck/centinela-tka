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
