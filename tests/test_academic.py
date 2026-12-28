import tempfile, unittest, pathlib, time, hashlib, os
from unittest.mock import patch
from cryptography.fernet import Fernet
from academic_core import AcademicStore
from modules.report import storage as report
from modules.report.pdf_export import make_pdf
from modules.presentation.studio.model import PRESETS,new_document
from modules.bubble.database import BubbleDB,upsert_roster,save_grade
from lti_gateway import signature,validate_launch
class AcademicTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=pathlib.Path(self.temp.name)/'one.sqlite'
        self.db=AcademicStore(demo_path=str(self.path));self.db.init()
        self.c,self.code=self.db.create_course('CHEM 121')
        self.other,self.other_code=self.db.create_course('CHEM 122')
        self.db.set_tools(self.c,['report','presentation','bubble'])
        self.a=self.db.register_standalone('Learner A','a@example.edu','a long password',self.code)
        self.b=self.db.register_standalone('Learner B','b@example.edu','b long password',self.code)
    def tearDown(self):self.temp.cleanup()
    def test_shared_database(self):
        self.assertEqual(self.db.course(self.c)['tools'],['report','presentation','bubble'])
        self.assertEqual(len(self.db.course_students(self.c)),2)
        self.assertEqual(self.db.course_students(self.other),[])
        self.assertEqual(self.db.authenticate('a@example.edu','a long password')['id'],self.a['id'])
        e=report.engine('sqlite:///'+str(self.path))
        code=report.create_assignment(e,'Lab',self.c,'',[{'title':'Results','prompt':''}])
        ass=report.assignment(e,code);rid=report.open_owned_report(e,ass,'Learner A',self.a['sid'])
        self.assertEqual(rid,report.open_owned_report(e,ass,'Learner A',self.a['sid']))
        self.assertIsNone(report.get_owned_report(e,rid,self.b['sid']))
        p={'session':'test_session','seq':1,'revision':0,'content':['<p>Data</p>'],'events':[],'submit':True}
        ack=report.save(e,rid,p,lambda r,a:make_pdf(r,{**a,'course':'CHEM 121'},'https://example.com'))
        self.assertTrue(ack.get('submitted'))
        r=report.report(e,rid);self.assertEqual(hashlib.sha256(r['pdf']).hexdigest(),r['digest'])
        p=self.db.new_project(self.a['sid'],'Poster',new_document(next(iter(PRESETS)),'Poster','Blank'),'default')
        self.assertIsNone(self.db.project(p,self.b['sid']))
        b=BubbleDB(self.db,self.c);other=BubbleDB(self.db,self.other)
        upsert_roster(b,self.c,[{'student_id':'001','name':'Learner A'}],self.c)
        b.create_assessment({'course_id':self.c,'title':'Test'})
        exam=b.assessments()[0];save_grade(b,exam,b.roster()[0],'A',{'score':1},self.c)
        self.assertEqual(len(b.grades(exam['_id'])),1);self.assertEqual(other.grades(exam['_id']),[])
        with self.assertRaises(ValueError):save_grade(other,exam,b.roster()[0],'A',{'score':1},self.other)
        e.dispose()
    def test_canvas(self):
        with patch.dict(os.environ,{'LTI_CREDENTIAL_KEY':Fernet.generate_key().decode()}):
            key,secret=self.db.rotate_canvas({'mode':'admin','role':'instructor'},self.c)
        url='https://example.com/lti/launch'
        p={'oauth_consumer_key':key,'oauth_signature_method':'HMAC-SHA1','oauth_timestamp':str(int(time.time())),'oauth_nonce':'nonce','lti_message_type':'basic-lti-launch-request','lti_version':'LTI-1p0','context_id':'course','resource_link_id':'link','user_id':'teacher','roles':'urn:lti:role:ims/lis/Instructor','tool_consumer_instance_guid':'institution'}
        p['oauth_signature']=signature(p,url,secret)
        self.assertEqual(validate_launch(p,key,secret,url),'instructor')
        with self.assertRaises(ValueError):validate_launch({**p,'user_id':'forged'},key,secret,url)
        self.assertTrue(self.db.accept_nonce(key,'nonce',int(time.time())+100));self.assertFalse(self.db.accept_nonce(key,'nonce',int(time.time())+100))
        t=self.db.provision_lti(key,'institution','canvas_course','link','teacher','Instructor','instructor','Canvas class')
        teacher=self.db.redeem(t);self.assertIsNone(self.db.redeem(t))
        c=teacher['course'];self.assertEqual(c,self.c);self.db.set_tools(c,['report']);self.db.bind_link(c,'link','report')
        t=self.db.provision_lti(key,'institution','canvas_course','link','123','Learner','student','Canvas class')
        student=self.db.redeem(t);self.assertEqual(student['course'],c)
        self.assertEqual(self.db.link_tool(c,'link'),'report')
        t=self.db.provision_lti(key,'institution','canvas_course','link','123','Learner','student','Canvas class')
        self.assertEqual(self.db.redeem(t)['aid'],student['aid'])
        with self.assertRaises(ValueError):self.db.provision_lti(key,'institution','other_course','link','123','Learner','student','Wrong class')
if __name__=='__main__':unittest.main()
