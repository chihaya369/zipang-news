"""Produce a small, on-demand daily cabinet for ZIPANG, on Japan time."""
import calendar
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from math import acos, cos, degrees, pi, radians, sin
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

SITE = "https://chihaya369.github.io/zipang-news/cabinet.json"
BIRDS = [("ツバメ","Hirundo rustica"),("カワセミ","Alcedo atthis"),("メジロ","Zosterops japonicus"),
         ("スズメ","Passer montanus"),("アオサギ","Ardea cinerea"),("キジバト","Streptopelia orientalis")]
TOWNS = [("札幌",43.06),("青森",40.82),("仙台",38.27),("名古屋",35.18),("京都",35.01),("鹿児島",31.60),("那覇",26.21)]

def fetch(url):
    req=Request(url,headers={"User-Agent":"ZIPANG cultural reading room (github.com/chihaya369/zipang-news)","Accept":"application/json"})
    with urlopen(req,timeout=12) as response:
        raw=response.read(520001)
    if len(raw)>520000:raise ValueError("source too large")
    return json.loads(raw)

def card(key,section,title,body,prompt,credit,url):
    return dict(id=key,section=section,title=title[:115],body=body[:480],prompt=prompt,credit=credit,url=url)

def art(day):
    # Search terms are sent through the public collection API. Never infer a work's origin from its title.
    args={"query":{"bool":{"filter":[{"term":{"place_of_origin.keyword":"Japan"}},{"term":{"is_public_domain":True}}]}},
          "sort":[{"id":"asc"}],"limit":80,"fields":["id","title","date_display","artist_title","medium_display","place_of_origin","artwork_type_title"]}
    def collect(kind):
        spec=dict(args)
        spec["query"]={"bool":{"filter":args["query"]["bool"]["filter"],"must":[{"match":{"artwork_type_title":kind}}]}}
        result=fetch("https://api.artic.edu/api/v1/artworks/search?"+urlencode({"params":json.dumps(spec)}))
        return [r for r in result["data"] if r.get("place_of_origin")=="Japan" and r.get("title") and r.get("id")]
    shelves=[("Print","版画","刷りの色を一色だけ残せるなら、どの色を選ぶ？"),
             ("Painting","絵画","この絵の中に入れるなら、どの季節に訪れたい？"),
             ("Textile","染織","この模様を今の暮らしで使うなら、何に仕立てたい？")]
    out=[]
    for kind,jp,ask in shelves:
        rows=collect(kind)
        if not rows:continue
        r=rows[day.toordinal()%len(rows)]
        japanese={"Katsushika Hokusai":"葛飾北斎","Unknown Artist":"作者不詳","c. 1806":"1806年頃",
                  "late 17th century":"17世紀後半","Color woodblock print; chuban":"多色木版・中判",
                  "Two-panel folding screen; ink on paper":"二曲屏風・紙本墨画","brocaded":"紋織",
                  "late Edo period (1789–1868)/ Meiji period (1868–1912), 19th century":"江戸後期〜明治期・19世紀"}
        facts=[label+"　"+japanese.get(str(r[k]),str(r[k])) for label,k in (("作者","artist_title"),("年代","date_display"),("素材・技法","medium_display")) if r.get(k)]
        title={"Pigeons and Rhododendrons":"鳩とシャクナゲ（仮訳）","Ôhi (Stole)":"ストール（原題 Ôhi）"}.get(r["title"],r["title"])
        for roman,name in (("Okazaki,","岡崎"),("Kakegawa,","掛川"),("Fukoroi,","袋井"),("Mitsuke,","見附")):
            if title.startswith(roman) and "Stations of the Tokaido" in title:title="東海道五十三次・"+name
        out.append(card("art-"+str(r["id"]),"海を渡った日本美術",jp+"　"+title,
                        "\n".join(facts) or "シカゴ美術館の日本コレクション。",ask,
                        "シカゴ美術館・所蔵記録　"+str(day),"https://www.artic.edu/artworks/"+str(r["id"])))
    if not out:raise ValueError("no Japanese collection records")
    return out

def bird(day):
    out=[]
    for i in range(2):
        name,sci=BIRDS[(day.toordinal()+i*3)%len(BIRDS)]
        year=f"{day.year-5},{day.year-1}"
        match=fetch("https://api.gbif.org/v1/species/match?"+urlencode({"name":sci,"strict":"true"}))
        key=match.get("acceptedUsageKey") or match.get("usageKey")
        if not key or match.get("matchType")!="EXACT":continue
        params=dict(country="JP",taxonKey=key,year=year,occurrenceStatus="PRESENT")
        data=fetch("https://api.gbif.org/v1/occurrence/search?"+urlencode(dict(params,limit=0,facet="month",facetLimit=12)))
        counts=[(int(v["name"]),int(v["count"])) for f in data["facets"] if f["field"].upper()=="MONTH" for v in f["counts"] if v["name"].isdigit()]
        if not counts or not sum(n for m,n in counts):continue
        month,n=max(counts,key=lambda x:(x[1],-x[0]))
        out.append(card("bird-"+sci.replace(" ","-"),"生きものの観察暦",name+"の記録は何月に多い？",
                        f"日本の公開記録を月別に集計。{day.year-5}〜{day.year-1}年で月が判明している資料では、最多は{month}月（{n:,}件）。観察者や投稿時期の偏りを含みます。個体数の推定ではありません。\n学名　{sci}",
                        "地元でこの鳥を見かけるのは、どんな場所、どんな季節？","GBIF・国内の出現記録　"+str(day),"https://www.gbif.org/occurrence/search?"+urlencode(dict(country="JP",taxon_key=key,year=year,occurrence_status="present"))))
    if not out:raise ValueError("empty month facets")
    return out

def sunlight(day,lat):
    g=2*pi*(day.timetuple().tm_yday-1)/(366 if calendar.isleap(day.year) else 365)
    dec=.006918-.399912*cos(g)+.070257*sin(g)-.006758*cos(2*g)+.000907*sin(2*g)-.002697*cos(3*g)+.00148*sin(3*g)
    a=radians(lat)
    return round(8*degrees(acos((cos(radians(90.833))-sin(a)*sin(dec))/(cos(a)*cos(dec)))))

def sky(day):
    pairs=[(TOWNS[0],TOWNS[-1]),(TOWNS[1+day.toordinal()%4],TOWNS[5])]
    result=[]
    for (a,lat),(b,lat2) in pairs:
        x,y=sunlight(day,lat),sunlight(day,lat2)
        result.append(card(f"light-{a}-{b}","二つの町の同じ空",a+"と"+b+"、昼の長さ比べ",
            f"{day.month}月{day.day}日、日の出から日の入りまでの概算は、{a}が{x//60}時間{x%60}分、{b}が{y//60}時間{y%60}分。差は約{abs(x-y)}分です。水平な地平線を仮定し、山や建物による日陰は含みません。","夕方は何時ごろ暗くなる？　ふるさとの冬と夏を比べてみよう。","NOAA太陽位置近似式・ZIPANG計算　"+str(day),"https://gml.noaa.gov/grad/solcalc/"))
    return result

def main():
    now=datetime.now(timezone(timedelta(hours=9)));day=now.date(); old={}
    try:old=fetch(SITE)
    except Exception as exc:print("Previous cabinet unavailable:",type(exc).__name__)
    path=Path("public/cabinet.json");path.parent.mkdir(exist_ok=True)
    if old.get("recipe")==3 and old.get("schema")==1 and old.get("day")==str(day) and (not old.get("missing") or old.get("retry")==now.hour//3):
        data=old
    else:
        cards=[];missing=[]
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs=[(section,pool.submit(fn,day)) for section,fn in (("海を渡った日本美術",art),("生きものの観察暦",bird),("二つの町の同じ空",sky))]
            for section,job in jobs:
                try:cards+=job.result()
                except Exception as exc:
                    print(section,type(exc).__name__,str(exc)[:160]);missing.append(section)
                    cards += [r for r in old.get("cards",[]) if r.get("section")==section]
        data=dict(schema=1,recipe=3,day=str(day),retry=now.hour//3,missing=missing,cards=cards)
    raw=json.dumps(data,ensure_ascii=False,separators=(",",":")).encode()
    if len(raw)>16384 or not data["cards"]:raise ValueError("invalid cabinet")
    path.write_bytes(raw)
    print("CABINET",data["day"],len(raw),"bytes",[(r["section"],r["title"]) for r in data["cards"]],"missing",data["missing"])

if __name__=="__main__":main()
