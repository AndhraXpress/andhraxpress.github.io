#!/usr/bin/env python3
"""One-off: draw static/logo.png (512x512) and static/og-default.png (1200x630). Not run in CI."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
S = Path(__file__).resolve().parent.parent / "static"
def font(sz):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf","/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"):
        if Path(p).exists(): return ImageFont.truetype(p, sz)
    return ImageFont.load_default()
OR=(194,65,12)
im=Image.new("RGB",(512,512),OR); d=ImageDraw.Draw(im)
d.text((256,256),"AN",font=font(240),fill="white",anchor="mm"); im.save(S/"logo.png",optimize=True)
im=Image.new("RGB",(1200,630),(16,20,26)); d=ImageDraw.Draw(im)
d.rectangle((0,0,24,630),fill=OR)
d.text((80,230),"AndhraNow",font=font(120),fill="white",anchor="lm")
d.text((80,340),"Andhra Pradesh News & Politics",font=font(52),fill=(251,146,60),anchor="lm")
d.text((80,430),"Telugu + English  |  @AndhraXpress on X",font=font(36),fill=(154,164,178),anchor="lm")
im.save(S/"og-default.png",optimize=True)
