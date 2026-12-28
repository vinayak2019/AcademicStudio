# Academic Studio — multi-instructor edition

One Streamlit app and one Neon PostgreSQL database for **Report Studio**, **Presentation Studio**, and **BubbleSheet Studio**. This edition adds independently authenticated faculty, course ownership and sharing, a shared assignment-template library, course archiving, and a unique Canvas installation per course.

## 1. Deploy the application

1. Create a Neon PostgreSQL database or a development branch in your existing Neon project. In Neon, open **Connect**, select the database, and copy its PostgreSQL connection string. Use a database role permitted to create tables.
2. Extract the ZIP. Upload the contents of the `Academic_Studio` directory (including hidden configuration files) to a private GitHub repository. Deploy the root `app.py` on Streamlit Community Cloud using Python 3.12.
3. In **Streamlit Settings → Secrets**, set the values below. Generate your own strong secrets. Do not commit actual credentials to GitHub.

```toml
DATABASE_URL = "postgresql://USER:PASSWORD@YOUR_NEON_HOST/academic_studio?sslmode=require"
ADMIN_PASSWORD = "REPLACE_WITH_A_LONG_RANDOM_ADMIN_SECRET"
FACULTY_ACCESS_CODE = "REPLACE_WITH_A_RANDOM_FACULTY_REGISTRATION_CODE"
PUBLIC_BASE_URL = "https://YOUR-APP.streamlit.app"
LOCAL_DEMO = false
# Optional; configure these when the Canvas gateway is deployed:
# LTI_LAUNCH_URL = "https://YOUR-GATEWAY.example.edu/lti/launch"
# LTI_CREDENTIAL_KEY = "YOUR_FERNET_KEY"
```

`ADMIN_PASSWORD` is new. It is **not** the previous shared instructor password; choose a fresh value known only to the platform administrator. `FACULTY_ACCESS_CODE` is a separate shared faculty registration code (at least 12 characters), not a login password. Do not share the administrator password with instructors. You can rotate either secret in Streamlit Secrets. Faculty credentials are personal passwords and require approval. All three studios use the same DATABASE_URL; no MongoDB.

4. Open Academic Studio. Database tables are created automatically. Use the **Administrator** tab to sign in.
5. Give approved faculty the faculty registration code privately. Instructors use **Register faculty** to request individual accounts. In the administrator's **Platform administration** panel, confirm their identities and approve their accounts.
6. Faculty sign in with their own email and password; they create their courses and select the available studios. Different instructors may use the same course name. Ownership and co-instructor assignments determine access.
7. Register students using each course's shared class code, or through the course's Canvas installation. A standalone student can use the same Academic Studio login to join several courses. Canvas learners sign in via signed Canvas launches (see below).

### Roles

| Role | Scope |
|---|---|
| Platform administrator | Approve/disable faculty, assign or transfer course ownership, manage archived courses, recover accounts, review all courses |
| Course owner | Manage their own courses, enable tools, manage enrollments/assignments, share course access with approved co-instructors, archive/restore courses, generate/rotate/disable Canvas credentials |
| Co-instructor | Work with shared courses, manage studio assignments, rosters and submissions; cannot transfer ownership, share further, archive, or manage Canvas credentials |
| Canvas instructor | A verified Canvas instructor launch authorizes the corresponding installed course only; configure tools, review work, and set link preferences in that course |
| Student | Only active enrolled courses and enabled authoring tools |

The administrator handles account recovery because an account may belong to several instructors' courses. A course owner can disable a student's enrollment without disabling that student's whole account. Faculty approval is not email verification: the administrator must confirm identity and affiliation before approval. Course co-instructor sharing is by exact email of an approved faculty account.

**Archiving** hides a course from active workspaces, prevents new enrollment and blocks Canvas launches; its records remain stored. Owners and administrators can restore the course. **Faculty assignment templates:** approved faculty may explicitly publish report instructions/section prompts or presentation rules to the shared library, then copy a template into another authorized course. Students' work and grades are not included. Share only nonconfidential material. Faculty can remove their own templates; administrators can remove any.

### Studio workflow

- **Report Studio:** a structured document editor with a formatting ribbon, fullscreen editing, section navigation, figures, tables, captions, Zotero references, student-selected CSL citation styles, and QR-certified PDFs.
- **Presentation Studio:** inline editable slide/poster text and shapes, fullscreen editor, built-in data/chemistry figures, integrity checks, QR-certified PDF.
- **BubbleSheet Studio:** instructor-only. Import exam rosters from CSV/Excel, create answer keys, use the printable 100-question form, review scan grades, export question-level results and view assessment statistics. Exam rosters remain separate course-level records; there is no automatic match to authoring accounts or Canvas roster synchronization.

### Report Studio: creating an assignment and using references

1. Select **Report Studio → Create assignment**. Give the report a title, provide general instructions, and build the document by adding, removing, or moving sections and editing their guiding prompts. Click **Create assignment**. The confirmation is displayed on the same screen; **View assignments** opens the instructor's report list.
2. Students open an assignment from their course workspace (including Canvas launches). The document has a Home, Insert, References and View ribbon, editable sections, a navigation outline, and a **Full screen** button. The assignment headings and prompts are fixed; students write directly under them. Use **Save draft** or wait for confirmation after editing. The editor uses a four-second idle autosave and a less frequent activity heartbeat; submission still performs a server-side save.
3. In Zotero desktop, select references and choose **Export Items → CSL JSON**. In Report Studio, choose **References → Import Zotero JSON** and select the JSON file. The editor imports citation metadata, not PDFs, attachments, or article text. Students can also enter references manually.
4. Optional online library import: open **Connect Zotero online library (optional)** above the report editor. At https://www.zotero.org/settings/keys, find the numeric Zotero user ID and create a restricted, read-only personal API key. Enter the ID and key and optionally search by title or author. Each request imports up to 100 top-level items; search in smaller batches for a large library. The key is used in the request header and is not persisted in the database or put in a URL. The app does not modify the Zotero library or download attached files. Export/import is available even without a key. This is not the Zotero Word add-in or an OAuth integration.
5. Select a citation style from the References ribbon (ACS, APA, MLA, Chicago author–date, IEEE, Vancouver, Nature, AMA, Harvard, RSC, or ASM). Click in an editable section, choose one or multiple sources, and click **Insert citation**. The bibliography appears at the end of the report. Cited sources are automatically included; **Include in bibliography** adds an uncited source when appropriate. Changing the style reformats existing citations and the bibliography on save. This build uses the packaged CSL style definitions with citeproc-py; review the output for style-specific requirements, as full Zotero feature parity, all citation styles and per-citation page locators are not provided.
6. On submission, the server formats citations and bibliography again and stores the immutable PDF with the QR certificate. Instructors can inspect the bibliography alongside the student's report. Previously certified PDFs are not altered. The new report-citation table is automatically created in the same Neon database; the database user must be permitted to create tables. Existing draft reports continue to work.

## 2. Canvas integration — unique credentials for every course

The app includes a signed **LTI 1.1** pilot for institutions that allow legacy course-level external app installations. Instructure's configuration documentation: https://developerdocs.instructure.com/services/canvas/external-tools/lti/file.tools_intro

**An administrator of Academic Studio must deploy the gateway once**, then individual course owners can configure their own course installations without needing to create gateway instances, database connections, or app-wide Canvas credentials. Each course gets a unique consumer key and random shared secret. The gateway refuses to use a credential in any other Canvas course after the first signed instructor launch binds it.

The Canvas permissions and legacy LTI setting at your institution determine whether a teacher can install this at course level. A Canvas administrator may still be required if external tool installation or legacy LTI is restricted. This is not LTI 1.3, and no live institutional Canvas connection has been tested. Seek institutional approval for student data, privacy, and LMS integration before production use.

### Administrator: deploy the LTI launch gateway once

Streamlit Community Cloud hosts the authoring application, not the independent HTTP POST launch endpoint. Deploy the included `lti_gateway.py` as an ASGI service on an HTTPS host (for example an EC2 VM with Nginx). Use the same root repository and requirements.txt and **same Neon DATABASE_URL**.

Generate an encryption key:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Set these values as environment variables on the gateway, via your host's secure configuration. Also set **the exact same LTI_CREDENTIAL_KEY and LTI_LAUNCH_URL in Streamlit Secrets**; set LTI_CREDENTIAL_KEY only in deployment secrets, not in source code or Canvas.

```text
DATABASE_URL=postgresql://...same Neon database...
PUBLIC_BASE_URL=https://YOUR-APP.streamlit.app
LOCAL_DEMO=false
LTI_LAUNCH_URL=https://YOUR-GATEWAY.example.edu/lti/launch
LTI_CREDENTIAL_KEY=<same generated Fernet key on both services>
# Optional: restrict all course installs to a trusted Canvas tool_consumer_instance_guid:
# LTI_CANVAS_GUID=<known signed Canvas instance GUID>
```

Start the service on its private interface behind an HTTPS reverse proxy:
```bash
uvicorn lti_gateway:app --host 127.0.0.1 --port 8010
```

Configure your proxy to route `/lti/launch` (POST), `/lti/config.xml` (GET), and optionally `/health` to the gateway. Preserve the public HTTPS launch URL exactly, with no query string. Implement request limits, log redaction and HTTPS; do not record launch form bodies or one-time tickets. Both processes must have the same encryption key; losing that key requires reissuing credentials. The previous single global LTI_CONSUMER_KEY and LTI_SHARED_SECRET configuration is no longer used.

### Each instructor: install Academic Studio into a Canvas course

1. Sign in with your approved Academic Studio instructor account. Create/select the course, and enable Report, Presentation and/or BubbleSheet as appropriate.
2. Open the course's **Canvas LMS integration** panel, then select **Generate Canvas credentials**. Copy the **Consumer key**, **Shared secret** (shown only immediately after generating), and **Configuration URL**. If needed download the configuration XML. Keep the shared secret private; it is encrypted in Neon. Do not share it with students.
3. In the intended Canvas course, go to **Settings → Apps → View App Configurations → + App** (if permitted).
4. Choose **By URL** and enter the configuration URL. Alternatively use **Paste XML** and the downloaded XML's contents. Set the name to Academic Studio and enter the course-specific consumer key and shared secret exactly. Do not reuse them for a different course.
5. Add/save the external app. Open the Academic Studio course-navigation link as an instructor, using a new tab where available. The first successful signed instructor launch connects the intended Canvas course and the existing Academic Studio course; the tools/assignments created in Academic Studio are preserved. Confirm the status is **Connected to Canvas** back in the course's Academic Studio settings.
6. Students open Academic Studio directly in Canvas. The app verifies Canvas's signed course, role and user identity, creates a learner record for that course and opens the course workspace. No standalone password or invitation code is needed for Canvas launches. If a signed student launch is attempted before the instructor's first launch, it is rejected.
7. An instructor launching from Canvas can choose a default enabled studio for each Canvas resource link (dashboard, Report Studio, Presentation Studio; BubbleSheet remains instructor-only). Faculty can also create assignments inside Academic Studio and review them from the Canvas-launched workspace. Course navigation is the primary tested/simulated path; actual external tool assignment placement depends on Canvas configuration.

**Important:** use a different Academic Studio course and credential pair for each different Canvas course, including copied courses or a new term. Rotation revokes the previous key and sessions, preserves the original Canvas binding, and requires updating the Canvas app's consumer key and secret. Disabling Canvas ends access on subsequent reruns/launches; it does not delete work. Canvas instructor roles are trusted only in the installed course. If an individual faculty account is disabled, their local login is revoked; their Canvas role is separately governed by Canvas, so disable the relevant course integration or remove their Canvas role if needed.

Canvas-launched learner identities are course-specific. Standalone sign-ins are not automatically matched or merged with Canvas identities, and students should use one consistent login route for a course. Roster sync, native Canvas file submission, assignment deep linking, SpeedGrader, automatic grades passback, and LTI 1.3 are not included. Students may download the certified PDF and submit it to Canvas manually. Instructors review certified submissions in the course's Academic Studio workspace.

## 3. Local development / automated tests

Use Python 3.12 and a virtual environment. On macOS/Linux:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
LOCAL_DEMO=true streamlit run app.py
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1` and set `$env:LOCAL_DEMO = "true"` before running Streamlit.

Local demo administrator password: `demo-admin-only`. Demo faculty code: `demo-faculty-code`. These defaults never enable production access. Local testing uses **one** SQLite file in local_data/academic.sqlite3 for all tools. Use synthetic data only. Production has no implicit SQLite fallback. Install Tesseract separately where OCR is needed; the Community Cloud packages.txt includes it.

Tests:

```bash
pip install pytest httpx
PYTHONPATH=. python -m pytest --import-mode=importlib modules tests/test_academic.py tests/test_faculty_canvas.py -q
PYTHONPATH=. python tests/smoke_ui.py
PYTHONPATH=. python tests/smoke_faculty_ui.py
```

Automated tests exercise local SQLite, faculty approval and course permissions, signatures, replay rejection, course binding, key rotation, archived courses, synthetic scans, PDF creation, and simulated HTTP Canvas launches. They do not establish compatibility with a live Canvas tenant or a live Neon database without actual deployment credentials.

## 4. Integrity, deployment and privacy

Clipboard restrictions, image checks and logged activity are deterrents and review signals, not proof of AI-free work or original authorship. Inform students clearly and seek institutional approval. The public certificate verification pages show limited name/title/submission metadata and compare exact PDF fingerprints; they do not expose drafts or authenticated work. Do not distribute verification links beyond intended recipients.

Use HTTPS, strong secrets, least-privilege service accounts, regular Neon backups, human review of academic integrity findings, and an institutional retention policy. This is a development build with limited security testing, not a certified enterprise LMS. Start with a fresh Neon test database or branch. Existing standalone schema tables are preserved, but older courses have no faculty owner until the administrator assigns one. Older pilot Canvas course credentials must be replaced with new per-course credentials. No automatic migration or merge of old Canvas identities and separately registered accounts is provided. The original separate studio archives are not changed.
