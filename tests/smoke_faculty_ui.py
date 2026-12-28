import os,tempfile
from cryptography.fernet import Fernet
os.environ['LOCAL_DEMO']='true'
os.environ['ACADEMIC_DATA_DIR']=tempfile.mkdtemp()
os.environ['FACULTY_ACCESS_CODE']='test-faculty-access'
os.environ['ADMIN_PASSWORD']='demo-admin-only'
os.environ['PUBLIC_BASE_URL']='https://academic.example.edu'
os.environ['LTI_LAUNCH_URL']='https://gateway.example.edu/lti/launch'
os.environ['LTI_CREDENTIAL_KEY']=Fernet.generate_key().decode()
from academic_core import get_store
from streamlit.testing.v1 import AppTest
at=AppTest.from_file('../app.py',default_timeout=45).run()
def field(label):return next(v for v in at.text_input if v.label==label)
def click(label):next(v for v in at.button if v.label==label).click().run();assert not at.exception,[e.message for e in at.exception]
def register(name,email):
    field('Faculty name').set_value(name)
    field('Faculty email').set_value(email)
    field('Faculty access code').set_value('test-faculty-access')
    field('Faculty password').set_value('a testing password')
    field('Confirm faculty password').set_value('a testing password')
    click('Request instructor account')
    assert get_store().account_by_email(email)
    at.run()
def login(email):
    field('Instructor email').set_value(email)
    field('Instructor account password').set_value('a testing password')
    click('Open instructor workspace')
def create(title):
    field('Course / section').set_value(title);click('Create course')
    return at.session_state['ac_course']
register('Alice','alice@example.edu')
register('Bob','bob@example.edu')
login('alice@example.edu')
assert not any(b.label=='Create course' for b in at.button)
field('Administrator password').set_value('demo-admin-only');click('Administrator sign in')
db=get_store()
for row in db.faculty_list():
    next(s for s in at.selectbox if s.label=='Faculty account').set_value(row['account_id']).run()
    click('Approve / enable instructor')
click('Sign out')
login('alice@example.edu');cida=create('Chemistry A')
click('Generate Canvas credentials');issued=at.session_state['ac_canvas_issued']
assert db.canvas_secret(issued['key'])==issued['secret']
# Owner's course allows report use.
next(c for c in at.checkbox if c.label=='Report Studio').check();click('Save enabled tools')
click('Sign out')
login('bob@example.edu');cidb=create('Chemistry B')
assert cidb!=cida
assert len(db.visible_courses(at.session_state['ac_principal']))==1
assert cida not in next(s for s in at.selectbox if s.label=='Course workspace').options
click('Sign out')
login('alice@example.edu')
field('Approved co-instructor email').set_value('bob@example.edu');click('Share course')
click('Sign out')
login('bob@example.edu')
assert len(db.visible_courses(at.session_state['ac_principal']))==2
next(s for s in at.selectbox if s.label=='Course workspace').set_value(cida).run()
assert not at.exception and at.session_state['ac_course']==cida
assert not any(b.label in ['Rotate Canvas credentials','Generate Canvas credentials','Archive course'] for b in at.button)
click('Open Report Studio');assert not at.exception
click('← Academic Studio')
print('Faculty approval, independent courses, Canvas credential creation, co-instructor permissions and module navigation passed.')
teacher_ticket=db.provision_lti(issued['key'],'canvas-instance','canvas-class-a','link1','canvas-teacher','Canvas Teacher','instructor','Canvas Class A')
teacher=AppTest.from_file('../app.py',default_timeout=45)
teacher.query_params['lti_ticket']=teacher_ticket
teacher.run()
assert not teacher.exception,[e.message for e in teacher.exception]
assert teacher.session_state['ac_course']==cida and teacher.session_state['ac_principal']['role']=='instructor'
assert any(b.label=='Open Report Studio' for b in teacher.button)
assert not any(b.label in ['Create course','Share course','Generate Canvas credentials'] for b in teacher.button)
# Select default Report Studio for the Canvas resource link.
next(s for s in teacher.selectbox if s.label=='Default studio for this Canvas link').set_value('report')
next(b for b in teacher.button if b.label=='Save link preference').click().run()
assert db.link_tool(cida,'link1')=='report'
student_ticket=db.provision_lti(issued['key'],'canvas-instance','canvas-class-a','link1','canvas-student','Canvas Student','student','Canvas Class A')
student=AppTest.from_file('../app.py',default_timeout=45)
student.query_params['lti_ticket']=student_ticket
student.run()
assert not student.exception,[e.message for e in student.exception]
assert student.session_state['ac_course']==cida and student.session_state['ac_principal']['role']=='student'
assert student.session_state['ac_module']=='report'
assert not any(b.label in ['Create course','Open BubbleSheet Studio'] for b in student.button)
print('Simulated Canvas instructor and student tickets, default studio and scoped launch passed.')
