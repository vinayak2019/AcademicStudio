def main():
    import json, hmac, csv, io, hashlib, uuid
    from academic_session import store,principal,course_id,course_label,home
    from academic_core import setting,demo_mode,local_path
    from pathlib import Path
    import streamlit as st
    import streamlit.components.v1 as components
    from modules.report import storage as db
    from modules.report import references as ref
    from modules.report.pdf_export import make_pdf
    from bs4 import BeautifulSoup
    from modules.report.media import image_bytes

    st.markdown("""<style>
    .block-container{max-width:1500px;padding-top:2rem;padding-bottom:3rem}
    [data-testid="stHeader"]{background:transparent}
    h1,h2,h3{letter-spacing:-.025em}
    div[data-testid="stMetric"]{background:white;border:1px solid #dce2ee;border-radius:12px;padding:14px}
    </style>""",unsafe_allow_html=True)
    base=str(setting("PUBLIC_BASE_URL","http://localhost:8501" if demo_mode() else ""))
    url="sqlite:///"+str(local_path("academic.sqlite3")) if demo_mode() else str(setting("DATABASE_URL",""))
    @st.cache_resource
    def connection(url):return db.engine(url)
    try:e=connection(url)
    except Exception:
        st.error("Could not connect to the report database. Contact the instructor.");st.stop()
    editor=components.declare_component("report_editor",path=str(Path(__file__).parent/"editor"))
    def pdf_factory(r,a):return make_pdf(r,{**a,"course":course_label(a["course"])},base)
    def logout():
        for key in ["rid","ack","last_payload","report_zotero_import"]:st.session_state.pop(key,None)
        st.rerun()
    def download(r,label="Download original PDF"):
        st.download_button(label,r["pdf"],file_name=r["id"]+".pdf",mime="application/pdf",key="pdf_"+r["id"])
    def results(r):
        a=db.assignment(e,r["assignment"]);m=db.metrics(r)
        st.success("Final report submitted. This copy cannot be edited.")
        st.title(a["title"]);st.write(r["student"]);st.caption(f'{r["id"]}  •  {db.timestamp(r["submitted"])}')
        cols=st.columns(3);cols[0].metric("Total elapsed",db.duration(m["elapsed"]));cols[1].metric("Page visible (observed)",db.duration(m["visible"]));cols[2].metric("Tab hidden events",m["tab_switches"])
        download(r);st.caption("The footer QR verifies the stored certificate; only authorized users can download the original.")
        st.code(r["digest"],language=None);st.caption("SHA-256 fingerprint of the stored PDF.")
    verify_token=st.query_params.get("verify")
    if verify_token:
        st.caption("REPORT STUDIO / VERIFICATION")
        r=db.verify(e,verify_token)
        if not r:st.error("This submission link is invalid or unavailable.")
        else:
            st.success("Verified stored original")
            a=db.assignment(e,r["assignment"]);st.title(a["title"]);st.write(r["student"]);st.caption(f'{r["id"]}  •  Submitted {db.timestamp(r["submitted"])}')
            st.code(r["digest"],language=None);st.caption("SHA-256 fingerprint • Compare with the original document.")
            f=st.file_uploader("Verify exact PDF bytes",type=["pdf"])
            if f:st.success("Exact match to the stored original.") if hmac.compare_digest(hashlib.sha256(f.getvalue()).hexdigest(),r["digest"]) else st.error("PDF does not match the stored original.")
        if st.button("Go to Academic Studio"):st.query_params.clear();st.rerun()
        st.stop()

    ctx=principal()
    if not ctx or not course_id():st.error("Open Report Studio through Academic Studio.");st.stop()
    teacher=ctx["role"]=="instructor"
    sid=None
    if not teacher:
        student=next((r for r in store().account_students(ctx["aid"]) if r["active"] and r["course"]==course_id()),None)
        if not student:home()
        sid=student["id"]
    st.caption("REPORT STUDIO")
    if not teacher and st.session_state.get("rid"):
        r=db.get_owned_report(e,st.session_state.rid,sid)
        if not r or db.assignment(e,r["assignment"])["course"]!=course_id():logout()
        if r["submitted"]:
            results(r)
            if st.button("Return to home"):logout()
            st.stop()
        a=db.assignment(e,r["assignment"])
        if not a["is_open"]:st.warning("This assignment is closed; you can save a draft, but final submission is disabled.")
        st.caption("Clipboard actions in the editor are blocked and logged. Tab visibility, focus and approximate writing-session times are recorded. No other sites or screen content are collected.")
        with st.expander("Connect Zotero online library (optional)"):
            st.write("Import metadata from your personal Zotero library. Alternatively, export selected items from Zotero as CSL JSON and import the file in the editor's References tab.")
            st.markdown("Find your numeric user ID and create a read-only personal API key at [Zotero API settings](https://www.zotero.org/settings/keys). The key is used only for this request and is not saved in the database.")
            with st.form("zotero_connect",clear_on_submit=True):
                user_id=st.text_input("Zotero user ID",max_chars=20)
                api_key=st.text_input("Read-only Zotero API key",type="password",max_chars=128)
                query=st.text_input("Search your library (optional)",max_chars=200)
                fetch=st.form_submit_button("Import from Zotero")
            if fetch:
                with st.spinner("Retrieving reference metadata…"):
                    try:
                        items,total=ref.fetch_zotero(user_id,api_key,query=query)
                        if items:
                            st.session_state.report_zotero_import={"report_id":r["id"],"id":uuid.uuid4().hex,"items":items}
                            st.success(f"{len(items)} references retrieved. Open References in the editor to use them.")
                            if total>len(items):st.info("More results are available. Search for specific titles or authors to import additional items.")
                        else:st.info("No matching references found. Try a different search.")
                    except ValueError as exc:st.error(str(exc))
                    except Exception:st.error("Could not connect to Zotero. Try importing a CSL JSON file instead.")
        refs,bibliography=db.reference_state(e,r["id"])
        batch=st.session_state.get("report_zotero_import",{})
        if batch.get("report_id")!=r["id"]:batch={}
        ack=st.session_state.get("ack",{})
        payload=editor(sections=json.loads(a["sections"]),content=json.loads(r["content"]),revision=r["revision"],started=r["start"],
                       title=a["title"],course=course_label(),student=r["student"],instructions=a["instructions"],
                       references=refs,bibliography=bibliography,styles=ref.STYLES,import_batch=batch,ack=ack,key="editor-"+r["id"],default=None)
        if isinstance(payload,dict):
            key=(payload.get("session"),payload.get("seq"))
            if st.session_state.get("last_payload")!=key:
                try:
                    st.session_state.ack=db.save(e,r["id"],payload,pdf_factory)
                    st.session_state.last_payload=key
                except Exception:
                    st.session_state.ack={"error":"Database or PDF save failed. Keep this tab open and contact your instructor."}
                    st.session_state.last_payload=key
                st.rerun()
        st.caption("Use Insert for figures and editable tables, References for citations, and View for fullscreen. Save your draft before leaving.")
        if st.button("Leave report (save first)",key="leave"):logout()
        st.stop()

    st.title("Report Studio")
    st.write("Write structured reports, save your progress, and submit a verifiable PDF.")
    if not teacher:
        st.caption(course_label()+" · "+student["name"])
        assignments=db.all_assignments(e,course_id())
        if not assignments:st.info("Your instructor has not created a report assignment yet.")
        drafts=db.owned_report_summaries(e,sid,course_id())
        for a in assignments:
            old=drafts.get(a["code"])
            with st.container(border=True):
                st.subheader(a["title"])
                st.caption("Submitted" if old and old["submitted"] else "Draft" if old else "Open" if a["is_open"] else "Closed")
                if old:
                    if st.button("View submitted report" if old["submitted"] else "Resume report",key="report_"+a["code"]):
                        st.session_state.rid=old["id"];st.rerun()
                elif a["is_open"]:
                    consent=st.checkbox("I understand that editor activity and clipboard attempts are recorded.",key="notice_"+a["code"])
                    if st.button("Start report",key="report_"+a["code"],disabled=not consent):
                        st.session_state.rid=db.open_owned_report(e,a,student["name"],sid);st.rerun()
        st.stop()

    st.subheader("Instructor workspace")
    st.caption(course_label())
    view=st.radio("Report workspace",["Assignments","Create assignment"],horizontal=True,key="report_view",label_visibility="collapsed")
    if view=="Create assignment":
        defaults=[
            ("Purpose","Explain the goal of this experiment in your own words."),
            ("Methods","Describe what you did and identify the variables."),
            ("Results","Present observations and calculations. Include units."),
            ("Discussion","Interpret the results and explain sources of uncertainty."),
            ("Conclusion","Summarize the main finding and whether it supports your prediction.")]
        if "report_section_ids" not in st.session_state:
            st.session_state.report_section_ids=[uuid.uuid4().hex for _ in defaults]
            st.session_state.report_section_drafts={sid:{"title":t,"prompt":p} for sid,(t,p) in zip(st.session_state.report_section_ids,defaults)}
        section_ids=st.session_state.report_section_ids
        drafts=st.session_state.report_section_drafts
        with st.form("create_report_assignment"):
            st.subheader("New report assignment")
            title=st.text_input("Report title",max_chars=180,placeholder="Calorimetry lab report",key="report_create_title")
            instructions=st.text_area("General instructions",max_chars=10000,key="report_create_instructions")
            st.markdown("**Report sections**")
            st.caption("Build a structured document. Students will type under these headings; a References section is included automatically.")
            action=None
            for i,sid in enumerate(section_ids):
                with st.container(border=True):
                    c1,c2,c3,c4=st.columns([5,1,1,1])
                    text_title=c1.text_input(f"Section {i+1} title",value=drafts[sid]["title"],key="report_section_title_"+sid,max_chars=160)
                    if c2.form_submit_button("↑",key="up_"+sid,disabled=i==0,help="Move section up"):action=("up",sid)
                    if c3.form_submit_button("↓",key="down_"+sid,disabled=i==len(section_ids)-1,help="Move section down"):action=("down",sid)
                    if c4.form_submit_button("Remove",key="remove_"+sid,disabled=len(section_ids)==1):action=("remove",sid)
                    prompt=st.text_area(f"Section {i+1} guiding prompt",value=drafts[sid]["prompt"],max_chars=2500,height=80,key="report_section_prompt_"+sid)
                    drafts[sid]={"title":text_title,"prompt":prompt}
            if st.form_submit_button("Add section",disabled=len(section_ids)>=30):action=("add",None)
            create=st.form_submit_button("Create assignment",type="primary")
        if action:
            op,sid=action
            if op=="add":
                sid=uuid.uuid4().hex;section_ids.append(sid);drafts[sid]={"title":"","prompt":""}
            elif op=="remove":
                section_ids.remove(sid);drafts.pop(sid,None)
            else:
                i=section_ids.index(sid);j=i+(-1 if op=="up" else 1)
                if 0<=j<len(section_ids):section_ids[i],section_ids[j]=section_ids[j],section_ids[i]
            st.rerun()
        if create:
            st.session_state.pop("report_created",None)
            sections=[{"title":drafts[sid]["title"].strip(),"prompt":drafts[sid]["prompt"].strip()} for sid in section_ids]
            if not title.strip() or not 1<=len(sections)<=30 or not all(s["title"] for s in sections):
                st.error("Enter a report title and a title for every section.")
            else:
                try:
                    with st.spinner("Creating assignment…"):
                        code=db.create_assignment(e,title.strip(),course_id(),instructions,sections)
                    st.session_state.report_created={"title":title.strip(),"code":code,"course":course_id()}
                except Exception:st.error("Assignment could not be created. Please try again.")
        created=st.session_state.get("report_created",{})
        if created.get("course")==course_id():
            st.success(f'Assignment "{created["title"]}" created successfully. Students can open it from their course workspace.')
            st.button("View assignments",on_click=lambda:st.session_state.update(report_view="Assignments"))
    else:
        assignments=db.all_assignments(e,course_id())
        if not assignments:st.info("Create an assignment first.")
        else:
            chosen=st.selectbox("Select assignment",assignments,format_func=lambda x:x["title"])
            st.caption("Open for submissions" if chosen["is_open"] else "Closed to submissions")
            if st.button("Close assignment" if chosen["is_open"] else "Reopen assignment"):
                db.toggle(e,chosen["code"],not chosen["is_open"]);st.rerun()
            rows=db.list_report_summaries(e,chosen["code"])
            cols=st.columns(3);cols[0].metric("Reports started",len(rows));cols[1].metric("Submitted",sum(bool(r["submitted"]) for r in rows));cols[2].metric("Drafts",sum(not r["submitted"] for r in rows))
            summary=[]
            for r in rows:
                m=db.metrics(r);summary.append({"Report":r["id"],"Student":r["student"],"Status":"Submitted" if r["submitted"] else "Draft","Started (UTC)":db.timestamp(r["start"]),"Submitted (UTC)":db.timestamp(r["submitted"]) if r["submitted"] else "","Elapsed seconds":m["elapsed"],"Visible seconds":m["visible"],"Hidden seconds":m["hidden"],"Unobserved seconds":m["unobserved"],"Tab hidden events":m["tab_switches"],"Blocked actions":m["clipboard"]})
            if rows:
                st.dataframe(summary,use_container_width=True,hide_index=True)
                f=io.StringIO();w=csv.DictWriter(f,fieldnames=list(summary[0]));w.writeheader()
                # Protect spreadsheet users from formula injection in student names.
                for row in summary:w.writerow({k:("'"+v if isinstance(v,str) and v.startswith(("=","+","-","@","\t","\r")) else v) for k,v in row.items()})
                st.download_button("Export activity summary CSV",f.getvalue(),"report_activity.csv","text/csv")
                selected_summary=st.selectbox("Inspect report",rows,format_func=lambda x:x["student"]+" · "+x["id"])
                selected=db.report(e,selected_summary["id"])
                if selected["submitted"]:
                    download(selected);st.caption("Submitted "+db.timestamp(selected["submitted"]))
                else:st.caption("Draft, last saved "+db.timestamp(selected["updated"]))
                with st.expander("Report content"):
                    numbers={"figure":0,"table":0}
                    for s,h in zip(json.loads(chosen["sections"]),json.loads(selected["content"])):
                        st.subheader(s["title"])
                        soup=BeautifulSoup(h,"html.parser")
                        # Safe plain text plus a readable, numbered media preview.
                        for fig in soup.find_all("figure"):
                            table=fig.find("table"); img=fig.find("img"); cap=fig.find("figcaption")
                            caption=cap.get_text(" ",strip=True) if cap else ""
                            key="table" if table else "figure";numbers[key]+=1
                            label=f"{key.title()} {numbers[key]}. {caption}"
                            if table:
                                st.caption(label)
                                rows=[[cell.get_text(" ",strip=True) for cell in tr.find_all(["th","td"],recursive=False)] for tr in table.find_all("tr")]
                                if rows:st.dataframe(rows,use_container_width=True,hide_index=True)
                            elif img:
                                try:st.image(image_bytes(img.get("src")),caption=label)
                                except ValueError:st.warning("This figure is unavailable.")
                            fig.replace_with(f"[{label}]")
                        st.text(soup.get_text(" ",strip=True) or "(Blank)")
                    refs,bibliography=db.reference_state(e,selected["id"])
                    st.subheader("References")
                    st.caption(ref.STYLES.get(refs.get("style"),"Citation style"))
                    if not bibliography:st.caption("No references included.")
                    for entry in bibliography:st.text(BeautifulSoup(entry,"html.parser").get_text(" ",strip=True))
                log=json.loads(selected["events"])
                with st.expander("Activity event log"):
                    st.caption("Browser events are approximate and may have benign causes. Client timestamps are not independently verified.")
                    st.dataframe(log,use_container_width=True,hide_index=True)
                    st.download_button("Download event log JSON",json.dumps(log,indent=2),selected["id"]+"_events.json","application/json")
