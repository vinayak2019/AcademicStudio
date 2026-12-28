"""One Academic Studio entry point. Module routes are server-side authorized."""
import hmac, time, importlib
from urllib.parse import urlsplit
import streamlit as st
from academic_core import TOOLS, LEARNER_TOOLS, setting, demo_mode
from academic_session import store, principal, clear_module, signout, home, course_label
from faculty_ui import faculty_admin, archived_courses, course_management, canvas_panel, template_library

st.set_page_config(page_title="Academic Studio",page_icon="✦",layout="wide",initial_sidebar_state="collapsed")
st.markdown("""<style>
.block-container{max-width:1360px;padding-top:2rem}
[data-testid="stMetric"]{background:#f6f3fa;border:1px solid #e4ddee;border-radius:12px;padding:14px}
h1,h2,h3{letter-spacing:-.035em}
</style>""",unsafe_allow_html=True)
base=str(setting("PUBLIC_BASE_URL","http://localhost:8501" if demo_mode() else ""))
admin=str(setting("ADMIN_PASSWORD","demo-admin-only" if demo_mode() else ""))
if not demo_mode() and (len(admin)<16 or urlsplit(base).scheme!="https" or not urlsplit(base).netloc):
    st.error("Configure DATABASE_URL, HTTPS PUBLIC_BASE_URL and a strong ADMIN_PASSWORD.");st.stop()
try:db=store()
except Exception:
    st.error("Academic Studio could not connect to its database. Check configuration.");st.stop()

MODULES={"report":"modules.report.app","presentation":"modules.presentation.app","bubble":"modules.bubble.app"}
def module(which):
    importlib.import_module(MODULES[which]).main()
    st.stop()
# Public verification exposes certificate metadata, never student drafts or account access.
if "verify" in st.query_params:
    if not st.query_params.get("verify"):
        st.error("Invalid verification link.");st.stop()
    module("report" if st.query_params.get("studio")=="report" else "presentation")
if "lti_ticket" in st.query_params:
    ticket=st.query_params.get("lti_ticket");p=db.redeem(ticket)
    st.query_params.clear()
    st.session_state.clear()
    if not p:st.session_state.ac_launch_error="This Canvas launch expired or was already used. Open Academic Studio from your course again."
    else:
        st.session_state.ac_principal=p;st.session_state.ac_course=p["course"]
        st.session_state.ac_link_pending=True
    st.rerun()

def login_student(a):
    st.session_state.clear()
    st.session_state.ac_principal={"mode":"standalone","role":"student","aid":a["id"],"auth_version":a["auth_version"],"name":a["name"]}
    if a.get("sid"):
        en=next((r for r in db.account_students(a["id"]) if r["id"]==a["sid"]),None)
        if en and db.course(en["course"]):st.session_state.ac_course=en["course"]
    st.rerun()
p=principal()
if p and p.get("mode")=="canvas" and not db.canvas_session(p):signout()
if p and p.get("mode")=="faculty" and (not db.faculty_session(p) or int(p.get("expires",0))<time.time()):signout()
if p and p.get("mode")=="admin" and int(p.get("expires",0))<time.time():signout()
if p and p["role"]=="student" and not db.account_session(p.get("aid"),p.get("auth_version")):signout()
if not p:
    st.title("Academic Studio")
    st.caption("One workspace for coursework, scientific communication and assessment.")
    if st.session_state.get("ac_launch_error"):st.error(st.session_state.pop("ac_launch_error"))
    if demo_mode():st.info("Local testing mode · One SQLite database; do not use real student data.")
    a,b=st.columns([1.25,1])
    with a:
        t1,t2,t3=st.tabs(["Student sign in","Create account","Reset password"])
        with t1:
            with st.form("ac_student_login"):
                email=st.text_input("Email");pw=st.text_input("Password",type="password",max_chars=128)
                if st.form_submit_button("Open workspace",type="primary",use_container_width=True):
                    a=db.authenticate(email,pw)
                    if a and not a["email"].endswith("@identity.invalid") and not db.faculty(a["id"]):login_student(a)
                    else:st.error("Email/password not recognized or sign-in temporarily locked.")
        with t2:
            with st.form("ac_register"):
                name=st.text_input("Full name",max_chars=120);email=st.text_input("Email address",max_chars=254)
                code=st.text_input("Class enrollment code",type="password",max_chars=100)
                pw=st.text_input("Create password",type="password",max_chars=128,help="12–128 characters")
                conf=st.text_input("Confirm password",type="password",max_chars=128)
                if st.form_submit_button("Create account",type="primary",use_container_width=True):
                    try:
                        if pw!=conf:raise ValueError("Passwords do not match.")
                        if email.strip().lower().endswith("@identity.invalid"):raise ValueError("Use your own email address.")
                        login_student(db.register_standalone(name,email,pw,code))
                    except ValueError as ex:st.error(str(ex))
        with t3:
            with st.form("ac_reset"):
                email=st.text_input("Account email");code=st.text_input("Password reset code",type="password")
                pw=st.text_input("New password",type="password",max_chars=128)
                if st.form_submit_button("Reset password"):
                    try:
                        if email.strip().lower().endswith("@identity.invalid"):raise ValueError("Canvas users sign in through Canvas.")
                        db.reset_password(email,code,pw);st.success("Password changed. Sign in again.")
                    except ValueError as ex:st.error(str(ex))
    with b:
        st.subheader("Faculty and administrator")
        ft,fr,ad=st.tabs(["Instructor sign in","Register faculty","Administrator"])
        with ft:
            with st.form("ac_faculty_login"):
                email=st.text_input("Instructor email",max_chars=254);pw=st.text_input("Instructor account password",type="password",max_chars=128)
                if st.form_submit_button("Open instructor workspace",type="primary",use_container_width=True):
                    account=db.authenticate(email,pw);f=db.faculty(account["id"]) if account else None
                    if f and f["status"]=="active":
                        st.session_state.clear();st.session_state.ac_principal={"role":"instructor","mode":"faculty","aid":account["id"],"auth_version":account["auth_version"],"name":account["name"],"expires":int(time.time())+8*3600};st.rerun()
                    elif f and f["status"]=="pending":st.warning("Your faculty account is awaiting administrator approval.")
                    else:st.error("Instructor sign-in failed or the account is disabled.")
        with fr:
            with st.form("ac_faculty_register"):
                name=st.text_input("Faculty name",max_chars=120);email=st.text_input("Faculty email",max_chars=254)
                code=st.text_input("Faculty access code",type="password",max_chars=256)
                pw=st.text_input("Faculty password",type="password",max_chars=128);conf=st.text_input("Confirm faculty password",type="password",max_chars=128)
                if st.form_submit_button("Request instructor account",type="primary"):
                    try:
                        if pw!=conf:raise ValueError("Passwords do not match.")
                        db.register_faculty(name,email,pw,code)
                        st.success("Registration received. Ask the administrator to approve your account.")
                    except ValueError as ex:st.error(str(ex))
        with ad:
            with st.form("ac_admin_login"):
                pw=st.text_input("Administrator password",type="password",max_chars=256)
                if st.form_submit_button("Administrator sign in",use_container_width=True):
                    if hmac.compare_digest(pw.encode(),admin.encode()):
                        st.session_state.clear();st.session_state.ac_principal={"role":"instructor","mode":"admin","name":"Administrator","expires":int(time.time())+8*3600};st.rerun()
                    else:time.sleep(.8);st.error("Incorrect password.")
        st.info("Using Canvas? Launch Academic Studio from your configured Canvas course. No separate student login is required.")
    st.divider()
    for col,(name,desc) in zip(st.columns(3),[("Report Studio","Structured writing and verified lab reports"),("Presentation Studio","Slides, posters and scientific figures"),("BubbleSheet Studio","Scan grading and question-level insights")]):
        with col:
            with st.container(border=True):st.subheader(name);st.caption(desc)
    st.stop()

teacher=p["role"]=="instructor"
canvas=p["mode"]=="canvas"
if canvas:
    allowed=[p["course"]] if db.canvas_session(p) else []
    if not teacher:allowed=[r["course"] for r in db.account_students(p["aid"]) if r["active"] and r["course"] in allowed]
elif teacher:
    allowed=[c["id"] for c in db.visible_courses(p)]
else:
    allowed=[r["course"] for r in db.account_students(p["aid"]) if r["active"] and db.course(r["course"]) and db.course(r["course"])["mode"]=="standalone" and not db.course(r["course"])["archived"]]
if st.session_state.get("ac_course") not in allowed:
    st.session_state.ac_course=allowed[0] if allowed else None
    st.session_state.pop("ac_module",None);clear_module()
cid=st.session_state.get("ac_course");course=db.course(cid) if cid else None
enabled=set(course["tools"]) if course else set()
available=enabled if teacher else enabled&LEARNER_TOOLS
if st.session_state.pop("ac_link_pending",False) and not teacher and canvas:
    bound=db.link_tool(cid,p.get("resource"))
    if bound in available:st.session_state.ac_module=bound
which=st.session_state.get("ac_module")
if which:
    if which not in available:
        clear_module();st.session_state.pop("ac_module",None);st.warning("That studio is no longer available in this course.")
    else:
        # Editor screens provide the module's own save/leave action; avoid unsaved switching through the hub.
        if not (which=="presentation" and st.session_state.get("route")=="edit") and not (which=="report" and st.session_state.get("rid")):
            if st.button("← Academic Studio",key="ac_back"):home()
        module(which)

title,out=st.columns([6,1])
with title:st.title("Academic Studio");st.caption(("Canvas · " if canvas else "Administrator · " if p["mode"]=="admin" else "Instructor · " if teacher else "Student · ")+p["name"])
with out:
    if st.button("Sign out",key="ac_signout",use_container_width=True):signout()
if teacher and not canvas:
    faculty_admin(db,p)
    archived_courses(db,p)
    with st.expander("Create a course",expanded=not allowed):
        name=st.text_input("Course / section",key="ac_course_name",placeholder="CHEM 121 · Fall 2027")
        if st.button("Create course",type="primary",key="ac_create_course"):
            try:
                cid,code=db.create_course(name,p.get("aid") if p["mode"]=="faculty" else None);st.session_state.ac_course=cid
                st.session_state.ac_issued={"course":cid,"code":code};st.session_state.pop("ac_pick_course",None);st.rerun()
            except ValueError as ex:st.error(str(ex))
if not teacher and not canvas:
    with st.expander("Join another course",expanded=not allowed):
        with st.form("ac_join",clear_on_submit=True):
            code=st.text_input("Class code",type="password",max_chars=100)
            if st.form_submit_button("Join course"):
                try:
                    db.check_standalone_invite(code);sid=db.join_course(p["aid"],p["auth_version"],code)
                    st.session_state.ac_course=db.student(sid)["course"];st.session_state.pop("ac_pick_course",None);st.rerun()
                except ValueError as ex:st.error(str(ex))
if not allowed:st.info("No active courses yet.");st.stop()
if not canvas:
    if st.session_state.get("ac_pick_course") not in allowed:st.session_state.pop("ac_pick_course",None)
    selected=st.selectbox("Course workspace",allowed,index=allowed.index(cid),format_func=course_label,key="ac_pick_course")
    if selected!=cid:
        clear_module();st.session_state.ac_course=selected;st.session_state.pop("ac_module",None);st.rerun()
else:st.subheader(course["label"])
if teacher:
    if not canvas:
        course_management(db,p,cid)
        canvas_panel(db,p,cid)
        template_library(db,p,cid)
    with st.expander("Configure available tools",expanded=not enabled):
        with st.form("ac_tools_"+cid):
            choices=[]
            for k,name in TOOLS.items():
                if st.checkbox(name,value=k in enabled,key="ac_enable_"+cid+k):choices.append(k)
            st.caption("Report and Presentation can be assigned to students. BubbleSheet is instructor-only.")
            if st.form_submit_button("Save enabled tools",type="primary"):
                db.set_tools(cid,choices);st.rerun()
        if canvas and p.get("resource"):
            bound=db.link_tool(cid,p["resource"])
            opts=[""]+[t for t in TOOLS if t in enabled]
            with st.form("ac_link_"+cid+p["resource"]):
                selected=st.selectbox("Default studio for this Canvas link",opts,index=opts.index(bound) if bound in opts else 0,format_func=lambda t:TOOLS.get(t,"Academic Studio dashboard"))
                if st.form_submit_button("Save link preference"):
                    db.bind_link(cid,p["resource"],selected);st.success("Canvas link preference saved.")
    if not canvas:
        with st.expander("Enrollment and roster"):
            invite=next(r for r in db.invites() if r["course"]==cid)
            st.caption("Enrollment is "+("open" if invite["active"] else "closed")+".")
            if st.session_state.get("ac_issued",{}).get("course")==cid:
                st.code(st.session_state.ac_issued["code"],language=None)
                st.caption("Copy this shared class code before hiding it.")
                if st.button("Hide class code"):st.session_state.pop("ac_issued",None);st.rerun()
            a,b=st.columns(2)
            if a.button("Close registration" if invite["active"] else "Open registration"):
                db.set_invite_active(cid,not invite["active"]);st.rerun()
            if b.button("Rotate class code"):
                st.session_state.ac_issued={"course":cid,"code":db.rotate_invite(cid)};st.rerun()
            roster=db.course_students(cid)
            if roster:
                st.dataframe([{"Student":r["name"],"Email":("Canvas sign-in" if r["email"].endswith("@identity.invalid") else r["email"]),"Enrollment":"Active" if r["active"] else "Disabled"} for r in roster],hide_index=True)
                chosen=st.selectbox("Manage student",[r["id"] for r in roster],format_func=lambda s:next(r["name"]+" · "+("Canvas" if r["email"].endswith("@identity.invalid") else r["email"]) for r in roster if r["id"]==s))
                row=next(r for r in roster if r["id"]==chosen)
                a,b=st.columns(2)
                if a.button("Disable enrollment" if row["active"] else "Enable enrollment"):
                    db.set_student_active(chosen,not row["active"]);st.rerun()
                b.caption("Account recovery is handled by the platform administrator.")
    else:
        with st.expander("Canvas learners who have launched"):
            roster=db.course_students(cid);st.caption("This is the launched-user roster, not a complete Canvas roster sync.")
            if roster:
                st.dataframe([{"Student":r["name"],"Access":"Active" if r["active"] else "Disabled"} for r in roster],hide_index=True)
                selected=st.selectbox("Manage course enrollment",[r["id"] for r in roster],format_func=lambda sid:next(r["name"] for r in roster if r["id"]==sid),key="ac_canvas_enroll_"+cid)
                row=next(r for r in roster if r["id"]==selected)
                if st.button("Disable enrollment" if row["active"] else "Enable enrollment",key="ac_canvas_enroll_toggle_"+cid):
                    db.set_student_active(selected,not row["active"]);st.rerun()
descriptions={"report":"Create structured assignments, monitor writing activity and review QR-certified lab reports.","presentation":"Create posters and slide decks with editable scientific figures and verify submissions.","bubble":"Scan answer sheets, manage rosters, grade responses and explore question difficulty."}
st.subheader("Course tools")
if not available:st.info("No authoring tools enabled yet." if not teacher else "Enable the studios you want to use in this course.")
cols=st.columns(len(available) or 1)
for col,k in zip(cols,[k for k in TOOLS if k in available]):
    with col:
        with st.container(border=True):
            st.subheader(TOOLS[k]);st.write(descriptions[k])
            if st.button("Open "+TOOLS[k],type="primary",use_container_width=True,key="ac_open_"+k):
                clear_module();st.session_state.ac_module=k;st.rerun()
if canvas:st.caption("Canvas pilot: sign-in and course launch are integrated. Certified work is stored in Academic Studio; automatic Canvas file/grade passback is not enabled in this release.")
