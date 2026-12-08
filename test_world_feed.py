from pathlib import Path
import json
import unittest

from world_feed import WORLD_BYTES, WORLD_ROWS, encoded, world_payload


class WorldEditionTests(unittest.TestCase):
    def test_startup_keeps_all_visible_articles(self):
        article=dict(id="1", pref="三重県", title="地元の祭り", source="市の広報", url="https://example.org/1",
                     brief="週末に開催", detail="会場は市役所前", sourceId="city")
        data=dict(items=[article], picks=["1"])
        result = json.loads(world_payload(data))
        self.assertEqual(result["picks"], data["picks"])
        for before, after in zip(data["items"], result["items"], strict=True):
            self.assertEqual({k: v for k, v in before.items() if k in after}, after)
            for key in ("title", "source", "url", "brief", "detail"):
                self.assertEqual(after.get(key), before.get(key))

    def test_worst_case_and_locality(self):
        rows = [dict(id=str(i), pref=str(i % 47), title="日本の催し", detail="詳" * 250)
                for i in range(500)]
        data = dict(schema="zipang-news/1", updated="2026-12-08", partial=False,
                    picks=["499"], items=rows, sources=[{"id":"server-only"}])
        payload = world_payload(data)
        world = json.loads(payload)
        self.assertLessEqual(len(payload), WORLD_BYTES)
        self.assertLessEqual(len(world["items"]), WORLD_ROWS)
        self.assertEqual(world["picks"], ["499"])
        self.assertEqual({r["pref"] for r in world["items"]}, {r["pref"] for r in rows})
        self.assertEqual(payload, world_payload(data))
        self.assertNotIn("sources", world)
        self.assertEqual(world_payload(world), payload)

    def test_chart_and_theme_projection(self):
        card = dict(word="桜", movement="初", sources=2, source="市役所", title="催し",
                    brief="詳細", question="行きたい？", published="2026-12-08T15:00+09:00",
                    url="https://example.org/", regions=2)
        data = dict(items=[], picks=[], themeSlots={"hour":{"東海":card}}, nationalCharts={"hour":[card]})
        result = json.loads(world_payload(data))
        self.assertEqual(result["nationalCharts"]["hour"][0], {k:v for k,v in card.items() if k!="regions"})
        theme = result["themeSlots"]["hour"]["東海"]
        for k in ("title","question","word","source","published","brief"):
            self.assertEqual(theme[k], card[k])
        self.assertEqual(theme["url"], card["url"])
        data["themeSlots"]["hour"]["東海"] = dict(card, brief="字"*WORLD_BYTES)
        with self.assertRaises(ValueError):
            world_payload(data)
