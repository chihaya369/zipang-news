"""Render short Japanese winner announcements. The world fetches a voice only on request."""
from urllib.request import urlopen
from urllib.error import URLError
from pathlib import Path
import json
import math
import struct
import subprocess
import sys
import tempfile
import wave

RATE = 12000
LIMIT = RATE * 10
LABELS = ("地元の話題", "音楽", "ライブ同時視聴", "チャンネルの伸び")
TAGS = ("音楽ランキング", "YouTubeライブ", "YouTubeランキング")


def render(folder, slot, winner):
    # The first UTF-8 line binds this recording to the name shown by the board.
    if not isinstance(winner, str) or not winner or len(winner) > 100 or any(ord(c) < 32 for c in winner):
        return
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "voice.wav"
        phrase = LABELS[slot] + "。今回の第一位は、" + winner + "、です。"
        subprocess.run(["espeak-ng", "-v", "ja", "-s", "155", "-w", str(wav), "--stdin"],
                       input=phrase.encode(), check=True, timeout=15)
        with wave.open(str(wav)) as source:
            if source.getnchannels() != 1 or source.getsampwidth() != 2:
                raise ValueError("unexpected narrator format")
            rate = source.getframerate()
            samples = [x[0] for x in struct.iter_unpack("<h", source.readframes(source.getnframes()))]
        length = len(samples) * RATE // rate
        if not RATE // 4 < length <= LIMIT:
            return
        body = bytearray(length * 4)
        for i in range(length):
            pos = i * rate / RATE
            j = math.floor(pos)
            sample = samples[j] + (pos-j)*(samples[min(j+1,len(samples)-1)]-samples[j])
            struct.pack_into("<f", body, i*4, sample/32768)
        (folder / f"rank-{slot}.bin").write_bytes(winner.encode()+b"\n"+body)


def main(folder):
    feed = json.loads((folder / "news.json").read_bytes())
    hour = feed["updated"][:13]
    chart = feed.get("nationalCharts", {}).get(hour, [])
    winners = [chart[0]["word"] if chart else None]
    for tag in TAGS:
        winners.append(next((r["rankNames"][0] for r in feed["items"] if tag in r["topics"] and r.get("rankNames")), None))
    pending=[]
    for slot, winner in enumerate(winners):
        if not winner: continue
        name=f"rank-{slot}.bin"
        try:
            with urlopen("https://chihaya369.github.io/zipang-news/"+name,timeout=5) as old:
                body=old.read(480405+1)
            title,pcm=body.split(b"\n",1)
            if title==winner.encode() and 1200<len(pcm)<=4*LIMIT and len(pcm)%4==0:
                (folder/name).write_bytes(body)
                continue
        except (OSError,URLError,ValueError):
            pass
        pending.append((slot,winner))
    if pending:
        import shutil
        if not shutil.which("espeak-ng"):
            subprocess.run(["sudo","apt-get","-o","Acquire::Retries=1","update","-qq"],check=True,timeout=75)
            subprocess.run(["sudo","apt-get","install","-y","-qq","espeak-ng"],check=True,timeout=75)
        for slot,winner in pending:
            render(folder,slot,winner)
    print("Published audio slots:", sorted(p.name for p in folder.glob("rank-*.bin")))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
