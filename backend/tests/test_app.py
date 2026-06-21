import importlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

ENV_KEYS = (
    "TIC_DATA_DIR",
    "TIC_UPLOADS_DIR",
    "ADMIN_USERNAME",
    "ADMIN_PASSWORD",
    "ADMIN_PASSWORD_HASH",
    "DISABLE_BOOTSTRAP_ADMIN",
    "EMPLOYEE_PASSWORD_ENCRYPTION_KEY",
    "LOGIN_ATTEMPT_WINDOW_SECONDS",
    "LOGIN_LOCKOUT_SECONDS",
    "LOGIN_MAX_ATTEMPTS",
    "SECRET_KEY",
    "SESSION_COOKIE_SECURE",
    "GOOGLE_DRIVE_BACKUP_ENABLED",
    "GOOGLE_DRIVE_FOLDER_ID",
    "GOOGLE_DRIVE_CLIENT_ID",
    "GOOGLE_DRIVE_CLIENT_SECRET",
    "GOOGLE_DRIVE_REFRESH_TOKEN",
    "GOOGLE_DRIVE_SERVICE_ACCOUNT_JSON",
    "GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE",
    "GOOGLE_DRIVE_BACKUP_DELAY_SECONDS",
    "GOOGLE_DRIVE_ALLOW_MANUAL_RESTORE_OVERWRITE",
    "VERCEL",
    "VERCEL_ENV",
)


class TravelInfoCenterAppTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.data_dir = self.root / "data"
        self.uploads_dir = self.root / "uploads"
        self.previous_env = {key: os.environ.get(key) for key in ENV_KEYS}

        os.environ["TIC_DATA_DIR"] = str(self.data_dir)
        os.environ["TIC_UPLOADS_DIR"] = str(self.uploads_dir)
        os.environ["ADMIN_USERNAME"] = "admin"
        os.environ["ADMIN_PASSWORD"] = "AdminPass123"
        os.environ["EMPLOYEE_PASSWORD_ENCRYPTION_KEY"] = "test-employee-password-key"
        os.environ["SECRET_KEY"] = "test-secret-key"
        os.environ["GOOGLE_DRIVE_BACKUP_ENABLED"] = "false"
        os.environ.pop("ADMIN_PASSWORD_HASH", None)
        os.environ.pop("GOOGLE_DRIVE_FOLDER_ID", None)
        os.environ.pop("GOOGLE_DRIVE_CLIENT_ID", None)
        os.environ.pop("GOOGLE_DRIVE_CLIENT_SECRET", None)
        os.environ.pop("GOOGLE_DRIVE_REFRESH_TOKEN", None)
        os.environ.pop("GOOGLE_DRIVE_SERVICE_ACCOUNT_JSON", None)
        os.environ.pop("GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE", None)
        os.environ.pop("GOOGLE_DRIVE_ALLOW_MANUAL_RESTORE_OVERWRITE", None)
        os.environ.pop("VERCEL", None)
        os.environ.pop("VERCEL_ENV", None)

        self.app_module = None
        self.client = None

    def tearDown(self):
        sys.modules.pop("app", None)
        for key, value in self.previous_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tempdir.cleanup()

    def load_app(self, *, employee_records=None):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if employee_records is not None:
            (self.data_dir / "employees.json").write_text(
                json.dumps(employee_records, indent=2),
                encoding="utf-8",
            )

        sys.modules.pop("app", None)
        self.app_module = importlib.import_module("app")
        self.client = self.app_module.app.test_client()

    def login(self, username="admin", password="AdminPass123"):
        return self.client.post(
            "/api/login",
            json={"username": username, "password": password, "next": "/"},
        )

    def image_upload(self, filename="dashboard.jpg"):
        buffer = io.BytesIO()
        Image.new("RGB", (8, 8), (20, 90, 160)).save(buffer, format="JPEG")
        buffer.seek(0)
        return buffer, filename

    def test_employee_passwords_are_hashed_and_visible_to_admin(self):
        self.load_app()

        admin_login = self.login()
        self.assertEqual(admin_login.status_code, 200)

        create_response = self.client.post(
            "/api/employees",
            json={"username": "Kamal Kishor", "password": "9876543210"},
        )
        self.assertEqual(create_response.status_code, 201)
        created_payload = create_response.get_json()
        self.assertEqual(created_payload["employee"]["password"], "9876543210")
        self.assertNotIn("passwordHash", created_payload["employee"])
        self.assertTrue(created_payload["employee"]["passwordConfigured"])

        list_response = self.client.get("/api/employees")
        self.assertEqual(list_response.status_code, 200)
        employee_payload = list_response.get_json()["employees"][0]
        self.assertEqual(employee_payload["password"], "9876543210")
        self.assertNotIn("passwordHash", employee_payload)
        self.assertTrue(employee_payload["passwordConfigured"])

        stored_employees = json.loads((self.data_dir / "employees.json").read_text(encoding="utf-8"))
        self.assertEqual(len(stored_employees), 1)
        self.assertNotIn("password", stored_employees[0])
        self.assertIn("passwordEncrypted", stored_employees[0])
        self.assertNotEqual(stored_employees[0]["passwordEncrypted"], "9876543210")
        self.assertIn("passwordHash", stored_employees[0])
        self.assertNotEqual(stored_employees[0]["passwordHash"], "9876543210")

        self.client.post("/api/logout")
        employee_login = self.login("Kamal Kishor", "9876543210")
        self.assertEqual(employee_login.status_code, 200)
        self.assertEqual(employee_login.get_json()["role"], "employee")

    def test_admin_login_is_case_insensitive(self):
        self.load_app()

        response = self.login("Admin", "AdminPass123")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["role"], "admin")

    def test_secure_session_cookie_flag_can_be_enabled(self):
        os.environ["SESSION_COOKIE_SECURE"] = "true"
        self.load_app()

        self.assertTrue(self.app_module.app.config["SESSION_COOKIE_SECURE"])

    def test_admin_login_rate_limit_temporarily_locks_the_client(self):
        os.environ["LOGIN_MAX_ATTEMPTS"] = "2"
        os.environ["LOGIN_ATTEMPT_WINDOW_SECONDS"] = "60"
        os.environ["LOGIN_LOCKOUT_SECONDS"] = "60"
        self.load_app()

        first_attempt = self.login(password="wrong-password")
        self.assertEqual(first_attempt.status_code, 401)

        second_attempt = self.login(password="wrong-password")
        self.assertEqual(second_attempt.status_code, 429)
        self.assertIn("Too many login attempts", second_attempt.get_json()["error"])

        locked_attempt = self.login()
        self.assertEqual(locked_attempt.status_code, 429)

    def test_bootstrap_admin_can_be_disabled(self):
        os.environ["DISABLE_BOOTSTRAP_ADMIN"] = "true"
        os.environ["ADMIN_PASSWORD"] = ""
        os.environ["ADMIN_PASSWORD_HASH"] = ""
        os.environ["ADMIN_USERNAME"] = ""

        with self.assertRaises(RuntimeError):
            self.load_app()

    def test_runtime_secrets_file_is_not_created_when_env_is_fully_configured(self):
        self.load_app()

        self.assertFalse((self.data_dir / "runtime_secrets.json").exists())

    def test_plaintext_admin_password_hash_env_is_rejected(self):
        os.environ["ADMIN_PASSWORD"] = ""
        os.environ["ADMIN_PASSWORD_HASH"] = "plain-admin-password"

        with self.assertRaisesRegex(RuntimeError, "ADMIN_PASSWORD_HASH"):
            self.load_app()

    def test_legacy_plaintext_runtime_admin_secret_is_migrated(self):
        os.environ["ADMIN_PASSWORD"] = ""
        os.environ["ADMIN_PASSWORD_HASH"] = ""
        os.environ["DISABLE_BOOTSTRAP_ADMIN"] = "false"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "runtime_secrets.json").write_text(
            json.dumps(
                {
                    "secretKey": "legacy-secret-key",
                    "adminUsername": "admin",
                    "adminPasswordHash": "LegacyAdminPass123",
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        self.load_app()

        self.assertEqual(self.login(password="LegacyAdminPass123").status_code, 200)
        stored_secrets = json.loads((self.data_dir / "runtime_secrets.json").read_text(encoding="utf-8"))
        self.assertNotEqual(stored_secrets["adminPasswordHash"], "LegacyAdminPass123")
        self.assertTrue(stored_secrets["adminPasswordHash"].startswith(("scrypt:", "pbkdf2:", "argon2:")))

    def test_legacy_plaintext_employee_passwords_are_migrated(self):
        self.load_app(
            employee_records=[
                {
                    "username": "Legacy User",
                    "displayName": "Legacy User",
                    "password": "0987654321",
                }
            ]
        )

        employee_login = self.login("Legacy User", "0987654321")
        self.assertEqual(employee_login.status_code, 200)
        self.assertEqual(employee_login.get_json()["role"], "employee")

        stored_employees = json.loads((self.data_dir / "employees.json").read_text(encoding="utf-8"))
        self.assertNotIn("password", stored_employees[0])
        self.assertIn("passwordEncrypted", stored_employees[0])
        self.assertIn("passwordHash", stored_employees[0])

    def test_employee_access_is_limited_to_shared_duty_slip_features(self):
        self.load_app()
        self.assertEqual(self.login().status_code, 200)

        create_response = self.client.post(
            "/api/employees",
            json={"username": "Kamal Kishor", "password": "9876543210"},
        )
        self.assertEqual(create_response.status_code, 201)

        self.client.post("/api/logout")
        employee_login = self.login("Kamal Kishor", "9876543210")
        self.assertEqual(employee_login.status_code, 200)
        self.assertEqual(employee_login.get_json()["role"], "employee")

        self.assertEqual(self.client.get("/api/dashboard").status_code, 200)
        self.assertEqual(self.client.get("/api/cars").status_code, 200)
        self.assertEqual(self.client.get("/api/exports/excel").status_code, 200)
        self.assertEqual(self.client.get("/api/exports/images").status_code, 200)

    def test_user_access_pages_have_correct_permissions(self):
        self.load_app()
        self.assertEqual(self.login().status_code, 200)

        admin_employee_page = self.client.get("/employees.html")
        try:
            self.assertEqual(admin_employee_page.status_code, 200)
        finally:
            admin_employee_page.close()

        create_response = self.client.post(
            "/api/employees",
            json={"username": "Panel User", "password": "9876543210"},
        )
        self.assertEqual(create_response.status_code, 201)

        self.client.post("/api/logout")
        self.assertEqual(self.login("Panel User", "9876543210").status_code, 200)

        user_home = self.client.get("/")
        try:
            self.assertEqual(user_home.status_code, 200)
        finally:
            user_home.close()

        self.assertEqual(self.client.get("/api/dashboard").status_code, 200)
        self.assertEqual(self.client.get("/api/cars").status_code, 200)
        self.assertEqual(self.client.get("/api/employees").status_code, 403)
        self.assertEqual(self.client.get("/employees.html").status_code, 302)
        self.assertEqual(self.client.get("/admin.html").status_code, 302)

    def test_duplicate_user_names_are_allowed_and_passwords_are_editable_by_id(self):
        self.load_app()
        self.assertEqual(self.login().status_code, 200)

        first_response = self.client.post(
            "/api/employees",
            json={"username": "Same Name", "password": "1111111111"},
        )
        self.assertEqual(first_response.status_code, 201)
        second_response = self.client.post(
            "/api/employees",
            json={"username": "Same Name", "password": "2222222222"},
        )
        self.assertEqual(second_response.status_code, 201)

        employees = second_response.get_json()["employees"]
        matching_users = [item for item in employees if item["username"] == "Same Name"]
        self.assertEqual(len(matching_users), 2)
        self.assertNotEqual(matching_users[0]["id"], matching_users[1]["id"])

        second_user = next(item for item in matching_users if item["password"] == "2222222222")
        update_response = self.client.put(
            f"/api/employees/{second_user['id']}",
            json={"username": "Same Name", "password": "3333333333"},
        )
        self.assertEqual(update_response.status_code, 200)

        self.client.post("/api/logout")
        self.assertEqual(self.login("Same Name", "1111111111").status_code, 200)
        self.client.post("/api/logout")
        self.assertEqual(self.login("Same Name", "3333333333").status_code, 200)
        self.client.post("/api/logout")
        self.assertEqual(self.login("Same Name", "2222222222").status_code, 401)

    def test_backup_archive_contains_user_access_fleet_slips_excel_and_images(self):
        self.load_app()
        self.assertEqual(self.login().status_code, 200)

        self.assertEqual(
            self.client.post(
                "/api/employees",
                json={"username": "Backup User", "password": "9876543210"},
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                "/api/cars",
                json={
                    "car_number": "UP65AB1234",
                    "driver_name": "Driver Test",
                    "phone": "+919876543210",
                },
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                "/api/slips",
                json={
                    "carNumber": "UP65AB1234",
                    "guestName": "Guest",
                    "guestMobile": "9876543210",
                    "dutyDate": "2026-03-26",
                    "startTime": "09:00",
                    "reportingPlace": "Airport",
                },
            ).status_code,
            201,
        )

        image_dir = self.uploads_dir / "image"
        image_dir.mkdir(parents=True, exist_ok=True)
        (image_dir / "sample.jpeg").write_bytes(b"sample-image")

        archive_buffer, file_name = self.app_module.build_google_drive_backup_archive()
        self.assertEqual(file_name, "tic-duty-slip-backup-latest.zip")
        with zipfile.ZipFile(archive_buffer) as archive:
            names = set(archive.namelist())

        self.assertIn("data/employees.json", names)
        self.assertIn("data/cars.json", names)
        self.assertIn("data/slips.json", names)
        self.assertIn("data/submissions.json", names)
        self.assertIn("data/travel_info_center_records.xlsx", names)
        self.assertIn("data/fleet_records.xlsx", names)
        self.assertIn("data/employee_records.xlsx", names)
        self.assertIn("uploads/image/sample.jpeg", names)

    def test_numeric_employee_password_does_not_accept_extra_text(self):
        self.load_app()
        self.assertEqual(self.login().status_code, 200)

        create_response = self.client.post(
            "/api/employees",
            json={"username": "Rajeev Sharma", "password": "7309003030"},
        )
        self.assertEqual(create_response.status_code, 201)

        self.client.post("/api/logout")

        valid_login = self.login("Rajeev Sharma", "7309003030")
        self.assertEqual(valid_login.status_code, 200)

        self.client.post("/api/logout")

        invalid_login = self.login("Rajeev Sharma", "Rajeev Sharma 7309003030")
        self.assertEqual(invalid_login.status_code, 401)

    def test_driver_slip_requires_valid_token(self):
        self.load_app()
        self.assertEqual(self.login().status_code, 200)

        car_response = self.client.post(
            "/api/cars",
            json={
                "car_number": "UP65AB1234",
                "driver_name": "Driver Test",
                "phone": "+919876543210",
            },
        )
        self.assertEqual(car_response.status_code, 201)

        slip_response = self.client.post(
            "/api/slips",
            json={
                "carNumber": "UP65AB1234",
                "guestName": "Guest",
                "guestMobile": "9876543210",
                "dutyDate": "2026-03-26",
                "startTime": "09:00",
                "reportingPlace": "Airport",
            },
        )
        self.assertEqual(slip_response.status_code, 201)
        slip = slip_response.get_json()["slip"]
        slip_no = slip["slipNo"]
        driver_token = slip["driverAccessToken"]

        denied_response = self.client.get(f"/api/slips/{slip_no}")
        self.assertEqual(denied_response.status_code, 403)

        allowed_response = self.client.get(f"/api/slips/{slip_no}?token={driver_token}")
        self.assertEqual(allowed_response.status_code, 200)
        self.assertEqual(allowed_response.get_json()["slip"]["slipNo"], slip_no)

    def test_monthly_excel_restores_lost_json_cache_after_restart(self):
        self.load_app()
        self.assertEqual(self.login().status_code, 200)

        car_response = self.client.post(
            "/api/cars",
            json={
                "car_number": "UP65AB1234",
                "driver_name": "Driver Test",
                "phone": "+919876543210",
            },
        )
        self.assertEqual(car_response.status_code, 201)

        slip_response = self.client.post(
            "/api/slips",
            json={
                "carNumber": "UP65AB1234",
                "guestName": "Guest",
                "guestMobile": "9876543210",
                "dutyDate": "2026-03-26",
                "startTime": "09:00",
                "reportingPlace": "Airport",
            },
        )
        self.assertEqual(slip_response.status_code, 201)

        monthly_excels = list(self.data_dir.rglob("travel_info_center_records_*.xlsx"))
        fleet_excels = list(self.data_dir.rglob("fleet_records_*.xlsx"))
        self.assertTrue(monthly_excels)
        self.assertTrue(fleet_excels)
        self.assertTrue(any(path.parent.parent.name == "2026" for path in monthly_excels))
        workbook = self.app_module.read_excel_workbook(monthly_excels[0])
        self.assertNotIn("Fleet", workbook)
        self.assertNotIn("Employees", workbook)
        fleet_workbook = self.app_module.read_excel_workbook(fleet_excels[0])
        self.assertIn("Fleet", fleet_workbook)

        for name in ("cars.json", "slips.json", "submissions.json"):
            (self.data_dir / name).write_text("[]", encoding="utf-8")

        sys.modules.pop("app", None)
        self.app_module = importlib.import_module("app")
        self.client = self.app_module.app.test_client()
        self.assertEqual(self.login().status_code, 200)

        cars_response = self.client.get("/api/cars")
        self.assertEqual(cars_response.status_code, 200)
        self.assertEqual(cars_response.get_json()["cars"][0]["car_number"], "UP65AB1234")

        dashboard_response = self.client.get("/api/dashboard")
        self.assertEqual(dashboard_response.status_code, 200)
        restored_items = dashboard_response.get_json()["items"]
        self.assertEqual(restored_items[0]["slipNo"], "TIC-0001")

    def test_exports_can_download_selected_month_excel_and_images(self):
        self.load_app()
        self.assertEqual(self.login().status_code, 200)

        self.assertEqual(
            self.client.post(
                "/api/cars",
                json={
                    "car_number": "UP65AB1234",
                    "driver_name": "Driver Test",
                    "phone": "+919876543210",
                },
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                "/api/slips",
                json={
                    "carNumber": "UP65AB1234",
                    "guestName": "Guest",
                    "guestMobile": "9876543210",
                    "dutyDate": "2026-03-26",
                    "startTime": "09:00",
                    "reportingPlace": "Airport",
                },
            ).status_code,
            201,
        )

        march_image_dir = self.uploads_dir / "image" / "2026-03" / "TIC-0001"
        april_image_dir = self.uploads_dir / "image" / "2026-04" / "TIC-0002"
        march_image_dir.mkdir(parents=True, exist_ok=True)
        april_image_dir.mkdir(parents=True, exist_ok=True)
        (march_image_dir / "opening_TIC-0001_2026-03-26.jpeg").write_bytes(b"march")
        (april_image_dir / "opening_TIC-0002_2026-04-01.jpeg").write_bytes(b"april")

        excel_response = self.client.get("/api/exports/excel?year=2026&month=3")
        self.assertEqual(excel_response.status_code, 200)
        self.assertIn(
            "travel_info_center_records_2026-03.xlsx",
            excel_response.headers.get("Content-Disposition", ""),
        )

        image_response = self.client.get("/api/exports/images?year=2026&month=3")
        self.assertEqual(image_response.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(image_response.data)) as archive:
            names = set(archive.namelist())
        self.assertIn("image/2026-03/TIC-0001/opening_TIC-0001_2026-03-26.jpeg", names)
        self.assertNotIn("image/2026-04/TIC-0002/opening_TIC-0002_2026-04-01.jpeg", names)

    def test_fleet_list_restores_from_drive_when_cache_is_empty(self):
        self.load_app()
        self.assertEqual(self.login().status_code, 200)
        os.environ["GOOGLE_DRIVE_BACKUP_ENABLED"] = "true"
        os.environ["GOOGLE_DRIVE_FOLDER_ID"] = "drive-folder-id"

        (self.data_dir / "cars.json").write_text("[]", encoding="utf-8")
        restore_calls = []

        def fake_restore(*, force=False):
            restore_calls.append(force)
            (self.data_dir / "cars.json").write_text(
                json.dumps(
                    [
                        {
                            "car_number": "UP65AB1234",
                            "driver_name": "Driver Test",
                            "phone": "+919876543210",
                        }
                    ],
                    indent=2,
                ),
                encoding="utf-8",
            )
            return {"ok": True}

        self.app_module.restore_google_drive_backup = fake_restore

        response = self.client.get("/api/cars")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["cars"][0]["car_number"], "UP65AB1234")
        self.assertEqual(restore_calls, [True])

    def test_driver_can_submit_closing_for_employee_created_slip(self):
        self.load_app()
        self.assertEqual(self.login().status_code, 200)

        self.assertEqual(
            self.client.post(
                "/api/employees",
                json={"username": "Employee One", "password": "9876543210"},
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                "/api/cars",
                json={
                    "car_number": "UP65AB1234",
                    "driver_name": "Driver Test",
                    "phone": "+919876543210",
                },
            ).status_code,
            201,
        )
        self.client.post("/api/logout")

        employee_login = self.login("Employee One", "9876543210")
        self.assertEqual(employee_login.status_code, 200)
        self.assertEqual(employee_login.get_json()["role"], "employee")

        slip_response = self.client.post(
            "/api/slips",
            json={
                "carNumber": "UP65AB1234",
                "guestName": "Guest",
                "guestMobile": "9876543210",
                "dutyDate": "2026-04-19",
                "startTime": "09:00",
                "reportingPlace": "Airport",
            },
        )
        self.assertEqual(slip_response.status_code, 201)
        slip = slip_response.get_json()["slip"]
        slip_no = slip["slipNo"]
        driver_token = slip["driverAccessToken"]
        self.client.post("/api/logout")

        driver_page_response = self.client.get(f"/driver.html?slip={slip_no}&token={driver_token}")
        try:
            self.assertEqual(driver_page_response.status_code, 200)
        finally:
            driver_page_response.close()

        opening_response = self.client.post(
            "/api/driver-submissions",
            data={
                "submissionMode": "opening",
                "driverToken": driver_token,
                "slipNo": slip_no,
                "startMeter": "100",
                "timestamp": "2026-04-19T09:00:00Z",
                "latitude": "25.3176",
                "longitude": "82.9739",
                "address": "Varanasi test address",
                "city": "Varanasi",
                "openingImage": self.image_upload("opening.jpg"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(opening_response.status_code, 201)
        self.assertEqual(opening_response.get_json()["submission"]["submissionStatus"], "opening_saved")

        closing_response = self.client.post(
            "/api/driver-submissions",
            data={
                "submissionMode": "closing",
                "driverToken": driver_token,
                "slipNo": slip_no,
                "closeDate": "2026-04-19",
                "closeTime": "18:00",
                "closeMeter": "140",
                "timestamp": "2026-04-19T18:00:00Z",
                "latitude": "25.3177",
                "longitude": "82.9740",
                "address": "Varanasi closing address",
                "city": "Varanasi",
                "closingImage": self.image_upload("closing.jpg"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(closing_response.status_code, 201)
        self.assertEqual(closing_response.get_json()["submission"]["submissionStatus"], "completed")

    def test_invalid_json_returns_storage_error(self):
        self.load_app()
        self.assertEqual(self.login().status_code, 200)

        (self.data_dir / "employees.json").write_text("{invalid", encoding="utf-8")
        response = self.client.get("/api/employees")
        self.assertEqual(response.status_code, 500)
        self.assertIn("invalid JSON", response.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
