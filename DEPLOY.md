# Deploying PO Desk (free tiers, no card)

You need three free accounts: **GitHub**, **Supabase** (database + file storage) and **Render** (hosting). Sign up for Supabase and Render with your GitHub account. It takes about 20 minutes.

## 1. Supabase: database and storage

1. Go to https://supabase.com → **New project**.
   - Region: *Mumbai (ap-south-1)*.
   - Choose a database password and save it somewhere safe.
2. When the project is ready, click **Connect** (top bar) → **Connection string** → **Session pooler**.
   - Copy the URI. It looks like `postgresql://postgres.<ref>:[YOUR-PASSWORD]@aws-0-ap-south-1.pooler.supabase.com:5432/postgres`.
   - Replace `[YOUR-PASSWORD]` with your database password.
   - This is `DATABASE_URL`.
   - Use the *Session pooler*, not the "Direct connection": Render only speaks IPv4.
3. Go to **Project Settings → API**:
   - **Project URL** → `SUPABASE_URL`.
   - **API Keys → Legacy API keys → `service_role` (secret)** → `SUPABASE_SERVICE_KEY`. A new-style `sb_secret_…` key also works.
4. You don't need to create the storage bucket. The app creates a **private** bucket named `po-pdfs` on first boot.

## 2. GitHub: public repo

Create a **new public repository** named `<AdmissionNumber>_mCaffeine_FDE`. Leave it empty: no README, no .gitignore. Then, from the project folder, push the code:

```bash
git remote add origin https://github.com/<your-username>/<AdmissionNumber>_mCaffeine_FDE.git
```

```bash
git push -u origin main
```

## 3. Render: hosting

1. Go to https://render.com → **New → Blueprint** → pick the repo. Render reads `render.yaml`.
2. Fill in the four values it asks for:

| Key | Value |
|---|---|
| `DATABASE_URL` | the Session pooler URI from step 1.2 |
| `SUPABASE_URL` | from step 1.3 |
| `SUPABASE_SERVICE_KEY` | from step 1.3 |
| `DEMO_PASSWORD` | the password the four test users will share, e.g. `PoDesk@2026` |

   `SECRET_KEY` is generated automatically.
3. Click **Apply**. The first build takes about 3–5 minutes.

If Blueprint ever asks for a card, use **New → Web Service** instead, with the same settings:

- Runtime: Python 3.
- Build: `pip install -r requirements.txt`.
- Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips="*"`.
- Health check path: `/health`.
- Plan: Free.
- Env vars: the four above, plus `APP_ENV=production`, `STORAGE_BACKEND=supabase`, `PYTHON_VERSION=3.12.8`, and a long random `SECRET_KEY`.

## 4. Check it works

1. `https://<service>.onrender.com/health` should return `{"status":"ok","database":"ok",…}`.
2. `https://<service>.onrender.com/health?deep=1` should also show `"storage":"ok"`.
3. Log in as `creator1` and upload `tests/fixtures/sample_1_digital.pdf`. Then click **View original PDF**: it should open from Supabase through a signed link.

## 5. Finish the submission (before 28-11-2026, 10:00 PM IST)

1. In `README.md`, replace `<ADMISSION_NUMBER>`, `<FULL NAME>`, the live URL and `<DEMO_PASSWORD>`.
2. In Claude Code, run `/export` and save the transcript as `ai-session/transcript.md`. Add the share link to `ai-session/README.md` if you have one.
3. Commit and push:

```bash
git add -A && git commit -m "Add live URL, logins and AI transcript" && git push
```

4. Submit the repo URL, the live URL and the four logins.
5. Supabase free projects pause after about a week of inactivity. Log in to the app every few days until you hear back. If it paused, open the Supabase dashboard and click **Restore project**.
