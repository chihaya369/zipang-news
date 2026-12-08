"""Publish the latest official *announcements*, never infer an active warning."""
from concurrent.futures import ThreadPoolExecutor
import json
import xml.etree.ElementTree as ET

URLS = ("https://www.jma.go.jp/bosai/quake/data/list.json",
        "https://www.data.jma.go.jp/developer/xml/feed/extra.xml",
        "https://www.data.jma.go.jp/developer/xml/feed/eqvol.xml")

def read_section(index, body):
    records=[]; seen=set()
    if index==0:
        data=json.loads(body)
        if not isinstance(data,list): raise ValueError("quake list")
        for event in data[:120]:
            title=event.get("ttl","");stamp=event.get("rdt","");key=event.get("eid","")
            if not key or not title or not stamp or key in seen or any(k in title for k in ("訓練","試験")):continue
            seen.add(key)
            action=event.get("ift","")
            parts=[title,action]
            if "取消" not in action:
                for label,field in (("震央","anm"),("発生","at"),("M","mag"),("最大震度","maxi")):
                    v=event.get(field)
                    if v not in ("",None,"不明"):parts.append(label+" "+str(v))
            records.append({"at":stamp,"text":"　".join(v for v in parts if v)})
            if len(records)==12:break
        if data and not records:raise ValueError("no recognized records")
        source_stamp=records[0]["at"] if records else ""
    else:
        root=ET.fromstring(body)
        source_stamp=root.findtext("{*}updated","")
        if root.tag.split("}")[-1]!="feed" or not source_stamp: raise ValueError("invalid atom")
        for item in root.findall("{*}entry")[:240]:
            title=item.findtext("{*}title","");stamp=item.findtext("{*}updated","")
            content=" ".join(item.findtext("{*}content","").split())
            if not title or not stamp or any(k in title+content for k in ("訓練","試験")):continue
            if index==2 and not any(k in title for k in ("津波","火山","降灰","噴火")):continue
            key=item.findtext("{*}id","") or (title,stamp,content)
            if key in seen:continue
            seen.add(key)
            text=title+"　"+item.findtext("{*}author/{*}name","")
            if content: text+="\n"+(content if len(content)<=180 else content[:179]+"…")
            records.append({"at":stamp,"text":text})
            if len(records)==12:break
    return {"sourceUpdated":source_stamp,"records":records}

def bulletin_edition(now,loader,previous):
    stamp=now.isoformat(timespec="minutes")
    def one(i):
        try:
            section=read_section(i,loader(URLS[i]))
            return dict(section,checked=stamp,ok=True)
        except (ValueError,TypeError,KeyError,OSError,ET.ParseError,AttributeError):
            old=previous.get("sections",[])
            base=old[i] if isinstance(old,list) and len(old)==3 else {}
            return dict(base,ok=False)
    with ThreadPoolExecutor(max_workers=3) as pool: sections=list(pool.map(one,range(3)))
    return {"schema":"zipang-bulletins/1","sections":sections}
