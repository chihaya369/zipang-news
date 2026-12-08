"""Build the national shelves from public publisher feeds, once on the server."""
from public_charts import COMIKET, LIVE, comiket, live_chart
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
CHANNELS = ("UCZf__ehlCEBPop-_sldpBUQ", "UCgMPP6RRjktV7krOfyUewqw", "UCibEhpu5HP45-w7Bq1ZIulw")
MUSIC = "https://itunes.apple.com/jp/rss/topsongs/limit=10/json"
YT = "https://www.youtube.com/feeds/videos.xml?channel_id="
QUESTIONS = {"YouTubeライブ":"今ライブを見るなら、どの配信を一緒に見る？","コミケ":"会場で見つけたいジャンルは？","主要ニュース":"今日初めて知ったことは？","経済":"地元でも似た変化を感じる？",
             "VR・メタバース":"友達と一緒に試してみたい？","音楽ランキング":"今日の一曲に選ぶなら？",
             "YouTubeランキング":"最近友達にすすめた動画は？","ゲーム":"一緒に遊ぶならどんな役がいい？",
             "科学・文化":"実物を見られるなら何を見たい？","スポーツ":"現地で観戦してみたい？",
             "AI・技術":"自分の生活ならどんな場面で使う？"}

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
        detail=source+"掲載　"+dt.strftime("%m/%d %H:%M JST")+"　｜　原典で詳しく読む"
        result[link]=row(key,topic,source,link,title,dt,(section+"　｜　" if section else "")+source+"の新着",detail)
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
    return [row("music","音楽ランキング","iTunes Store 日本",url,"日本のトップソング　1位 "+songs[0][0],stamp,
                "日本のiTunes Store楽曲順位　"+stamp.strftime("%m/%d %H:%M JST")+"版",ranks)]

def channel_entry(channel, body, now, parse_date):
    root=ET.fromstring(body)
    if root.tag.split("}")[-1]!="feed" or root.findtext("{*}channelId")!=channel: raise ValueError("wrong channel")
    options=[]
    for e in root.findall("{*}entry"):
        dt=parse_date(e.findtext("{*}published",""))
        count=e.find(".//{*}statistics")
        video=e.findtext("{*}videoId","")
        if not dt or not now-timedelta(days=7)<=dt<=now or count is None or not re.fullmatch(r"[\w-]{11}",video): continue
        views=count.get("views","")
        if views.isdecimal():
            options.append((int(views),root.findtext("{*}title",""),clean(e.findtext("{*}title",""),45),video))
    return max(options) if options else None

def editor(data, previous, now, loader, parse_date):
    """Only national cards enter this pass. Local theme slots retain local stories."""
    def load(spec):
        key=spec[0]
        try:
            if key=="live": result=live_chart(loader(LIVE),now,parse_date,row)
            elif key=="comiket": result=comiket(loader(COMIKET),now,parse_date,row)
            elif key=="music": result=music(loader(MUSIC),now,parse_date)
            elif key in CHANNELS: result=channel_entry(key,loader(YT+key),now,parse_date)
            else: result=headlines(spec,loader(spec[3]),now,parse_date)
            return key,result,True
        except (OSError,ValueError,KeyError,TypeError,IndexError,ET.ParseError):
            return key,None,False
    specs=[*FEEDS,("music",),("live",),("comiket",),*((c,) for c in CHANNELS)]
    with ThreadPoolExecutor(max_workers=4) as pool: outcomes=list(pool.map(load,specs))
    daily=[];channels=[];failed=[];channel_responses=0
    for key,result,ok in outcomes:
        if not ok: failed.append(key)
        if key in CHANNELS:
            if ok: channel_responses+=1
            if result: channels.append(result)
        elif ok: daily.extend(result)
    if len(channels)>=2 and channel_responses==len(CHANNELS):
        ranks=sorted(channels,key=lambda r:(-r[0],r[1]))
        lead=ranks[0];when=now.strftime("%m/%d %H:%M JST")
        details=" ／ ".join(f"{i}位 {name} {views:,}回" for i,(views,name,_,_) in enumerate(ranks,1))
        daily.append(row("youtube","YouTubeランキング","YouTube公式チャンネルフィード",
                         "https://www.youtube.com/watch?v="+lead[3],"注目YouTuber　1位 "+lead[1],now,
                         "指定3chの各最新15本から直近7日公開の最多再生動画を比較　"+when+"取得",
                         details+" ／ 首位動画「"+lead[2]+"」"))
    else: failed.append("youtube")
    # A missing source may keep its previous dated card briefly, without changing its timestamp.
    ttl=timedelta(hours=2)
    for old in previous.get("items",[]):
        if old.get("sourceId") not in failed: continue
        stamp=parse_date(old.get("published",""))
        max_age=timedelta(minutes=45) if old.get("sourceId")=="live" else ttl
        if stamp and now-max_age<=stamp<=now: daily.append(old)
    keys=set();unique=[]
    for card in daily:
        if card["url"] in keys: continue
        keys.add(card["url"]);unique.append(card)
    featured={}
    for card in unique:
        featured.setdefault(card["topics"][0],card["id"])
    data["items"]+=unique
    data["picks"]+=list(featured.values())
    data["items"].sort(key=lambda r:r["published"],reverse=True)
    data["dailySources"]={key:ok for key,_,ok in outcomes}
    data["partial"]|=bool(failed)
    print("Daily shelves:",{k:sum(c["topics"][0]==k for c in unique) for k in featured},"unavailable:",failed)
