import secrets, hashlib, json, time, re
from datetime import datetime, timezone
from sqlalchemy import (create_engine, MetaData, Table, Column, String, Text,
                        Integer, Float, LargeBinary, select, insert, update, UniqueConstraint)
from sqlalchemy.exc import IntegrityError
from bleach.css_sanitizer import CSSSanitizer
from modules.report import references as ref
import bleach
from bs4 import BeautifulSoup
from modules.report.media import MAX_REPORT_HTML, validate_sections

METADATA=MetaData()
assignments=Table("assignments",METADATA,
    Column("code",String(32),primary_key=True),Column("title",Text,nullable=False),
    Column("course",Text,nullable=False),Column("instructions",Text,nullable=False),
    Column("sections",Text,nullable=False),Column("created",Float,nullable=False),
    Column("is_open",Integer,nullable=False))
reports=Table("reports",METADATA,
    Column("id",String(32),primary_key=True),Column("assignment",String(32),nullable=False,index=True),
    Column("student",Text,nullable=False),Column("resume_hash",String(64),unique=True,nullable=False),
    Column("verify_token",String(64),unique=True,nullable=False),
    Column("start",Float,nullable=False),Column("updated",Float,nullable=False),
    Column("submitted",Float),Column("revision",Integer,nullable=False),
    Column("content",Text,nullable=False),Column("events",Text,nullable=False),
    Column("sessions",Text,nullable=False),Column("pdf",LargeBinary),Column("digest",String(64)))
owners=Table("ast_report_owners",METADATA,
    Column("report_id",String(32),primary_key=True),Column("student_id",String(120),nullable=False),
    Column("assignment",String(32),nullable=False),UniqueConstraint("student_id","assignment"))
citations=Table("ast_report_citations",METADATA,
    Column("report_id",String(32),primary_key=True),Column("state",Text,nullable=False),
    Column("bibliography",Text,nullable=False))
EVENTS={"editor_open","tab_hidden","tab_visible","focus_lost","focus_returned",
        "paste_blocked","copy_blocked","cut_blocked","drop_blocked","figure_added","table_added","media_removed","reference_added","citation_added","citation_deleted","citation_style_changed"}
TAGS=["p","div","span","font","br","b","strong","i","em","u","s","strike","sub","sup","ul","ol","li","h2","h3","blockquote","figure","figcaption","img","table","thead","tbody","tr","th","td"]
def timestamp(t=None):
    return datetime.fromtimestamp(t if t is not None else time.time(),timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
def hashcode(v): return hashlib.sha256(v.strip().encode()).hexdigest()
def engine(url): 
    if url.startswith("postgres://"): url=url.replace("postgres://","postgresql+psycopg://",1)
    elif url.startswith("postgresql://"): url=url.replace("postgresql://","postgresql+psycopg://",1)
    e=create_engine(url,pool_pre_ping=True)
    METADATA.create_all(e)
    return e
def _allow_attr(tag,name,value):
    if tag=="img":return name in ("src","alt")
    if tag=="span":return name in ("data-cite","data-instance")
    if tag=="font":
        return (name=="size" and value in ("1","2","3","4","5","6","7")) or (name=="face" and value in ("Georgia","Arial","serif","sans-serif"))
    if tag in ("p","div","h2","h3","blockquote","li") and name=="style":
        return bool(re.fullmatch(r"\s*text-align\s*:\s*(left|center|right|justify)\s*;?\s*",value,re.I))
    return False
def clean(x):
    # Retain bounded formatting and inert citation anchors. No executable attributes or external content.
    return bleach.clean(str(x),tags=TAGS,attributes=_allow_attr,css_sanitizer=CSSSanitizer(allowed_css_properties=["text-align"]),protocols=["data"],strip=True)
def reference_state(e,rid):
    row=get(e,citations,citations.c.report_id==rid)
    if not row:return ref.empty_state(),[]
    return json.loads(row["state"]),json.loads(row["bibliography"])
def list_report_summaries(e,code):
    cols=[reports.c[k] for k in ("id","student","start","updated","submitted","events","sessions")]
    with e.connect() as c:return [dict(x) for x in c.execute(select(*cols).where(reports.c.assignment==code).order_by(reports.c.start.desc())).mappings()]
def owned_report_summaries(e,sid,course):
    q=select(reports.c.id,reports.c.assignment,reports.c.submitted).join(owners,reports.c.id==owners.c.report_id).join(assignments,assignments.c.code==reports.c.assignment).where((owners.c.student_id==sid)&(assignments.c.course==course))
    with e.connect() as c:return {x["assignment"]:dict(x) for x in c.execute(q).mappings()}

def plain(x): return BeautifulSoup(x,"html.parser").get_text(" ",strip=True)
def get(e,t,condition):
    with e.connect() as c:
        r=c.execute(select(t).where(condition)).mappings().first()
        return dict(r) if r else None
def all_assignments(e,course=None):
    q=select(assignments)
    if course is not None:q=q.where(assignments.c.course==course)
    with e.connect() as c:return [dict(x) for x in c.execute(q.order_by(assignments.c.created.desc())).mappings()]
def assignment(e,code): return get(e,assignments,assignments.c.code==code.strip().upper())
def create_assignment(e,title,course,instructions,sections):
    code=secrets.token_hex(5).upper()
    with e.begin() as c: c.execute(insert(assignments).values(code=code,title=title[:180],course=course[:100],
        instructions=instructions[:10000],sections=json.dumps(sections),created=time.time(),is_open=1))
    return code
def toggle(e,code,open_):
    with e.begin() as c: c.execute(update(assignments).where(assignments.c.code==code).values(is_open=int(open_)))
def start_report(e,a,name):
    if not a["is_open"]: raise ValueError("This assignment is closed.")
    token=secrets.token_urlsafe(24); rid="R-"+secrets.token_hex(8).upper(); now=time.time()
    with e.begin() as c:
        c.execute(insert(reports).values(id=rid,assignment=a["code"],student=name[:150],
          resume_hash=hashcode(token),verify_token=secrets.token_urlsafe(32),start=now,updated=now,
          revision=0,content=json.dumps([""]*len(json.loads(a["sections"]))),events="[]",sessions="{}"))
    return rid,token
def report(e,rid): return get(e,reports,reports.c.id==rid)
def resume(e,token): return get(e,reports,reports.c.resume_hash==hashcode(token))
def verify(e,token): return get(e,reports,(reports.c.verify_token==token)&(reports.c.submitted!=None))
def list_reports(e,code):
    with e.connect() as c:
        return [dict(x) for x in c.execute(select(reports).where(reports.c.assignment==code).order_by(reports.c.start.desc())).mappings()]
def metrics(r):
    elapsed=max(0, (r["submitted"] or r["updated"])-r["start"])
    sessions=json.loads(r["sessions"])
    visible=min(elapsed,sum(x["visible"] for x in sessions.values()))
    hidden=min(max(0,elapsed-visible),sum(x["hidden"] for x in sessions.values()))
    ev=json.loads(r["events"])
    return {"elapsed":round(elapsed),"visible":round(visible),"hidden":round(hidden),
             "unobserved":round(max(0,elapsed-visible-hidden)),
             "tab_switches":sum(x["type"]=="tab_hidden" for x in ev),
             "clipboard":sum(x["type"] in {"copy_blocked","paste_blocked","cut_blocked","drop_blocked"} for x in ev)}
def duration(s):
    s=max(0,int(s)); return f"{s//3600}h {(s%3600)//60:02d}m {s%60:02d}s"
def save(e,rid,payload,pdf_factory):
    """Idempotent save, optimistic revision protection; final PDF stored atomically."""
    with e.begin() as c:
        r=c.execute(select(reports).where(reports.c.id==rid).with_for_update()).mappings().first()
        if not r: return {"error":"Report not found."}
        r=dict(r); ses=str(payload.get("session",""))[:80]
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,80}",ses): return {"error":"Invalid editor session."}
        seq=int(payload.get("seq",0)); sessions=json.loads(r["sessions"])
        if seq<=sessions.get(ses,{}).get("seq",0):
            prior=c.execute(select(citations).where(citations.c.report_id==rid)).mappings().first()
            preview={}
            for field in json.loads(r["content"]):
                for span in BeautifulSoup(field,"html.parser").select("span[data-cite][data-instance]"):
                    preview[span["data-instance"]]=span.decode_contents()
            return {"ack":seq,"revision":r["revision"],"submitted":bool(r["submitted"]),
                    "citation_preview":preview,"bibliography":json.loads(prior["bibliography"]) if prior else [],
                    "citation_style":json.loads(prior["state"])["style"] if prior else ref.DEFAULT_STYLE}
        if r["submitted"]: return {"error":"This report is already submitted."}
        if payload.get("revision")!=r["revision"]: return {"error":"Draft changed in another window. Your current text is unsaved. Return to your saved draft after closing the other window."}
        a=c.execute(select(assignments).where(assignments.c.code==r["assignment"])).mappings().first()
        fields=payload.get("content",[])
        if not isinstance(fields,list) or len(fields)!=len(json.loads(a["sections"])): return {"error":"Invalid section count."}
        try:
            if any(not isinstance(x,str) for x in fields) or sum(len(x) for x in fields)>MAX_REPORT_HTML:
                raise ValueError("Report exceeds the 12 MB content limit. Remove or resize figures.")
            fields=[clean(x) for x in fields]
            soups=[BeautifulSoup(x,"html.parser") for x in fields]
            validate_sections(soups)
            prior=c.execute(select(citations).where(citations.c.report_id==rid)).mappings().first()
            raw_refs=payload.get("references",json.loads(prior["state"]) if prior else ref.empty_state())
            ref_state=ref.normalize_state(raw_refs)
            fields,citation_preview,bibliography=ref.render(fields,ref_state)
            soups=[BeautifulSoup(x,"html.parser") for x in fields]
        except (ValueError,TypeError) as exc:
            return {"ack":seq,"revision":r["revision"],"error":str(exc),"saved":False}
        now=time.time(); elapsed=max(0,now-r["start"]); existing=sessions.get(ses,{})
        def number(v):
            try:return max(0,min(elapsed,float(v)))
            except (ValueError,TypeError):return 0
        sessions[ses]={"seq":seq,"visible":max(existing.get("visible",0),number(payload.get("visible"))),
                       "hidden":max(existing.get("hidden",0),number(payload.get("hidden")))}
        ev=json.loads(r["events"]); known={x["id"] for x in ev}
        for item in payload.get("events",[])[:500]:
            if not isinstance(item,dict) or item.get("type") not in EVENTS: continue
            eid=f"{ses}:{str(item.get('id',''))[:40]}"
            if eid not in known and len(ev)<20000:
                ev.append({"id":eid,"type":item["type"],"client_utc":str(item.get("time",""))[:45],"received_utc":timestamp(now)})
                known.add(eid)
        vals={"content":json.dumps(fields),"events":json.dumps(ev),"sessions":json.dumps(sessions),
              "updated":now,"revision":r["revision"]+1}
        error=None
        if payload.get("submit"):
            if not all(plain(x) for x in fields): error="Complete every report section before submitting."
            elif not a["is_open"]: error="This assignment is closed. Your draft has been saved."
            else:
                try: validate_sections(soups,final=True)
                except ValueError as exc: error=str(exc)
            if not error:
                vals["submitted"]=now
                pdf=pdf_factory(dict(r,**vals,bibliography=bibliography),dict(a))
                vals["pdf"]=pdf; vals["digest"]=hashlib.sha256(pdf).hexdigest()
        result=c.execute(update(reports).where((reports.c.id==rid)&(reports.c.revision==r["revision"])&(reports.c.submitted==None)).values(**vals))
        if result.rowcount!=1: return {"error":"Concurrent edit detected. Reload your saved report."}
        citation_values={"state":json.dumps(ref_state,ensure_ascii=False),"bibliography":json.dumps(bibliography,ensure_ascii=False)}
        if prior:
            c.execute(update(citations).where(citations.c.report_id==rid).values(**citation_values))
        else:
            c.execute(insert(citations).values(report_id=rid,**citation_values))
        return {"ack":seq,"revision":vals["revision"],"submitted":bool(vals.get("submitted")),"error":error,
                "citation_preview":citation_preview,"bibliography":bibliography,"citation_style":ref_state["style"]}

def owned_report(e,sid,assignment_code):
    with e.connect() as c:
        r=c.execute(select(reports).join(owners,reports.c.id==owners.c.report_id).where((owners.c.student_id==sid)&(owners.c.assignment==assignment_code))).mappings().first()
        return dict(r) if r else None

def open_owned_report(e,a,student_name,sid):
    old=owned_report(e,sid,a["code"])
    if old:return old["id"]
    if not a["is_open"]:raise ValueError("This assignment is closed.")
    rid="R-"+secrets.token_hex(8).upper();t=time.time()
    try:
        with e.begin() as c:
            c.execute(insert(reports).values(id=rid,assignment=a["code"],student=student_name[:150],resume_hash=hashcode(secrets.token_urlsafe(32)),verify_token=secrets.token_urlsafe(32),start=t,updated=t,revision=0,content=json.dumps([""]*len(json.loads(a["sections"]))),events="[]",sessions="{}"))
            c.execute(insert(owners).values(report_id=rid,student_id=sid,assignment=a["code"]))
        return rid
    except IntegrityError:
        old=owned_report(e,sid,a["code"])
        if old:return old["id"]
        raise

def get_owned_report(e,rid,sid):
    with e.connect() as c:
        r=c.execute(select(reports).join(owners,reports.c.id==owners.c.report_id).where((owners.c.student_id==sid)&(reports.c.id==rid))).mappings().first()
        return dict(r) if r else None
