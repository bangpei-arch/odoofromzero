"""Standalone QR checks. Optional --decode exercises native libzbar on a PDF round trip."""
import sys
import ast
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from xml.etree import ElementTree as ET
from io import BytesIO
from PIL import Image
module=Path(__file__).resolve().parents[1]/"addons/ya_pod_qr"
sys.path.insert(0,str(module))
import codec
for path in module.glob("*.py"):
    compile(path.read_text(),str(path),"exec")
for name in ast.literal_eval((module/"__manifest__.py").read_text())["data"]:
    assert (module/name).is_file()
xml=ET.parse(module/"views.xml")
assert xml.find(".//input[@name='csrf_token']") is not None
assert xml.find(".//form[@method='post']") is not None
assert xml.find(".//img[@t-att-src='qr_src']") is not None
db="erp-yussyakmal-mrp-test-RO_SO"
token="aZ9_-01234567890123456789012345678901234567"
assert len(token)==43
for bad in ["http://localhost:8069","http://127.0.0.1","https://localhost","http://example.org","https://example.org/web","https://a:b@example.org"]:
    try:
        codec.link(bad,db,token)
    except ValueError:
        continue
    raise AssertionError(bad)
for base in ("https://erp.example.org","http://192.168.1.20:8069"):
    url=codec.link(base,db,token)
    assert parse_qs(urlsplit(url).query)==dict(db=[db],redirect=["/ya/pod/"+token])
    data=codec.png(url)
    im=Image.open(BytesIO(data))
    assert im.width==im.height and im.width>200
    if "--decode" in sys.argv:
        import ctypes as c, fitz
        lib=c.CDLL("libzbar.so.0")
        P,I,S=c.c_void_p,c.c_int,c.c_char_p
        def z(name,out,*args):
            f=getattr(lib,"zbar_"+name)
            f.restype=out
            f.argtypes=list(args)
            return f
        doc=fitz.open()
        page=doc.new_page()
        width=43*72/25.4
        rect=fitz.Rect(20,20,20+width,20+width)
        page.insert_image(rect,stream=data)
        with fitz.open(stream=doc.tobytes(),filetype="pdf") as pdf:
            for dpi in (150,300):
                pix=pdf[0].get_pixmap(dpi=dpi,clip=rect,colorspace=fitz.csGRAY)
                pixels=pix.samples
                scanner=z("image_scanner_create",P)()
                image=z("image_create",P)()
                z("image_set_format",None,P,c.c_ulong)(image,int.from_bytes(b"Y800","little"))
                z("image_set_size",None,P,I,I)(image,pix.width,pix.height)
                z("image_set_data",None,P,S,c.c_ulong,P)(image,pixels,len(pixels),None)
                assert z("scan_image",I,P,P)(scanner,image)>0
                symbol=z("image_first_symbol",P,P)(image)
                assert z("symbol_get_data",S,P)(symbol).decode()==url
                z("image_destroy",None,P)(image)
                z("image_scanner_destroy",None,P)(scanner)
                print("PDF_QR_DECODE_OK",dpi)
im=Image.new("RGB",(3000,1800),"white")
buf=BytesIO()
im.save(buf,format="JPEG")
proof=Image.open(BytesIO(codec.prepare_photo(buf.getvalue())))
assert max(proof.size)==2400
for bad in [b"",b"bad file",b"a"*(codec.LIMIT+1)]:
    try:
        codec.prepare_photo(bad)
    except ValueError:
        continue
    raise AssertionError()
print("YA_POD_QR_SOURCE_OK")

# Simulate HTTP dispatch with a stubbed request. Do not import or modify an Odoo DB.
import hmac,re
from types import SimpleNamespace as NS
from contextlib import nullcontext
controller=ast.parse((module/"mobile.py").read_text())
method=next(n for n in ast.walk(controller) if isinstance(n,ast.FunctionDef) and n.name=="customer_pod")
method.decorator_list=[]
records=[]
class Env(dict):
    user=NS(id=45,share=False,company_ids=NS(ids=[2]))
    cr=NS(savepoint=nullcontext)
picking=NS(name="TEST",partner_id=NS(name="Customer"),state="assigned")
class Proof:
    state=False
    def __getitem__(self,key):
        return self
picking.ya_pod_ids=Proof()
ticket=NS(token=token,picking_id=picking,_submit_photo=lambda who,img:records.append(who))
def search(domain,limit):
    return ticket if (("driver_id","=",45) in domain and ("token","=",token) in domain and
                      ("picking_id.company_id","in",[2]) in domain) else None
env=Env({"ya.pod.ticket":NS(sudo=lambda:NS(search=search))})
http=NS(method="GET",form={"receiver":" Feri "},files={"photo":NS(stream=BytesIO(buf.getvalue()))})
request=NS(env=env,httprequest=http,not_found=lambda:404,redirect=lambda url,code:code,
           render=lambda name,values:NS(headers={},**values))
scope=dict(hmac=hmac,re=re,request=request,eligible=lambda p:True,LIMIT=codec.LIMIT,
           prepare_photo=codec.prepare_photo,UniqueViolation=KeyError)
exec(compile(ast.Module(body=[method],type_ignores=[]),"mobile.py","exec"),scope)
route=scope["customer_pod"]
assert route(None,token).status=="pending"
http.method="POST"
assert route(None,token).status=="pending" and not records
picking.state="done"
env.user.id=46
assert route(None,token)==404
env.user.id=45
assert route(None,"x"*43)==404
http.method="GET"
assert route(None,token).status=="waiting" and not records
http.method="POST"
assert route(None,token)==303 and records==["Feri"]
picking.ya_pod_ids.state="received"
assert route(None,token).status=="received" and records==["Feri"]
print("YA_QR_DRIVER_FLOW_SIMULATION_OK")
