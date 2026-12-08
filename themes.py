"""Select attributable local conversation starters and syndicate the same choices as RSS."""
from collections import defaultdict
from datetime import timedelta
from email.utils import format_datetime
from xml.etree import ElementTree as ET

# Each prompt invites a personal answer even when nobody has visited the venue.
PROMPTS = {
    "温泉・足湯": "温泉に寄るなら、景色・お湯・湯上がりの楽しみ、どれを選ぶ？",
    "歴史・文化": "初めての人と見て回るなら、何をじっくり見たい？",
    "自然・旬の味": "あなたの地元だと、季節の変わり目を何で感じる？",
    "祭り・おでかけ": "一緒に出かけるなら、まず何を楽しみたい？",
}
QUESTIONS = {
    "花火": "花火を見るなら、真下の迫力と少し離れた眺め、どちらが好き？",
    "朝市": "地元の朝市に案内するなら、最初に何を食べてほしい？",
    "ライトアップ": "地元で夜に歩くなら、どんな景色を見せたい？",
    "鉄道": "車窓から見える景色で、誰かにすすめたい区間はある？",
    "雪まつり": "雪で大きな像を作れるなら、何を作ってみたい？",
    "地酒": "旅先から持ち帰りたい地元の味といえば？",
    "紅葉": "紅葉を見るなら、山道・公園・お寺のどこを歩きたい？",
    "土器": "昔の人の道具を一つ手に取れるなら、何を見たい？",
    "桜": "あなたの地元で、お花見に持っていく食べ物は？",
    "旬の魚": "地元の魚を友達にすすめるなら、どんな食べ方がいい？",
}
BROAD = {"講座","収穫","散策","企画展示","催し","作品展示","特別展示","体験イベント"}

def national_charts(rows, previous, now, parse_date):
    charts = {}
    saved = previous.get("nationalCharts", {})
    hour = now.replace(minute=0, second=0, microsecond=0)
    for start in (hour, hour + timedelta(hours=1)):
        key = start.strftime("%Y-%m-%dT%H")
        if isinstance(saved.get(key), list):
            charts[key] = saved[key]
            continue
        groups = defaultdict(dict)
        for row in rows:
            published = parse_date(row["published"])
            if not published or not start-timedelta(days=7) <= published <= now:
                continue
            if row.get("day") and row["day"] < start.date().isoformat():
                continue
            for word in set(row.get("keywords", [])) - BROAD:
                groups[word][row["id"]] = (published, row)
        ranked = []
        for word, stories in groups.items():
            # Each publisher gets one vote weighted by its freshest mention.
            by_source = {}
            regions = set()
            for published, row in stories.values():
                age = max(0, (start - published).total_seconds()/3600)
                weight = 2 ** (-age/48)
                source = row["sourceId"]
                by_source[source] = max(weight, by_source.get(source, 0))
                regions.add(row["region"])
            published, lead = max(stories.values(), key=lambda pair: (pair[0], pair[1]["id"]))
            score = sum(by_source[k] for k in sorted(by_source))
            card = dict(word=word, regions=len(regions), sources=len(by_source), articles=len(stories),
                        title=lead["title"], source=lead["source"], url=lead["url"],
                        brief=lead.get("brief", lead["title"]), published=lead["published"],
                        question=QUESTIONS.get(word, PROMPTS[lead["topics"][0]]))
            ranked.append((score, published, word, card))
        ranked.sort(key=lambda v: (-v[0], -v[1].timestamp(), v[2]))
        earlier = (start-timedelta(hours=1)).strftime("%Y-%m-%dT%H")
        prior = charts.get(earlier, saved.get(earlier, []))
        positions = {card["word"]: i for i,card in enumerate(prior, 1)}
        chart = []
        for i, (_, _, word, card) in enumerate(ranked[:10], 1):
            change = positions.get(word, i) - i
            card["movement"] = ("初" if prior else "—") if word not in positions else (
                "▲" + str(change) if change > 0 else "▼" + str(-change) if change < 0 else "—")
            chart.append(card)
        charts[key] = chart
    return charts

def select_themes(rows, previous, now, parse_date):
    # Stage the next hour so clients polling at different times can switch at the hour.
    editions = {}
    for hour in (now.replace(minute=0,second=0,microsecond=0),now.replace(minute=0,second=0,microsecond=0)+timedelta(hours=1)):
        key=hour.strftime("%Y-%m-%dT%H")
        cached=previous.get("themeSlots",{}).get(key)
        if isinstance(cached,dict):
            editions[key]=cached
            continue
        candidates=defaultdict(list)
        publishers=defaultdict(set)
        for row in rows:
            published=parse_date(row["published"])
            if not published or published>now or published<hour-timedelta(days=7): continue
            if row.get("day") and row["day"]<hour.date().isoformat(): continue
            for word in row.get("keywords",[]):
                publishers[row["region"],word].add(row["sourceId"])
                candidates[row["region"]].append((word,row,published))
        chosen={}
        for region,options in candidates.items():
            def rank(option):
                word,row,published=option
                hours=max(0,(hour-published).total_seconds()/3600)
                score=16-min(16,hours/10)+4*min(3,len(publishers[region,word])-1)
                score+=4*(word not in BROAD)+2*(word in QUESTIONS)
                score+=3*bool(row.get("day") and row["day"]<=(hour+timedelta(days=7)).date().isoformat())
                return score,published,row["id"],word
            word,row,_=max(options,key=rank)
            prompt=QUESTIONS.get(word,PROMPTS[row["topics"][0]])
            chosen[region]={k:row[k] for k in ("id","title","source","published","url")}
            chosen[region].update(word=word,question=prompt,brief=row.get("brief",row["title"]))
        editions[key]=chosen
    return editions

def write_rss(path,data,now):
    channel=ET.Element("channel")
    def field(parent,name,text): ET.SubElement(parent,name).text=text
    base="https://chihaya369.github.io/zipang-news/"
    field(channel,"title","ZIPANG 地元の会話テーマ")
    field(channel,"link",base+"news.json")
    field(channel,"description","地域別に選んだ今のキーワードと会話のきっかけ")
    field(channel,"language","ja")
    field(channel,"lastBuildDate",format_datetime(now))
    for area,topic in sorted(data["themeSlots"][now.strftime("%Y-%m-%dT%H")].items()):
        node=ET.SubElement(channel,"item")
        field(node,"title",area+"｜"+topic["title"])
        field(node,"description",topic.get("brief",topic["title"])+"　"+topic["question"]+"　出典："+topic["source"])
        field(node,"category",topic["word"])
        field(node,"link",topic["url"])
        ET.SubElement(node,"guid",isPermaLink="false").text=area+"/"+topic["id"]+"/"+topic["word"]
    hour = now.strftime("%Y-%m-%dT%H")
    for rank, card in enumerate(data.get("nationalCharts", {}).get(hour, []), 1):
        node = ET.SubElement(channel, "item")
        field(node, "title", f"全国 {rank}位｜{card['word']}")
        field(node, "description", f"{card['sources']}発信元・{card['articles']}件。{card['brief']}　{card['question']}　出典：{card['source']}")
        field(node, "category", "自治体RSSトップテン")
        field(node, "link", card["url"])
        ET.SubElement(node,"guid",isPermaLink="false").text=f"national/{hour}/{rank}/{card['word']}"
    root=ET.Element("rss",version="2.0");root.append(channel)
    temp=path.with_suffix(".tmp");ET.ElementTree(root).write(temp,encoding="utf-8",xml_declaration=True);temp.replace(path)

