"""Optional LTI 1.1 pilot endpoint. Deploy separately as an HTTPS ASGI service."""
from urllib.parse import parse_qsl, quote, urlsplit
import os, hmac, hashlib, base64, time, re
from functools import lru_cache
from html import escape
from fastapi import FastAPI,Request
from fastapi.responses import RedirectResponse,PlainTextResponse,Response
from academic_core import get_store, setting, lti_cipher
app=FastAPI(title="Academic Studio LTI gateway",docs_url=None,redoc_url=None,openapi_url=None)
def config():
    launch=str(setting("LTI_LAUNCH_URL",""))
    front=str(setting("PUBLIC_BASE_URL","")).rstrip("/")
    for address in (launch,front):
        u=urlsplit(address)
        if u.scheme!="https" or not u.netloc or u.query or u.fragment or u.username:raise ValueError("Configure HTTPS LTI_LAUNCH_URL and PUBLIC_BASE_URL.")
    if urlsplit(launch).path!="/lti/launch":raise ValueError("Configure the /lti/launch URL.")
    lti_cipher()
    return launch,front
@lru_cache(maxsize=1)
def db():return get_store()
def enc(s):return quote(str(s),safe="~-._")
def signature(params,url,secret):
    u=urlsplit(url)
    authority=u.netloc.lower()
    if authority.endswith(":443") and u.scheme=="https":authority=authority[:-4]
    base=u.scheme.lower()+"://"+authority+(u.path or "/")
    pairs=sorted((enc(k),enc(v)) for k,v in params.items() if k!="oauth_signature")
    normalized="&".join(k+"="+v for k,v in pairs)
    msg="&".join(enc(p) for p in ("POST",base,normalized))
    return base64.b64encode(hmac.new((enc(secret)+"&").encode(),msg.encode(),hashlib.sha1).digest()).decode()
def validate_launch(params,key,secret,url,when=None):
    required=("oauth_consumer_key","oauth_signature","oauth_timestamp","oauth_nonce","oauth_signature_method","lti_message_type","lti_version","context_id","resource_link_id","user_id","roles","tool_consumer_instance_guid")
    if any(not params.get(k) for k in required):raise ValueError("Required LTI launch data is missing.")
    if params["oauth_consumer_key"]!=key or params["oauth_signature_method"]!="HMAC-SHA1" or params.get("oauth_version","1.0")!="1.0":raise ValueError("Unsupported launch authentication.")
    if params["lti_message_type"]!="basic-lti-launch-request" or params["lti_version"]!="LTI-1p0":raise ValueError("Unsupported LTI message.")
    try:stamp=int(params["oauth_timestamp"])
    except ValueError:raise ValueError("Invalid launch timestamp.") from None
    if abs((time.time() if when is None else when)-stamp)>300:raise ValueError("Launch expired.")
    if not hmac.compare_digest(signature(params,url,secret),params["oauth_signature"]):raise ValueError("Launch signature invalid.")
    # Accept only explicitly recognized role values; observers and unknown roles are not students.
    roles={r.strip().rsplit("/",1)[-1].rsplit("#",1)[-1] for r in params["roles"].split(",")}
    if "Instructor" in roles:role="instructor"
    elif roles.intersection({"Learner","Student"}):role="student"
    else:raise ValueError("This role is not supported.")
    if any(len(params[k])>512 for k in ("context_id","resource_link_id","user_id","tool_consumer_instance_guid","oauth_nonce")):raise ValueError("Invalid LTI identifiers.")
    return role
@app.get("/health")
def health():return {"status":"ok"}
def configuration_xml(launch):
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<cartridge_basiclti_link xmlns="http://www.imsglobal.org/xsd/imslticc_v1p0" xmlns:blti="http://www.imsglobal.org/xsd/imsbasiclti_v1p0" xmlns:lticm="http://www.imsglobal.org/xsd/imslticm_v1p0">
<blti:title>Academic Studio</blti:title><blti:description>Course workspace for reports, presentations and assessments.</blti:description>
<blti:launch_url>{escape(launch)}</blti:launch_url><blti:secure_launch_url>{escape(launch)}</blti:secure_launch_url>
<blti:extensions platform="canvas.instructure.com"><lticm:property name="privacy_level">name_only</lticm:property><lticm:property name="domain">{escape(urlsplit(launch).hostname or "")}</lticm:property>
<lticm:options name="course_navigation"><lticm:property name="enabled">true</lticm:property><lticm:property name="default">enabled</lticm:property><lticm:property name="text">Academic Studio</lticm:property><lticm:property name="url">{escape(launch)}</lticm:property><lticm:property name="windowTarget">_blank</lticm:property></lticm:options>
</blti:extensions></cartridge_basiclti_link>'''
@app.get("/lti/config.xml")
def xml():
    try:launch,front=config()
    except ValueError:return PlainTextResponse("LTI gateway is not configured.",503)
    return Response(content=configuration_xml(launch),media_type="application/xml",headers={"Cache-Control":"no-store"})
@app.post("/lti/launch")
async def launch(request:Request):
    try:
        url,front=config()
        if request.url.query or not request.headers.get("content-type","").lower().startswith("application/x-www-form-urlencoded"):raise ValueError("Invalid launch format.")
        data=bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data)>65536:raise ValueError("Invalid launch size.")
        pairs=parse_qsl(data.decode("utf-8"),keep_blank_values=True,strict_parsing=True,max_num_fields=200)
        params=dict(pairs)
        if len(params)!=len(pairs):raise ValueError("Duplicate launch fields.")
        key=params.get("oauth_consumer_key","")
        secret=db().canvas_secret(key)
        if not secret:raise ValueError("Unknown or disabled course credentials.")
        role=validate_launch(params,key,secret,url)
        guid=params["tool_consumer_instance_guid"]
        expected=os.environ.get("LTI_CANVAS_GUID","").strip()
        if expected and guid!=expected:raise ValueError("Unapproved Canvas deployment.")
        if not db().accept_nonce(key,params["oauth_nonce"],int(params["oauth_timestamp"])+301):raise ValueError("Launch already used. Reopen from Canvas.")
        name=params.get("lis_person_name_full","").strip()[:120] or ("Canvas instructor" if role=="instructor" else "Canvas learner "+hashlib.sha256(params["user_id"].encode()).hexdigest()[:8])
        ticket=db().provision_lti(key,guid,params["context_id"],params["resource_link_id"],params["user_id"],name,role,params.get("context_title","Canvas course"))
        return RedirectResponse(front+"/?lti_ticket="+enc(ticket),status_code=303,headers={"Cache-Control":"no-store","Referrer-Policy":"no-referrer"})
    except (ValueError,UnicodeError):
        return PlainTextResponse("Canvas launch could not be authorized. Reopen Academic Studio from Canvas or ask your instructor to configure the course.",403,headers={"Cache-Control":"no-store"})
    except Exception:
        return PlainTextResponse("Academic Studio is temporarily unavailable.",503,headers={"Cache-Control":"no-store"})
