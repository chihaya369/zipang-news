"""Refresh only representative-spot tiles used in ZIPANG. Store immutable source PNG pixels."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from time import sleep
import json
import struct
import sys
import zlib

HAZARD="https://disaportaldata.gsi.go.jp/raster/"
LAYERS=("01_flood_l2_shinsuishin_data","03_hightide_l2_shinsuishin_data","04_tsunami_newlegend_data","01_flood_l2_keizoku_data",
        "05_dosekiryukeikaikuiki_data","05_kyukeishakeikaikuiki_data","05_jisuberikeikaikuiki_data")

def tile_paths(code,x,y):
    tile=f"12/{x}/{y}.png"
    for i,name in enumerate(LAYERS,1):
        if i>=5 and code.startswith("26"):continue
        pref=code[:2]+"/" if i>=5 else ""
        yield f"{i}/{pref}{x}/{y}.png",HAZARD+name+"/"+pref+tile

def valid_png(b):
    if not b.startswith(b"\x89PNG\r\n\x1a\n") or len(b)<45 or struct.unpack(">II",b[16:24])!=(256,256):return False
    index=8
    while index+12<=len(b):
        n=int.from_bytes(b[index:index+4],"big");chunk=b[index+4:index+8+n]
        if index+n+12>len(b) or zlib.crc32(chunk)!=int.from_bytes(b[index+n+8:index+n+12],"big"):return False
        index+=n+12
        if chunk[:4]==b"IEND":return index==len(b)
    return False

def main(root,limit):
    state_file=root/"map-state.json"
    state=json.loads(state_file.read_bytes()) if state_file.exists() else {}
    today=date.today();cutoff=(today-timedelta(days=28)).isoformat()
    towns=[line.split() for line in Path(__file__).with_name("map-points.txt").read_text().splitlines()]
    tasks={}
    for town in towns: tasks.update(tile_paths(*town))
    # Fill previously unvisited tiles before revisiting expired records.
    pending=sorted((k for k in tasks if state.get(k,"")<cutoff),key=lambda k:state.get(k,""))[:limit]
    def one(key):
        sleep(.35)
        try:
            req=Request(tasks[key],headers={"User-Agent":"ZIPANG public representative-area map cache/1"})
            with urlopen(req,timeout=8) as response: body=response.read(512*1024+1)
            if len(body)>512*1024 or not valid_png(body):return key,None
            return key,body
        except HTTPError as error:return key,b"" if error.code in (404,410) else None
        except OSError:return key,None
    with ThreadPoolExecutor(max_workers=3) as pool:
        for key,body in pool.map(one,pending):
            if body is None:continue
            target=root/"m"/key
            if body:
                target.parent.mkdir(parents=True,exist_ok=True)
                if not target.exists() or target.read_bytes()!=body:target.write_bytes(body)
            elif target.exists(): target.unlink()
            state[key]=today.isoformat()
    state_file.write_text(json.dumps(state,separators=(",",":")),encoding="utf-8")
    write_coverage(state,towns,tasks,root/"map-coverage.json")
    if pending and not any(state.get(k)==today.isoformat() for k in pending):raise SystemExit("No tile responses; retain last version")

def write_coverage(state,towns,tasks,destination):
    ready_codes=[town[0] for town in towns if all(k in state for k,_ in tile_paths(*town))]
    ready=len(ready_codes)
    print(f"Checked {len(state)}/{len(tasks)} URLs; {ready}/{len(towns)} towns processed")
    coverage=dict(date=max(state.values(),default=""),towns=ready,total=len(towns),tiles=len(state),targets=len(tasks),readyCodes=ready_codes)
    destination.write_text(json.dumps(coverage,separators=(",",":")),encoding="utf-8")

if __name__=="__main__":
    if sys.argv[1]=="--coverage":
        state=json.loads(Path(sys.argv[2]).read_bytes())
        towns=[line.split() for line in Path(__file__).with_name("map-points.txt").read_text().splitlines()]
        tasks={k for town in towns for k,_ in tile_paths(*town)}
        write_coverage(state,towns,tasks,Path(sys.argv[3]))
    else:
        main(Path(sys.argv[1]),int(sys.argv[2]))
