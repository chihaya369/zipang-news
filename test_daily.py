from datetime import datetime, timedelta
from unittest import TestCase
import json
from collect import JST, parse_date
from public_charts import LIVE, COMIKET
from daily import CHANNELS, FEEDS, MUSIC, YT, editor
from bulletins import read_section, bulletin_edition
from world_feed import world_payload, WORLD_BYTES

class DailyTests(TestCase):
    def test_shelves_fit_and_survive_outage(self):
        now=datetime(2026,12,8,12,tzinfo=JST)
        stamp=now.isoformat()
        def fixture(url):
            if url==LIVE:
                return "<h4>ライブ配信ランキング リアルタイム・同時接続・総合</h4>2026.12.08 11:59 更新 <b>LIVE1位</b><p>動画A</p><p>投稿者A</p>12,000人同時視聴者 <b>LIVE2位</b><p>動画B</p><p>投稿者B</p>11,000人同時視聴者"
            if url==COMIKET:return '<a href="/info/a">2026.12.08　参加案内</a>'
            if url==MUSIC:
                e={"im:name":{"label":"題名"},"im:artist":{"label":"作曲者"},"id":{"label":"https://example.org/song"}}
                return json.dumps({"feed":{"updated":{"label":stamp},"entry":[e]}})
            if url.startswith(YT):
                c=url.split("=")[-1];n=CHANNELS.index(c)
                return f'<feed><channelId>{c}</channelId><title>投稿者{n}</title><entry><published>{stamp}</published><videoId>abcdefghi0{n}</videoId><title>動画</title><statistics views="{10+n}"/></entry></feed>'
            return f'<rss><channel><item><title>新しい発表</title><link>{url}/notice</link><pubDate>{stamp}</pubDate></item></channel></rss>'
        base=lambda:dict(items=[],picks=[],partial=False)
        data=base();editor(data,{},now,fixture,parse_date)
        self.assertFalse(data["partial"])
        self.assertEqual(len(data["picks"]),len(FEEDS)+4)
        yt=next(r for r in data["items"] if r["sourceId"]=="youtube")
        self.assertIn("投稿者2",yt["title"]);self.assertIn("12回",yt["detail"])
        self.assertLessEqual(len(world_payload(data)),WORLD_BYTES)
        def offline(_):raise OSError()
        later=base();editor(later,data,now+timedelta(days=2),offline,parse_date)
        self.assertTrue(later["partial"]);self.assertFalse(later["items"])

    def test_bulletins_keep_cancellations_and_failed_sections(self):
        data=[dict(eid="1",ttl="震源",rdt="2026-12-08T10:00:00+09:00",ift="取消",mag="5")]
        quake=read_section(0,json.dumps(data));self.assertNotIn("M",quake["records"][0]["text"])
        now=datetime(2026,12,8,12,tzinfo=JST)
        prev={"sections":[dict(quake,checked=now.isoformat()),{},{}]}
        def fail(_):raise OSError()
        section=bulletin_edition(now,fail,prev)["sections"][0]
        self.assertFalse(section["ok"]);self.assertEqual(section["records"],quake["records"])
