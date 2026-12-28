"""Academic Studio: course authorization and shared identity, on the Presentation Store."""
from __future__ import annotations
import os, json, hashlib, secrets, time, hmac
from pathlib import Path
from modules.presentation.studio.store import Store, code_hash, now, normalize_email, password_hash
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
                "CREATE TABLE IF NOT EXISTS ast_faculty (account_id TEXT PRIMARY KEY REFERENCES ps_accounts(id),status TEXT NOT NULL CHECK(status IN ('pending','active','disabled')),created TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS ast_course_members (course_id TEXT NOT NULL REFERENCES ast_courses(id),account_id TEXT NOT NULL REFERENCES ast_faculty(account_id),role TEXT NOT NULL CHECK(role IN ('owner','co_instructor')),PRIMARY KEY(course_id,account_id))",
                "CREATE UNIQUE INDEX IF NOT EXISTS ast_one_owner ON ast_course_members(course_id) WHERE role='owner'",
                "CREATE TABLE IF NOT EXISTS ast_course_archive (course_id TEXT PRIMARY KEY REFERENCES ast_courses(id),archived INTEGER NOT NULL DEFAULT 0)",
                "CREATE TABLE IF NOT EXISTS ast_canvas_installs (course_id TEXT PRIMARY KEY REFERENCES ast_courses(id),consumer_key TEXT UNIQUE NOT NULL,secret_cipher TEXT NOT NULL,active INTEGER NOT NULL,canvas_guid TEXT,canvas_context TEXT,created TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS ast_templates (id TEXT PRIMARY KEY,author_id TEXT NOT NULL,author_name TEXT NOT NULL,tool TEXT NOT NULL,title TEXT NOT NULL,payload TEXT NOT NULL,created TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS ast_lti_users (course_id TEXT NOT NULL REFERENCES ast_courses(id),external_user TEXT NOT NULL,account_id TEXT NOT NULL REFERENCES ps_accounts(id),PRIMARY KEY(course_id,external_user))"
            ]: self.sql(c,q)
    def course(self,cid):
        with self.conn() as c:
            r=self.sql(c,"SELECT a.*,COALESCE(z.archived,0) AS archived FROM ast_courses a LEFT JOIN ast_course_archive z ON z.course_id=a.id WHERE a.id=?",(cid,)).fetchone()
            if not r:return None
            r=dict(r);r["tools"]=json.loads(r["tools"]);return r
    def courses(self,mode="standalone"):
        with self.conn() as c:
            rows=self.sql(c,"SELECT a.*,COALESCE(z.archived,0) AS archived FROM ast_courses a LEFT JOIN ast_course_archive z ON z.course_id=a.id WHERE a.mode=? ORDER BY a.label",(mode,)).fetchall()
        return [{**dict(r),"tools":json.loads(r["tools"])} for r in rows]
    def create_course(self,label,owner=None):
        label=label.strip()
        if not 1<=len(label)<=120:raise ValueError("Enter a course name (up to 120 characters).")
        cid="ast-"+uid();code="JOIN-"+secrets.token_urlsafe(18)
        with self.conn() as c:
            lock=self._write_lock(c)
            if owner and not self.sql(c,"SELECT account_id FROM ast_faculty WHERE account_id=? AND status='active'"+lock,(owner,)).fetchone():
                raise ValueError("An approved instructor account is required.")
            if owner and self.sql(c,"SELECT a.id FROM ast_courses a JOIN ast_course_members m ON a.id=m.course_id WHERE m.account_id=? AND m.role='owner' AND a.label=?",(owner,label)).fetchone():
                raise ValueError("You already own a course with this name. Include a section or term.")
            self.sql(c,"INSERT INTO ast_courses VALUES (?,?,?,?,?)",(cid,label,"standalone","[]",now()))
            self.sql(c,"INSERT INTO ps_course_invites (course,code_hash,active,created,updated) VALUES (?,?,?,?,?)",(cid,code_hash(code),1,now(),now()))
            if owner:self.sql(c,"INSERT INTO ast_course_members VALUES (?,?,?)",(cid,owner,"owner"))
        return cid,code
    def set_tools(self,cid,tools):
        chosen=[k for k in TOOLS if k in tools]
        with self.conn() as c:
            if self.sql(c,"UPDATE ast_courses SET tools=? WHERE id=?",(json.dumps(chosen),cid)).rowcount!=1:raise ValueError("Unknown course.")
    def _enrollment_invite(self,c,code,lock=""):
        cid=super()._enrollment_invite(c,code,lock)
        row=self.sql(c,"SELECT id FROM ast_courses WHERE id=? AND mode='standalone' AND NOT EXISTS (SELECT 1 FROM ast_course_archive z WHERE z.course_id=ast_courses.id AND z.archived=1)",(cid,)).fetchone()
        if not row:raise ValueError("Invalid or closed enrollment code.")
        return cid
    def register_standalone(self,name,email,password,code):
        self.check_standalone_invite(code)
        return self.register(name,email,password,code)
    def check_standalone_invite(self,code):
        if not isinstance(code,str) or len(code)>100:raise ValueError("Invalid enrollment code.")
        with self.conn() as c:
            r=self.sql(c,"SELECT a.id FROM ast_courses a JOIN ps_course_invites p ON p.course=a.id WHERE a.mode='standalone' AND p.active=1 AND p.code_hash=? AND NOT EXISTS (SELECT 1 FROM ast_course_archive z WHERE z.course_id=a.id AND z.archived=1)",(code_hash(code),)).fetchone()
        if not r:raise ValueError("Invalid or closed enrollment code.")
    def course_students(self,cid):
        with self.conn() as c:
            return [dict(r) for r in self.sql(c,"SELECT s.id,s.name,s.course,s.active,s.created,a.id AS account_id,a.email FROM ps_students s JOIN ps_enrollments e ON e.student_id=s.id JOIN ps_accounts a ON a.id=e.account_id WHERE s.course=? ORDER BY s.name",(cid,)).fetchall()]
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
        """Accept only a verified launch for an explicitly installed course."""
        if role not in ("instructor","student"):raise ValueError("Unsupported role.")
        with self.conn() as c:
            lock=self._write_lock(c)
            install=self.sql(c,"SELECT * FROM ast_canvas_installs WHERE consumer_key=? AND active=1"+lock,(consumer,)).fetchone()
            if not install:raise ValueError("This Canvas integration is disabled or unknown.")
            cid=install["course_id"]
            if self.sql(c,"SELECT course_id FROM ast_course_archive WHERE course_id=? AND archived=1",(cid,)).fetchone():raise ValueError("This course is archived.")
            if install["canvas_guid"] is None:
                if role!="instructor":raise ValueError("The instructor must launch first to connect the course.")
                self.sql(c,"UPDATE ast_canvas_installs SET canvas_guid=?,canvas_context=? WHERE course_id=?",(guid,context,cid))
            elif (install["canvas_guid"],install["canvas_context"])!=(guid,context):
                raise ValueError("These credentials belong to a different Canvas course.")
            payload={"mode":"canvas","role":role,"course":cid,"resource":resource,"name":name,"consumer":consumer,"expires":int(time.time())+8*3600}
            if role=="student":
                row=self.sql(c,"SELECT account_id FROM ast_lti_users WHERE course_id=? AND external_user=?",(cid,user)).fetchone()
                if row:aid=row["account_id"]
                else:
                    aid=uid()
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

    # Faculty identities reuse the same account table, password hashing and lockout.
    def register_faculty(self,name,email,password,code):
        required=str(setting("FACULTY_ACCESS_CODE","demo-faculty-code" if demo_mode() else ""))
        if len(required)<12 or not isinstance(code,str) or len(code)>256 or not hmac.compare_digest(code.encode(),required.encode()):
            raise ValueError("Instructor registration code is invalid or registration is disabled.")
        name=name.strip();email=normalize_email(email)
        if not name or len(name)>120 or email.endswith("@identity.invalid"):raise ValueError("Enter your name and a valid email address.")
        encoded=password_hash(password);aid=uid()
        with self.conn() as c:
            if self.sql(c,"INSERT INTO ps_accounts (id,email,name,password_hash,created) VALUES (?,?,?,?,?) ON CONFLICT(email) DO NOTHING",(aid,email,name,encoded,now())).rowcount!=1:
                raise ValueError("An account with that email already exists. Contact the administrator.")
            self.sql(c,"INSERT INTO ast_faculty VALUES (?,?,?)",(aid,"pending",now()))
        return aid
    def faculty(self,aid):
        with self.conn() as c:
            r=self.sql(c,"SELECT f.*,a.name,a.email FROM ast_faculty f JOIN ps_accounts a ON a.id=f.account_id WHERE f.account_id=?",(aid,)).fetchone()
            return dict(r) if r else None
    def faculty_list(self):
        with self.conn() as c:
            return [dict(r) for r in self.sql(c,"SELECT f.*,a.name,a.email FROM ast_faculty f JOIN ps_accounts a ON a.id=f.account_id ORDER BY f.status,a.name").fetchall()]
    def set_faculty_status(self,aid,status):
        if status not in ("active","disabled","pending"):raise ValueError("Invalid status.")
        with self.conn() as c:
            if self.sql(c,"UPDATE ast_faculty SET status=? WHERE account_id=?",(status,aid)).rowcount!=1:raise ValueError("Unknown instructor.")
            self.sql(c,"UPDATE ps_accounts SET auth_version=auth_version+1 WHERE id=?",(aid,))
    def account_by_email(self,email):
        with self.conn() as c:
            r=self.sql(c,"SELECT id,email,name FROM ps_accounts WHERE email=?",(normalize_email(email),)).fetchone()
            return dict(r) if r else None
    def faculty_session(self,p):
        row=self.faculty(p.get("aid"))
        return bool(row and row["status"]=="active" and self.account_session(p.get("aid"),p.get("auth_version")))
    def course_role(self,p,cid):
        if p.get("mode")=="admin" and p.get("role")=="instructor":return "admin"
        if p.get("mode")=="faculty" and self.faculty_session(p):
            with self.conn() as c:
                r=self.sql(c,"SELECT role FROM ast_course_members WHERE course_id=? AND account_id=?",(cid,p["aid"])).fetchone()
                return r["role"] if r else None
        if p.get("mode")=="canvas" and p.get("role")=="instructor" and p.get("course")==cid and self.canvas_session(p):return "canvas_instructor"
        return None
    def require_owner(self,p,cid):
        if self.course_role(p,cid) not in ("admin","owner"):raise ValueError("Only the course owner or platform administrator can do this.")
    def visible_courses(self,p,archived=False):
        mode=p.get("mode")
        if mode=="admin":q="SELECT a.*,COALESCE(z.archived,0) AS archived FROM ast_courses a LEFT JOIN ast_course_archive z ON z.course_id=a.id";args=()
        elif mode=="faculty" and self.faculty_session(p):
            q="SELECT a.*,COALESCE(z.archived,0) AS archived FROM ast_courses a JOIN ast_course_members m ON m.course_id=a.id LEFT JOIN ast_course_archive z ON z.course_id=a.id WHERE m.account_id=?";args=(p["aid"],)
        else:return []
        with self.conn() as c:
            rows=[dict(r) for r in self.sql(c,q+" ORDER BY a.label",args).fetchall()]
        return [{**r,"tools":json.loads(r["tools"])} for r in rows if bool(r["archived"])==bool(archived)]
    def members(self,cid):
        with self.conn() as c:
            return [dict(r) for r in self.sql(c,"SELECT m.account_id,m.role,a.name,a.email,f.status FROM ast_course_members m JOIN ast_faculty f ON f.account_id=m.account_id JOIN ps_accounts a ON a.id=m.account_id WHERE m.course_id=? ORDER BY m.role,a.name",(cid,)).fetchall()]
    def share_course(self,p,cid,aid):
        self.require_owner(p,cid)
        row=self.faculty(aid)
        if not row or row["status"]!="active":raise ValueError("An approved instructor is required.")
        with self.conn() as c:
            self.sql(c,"INSERT INTO ast_course_members VALUES (?,?,?) ON CONFLICT(course_id,account_id) DO NOTHING",(cid,aid,"co_instructor"))
    def remove_co_instructor(self,p,cid,aid):
        self.require_owner(p,cid)
        with self.conn() as c:self.sql(c,"DELETE FROM ast_course_members WHERE course_id=? AND account_id=? AND role='co_instructor'",(cid,aid))
    def assign_owner(self,p,cid,aid):
        if p.get("mode")!="admin":raise ValueError("Platform administrator required.")
        row=self.faculty(aid)
        if not row or row["status"]!="active":raise ValueError("An approved instructor is required.")
        with self.conn() as c:
            lock=self._write_lock(c)
            if not self.sql(c,"SELECT id FROM ast_courses WHERE id=?"+lock,(cid,)).fetchone():raise ValueError("Unknown course.")
            self.sql(c,"DELETE FROM ast_course_members WHERE course_id=? AND role='owner'",(cid,))
            self.sql(c,"INSERT INTO ast_course_members VALUES (?,?,?) ON CONFLICT(course_id,account_id) DO UPDATE SET role=excluded.role",(cid,aid,"owner"))
    def archive_course(self,p,cid,archived):
        self.require_owner(p,cid)
        with self.conn() as c:self.sql(c,"INSERT INTO ast_course_archive VALUES (?,?) ON CONFLICT(course_id) DO UPDATE SET archived=excluded.archived",(cid,int(bool(archived))))
    # Each Canvas installation receives a random per-course signing identity.
    def canvas_install(self,cid):
        with self.conn() as c:
            r=self.sql(c,"SELECT course_id,consumer_key,active,canvas_guid,canvas_context,created FROM ast_canvas_installs WHERE course_id=?",(cid,)).fetchone()
            return dict(r) if r else None
    def rotate_canvas(self,p,cid):
        self.require_owner(p,cid)
        if not self.course(cid) or self.course(cid)["archived"]:raise ValueError("Course is archived or unavailable.")
        cipher=lti_cipher()
        key="academic-"+secrets.token_urlsafe(24);secret=secrets.token_urlsafe(48)
        encrypted=cipher.encrypt(secret.encode()).decode()
        with self.conn() as c:
            self.sql(c,"INSERT INTO ast_canvas_installs (course_id,consumer_key,secret_cipher,active,created) VALUES (?,?,?,?,?) ON CONFLICT(course_id) DO UPDATE SET consumer_key=excluded.consumer_key,secret_cipher=excluded.secret_cipher,active=1,created=excluded.created",(cid,key,encrypted,1,now()))
        return key,secret
    def disable_canvas(self,p,cid):
        self.require_owner(p,cid)
        with self.conn() as c:self.sql(c,"UPDATE ast_canvas_installs SET active=0 WHERE course_id=?",(cid,))
    def canvas_secret(self,key):
        if not isinstance(key,str) or len(key)>128:return None
        with self.conn() as c:
            r=self.sql(c,"SELECT secret_cipher FROM ast_canvas_installs WHERE consumer_key=? AND active=1",(key,)).fetchone()
        if not r:return None
        return lti_cipher().decrypt(r["secret_cipher"].encode()).decode()
    def canvas_session(self,p):
        if p.get("mode")!="canvas" or int(p.get("expires",0))<time.time():return False
        c=self.course(p.get("course"));install=self.canvas_install(p.get("course"))
        return bool(c and not c["archived"] and install and install["active"] and install["canvas_guid"] and install["consumer_key"]==p.get("consumer"))
    def publish_template(self,p,cid,tool,title,payload):
        if self.course_role(p,cid) not in ("admin","owner","co_instructor") or self.course(cid)["archived"]:raise ValueError("Course access required.")
        if tool not in ("report","presentation") or not title.strip() or len(title)>180:raise ValueError("Invalid template.")
        data=json.dumps(payload)
        if len(data)>100000:raise ValueError("Template is too large.")
        with self.conn() as c:self.sql(c,"INSERT INTO ast_templates VALUES (?,?,?,?,?,?,?)",(uid(),p.get("aid","admin"),p.get("name","Administrator"),tool,title,data,now()))
    def templates(self):
        with self.conn() as c:return [dict(r) for r in self.sql(c,"SELECT * FROM ast_templates ORDER BY created DESC").fetchall()]
    def delete_template(self,p,tid):
        if p.get("mode") not in ("admin","faculty"):raise ValueError("Faculty access required.")
        with self.conn() as c:
            if p["mode"]=="admin":self.sql(c,"DELETE FROM ast_templates WHERE id=?",(tid,))
            else:self.sql(c,"DELETE FROM ast_templates WHERE id=? AND author_id=?",(tid,p.get("aid")))

def lti_cipher():
    from cryptography.fernet import Fernet
    key=str(setting("LTI_CREDENTIAL_KEY",""))
    try:return Fernet(key.encode())
    except Exception:raise ValueError("Set the same valid LTI_CREDENTIAL_KEY on the app and gateway.") from None
