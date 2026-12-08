"""Read only the three required NOAA GFS GRIB messages per hour on GitHub."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from urllib.request import Request,urlopen
from eccodes import codes_new_from_message,codes_get,codes_get_double_elements,codes_release

def field(url,lo,hi,points):
    size=hi-lo
    if not 0<size<12_000_000: raise ValueError("unexpected message size")
    req=Request(url,headers={"Range":f"bytes={lo}-{hi-1}"})
    with urlopen(req,timeout=12) as res:
        if res.status!=206: raise ValueError("range unsupported")
        blob=res.read(size+1)
    if len(blob)!=size or blob[:4]!=b"GRIB": raise ValueError("bad GRIB message")
    h=codes_new_from_message(blob)
    try:
        if (codes_get(h,"Ni"),codes_get(h,"Nj"),codes_get(h,"scanningMode"))!=(1440,721,0):raise ValueError("unexpected GFS grid")
        return codes_get_double_elements(h,"values",points)
    finally:
        codes_release(h)

def fill(zones,records,now,tz):
    keys=[k for k in zones if not records.get(k,{}).get("hours")]
    if not keys:return
    points=[round((90-zones[k][1])*4)*1440+round((zones[k][2]%360)*4)%1440 for k in keys]
    base=(now-timedelta(hours=6)).replace(minute=0,second=0,microsecond=0)
    run=base.replace(hour=(base.hour//6)*6)
    urlroot="https://noaa-gfs-bdp-pds.s3.amazonaws.com/"+run.strftime("gfs.%Y%m%d/%H/atmos/gfs.t%Hz.pgrb2.0p25.f")
    def hour(lead):
        url=urlroot+f"{lead:03d}"
        with urlopen(url+".idx",timeout=12) as response:
            index=[row.split(":") for row in response.read(170000).decode().splitlines()]
        wanted={("TMP","2 m above ground"):"temp",("PRATE","surface"):"precip",("TCDC","entire atmosphere"):"cloud",
                ("TCDC","entire atmosphere (considered as a single layer)"):"cloud"}
        fields={}
        for a,b in zip(index,index[1:]):
            key=wanted.get((a[3],a[4]))
            if key and key not in fields:fields[key]=field(url,int(a[1]),int(b[1]),points)
        if not all(key in fields for key in ("temp","cloud","precip")):raise ValueError("GFS fields unavailable "+str(list(fields)))
        rows=[]
        for temp,cloud,rain in zip(fields["temp"],fields["cloud"],fields["precip"]):
            if not 193<temp<340 or not 0<=cloud<=101 or not 0<=rain<1:raise ValueError("GFS missing value")
            rows.append([round(temp-273.15),9 if rain*3600>=0.1 else 1 if cloud<75 else 2,-1])
        return (run+timedelta(hours=lead)).astimezone(tz).strftime("%Y-%m-%dT%H"),rows
    # Include the original run's early hours so the morning display survives JST midnight.
    with ThreadPoolExecutor(max_workers=5) as pool:
        forecast=list(pool.map(hour,range(1,46)))
    for i,key in enumerate(keys):
        d=records.setdefault(key,{"v":1,"zone":key,"area":zones[key][0]})
        if "daily" in d:d["dailyIssue"]=d["issue"]
        d.update(station=zones[key][0]+"周辺（格子予報）",issue=run.astimezone(tz).strftime("%Y-%m-%dT%H"),
                 credit="NOAA/NCEP GFS 0.25°",hours={t:rows[i] for t,rows in forecast})
