import os,tempfile,time,unittest
from unittest.mock import patch
from urllib.parse import urlsplit,parse_qs
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from academic_core import AcademicStore
import lti_gateway as gateway

class MultiFacultyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.env=patch.dict(os.environ,{"FACULTY_ACCESS_CODE":"test-faculty-code","LTI_CREDENTIAL_KEY":Fernet.generate_key().decode(),"LTI_LAUNCH_URL":"https://gateway.example.edu/lti/launch","PUBLIC_BASE_URL":"https://academic.example.edu"})
        self.env.start();self.addCleanup(self.env.stop);self.addCleanup(self.temp.cleanup)
        self.db=AcademicStore(demo_path=self.temp.name+"/one.sqlite");self.db.init()
        self.admin={"mode":"admin","role":"instructor","name":"Administrator"}
        self.a=self.faculty("Alice","a@example.edu")
        self.b=self.faculty("Bob","b@example.edu")
        self.c,self.code=self.db.create_course("CHEM 121",self.a["aid"])
        self.d,self.code_b=self.db.create_course("CHEM 121",self.b["aid"])
        self.db.set_tools(self.c,["report","presentation","bubble"])
        self.db.set_tools(self.d,["presentation"])
    def faculty(self,name,email):
        aid=self.db.register_faculty(name,email,"a testing password","test-faculty-code")
        self.assertEqual(self.db.faculty(aid)["status"],"pending")
        self.db.set_faculty_status(aid,"active")
        a=self.db.authenticate(email,"a testing password")
        return {"mode":"faculty","role":"instructor","aid":aid,"auth_version":a["auth_version"],"name":name,"expires":int(time.time())+1000}
    def test_faculty_scope_and_sharing(self):
        self.assertEqual([r["id"] for r in self.db.visible_courses(self.a)],[self.c])
        self.assertIsNone(self.db.course_role(self.a,self.d))
        with self.assertRaises(ValueError):self.db.share_course(self.a,self.d,self.a["aid"])
        with self.assertRaises(ValueError):self.db.rotate_canvas(self.a,self.d)
        with self.assertRaises(ValueError):self.db.archive_course(self.a,self.d,True)
        self.db.share_course(self.b,self.d,self.a["aid"])
        self.assertEqual(self.db.course_role(self.a,self.d),"co_instructor")
        with self.assertRaises(ValueError):self.db.rotate_canvas(self.a,self.d)
        self.db.remove_co_instructor(self.b,self.d,self.a["aid"])
        self.assertIsNone(self.db.course_role(self.a,self.d))
        self.db.archive_course(self.a,self.c,True)
        self.assertEqual(self.db.visible_courses(self.a),[])
        self.assertEqual(self.db.visible_courses(self.a,True)[0]["id"],self.c)
        with self.assertRaises(ValueError):self.db.register_standalone("Learner","learner@example.edu","some password",self.code)
        self.db.archive_course(self.a,self.c,False)
        self.assertEqual(self.db.visible_courses(self.a)[0]["id"],self.c)
        self.db.set_faculty_status(self.a["aid"],"disabled")
        self.assertFalse(self.db.faculty_session(self.a))
        self.assertEqual(self.db.visible_courses(self.a),[])
        with self.assertRaises(ValueError):self.db.create_course("Other",self.a["aid"])
        self.db.set_faculty_status(self.a["aid"],"active")
        self.assertFalse(self.db.faculty_session(self.a)) # old auth version remains revoked
    def test_invalid_faculty_registration(self):
        with self.assertRaises(ValueError):self.db.register_faculty("Wrong","wrong@example.edu","some password","wrong")
        aid=self.db.register_faculty("Pending","pending@example.edu","some password","test-faculty-code")
        self.assertEqual(self.db.faculty(aid)["status"],"pending")
        self.assertFalse(self.db.faculty_session({"aid":aid,"auth_version":0}))
    def test_template_permission(self):
        with self.assertRaises(ValueError):self.db.publish_template(self.a,self.d,"report","Other",{})
        self.db.publish_template(self.a,self.c,"report","Lab",{"instructions":"Record measurements","sections":[]})
        r=self.db.templates()[0]
        self.db.delete_template(self.b,r["id"])
        self.assertEqual(len(self.db.templates()),1)
        self.db.delete_template(self.a,r["id"])
        self.assertEqual(self.db.templates(),[])
    def test_canvas_gateway_per_course(self):
        key,secret=self.db.rotate_canvas(self.a,self.c)
        key_b,secret_b=self.db.rotate_canvas(self.b,self.d)
        self.assertNotEqual(key,key_b);self.assertNotEqual(secret,secret_b)
        with self.db.conn() as c:
            cipher=self.db.sql(c,"SELECT secret_cipher FROM ast_canvas_installs WHERE course_id=?",(self.c,)).fetchone()["secret_cipher"]
            self.assertNotEqual(cipher,secret)
        with patch.object(gateway,"db",return_value=self.db):
            client=TestClient(gateway.app,follow_redirects=False)
            xml=client.get("/lti/config.xml")
            self.assertEqual(xml.status_code,200);self.assertNotIn(secret,xml.text);self.assertNotIn(key,xml.text)
            counter=0
            def launch(k,s,ctx="ctx-A",role="Instructor",user="teacher",guid="canvas-college",reuse=False,tamper=False):
                nonlocal counter
                if not reuse:counter+=1
                params={"oauth_consumer_key":k,"oauth_signature_method":"HMAC-SHA1","oauth_timestamp":str(int(time.time())),"oauth_nonce":"nonce-"+str(counter),"lti_message_type":"basic-lti-launch-request","lti_version":"LTI-1p0","context_id":ctx,"resource_link_id":"navigation","user_id":user,"roles":"urn:lti:role:ims/lis/"+role,"tool_consumer_instance_guid":guid,"lis_person_name_full":user,"context_title":"Canvas section"}
                params["oauth_signature"]=gateway.signature(params,"https://gateway.example.edu/lti/launch",s)
                if tamper:params["roles"]="Instructor"
                return client.post("/lti/launch",data=params)
            def redeem(r):
                self.assertEqual(r.status_code,303,r.text)
                return self.db.redeem(parse_qs(urlsplit(r.headers["location"]).query)["lti_ticket"][0])
            self.assertEqual(launch(key,secret,role="Learner").status_code,403)
            p=redeem(launch(key,secret))
            self.assertEqual(p["course"],self.c);self.assertTrue(self.db.canvas_session(p))
            self.assertEqual(launch(key,secret,reuse=True).status_code,403)
            self.assertEqual(launch(key,secret,ctx="ctx-B").status_code,403)
            self.assertEqual(launch(key,secret,guid="wrong").status_code,403)
            self.assertEqual(launch(key_b,secret,ctx="ctx-B").status_code,403)
            self.assertEqual(launch(key,secret,role="Learner",tamper=True).status_code,403)
            pb=redeem(launch(key_b,secret_b,ctx="ctx-B"))
            self.assertEqual(pb["course"],self.d)
            self.assertIsNone(self.db.course_role(p,self.d))
            learner=redeem(launch(key,secret,role="Learner",user="learner"))
            self.assertEqual(learner["course"],self.c)
            self.assertEqual(redeem(launch(key,secret,role="Learner",user="learner"))["aid"],learner["aid"])
            other=redeem(launch(key_b,secret_b,ctx="ctx-B",role="Learner",user="learner"))
            self.assertNotEqual(other["aid"],learner["aid"])
            newkey,newsecret=self.db.rotate_canvas(self.a,self.c)
            self.assertFalse(self.db.canvas_session(p))
            self.assertEqual(launch(key,secret).status_code,403)
            self.assertEqual(launch(newkey,newsecret,ctx="ctx-B").status_code,403)
            self.assertEqual(redeem(launch(newkey,newsecret,role="Learner",user="learner"))["aid"],learner["aid"])
            self.db.disable_canvas(self.a,self.c)
            self.assertEqual(launch(newkey,newsecret).status_code,403)
            self.assertTrue(self.db.canvas_session(pb))
            self.db.archive_course(self.b,self.d,True)
            self.assertFalse(self.db.canvas_session(pb))
            self.assertEqual(launch(key_b,secret_b,ctx="ctx-B").status_code,403)
if __name__=="__main__":unittest.main()
