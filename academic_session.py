import streamlit as st
from academic_core import get_store
@st.cache_resource
def store():return get_store()
def principal():
    return st.session_state.get("ac_principal",{})
def course_id():
    return st.session_state.get("ac_course")
def course_label(cid=None):
    c=store().course(cid or course_id())
    return c["label"] if c else str(cid or "Course")
def clear_module():
    for key in list(st.session_state):
        if not key.startswith("ac_"):st.session_state.pop(key,None)
def home():
    clear_module()
    st.session_state.pop("ac_module",None)
    st.rerun()
def signout():
    st.session_state.clear();st.rerun()
