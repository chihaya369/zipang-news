"""Produce the small, v1-compatible document consumed by the world."""
import json

WORLD_BYTES = 64 * 1024
WORLD_ROWS = 96
ROW_FIELDS = ("id", "region", "pref", "place", "topics", "title", "published",
              "url", "day", "source", "brief", "detail", "question", "rankNames")
THEME_FIELDS = ("id", "title", "word", "source", "published", "question", "brief", "url")
CHART_FIELDS = ("word", "movement", "sources", "title", "source", "url", "brief", "published", "question")


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def fields(value, names):
    return {key: value[key] for key in names if key in value}


def world_payload(data):
    # Keep server-only history and fetch metadata out of the VRChat document.
    world = fields(data, ("schema", "updated", "partial", "areaNames"))
    if "themeSlots" in data:
        world["themeSlots"] = {
            hour: {region: fields(card, THEME_FIELDS) for region, card in regions.items()}
            for hour, regions in data["themeSlots"].items()
        }
    if "nationalCharts" in data:
        world["nationalCharts"] = {
            hour: [fields(card, CHART_FIELDS) for card in chart]
            for hour, chart in data["nationalCharts"].items()
        }
    world.update(items=[], picks=[])
    size = len(encoded(world))
    if size > WORLD_BYTES:
        raise ValueError("Scheduled displays exceed the world budget; keep the last edition")

    rows = data["items"]
    picks = set(data["picks"])
    # Priority is local picks, then one per represented prefecture, then recency.
    # Return rows in their original browsing order.
    priority = []
    prefectures = set()
    for index, row in enumerate(rows):
        first = row["pref"] not in prefectures
        prefectures.add(row["pref"])
        tier = 0 if row["id"] in picks else 1 if first else 2
        priority.append((tier, index))
    selected = {}
    selected_picks = set()
    for _, index in sorted(priority):
        row = fields(rows[index], ROW_FIELDS)
        identifier = row["id"]
        cost = len(encoded(row)) + bool(selected)
        if identifier in picks:
            cost += len(encoded(identifier)) + bool(selected_picks)
        if size + cost > WORLD_BYTES:
            continue
        selected[index] = row
        size += cost
        if identifier in picks:
            selected_picks.add(identifier)
        if len(selected) == WORLD_ROWS:
            break
    world["items"] = [selected[i] for i in sorted(selected)]
    world["picks"] = [i for i in data["picks"] if i in selected_picks]
    payload = encoded(world)
    if len(payload) > WORLD_BYTES:
        raise ValueError("World payload exceeds byte budget")
    return payload
