"""Build the national shelves from public publisher feeds, once on the server."""
from public_charts import COMIKET, LIVE, comiket, live_chart, channel_chart
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from html import unescape
import json
import re
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

# id, label, publisher, source. Each shelf contributes at most one featured story.
FEEDS = (
    ("general", "主要ニュース", "NHK", "https://news.web.nhk/n-data/conf/na/rss/cat0.xml"),
    ("science", "科学・文化", "NHK", "https://news.web.nhk/n-data/conf/na/rss/cat3.xml"),
    ("economy", "経済", "NHK", "https://news.web.nhk/n-data/conf/na/rss/cat5.xml"),
    ("sport", "スポーツ", "NHK", "https://news.web.nhk/n-data/conf/na/rss/cat7.xml"),
    ("xr", "VR・メタバース", "Mogura VR", "https://www.moguravr.com/feed/"),
    ("ai", "AI・技術", "ITmedia AI＋", "https://rss.itmedia.co.jp/rss/2.0/aiplus.xml"),
    ("games", "ゲーム", "4Gamer", "https://www.4gamer.net/rss/index.xml"),
)
MUSIC = "https://itunes.apple.com/jp/rss/topsongs/limit=10/json"
QUESTIONS = {"YouTubeライブ":"今ライブを見るなら、どの配信を一緒に見る？","コミケ":"会場で見つけたいジャンルは？","主要ニュース":"今日初めて知ったことは？","経済":"地元でも似た変化を感じる？",
             "VR・メタバース":"友達と一緒に試してみたい？","音楽ランキング":"今日の一曲に選ぶなら？",
             "YouTubeランキング":"最近友達にすすめた動画は？","ゲーム":"一緒に遊ぶならどんな役がいい？",
             "科学・文化":"実物を見られるなら何を見たい？","スポーツ":"現地で観戦してみたい？",
             "AI・技術":"自分の生活ならどんな場面で使う？"}

# An alternate conversation starter for the same shelf on the next JST day.
ALTERNATE = {
    "主要ニュース":"この話を地元の人に聞くなら、何を聞きたい？",
    "音楽ランキング":"この中から温泉帰りに一曲かけるなら？",
    "YouTubeライブ":"初めての人にこの配信の見どころを伝えるなら？",
    "YouTubeランキング":"最近見つけた、もっと知られてほしいチャンネルは？",
    "コミケ":"初参加の友達を案内するなら、最初にどこへ行く？",
    "ゲーム":"友達と協力して遊んだゲームで一番覚えているのは？",
    "VR・メタバース":"初めてVRに来た人に、どんな景色を見せたい？",
    "経済":"最近、地元のお店で気づいた変化は？",
    "科学・文化":"地元の博物館で企画展にしてほしいものは？",
    "スポーツ":"地元に帰ったら、誰の試合を見に行きたい？",
    "AI・技術":"一つだけ日々の作業を任せられるなら？",
}

def clean(value, limit):
    text = " ".join(unescape(re.sub(r"<[^>]*>", " ", value or "")).split())
    return text if len(text)<=limit else text[:limit-1]+"…"

def safe_url(url):
    try:
        parts = urlsplit(url)
        return parts.scheme in ("https","http") and bool(parts.hostname)
    except ValueError:
        return False

def row(key, topic, source, url, title, published, brief, detail):
    return dict(id=sha256((key+"|"+url).encode()).hexdigest()[:20], sourceId=key, region="全国共通",
                pref="全国共通", place="全国", topics=[topic], source=source, url=url,
                title=clean(title,80), published=published.isoformat(timespec="minutes"), day="",
                brief=clean(brief,110), detail=detail[:240], question=QUESTIONS[topic])

def headlines(spec, body, now, parse_date):
    key,topic,source,_=spec
    root=ET.fromstring(body)
    if root.tag.split("}")[-1] not in ("rss","RDF","feed"):
        raise ValueError("unexpected feed")
    result={}
    for entry in root.iter():
        if entry.tag.split("}")[-1] not in ("item","entry"): continue
        values={e.tag.split("}")[-1]:e for e in entry}
        def value(name):
            el=values.get(name)
            return "" if el is None else "".join(el.itertext()).strip()
        link=value("link") or next((e.get("href","") for e in entry if e.tag.split("}")[-1]=="link" and e.get("rel","alternate")=="alternate"),"")
        dt=parse_date(value("pubDate") or value("published") or value("date") or value("updated"))
        title=clean(value("title"),80)
        if not title or not safe_url(link) or not dt or not now-timedelta(days=7)<=dt<=now: continue
        section=clean(value("category"),24)
        labels=list(dict.fromkeys(clean("".join(e.itertext()),18) for e in entry if e.tag.split("}")[-1]=="category"))
        labels=[name for name in labels if name][:4]
        detail=source+"掲載　"+dt.strftime("%m/%d %H:%M JST")
        if labels: detail+="　｜　"+"・".join(labels)
        summary=clean(value("description") or value("summary"),64)
        if summary==title or summary.startswith("http"): summary=""
        result[link]=row(key,topic,source,link,title,dt,summary or ((section+"　｜　" if section else "")+source+"の新着"),detail)
    return sorted(result.values(),key=lambda r:r["published"],reverse=True)[:3]

def music(body, now, parse_date):
    feed=json.loads(body)["feed"]
    stamp=parse_date(feed["updated"]["label"])
    if not stamp or not now-timedelta(days=3)<=stamp<=now: raise ValueError("old chart")
    entries=feed["entry"]
    songs=[(clean(e["im:name"]["label"],36),clean(e["im:artist"]["label"],36)) for e in entries[:5]]
    if not songs: raise ValueError("empty chart")
    url=entries[0]["id"]["label"]
    if not safe_url(url): raise ValueError("missing chart link")
    ranks=" ／ ".join(f"{i}位 {name}（{artist}）" for i,(name,artist) in enumerate(songs,1))
    card=row("music","音楽ランキング","iTunes Store 日本",url,"日本のトップソング　1位 "+songs[0][0],stamp,
                "日本のiTunes Store楽曲順位　"+stamp.strftime("%m/%d %H:%M JST")+"版",ranks)
    card["rankNames"]=[name+"（"+artist+"）" for name,artist in songs]
    return [card]

def editor(data, previous, now, loader, parse_date):
    """Only national cards enter this pass. Local theme slots retain local stories."""
    def load(spec):
        key=spec[0]
        try:
            if key=="live":
                body=loader(LIVE)
                result=[]
                for read in (live_chart,channel_chart):
                    try: result.extend(read(body,now,parse_date,row))
                    except ValueError as error: print("YouTube section:",str(error))
                if not result: raise ValueError("no dated rankings")
            elif key=="comiket": result=comiket(loader(COMIKET),now,parse_date,row)
            elif key=="music": result=music(loader(MUSIC),now,parse_date)
            else: result=headlines(spec,loader(spec[3]),now,parse_date)
            return key,result,True
        except (OSError,ValueError,KeyError,TypeError,IndexError,ET.ParseError):
            return key,None,False
    specs=[*FEEDS,("music",),("live",),("comiket",)]
    with ThreadPoolExecutor(max_workers=4) as pool: outcomes=list(pool.map(load,specs))
    daily=[];failed=[]
    for key,result,ok in outcomes:
        if not ok:failed.append(key)
        else:daily.extend(result)
    if not any(card["sourceId"]=="youtube" for card in daily):failed.append("youtube")
    if not any(card["sourceId"]=="live" for card in daily) and "live" not in failed:failed.append("live")
    # A missing source may keep its previous dated card briefly, without changing its timestamp.
    ttl=timedelta(hours=2)
    for old in previous.get("items",[]):
        if old.get("sourceId") not in failed: continue
        stamp=parse_date(old.get("published",""))
        max_age=timedelta(minutes=45) if old.get("sourceId")=="live" else ttl
        if stamp and now-max_age<=stamp<=now: daily.append(old)
    keys=set();unique=[]
    for card in daily:
        identity=(card["url"],card["topics"][0])
        if identity in keys: continue
        keys.add(identity)
        topic=card["topics"][0]
        card["question"]=(ALTERNATE if now.date().toordinal()%2 else QUESTIONS)[topic]
        unique.append(card)
    featured={}
    for card in unique:
        # Keep serious reports in the news index; the opening conversation can be lighter.
        if card["sourceId"]=="general" and any(word in card["title"] for word in ("殺害","刺殺","死亡","自殺","性的暴行")):
            continue
        featured.setdefault(card["topics"][0],card["id"])
    data["items"]+=unique
    data["picks"]+=list(featured.values())
    data["items"].sort(key=lambda r:r["published"],reverse=True)
    data["dailySources"]={key:ok for key,_,ok in outcomes}
    data["partial"]|=bool(failed)
    print("Daily shelves:",{k:sum(c["topics"][0]==k for c in unique) for k in featured},"unavailable:",failed)
