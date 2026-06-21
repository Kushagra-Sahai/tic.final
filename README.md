# Travel Info Center Duty Slip Register

Python backend with a plain JavaScript frontend for creating duty slips, sending the driver a WhatsApp message, capturing watermarked dashboard images, and monitoring submissions in an admin dashboard.

## Features

- Shared duty slip panel for owners and Users
- WhatsApp handoff sent only to the driver number
- Driver page with read-only booking details
- Camera-only dashboard image capture using `getUserMedia`
- Canvas watermark with:
  - `TRAVEL INFO CENTER`
  - timestamp
  - human-readable address
  - latitude
  - longitude
- Automatic reverse geocoding through Nominatim
- Admin dashboard with search, date filter, image preview, and Google Maps link
- Owner/User panel downloads for both Excel and image ZIP exports
- Excel and image exports can be downloaded by selected month and year
- JSON storage in `data/slips.json` and `data/submissions.json`
- Duty-slip Excel workbook storage in `data/travel_info_center_records.xlsx`
- Separate fleet Excel storage in `data/fleet_records.xlsx`
- Separate employee Excel storage in `data/employee_records.xlsx`
- Monthly Excel ledgers in `data/<year>/<month>/`
- Uploaded images stored in `uploads/image/<YYYY-MM>/TIC-0001/`

## Project Structure

```text
backend/
  app.py
  requirements.txt
  data/
    slips.json
    submissions.json
    travel_info_center_records.xlsx
    fleet_records.xlsx
    employee_records.xlsx
    2026/
      March/
        travel_info_center_records_2026-03.xlsx
        fleet_records_2026-03.xlsx
        employee_records_2026-03.xlsx
  uploads/
    image/
      2026-03/
        TIC-0001/
          opening_TIC-0001_2026-03-24.jpeg
          closing_TIC-0001_2026-03-24.jpeg
frontend/
  index.html
  driver.html
  admin.html
  css/styles.css
  js/owner.js
  js/driver.js
  js/admin.js
public/
  Vercel static copy of frontend/
```

## Setup

1. Install dependencies:

```bash
pip install -r backend/requirements.txt
```

2. Start the server:

```bash
python backend/app.py
```

3. Open the app:

```text
http://127.0.0.1:3000
```

## Local Frontend + Backend Development

To run the backend and frontend as separate local services:

1. Start the backend:

```bash
cmd /c npm run backend
```

2. In another terminal, start the frontend:

```bash
cmd /c npm run frontend
```

3. Open the frontend:

```text
http://127.0.0.1:5173
```

The frontend dev server proxies `/api/*` and `/uploads/*` to the backend at `http://127.0.0.1:3000`.

Before deploying to Vercel, sync the static deploy copy:

```bash
cmd /c npm run sync-public
```

## Google Drive Backups

The backend can automatically upload backup zip files to Google Drive after data changes. Each backup contains:

- `data/*.json`
- `data/travel_info_center_records.xlsx`
- `data/fleet_records.xlsx`
- `data/employee_records.xlsx`
- uploaded images from `uploads/`

Setup for a normal Google Drive folder:

1. Enable the Google Drive API for your Google Cloud project.
2. Use an OAuth 2.0 Web Client.
3. Create a refresh token for your Google account using the Drive scope `https://www.googleapis.com/auth/drive.file`.
4. Set these environment variables:

```text
GOOGLE_DRIVE_BACKUP_ENABLED=true
GOOGLE_DRIVE_FOLDER_ID=1xaIiVOi2YAi05JAxhht7PJldHbWiY0IQ
GOOGLE_DRIVE_CLIENT_ID=your-oauth-client-id
GOOGLE_DRIVE_CLIENT_SECRET=your-oauth-client-secret
GOOGLE_DRIVE_REFRESH_TOKEN=your-refresh-token
GOOGLE_DRIVE_BACKUP_DELAY_SECONDS=20
GOOGLE_DRIVE_ALLOW_MANUAL_RESTORE_OVERWRITE=false
```

To generate the refresh token locally:

1. Add this Authorized redirect URI to your OAuth Web Client in Google Cloud:

```text
http://127.0.0.1:8080/oauth2callback
```

2. Put `GOOGLE_DRIVE_CLIENT_ID` and `GOOGLE_DRIVE_CLIENT_SECRET` in `backend/.env`.

3. Run:

```bash
python scripts/google_drive_oauth_token.py
```

Service account credentials are also supported, but they usually cannot upload into a normal personal Drive folder because service accounts have no storage quota. Use service accounts only with a Shared Drive or Google Workspace domain delegation.

```text
GOOGLE_DRIVE_SERVICE_ACCOUNT_JSON={"type":"service_account",...}
GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE=./google-service-account.json
```

Local backups run in the background after writes. On Vercel, backups run immediately after writes because Vercel Function storage is temporary and delayed background threads are not reliable there.

When the app starts with empty local storage, it automatically restores the newest `tic-duty-slip-backup-*.zip` from the configured Google Drive folder. This keeps registered fleet, duty slips, Excel data, and driver-uploaded images available after Vercel clears temporary storage.

Admins can check backup status with `GET /api/backups/google-drive`, trigger a backup with `POST /api/backups/google-drive`, and restore the newest backup with `POST /api/backups/google-drive/restore`. Manual restore will not overwrite non-empty local data unless `GOOGLE_DRIVE_ALLOW_MANUAL_RESTORE_OVERWRITE=true`.

## Vercel Deployment

This repo includes `vercel.json` and `api/index.py` so Vercel can run the Flask app as a Python Function while the project stays split into `backend/` and `frontend/`.

The editable frontend source is in `frontend/`. Vercel also serves static files from `public/`, so keep `public/` synced with `frontend/` before deploying.

In Vercel, set these Environment Variables before deploying:

```text
SECRET_KEY
EMPLOYEE_PASSWORD_ENCRYPTION_KEY
ADMIN_USERNAME
ADMIN_PASSWORD or ADMIN_PASSWORD_HASH
DISABLE_BOOTSTRAP_ADMIN=true
SESSION_COOKIE_SECURE=true
PUBLIC_BASE_URL=https://your-vercel-domain.vercel.app
GOOGLE_DRIVE_BACKUP_ENABLED=true
GOOGLE_DRIVE_FOLDER_ID=1xaIiVOi2YAi05JAxhht7PJldHbWiY0IQ
GOOGLE_DRIVE_CLIENT_ID=your-oauth-client-id
GOOGLE_DRIVE_CLIENT_SECRET=your-oauth-client-secret
GOOGLE_DRIVE_REFRESH_TOKEN=your-refresh-token
```

Important: Vercel serverless storage is not permanent. The Vercel adapter uses `/tmp` for `TIC_DATA_DIR` and `TIC_UPLOADS_DIR` so the app can start, but duty slips, employee changes, Excel files, and uploaded images can disappear between deployments or function restarts unless Google Drive backup is configured or storage is moved to an external service. For production on Vercel, keep Google Drive backup enabled at minimum, and preferably move records to a database and uploaded images to persistent object storage.

## Data Persistence

The JSON files in `backend/data/` are the runtime cache. The durable local ledger is the Excel storage:

- Duty-slip workbooks are written per month as `travel_info_center_records_<YYYY-MM>.xlsx`.
- Fleet records are written separately as `fleet_records.xlsx` and monthly `fleet_records_<YYYY-MM>.xlsx`.
- Employee records are written separately as `employee_records.xlsx` and monthly `employee_records_<YYYY-MM>.xlsx`.
- Monthly workbooks live under `data/<year>/<month>/`.
- Duty-slip workbooks include `Slips`, `Submissions`, and `Combined Records` sheets.
- On application startup, the app scans the monthly Excel files and restores missing JSON cache records so fleet details and duty entries survive repeated restarts.
- Google Drive backup also mirrors monthly Excel files into `monthly-excel-records/<year>/<month>/`, for example `monthly-excel-records/2026/March/travel_info_center_records_2026-03.xlsx`, `fleet_records_2026-03.xlsx`, and `employee_records_2026-03.xlsx`.

## Admin Access

- Owners and Users both sign in to the shared duty slip panel.
- Only admin can access the admin dashboard and User management page.
- Local development can use a project `.env` file. Use `.env.example` as the template for new machines or deployments.
- Set these environment variables to control admin access:
  - `ADMIN_USERNAME`
  - `ADMIN_PASSWORD` or `ADMIN_PASSWORD_HASH`
  - `SECRET_KEY`
  - `EMPLOYEE_PASSWORD_ENCRYPTION_KEY` (recommended when admin must be able to reveal User passwords)
  - `DISABLE_BOOTSTRAP_ADMIN` (recommended as `true` once admin credentials are configured)
  - `SESSION_COOKIE_SECURE` (set `true` on HTTPS deployments)
  - `LOGIN_MAX_ATTEMPTS`
  - `LOGIN_ATTEMPT_WINDOW_SECONDS`
  - `LOGIN_LOCKOUT_SECONDS`
  - `TIC_DATA_DIR`
  - `TIC_UPLOADS_DIR`
  - `PORT`
  - `PUBLIC_BASE_URL` (optional, for absolute Excel image links when generating the workbook outside a download request)
- If no admin credentials are provided and bootstrap is not disabled, the app generates one bootstrap admin account on first start and prints the password to the server logs.
- When all required auth values are provided through environment variables or `.env`, the app no longer mirrors them into `data/runtime_secrets.json`.
- User passwords remain admin-visible in the UI, but they are stored encrypted at rest in `data/employees.json` and still hashed separately for login verification.
- Keep `EMPLOYEE_PASSWORD_ENCRYPTION_KEY` stable. If it changes, existing encrypted User passwords cannot be revealed in the admin UI until they are reset, although login can still work from the stored hash.
- Failed login attempts are temporarily rate-limited, and the session cookie can be marked secure for HTTPS deployments.

## Usage

1. Owner/admin or User signs in, then creates a duty slip in the shared Duty Slip Panel.
2. Clicking `Send To Driver` saves the slip and opens WhatsApp for the driver number.
3. Driver opens the generated link, captures opening and closing dashboard images, and submits duty data.
4. Admin watches all slips and submissions in the dashboard.
5. Admin and User accounts can download the latest Excel workbook and image ZIP archive from the shared duty slip panel.

## Notes

- For WhatsApp, enter the driver number with country code.
- Browser camera and GPS permissions must be allowed for the driver workflow.
- Reverse geocoding needs internet access to resolve latitude and longitude into a readable address.
- If reverse geocoding is unavailable, the frontend falls back to showing latitude and longitude so submission can still continue.
- User accounts can use the shared duty slip panel and its related data.
- Drivers cannot access the owner page, admin dashboard, or protected admin APIs without a valid admin session.
- `slips.json` keeps the owner entry and, after driver submission, also stores the linked `driverSubmission` block under the same duty slip number.
- `submissions.json` stores the submitted driver record together with the matching owner fields.
- The Excel workbook is kept in sync automatically and now includes a `Combined Records` sheet with owner and driver data together for each duty slip number.
- Treat `data/*.json`, `data/*.xlsx`, and `uploads/` as local runtime storage. They are ignored by Git because they can contain duty-slip data, image links, and credential hashes.
