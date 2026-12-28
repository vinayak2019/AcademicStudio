import json
from pathlib import Path
from unittest.mock import patch
from modules.report import references as ref, storage as db
from modules.report.pdf_export import make_pdf
import fitz
import pytest

def sources():
    return ref.format_import([
        {"id":"Zotero1","type":"article-journal","title":"Synthetic kinetics example","author":[{"family":"Smith","given":"Jane"}],"issued":{"date-parts":[[2022]]},"container-title":"Example Chemistry","volume":"12","issue":"2","page":"8-15"},
        {"id":"Zotero2","type":"book","title":"Example laboratory guide","author":[{"family":"Adams","given":"Chris"}],"issued":{"date-parts":[[2020]]},"publisher":"Example Press"},
    ])

def test_styles_and_multicite():
    a,b=sources()
    fields=[f'<p>Data from earlier experiments <span data-cite="{a["id"]}" data-instance="c-one">fake citation</span>.</p>',f'<p>Instruments <span data-cite="{b["id"]},{a["id"]}" data-instance="c-two">fake</span>.</p>']
    for style in ref.STYLES:
        out,preview,bib=ref.render(fields,{"style":style,"items":[a,b],"included":[]})
        assert "fake" not in "".join(out)
        assert len(bib)==2 and len(preview)==2
        if style=="apa":
            assert "Smith" in preview["c-one"] and "2022" in preview["c-one"] and "Adams" in bib[0]
        if style=="ieee":
            assert "[1]" in preview["c-one"] and "Smith" in bib[0]
    with pytest.raises(ValueError):
        ref.render(fields,{"style":"apa","items":[b],"included":[]})

def test_reference_storage_and_certification(tmp_path):
    e=db.engine("sqlite:///"+str(tmp_path/"test.db"))
    code=db.create_assignment(e,"Kinetics","CHEM 122","",[{"title":"Results","prompt":""}])
    rid,_=db.start_report(e,db.assignment(e,code),"Example Student")
    a,b=sources()
    content=[f'<p style="text-align: center">Observed reaction kinetics <font face="Georgia" size="4">in water</font> <span data-cite="{a["id"]}" data-instance="c-example">pending</span>.</p>']
    p={"session":"sample_session","seq":1,"revision":0,"content":content,"references":{"style":"apa","items":[a,b],"included":[b["id"]]}}
    def pdf(r,a):return make_pdf(r,a,"https://example.edu")
    first=db.save(e,rid,p,pdf)
    assert first["revision"]==1 and first["error"] is None
    assert "Smith" in first["citation_preview"]["c-example"]
    assert len(db.reference_state(e,rid)[1])==2
    assert db.save(e,rid,p,pdf)["bibliography"]==first["bibliography"]
    second=db.save(e,rid,dict(p,seq=2,revision=1,submit=True,references=dict(p["references"],style="ieee")),pdf)
    assert second["submitted"] and second["citation_preview"]["c-example"]=="[1]"
    r=db.report(e,rid);assert db.verify(e,r["verify_token"])["digest"]==r["digest"]
    with fitz.open(stream=r["pdf"],filetype="pdf") as doc:
        text=" ".join(page.get_text() for page in doc)
        assert "References" in text and "Synthetic kinetics example" in text and "Example laboratory guide" in text
    assert db.save(e,rid,dict(p,seq=3,revision=2),pdf)["error"]
    assert db.report(e,rid)["digest"]==r["digest"]

def test_zotero_read_only():
    class Response:
        headers={"Total-Results":"3"}
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,max_bytes):return json.dumps([{"type":"book","title":"Example book"}]).encode()
    with patch.object(ref,"build_opener") as mock:
        mock.return_value.open.return_value=Response()
        rows,total=ref.fetch_zotero("123456","ExampleKey12345",query="chemistry")
        req=mock.return_value.open.call_args.args[0]
        assert req.full_url.startswith("https://api.zotero.org/users/123456/items/top?")
        assert "ExampleKey12345" not in req.full_url
        assert req.get_header("Zotero-api-key")=="ExampleKey12345"
        assert rows[0]["title"]=="Example book" and total==3
    with pytest.raises(ValueError):ref.fetch_zotero("https://example.org","ExampleKey12345")
