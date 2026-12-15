from io import BytesIO
import ipaddress
from urllib.parse import urlsplit, urlencode
from PIL import Image, ImageOps
from reportlab.graphics.barcode import qrencoder

LIMIT = 12 * 1024 * 1024


def link(base, db, token):
    url = urlsplit((base or "").strip())
    host = (url.hostname or "").lower().rstrip(".")
    if (not host or url.scheme not in ("http", "https") or url.username is not None
            or url.query or url.fragment or url.path not in ("","/") or host == "localhost"
            or host.endswith(".localhost") or any(c.isspace() for c in url.netloc)):
        raise ValueError("Periksa alamat Odoo untuk HP driver pada ya.pod.base_url.")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip and (ip.is_loopback or ip.is_unspecified or ip.is_link_local):
        raise ValueError("Alamat lokal server tidak dapat dipakai dari HP driver.")
    if url.scheme != "https" and not (ip and ip.is_private and db == "erp-yussyakmal-mrp-test-RO_SO"):
        raise ValueError("Gunakan HTTPS untuk alamat POD driver.")
    return url.scheme + "://" + url.netloc + "/web/login?" + urlencode(
        {"db":db, "redirect":"/ya/pod/"+token})


def png(value):
    code = qrencoder.QRCode(None, qrencoder.QRErrorCorrectLevel.M)
    code.addData(value)
    code.make()
    n = code.getModuleCount()
    side = n+8
    im = Image.new("L",(side,side),255)
    for y in range(n):
        for x in range(n):
            if code.isDark(y,x):
                im.putpixel((x+4,y+4),0)
    buf = BytesIO()
    im.resize((side*8,side*8),resample=0).save(buf,format="PNG")
    return buf.getvalue()


def prepare_photo(data):
    if not data or len(data)>LIMIT:
        raise ValueError("Pilih foto hingga 12 MB.")
    try:
        with Image.open(BytesIO(data),formats=("JPEG","PNG","WEBP")) as im:
            if im.width*im.height>26000000 or min(im.size)<100:
                raise ValueError()
            im.thumbnail((2400,2400))
            photo = ImageOps.exif_transpose(im).convert("RGB")
            out = BytesIO()
            photo.save(out,format="JPEG",quality=88)
            return out.getvalue()
    except (OSError,ValueError,SyntaxError,Image.DecompressionBombError) as exc:
        raise ValueError("Gunakan foto JPG, PNG, atau WebP yang jelas, maksimal 26 megapiksel.") from exc
