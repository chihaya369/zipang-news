from datetime import datetime,timedelta
import tempfile, unittest
from pathlib import Path
import xml.etree.ElementTree as ET
from collect import JST, assemble, parse_date
from themes import select_themes,write_rss

class Themes(unittest.TestCase):
    now=datetime(2026,12,7,15,25,tzinfo=JST)
    def test_selection_and_rollover(self):
        def row(id,source,word,age=0,region="東海",day=""):
            return dict(id=id,source=source,sourceId=source,keywords=[word],topics=["祭り・おでかけ"],
                        region=region,day=day,published=(self.now-timedelta(hours=age)).isoformat(),
                        title="桑名市 "+word,url="https://example.org/"+id)
        rows=[row("a","甲","花火",1),row("b","乙","花火",2),row("c","丙","講座"),
              row("d","丁","祭り",region="東北",day="2026-12-06"),row("e","戊","朝市",age=190)]
        editions=select_themes(rows,{},self.now,parse_date)
        key="2026-12-07T15";self.assertEqual(set(editions[key]),{"東海"})
        card=editions[key]["東海"];self.assertEqual(card["id"],"a");self.assertIn("花火",card["question"])
        self.assertEqual(editions,select_themes(list(reversed(rows)),{},self.now,parse_date))
        self.assertEqual(editions,select_themes([],{"themeSlots":editions},self.now,parse_date))
        later=select_themes([],{"themeSlots":editions},self.now+timedelta(hours=1),parse_date)
        self.assertEqual(later["2026-12-07T16"],editions[key]);self.assertEqual(later["2026-12-07T17"],{})
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"themes.xml";write_rss(path,{"themeSlots":editions},self.now)
            node=ET.parse(path).find("channel/item");self.assertEqual(node.findtext("link"),card["url"])
    def test_rss_keyword_pipeline(self):
        feed=b'<rss><channel><item><title>'+ "地元の花火大会".encode() + b'</title><link>https://example.org/fireworks</link><pubDate>Mon, 07 Dec 2026 01:00:00 GMT</pubDate></item></channel></rss>'
        src=dict(id="sample",source="試験市",region="東海",pref="三重県",area="試験市",feed="https://example.org/feed.rss")
        out,n=assemble([src],{},self.now,loader=lambda _:feed)
        self.assertEqual(n,1);self.assertEqual(out["items"][0]["keywords"],["花火"])
        self.assertEqual(out["themeSlots"]["2026-12-07T15"]["東海"]["word"],"花火")
