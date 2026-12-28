# Academic Studio
A single Streamlit workspace for Report Studio, Presentation Studio and BubbleSheet Studio. All three use the **same Neon PostgreSQL database** (one DATABASE_URL). No MongoDB service is needed.

## Deploy on Streamlit Community Cloud
1. Create a new Neon PostgreSQL database or development branch for this testing build. In Neon, open Connect, choose the database and copy its PostgreSQL connection string. Use a database role with permission to create tables.
2. Extract this ZIP and upload the contents of the Academic_Studio folder to a GitHub repository. Use Python 3.12 and main file `app.py`. The root requirements.txt and packages.txt describe dependencies; do not deploy the individual module apps.
3. In the Streamlit app's Settings > Secrets, set the values below. Do not put a real password or database URL into your GitHub repository.

```toml
DATABASE_URL = "postgresql://USER:PASSWORD@YOUR_NEON_HOST/academic_studio?sslmode=require"
INSTRUCTOR_PASSWORD = "REPLACE_WITH_A_LONG_RANDOM_SECRET"
PUBLIC_BASE_URL = "https://YOUR-APP.streamlit.app"
LOCAL_DEMO = false
```

4. Deploy and open the app. It creates tables automatically. Sign in using the instructor password. Create a course with its section/term, select the tools you want, and save. The course's shared class code is shown once; copy it before hiding it. Share only with your class. If necessary rotate the code or close registrations. Existing students keep their own passwords.
5. Create Report assignments or Presentation assignment policies through the respective studio. Students self-register with the class code, choose the course, and see only its enabled authoring studios. They can join another course from their existing account.
6. BubbleSheet is an instructor-only tool: import the exam roster CSV/Excel with institution student IDs, create an assessment and answer keys, then review and save scan grades. It includes the printable 100-question form, question-level CSV exports and assessment analytics. Exam roster records are course-scoped, stored in the same Neon database; they are not automatically matched to registered authoring accounts.

The existing standalone instructor login is a shared administrative password for the deployment, not a multi-instructor identity system. Use the Canvas pilot for separate course-scoped instructor identities; plan a proper identity provider before institution-wide use.

## Local testing
Use a virtual environment and run:

```bash
python -m venv .venv
# macOS/Linux
source .venv/bin/activate
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
LOCAL_DEMO=true streamlit run app.py
```

On Windows PowerShell, use `$env:LOCAL_DEMO = "true"` before `streamlit run app.py`.
The demo instructor password is `demo-instructor-only`. Local demo uses one SQLite file (`local_data/academic.sqlite3`) for all three studios. It is for synthetic data only. Production uses Neon and never silently falls back to SQLite. For optional OCR on local machines, install Tesseract separately. The Community Cloud system dependency list includes Tesseract; the project bundles fonts used by its document renderers.

## Canvas LMS pilot (optional)
This release includes an **LTI 1.1 launch gateway** with signed course-scoped login. The Canvas Add App dialog shown during planning has legacy installation choices such as Manual Entry and Paste XML. A course owner may be able to use these without an account-level developer key **if the institution permits course-level legacy LTI installs and the required instructor permissions**. Confirm this with the institution before using real records. This is not LTI 1.3 and has not been tested against your live Canvas tenant.

Streamlit Community Cloud does not host the gateway's independent POST endpoint. Deploy `lti_gateway.py` on a separate ASGI-compatible server (such as your HTTPS reverse-proxied EC2 host), with the same Python dependencies and **same Neon DATABASE_URL**. The gateway and Streamlit must share the database. Configure these environment variables on the gateway server (not in public XML):

```text
DATABASE_URL=postgresql://...same Neon database...
PUBLIC_BASE_URL=https://YOUR-APP.streamlit.app
LOCAL_DEMO=false
LTI_CONSUMER_KEY=academic-studio-your-course-installation
LTI_SHARED_SECRET=<random secret of at least 32 characters>
LTI_LAUNCH_URL=https://YOUR-GATEWAY.example.edu/lti/launch
# optional restriction to a known Canvas tool_consumer_instance_guid:
# LTI_CANVAS_GUID=...
```

Start the service with `uvicorn lti_gateway:app --host 127.0.0.1 --port 8010` behind an HTTPS proxy. Configure request-body limits and avoid logging sensitive form data or launch tickets. The exact registered launch URL must match the signed URL, with no query string. Use a distinct secret for each trusted deployment; this pilot uses one configured consumer key for a gateway. Generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

Canvas instructor:
1. Course Settings > Apps > View App Configurations > + App (if permitted).
2. Choose By URL and enter `https://YOUR-GATEWAY.example.edu/lti/config.xml`, or copy the XML and use Paste XML. Enter the same consumer key and shared secret privately. Name: Academic Studio. The configuration asks for name-only data (the launch still carries a signed user identifier, roles, course and resource context). Do not use anonymous launch if the required identity fields are unavailable.
3. Open Academic Studio through course navigation; use new-tab launch where available. Launch first as instructor to create the Canvas-scoped course, and enable its tools. Optionally bind the specific Canvas launch link to a default studio.
4. Students launch via the course. They do not need a separate password or class code. A verified Canvas learner identity creates a course-scoped account. Teachers can review certified work in Academic Studio from Canvas.

**Limits:** The gateway provides signed login and course context, one-use launch tickets, role checks and nonce replay checks. It does not yet provide LTI 1.3, Canvas roster synchronization, assignment-deep-link creation, automatic native Canvas submission/file transfer, SpeedGrader integration or grades passback. Students can download certified PDFs and submit them to Canvas manually. Test with a sandbox course before any class use. Course tools and link preferences are configured in Academic Studio.

## Integrity and verification
- Report Studio: structured text, figures, tables, captions; clipboard restrictions and activity summaries; certified PDF with verification QR.
- Presentation Studio: direct canvas editing, slide/poster sizes, fullscreen editing, vector shapes, data charts/tables and molecular figures; image integrity policies and QR-certified PDFs.
- The public verification pages show certificate metadata including name, title and submission time, and allow checking exact PDF bytes. Do not distribute verification links beyond intended recipients. Report/PDF data stays in the database; no public draft access.
- Blocking browser clipboard operations and screening images cannot prove that students did not use AI, another device or manual transcription. The checks and revision records support instructor review, not automated misconduct determinations. Inform students about activity logging and obtain appropriate institutional/privacy approval before production use.
- Use regular Neon backups, HTTPS, least-privilege deployment access, and a retention policy. This development build does not migrate existing standalone studios' records. The previous repositories/archives remain unchanged. Start with an empty test database to avoid conflicts with old schemas.

## Developer tests
```bash
pip install pytest
PYTHONPATH=. python -m pytest --import-mode=importlib modules tests/test_academic.py -q
PYTHONPATH=. python tests/smoke_ui.py
```
The automated suite uses local SQLite and synthetic scans; it cannot validate a real Neon connection or Canvas institution configuration without credentials.
