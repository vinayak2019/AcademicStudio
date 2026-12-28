"""Academic Studio: course authorization and shared identity, on the Presentation Store."""
from __future__ import annotations
import os, json, hashlib, secrets, time
from pathlib import Path
from modules.presentation.studio.store import Store, code_hash, now
from modules.presentation.studio.model import uid, digest
TOOLS={"report":"Report Studio","presentation":"Presentation Studio","bubble":"BubbleSheet Studio"}
LEARNER_TOOLS={"report","presentation"}

def setting(name,default=""):
    value=os.environ.get(name)
    if value is not None:return value
    try:
        import streamlit as st
        return st.secrets.get(name,default)
    except Exception:return default

def demo_mode():
    return str(setting("LOCAL_DEMO","false")).lower() in ("true","1","yes")

def local_path(name):
    root=Path(setting("ACADEMIC_DATA_DIR",str(Path(__file__).parent/"local_data")))
    root.mkdir(parents=True,exist_ok=True)
    return root/name

def get_store():
    url=str(setting("DATABASE_URL","")).strip()
    if url.startswith("postgresql+psycopg://"):url=url.replace("postgresql+psycopg://","postgresql://",1)
    if not demo_mode() and not url:raise ValueError("Set DATABASE_URL.")
    s=AcademicStore(url,demo_path=str(local_path("academic.sqlite3")) if demo_mode() else None)
    s.init()
    return s

class AcademicStore(Store):
    def init(self):
        super().init()
        with self.conn() as c:
            for q in [
                "CREATE TABLE IF NOT EXISTS ast_courses (id TEXT PRIMARY KEY,label TEXT NOT NULL,mode TEXT NOT NULL,tools TEXT NOT NULL,created TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS ast_lti_nonce (consumer TEXT NOT NULL,nonce TEXT NOT NULL,expires BIGINT NOT NULL,PRIMARY KEY(consumer,nonce))",
                "CREATE TABLE IF NOT EXISTS ast_tickets (token_hash TEXT PRIMARY KEY,payload TEXT NOT NULL,expires BIGINT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS ast_links (course_id TEXT NOT NULL REFERENCES ast_courses(id),resource_id TEXT NOT NULL,tool TEXT NOT NULL,PRIMARY KEY(course_id,resource_id))",
                "CREATE TABLE IF NOT EXISTS ast_lti_users (course_id TEXT NOT NULL REFERENCES ast_courses(id),external_user TEXT NOT NULL,account_id TEXT NOT NULL REFERENCES ps_accounts(id),PRIMARY KEY(course_id,external_user))"
            ]: self.sql(c,q)
    def course(self,cid):
        with self.conn() as c:
            r=self.sql(c,"SELECT * FROM ast_courses WHERE id=?",(cid,)).fetchone()
            if not r:return None
            r=dict(r);r["tools"]=json.loads(r["tools"]);return r
    def courses(self,mode="standalone"):
        with self.conn() as c:
            rows=self.sql(c,"SELECT * FROM ast_courses WHERE mode=? ORDER BY label",(mode,)).fetchall()
        return [{**dict(r),"tools":json.loads(r["tools"])} for r in rows]
    def create_course(self,label):
        label=label.strip()
        if not 1<=len(label)<=120:raise ValueError("Enter a course name (up to 120 characters).")
        cid="ast-"+uid();code="JOIN-"+secrets.token_urlsafe(18)
        with self.conn() as c:
            lock=self._write_lock(c)
            if self.sql(c,"SELECT id FROM ast_courses WHERE mode='standalone' AND label=?",(label,)).fetchone():
                raise ValueError("This course name already exists. Include a section or term.")
            self.sql(c,"INSERT INTO ast_courses VALUES (?,?,?,?,?)",(cid,label,"standalone","[]",now()))
            self.sql(c,"INSERT INTO ps_course_invites (course,code_hash,active,created,updated) VALUES (?,?,?,?,?)",(cid,code_hash(code),1,now(),now()))
        return cid,code
    def set_tools(self,cid,tools):
        chosen=[k for k in TOOLS if k in tools]
        with self.conn() as c:
            if self.sql(c,"UPDATE ast_courses SET tools=? WHERE id=?",(json.dumps(chosen),cid)).rowcount!=1:raise ValueError("Unknown course.")
    def register_standalone(self,name,email,password,code):
        self.check_standalone_invite(code)
        return self.register(name,email,password,code)
    def check_standalone_invite(self,code):
        if not isinstance(code,str) or len(code)>100:raise ValueError("Invalid enrollment code.")
        with self.conn() as c:
            r=self.sql(c,"SELECT a.id FROM ast_courses a JOIN ps_course_invites p ON p.course=a.id WHERE a.mode='standalone' AND p.active=1 AND p.code_hash=?",(code_hash(code),)).fetchone()
        if not r:raise ValueError("Invalid or closed enrollment code.")
    def course_students(self,cid):
        return [r for r in self.students() if r["course"]==cid]
    def link_tool(self,cid,rid):
        if not rid:return None
        with self.conn() as c:
            r=self.sql(c,"SELECT tool FROM ast_links WHERE course_id=? AND resource_id=?",(cid,rid)).fetchone()
            return r["tool"] if r and r["tool"] in TOOLS else None
    def bind_link(self,cid,rid,tool):
        if not rid or tool not in ("",*TOOLS):raise ValueError("Invalid Canvas link selection.")
        with self.conn() as c:
            self.sql(c,"INSERT INTO ast_links VALUES (?,?,?) ON CONFLICT(course_id,resource_id) DO UPDATE SET tool=excluded.tool",(cid,rid,tool))
    def accept_nonce(self,consumer,nonce,expires):
        with self.conn() as c:
            self.sql(c,"DELETE FROM ast_lti_nonce WHERE expires<?",(int(time.time()),))
            r=self.sql(c,"INSERT INTO ast_lti_nonce VALUES (?,?,?) ON CONFLICT(consumer,nonce) DO NOTHING",(consumer,nonce,expires))
            return r.rowcount==1
    def provision_lti(self,consumer,guid,context,resource,user,name,role,label):
        # IDs are namespaced by verified deployment + context. Never link by email.
        cid="lti-"+digest(json.dumps([consumer,guid,context],separators=(",",":")).encode())[:48]
        with self.conn() as c:
            lock=self._write_lock(c)
            if role=="instructor":
                self.sql(c,"INSERT INTO ast_courses VALUES (?,?,?,?,?) ON CONFLICT(id) DO NOTHING",(cid,label[:120] or "Canvas course","canvas","[]",now()))
                self.sql(c,"INSERT INTO ps_course_invites (course,code_hash,active,created,updated) VALUES (?,?,?,?,?) ON CONFLICT(course) DO NOTHING",(cid,digest(secrets.token_bytes(32)),0,now(),now()))
            course=self.sql(c,"SELECT id FROM ast_courses WHERE id=? AND mode='canvas'"+lock,(cid,)).fetchone()
            if not course:raise ValueError("The instructor must launch Academic Studio and configure this course first.")
            payload={"mode":"canvas","role":role,"course":cid,"resource":resource,"name":name,"expires":int(time.time())+8*3600}
            if role=="student":
                row=self.sql(c,"SELECT account_id FROM ast_lti_users WHERE course_id=? AND external_user=?",(cid,user)).fetchone()
                if row:aid=row["account_id"]
                else:
                    aid=uid()
                    # A randomly generated, non-login credential deliberately cannot be used for standalone login.
                    self.sql(c,"INSERT INTO ps_accounts (id,email,name,password_hash,created) VALUES (?,?,?,?,?)",(aid,"canvas-"+aid+"@identity.invalid",name[:120],secrets.token_hex(64),now()))
                    self._add_enrollment(c,aid,name[:120],cid)
                    self.sql(c,"INSERT INTO ast_lti_users VALUES (?,?,?)",(cid,user,aid))
                acct=self.sql(c,"SELECT auth_version FROM ps_accounts WHERE id=?",(aid,)).fetchone()
                student=self.sql(c,"SELECT s.id,s.active FROM ps_students s JOIN ps_enrollments e ON e.student_id=s.id WHERE e.account_id=? AND e.course=?",(aid,cid)).fetchone()
                if not student or not student["active"]:raise ValueError("Course access is disabled.")
                payload.update(aid=aid,auth_version=acct["auth_version"],sid=student["id"])
            ticket=secrets.token_urlsafe(32)
            self.sql(c,"DELETE FROM ast_tickets WHERE expires<?",(int(time.time()),))
            self.sql(c,"INSERT INTO ast_tickets VALUES (?,?,?)",(code_hash(ticket),json.dumps(payload),int(time.time())+90))
        return ticket
    def redeem(self,ticket):
        if not isinstance(ticket,str) or len(ticket)>100:return None
        with self.conn() as c:
            lock=self._write_lock(c)
            r=self.sql(c,"SELECT payload,expires FROM ast_tickets WHERE token_hash=?"+lock,(code_hash(ticket),)).fetchone()
            if not r:return None
            self.sql(c,"DELETE FROM ast_tickets WHERE token_hash=?",(code_hash(ticket),))
            return json.loads(r["payload"]) if r["expires"]>=time.time() else None
