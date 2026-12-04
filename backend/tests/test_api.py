import io
import json
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

# Ensure backend/ is importable regardless of working directory.
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

# Configure isolated test settings before importing app modules.
_TEST_PASSWORD = "ProdTestPassword!2026"
os.environ["TOKEN_SECRET"] = "test-secret-key-with-more-than-32-characters-12345"
os.environ["APP_USERNAME"] = "store_admin"
os.environ["APP_ENV"] = "development"

from app.auth import AUTH_COOKIE_NAME, hash_password  # noqa: E402

os.environ["APP_PASSWORD_HASH"] = hash_password(_TEST_PASSWORD)

import app.db as app_db  # noqa: E402
import app.main as app_main  # noqa: E402
import app.routers.auth as auth_router  # noqa: E402
import app.services.notifications as notifications_svc  # noqa: E402
from app.config import settings  # noqa: E402
from app.models import Base, User  # noqa: E402
import app.billing_models  # noqa: F401,E402


class StoreApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(cls._tmpdir.name) / "test_store.db"
        cls._engine = create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False},
        )

        @event.listens_for(cls._engine, "connect")
        def _enable_fk(dbapi_conn, _conn_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        cls._session_local = sessionmaker(
            bind=cls._engine, autoflush=False, expire_on_commit=False
        )
        Base.metadata.create_all(bind=cls._engine)

        # Point app settings and DB modules at isolated test values and temporary SQLite.
        settings.app_username = "store_admin"
        settings.app_password_hash = os.environ["APP_PASSWORD_HASH"]
        settings.token_secret = os.environ["TOKEN_SECRET"]
        settings.app_env = "development"

        app_db.engine = cls._engine
        app_db.SessionLocal = cls._session_local
        app_main.engine = cls._engine
        app_main.SessionLocal = cls._session_local
        notifications_svc.SessionLocal = cls._session_local

        def override_get_db():
            db = cls._session_local()
            try:
                yield db
            finally:
                db.close()

        app_main.app.dependency_overrides[app_db.get_db] = override_get_db

    @classmethod
    def tearDownClass(cls):
        app_main.app.dependency_overrides.clear()
        cls._engine.dispose()
        cls._tmpdir.cleanup()

    def setUp(self):
        auth_router._login_failures.clear()
        Base.metadata.drop_all(bind=self._engine)
        Base.metadata.create_all(bind=self._engine)
        self.client_ctx = TestClient(app_main.app)
        self.client = self.client_ctx.__enter__()

    def tearDown(self):
        self.client_ctx.__exit__(None, None, None)

    def _login(self, username="store_admin", password=_TEST_PASSWORD, remember_me=True):
        resp = self.client.post(
            "/api/auth/login",
            json={"username": username, "password": password, "remember_me": remember_me},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        token = resp.json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    def test_health_and_security_headers(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"status": "ok"})
        self.assertEqual(resp.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(resp.headers.get("x-frame-options"), "DENY")

    def test_production_guard_rejects_demo_hash_in_env_and_db(self):
        with patch.object(settings, "app_env", "production"), patch.object(
            settings, "app_password_hash", app_main.DEMO_PASSWORD_HASH
        ):
            with self.assertRaises(SystemExit):
                app_main.validate_production_settings()

        with self._session_local() as db:
            db.add(User(username="legacy_demo", password_hash=app_main.DEMO_PASSWORD_HASH, role="user"))
            db.commit()
            with patch.object(settings, "app_env", "production"), patch.object(
                settings, "app_password_hash", ""
            ):
                with self.assertRaises(SystemExit):
                    app_main.validate_production_settings(db)

    def test_first_run_browser_setup_and_cookie_session(self):
        # Empty DB allows registering the first owner (admin), optionally gated by SETUP_KEY,
        # and subsequent public registrations can require REGISTRATION_KEY or be disabled.
        Base.metadata.drop_all(bind=self._engine)
        Base.metadata.create_all(bind=self._engine)
        with patch.object(settings, "app_username", ""), patch.object(
            settings, "app_password_hash", ""
        ), patch.object(settings, "app_env", "production"), patch.object(
            settings, "setup_key", "prod-deploy-key-99"
        ), patch.object(settings, "registration_key", "staff-invite-88"):
            with TestClient(app_main.app, base_url="https://testserver") as fresh_client:
                st = fresh_client.get("/api/auth/setup-status")
                self.assertEqual(st.status_code, 200)
                self.assertTrue(st.json()["needs_setup"])
                self.assertTrue(st.json()["can_register"])
                self.assertTrue(st.json()["requires_setup_key"])

                bad_key = fresh_client.post(
                    "/api/auth/register",
                    json={"username": "owner_admin", "password": "OwnerStrongPassword!2026", "setup_key": "wrong"},
                )
                self.assertEqual(bad_key.status_code, 403)

                created = fresh_client.post(
                    "/api/auth/register",
                    json={"username": "owner_admin", "password": "OwnerStrongPassword!2026", "setup_key": "prod-deploy-key-99"},
                )
                self.assertEqual(created.status_code, 201, created.text)
                self.assertEqual(created.json()["role"], "admin")
                self.assertIn(AUTH_COOKIE_NAME, created.cookies)
                self.assertIn("HttpOnly", created.headers.get("set-cookie", ""))
                self.assertIn("Secure", created.headers.get("set-cookie", ""))

                me = fresh_client.get("/api/auth/me")
                self.assertEqual(me.status_code, 200)
                self.assertEqual(me.json()["username"], "owner_admin")
                self.assertIsNotNone(me.json()["expires_at"])

                # Subsequent registration requires registration_key and creates a 'user' without overwriting owner_admin.
                after_st = fresh_client.get("/api/auth/setup-status").json()
                self.assertFalse(after_st["needs_setup"])
                self.assertTrue(after_st["can_register"])
                self.assertTrue(after_st["requires_registration_key"])
                self.assertEqual(
                    fresh_client.post(
                        "/api/auth/register",
                        json={"username": "staff_one", "password": "StaffStrongPassword!2026", "registration_key": "wrong"},
                    ).status_code,
                    403,
                )
                staff = fresh_client.post(
                    "/api/auth/register",
                    json={"username": "staff_one", "password": "StaffStrongPassword!2026", "registration_key": "staff-invite-88"},
                )
                self.assertEqual(staff.status_code, 201, staff.text)
                self.assertEqual(staff.json()["role"], "user")

                # When ALLOW_PUBLIC_REGISTER=False, further public registration is blocked (403) while saved users still log in.
                with patch.object(settings, "allow_public_register", False):
                    self.assertFalse(fresh_client.get("/api/auth/setup-status").json()["can_register"])
                    self.assertEqual(
                        fresh_client.post(
                            "/api/auth/register",
                            json={"username": "attacker", "password": "AttackerPassword!2026", "registration_key": "staff-invite-88"},
                        ).status_code,
                        403,
                    )
                    self.assertEqual(
                        fresh_client.post(
                            "/api/auth/login",
                            json={"username": "owner_admin", "password": "OwnerStrongPassword!2026"},
                        ).status_code,
                        200,
                    )

    def test_persistent_multi_user_registration_and_duplicate_rejection(self):
        # Localhost development mode: registering a new user never wipes or truncates existing accounts.
        st = self.client.get("/api/auth/setup-status").json()
        self.assertTrue(st["can_register"])

        reg = self.client.post(
            "/api/auth/register",
            json={"username": "second_user", "password": "SecondUserPassword!2026"},
        )
        self.assertEqual(reg.status_code, 201, reg.text)
        self.assertEqual(reg.json()["username"], "second_user")
        self.assertEqual(reg.json()["role"], "user")

        # Duplicate username (even with different casing/whitespace) is rejected with 409, not overwritten.
        dup = self.client.post(
            "/api/auth/register",
            json={"username": " Second_User ", "password": "OtherPassword!2026"},
        )
        self.assertEqual(dup.status_code, 409)

        # Both the original store_admin AND the newly registered second_user persist and can log in repeatedly.
        self._login("store_admin", _TEST_PASSWORD)
        self._login("second_user", "SecondUserPassword!2026")
        self._login("STORE_ADMIN", _TEST_PASSWORD)

    def test_login_rate_limiting_and_logout_revocation(self):
        for _ in range(5):
            r = self.client.post(
                "/api/auth/login",
                json={"username": "store_admin", "password": "wrong-password-123"},
            )
            self.assertEqual(r.status_code, 401)

        blocked = self.client.post(
            "/api/auth/login",
            json={"username": "store_admin", "password": _TEST_PASSWORD},
        )
        self.assertEqual(blocked.status_code, 429)

        auth_router._login_failures.clear()
        headers = self._login()
        # Cookie auth works without header too.
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)

        out = self.client.post("/api/auth/logout", headers=headers)
        self.assertEqual(out.status_code, 200)
        # Both previous bearer token and cookie must now be rejected.
        self.assertEqual(self.client.get("/api/auth/me", headers=headers).status_code, 401)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_staff_lifecycle_self_password_and_rbac(self):
        admin_headers = self._login()
        created = self.client.post(
            "/api/auth/users",
            headers=admin_headers,
            json={"username": "counter_staff", "password": "StaffPassword!2026"},
        )
        self.assertEqual(created.status_code, 201)
        staff_id = created.json()["id"]

        staff_headers = self._login("counter_staff", "StaffPassword!2026")
        self.assertEqual(self.client.get("/api/auth/users", headers=staff_headers).status_code, 403)

        # Staff changes own password.
        changed = self.client.patch(
            "/api/auth/me/password",
            headers=staff_headers,
            json={"current_password": "StaffPassword!2026", "new_password": "StaffNewPassword!2026"},
        )
        self.assertEqual(changed.status_code, 200, changed.text)
        # Old staff token revoked immediately.
        self.assertEqual(self.client.get("/api/auth/me", headers=staff_headers).status_code, 401)
        staff_headers = self._login("counter_staff", "StaffNewPassword!2026")

        # Admin cannot disable self, CAN disable staff, revoking staff token immediately.
        me_id = self.client.get("/api/auth/me", headers=admin_headers).json()["id"]
        self.assertEqual(
            self.client.patch(
                f"/api/auth/users/{me_id}", headers=admin_headers, json={"is_active": False}
            ).status_code,
            400,
        )
        dis = self.client.patch(
            f"/api/auth/users/{staff_id}", headers=admin_headers, json={"is_active": False}
        )
        self.assertEqual(dis.status_code, 200)
        self.assertFalse(dis.json()["is_active"])
        self.assertEqual(self.client.get("/api/auth/me", headers=staff_headers).status_code, 401)

    def test_billing_rounding_auto_invoice_returns_and_void(self):
        headers = self._login()
        next_no = self.client.get("/api/billing/next-invoice-no", headers=headers)
        self.assertEqual(next_no.status_code, 200)
        self.assertTrue(next_no.json()["invoice_no"].endswith("-0001"))

        med = self.client.post(
            "/api/medicines",
            headers=headers,
            json={"name": "Paracetamol 500", "price": 10.0, "threshold_qty": 5},
        )
        self.assertEqual(med.status_code, 201, med.text)
        med_id = med.json()["id"]

        future_exp = (date.today() + timedelta(days=120)).isoformat()
        batch = self.client.post(
            "/api/batches",
            headers=headers,
            json={
                "medicine_id": med_id,
                "batch_no": "B-101",
                "expiry_date": future_exp,
                "quantity": 10,
                "mrp": 12.0,
                "rate": 10.15,
                "sgst_percent": 6.0,
                "cgst_percent": 6.0,
            },
        )
        self.assertEqual(batch.status_code, 201, batch.text)
        batch_id = batch.json()["id"]

        # Create UPI bill: qty=3, rate=10.15, dis=5% -> subtotal=28.93, sgst=1.74, cgst=1.74 -> 32.41
        bill_payload = {
            "invoice_no": next_no.json()["invoice_no"],
            "seller_name": "SHREE SHYAM MEDICAL STORE",
            "seller_address": "Bidhauli, Dehradun",
            "seller_phone": "9999999999",
            "seller_dl_numbers": "UA-DEH-142081",
            "pharmacist_name": "Drx. LAKKI",
            "pharmacist_qualification": "B. PHARMA",
            "cases": 1,
            "cr_dr_note": "0.00",
            "payment_method": "upi",
            "items": [{"batch_id": batch_id, "qty": 3, "free_qty": 1, "rate": "10.15", "dis_percent": "5"}],
        }
        bill_resp = self.client.post("/api/billing/bills", headers=headers, json=bill_payload)
        self.assertEqual(bill_resp.status_code, 201, bill_resp.text)
        bill_data = bill_resp.json()
        self.assertEqual(bill_data["subtotal"], "28.93")
        self.assertEqual(bill_data["grand_total"], "32.41")
        self.assertEqual(bill_data["payment_method"], "upi")

        # Next invoice auto-increments to -0002.
        next_no2 = self.client.get("/api/billing/next-invoice-no", headers=headers)
        self.assertTrue(next_no2.json()["invoice_no"].endswith("-0002"))

        # Duplicate invoice_no rejected with 409.
        self.assertEqual(
            self.client.post("/api/billing/bills", headers=headers, json=bill_payload).status_code, 409
        )

        # Partial return of 1 unit out of 3 sold restores batch from 6 -> 7 and refunds 10.80.
        bill_item_id = bill_data["items"][0]["id"]
        ret_resp = self.client.post(
            f"/api/billing/bills/{bill_data['id']}/returns",
            headers=headers,
            json={"reason": "Customer returned 1 strip", "items": [{"bill_item_id": bill_item_id, "qty": 1}]},
        )
        self.assertEqual(ret_resp.status_code, 201, ret_resp.text)
        self.assertEqual(ret_resp.json()["items"][0]["returned_qty"], 1)
        self.assertEqual(ret_resp.json()["returns"][0]["refund_amount"], "10.80")

        # Stock is now 7, over-returning 3 more must fail (409), voiding partially returned bill fails (409).
        inv = self.client.get("/api/billing/inventory?search=B-101", headers=headers)
        self.assertEqual(inv.json()[0]["quantity"], 7)
        self.assertEqual(
            self.client.post(
                f"/api/billing/bills/{bill_data['id']}/returns",
                headers=headers,
                json={"reason": "Too many", "items": [{"bill_item_id": bill_item_id, "qty": 3}]},
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(
                f"/api/billing/bills/{bill_data['id']}/void?reason=Void%20blocked", headers=headers
            ).status_code,
            409,
        )

        # Dashboard summary reflects net UPI sales (32.41 - 10.80 = 21.61).
        summary = self.client.get("/api/dashboard/summary", headers=headers).json()
        self.assertEqual(summary["sales_today"], 21.61)
        self.assertEqual(summary["sales_by_method"]["upi"], 21.61)

        # Medicine with sales history cannot be deleted (409), whereas an unbilled medicine with batches CAN be deleted (204).
        self.assertEqual(self.client.delete(f"/api/medicines/{med_id}", headers=headers).status_code, 409)
        unbilled = self.client.post(
            "/api/medicines", headers=headers, json={"name": "Unused Med", "price": 5.0, "threshold_qty": 2}
        ).json()
        self.client.post(
            "/api/batches",
            headers=headers,
            json={"medicine_id": unbilled["id"], "batch_no": "UN-1", "expiry_date": future_exp, "quantity": 5},
        )
        self.assertEqual(self.client.delete(f"/api/medicines/{unbilled['id']}", headers=headers).status_code, 204)

        # Full void works cleanly on a bill without partial returns.
        bill2_payload = {**bill_payload, "invoice_no": next_no2.json()["invoice_no"], "payment_method": "cash",
                         "items": [{"batch_id": batch_id, "qty": 2, "free_qty": 0, "rate": "10.15", "dis_percent": "0"}]}
        bill2 = self.client.post("/api/billing/bills", headers=headers, json=bill2_payload)
        self.assertEqual(bill2.status_code, 201)
        void_resp = self.client.post(
            f"/api/billing/bills/{bill2.json()['id']}/void?reason=Customer%20cancelled", headers=headers
        )
        self.assertEqual(void_resp.status_code, 200)
        self.assertEqual(void_resp.json()["status"], "voided")
        self.assertEqual(self.client.get("/api/billing/inventory?search=B-101", headers=headers).json()[0]["quantity"], 7)

    def test_expired_batch_cannot_be_sold(self):
        headers = self._login()
        med = self.client.post(
            "/api/medicines",
            headers=headers,
            json={"name": "Expired Syrup", "price": 50.0, "threshold_qty": 2},
        ).json()
        past_exp = (date.today() - timedelta(days=2)).isoformat()
        batch = self.client.post(
            "/api/batches",
            headers=headers,
            json={"medicine_id": med["id"], "batch_no": "EXP-1", "expiry_date": past_exp, "quantity": 5},
        ).json()

        resp = self.client.post(
            "/api/billing/bills",
            headers=headers,
            json={
                "invoice_no": "INV-EXP",
                "seller_name": "Shop",
                "seller_address": "Addr",
                "seller_phone": "123",
                "seller_dl_numbers": "DL-1",
                "pharmacist_name": "Pharm",
                "pharmacist_qualification": "B.Pharm",
                "items": [{"batch_id": batch["id"], "qty": 1, "rate": "50.00"}],
            },
        )
        self.assertEqual(resp.status_code, 409)

    def test_csv_import_preview_commit_and_calendar_forecast(self):
        headers = self._login()
        future_exp = (date.today() + timedelta(days=15)).isoformat()
        csv_bytes = (
            "medicine_name,company,price,threshold_qty,batch_no,expiry_date,quantity\n"
            f"Amoxicillin 250,Cipla,45.5,10,AMX-01,{future_exp},20\n"
        ).encode("utf-8")

        preview = self.client.post(
            "/api/imports/preview",
            headers=headers,
            files={"file": ("stock.csv", io.BytesIO(csv_bytes), "text/csv")},
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["rows"], 1)

        commit = self.client.post(
            "/api/imports/commit",
            headers=headers,
            files={"file": ("stock.csv", io.BytesIO(csv_bytes), "text/csv")},
        )
        self.assertEqual(commit.status_code, 200, commit.text)
        self.assertEqual(commit.json(), {"medicines_created": 1, "batches_created": 1})

        dup_commit = self.client.post(
            "/api/imports/commit",
            headers=headers,
            files={"file": ("stock.csv", io.BytesIO(csv_bytes), "text/csv")},
        )
        self.assertEqual(dup_commit.status_code, 409)

        month_str = future_exp[:7]
        cal = self.client.get(f"/api/calendar/events?month={month_str}", headers=headers)
        self.assertEqual(cal.status_code, 200)
        self.assertEqual(len(cal.json()), 1)

        meds = self.client.get("/api/medicines", headers=headers).json()
        fc = self.client.get(f"/api/forecast/{meds[0]['id']}", headers=headers)
        self.assertEqual(fc.status_code, 200)
        self.assertEqual(fc.json()["current_stock"], 20)

    def test_password_reset_flow(self):
        with patch.object(settings, "password_reset_email", "owner@example.com"), patch.object(
            settings, "smtp_from_email", "noreply@example.com"
        ), patch.object(settings, "smtp_host", "smtp.example.com"), patch.object(
            settings, "smtp_username", "mailer"
        ), patch.object(settings, "smtp_password", "secret"), patch.object(
            settings, "smtp_starttls", True
        ):
            status_resp = self.client.get("/api/auth/password-reset/status")
            self.assertEqual(status_resp.status_code, 200)
            self.assertTrue(status_resp.json()["enabled"])

            sent_codes = []
            with patch.object(
                auth_router,
                "_send_reset_email",
                side_effect=lambda _to, code: sent_codes.append(code),
            ):
                forgot = self.client.post(
                    "/api/auth/forgot-password", json={"username": "store_admin"}
                )
                self.assertEqual(forgot.status_code, 200)
            self.assertEqual(len(sent_codes), 1)

            reset = self.client.post(
                "/api/auth/reset-password",
                json={
                    "username": "store_admin",
                    "code": sent_codes[0],
                    "new_password": "NewStrongPassword!2026",
                },
            )
            self.assertEqual(reset.status_code, 200, reset.text)

            self._login("store_admin", "NewStrongPassword!2026")
            old_try = self.client.post(
                "/api/auth/login",
                json={"username": "store_admin", "password": _TEST_PASSWORD},
            )
            self.assertEqual(old_try.status_code, 401)

    def test_store_settings_inclusive_igst_draft_and_fefo_allocate(self):
        headers = self._login()
        cfg = self.client.get("/api/settings", headers=headers)
        self.assertEqual(cfg.status_code, 200)
        self.assertEqual(cfg.json()["invoice_prefix"], "SSM")

        upd = self.client.patch(
            "/api/settings",
            headers=headers,
            json={"gstin": "05AABCU9603R1ZM", "default_tax_mode": "inclusive", "invoice_prefix": "SSMS"},
        )
        self.assertEqual(upd.status_code, 200, upd.text)
        self.assertEqual(upd.json()["gstin"], "05AABCU9603R1ZM")

        med = self.client.post("/api/medicines", headers=headers, json={"name": "Azithro 500", "price": 112.0, "threshold_qty": 3}).json()
        exp1 = (date.today() + timedelta(days=30)).isoformat()
        exp2 = (date.today() + timedelta(days=90)).isoformat()
        b1 = self.client.post(
            "/api/batches", headers=headers,
            json={"medicine_id": med["id"], "batch_no": "AZ-1", "expiry_date": exp1, "quantity": 4, "mrp": 112.0, "rate": 112.0, "purchase_rate": 80.0, "sgst_percent": 6.0, "cgst_percent": 6.0},
        ).json()
        b2 = self.client.post(
            "/api/batches", headers=headers,
            json={"medicine_id": med["id"], "batch_no": "AZ-2", "expiry_date": exp2, "quantity": 10, "mrp": 112.0, "rate": 112.0, "purchase_rate": 80.0, "sgst_percent": 6.0, "cgst_percent": 6.0},
        ).json()

        # FEFO allocate 7 units -> 4 from AZ-1 + 3 from AZ-2
        alloc = self.client.post("/api/billing/allocate", headers=headers, json={"medicine_id": med["id"], "qty": 7})
        self.assertEqual(alloc.status_code, 200, alloc.text)
        self.assertEqual([(r["batch_id"], r["allocated_qty"]) for r in alloc.json()], [(b1["id"], 4), (b2["id"], 3)])

        # Hold draft bill does not deduct stock
        draft_payload = {
            "invoice_no": "DRAFT-101",
            "seller_name": "SHREE SHYAM MEDICAL STORE",
            "seller_address": "Bidhauli",
            "seller_phone": "8077646448",
            "seller_gstin": "05AABCU9603R1ZM",
            "seller_dl_numbers": "UA-DEH-142081",
            "pharmacist_name": "Drx. LAKKI",
            "pharmacist_qualification": "B. PHARMA",
            "tax_mode": "inclusive",
            "is_igst": True,
            "buyer_gstin": "07AAACB1234F1Z5",
            "payment_method": "cash",
            "items": [{"batch_id": b1["id"], "qty": 2, "rate": "112.00", "igst_percent": "12"}],
        }
        draft = self.client.post("/api/billing/bills/draft", headers=headers, json=draft_payload)
        self.assertEqual(draft.status_code, 201, draft.text)
        self.assertEqual(draft.json()["status"], "draft")
        self.assertEqual(draft.json()["subtotal"], "200.00")
        self.assertEqual(draft.json()["igst_payable"], "24.00")
        self.assertEqual(draft.json()["grand_total"], "224.00")

        # Stock untouched until finalized
        self.assertEqual(self.client.get(f"/api/stock?search=Azithro", headers=headers).json()[0]["quantity"], 14)

        # Finalize draft into completed bill
        final_resp = self.client.post(
            "/api/billing/bills", headers=headers,
            json={**draft_payload, "invoice_no": "SSMS-2026-0001", "draft_bill_id": draft.json()["id"]},
        )
        self.assertEqual(final_resp.status_code, 201, final_resp.text)
        self.assertEqual(final_resp.json()["grand_total"], "224.00")
        self.assertEqual(self.client.get(f"/api/stock?search=Azithro", headers=headers).json()[0]["quantity"], 12)

    def test_inventory_filters_batch_edit_delete_and_notifications_summary(self):
        headers = self._login()
        med = self.client.post(
            "/api/medicines", headers=headers,
            json={"name": "Dolo 650", "generic_salt": "Paracetamol", "barcode": "8901234567", "category": "tablet", "price": 30.0, "threshold_qty": 10},
        ).json()
        exp = (date.today() + timedelta(days=20)).isoformat()
        batch = self.client.post(
            "/api/batches", headers=headers,
            json={"medicine_id": med["id"], "batch_no": "DL-01", "expiry_date": exp, "quantity": 5, "purchase_rate": 20.0, "rate": 28.0, "shelf_section": "R-04"},
        ).json()

        # Search by salt, barcode, or shelf returns Dolo 650 with X-Total-Count
        for term in ("Paracetamol", "8901234567", "R-04"):
            res = self.client.get(f"/api/stock?search={term}&status=low_stock&category=tablet", headers=headers)
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.headers.get("X-Total-Count"), "1")
            self.assertEqual(res.json()[0]["name"], "Dolo 650")

        # Edit batch metadata (PATCH) and delete unbilled batch (DELETE)
        upd = self.client.patch(f"/api/batches/{batch['id']}", headers=headers, json={"shelf_section": "R-09", "purchase_rate": 21.5})
        self.assertEqual(upd.status_code, 200, upd.text)
        self.assertEqual(upd.json()["shelf_section"], "R-09")

        notif = self.client.get("/api/notifications/summary", headers=headers)
        self.assertEqual(notif.status_code, 200)
        self.assertEqual(notif.json()["near_expiry_batches"], 1)

        # Adjusting batch down to 0 quantity must still serialize cleanly in GET /api/batches
        zeroed = self.client.post(f"/api/batches/{batch['id']}/adjust", headers=headers, json={"quantity_delta": -5, "reason": "Sold/removed"})
        self.assertEqual(zeroed.status_code, 200, zeroed.text)
        self.assertEqual(zeroed.json()["quantity"], 0)
        listed = self.client.get(f"/api/batches?medicine_id={med['id']}", headers=headers)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()[0]["quantity"], 0)

        self.assertEqual(self.client.delete(f"/api/batches/{batch['id']}", headers=headers).status_code, 204)

    def test_customer_credit_ledger_and_schedule_h1_compliance(self):
        headers = self._login()
        med_h1 = self.client.post(
            "/api/medicines", headers=headers,
            json={"name": "Alprazolam 0.5", "schedule_type": "H1", "price": 40.0, "threshold_qty": 2},
        ).json()
        exp = (date.today() + timedelta(days=100)).isoformat()
        batch = self.client.post(
            "/api/batches", headers=headers,
            json={"medicine_id": med_h1["id"], "batch_no": "ALP-1", "expiry_date": exp, "quantity": 10, "rate": 40.0},
        ).json()

        base_bill = {
            "invoice_no": "CR-001",
            "seller_name": "SHREE SHYAM MEDICAL STORE",
            "seller_address": "Bidhauli",
            "seller_phone": "8077646448",
            "seller_dl_numbers": "UA-DEH-142081",
            "pharmacist_name": "Drx. LAKKI",
            "pharmacist_qualification": "B. PHARMA",
            "payment_method": "credit",
            "amount_paid": "20.00",
            "items": [{"batch_id": batch["id"], "qty": 2, "rate": "40.00"}],
        }
        # Missing customer & doctor fails 422
        self.assertEqual(self.client.post("/api/billing/bills", headers=headers, json=base_bill).status_code, 422)

        # With customer and doctor succeeds & tracks balance due (80 - 20 = 60)
        ok_bill = self.client.post(
            "/api/billing/bills", headers=headers,
            json={**base_bill, "customer_name": "Ramesh Kumar", "customer_phone": "9876543210", "doctor_name": "Dr. Verma"},
        )
        self.assertEqual(ok_bill.status_code, 201, ok_bill.text)
        bill_json = ok_bill.json()
        self.assertEqual(bill_json["balance_due"], "60.00")
        cust_id = bill_json["customer_id"]

        # Schedule H1 register includes this sale
        reg = self.client.get("/api/reports/schedule-register?schedule_type=H1", headers=headers)
        self.assertEqual(reg.status_code, 200)
        self.assertEqual(len(reg.json()), 1)
        self.assertEqual(reg.json()[0]["doctor_name"], "Dr. Verma")

        # Customer repayment settles 40 -> 20 remaining
        pay = self.client.post(
            f"/api/customers/{cust_id}/payments", headers=headers,
            json={"amount": "40.00", "payment_method": "upi", "reference": "UTR-123"},
        )
        self.assertEqual(pay.status_code, 201, pay.text)
        self.assertEqual(pay.json()["remaining_balance"], "20.00")

    def test_suppliers_purchase_orders_returns_and_xlsx_import(self):
        import openpyxl

        headers = self._login()
        sup = self.client.post(
            "/api/suppliers", headers=headers,
            json={"name": "MedLife Distributors", "phone": "9988776655", "gstin": "05AAACM1234A1Z5", "payment_terms_days": 30},
        )
        self.assertEqual(sup.status_code, 201, sup.text)
        sup_id = sup.json()["id"]

        med = self.client.post(
            "/api/medicines", headers=headers, json={"name": "Cefixime 200", "price": 120.0, "threshold_qty": 5}
        ).json()
        po = self.client.post(
            "/api/purchase-orders", headers=headers,
            json={"supplier_id": sup_id, "items": [{"medicine_id": med["id"], "ordered_qty": 20, "expected_purchase_rate": 85.0}]},
        )
        self.assertEqual(po.status_code, 201, po.text)
        po_id = po.json()["id"]

        exp = (date.today() + timedelta(days=180)).isoformat()
        rec = self.client.post(
            f"/api/purchase-orders/{po_id}/receive", headers=headers,
            json={
                "invoice_number": "SUP-INV-99",
                "total_amount": "1700.00",
                "items": [{"medicine_id": med["id"], "batch_no": "CFX-1", "expiry_date": exp, "quantity": 20, "purchase_rate": 85.0, "rate": 115.0}],
            },
        )
        self.assertEqual(rec.status_code, 200, rec.text)
        self.assertEqual(self.client.get("/api/stock?search=Cefixime", headers=headers).json()[0]["quantity"], 20)

        # Pay supplier partial ₹700 -> ₹1000 due
        pay = self.client.post(f"/api/suppliers/{sup_id}/payments", headers=headers, json={"amount": "700.00", "payment_method": "bank"})
        self.assertEqual(pay.status_code, 201, pay.text)
        self.assertEqual(pay.json()["remaining_balance"], "1000.00")

        # Purchase return of 2 units reduces stock from 20 -> 18
        batch_id = self.client.get(f"/api/batches?medicine_id={med['id']}", headers=headers).json()[0]["id"]
        pr = self.client.post("/api/purchase-returns", headers=headers, json={"batch_id": batch_id, "quantity": 2, "reason": "Damaged strip"})
        self.assertEqual(pr.status_code, 201)
        self.assertEqual(pr.json()["remaining_quantity"], 18)

        # XLSX import + duplicate_mode=add_qty
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["medicine_name", "company", "price", "threshold_qty", "batch_no", "expiry_date", "quantity", "purchase_rate"])
        ws.append(["Cefixime 200", "Alkem", 120.0, 5, "CFX-1", exp, 5, 85.0])
        buf = io.BytesIO()
        wb.save(buf)
        xlsx_bytes = buf.getvalue()

        imp = self.client.post(
            "/api/imports/commit", headers=headers,
            data={"supplier_id": str(sup_id), "duplicate_mode": "add_qty"},
            files={"file": ("stock.xlsx", io.BytesIO(xlsx_bytes), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        self.assertEqual(imp.status_code, 200, imp.text)
        self.assertEqual(self.client.get("/api/stock?search=Cefixime", headers=headers).json()[0]["quantity"], 23)

    def test_reports_gst_profit_valuation_and_calendar_reminders(self):
        headers = self._login()
        med = self.client.post("/api/medicines", headers=headers, json={"name": "Pan-D", "price": 150.0, "threshold_qty": 5}).json()
        exp = (date.today() + timedelta(days=90)).isoformat()
        batch = self.client.post(
            "/api/batches", headers=headers,
            json={"medicine_id": med["id"], "batch_no": "PD-1", "expiry_date": exp, "quantity": 10, "hsn": "300490", "purchase_rate": 90.0, "rate": 120.0, "sgst_percent": 6.0, "cgst_percent": 6.0},
        ).json()

        self.client.post(
            "/api/billing/bills", headers=headers,
            json={
                "invoice_no": "RPT-001", "seller_name": "Shop", "seller_address": "Addr", "seller_phone": "123",
                "seller_dl_numbers": "DL-1", "pharmacist_name": "Pharm", "pharmacist_qualification": "B.Pharm",
                "items": [{"batch_id": batch["id"], "qty": 2, "rate": "120.00"}],
            },
        )
        profit = self.client.get("/api/reports/profit-margin", headers=headers)
        self.assertEqual(profit.status_code, 200)
        self.assertEqual(profit.json()["net_taxable_revenue"], 240.0)
        self.assertEqual(profit.json()["known_cogs"], 180.0)
        self.assertEqual(profit.json()["gross_profit"], 60.0)

        gst = self.client.get("/api/reports/gst", headers=headers)
        self.assertEqual(gst.status_code, 200)
        self.assertEqual(gst.json()["hsn_summary"][0]["hsn"], "300490")
        self.assertEqual(gst.json()["hsn_summary"][0]["total_tax"], 28.8)

        val = self.client.get("/api/reports/valuation", headers=headers)
        self.assertEqual(val.status_code, 200)
        self.assertEqual(val.json()["active_cost_value"], 720.0)

        plan = self.client.get("/api/reports/reorder-plan", headers=headers)
        self.assertEqual(plan.status_code, 200)
        self.assertGreaterEqual(len(plan.json()), 1)

        rem_date = date.today().isoformat()
        rem = self.client.post(
            "/api/calendar/reminders", headers=headers,
            json={"reminder_date": rem_date, "title": "Renew DL", "category": "license"},
        )
        self.assertEqual(rem.status_code, 201)
        events = self.client.get(f"/api/calendar/events?month={rem_date[:7]}", headers=headers).json()
        self.assertTrue(any(e.get("type") == "reminder" and e["title"] == "Renew DL" for e in events))

    def test_rbac_cashier_audit_and_backup(self):
        admin_headers = self._login()
        # Admin creates a cashier account with recovery email
        cashier = self.client.post(
            "/api/auth/users", headers=admin_headers,
            json={"username": "front_cashier", "password": "CashierStrong!2026", "role": "cashier", "email": "cashier@example.com"},
        )
        self.assertEqual(cashier.status_code, 201, cashier.text)
        self.assertEqual(cashier.json()["role"], "cashier")
        cashier_headers = self._login("front_cashier", "CashierStrong!2026")

        # Cashier cannot create/delete medicines, view profit report, or download backup
        self.assertEqual(
            self.client.post("/api/medicines", headers=cashier_headers, json={"name": "Blocked Med", "price": 10.0}).status_code,
            403,
        )
        self.assertEqual(self.client.get("/api/reports/profit-margin", headers=cashier_headers).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/backup/download", headers=cashier_headers).status_code, 403)

        # Admin creates medicine + batch, cashier creates bill, cashier cannot void bill (403)
        med = self.client.post("/api/medicines", headers=admin_headers, json={"name": "Crocin", "price": 20.0}).json()
        exp = (date.today() + timedelta(days=90)).isoformat()
        batch = self.client.post(
            "/api/batches", headers=admin_headers,
            json={"medicine_id": med["id"], "batch_no": "CR-1", "expiry_date": exp, "quantity": 10, "rate": 20.0},
        ).json()
        bill = self.client.post(
            "/api/billing/bills", headers=cashier_headers,
            json={
                "invoice_no": "CSH-1", "seller_name": "Shop", "seller_address": "Addr", "seller_phone": "123",
                "seller_dl_numbers": "DL-1", "pharmacist_name": "Pharm", "pharmacist_qualification": "B.Pharm",
                "items": [{"batch_id": batch["id"], "qty": 1, "rate": "20.00"}],
            },
        )
        self.assertEqual(bill.status_code, 201, bill.text)
        bill_id = bill.json()["id"]
        self.assertEqual(
            self.client.post(f"/api/billing/bills/{bill_id}/void?reason=Mistake", headers=cashier_headers).status_code,
            403,
        )

        # Audit logs record creator and backup downloads valid JSON
        audit_b = self.client.get("/api/audit/bills", headers=admin_headers)
        self.assertEqual(audit_b.status_code, 200)
        self.assertEqual(audit_b.json()[0]["created_by"], "front_cashier")

        audit_m = self.client.get("/api/audit/stock-movements?movement_type=sale", headers=admin_headers)
        self.assertEqual(audit_m.status_code, 200)
        self.assertEqual(audit_m.json()[0]["username"], "front_cashier")

        backup = self.client.get("/api/admin/backup/download", headers=admin_headers)
        self.assertEqual(backup.status_code, 200)
        self.assertIn("medicines", backup.json())
        self.assertIn("bills", backup.json())

    def test_pdf_import_preview_returns_page_image_and_commits_reviewed_rows(self):
        import pymupdf

        headers = self._login()
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((50, 72), "Paracetamol 500mg B101 12/2027 5 10.00")
        pdf_bytes = doc.tobytes()
        doc.close()

        prev = self.client.post(
            "/api/imports/preview",
            headers=headers,
            files={"file": ("invoice.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        )
        self.assertEqual(prev.status_code, 200, prev.text)
        data = prev.json()
        self.assertEqual(data["format"], "pdf")
        self.assertEqual(len(data["page_images"]), 1)
        self.assertTrue(data["page_images"][0].startswith("data:image/jpeg;base64,"))
        self.assertGreaterEqual(data["count"], 1)

        commit = self.client.post(
            "/api/imports/commit",
            headers=headers,
            data={"reviewed_rows": json.dumps(data["rows"])},
            files={"file": ("invoice.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        )
        self.assertEqual(commit.status_code, 200, commit.text)
        self.assertEqual(commit.json(), {"medicines_created": 1, "batches_created": 1})

    def test_auto_import_typed_pdf_and_handwritten_vision_flow(self):
        import pymupdf
        from PIL import Image

        headers = self._login()
        med = self.client.post(
            "/api/medicines",
            headers=headers,
            json={"name": "Paracetamol 500mg", "brand_name": "Crocin", "company": "GSK", "price": 25.0, "threshold_qty": 10},
        ).json()
        exp = (date.today() + timedelta(days=180)).isoformat()
        self.client.post(
            "/api/batches",
            headers=headers,
            json={"medicine_id": med["id"], "batch_no": "CRC-01", "expiry_date": exp, "quantity": 10},
        )

        # 1. Typed digital slip PDF without batch/expiry -> matches existing medicine & increments active batch automatically.
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((50, 72), "Medicine Name | Brand | Qty\nParacetamol 500 mg | Crocin | 5")
        typed_pdf = doc.tobytes()
        doc.close()

        auto1 = self.client.post(
            "/api/imports/auto",
            headers=headers,
            files={"file": ("typed_slip.pdf", io.BytesIO(typed_pdf), "application/pdf")},
        )
        self.assertEqual(auto1.status_code, 200, auto1.text)
        res1 = auto1.json()
        self.assertEqual(res1["extractor_used"], "digital")
        self.assertEqual(res1["batches_updated"], 1)
        self.assertEqual(self.client.get("/api/stock?search=Paracetamol", headers=headers).json()[0]["quantity"], 15)

        # Duplicate exact file blocked unless force_reimport=true
        dup = self.client.post(
            "/api/imports/auto",
            headers=headers,
            files={"file": ("typed_slip.pdf", io.BytesIO(typed_pdf), "application/pdf")},
        )
        self.assertEqual(dup.status_code, 409)

        # 2. Handwritten image / scan extracted via Gemini Vision (mocked structured JSON response)
        img_buf = io.BytesIO()
        Image.new("RGB", (320, 120), color="white").save(img_buf, format="PNG")
        png_bytes = img_buf.getvalue()

        fake_vision_json = json.dumps({
            "supplier_name": "Handwritten Note",
            "document_number": None,
            "items": [
                {"medicine_name": "Paracetamol 500 mg", "brand_name": "Crocin", "quantity": 5, "confidence": 0.96},
                {"medicine_name": "Azithromycin 500mg", "brand_name": "Azee", "quantity": 8, "price": 110.0, "confidence": 0.94},
            ],
        })

        class _FakeModels:
            def generate_content(self, **_kwargs):
                return type("_Resp", (), {"text": fake_vision_json})()

        class _FakeClient:
            def __init__(self, **_kwargs):
                self.models = _FakeModels()

        with patch.object(settings, "gemini_api_key", "test-gemini-key"), patch("google.genai.Client", _FakeClient):
            auto2 = self.client.post(
                "/api/imports/auto",
                headers=headers,
                files={"file": ("handwritten.png", io.BytesIO(png_bytes), "image/png")},
            )
        self.assertEqual(auto2.status_code, 200, auto2.text)
        res2 = auto2.json()
        self.assertEqual(res2["extractor_used"], "gemini_vision")
        self.assertEqual(res2["medicines_created"], 1)
        self.assertEqual(res2["batches_updated"], 1)
        self.assertEqual(res2["auto_batches_created"], 1)
        self.assertTrue(any("AUTO-" in w for w in res2["warnings"]))
        self.assertEqual(self.client.get("/api/stock?search=Paracetamol", headers=headers).json()[0]["quantity"], 20)
        self.assertEqual(self.client.get("/api/stock?search=Azithromycin", headers=headers).json()[0]["quantity"], 8)

        history = self.client.get("/api/imports/history", headers=headers)
        self.assertEqual(history.status_code, 200)
        self.assertGreaterEqual(len(history.json()), 2)

    def test_watch_folder_auto_ingests_inbox_file(self):
        import time
        import app.services.import_watcher as import_watcher

        headers = self._login()
        csv_bytes = b"medicine_name,company,quantity\nDolo 650,Micro Labs,12\n"
        with tempfile.TemporaryDirectory() as tmp:
            watch_root = Path(tmp)
            inbox = watch_root / "inbox"
            inbox.mkdir(parents=True, exist_ok=True)
            slip = inbox / "morning_note.csv"
            slip.write_bytes(csv_bytes)
            old_time = time.time() - 5
            os.utime(slip, (old_time, old_time))

            with patch.object(import_watcher, "SessionLocal", self._session_local):
                processed_count = import_watcher.process_watch_directory_once(watch_root)

            self.assertEqual(processed_count, 1)
            self.assertFalse(slip.exists())
            processed_files = list((watch_root / "processed").glob("*.csv"))
            self.assertEqual(len(processed_files), 1)
            self.assertEqual(self.client.get("/api/stock?search=Dolo", headers=headers).json()[0]["quantity"], 12)

    def test_auto_import_rotates_free_gemini_models_and_keys_on_quota(self):
        from PIL import Image

        headers = self._login()
        img_buf = io.BytesIO()
        Image.new("RGB", (240, 90), color="white").save(img_buf, format="PNG")
        png_bytes = img_buf.getvalue()

        attempts = []

        class _QuotaFallbackModels:
            def generate_content(self, model, **_kwargs):
                attempts.append(model)
                if model == "gemini-3.5-flash-lite":
                    raise RuntimeError("429 RESOURCE_EXHAUSTED")
                return type("_Resp", (), {"text": json.dumps({
                    "items": [{"medicine_name": "Cetirizine 10mg", "brand_name": "Cetzine", "quantity": 6, "confidence": 0.95}],
                })})()

        class _QuotaFallbackClient:
            def __init__(self, **_kwargs):
                self.models = _QuotaFallbackModels()

        with (
            patch.object(settings, "gemini_api_key", "key-one"),
            patch.object(settings, "gemini_vision_model", "gemini-3.5-flash-lite"),
            patch.object(settings, "gemini_fallback_models", "gemini-3.1-flash-lite,gemini-3.6-flash"),
            patch("google.genai.Client", _QuotaFallbackClient),
        ):
            res = self.client.post(
                "/api/imports/auto",
                headers=headers,
                files={"file": ("quota_fallback.png", io.BytesIO(png_bytes), "image/png")},
            )
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual(attempts[:2], ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"])
        self.assertEqual(body["vision_model"], "gemini-3.1-flash-lite")
        self.assertEqual(self.client.get("/api/stock?search=Cetirizine", headers=headers).json()[0]["quantity"], 6)


if __name__ == "__main__":
    unittest.main()
