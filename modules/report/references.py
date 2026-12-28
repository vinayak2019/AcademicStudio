"""Report-only bibliography metadata, CSL formatting, and opt-in Zotero read access.

No Zotero key is persisted. CSL formatting is performed locally on the server and
the stored report contains stable citation anchors, not pasted bibliography text.
"""
from __future__ import annotations
import hashlib
import html
import json
import re
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

import bleach
from bs4 import BeautifulSoup
from citeproc import CitationStylesStyle, CitationStylesBibliography, Citation, CitationItem, formatter
from citeproc.source.json import CiteProcJSON
from citeproc_styles import get_style_filepath

# Independent, in-text CSL styles distributed through citeproc-py-styles.
# Zotero and other citation managers use the same CSL style definitions.
STYLES={
    "american-chemical-society":"ACS — American Chemical Society",
    "apa":"APA 7th edition",
    "modern-language-association":"MLA 9th edition",
    "chicago-author-date":"Chicago — author–date",
    "ieee":"IEEE",
    "elsevier-vancouver":"Vancouver (Elsevier)",
    "nature":"Nature",
    "american-medical-association":"AMA",
    "harvard-cite-them-right":"Harvard — Cite Them Right",
    "royal-society-of-chemistry":"Royal Society of Chemistry",
    "american-society-for-microbiology":"American Society for Microbiology",
}
DEFAULT_STYLE="american-chemical-society"
MAX_ITEMS=150
MAX_JSON=750_000
REF_ID=re.compile(r"r-[a-z0-9_-]{1,80}\Z")
INSTANCE=re.compile(r"c-[a-z0-9_-]{1,80}\Z")
TEXT_FIELDS={"title","title-short","container-title","container-title-short","collection-title","publisher",
             "publisher-place","volume","issue","page","page-first","DOI","URL","ISBN","ISSN","edition",
             "number","genre","event-title","event-place","language","medium","version","archive","archive_location","chapter-number"}
NAME_FIELDS={"author","editor","translator","collection-editor","container-author"}
DATE_FIELDS={"issued","accessed","original-date"}
TYPES={"article","article-journal","article-magazine","article-newspaper","bill","book","broadcast",
       "chapter","classic","collection","dataset","document","entry","entry-dictionary","entry-encyclopedia",
       "event","figure","graphic","interview","legal_case","legislation","manuscript","map","motion_picture",
       "musical_score","pamphlet","paper-conference","patent","performance","periodical","personal_communication",
       "post","post-weblog","regulation","report","review","review-book","software","song","speech","standard",
       "thesis","treaty","webpage"}

def text(value,limit=600):
    # Bibliographic data is treated as plain text, even if the originating item contains markup.
    if not isinstance(value,(str,int,float)):return ""
    s=str(value)
    if len(s)>limit*4:s=s[:limit*4]
    return html.unescape(bleach.clean(s,tags=[],attributes={},strip=True)).strip()[:limit]

def empty_state():
    return {"style":DEFAULT_STYLE,"items":[],"included":[]}

def _normalize_item(raw,require_id=True):
    if not isinstance(raw,dict):raise ValueError("Reference records must be CSL JSON objects.")
    title=text(raw.get("title"),1000)
    if not title:raise ValueError("Each reference needs a title.")
    typ=raw.get("type","article-journal")
    if typ not in TYPES:typ="article"
    item={"type":typ,"title":title}
    for key in TEXT_FIELDS-{"title"}:
        v=text(raw.get(key),1200 if key=="URL" else 600)
        if v:item[key]=v
    for key in NAME_FIELDS:
        names=raw.get(key)
        if not isinstance(names,list):continue
        normalized=[]
        for name in names[:100]:
            if not isinstance(name,dict):continue
            n={k:text(name.get(k),180) for k in ("family","given","literal","non-dropping-particle","dropping-particle","suffix")}
            n={k:v for k,v in n.items() if v}
            if any(n.get(k) for k in ("literal","family","given")):normalized.append(n)
        if normalized:item[key]=normalized
    for key in DATE_FIELDS:
        value=raw.get(key)
        if not isinstance(value,dict):continue
        parts=[]
        if isinstance(value.get("date-parts"),list):
            for part in value["date-parts"][:2]:
                if not isinstance(part,list) or not part:continue
                try:p=[int(n) for n in part[:3]]
                except (TypeError,ValueError,OverflowError):continue
                if not (-5000<=p[0]<=9999) or len(p)>1 and not 1<=p[1]<=12 or len(p)>2 and not 1<=p[2]<=31:continue
                parts.append(p)
        if parts:item[key]={"date-parts":parts}
        elif text(value.get("literal"),100):item[key]={"literal":text(value.get("literal"),100)}
    if require_id:
        rid=str(raw.get("id",""))
        if not REF_ID.fullmatch(rid):raise ValueError("Invalid reference identifier.")
    else:
        rid="r-"+hashlib.sha256(json.dumps(item,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:32]
    item["id"]=rid
    return item

def format_import(data):
    """Convert Zotero export/API records to a bounded list of report-owned CSL records."""
    if isinstance(data,dict):data=data.get("items",[data] if "title" in data else None)
    if not isinstance(data,list):raise ValueError("Choose a Zotero CSL JSON export, not a PDF or a Zotero database file.")
    if len(data)>MAX_ITEMS:raise ValueError(f"Import up to {MAX_ITEMS} references at once. Export a smaller collection.")
    rows={}
    for item in data:
        # Skip non-bibliographic entries such as attachment/notes; do not copy file data.
        if not isinstance(item,dict) or not text(item.get("title"),1000):continue
        clean=_normalize_item(item,False);rows[clean["id"]]=clean
    if not rows:raise ValueError("No usable bibliographic entries were found.")
    result=list(rows.values())
    if len(json.dumps(result,ensure_ascii=False))>MAX_JSON:raise ValueError("The reference collection is too large for a report.")
    return result

def normalize_state(raw):
    if not isinstance(raw,dict):raise ValueError("Invalid reference data.")
    style=raw.get("style",DEFAULT_STYLE)
    if style not in STYLES:raise ValueError("Choose one of the supported CSL citation styles.")
    items=raw.get("items",[])
    if not isinstance(items,list) or len(items)>MAX_ITEMS:raise ValueError(f"Reports support up to {MAX_ITEMS} references.")
    if len(json.dumps(items,ensure_ascii=False))>MAX_JSON:raise ValueError("The reference collection is too large.")
    clean={}
    for item in items:
        obj=_normalize_item(item);clean[obj["id"]]=obj
    included=raw.get("included",[])
    if not isinstance(included,list) or any(not isinstance(k,str) for k in included):raise ValueError("Invalid bibliography selection.")
    return {"style":style,"items":list(clean.values()),"included":[k for k in dict.fromkeys(included) if k in clean]}

def _safe_csl_markup(value):
    # Only inert formatting tags may reach the browser or the PDF renderer.
    rendered=bleach.clean(str(value),tags=["i","b","em","strong","sup","sub","span"],attributes={},strip=True)
    # CSL's second-field alignment is a formatting layout; citeproc-py returns
    # its numbered label immediately followed by the text. Add the separating space.
    return re.sub(r"^(\(\d+\)|\[\d+\]|\d+\.)(?=\S)",r"\1 ",rendered)

def render(fields,state):
    """Render citations in document order, followed by a sorted CSL bibliography.

    Returns canonical HTML sections, formatting-only citation fragments keyed by
    stable instance IDs, and bibliography HTML, computed with one processor.
    """
    state=normalize_state(state)
    soups=[BeautifulSoup(field,"html.parser") for field in fields]
    refs={r["id"]:r for r in state["items"]}
    clusters=[]
    instances=set()
    for soup in soups:
        for span in soup.select("span[data-cite]"):
            keys=str(span.get("data-cite","")).split(",")
            instance=str(span.get("data-instance",""))
            if not keys or len(keys)>10 or any(k not in refs for k in keys) or len(set(keys))!=len(keys):
                raise ValueError("A citation links to a missing reference. Remove the citation or re-add the reference.")
            if not INSTANCE.fullmatch(instance) or instance in instances:
                raise ValueError("A citation anchor is invalid. Delete it and insert the citation again.")
            instances.add(instance)
            if span.find("span",attrs={"data-cite":True}):raise ValueError("Citations cannot be nested.")
            clusters.append((span,keys,instance))
            if len(clusters)>500:raise ValueError("A report can contain at most 500 citation groups.")
    included=set(state["included"])
    used=set(k for _,keys,_ in clusters for k in keys)
    if not (used|included):return [str(s) for s in soups],{},[]
    try:
        proc=CitationStylesBibliography(CitationStylesStyle(get_style_filepath(state["style"]),validate=False),
                                        CiteProcJSON([r for r in state["items"] if r["id"] in used|included]),formatter.html)
        registered=[]
        for span,keys,instance in clusters:
            cite=Citation([CitationItem(k) for k in keys]);proc.register(cite);registered.append((span,instance,cite))
        for rid in state["included"]:
            if rid not in used:proc.register(Citation([CitationItem(rid)]))
        proc.sort()
        preview={}
        for span,instance,cite in registered:
            output=_safe_csl_markup(proc.cite(cite,lambda _:"[missing reference]"))
            span.clear()
            fragment=BeautifulSoup(output,"html.parser")
            for child in list(fragment.contents):span.append(child.extract())
            preview[instance]=output
        bib=[_safe_csl_markup(entry) for entry in proc.bibliography()]
        return [str(s) for s in soups],preview,bib
    except Exception:
        raise ValueError("The selected CSL style could not format these reference records. Check the metadata or try another style.") from None

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def fetch_zotero(user_id,api_key,collection="",query=""):
    """One read-only request to a fixed HTTPS host; keys are never logged or returned."""
    user_id=str(user_id).strip();api_key=str(api_key).strip();collection=str(collection).strip().upper()
    if not re.fullmatch(r"[0-9]{1,12}",user_id):raise ValueError("Enter the numeric Zotero user ID from your Zotero API settings.")
    if not re.fullmatch(r"[A-Za-z0-9]{8,128}",api_key):raise ValueError("Enter a dedicated read-only Zotero API key.")
    if collection and not re.fullmatch(r"[A-Z0-9]{8}",collection):raise ValueError("A Zotero collection key has eight letters or digits.")
    path="/users/"+user_id+("/collections/"+collection if collection else "")+"/items/top"
    params={"format":"csljson","limit":100}
    if query.strip():params["q"]=query.strip()[:160]
    # No API key in the URL, no redirect forwarding, no user-supplied destination.
    req=Request("https://api.zotero.org"+path+"?"+urlencode(params),headers={"Zotero-API-Key":api_key,"Zotero-API-Version":"3","Accept":"application/json"})
    try:
        with build_opener(_NoRedirect()).open(req,timeout=12) as response:
            raw=response.read(2_000_001)
            total=int(response.headers.get("Total-Results","0"))
        if len(raw)>2_000_000:raise ValueError("Zotero returned too many records. Search or select a smaller collection.")
        data=json.loads(raw)
        if data==[] or isinstance(data,dict) and data.get("items")==[]:return [],total
        rows=format_import(data)
        return rows,total
    except HTTPError as exc:
        if exc.code in (401,403):raise ValueError("Zotero rejected the key or library permissions. Check your user ID and read-only key.") from None
        if exc.code==429:raise ValueError("Zotero is rate-limiting requests. Please retry later.") from None
        if exc.code==404:raise ValueError("Zotero could not find the library or collection.") from None
        raise ValueError("Zotero could not return your library. Try exporting CSL JSON instead.") from None
    except (URLError,TimeoutError,OSError,json.JSONDecodeError):raise ValueError("The Zotero library could not be reached. You can import a CSL JSON export instead.") from None
