import os,tempfile
os.environ['LOCAL_DEMO']='true'
os.environ['ACADEMIC_DATA_DIR']=tempfile.mkdtemp()
from streamlit.testing.v1 import AppTest
from academic_core import get_store
at=AppTest.from_file('../app.py',default_timeout=45).run()
def button(label):return next(b for b in at.button if b.label==label)
def field(label):return next(w for w in at.text_input if w.label==label)
def status(label):
    print(label,'ERROR', [e.message for e in at.exception], 'BUTTONS',[b.label for b in at.button], 'MESSAGES',[e.value for e in at.error],flush=True)
    assert not at.exception
field('Administrator password').set_value('demo-admin-only')
button('Administrator sign in').click().run();status('Login');at.run()
field('Course / section').set_value('CHEM 121 Test')
button('Create course').click().run();status('Course')
if not at.checkbox:at.run();status('Course rerun')
cid=at.session_state['ac_course'];code=at.session_state['ac_issued']['code']
for box in at.checkbox:box.check()
button('Save enabled tools').click().run();status('Tools')
for name in ['Report Studio','Presentation Studio','BubbleSheet Studio']:
    button('Open '+name).click().run();status(name)
    if name=='Report Studio':
        next(r for r in at.radio if r.label=='Report workspace').set_value('Create assignment').run()
        field('Report title').set_value('Test report')
        button('Create assignment').click().run();status('Report assignment')
        assert any('created successfully' in msg.value for msg in at.success)
        assert at.session_state['report_view']=='Create assignment'
        button('View assignments').click().run();status('Report assignments list')
    button('← Academic Studio').click().run()
button('Sign out').click().run();status('Signout')
field('Full name').set_value('Test Learner')
field('Email address').set_value('test@example.edu')
field('Class enrollment code').set_value(code)
field('Create password').set_value('a testing password')
field('Confirm password').set_value('a testing password')
button('Create account').click().run();status('Student signup')
assert not any(b.label=='Open BubbleSheet Studio' for b in at.button)
assert at.session_state['ac_course']==cid
button('Open Report Studio').click().run();status('Student report')
assert any(b.label=='Start report' for b in at.button)
next(iter(at.checkbox)).check().run()
button('Start report').click().run();status('Report editor')
assert at.session_state['rid']
button('Leave report (save first)').click().run()
button('← Academic Studio').click().run()
button('Open Presentation Studio').click().run();status('Student slides')
field('Project title').set_value('Test slides')
button('Create project').click().run();status('Presentation editor')
assert at.session_state['route']=='edit'
print('Combined instructor/student smoke test passed.',flush=True)
