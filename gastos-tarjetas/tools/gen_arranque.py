# Genera las pantallas de arranque (app vacía: barra de arriba + solapas abajo) para iOS.
import sys
from PIL import Image, ImageDraw
OUT = sys.argv[1]
# (ancho css, alto css, dpr, zona segura arriba, abajo, es_ipad)
DEV = [
 (375,667,2,20,0,0),(414,736,3,20,0,0),(375,812,3,50,34,0),(414,896,2,48,34,0),(414,896,3,44,34,0),
 (390,844,3,47,34,0),(428,926,3,47,34,0),(393,852,3,59,34,0),(430,932,3,59,34,0),(402,874,3,62,34,0),
 (440,956,3,62,34,0),(420,912,3,68,34,0),
 (744,1133,2,24,20,1),(768,1024,2,20,0,1),(810,1080,2,20,0,1),(820,1180,2,24,20,1),(834,1112,2,20,0,1),
 (834,1194,2,24,20,1),(1024,1366,2,24,20,1),(1032,1376,2,24,20,1),
]
TEMA = {"claro": dict(bg="#f0f2f5", nav="#16213e", tab="#ffffff", borde="#e2e8f0"),
        "oscuro": dict(bg="#0f172a", nav="#3b4a7a", tab="#1e293b", borde="#334155")}
links = []
for w,h,d,top,bot,ipad in DEV:
    for nombre,c in TEMA.items():
        W,H = w*d, h*d
        im = Image.new("RGB",(W,H),c["bg"]); dr = ImageDraw.Draw(im)
        nav = (top + (52 if ipad else 46))*d
        dr.rectangle([0,0,W,nav],fill=c["nav"])
        if not ipad:
            tb = (54 + bot)*d
            dr.rectangle([0,H-tb,W,H],fill=c["tab"]); dr.rectangle([0,H-tb,W,H-tb+d-1],fill=c["borde"])
        f = f"arranque-{w}x{h}@{d}-{nombre}.png"
        im.save(f"{OUT}/{f}", optimize=True)
        tema = "dark" if nombre=="oscuro" else "light"
        links.append(f'  <link rel="apple-touch-startup-image" href="/static/arranque/{f}" media="(device-width: {w}px) and (device-height: {h}px) and (-webkit-device-pixel-ratio: {d}) and (orientation: portrait) and (prefers-color-scheme: {tema})">')
open(f"{OUT}/links.txt","w").write("\n".join(links)+"\n")
