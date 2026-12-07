from datetime import datetime, timedelta
import unittest
from collect import JST, WINGS, wing_editions


class DailyEditionTests(unittest.TestCase):
    now = datetime(2026, 12, 7, 12, tzinfo=JST)

    def article(self, identifier, region, day=""):
        return dict(id=identifier, region=region, title=identifier, published=self.now.isoformat(),
                    topics=["祭り・おでかけ"], day=day)

    def test_refresh_and_midnight(self):
        current = wing_editions([self.article("冬祭り", "東海")], {}, self.now)
        revised = [self.article("新しい催し", "北陸・甲信越")]
        self.assertEqual(wing_editions(revised, {"areaNames":current}, self.now), current)
        rollover = wing_editions(revised, {"areaNames":current}, self.now+timedelta(days=1))
        self.assertEqual(rollover["2026-12-08"],current["2026-12-08"])
        self.assertEqual(set(rollover["2026-12-09"]),set(WINGS))

    def test_regions_expiry_and_ties(self):
        rows = [self.article("a","東海"),self.article("b","北陸・甲信越"),
                self.article("c","沖縄","2026-12-06"),self.article("d","九州")]
        edition = wing_editions(rows, {}, self.now)
        self.assertEqual(edition, wing_editions(list(reversed(rows)), {}, self.now))
        today = edition["2026-12-07"]
        self.assertEqual(today["中部"],"bの間")
        self.assertEqual(today["九州・沖縄"],"dの間")
        self.assertEqual(today["北海道"],"北海道の地元語り")


if __name__ == "__main__":
    unittest.main()
