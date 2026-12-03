# ReciteReady — Practice Randomly, Answer Confidently

**ReciteReady** is a deployed Django & PostgreSQL (Supabase) web application designed to help students prepare for oral recitations and graded defenses. Instead of memorizing questions in a fixed sequence, learners organize study prompts into shareable decks, run randomized timed oral drills with live voice transcription, self-evaluate against model answers, and track readiness analytics over time.

---

## Live Deployment

- **Production URL (HTTPS):** [https://reciteready-9189.onrender.com](https://reciteready-9189.onrender.com)
- **GitHub Repository:** [https://github.com/CarlStevenNaveo/ReciteReady](https://github.com/CarlStevenNaveo/ReciteReady)
- **Hosting Platform:** Render (Python Web Service deployed from `main`, served via Gunicorn + WhiteNoise)
- **Hosted Database:** Supabase PostgreSQL (connected over SSL via `DATABASE_URL`)

---

## Test Accounts

Use the following pre-seeded test accounts on the deployed site (test passwords only):

| Role | Username | Email | Password |
|---|---|---|---|
| **Student (Primary)** | `student_demo` | `student.demo@reciteready.test` | `ReciteTest123!` |
| **Instructor** | `instructor_demo` | `instructor.demo@reciteready.test` | `ReciteTest123!` |
| **Student (Peer / IDOR Test)** | `student_peer` | `peer.demo@reciteready.test` | `ReciteTest123!` |

**Sample Public Decks Available in Production:**
- `CSIT327 - ER Modeling & Relational Algebra` (Instructor-authored, Share Code: `RR-MR0L5M`)
- `Software Engineering & Django MVC Oral Reviewer` (Student-authored, Share Code: `RR-DJVV60`)
- `IM2 - Database Normalization & SQL Defense` (Seeded starter deck, Share Code: `RR-71HBCN`)

---

## Core Feature (Project Development 2 & Hardened in Project Development 3)

### Question Bank & Randomized Timed Recitation Practice
The core vertical slice spans the database (PostgreSQL/Supabase), backend (Django views, forms, models, URLs), and frontend (Crystal Liquid Glass Bootstrap 5 templates with Dark/Light mode and mobile navigation dock):

1. **Question Bank & Deck Sharing (`Deck`, `Question`):**
   - Full CRUD for creating, viewing, updating, and deleting recitation decks and questions.
   - Difficulty tagging (`EASY`, `MEDIUM`, `HARD`) and normalized comma-separated topic tags.
   - Automatic unique 8-character share codes (`RR-XXXXXX`), public/private visibility toggles, privacy-safe Join-by-Code lookup, and atomic POST-only deck cloning.
2. **Randomized Timed Practice & Scoring (`PracticeSession`, `PracticeAttempt`):**
   - Configure sessions with server-validated difficulty filter, question count, randomized shuffle order, and per-question countdown timer (30s–120s or untimed).
   - Interactive oral practice screen with a live SVG countdown ring, browser Web Speech API microphone transcription (with explicit error handling and typed fallback), expandable model answer, double-submit guard, and 3-tier self-evaluation rubric (*Mastered 100%*, *Partially Correct 50%*, *Needs Practice 0%*).
   - Atomic attempt recording, question-snapshot preservation (`on_delete=SET_NULL`), and question-by-question results breakdown.
3. **Performance Analytics & Practice Reminders (`PracticeReminder`, `Notification`):**
   - Dynamic readiness index, historical attempt log, accuracy distribution bars, and automated **Target Weak Areas** tracking.
   - Configurable recurring practice reminders with server-side weekday validation, in-app notification center, env-driven SMTP email configuration, and `python manage.py send_due_reminders` dispatch command.
4. **Security, Validation & Role-Based Access Control (PD3 Hardening):**
   - `@login_required` and `@role_required` enforced in every core view, plus strict object-level ownership checks returning custom `403` / `404` / `500` pages.
   - All state-changing actions (create, edit, delete, clone, answer submit, end early, logout) require `POST` with CSRF tokens and redirect after POST (PRG).
   - Database constraints (`UniqueConstraint`, non-negative `PositiveIntegerField`, validators), `transaction.atomic()` multi-step writes, and `select_related` / `prefetch_related` query optimization.

---

## Standard Features (Project Development 1)

- **Account Registration** (Student & Instructor role selection, password hashing, email/username uniqueness, contact number & avatar validation)
- **Login / Logout** (Username or email login, POST-only logout, secure session clearing)
- **Role-Based User Dashboards** (Dedicated Student Portal and Instructor Portal backed by live PostgreSQL queries)
- **User Profile & Account Management** (View/edit profile, avatar upload, password change, account deactivation with confirmation)

---

## Tech Stack

- **Backend:** Python 3.12+, Django 6.1.3, Gunicorn
- **Database:** PostgreSQL (Supabase) via `psycopg2-binary` & `dj-database-url` (automatic SQLite fallback for isolated tests)
- **Frontend:** HTML5, Bootstrap 5.3, Bootstrap Icons, Jost & DM Sans typography, Crystal Liquid Glass UI with Dark/Light Mode toggle, Web Speech API
- **Static Files & Deployment:** WhiteNoise, Render (`render.yaml`, `build.sh`, `Procfile`)

---

## Deployment Steps Followed (Render + Supabase)

1. **Provision Hosted PostgreSQL Database on Supabase:**
   - Created a PostgreSQL project on Supabase and copied the Session Pooler `DATABASE_URL` connection string (SSL enabled).
2. **Prepare Production Settings (`config/settings.py`, `build.sh`, `Procfile`, `render.yaml`):**
   - Configured `DEBUG = os.getenv('DEBUG', 'False') == 'True'` and loaded `SECRET_KEY`, `DATABASE_URL`, and SMTP settings exclusively from environment variables (`.env` kept in `.gitignore`).
   - Added automatic `RENDER_EXTERNAL_HOSTNAME` injection into `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`, along with `SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')` and `USE_X_FORWARDED_HOST = True`.
   - Configured WhiteNoise (`WhiteNoiseMiddleware` + `CompressedManifestStaticFilesStorage`) for serving collected static files without a separate CDN.
   - Added [`build.sh`](build.sh) to install `requirements.txt`, run `python manage.py collectstatic --no-input`, and apply `python manage.py migrate` on every build.
   - Added [`Procfile`](Procfile) and [`render.yaml`](render.yaml) to start the application using `gunicorn config.wsgi:application`.
3. **Create Render Web Service from GitHub (`main` branch):**
   - Signed in to [dashboard.render.com](https://dashboard.render.com/), connected the public repository `CarlStevenNaveo/ReciteReady`, and deployed from the `main` branch using the **Free** Python runtime.
   - Set **Build Command** to `./build.sh` and **Start Command** to `gunicorn config.wsgi:application`.
4. **Configure Render Environment Variables:**
   - `PYTHON_VERSION=3.12.0`
   - `DEBUG=False`
   - `SECRET_KEY=<generated production secret>`
   - `DATABASE_URL=<Supabase PostgreSQL connection URI>`
5. **Verify Live Production Deployment:**
   - Confirmed public HTTPS access at `https://reciteready-9189.onrender.com`.
   - Verified all migrations applied cleanly, WhiteNoise static assets load with HTTP 200, test accounts log in over HTTPS with CSRF validation, seeded sample decks/sessions load from Supabase, and invalid URLs render the custom `404.html` page (no Django debug traceback).

---

## Local Setup Steps

1. **Clone the repository:**
   ```bash
   git clone https://github.com/CarlStevenNaveo/ReciteReady.git
   cd ReciteReady
   ```

2. **Create and activate a virtual environment:**
   ```bash
   python -m venv venv
   # Windows PowerShell:
   .\venv\Scripts\Activate.ps1
   # macOS / Linux:
   source venv/bin/activate
   ```

3. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure environment variables:**
   Copy `.env.example` to `.env` and set your values:
   ```env
   SECRET_KEY=your-django-secret-key
   DEBUG=True
   DATABASE_URL=postgresql://user:password@host:5432/postgres
   # Optional SMTP settings (defaults to console email backend if EMAIL_HOST is blank)
   EMAIL_HOST=
   EMAIL_PORT=587
   EMAIL_USE_TLS=True
   EMAIL_HOST_USER=
   EMAIL_HOST_PASSWORD=
   DEFAULT_FROM_EMAIL=noreply@reciteready.local
   ```

5. **Run database migrations & optional sample deck seed:**
   ```bash
   python manage.py migrate
   python manage.py seed_recitations
   ```

6. **Run the development server:**
   ```bash
   python manage.py runserver
   ```
   Open http://127.0.0.1:8000/ in your browser.

---

## Running Automated Tests

The test suite uses an isolated in-memory SQLite test database (configured automatically in `config/settings.py`) and requires no external services.

1. **Run the full test suite (accounts + core recitations + PD3 hardening tests):**
   ```bash
   python manage.py test
   ```

2. **Run with verbose output to see every test case name:**
   ```bash
   python manage.py test -v 2
   ```

3. **Run only the PD3 hardening test suite:**
   ```bash
   python manage.py test recitations.test_hardening -v 2
   ```

4. **Test scheduled reminder dispatch (dry run):**
   ```bash
   python manage.py send_due_reminders --dry-run
   ```

---

## Branching Strategy

- `main`: Stable production code only (updated via Pull Request from `develop`; auto-deployed to Render).
- `develop`: Integration branch created from `main`.
- Work branches created from `develop` and merged back via Pull Requests (merged branches are preserved for audit history):
  - `feature/<feature-name>` — Feature implementation (PD2 & UI enhancements)
  - `fix/<issue>` — Bug fixes (PD3 & responsive polish)
  - `hardening/<area>` — Validation, security, and data integrity hardening (PD3)
  - `test/<area>` — Automated test suites and documentation (PD3)
  - `deploy/<task>` — Production deployment configuration, README updates, and Final SRS (Final Increment)
