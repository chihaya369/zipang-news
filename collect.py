"""Build a compact, attributed event index from municipal RSS/Atom feeds."""
import argparse
from urllib.error import HTTPError
from bulletins import bulletin_edition
from daily import editor as daily_editor
from world_feed import encoded, world_payload
from themes import national_charts, select_themes, write_rss
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
from html import unescape
from html.parser import HTMLParser
from http.client import HTTPException
import json
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen
import xml.etree.ElementTree as ET

JST = timezone(timedelta(hours=9))
BASE = Path(__file__).resolve().parent
# The public feed uses factual topic/venue labels written for ZIPANG.
RULES = [
    ("温泉・足湯", [("露天風呂","露天風呂"),("足湯","足湯"),("温泉","温泉"),("銭湯","銭湯"),("サウナ","サウナ")]),
    ("歴史・文化", [("伝統工芸","伝統工芸"),("文化財","文化財"),("古墳","古墳"),("写真展","写真展"),("縄文","縄文"),("発掘","発掘調査"),("土器","土器"),("遺跡","遺跡"),("史跡","史跡"),("山城","山城"),("古写経","古写経"),("陶芸","陶芸"),("陶器","陶器"),("企画展","企画展示"),("特別展","特別展示"),("作品展","作品展示"),("博物館","博物館"),("美術展","美術展示"),("美術館","美術館")]),
    ("自然・旬の味", [("地酒","地酒"),("海産物","旬の魚"),("冬鳥","野鳥観察"),("いちご","いちご"),("苺","いちご"),("雪景色","雪景色"),("棚田","棚田"),("農産物直売","直売所"),("郷土料理","郷土料理"),("イルミネーション","ライトアップ"),("紅葉","紅葉"),("もみじ","紅葉"),("桜","桜"),("野鳥","野鳥観察"),("バードウォッチ","野鳥観察"),("バードウォー","野鳥観察"),("里山","里山"),("朝市","朝市"),("収穫","収穫"),("味覚","旬の食"),("花植え","花植え"),("グルメ","地元の食")]),
    ("祭り・おでかけ", [("雪まつり","雪まつり"),("雪祭り","雪まつり"),("マルシェ","朝市"),("スタンプラリー","スタンプラリー"),("山開き","山開き"),("映画祭","映画祭"),("マラソン","マラソン"),("花火","花火"),("祭り","祭り"),("まつり","まつり"),("音楽祭","音楽祭"),("ライトアップ","ライトアップ"),("フェスタ","地域フェスタ"),("体験イベント","体験イベント"),("ガイドツアー","ガイドツアー"),("散策","まち歩き"),("クルーズ","クルーズ"),("鉄道","鉄道"),("トレイン","鉄道"),("講座","講座")]),
]
VENUES = ("斎宮歴史博物館","東山動植物園","荒川豊蔵資料館","名古屋城本丸御殿","庄内緑地","蓬左文庫","なばなの里","文化のみち二葉館","文化のみち橦木館","名古屋市科学館","名古屋港","三重県総合博物館")
SKIP = re.compile("受付終了|募集.{0,3}終了|中止|延期|審議会|委員会|職員募集|選定結果|公募型|被害|被災|感染症|調達|入札")
def fetch(url):
    req = Request(url,headers={"User-Agent":"ZIPANG local news index/1.0","Accept":"application/rss+xml, application/atom+xml, application/xml, */*"})
    with urlopen(req,timeout=18) as resp:
        data = resp.read(2_000_001)
        if len(data)>2_000_000: raise ValueError("feed exceeds 2 MB")
        return data

def parse_date(raw):
    try:
        dt = datetime.fromisoformat(raw.replace("Z","+00:00"))
    except ValueError:
        try: dt=parsedate_to_datetime(raw)
        except (TypeError, ValueError, OverflowError): return None
    if dt is None: return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=JST)).astimezone(JST)

def tag(e): return e.tag.rsplit("}",1)[-1]

def plain(value):
    return " ".join(re.sub(r"<[^>]*>", " ", unescape(value)).split())

def event_name(title):
    match = re.search(r"「([^「」]{2,20})」", title)
    if match and re.search("開催|開幕|開展|上映|出展|展示|フェス|まつり|祭典", title):
        return match[1]
    return ""

def background(entry, title):
    # Keep the official notice's headline and explicitly labelled venue. Do not
    # infer a location or treat the publication date as the event date.
    headline = plain(title)
    description = next((plain(" ".join(e.itertext())) for e in entry
                        if tag(e) in ("description", "summary", "content") and e.text), "")
    venue = re.search(r"(?:会場|開催場所)\s*[：:]\s*([^。；;｜|【】]{2,36}?)(?=\s(?:日時|期間|料金|主催|対象|定員|申込)|[。；;｜|【】]|$)", description)
    parts = [headline[:67] + "…" if len(headline) > 68 else headline]
    if venue and venue[1].strip() not in headline:
        parts.append("会場 " + venue[1].strip())
    return " ／ ".join(parts)

class SameHostRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).hostname != urlsplit(req.full_url).hostname:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)

class EventFacts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.block = None
        self.facts = []
        self.cell = None
        self.parts = []
        self.label = ""
        self.labels = {}

    def handle_starttag(self, tag, attrs):
        if tag == "script" and dict(attrs).get("type", "").lower() == "application/ld+json":
            self.block = []
        if tag in ("dt","th","dd","td"):
            self.cell = tag
            self.parts = []
        elif tag == "tr":
            self.label = ""

    def handle_data(self, data):
        if self.block is not None:
            self.block.append(data)
        elif self.cell:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == self.cell:
            value = plain("".join(self.parts)).strip("：: ")
            if tag in ("th","dt"):
                self.label = {"開催場所":"会場","会場":"会場","参加費":"参加費","入場料":"入場料",
                              "開催日時":"日時","開催日":"開催日"}.get(value,"")
            elif self.label:
                if 0 < len(value) <= 44:
                    self.labels.setdefault(self.label,set()).add(value)
                self.label = ""
            self.cell = None
        if tag != "script" or self.block is None:
            return
        payload = "".join(self.block)
        self.block = None
        try:
            nodes = [json.loads(payload)]
        except ValueError:
            return
        while nodes:
            node = nodes.pop()
            if isinstance(node, list):
                nodes.extend(node)
            elif isinstance(node, dict):
                nodes.append(node.get("@graph"))
                if node.get("@type") == "Event":
                    self.facts.append(node)

def article_detail(url):
    if urlsplit(url).scheme not in ("http", "https"):
        return ""
    request = Request(url, headers={"User-Agent":"ZIPANG local news index/1.0"})
    with build_opener(SameHostRedirect()).open(request, timeout=5) as resp:
        if resp.headers.get_content_type() != "text/html":
            return ""
        body = resp.read(256_000)
        charset = resp.headers.get_content_charset()
        if not charset:
            encoding = re.search(br'charset=["\x27 ]*([\w-]+)', body[:4096], re.I)
            charset = encoding[1].decode("ascii") if encoding else "utf-8"
        parser = EventFacts()
        parser.feed(body.decode(charset, errors="replace"))
    # A multiple-event listing cannot be matched to a single notice reliably.
    if len(parser.facts) > 1:
        return ""
    event = parser.facts[0] if parser.facts else {}
    if "EventCancelled" in str(event.get("eventStatus", "")):
        return "公式ページに中止の記載あり"
    facts = []
    start = event.get("startDate", "")
    if isinstance(start,str) and re.fullmatch(r"\d{4}-\d\d-\d\d(?:T[\d:+.Z-]+)?",start):
        when = parse_date(start)
        if when:
            facts.append("開催 " + when.strftime("%m/%d" if "T" not in start else "%m/%d %H:%M"))
    place = event.get("location")
    if isinstance(place, dict) and isinstance(place.get("name"), str):
        facts.append("会場 " + plain(place["name"])[:28])
    for label, values in parser.labels.items():
        if len(values)==1 and not any(f.startswith(label+" ") for f in facts):
            facts.append(label+" "+next(iter(values)))
    return " ／ ".join(facts[:3])

def prepare_briefs(data, previous, now, loader=article_detail):
    cards = [c for edition in data["themeSlots"].values() for c in edition.values()]
    cards.extend(c for chart in data["nationalCharts"].values() for c in chart)
    rows = {r["url"]: r for r in data["items"]}
    old = {r["url"]: r for r in previous.get("items", [])}
    pending = []
    for url in dict.fromkeys(c["url"] for c in cards):
        if url not in rows:
            continue
        row = rows[url]
        cached = old.get(url, {})
        stamp = parse_date(cached.get("detailChecked",""))
        if stamp and now-timedelta(hours=6) < stamp <= now and cached.get("published") == row["published"]:
            row.update(detail=cached.get("detail",""), detailChecked=cached["detailChecked"])
        else:
            pending.append(row)
    def load(row):
        try:
            return loader(row["url"])
        except (OSError, ValueError, LookupError, HTTPException):
            return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        for row, detail in zip(pending, pool.map(load, pending)):
            if detail is not None:
                row.update(detail=detail, detailChecked=now.isoformat(timespec="minutes"))
    for card in cards:
        row = rows.get(card["url"])
        if row:
            card["brief"] = row.get("brief", card.get("brief",row["title"]))
            if row.get("detail"):
                card["brief"] += " ／ " + row["detail"]

def event_day(fields,title,published):
    for key in ("startDate","start","dtstart"):
        value=parse_date(fields.get(key,""))
        if value: return value.date().isoformat()
    # Only a date explicitly described as the event day, never the posting date.
    text=unicodedata.normalize("NFKC",title)
    hit=re.search(r"(?:(20\d{2})年)?(\d{1,2})月(\d{1,2})日(?:[（(][月火水木金土日祝・]+[）)])?(?:に開催|開催)",text)
    if not hit: return ""
    year=int(hit[1]) if hit[1] else published.year
    try:
        day=datetime(year,int(hit[2]),int(hit[3]),tzinfo=JST).date()
        if not hit[1] and published.month>=10 and day.month<=3:
            day=day.replace(year=year+1)
        return day.isoformat()
    except ValueError: return ""

def parse(data, src, now):
    root=ET.fromstring(data)
    if tag(root) not in ("RDF","rss","feed"): raise ValueError("response is not an RSS/Atom feed")
    found={}
    for entry in root.iter():
        if tag(entry) not in ("item","entry"): continue
        fields={tag(el):(el.text or "").strip() for el in entry}
        title=fields.get("title","")
        if SKIP.search(title): continue
        words=[]; topics=[]
        for topic,rules in RULES:
            matches=list(dict.fromkeys(label for needle,label in rules if needle in title))
            if matches: topics.append(topic);words.extend(matches)
        name = event_name(plain(title))
        if name:
            words.insert(0, name)
            if not topics: topics.append("祭り・おでかけ")
        if not topics: continue
        dt=parse_date(fields.get("pubDate") or fields.get("date") or fields.get("published") or fields.get("updated") or "")
        if not dt or not now-timedelta(days=45)<=dt<=now: continue
        link=fields.get("link") or next((e.get("href","") for e in entry if tag(e)=="link" and e.get("rel","alternate")=="alternate"),"")
        if not link: continue
        link=urldefrag(urljoin(src["feed"],link))[0]
        loc=urlsplit(link)
        if loc.scheme not in ("https","http") or loc.hostname!=urlsplit(src["feed"]).hostname: continue
        venue=next((v for v in VENUES if v in title),src["area"])
        descriptors=[word for word in dict.fromkeys(words) if word not in venue]
        subject="・".join(descriptors[:2]) or "催し"
        if "花火" in words and "クルーズ" in words: subject="花火を楽しむクルーズ"
        if "図書館" in title and "ガイドツアー" in words: subject="図書館見学"
        key=sha256(link.encode()).hexdigest()[:20]
        item=dict(id=key,sourceId=src["id"],source=src["source"],region=src["region"],pref=src["pref"],place=src["area"],
                  topics=topics,keywords=list(dict.fromkeys(words))[:6],title=venue+"　"+subject,published=dt.isoformat(timespec="minutes"),url=link)
        item["day"]=event_day(fields,title,dt)
        item["brief"]=background(entry,title)
        if item["day"] and item["day"]<now.date().isoformat(): continue
        if key not in found or found[key]["published"]<item["published"]: found[key]=item
    return sorted(found.values(),key=lambda x:(x["published"],x["id"]),reverse=True)[:10]

WINGS = {
    "北海道": ("北海道",), "東北": ("東北",), "関東": ("関東",),
    "中部": ("北陸・甲信越", "東海"), "近畿": ("近畿",), "中国": ("中国",),
    "四国": ("四国",), "九州・沖縄": ("九州", "沖縄"),
}

def wing_editions(items, previous, now):
    """Seal each JST date once; later refreshes preserve its eight published names."""
    result = {}
    today = now.astimezone(JST).date()
    old = previous.get("areaNames", {})
    for day in (today, today + timedelta(days=1)):
        key = day.isoformat()
        saved = old.get(key, {}) if isinstance(old, dict) else {}
        if isinstance(saved, dict) and all(isinstance(saved.get(w), str) and saved[w] for w in WINGS):
            result[key] = {w: saved[w] for w in WINGS}
            continue
        names = {}
        for wing, regions in WINGS.items():
            candidates = []
            for row in items:
                if row["region"] not in regions:
                    continue
                published = parse_date(row["published"])
                if not published or published > now or not 0 <= (day-published.astimezone(JST).date()).days <= 7:
                    continue
                event = row.get("day", "")
                if event and event < key:
                    continue
                # Editorial estimate for conversation, independent of clicks and personal data.
                score = 7 - (day - published.astimezone(JST).date()).days
                score += 3 * bool(event and event <= (day+timedelta(days=7)).isoformat())
                score += 2 * any(t in ("祭り・おでかけ", "自然・旬の味", "温泉・足湯") for t in row["topics"])
                candidates.append((score, row["published"], row["id"], row))
            if candidates:
                chosen = max(candidates, key=lambda c: c[:3])[3]
                label = " ".join(chosen["title"].split())[:30].replace("<","").replace(">","")
                names[wing] = label+"の間"
            else:
                names[wing] = wing+"の地元語り"
        result[key] = names
    return result

def assemble(sources,previous,now,loader=fetch):
    stamp=now.isoformat(timespec="minutes");rows=[];statuses=[];good=0
    def one(s):
        try: return parse(loader(s["feed"]),s,now),None
        except Exception as e: return None,str(e)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for s,(items,error) in zip(sources,pool.map(one,sources)):
            checked=stamp
            if error:
                print(s["id"],error,file=sys.stderr)
                old=next((x for x in previous.get("sources",[]) if x["id"]==s["id"]),{})
                checked=old.get("checked","")
                t=parse_date(checked)
                items=[i for i in previous.get("items",[]) if i["sourceId"]==s["id"] and parse_date(i["published"]) and parse_date(i["published"])>=now-timedelta(days=45)] if t and t>=now-timedelta(days=2) else []
            else: good+=1
            statuses.append(dict(id=s["id"],name=s["source"],checked=checked,ok=error is None))
            rows.extend(items)
    rows.sort(key=lambda x:(x["published"],x["id"]),reverse=True)
    seen=set();items=[]
    for i in rows:
        if i["id"] not in seen: seen.add(i["id"]);items.append(i)
    picks=[];regions=set()
    for i in items:
        if i["region"] not in regions and parse_date(i["published"]) >= now-timedelta(days=7):
            picks.append(i["id"]);regions.add(i["region"])
    return dict(schema="zipang-news/1",updated=stamp,partial=good!=len(sources),sources=statuses,picks=picks,items=items,areaNames=wing_editions(items,previous,now),themeSlots=select_themes(items,previous,now,parse_date),nationalCharts=national_charts(items,previous,now,parse_date)),good

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--out",type=Path,default=BASE/"public/news.json");ap.add_argument("--previous",type=Path)
    args=ap.parse_args()
    state_path = args.out.with_name(args.out.stem + "-state.json")
    prev = args.previous or (state_path if state_path.exists() else args.out)
    old = json.loads(prev.read_text(encoding="utf-8")) if prev.exists() else {}
    if (old and "sources" not in old) or (not args.previous and not old.get("areaNames")):
        # Fresh checkout, or first deployment migrating from a full news.json.
        base = "https://chihaya369.github.io/zipang-news/"
        try:
            old = json.loads(fetch(base + "news-state.json"))
        except HTTPError as error:
            if error.code != 404:
                raise
            old = json.loads(fetch(base + "news.json"))
    if old and (old.get("schema") != "zipang-news/1" or "sources" not in old):
        raise SystemExit("Previous full collector state required; use --previous with news-state.json")
    if not old.get("areaNames"):
        old["areaNames"] = json.loads((BASE/"area-seed.json").read_text(encoding="utf-8"))
    now=datetime.now(JST)
    data,count=assemble(json.loads((BASE/"sources.json").read_text(encoding="utf-8")),old,now)
    prepare_briefs(data,old,now)
    daily_editor(data,old,now,fetch,parse_date)
    if not count and not any(data["dailySources"].values()):
        raise SystemExit("All news sources failed; keep the published revision.")
    args.out.parent.mkdir(parents=True,exist_ok=True)
    payload = world_payload(data)
    # Validate before changing outputs. On a failed collection keep the usable edition.
    write_rss(args.out.with_name("themes.xml"), data, now)
    bulletin=bulletin_edition(now,fetch,old.get("bulletins",{}))
    data["bulletins"]=bulletin
    bulletin_path=args.out.with_name("bulletins.json")
    for path, content in ((state_path, encoded(data)), (bulletin_path, encoded(bulletin)), (args.out, payload)):
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(content)
        tmp.replace(path)
    print(f"World JSON: {len(payload)} bytes, collector state: {state_path.name}")
    print(f"{count}/{len(data['sources'])} feeds, {len(data['items'])} cards, {len(data['themeSlots'][now.strftime('%Y-%m-%dT%H')])} selected regions")
if __name__=="__main__": main()

