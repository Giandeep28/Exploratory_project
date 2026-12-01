# Medicine Inventory API

Backend-only FastAPI service using MySQL. The existing `app.py` is a Streamlit prototype and is left unchanged; it continues to use `shop.db` (SQLite). This API is the separate backend for the final system.

## Setup

1. Create an empty MySQL database named `shree_shyam_medical_store` and an application user with access only to it. Alembic (`alembic upgrade head`) is the single supported initialization path; `../Database/medical_store_production_schema.sql` is a reconciled DDL reference at revision `0014_bill_returns` (do not load the SQL snapshot and then replay migrations from `0001`).
2. Copy `.env.example` to `.env`; set `DATABASE_URL`, `APP_USERNAME`, a password hash, and a random `TOKEN_SECRET` of at least 32 characters. When using this project's Compose MySQL service, connect through `127.0.0.1:3307`; use the same database credentials configured in the root `.env`. Generate a password hash with `python -m app.auth` from this folder; use a password of at least 12 characters. Set `CORS_ORIGINS` only if calling the API cross-origin.
3. Install `pip install -r requirements.txt`.
4. From this directory, run `alembic upgrade head` then `uvicorn app.main:app --reload`.
5. The first startup seeds the administrator from `APP_USERNAME` and `APP_PASSWORD_HASH` if no admin exists. This only bootstraps an empty user table; later admin credential changes are stored in the database. Sign in at `/api/auth/login`; protected API requests use the returned bearer token. `/health` checks database connectivity. Interactive docs are at `/docs`.

Schema changes are tracked by Alembic. The initial migration expects an empty database; if you already created tables manually, back them up and reconcile the schema before running migrations. The retired `local_demo.db` is not used by the app; the frontend and API connect to MySQL. Store database credentials and the token secret in the deployment's secret manager.

## CSV and supplier-invoice PDF import

`GET /api/imports/template` downloads a header template. `POST /api/imports/preview` accepts CSV or PDF. `POST /api/imports/commit` saves reviewed rows transactionally. Uploads are capped at 10 MB; PDFs are limited to 20 pages and CSVs to 5,000 rows. CSV requires `medicine_name`, `batch_no`, `expiry_date`, and `quantity`; price and threshold default to zero and 10 if omitted.

`medicine_name,company,price,threshold_qty,batch_no,manufacturing_date,expiry_date,quantity,hsn,o_mrp,mrp,rate,sgst_percent,cgst_percent,shelf_section`

PDF table extraction uses common item, batch, expiry, quantity, and rate headings. Scanned PDFs use OCR text as a reference, with manual row entry when a table cannot be reliably recognized. PDF rows are editable before commit; confirm every extracted value against the source document. Import creates medicine/batch records and stock-movement history, does not import customer data, and rejects duplicate medicine/batch combinations atomically. Preview first, then commit only after review.

## Main endpoints

- `GET/POST /api/medicines`, `PATCH /api/medicines/{id}` and `/api/medicines/{id}/threshold`, `DELETE /api/medicines/{id}` (blocked when sales history exists)
- `GET /api/stock`, `GET/POST /api/batches`, `PATCH /api/batches/{id}`, `POST /api/batches/{id}/receive`, and `POST /api/batches/{id}/adjust` (batch rows are stored in the production `inventory` table)
- `GET /api/stock/movements`, `GET /api/batches/{id}/movements` (stock audit history)
- `GET/POST /api/suppliers`, `DELETE /api/suppliers/{id}` (blocked while batches reference the supplier)
- `GET /api/medicines/barcode/{barcode}` (barcode lookup; scanner input is supplied by the client)
- `GET /api/billing/bills?search=&date_from=&date_to=` (search saved invoices)
- `POST /api/billing/bills` (stores the printable bill and deducts batch stock atomically)
- `POST /api/billing/bills/{id}/void?reason=...` (cancels a bill with a reason and restores stock)
- `GET /api/dashboard/summary`, `GET /api/reports/top-medicines`
- `POST /api/auth/login` (username/password, expiring bearer token)
- `GET /api/auth/me` (current account and role)
- `PATCH /api/auth/me/credentials` (admin only; verify current password, then change username and/or password)
- `GET/POST /api/auth/users` (admin only; list accounts and create regular users)
- `GET /api/dashboard/attention` (near-expiry and expired stock)
- `GET /api/imports/template`, `POST /api/imports/preview`, `POST /api/imports/commit`

Use synthetic records for the faculty demonstration and label them as simulated. Real shop records should be limited to inventory, batches, and aggregate item sales, collected with the shopkeeper's permission. Avoid customer identifiers and prescription details. Login uses a PBKDF2-SHA256 password hash and an expiring signed bearer token. The administrator can change the admin username/password and create regular user accounts. Regular users cannot change credentials or manage accounts; the API checks roles as well as the frontend. Passwords must be at least 12 characters.

## SNS alerts

Set `AWS_SNS_TOPIC_ARN`, `AWS_REGION`, and optionally `SNS_EXPIRY_WINDOW_DAYS` to enable Amazon SNS topic publishing. Low-stock notifications publish after a sale or stock adjustment crosses the threshold. A single API instance checks for near-expiry batches daily at 09:00 Asia/Kolkata and sends one summary for that date. The shopkeeper's phone must be subscribed to and confirm the SNS topic. The backend uses the standard boto3 credential chain, such as an attached cloud IAM role. Keep AWS credentials out of the repository. SNS publishing is best-effort: an AWS error is logged and does not roll back a committed sale or stock adjustment.
