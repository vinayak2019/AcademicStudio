"""Instructor/admin management screens; called only from the authorized hub."""
import json
import streamlit as st
from academic_core import setting,demo_mode,local_path,TOOLS
from academic_session import course_label
from lti_gateway import config,configuration_xml

def faculty_admin(db,p):
    if p.get("mode")!="admin":return
    with st.expander("Platform administration",expanded=True):
        st.subheader("Faculty accounts")
        rows=db.faculty_list()
        if not rows:st.info("Instructor registration requests appear here.")
        else:
            st.dataframe([{"Name":r["name"],"Email":r["email"],"Status":r["status"].title()} for r in rows],hide_index=True)
            aid=st.selectbox("Faculty account",[r["account_id"] for r in rows],format_func=lambda x:next(r["name"]+" · "+r["email"] for r in rows if r["account_id"]==x),key="ac_admin_faculty")
            selected=next(r for r in rows if r["account_id"]==aid)
            a,b=st.columns(2)
            if a.button("Approve / enable instructor",disabled=selected["status"]=="active",key="ac_approve"):
                db.set_faculty_status(aid,"active");st.rerun()
            if b.button("Disable instructor",disabled=selected["status"]=="disabled",key="ac_disable"):
                db.set_faculty_status(aid,"disabled");st.rerun()
        st.caption("Disabling a local faculty account ends its local sessions; Canvas launches are governed by each course installation. Disable a course's integration if necessary.")
        st.divider()
        st.subheader("Account recovery")
        st.caption("Only the administrator can reset shared accounts, because a password may grant access to multiple instructors' courses.")
        email=st.text_input("Account email for recovery",max_chars=254,key="ac_recovery_email")
        if st.button("Issue password reset code",key="ac_admin_reset"):
            try:
                row=db.account_by_email(email)
                if not row or row["email"].endswith("@identity.invalid"):raise ValueError("Account not found or uses Canvas sign-in.")
                st.session_state.ac_admin_reset_info={"email":row["email"],"token":db.issue_password_reset(row["id"])}
            except ValueError as ex:st.error(str(ex))
        if st.session_state.get("ac_admin_reset_info"):
            info=st.session_state.ac_admin_reset_info
            st.caption("Privately deliver this one-time code to "+info["email"])
            st.code(info["token"],language=None)
            if st.button("Hide recovery code",key="ac_hide_recovery"):st.session_state.pop("ac_admin_reset_info",None);st.rerun()

def archived_courses(db,p):
    if p.get("mode") not in ("admin","faculty"):return
    rows=db.visible_courses(p,archived=True)
    if not rows:return
    with st.expander("Archived courses"):
        for r in rows:
            a,b=st.columns([4,1]);a.write(r["label"])
            if db.course_role(p,r["id"]) in ("admin","owner") and b.button("Restore",key="ac_restore_"+r["id"]):
                db.archive_course(p,r["id"],False);st.rerun()

def course_management(db,p,cid):
    role=db.course_role(p,cid)
    if role not in ("admin","owner","co_instructor"):return
    with st.expander("Course ownership and sharing"):
        members=db.members(cid)
        if members:st.dataframe([{"Name":m["name"],"Email":m["email"],"Role":"Owner" if m["role"]=="owner" else "Co-instructor","Status":m["status"]} for m in members],hide_index=True)
        else:st.caption("This course is currently managed by the platform administrator.")
        if role in ("admin","owner"):
            # Exact email search avoids exposing a directory of all faculty profiles.
            email=st.text_input("Approved co-instructor email",key="ac_share_email_"+cid,max_chars=254)
            if st.button("Share course",key="ac_share_"+cid):
                try:
                    row=db.account_by_email(email)
                    if not row:raise ValueError("No approved instructor found.")
                    db.share_course(p,cid,row["id"]);st.success("Course shared.");st.rerun()
                except ValueError as ex:st.error(str(ex))
            co=[m for m in members if m["role"]=="co_instructor"]
            if co:
                aid=st.selectbox("Remove co-instructor",[m["account_id"] for m in co],format_func=lambda x:next(m["name"]+" · "+m["email"] for m in co if m["account_id"]==x),key="ac_revoke_select_"+cid)
                if st.button("Remove access",key="ac_revoke_"+cid):db.remove_co_instructor(p,cid,aid);st.rerun()
            if role=="admin":
                approved=[r for r in db.faculty_list() if r["status"]=="active"]
                if approved:
                    aid=st.selectbox("Assign / transfer course owner",[r["account_id"] for r in approved],format_func=lambda x:next(r["name"]+" · "+r["email"] for r in approved if r["account_id"]==x),key="ac_owner_sel_"+cid)
                    if st.button("Assign owner",key="ac_owner_"+cid):db.assign_owner(p,cid,aid);st.rerun()
            st.caption("Archiving removes the course from active workspaces and blocks Canvas launches. Records remain stored; owners or administrators can restore it.")
            confirmed=st.checkbox("Confirm archiving this course",key="ac_archive_confirm_"+cid)
            if st.button("Archive course",key="ac_archive_"+cid,disabled=not confirmed):
                db.archive_course(p,cid,True);st.session_state.pop("ac_module",None);st.session_state.pop("ac_pick_course",None);st.rerun()
        else:st.caption("Co-instructors can manage course tools and submissions. Only the owner can share, archive, or manage Canvas credentials.")

def canvas_panel(db,p,cid):
    if db.course_role(p,cid) not in ("admin","owner","co_instructor"):return
    with st.expander("Canvas LMS integration"):
        install=db.canvas_install(cid)
        if install and install["active"] and install["canvas_guid"]:st.success("Connected to Canvas · launches enabled")
        elif install and install["active"]:st.info("Awaiting the first instructor launch from Canvas.")
        elif install:st.warning("Canvas integration disabled.")
        else:st.caption("No Canvas installation yet.")
        if db.course_role(p,cid)=="co_instructor":st.caption("Ask the course owner to configure or rotate the credentials.");return
        try:
            launch,front=config()
        except ValueError:
            st.warning("Canvas gateway is not configured. The administrator must deploy the gateway and set LTI_LAUNCH_URL and LTI_CREDENTIAL_KEY on both services.")
            return
        st.caption("Install one course-level external app using these values. The first signed instructor launch connects this Academic Studio course to that Canvas course.")
        if install:
            st.text("Consumer key: "+install["consumer_key"])
            if install["canvas_guid"]:st.caption("This credential remains bound to its original Canvas course even after rotation. Create a new Academic Studio course for a different Canvas course.")
        issued=st.session_state.get("ac_canvas_issued",{})
        if issued.get("course")==cid and install and install["active"] and issued.get("key")==install["consumer_key"]:
            st.write("**Shared secret — copy now, keep private**")
            st.code(issued["secret"],language=None)
            if st.button("Hide Canvas secret",key="ac_canvas_hide_"+cid):st.session_state.pop("ac_canvas_issued",None);st.rerun()
        st.write("**Configuration URL**")
        st.code(launch.rsplit("/",1)[0]+"/config.xml",language=None)
        st.download_button("Download Canvas configuration XML",configuration_xml(launch),file_name="academic_studio_canvas.xml",mime="application/xml",key="ac_xml_"+cid)
        st.caption("Canvas: Course Settings → Apps → View App Configurations → + App. Select By URL (or Paste XML), name it Academic Studio, and enter the course consumer key and shared secret. Launch as instructor first; use a new tab if available. Legacy LTI 1.1 must be allowed by your institution.")
        if install:
            confirm=st.checkbox("I understand rotating or disabling credentials ends existing Canvas sessions and requires updating Canvas.",key="ac_canvas_confirm_"+cid)
            a,b=st.columns(2)
            if a.button("Rotate Canvas credentials",disabled=not confirm,key="ac_canvas_rotate_"+cid):
                key,secret=db.rotate_canvas(p,cid);st.session_state.ac_canvas_issued={"course":cid,"key":key,"secret":secret};st.rerun()
            if b.button("Disable Canvas",disabled=not confirm or not install["active"],key="ac_canvas_disable_"+cid):
                db.disable_canvas(p,cid);st.session_state.pop("ac_canvas_issued",None);st.rerun()
        elif st.button("Generate Canvas credentials",type="primary",key="ac_canvas_generate_"+cid):
            key,secret=db.rotate_canvas(p,cid);st.session_state.ac_canvas_issued={"course":cid,"key":key,"secret":secret};st.rerun()
        st.caption("Canvas sign-in and course links are supported. This version does not send native Canvas submissions or grades back automatically.")

@st.cache_resource
def report_engine(url):
    from modules.report.storage import engine
    return engine(url)

def template_library(db,p,cid):
    if db.course_role(p,cid) not in ("admin","owner","co_instructor"):return
    from modules.report import storage as report
    with st.expander("Faculty assignment templates"):
        st.caption("Share only reusable assignment instructions, section prompts, or presentation rules. Never publish student work, grading data, or confidential course information.")
        tools=db.course(cid)["tools"]
        tool=st.radio("Template type",["report","presentation"],format_func=lambda v:TOOLS[v],horizontal=True,key="ac_template_type_"+cid)
        if tool not in tools:st.info("Enable this studio before importing or sharing its templates.");return
        url="sqlite:///"+str(local_path("academic.sqlite3")) if demo_mode() else str(setting("DATABASE_URL",""))
        if tool=="report":
            e=report_engine(url)
            assignments=report.all_assignments(e,cid)
            choices={a["code"]:a for a in assignments}
        else:choices={a["id"]:a for a in db.assignments(cid) if a["course"]==cid}
        if choices:
            chosen=st.selectbox("Assignment to share",list(choices),format_func=lambda x:choices[x]["title"],key="ac_template_source_"+cid+tool)
            a=choices[chosen]
            publish=st.checkbox("I confirm this assignment template can be shared with approved faculty.",key="ac_template_confirm_"+cid+tool)
            if st.button("Publish shared template",disabled=not publish,key="ac_template_publish_"+cid+tool):
                payload={"instructions":a["instructions"],"sections":json.loads(a["sections"])} if tool=="report" else {"rules":a["rules"]}
                db.publish_template(p,cid,tool,a["title"],payload);st.success("Template published.");st.rerun()
        rows=[r for r in db.templates() if r["tool"]==tool]
        if not rows:st.info("No shared templates for this studio yet.");return
        selected=st.selectbox("Choose a shared template",[r["id"] for r in rows],format_func=lambda x:next(r["title"]+" · "+r["author_name"] for r in rows if r["id"]==x),key="ac_template_pick_"+cid+tool)
        r=next(r for r in rows if r["id"]==selected);payload=json.loads(r["payload"])
        title=st.text_input("New assignment name",value=r["title"],max_chars=180,key="ac_template_title_"+selected+cid)
        if st.button("Copy template into this course",key="ac_template_import_"+cid+tool,disabled=not title.strip()):
            if tool=="report":report.create_assignment(e,title,cid,payload["instructions"],payload["sections"])
            else:db.create_assignment(title,cid,payload["rules"])
            st.success("Assignment created in this course.")
        if p.get("mode")=="admin" or r["author_id"]==p.get("aid"):
            if st.button("Remove shared template",key="ac_template_delete_"+cid+tool):
                db.delete_template(p,r["id"]);st.rerun()
