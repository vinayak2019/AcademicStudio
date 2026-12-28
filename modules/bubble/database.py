"""PostgreSQL/SQLite persistence for BubbleSheet in the unified Academic Studio."""
import json
from academic_core import uid,now

class DuplicateKeyError(ValueError):pass
class BubbleDB:
    def __init__(self,store,cid):
        self.store=store;self.cid=cid
        if not store.course(cid):raise ValueError("Unknown Academic Studio course.")
        with store.conn() as c:
            for q in [
              "CREATE TABLE IF NOT EXISTS ast_bs_students (course_id TEXT NOT NULL REFERENCES ast_courses(id),student_id TEXT NOT NULL,name TEXT NOT NULL,email TEXT NOT NULL,updated TEXT NOT NULL,PRIMARY KEY(course_id,student_id))",
              "CREATE TABLE IF NOT EXISTS ast_bs_assessments (id TEXT PRIMARY KEY,course_id TEXT NOT NULL REFERENCES ast_courses(id),title TEXT NOT NULL,payload TEXT NOT NULL,created TEXT NOT NULL,UNIQUE(course_id,title),UNIQUE(id,course_id))",
              "CREATE TABLE IF NOT EXISTS ast_bs_grades (assessment_id TEXT NOT NULL,course_id TEXT NOT NULL,student_id TEXT NOT NULL,payload TEXT NOT NULL,updated TEXT NOT NULL,PRIMARY KEY(assessment_id,student_id),FOREIGN KEY(assessment_id,course_id) REFERENCES ast_bs_assessments(id,course_id),FOREIGN KEY(course_id,student_id) REFERENCES ast_bs_students(course_id,student_id))"
            ]:store.sql(c,q)
    def roster(self):
        with self.store.conn() as c:return [dict(r) for r in self.store.sql(c,"SELECT student_id,name,email FROM ast_bs_students WHERE course_id=? ORDER BY name",(self.cid,)).fetchall()]
    def assessments(self):
        with self.store.conn() as c:return [{**json.loads(r["payload"]),"_id":r["id"],"course_id":r["course_id"],"title":r["title"]} for r in self.store.sql(c,"SELECT * FROM ast_bs_assessments WHERE course_id=? ORDER BY title",(self.cid,)).fetchall()]
    def create_assessment(self,rec):
        if rec["course_id"]!=self.cid:raise ValueError("Wrong course.")
        with self.store.conn() as c:
            res=self.store.sql(c,"INSERT INTO ast_bs_assessments VALUES (?,?,?,?,?) ON CONFLICT(course_id,title) DO NOTHING",(uid(),self.cid,rec["title"],json.dumps(rec),now()))
            if res.rowcount!=1:raise DuplicateKeyError("Assessment already exists.")
    def grades(self,eid):
        with self.store.conn() as c:return [{**json.loads(r["payload"]),"assessment_id":r["assessment_id"],"student_id":r["student_id"],"course_id":self.cid} for r in self.store.sql(c,"SELECT * FROM ast_bs_grades WHERE assessment_id=? AND course_id=? ORDER BY student_id",(eid,self.cid)).fetchall()]
    def grade(self,eid,sid):
        with self.store.conn() as c:
            r=self.store.sql(c,"SELECT payload FROM ast_bs_grades WHERE assessment_id=? AND course_id=? AND student_id=?",(eid,self.cid,sid)).fetchone()
            return json.loads(r["payload"]) if r else None
def require_course(db,instructor_id,course_id):
    if instructor_id!=db.cid or course_id!=db.cid:raise ValueError("This course is not available.")
def upsert_roster(db,course_id,records,instructor_id):
    require_course(db,instructor_id,course_id)
    with db.store.conn() as c:
        for r in records:
            db.store.sql(c,"INSERT INTO ast_bs_students VALUES (?,?,?,?,?) ON CONFLICT(course_id,student_id) DO UPDATE SET name=excluded.name,email=excluded.email,updated=excluded.updated",(db.cid,r["student_id"],r["name"],r.get("email",""),now()))
def save_grade(db,assessment,student,version,record,instructor_id,replace=False):
    require_course(db,instructor_id,assessment["course_id"])
    eid=assessment["_id"];sid=student["student_id"]
    with db.store.conn() as c:
        exam=db.store.sql(c,"SELECT id FROM ast_bs_assessments WHERE id=? AND course_id=?",(eid,db.cid)).fetchone()
        s=db.store.sql(c,"SELECT name FROM ast_bs_students WHERE course_id=? AND student_id=?",(db.cid,sid)).fetchone()
        if not exam or not s:raise ValueError("Assessment or student is not available in this course.")
        doc={**record,"student_id":sid,"student_name":s["name"],"version":version,"assessment_id":eid,"course_id":db.cid,"updated_at":now()}
        if replace:
            res=db.store.sql(c,"UPDATE ast_bs_grades SET payload=?,updated=? WHERE assessment_id=? AND course_id=? AND student_id=?",(json.dumps(doc),now(),eid,db.cid,sid))
        else:
            res=db.store.sql(c,"INSERT INTO ast_bs_grades VALUES (?,?,?,?,?) ON CONFLICT(assessment_id,student_id) DO NOTHING",(eid,db.cid,sid,json.dumps(doc),now()))
        if res.rowcount!=1:raise ValueError("Grade already exists or disappeared. Refresh before saving.")
def available_students(students,graded_ids):return [s for s in students if s["student_id"] not in graded_ids]
def next_ungraded_index(queue,index):
    for i in list(range(index+1,len(queue)))+list(range(index)):
        if not queue[i].get("saved"):return i
    return index
