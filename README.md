# Shayam Medical Store Inventory

Inventory management system built with a React frontend, FastAPI backend, and MySQL database. It tracks medicine batches and expiry, suppliers, bills, stock adjustments, and reviewed CSV/PDF supplier-invoice imports. The owner-provided printed bill layout is retained.

## Run with Docker Compose

1. Install and start Docker Desktop.
2. Copy `.env.example` to `.env` in the project root.
3. The local starter login is **username `admin`** and **password `ShyamStore2026`**. Change the password from the Profile page after signing in, and replace the starter database passwords and token secret in `.env` before deployment. The starter password hash is generated using the app's PBKDF2 password hasher; passwords must be at least 12 characters.
4. From the project root run:

   ```sh
   docker compose up --build
   ```

5. Open [http://127.0.0.1:8080](http://127.0.0.1:8080) and sign in with `APP_USERNAME` and the password used to generate the hash.

The frontend is bound to `127.0.0.1:8080` in `compose.yaml` so it stays private behind a TLS reverse proxy in production. For public HTTPS deployment, copy `Caddyfile.example` to `Caddyfile`, set `APP_ENV=production` and `APP_DOMAIN` in `.env`, and run `docker compose -f compose.yaml -f compose.prod.yaml up --build -d`. With `APP_ENV=production`, the API refuses to start if demo credentials or placeholder secrets are still set and disables `/docs`.

The API is at [http://127.0.0.1:8000](http://127.0.0.1:8000) (interactive API documentation at `/docs` in development mode only). MySQL is exposed locally on port `3307`; the production database is `shree_shyam_medical_store`. Docker runs Alembic migrations (`alembic upgrade head`) automatically as the single source of truth for schema setup and stores database records in the `mysql_data` volume.

## Local development

- Backend: follow [backend/README.md](backend/README.md). The Vite development server proxies `/api` and `/health` to `http://127.0.0.1:8000` by default. Set `VITE_DEV_API_TARGET` to use a different backend URL.
- Frontend: follow [frontend/README.md](frontend/README.md). Start it with `npm run dev` from `frontend` and open the Vite URL (usually `http://localhost:5173`).
- Tests: run `python -m unittest discover -s backend/tests -v` for backend API tests and `npm test` inside `frontend/` to verify the production build.

## Accounts

The authentication screen provides two tabs — **Login** and **Register** — backed by persistent MySQL storage (`mysql_data` volume) in both localhost and deployed environments:

- **Persistent Registration & Login (`POST /api/auth/register`, `POST /api/auth/login`):** Registering never wipes or truncates existing accounts. The first registered account is assigned `admin`; subsequent registrations create store `user` accounts and enforce case-insensitive username uniqueness (`409` on duplicate).
- **Production Safety Controls:** Set `REGISTRATION_KEY` in `.env` if you want new registrations after the owner account to require an invite key, or set `ALLOW_PUBLIC_REGISTER=false` once your team is registered (the admin can always manage staff from **Profile**). Set `SETUP_KEY` to protect initial owner setup in `APP_ENV=production`.

Signing in issues an `HttpOnly` session cookie (with a 7-day "Keep me signed in" option on the shop computer). Both `admin` and `staff` (`user`) accounts share the same 8 counter/inventory pages (`Overview`, `Inventory`, `Receive stock`, `Billing`, `Import data`, `Suppliers`, `Calendar`, `Forecast`). From **Profile**, the admin can update their credentials, create staff accounts, reset staff passwords, or disable/enable staff accounts; regular staff can update their own password. The login endpoint rate-limits repeated failed attempts (5 failures per 15 minutes per IP/username), and signing out revokes active sessions and clears the cookie. Passwords must be at least 12 characters. **Forgot password?** sends a short-lived one-time code to the configured `PASSWORD_RESET_EMAIL` using SMTP. The code expires after 10 minutes, allows five attempts, is rate-limited to three messages per hour, and is stored only as a keyed hash. Resetting the password invalidates existing sessions. Configure the recovery email and authenticated SMTP with TLS before relying on email recovery. If email settings are missing, the reset form is disabled; if mail delivery fails, the response stays generic to protect account privacy and the backend logs the delivery error.

For local Docker setup, add `PASSWORD_RESET_EMAIL`, SMTP host/port, SMTP username/password, and sender address to the private root `.env`, then run `docker compose up --build -d`. Use a provider-issued app password where required. Do not commit the recovery email or SMTP password. For production, use the hosting platform's secret manager for mail credentials.

## Data and privacy

The root `.env.example` contains demonstration values; replace them before deployment and keep `.env` private. Use clearly labeled synthetic records for presentations. Only collect shop inventory, batch, and aggregate sales data with the shopkeeper's permission. Do not store customer identifiers or prescription details. The old `app.py` and `shop.db` prototype are separate and are not automatically imported into this application. The retired `backend/local_demo.db` SQLite file is retained as a backup; its administrator account was moved to MySQL, and it contained no inventory or sales records. The running frontend and API use MySQL. Use the Import data screen to preview and then confirm CSV or supplier-invoice PDF stock entries.

## Purchase invoices and stock entry

Create the medicine in Inventory, then record its batch in Receive stock; only positive, unexpired batches appear in Billing. New stock can also be added through a reviewed CSV or supplier-invoice PDF import. PDF text and tables are extracted where possible; scanned PDFs use OCR text as a reference when available. The shopkeeper must review or enter medicine, batch, expiry, quantity, and price before confirming. Import does not change stock until that confirmation. Keep manual entry available for unclear scans, handwritten bills, and products that are new to the catalog. Never auto-substitute a medicine based only on matching ingredients; the shopkeeper must select the exact product and batch.

## Billing workflow

New bills use the fixed shop name, address, phone, drug licence numbers, pharmacist name, and qualification shown in the supplied invoice reference. These details remain fixed unless the shopkeeper explicitly selects **Edit shop details for this bill**; any edits are saved as that invoice's header details. The invoice number is entered manually; duplicate numbers are rejected. Saving stores the header details, lines, and totals in MySQL and deducts batch stock in the same transaction. Saved bills can be searched by invoice/item and date, reopened, downloaded directly as PDF, and printed again. Cancelling a bill requires a reason and restores its stock while retaining the record. Customer name, address, and prescriber details are print-only and are not sent to the API or stored. Print uses the operating system's printer dialog; USB and wireless/network printers work when installed and available to that computer. A downloaded PDF is a file copy, while the saved database bill remains available for reprint.

## Stock corrections

Use **Receive stock** for a new batch. For a batch already listed, use **Update stock** to add delivery quantity or record a signed adjustment with a reason. Received, sold, cancelled, and adjusted quantities appear in the recent stock-change history. Do not delete a batch to correct a count; use an adjustment so the reason remains traceable. The Overview page shows low-stock, near-expiry (30 days), expired, and today's completed-bill totals.

## SNS SMS alerts for deployment

The backend is wired to Amazon SNS for low-stock alerts (when a product crosses its threshold on a sale or adjustment) and a daily near-expiry summary (scheduled for 09:00 Asia/Kolkata; the default window is 30 days). SNS is disabled when `AWS_SNS_TOPIC_ARN` is blank, so local development does not require AWS.

Before deployment, create an SNS topic in the configured AWS region, subscribe the shopkeeper's phone number using the international `+countrycode...` format, and confirm that subscription. Set `AWS_REGION`, `AWS_SNS_TOPIC_ARN`, and `SNS_EXPIRY_WINDOW_DAYS` in the deployment environment. Grant the backend's AWS identity permission to publish to that topic (`sns:Publish`). Prefer the deployment platform's IAM role; for a self-managed host, provide AWS credentials through its secret mechanism and never commit them to `.env.example` or source control. SMS delivery and cost depend on AWS account and region settings.

Password recovery uses SMTP email and is separate from SNS notifications. SNS remains configured only for low-stock and near-expiry alerts.

## MySQL backups

From the project root, run `powershell -ExecutionPolicy Bypass -File .\scripts\backup_mysql.ps1 -OffsiteDirectory "D:\Backups\ShayamStore"`. It writes a timestamped compressed SQL dump into `backups/` (and optionally copies it to an offsite/external drive). Periodically practice restoring a backup; a backup stored only on the shop computer does not protect against loss of that computer. Note: changing `MYSQL_PASSWORD` in `.env` alone does not rotate the password inside an already-initialized `mysql_data` volume — run `ALTER USER` inside MySQL before updating `.env`. Do not use `docker compose down -v` for routine shutdown because it deletes the database volume.

To stop the Docker services while keeping database records, run `docker compose down`. `docker compose down -v` also deletes the database volume and its records.
