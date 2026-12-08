"""Read small factual cards from visible publisher pages; no embedded private APIs."""
from datetime import timedelta
from html.parser import HTMLParser
import re
from urllib.parse import urljoin, urlsplit

LIVE="https://digitalcreators.jp/contents/ranking/"
COMIKET="https://www.comiket.co.jp/"

class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts=[];self.links=[];self.href=None;self.label=[];self.ignore=0
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style"):self.ignore+=1
        if tag=="a":self.href=dict(attrs).get("href");self.label=[]
    def handle_endtag(self,tag):
        if tag in ("script","style"):self.ignore=max(0,self.ignore-1)
        if tag=="a" and self.href:
            self.links.append((self.href," ".join(self.label)));self.href=None
    def handle_data(self,data):
        if self.ignore:return
        value=" ".join(data.split())
        if value:
            self.parts.append(value)
            if self.href:self.label.append(value)

def page(body):
    if isinstance(body,bytes):
        match=re.search(br'charset\s*=\s*["\x27]?([\w-]+)',body[:8192],re.I)
        body=body.decode(match[1].decode() if match else "utf-8",errors="replace")
    result=Page();result.feed(body);return result

def live_chart(body,now,parse_date,make_row):
    tokens="\n".join(page(body).parts)
    m=re.search(r"ライブ配信ランキング\s*リアルタイム[・\s]*同時接続[・\s]*総合\s*(\d{4})[./](\d\d?)[./](\d\d?)\s+(\d\d?:\d\d)\s*更新(.*?)(?=ライブ配信ランキング|$)",tokens,re.S)
    if not m:raise ValueError("live chart heading")
    stamp=parse_date(f"{m[1]}-{int(m[2]):02}-{int(m[3]):02}T{m[4]}+09:00")
    if not stamp or not now-timedelta(minutes=75)<=stamp<=now:raise ValueError("old live chart")
    rows=[]
    for hit in re.finditer(r"(?:LIVE\s*)?(\d+)\s*位\s*(.*?)\s*([\d,]+)\s*人\s*同時視聴者",m[5],re.S):
        if int(hit[1])!=len(rows)+1:break
        parts=[s.strip() for s in hit[2].splitlines() if s.strip()]
        if len(parts)<2:break
        rows.append((parts[-1][:40],int(hit[3].replace(",",""))))
        if len(rows)==3:break
    if len(rows)<2 or any(a[1]<b[1] for a,b in zip(rows,rows[1:])):raise ValueError("live ranking changed")
    lead=rows[0][0]
    card=make_row("live","YouTubeライブ","デジタルクリエイターズ",LIVE,"ライブ同接　1位 "+lead,stamp,
                     "YouTube配信中・総合　"+stamp.strftime("%m/%d %H:%M JST")+" 集計",
                     " ／ ".join(f"{i}位 {name} {count:,}人" for i,(name,count) in enumerate(rows,1)))
    card["rankNames"]=[name for name,_ in rows]
    return [card]

def comiket(body,now,parse_date,make_row):
    result=[]
    for href,label in page(body).links:
        match=re.match(r"(20\d\d)[./](\d{1,2})[./](\d{1,2})\s*(.*)",label)
        url=urljoin(COMIKET,href)
        if not match or urlsplit(url).hostname!="www.comiket.co.jp":continue
        stamp=parse_date(f"{match[1]}-{int(match[2]):02}-{int(match[3]):02}")
        if not stamp or not now-timedelta(days=7)<=stamp<=now or not match[4]:continue
        result.append(make_row("comiket","コミケ","コミックマーケット準備会",url,match[4],stamp,
                              "準備会のお知らせ　"+stamp.strftime("%m月%d日")+"掲載",
                              "参加・受付条件や更新後の案内は準備会の原典で確認できます。"))
    return result[:2]

def channel_chart(body,now,parse_date,make_row):
    tokens="\n".join(page(body).parts)
    m=re.search(r"チャンネルランキング\s*月間登録者数\s*(\d{4})\.(\d\d?)\.(\d\d?)\s*更新(.*?)(?:人気チャンネルランキングをもっと見る|チャンネルランキング\s*累計再生回数|$)",tokens,re.S)
    if not m:raise ValueError("channel chart heading")
    stamp=parse_date(f"{m[1]}-{int(m[2]):02}-{int(m[3]):02}")
    if not stamp or not now-timedelta(days=2)<=stamp<=now:raise ValueError("old channel chart")
    rows=[]
    for i in range(1,4):
        match=re.search(r"(?:^|\n)"+str(i)+r"\s*\n([^\n]+)\s*\n[\d,]+\s*\n?\+([\d,]+)",m[4])
        if not match:raise ValueError("channel ranking format")
        rows.append((match[1],int(match[2].replace(",",""))))
    card=make_row("youtube","YouTubeランキング","デジタルクリエイターズ",LIVE,
                     "登録者数の伸び　1位 "+rows[0][0],stamp,
                     "日本の登録者1万人以上のチャンネル・直近30日の増加数　"+stamp.strftime("%m/%d")+"版",
                     " ／ ".join(f"{i}位 {name} ＋{gain:,}人" for i,(name,gain) in enumerate(rows,1)))
    card["rankNames"]=[name for name,_ in rows]
    return [card]
