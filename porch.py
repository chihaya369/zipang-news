"""Build one small, public hourly forecast per ZIPANG weather district."""
from concurrent.futures import ThreadPoolExecutor
import io
import json
import math
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from xml.etree.ElementTree import iterparse

SITE = "https://chihaya369.github.io/zipang-news"
SOURCE = "https://opendata.dwd.de/weather/local_forecasts/mos/MOSMIX_L/all_stations/kml/MOSMIX_L_LATEST.kmz"
JST = timezone(timedelta(hours=9))
OUT = Path("public/porch")
SOURCE_NAME = "Deutscher Wetterdienst (DWD), MOSMIX-L"

def download(url, limit):
    req = Request(url, headers={"User-Agent":"ZIPANG forecast publisher (github.com/chihaya369/zipang-news)"})
    with urlopen(req, timeout=35) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("download too large")
    return data

def stamp(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))

def series(xml, now):
    times, stations, issue = [], [], None
    for _, e in iterparse(xml, events=("end",)):
        tag = e.tag.rsplit("}", 1)[-1]
        if tag == "IssueTime":
            issue = stamp(e.text)
        elif tag == "TimeStep":
            times.append(stamp(e.text))
        elif tag == "Placemark":
            code = e.findtext("{*}name", "").strip()
            if code.isdigit() and 47400 <= int(code) <= 47999:
                coords = e.findtext(".//{*}coordinates").strip().split(",")
                fields = {next(iter(f.attrib.values())): f.findtext("{*}value", "").split() for f in e.findall(".//{*}Forecast")}
                rows = {}
                for i, time in enumerate(times):
                    if not now-timedelta(hours=25) <= time <= now+timedelta(hours=54):
                        continue
                    def val(key):
                        a = fields.get(key, [])
                        return None if i >= len(a) or a[i] == "-" else float(a[i])
                    temp, ww, cloud, wind = (val(k) for k in ("TTT","ww","N","FF"))
                    if temp is None or not 193 < temp < 340: continue
                    sky = weather(ww,cloud)
                    rows[time.astimezone(JST).strftime("%Y-%m-%dT%H")] = [round(temp-273.15), sky, -1 if wind is None else round(wind)]
                if rows:
                    stations.append((float(coords[1]),float(coords[0]),e.findtext("{*}description",code).strip(),rows))
            e.clear()
    if not stations or not issue or not -1 <= (now-issue).total_seconds()/3600 <= 22:
        raise ValueError("missing or stale MOSMIX run")
    return issue,stations

def weather(ww,cloud):
    if ww is not None:
        n = round(ww)
        if n >= 95: return 7
        if n in (56,57,66,67): return 6
        if n in (68,69,83,84): return 5
        if 70 <= n <= 79 or n in (85,86): return 4
        if 50 <= n <= 65 or 80 <= n <= 82 or n in (87,88,89,90): return 3
        if 40 <= n <= 49: return 8
    return 0 if cloud is None else 1 if cloud < 75 else 2

def district_records(zones,issue,stations,prior,now):
    out={}
    for key,zone in zones.items():
        name,lat,lon=zone
        def distance(s):
            return 111.2*math.hypot(s[0]-lat,(s[1]-lon)*math.cos(math.radians(lat)))
        s=min(stations,key=distance)
        if distance(s)>65: continue
        rows=prior.get(key,{}).get("hours",{}).copy() if prior.get(key,{}).get("station")==s[2] else {}
        rows.update(s[3])
        day=now.astimezone(JST).strftime("%Y-%m-%d")
        out[key]={"v":1,"zone":key,"area":name,"station":s[2],"km":round(distance(s)),
                  "issue":issue.astimezone(JST).strftime("%Y-%m-%dT%H"),"credit":SOURCE_NAME,
                  "hours":{k:v for k,v in sorted(rows.items()) if k[:10]>=day}}
    return out

def fill_daily(zones, records, previous, now):
    """Use dated JMA district forecasts when there is no nearby hourly point."""
    missing = [key for key in zones if not records.get(key, {}).get("hours")]
    if not missing:
        return
    try:
        catalog = json.loads(download("https://www.jma.go.jp/bosai/common/const/area.json", 4_000_000))
        offices = sorted({catalog["class10s"][key]["parent"] for key in missing})
    except Exception as exc:
        print("JMA region directory unavailable:", type(exc).__name__)
        offices = []
    today = now.astimezone(JST).date()
    def fetch_office(office):
        try:
            reports = json.loads(download("https://www.jma.go.jp/bosai/forecast/data/forecast/"+office+".json", 450000))
            issued = stamp(reports[0]["reportDatetime"])
            if not -1 <= (now-issued).total_seconds()/3600 <= 30:
                return []
            weather = reports[0]["timeSeries"][0]
            rows=[]
            for area in weather["areas"]:
                key=area["area"]["code"]
                if key not in missing: continue
                daily={stamp(t).astimezone(JST).strftime("%Y-%m-%d"):str(v).replace("　"," ")[:150]
                       for t,v in zip(weather["timeDefines"],area.get("weathers",[]))
                       if v and stamp(t).astimezone(JST).date()>=today}
                if daily:
                    rows.append((key,{"v":1,"zone":key,"area":zones[key][0],"station":"","hours":{},"daily":daily,
                                      "issue":issued.astimezone(JST).strftime("%Y-%m-%dT%H"),"credit":"気象庁・府県天気予報"}))
            return rows
        except Exception as exc:
            print("JMA district unavailable:",office,type(exc).__name__)
            return []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for rows in pool.map(fetch_office,offices):
            records.update(rows)
    for key in missing:
        if key not in records and previous.get(key,{}).get("daily"):
            records[key]=previous[key]

def encoded(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(",",":")).encode()

def main():
    now=datetime.now(timezone.utc)
    zones=json.loads(Path("porch-zones.json").read_bytes())
    try:
        old=json.loads(download(SITE+"/porch/cache.json",3000000))
    except Exception:
        old={}
    records=old.get("records",{})
    checked=old.get("checked","")
    # DWD issues at 03, 09, 15 and 21 UTC. Allow time for publication.
    edition=(now-timedelta(minutes=90,hours=3)).timestamp()//21600
    if not records or old.get("edition")!=edition or old.get("recipe")!=3:
        try:
            raw=download(SOURCE,150_000_000)
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                key=next(k for k in archive.namelist() if k.endswith(".kml"))
                with archive.open(key) as xml: issue,stations=series(xml,now)
            fresh=district_records(zones,issue,stations,records,now)
            if len(fresh)<len(zones)//2: raise ValueError("insufficient coverage")
            fill_daily(zones,fresh,records,now)
            try:
                from porch_grid import fill
                fill(zones,fresh,now,JST)
            except Exception as exc:
                print("GFS supplement unavailable:",type(exc).__name__,str(exc)[:180])
            records=fresh
            checked=now.isoformat()
        except Exception as exc:
            print("Weather source:",type(exc).__name__,str(exc)[:180],file=sys.stderr)
            edition=old.get("edition")
    OUT.mkdir(exist_ok=True,parents=True)
    sizes=[]
    for key in zones:
        data=encoded(records.get(key,{"v":1,"zone":key,"hours":{}}))
        if len(data)>8192: raise ValueError("district exceeds budget")
        (OUT/(key+".json")).write_bytes(data)
        sizes.append(len(data))
    (OUT/"cache.json").write_bytes(encoded(dict(recipe=3,edition=edition,checked=checked,records=records)))
    print("PORCH areas",len(zones),"hourly",sum(bool(r.get("hours")) for r in records.values()),"regional",sum(bool(r.get("daily")) for r in records.values()),"bytes",min(sizes),max(sizes),"checked",checked)
    for key in ("240010","013020"):
        sample=records.get(key,{})
        print("CHECK",key,sample.get("station") or sample.get("area"),sample.get("issue"),len(sample.get("hours",{})),len(sample.get("daily",{})))
if __name__=="__main__":
    main()
