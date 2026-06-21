from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import posixpath
import re
import uuid
import zipfile
from datetime import datetime, timedelta
from functools import wraps
from io import BytesIO
from pathlib import Path
from secrets import compare_digest, token_bytes, token_urlsafe
from threading import RLock, Timer
from typing import Any
from urllib.parse import urlencode, urljoin
from xml.etree import ElementTree
from xml.sax.saxutils import escape as xml_escape

import requests
from flask import Flask, jsonify, redirect, request, send_file, send_from_directory, session
from PIL import Image, ImageOps, UnidentifiedImageError
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename


BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"


def load_env_file(env_file: Path) -> None:
    if not env_file.exists():
        return

    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()

        key, separator, value = line.partition("=")
        key = key.strip()
        if not separator or not key or key in os.environ:
            continue

        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        os.environ[key] = value


load_env_file(ENV_FILE)


def resolve_storage_path(env_name: str, default: Path) -> Path:
    raw = str(os.environ.get(env_name) or "").strip()
    if not raw:
        return default.resolve()

    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = (default.parent / candidate).resolve()
    return candidate


DATA_DIR = resolve_storage_path("TIC_DATA_DIR", BASE_DIR / "data")
UPLOADS_DIR = resolve_storage_path("TIC_UPLOADS_DIR", BASE_DIR / "uploads")
IMAGE_UPLOADS_DIR = UPLOADS_DIR / "image"
PUBLIC_DIR = BASE_DIR.parent / "frontend"
CARS_FILE = DATA_DIR / "cars.json"
EMPLOYEES_FILE = DATA_DIR / "employees.json"
SLIPS_FILE = DATA_DIR / "slips.json"
SUBMISSIONS_FILE = DATA_DIR / "submissions.json"
EXCEL_EXPORT_FILE = DATA_DIR / "travel_info_center_records.xlsx"
FLEET_EXCEL_FILE = DATA_DIR / "fleet_records.xlsx"
EMPLOYEES_EXCEL_FILE = DATA_DIR / "employee_records.xlsx"
SECRETS_FILE = DATA_DIR / "runtime_secrets.json"
GOOGLE_DRIVE_BACKUP_FILE_NAME = "tic-duty-slip-backup-latest.zip"
GOOGLE_DRIVE_EXCEL_FILE_NAME = "travel_info_center_records.xlsx"
GOOGLE_DRIVE_FLEET_EXCEL_FILE_NAME = "fleet_records.xlsx"
GOOGLE_DRIVE_EMPLOYEES_EXCEL_FILE_NAME = "employee_records.xlsx"
GOOGLE_DRIVE_RECORDS_FOLDER_NAME = "monthly-excel-records"
GOOGLE_DRIVE_IMAGES_FOLDER_NAME = "driver-uploaded-images"
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
DEFAULT_EMPLOYEE_ACCOUNTS: list[dict[str, str]] = []
DATA_LOCK = RLock()
BACKUP_LOCK = RLock()
BACKUP_TIMER: Timer | None = None
BACKUP_RUNNING = False
LAST_BACKUP_STATUS: dict[str, Any] = {
    "enabled": False,
    "ok": False,
    "message": "Google Drive backup is not configured.",
    "lastAttemptAt": "",
    "lastSuccessAt": "",
    "lastRestoreAt": "",
    "fileName": "",
    "fileId": "",
}
EMPLOYEE_PASSWORD_ENCRYPTION_PREFIX = "enc-v1:"
MONTH_FOLDER_NAMES = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
MONTHLY_EXCEL_FILE_PREFIX = "travel_info_center_records"
MONTHLY_FLEET_EXCEL_FILE_PREFIX = "fleet_records"
MONTHLY_EMPLOYEES_EXCEL_FILE_PREFIX = "employee_records"
CAR_EXPORT_COLUMNS = [
    ("car_number", "Car Number"),
    ("driver_name", "Driver Name"),
    ("phone", "Driver Phone Number"),
]
EMPLOYEE_EXPORT_COLUMNS = [
    ("username", "Username"),
    ("displayName", "Display Name"),
    ("passwordEncrypted", "Password Encrypted"),
    ("passwordHash", "Password Hash"),
    ("createdAt", "Created At"),
    ("updatedAt", "Updated At"),
]
SLIP_EXPORT_COLUMNS = [
    ("slipNo", "Duty Slip Number"),
    ("carNumber", "Car Number"),
    ("driverName", "Driver Name"),
    ("driverPhoneNumber", "Driver Phone Number"),
    ("guestName", "Guest Name"),
    ("guestMobile", "Guest Mobile"),
    ("dutyDate", "Duty Start Date"),
    ("startTime", "Start Time"),
    ("reportingPlace", "Reporting Place"),
    ("createdAt", "Created At"),
]
SUBMISSION_EXPORT_COLUMNS = [
    ("slipNo", "Duty Slip Number"),
    ("submissionStatus", "Driver Submission Status"),
    ("carNumber", "Car Number"),
    ("driverName", "Driver Name"),
    ("driverPhoneNumber", "Driver Phone Number"),
    ("guestName", "Guest Name"),
    ("guestMobile", "Guest Mobile"),
    ("dutyDate", "Duty Start Date"),
    ("startTime", "Start Time"),
    ("reportingPlace", "Reporting Place"),
    ("startMeter", "Start Meter"),
    ("openingSavedAt", "Opening Saved At"),
    ("openingLatitude", "Opening Latitude"),
    ("openingLongitude", "Opening Longitude"),
    ("openingAddress", "Opening Address"),
    ("openingCity", "Opening City"),
    ("openingImage", "Opening Image Link"),
    ("closeDate", "Duty Close Date"),
    ("closeTime", "Close Time"),
    ("closeMeter", "Close Meter"),
    ("submittedAt", "Submitted At"),
    ("closingLatitude", "Closing Latitude"),
    ("closingLongitude", "Closing Longitude"),
    ("closingAddress", "Closing Address"),
    ("closingCity", "Closing City"),
    ("closingImage", "Closing Image Link"),
    ("timestamp", "Driver Timestamp"),
]
COMBINED_EXPORT_COLUMNS = [
    ("slipNo", "Duty Slip Number"),
    ("status", "Status"),
    ("carNumber", "Car Number"),
    ("driverName", "Driver Name"),
    ("driverPhoneNumber", "Driver Phone Number"),
    ("guestName", "Guest Name"),
    ("guestMobile", "Guest Mobile"),
    ("dutyDate", "Duty Start Date"),
    ("startTime", "Start Time"),
    ("reportingPlace", "Reporting Place"),
    ("createdAt", "Owner Entry Created At"),
    ("startMeter", "Driver Start Meter"),
    ("openingSavedAt", "Opening Saved At"),
    ("openingLatitude", "Opening Latitude"),
    ("openingLongitude", "Opening Longitude"),
    ("openingAddress", "Opening Address"),
    ("openingCity", "Opening City"),
    ("closeDate", "Driver Close Date"),
    ("closeTime", "Driver Close Time"),
    ("closeMeter", "Driver Close Meter"),
    ("timestamp", "Driver Timestamp"),
    ("submittedAt", "Driver Submitted At"),
    ("closingLatitude", "Closing Latitude"),
    ("closingLongitude", "Closing Longitude"),
    ("closingAddress", "Closing Address"),
    ("closingCity", "Closing City"),
    ("openingImage", "Opening Image Link"),
    ("closingImage", "Closing Image Link"),
]


class StorageError(RuntimeError):
    pass


def ensure_storage() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    IMAGE_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    for file_path in (CARS_FILE, SLIPS_FILE, SUBMISSIONS_FILE):
        if not file_path.exists():
            file_path.write_text("[]", encoding="utf-8")
    if not EMPLOYEES_FILE.exists():
        EMPLOYEES_FILE.write_text(json.dumps(DEFAULT_EMPLOYEE_ACCOUNTS, indent=2), encoding="utf-8")


def read_json(file_path: Path) -> list[dict[str, Any]]:
    ensure_storage()
    with DATA_LOCK:
        try:
            raw = file_path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise StorageError(f"Unable to read {file_path.name}.") from exc

    try:
        payload = json.loads(raw) if raw else []
    except json.JSONDecodeError as exc:
        raise StorageError(f"{file_path.name} contains invalid JSON.") from exc

    if not isinstance(payload, list):
        raise StorageError(f"{file_path.name} must contain a JSON array.")
    if not all(isinstance(item, dict) for item in payload):
        raise StorageError(f"{file_path.name} must contain only JSON objects.")
    return payload


def write_json(
    file_path: Path,
    payload: list[dict[str, Any]],
    *,
    sync_excel: bool = True,
) -> None:
    ensure_storage()
    temp_path = file_path.with_suffix(f"{file_path.suffix}.tmp")
    with DATA_LOCK:
        try:
            temp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            temp_path.replace(file_path)
        except OSError as exc:
            raise StorageError(f"Unable to write {file_path.name}.") from exc
    if sync_excel:
        sync_excel_workbook()
    schedule_google_drive_backup(f"{file_path.name} updated")


def read_json_object(file_path: Path) -> dict[str, Any]:
    ensure_storage()
    with DATA_LOCK:
        try:
            raw = file_path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise StorageError(f"Unable to read {file_path.name}.") from exc

    try:
        payload = json.loads(raw) if raw else {}
    except json.JSONDecodeError as exc:
        raise StorageError(f"{file_path.name} contains invalid JSON.") from exc

    if not isinstance(payload, dict):
        raise StorageError(f"{file_path.name} must contain a JSON object.")
    return payload


def write_json_object(file_path: Path, payload: dict[str, Any]) -> None:
    ensure_storage()
    temp_path = file_path.with_suffix(f"{file_path.suffix}.tmp")
    with DATA_LOCK:
        try:
            temp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            temp_path.replace(file_path)
        except OSError as exc:
            raise StorageError(f"Unable to write {file_path.name}.") from exc
    schedule_google_drive_backup(f"{file_path.name} updated")


def clean_text(value: Any) -> str:
    return str(value or "").strip()


def env_flag(name: str, default: bool = False) -> bool:
    raw = clean_text(os.environ.get(name))
    if not raw:
        return default
    return raw.casefold() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int, *, minimum: int = 0) -> int:
    raw = clean_text(os.environ.get(name))
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(minimum, value)


def google_drive_backup_enabled() -> bool:
    return env_flag("GOOGLE_DRIVE_BACKUP_ENABLED") and bool(
        clean_text(os.environ.get("GOOGLE_DRIVE_FOLDER_ID"))
    )


def google_drive_oauth_configured() -> bool:
    return all(
        clean_text(os.environ.get(name))
        for name in (
            "GOOGLE_DRIVE_CLIENT_ID",
            "GOOGLE_DRIVE_CLIENT_SECRET",
            "GOOGLE_DRIVE_REFRESH_TOKEN",
        )
    )


def google_drive_service_account_configured() -> bool:
    return bool(
        clean_text(os.environ.get("GOOGLE_DRIVE_SERVICE_ACCOUNT_JSON"))
        or clean_text(os.environ.get("GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE"))
    )


def running_on_vercel() -> bool:
    return env_flag("VERCEL") or bool(clean_text(os.environ.get("VERCEL_ENV")))


def update_backup_status(**updates: Any) -> None:
    with BACKUP_LOCK:
        LAST_BACKUP_STATUS.update(updates)


def google_drive_service_account_payload() -> dict[str, Any]:
    raw_json = clean_text(os.environ.get("GOOGLE_DRIVE_SERVICE_ACCOUNT_JSON"))
    credentials_file = clean_text(os.environ.get("GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE"))

    if raw_json:
        try:
            return json.loads(raw_json)
        except json.JSONDecodeError as exc:
            raise RuntimeError("GOOGLE_DRIVE_SERVICE_ACCOUNT_JSON contains invalid JSON.") from exc

    if credentials_file:
        path = Path(credentials_file)
        if not path.is_absolute():
            path = (BASE_DIR / path).resolve()
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise RuntimeError("Unable to read GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE.") from exc
        except json.JSONDecodeError as exc:
            raise RuntimeError("Google Drive service account file contains invalid JSON.") from exc

    raise RuntimeError(
        "Google Drive backup needs GOOGLE_DRIVE_SERVICE_ACCOUNT_JSON or GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE."
    )


def build_google_drive_credentials():
    if google_drive_oauth_configured():
        from google.oauth2.credentials import Credentials

        return Credentials(
            None,
            refresh_token=clean_text(os.environ.get("GOOGLE_DRIVE_REFRESH_TOKEN")),
            token_uri="https://oauth2.googleapis.com/token",
            client_id=clean_text(os.environ.get("GOOGLE_DRIVE_CLIENT_ID")),
            client_secret=clean_text(os.environ.get("GOOGLE_DRIVE_CLIENT_SECRET")),
            scopes=["https://www.googleapis.com/auth/drive.file"],
        )

    if google_drive_service_account_configured():
        from google.oauth2 import service_account

        return service_account.Credentials.from_service_account_info(
            google_drive_service_account_payload(),
            scopes=["https://www.googleapis.com/auth/drive"],
        )

    raise RuntimeError(
        "Google Drive backup needs OAuth credentials or service account credentials."
    )


def build_google_drive_service():
    from googleapiclient.discovery import build

    credentials = build_google_drive_credentials()
    return build("drive", "v3", credentials=credentials, cache_discovery=False)


def drive_query_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def find_google_drive_child(
    service,
    parent_id: str,
    name: str,
    *,
    mime_type: str = "",
) -> dict[str, Any] | None:
    query_parts = [
        f"'{drive_query_value(parent_id)}' in parents",
        "trashed = false",
        f"name = '{drive_query_value(name)}'",
    ]
    if mime_type:
        query_parts.append(f"mimeType = '{drive_query_value(mime_type)}'")

    response = (
        service.files()
        .list(
            q=" and ".join(query_parts),
            spaces="drive",
            fields="files(id,name,mimeType,modifiedTime)",
            orderBy="modifiedTime desc",
            pageSize=1,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        )
        .execute()
    )
    files = response.get("files") or []
    return files[0] if files else None


def ensure_google_drive_folder(service, parent_id: str, name: str) -> str:
    folder = find_google_drive_child(
        service,
        parent_id,
        name,
        mime_type="application/vnd.google-apps.folder",
    )
    if folder:
        return clean_text(folder.get("id"))

    created = (
        service.files()
        .create(
            body={
                "name": name,
                "parents": [parent_id],
                "mimeType": "application/vnd.google-apps.folder",
            },
            fields="id,name",
            supportsAllDrives=True,
        )
        .execute()
    )
    return clean_text(created.get("id"))


def upsert_google_drive_file(
    service,
    parent_id: str,
    name: str,
    media,
    *,
    mime_type: str = "",
    description: str = "",
) -> dict[str, Any]:
    existing = find_google_drive_child(service, parent_id, name, mime_type=mime_type)
    metadata = {"name": name}
    if description:
        metadata["description"] = description

    if existing:
        return (
            service.files()
            .update(
                fileId=existing["id"],
                body=metadata,
                media_body=media,
                fields="id,name,webViewLink,modifiedTime",
                supportsAllDrives=True,
            )
            .execute()
        )

    return (
        service.files()
        .create(
            body={**metadata, "parents": [parent_id]},
            media_body=media,
            fields="id,name,webViewLink,modifiedTime",
            supportsAllDrives=True,
        )
        .execute()
    )


def build_google_drive_backup_archive() -> tuple[BytesIO, str]:
    file_name = GOOGLE_DRIVE_BACKUP_FILE_NAME
    archive_buffer = BytesIO()

    with DATA_LOCK:
        sync_excel_workbook()
        with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for root, label in ((DATA_DIR, "data"), (UPLOADS_DIR, "uploads")):
                if not root.exists():
                    continue
                for file_path in sorted(path for path in root.rglob("*") if path.is_file()):
                    archive.write(file_path, arcname=f"{label}/{file_path.relative_to(root).as_posix()}")

    archive_buffer.seek(0)
    return archive_buffer, file_name


def storage_has_user_data() -> bool:
    ensure_storage()
    for file_path in (CARS_FILE, SLIPS_FILE, SUBMISSIONS_FILE, EMPLOYEES_FILE):
        try:
            payload = json.loads(file_path.read_text(encoding="utf-8") or "[]")
        except (OSError, json.JSONDecodeError):
            return True
        if isinstance(payload, list) and payload:
            return True

    return any(path.is_file() for path in UPLOADS_DIR.rglob("*"))


def json_cache_has_records(file_path: Path) -> bool:
    try:
        payload = json.loads(file_path.read_text(encoding="utf-8") or "[]")
    except (OSError, json.JSONDecodeError):
        return False
    return isinstance(payload, list) and bool(payload)


def fleet_cache_missing() -> bool:
    ensure_storage()
    return not json_cache_has_records(CARS_FILE)


def safe_extract_backup_archive(archive_buffer: BytesIO) -> None:
    archive_buffer.seek(0)
    with zipfile.ZipFile(archive_buffer) as archive:
        for member in archive.infolist():
            if member.is_dir():
                continue

            normalized_name = member.filename.replace("\\", "/")
            if normalized_name.startswith("/") or ".." in normalized_name.split("/"):
                continue

            if normalized_name.startswith("data/"):
                target_root = DATA_DIR
                relative_name = normalized_name.removeprefix("data/")
            elif normalized_name.startswith("uploads/"):
                target_root = UPLOADS_DIR
                relative_name = normalized_name.removeprefix("uploads/")
            else:
                continue

            if not relative_name:
                continue

            target = (target_root / relative_name).resolve()
            try:
                target.relative_to(target_root.resolve())
            except ValueError:
                continue

            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, target.open("wb") as destination:
                destination.write(source.read())


def find_latest_google_drive_backup(service) -> dict[str, Any] | None:
    folder_id = clean_text(os.environ.get("GOOGLE_DRIVE_FOLDER_ID"))
    query = (
        f"'{folder_id}' in parents and "
        "trashed = false and "
        "mimeType = 'application/zip' and "
        f"name = '{GOOGLE_DRIVE_BACKUP_FILE_NAME}'"
    )
    response = (
        service.files()
        .list(
            q=query,
            spaces="drive",
            fields="files(id,name,createdTime,modifiedTime)",
            orderBy="createdTime desc",
            pageSize=1,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        )
        .execute()
    )
    files = response.get("files") or []
    if files:
        return files[0]

    legacy_query = (
        f"'{folder_id}' in parents and "
        "trashed = false and "
        "mimeType = 'application/zip' and "
        "name contains 'tic-duty-slip-backup-'"
    )
    legacy_response = (
        service.files()
        .list(
            q=legacy_query,
            spaces="drive",
            fields="files(id,name,createdTime,modifiedTime)",
            orderBy="createdTime desc",
            pageSize=1,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        )
        .execute()
    )
    legacy_files = legacy_response.get("files") or []
    return legacy_files[0] if legacy_files else None


def mirror_uploaded_images_to_google_drive(service, parent_id: str) -> int:
    if not UPLOADS_DIR.exists():
        return 0

    from googleapiclient.http import MediaFileUpload

    images_folder_id = ensure_google_drive_folder(service, parent_id, GOOGLE_DRIVE_IMAGES_FOLDER_NAME)
    count = 0
    for file_path in sorted(path for path in UPLOADS_DIR.rglob("*") if path.is_file()):
        relative_name = file_path.relative_to(UPLOADS_DIR).as_posix().replace("/", " - ")
        media = MediaFileUpload(str(file_path), mimetype="image/jpeg", resumable=False)
        upsert_google_drive_file(
            service,
            images_folder_id,
            relative_name,
            media,
            mime_type="image/jpeg",
            description="Travel Info Center driver uploaded dashboard image.",
        )
        count += 1
    return count


def mirror_monthly_excels_to_google_drive(service, parent_id: str) -> int:
    monthly_files = sorted(
        [
            *discover_monthly_excel_files(),
            *discover_excel_files_by_prefix(MONTHLY_FLEET_EXCEL_FILE_PREFIX),
            *discover_excel_files_by_prefix(MONTHLY_EMPLOYEES_EXCEL_FILE_PREFIX),
        ]
    )
    if not monthly_files:
        return 0

    from googleapiclient.http import MediaFileUpload

    records_folder_id = ensure_google_drive_folder(
        service,
        parent_id,
        GOOGLE_DRIVE_RECORDS_FOLDER_NAME,
    )
    year_folder_ids: dict[str, str] = {}
    month_folder_ids: dict[tuple[str, str], str] = {}
    count = 0

    for file_path in monthly_files:
        match = re.search(r"(\d{4})-(\d{2})", file_path.name)
        if match:
            year = match.group(1)
            month_name = MONTH_FOLDER_NAMES[int(match.group(2)) - 1]
        else:
            year = clean_text(file_path.parent.parent.name) or str(datetime.utcnow().year)
            month_name = clean_text(file_path.parent.name) or MONTH_FOLDER_NAMES[datetime.utcnow().month - 1]

        year_folder_id = year_folder_ids.get(year)
        if not year_folder_id:
            year_folder_id = ensure_google_drive_folder(service, records_folder_id, year)
            year_folder_ids[year] = year_folder_id

        month_key = (year, month_name)
        month_folder_id = month_folder_ids.get(month_key)
        if not month_folder_id:
            month_folder_id = ensure_google_drive_folder(service, year_folder_id, month_name)
            month_folder_ids[month_key] = month_folder_id

        media = MediaFileUpload(
            str(file_path),
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            resumable=False,
        )
        upsert_google_drive_file(
            service,
            month_folder_id,
            file_path.name,
            media,
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            description="Travel Info Center monthly Excel records.",
        )
        count += 1

    return count


def restore_google_drive_backup(*, force: bool = False) -> dict[str, Any]:
    if not google_drive_backup_enabled():
        return {
            "enabled": False,
            "ok": False,
            "message": "Google Drive backup is not configured.",
            "lastAttemptAt": timestamp_now(),
        }

    ensure_storage()
    if not force and storage_has_user_data():
        status = {
            "enabled": True,
            "ok": True,
            "message": "Local storage already has data; restore skipped.",
            "lastAttemptAt": timestamp_now(),
        }
        update_backup_status(**status)
        return dict(LAST_BACKUP_STATUS)

    try:
        from googleapiclient.http import MediaIoBaseDownload
    except ImportError as exc:
        raise RuntimeError(
            "Google Drive backup dependencies are missing. Install google-api-python-client and google-auth."
        ) from exc

    update_backup_status(
        enabled=True,
        ok=False,
        message="Restoring latest backup from Google Drive...",
        lastAttemptAt=timestamp_now(),
    )

    service = build_google_drive_service()
    latest_backup = find_latest_google_drive_backup(service)
    if not latest_backup:
        status = {
            "enabled": True,
            "ok": False,
            "message": "No Google Drive backup file found yet.",
            "lastAttemptAt": timestamp_now(),
        }
        update_backup_status(**status)
        return dict(LAST_BACKUP_STATUS)

    archive_buffer = BytesIO()
    request_handle = service.files().get_media(
        fileId=latest_backup["id"],
        supportsAllDrives=True,
    )
    downloader = MediaIoBaseDownload(archive_buffer, request_handle)
    done = False
    while not done:
        _progress, done = downloader.next_chunk()

    with DATA_LOCK:
        safe_extract_backup_archive(archive_buffer)
        sync_excel_workbook()

    status = {
        "enabled": True,
        "ok": True,
        "message": "Backup restored from Google Drive.",
        "lastRestoreAt": timestamp_now(),
        "fileName": latest_backup.get("name") or "",
        "fileId": latest_backup.get("id") or "",
    }
    update_backup_status(**status)
    return dict(LAST_BACKUP_STATUS)


def restore_google_drive_backup_if_needed(logger) -> None:
    if not google_drive_backup_enabled():
        return
    should_restore = not storage_has_user_data() or (running_on_vercel() and fleet_cache_missing())
    if not should_restore:
        return

    try:
        restore_google_drive_backup(force=running_on_vercel() and fleet_cache_missing())
    except Exception as exc:
        logger.warning("Google Drive restore skipped: %s", exc)
        update_backup_status(
            enabled=True,
            ok=False,
            message=f"Google Drive restore failed: {exc}",
            lastAttemptAt=timestamp_now(),
        )


def restore_fleet_cache_if_missing(logger=None) -> None:
    if not google_drive_backup_enabled() or not fleet_cache_missing():
        return
    try:
        restore_google_drive_backup(force=True)
        restore_json_cache_from_monthly_excels()
    except Exception as exc:
        if logger:
            logger.warning("Fleet restore skipped: %s", exc)
        update_backup_status(
            enabled=True,
            ok=False,
            message=f"Fleet restore failed: {exc}",
            lastAttemptAt=timestamp_now(),
        )


def upload_google_drive_backup() -> dict[str, Any]:
    if not google_drive_backup_enabled():
        status = {
            "enabled": False,
            "ok": False,
            "message": "Google Drive backup is not configured.",
            "lastAttemptAt": timestamp_now(),
        }
        update_backup_status(**status)
        return dict(LAST_BACKUP_STATUS)

    update_backup_status(
        enabled=True,
        ok=False,
        message="Uploading backup to Google Drive...",
        lastAttemptAt=timestamp_now(),
    )

    try:
        from googleapiclient.http import MediaFileUpload, MediaIoBaseUpload
    except ImportError as exc:
        raise RuntimeError(
            "Google Drive backup dependencies are missing. Install google-api-python-client and google-auth."
        ) from exc

    folder_id = clean_text(os.environ.get("GOOGLE_DRIVE_FOLDER_ID"))
    archive_buffer, file_name = build_google_drive_backup_archive()
    service = build_google_drive_service()
    backup_media = MediaIoBaseUpload(archive_buffer, mimetype="application/zip", resumable=False)
    uploaded_backup = upsert_google_drive_file(
        service,
        folder_id,
        file_name,
        backup_media,
        mime_type="application/zip",
        description="Latest complete Travel Info Center duty slip backup.",
    )

    with DATA_LOCK:
        sync_excel_workbook()
    excel_media = MediaFileUpload(
        str(EXCEL_EXPORT_FILE),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        resumable=False,
    )
    uploaded_excel = upsert_google_drive_file(
        service,
        folder_id,
        GOOGLE_DRIVE_EXCEL_FILE_NAME,
        excel_media,
        mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        description="Latest Travel Info Center Excel records.",
    )
    fleet_excel_media = MediaFileUpload(
        str(FLEET_EXCEL_FILE),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        resumable=False,
    )
    uploaded_fleet_excel = upsert_google_drive_file(
        service,
        folder_id,
        GOOGLE_DRIVE_FLEET_EXCEL_FILE_NAME,
        fleet_excel_media,
        mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        description="Latest Travel Info Center fleet Excel records.",
    )
    employees_excel_media = MediaFileUpload(
        str(EMPLOYEES_EXCEL_FILE),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        resumable=False,
    )
    uploaded_employees_excel = upsert_google_drive_file(
        service,
        folder_id,
        GOOGLE_DRIVE_EMPLOYEES_EXCEL_FILE_NAME,
        employees_excel_media,
        mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        description="Latest Travel Info Center employee Excel records.",
    )
    monthly_excel_count = mirror_monthly_excels_to_google_drive(service, folder_id)
    image_count = mirror_uploaded_images_to_google_drive(service, folder_id)

    status = {
        "enabled": True,
        "ok": True,
        "message": (
            "Google Drive updated: latest backup, master Excel files, "
            f"{monthly_excel_count} monthly Excel file(s), and {image_count} image file(s)."
        ),
        "lastSuccessAt": timestamp_now(),
        "fileName": uploaded_backup.get("name") or file_name,
        "fileId": uploaded_backup.get("id") or "",
        "excelFileName": uploaded_excel.get("name") or GOOGLE_DRIVE_EXCEL_FILE_NAME,
        "excelFileId": uploaded_excel.get("id") or "",
        "fleetExcelFileName": uploaded_fleet_excel.get("name") or GOOGLE_DRIVE_FLEET_EXCEL_FILE_NAME,
        "fleetExcelFileId": uploaded_fleet_excel.get("id") or "",
        "employeesExcelFileName": uploaded_employees_excel.get("name") or GOOGLE_DRIVE_EMPLOYEES_EXCEL_FILE_NAME,
        "employeesExcelFileId": uploaded_employees_excel.get("id") or "",
        "monthlyExcelCount": monthly_excel_count,
        "imageCount": image_count,
    }
    update_backup_status(**status)
    return dict(LAST_BACKUP_STATUS)


def run_google_drive_backup() -> None:
    global BACKUP_RUNNING

    with BACKUP_LOCK:
        if BACKUP_RUNNING:
            return
        BACKUP_RUNNING = True

    try:
        upload_google_drive_backup()
    except Exception as exc:
        update_backup_status(
            enabled=google_drive_backup_enabled(),
            ok=False,
            message=str(exc),
            lastAttemptAt=timestamp_now(),
        )
    finally:
        with BACKUP_LOCK:
            BACKUP_RUNNING = False


def schedule_google_drive_backup(reason: str = "data changed") -> None:
    global BACKUP_TIMER

    if not google_drive_backup_enabled():
        update_backup_status(
            enabled=False,
            ok=False,
            message="Google Drive backup is not configured.",
        )
        return

    if running_on_vercel():
        update_backup_status(
            enabled=True,
            ok=False,
            message=f"Backing up now: {reason}.",
            lastAttemptAt=timestamp_now(),
        )
        run_google_drive_backup()
        return

    delay = env_int("GOOGLE_DRIVE_BACKUP_DELAY_SECONDS", 20, minimum=1)
    with BACKUP_LOCK:
        if BACKUP_TIMER is not None:
            BACKUP_TIMER.cancel()
        update_backup_status(
            enabled=True,
            ok=False,
            message=f"Backup scheduled: {reason}.",
            lastAttemptAt=timestamp_now(),
        )
        BACKUP_TIMER = Timer(delay, run_google_drive_backup)
        BACKUP_TIMER.daemon = True
        BACKUP_TIMER.start()


def employee_password_encryption_secret() -> str:
    return clean_text(os.environ.get("EMPLOYEE_PASSWORD_ENCRYPTION_KEY") or os.environ.get("SECRET_KEY"))


def employee_password_keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    output = bytearray()
    counter = 0
    while len(output) < length:
        block = hmac.new(key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
        output.extend(block)
        counter += 1
    return bytes(output[:length])


def encrypt_employee_password(value: Any) -> str:
    normalized_value = normalize_employee_password(value)
    if not normalized_value:
        return ""

    secret = employee_password_encryption_secret()
    if not secret:
        raise RuntimeError("Employee password encryption key is not configured.")

    key = hashlib.sha256(secret.encode("utf-8")).digest()
    nonce = token_bytes(16)
    plaintext = normalized_value.encode("utf-8")
    keystream = employee_password_keystream(key, nonce, len(plaintext))
    ciphertext = bytes(left ^ right for left, right in zip(plaintext, keystream))
    mac = hmac.new(key, nonce + ciphertext, hashlib.sha256).digest()
    payload = base64.urlsafe_b64encode(nonce + mac + ciphertext).decode("ascii")
    return f"{EMPLOYEE_PASSWORD_ENCRYPTION_PREFIX}{payload}"


def decrypt_employee_password(value: Any) -> str:
    raw = clean_text(value)
    if not raw:
        return ""
    if not raw.startswith(EMPLOYEE_PASSWORD_ENCRYPTION_PREFIX):
        return normalize_employee_password(raw)

    secret = employee_password_encryption_secret()
    if not secret:
        return ""

    encoded = raw.removeprefix(EMPLOYEE_PASSWORD_ENCRYPTION_PREFIX)
    try:
        payload = base64.urlsafe_b64decode(encoded.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        return ""

    if len(payload) < 48:
        return ""

    nonce = payload[:16]
    mac = payload[16:48]
    ciphertext = payload[48:]
    key = hashlib.sha256(secret.encode("utf-8")).digest()
    expected_mac = hmac.new(key, nonce + ciphertext, hashlib.sha256).digest()
    if not compare_digest(mac, expected_mac):
        return ""

    keystream = employee_password_keystream(key, nonce, len(ciphertext))
    plaintext = bytes(left ^ right for left, right in zip(ciphertext, keystream))
    try:
        return normalize_employee_password(plaintext.decode("utf-8"))
    except UnicodeDecodeError:
        return ""


def normalize_slip_number(value: Any) -> str:
    raw = re.sub(r"\s+", "", clean_text(value)).upper()
    if not raw:
        return ""

    match = re.fullmatch(r"(?:TIC-?)?(\d+)", raw)
    if match:
        return f"TIC-{int(match.group(1)):04d}"

    return raw


def normalize_car_number(value: Any) -> str:
    return re.sub(r"\s+", "", clean_text(value)).upper()


def normalize_phone(value: Any) -> str:
    raw = clean_text(value)
    if not raw:
        return ""

    digits = re.sub(r"\D", "", raw)
    if not digits:
        return ""

    # Default local 10-digit Indian mobile numbers to +91.
    if len(digits) == 10:
        return f"+91{digits}"
    if len(digits) == 11 and digits.startswith("0"):
        return f"+91{digits[1:]}"
    if len(digits) == 12 and digits.startswith("91"):
        return f"+{digits}"
    if raw.startswith("+"):
        return f"+{digits}"
    return digits


def normalize_login_username(value: Any) -> str:
    return re.sub(r"\s+", " ", clean_text(value)).casefold()


def password_is_hashed(value: Any) -> bool:
    return clean_text(value).startswith(("scrypt:", "pbkdf2:", "argon2:"))


def hash_password(value: Any, *, normalizer=clean_text) -> str:
    normalized_value = normalizer(value)
    if not normalized_value:
        raise ValueError("Password is required.")
    return generate_password_hash(normalized_value)


def password_matches(value: Any, stored_value: Any, *, normalizer=clean_text) -> bool:
    normalized_value = normalizer(value)
    stored = clean_text(stored_value)
    if not normalized_value or not stored:
        return False

    if password_is_hashed(stored):
        try:
            return check_password_hash(stored, normalized_value)
        except ValueError:
            return False
    return compare_digest(normalizer(stored), normalized_value)


def normalize_employee_password(value: Any) -> str:
    raw = clean_text(value)
    if not raw:
        return ""

    compact = re.sub(r"\s+", "", raw)
    if not re.fullmatch(r"\+?\d+", compact):
        return raw

    digits = re.sub(r"\D", "", compact)
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        return digits[1:]
    return digits


def employee_visible_password(record: dict[str, Any] | None) -> str:
    item = record or {}
    visible_password = decrypt_employee_password(item.get("passwordEncrypted"))
    if visible_password:
        return visible_password

    visible_password = normalize_employee_password(item.get("password"))
    if visible_password:
        return visible_password

    legacy_password_hash = clean_text(item.get("passwordHash"))
    if legacy_password_hash and not password_is_hashed(legacy_password_hash):
        return normalize_employee_password(legacy_password_hash)
    return ""


def normalize_employee_record(record: dict[str, Any] | None) -> dict[str, str]:
    item = record or {}
    employee_id = clean_text(item.get("id")) or uuid.uuid4().hex
    username = re.sub(r"\s+", " ", clean_text(item.get("username")))
    display_name = clean_text(item.get("displayName") or username)
    visible_password = employee_visible_password(item)
    encrypted_password = clean_text(item.get("passwordEncrypted"))
    if visible_password and not encrypted_password.startswith(EMPLOYEE_PASSWORD_ENCRYPTION_PREFIX):
        encrypted_password = encrypt_employee_password(visible_password)
    password_hash = clean_text(item.get("passwordHash"))
    if password_hash and not password_is_hashed(password_hash):
        password_hash = hash_password(password_hash, normalizer=normalize_employee_password)

    if not password_hash and visible_password:
        password_hash = hash_password(visible_password, normalizer=normalize_employee_password)
    return {
        "id": employee_id,
        "username": username,
        "displayName": display_name,
        "password": visible_password,
        "passwordEncrypted": encrypted_password,
        "passwordHash": password_hash,
        "createdAt": clean_text(item.get("createdAt")),
        "updatedAt": clean_text(item.get("updatedAt")),
    }


def employee_storage_record(record: dict[str, Any]) -> dict[str, str]:
    return {
        "id": clean_text(record.get("id")) or uuid.uuid4().hex,
        "username": clean_text(record.get("username")),
        "displayName": clean_text(record.get("displayName") or record.get("username")),
        "passwordEncrypted": clean_text(record.get("passwordEncrypted")),
        "passwordHash": clean_text(record.get("passwordHash")),
        "createdAt": clean_text(record.get("createdAt")),
        "updatedAt": clean_text(record.get("updatedAt")),
    }


def read_employees() -> list[dict[str, str]]:
    raw_employees = read_json(EMPLOYEES_FILE)
    employees = [
        normalize_employee_record(item)
        for item in raw_employees
    ]
    valid_employees = [
        item
        for item in employees
        if item["username"] and item["displayName"] and item["passwordHash"]
    ]
    valid_employees.sort(key=lambda item: normalize_login_username(item["displayName"] or item["username"]))

    needs_migration = len(valid_employees) != len(raw_employees) or any(
        clean_text(source.get("id")) != normalized["id"]
        or employee_visible_password(source) != normalized["password"]
        or clean_text(source.get("passwordEncrypted")) != normalized["passwordEncrypted"]
        or clean_text(source.get("passwordHash")) != normalized["passwordHash"]
        or clean_text(source.get("username")) != normalized["username"]
        or clean_text(source.get("displayName") or source.get("username")) != normalized["displayName"]
        for source, normalized in zip(raw_employees, employees)
    )
    if needs_migration:
        write_json(
            EMPLOYEES_FILE,
            [employee_storage_record(item) for item in valid_employees],
            sync_excel=False,
        )
    return valid_employees


def serialize_employee(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": clean_text(record.get("id")),
        "username": clean_text(record.get("username")),
        "displayName": clean_text(record.get("displayName") or record.get("username")),
        "password": clean_text(record.get("password")),
        "createdAt": clean_text(record.get("createdAt")),
        "updatedAt": clean_text(record.get("updatedAt")),
        "passwordConfigured": bool(clean_text(record.get("passwordHash"))),
    }


def build_employee_record(
    payload: dict[str, Any] | None,
    *,
    existing: dict[str, Any] | None = None,
) -> tuple[dict[str, str], str]:
    item = payload or {}
    username = re.sub(r"\s+", " ", clean_text(item.get("username")))
    display_name = clean_text(item.get("displayName") or username)
    normalized_password = normalize_employee_password(item.get("password"))
    visible_password = clean_text(existing.get("password")) if existing else ""
    encrypted_password = clean_text(existing.get("passwordEncrypted")) if existing else ""
    password_hash = clean_text(existing.get("passwordHash")) if existing else ""
    if normalized_password:
        visible_password = normalized_password
        encrypted_password = encrypt_employee_password(normalized_password)
        password_hash = hash_password(normalized_password, normalizer=normalize_employee_password)

    employee = {
        "id": clean_text(existing.get("id")) if existing else uuid.uuid4().hex,
        "username": username,
        "displayName": display_name,
        "password": visible_password,
        "passwordEncrypted": encrypted_password,
        "passwordHash": password_hash,
        "createdAt": clean_text(existing.get("createdAt")) if existing else "",
        "updatedAt": clean_text(existing.get("updatedAt")) if existing else "",
    }
    return employee, normalized_password


def driver_phone_from_record(record: dict[str, Any] | None) -> str:
    if not record:
        return ""
    return normalize_phone(
        record.get("driverPhoneNumber")
        or record.get("driverNumber")
        or record.get("phone")
    )


def driver_name_from_record(record: dict[str, Any] | None) -> str:
    if not record:
        return ""
    return clean_text(record.get("driverName") or record.get("driver_name"))


def car_number_from_record(record: dict[str, Any] | None) -> str:
    if not record:
        return ""
    return normalize_car_number(record.get("carNumber") or record.get("car_number"))


def normalize_car_record(record: dict[str, Any] | None) -> dict[str, str]:
    item = record or {}
    return {
        "car_number": normalize_car_number(item.get("car_number") or item.get("carNumber")),
        "driver_name": clean_text(item.get("driver_name") or item.get("driverName")),
        "phone": normalize_phone(
            item.get("phone") or item.get("driverPhoneNumber") or item.get("driverNumber")
        ),
    }


def read_cars() -> list[dict[str, str]]:
    cars = [
        normalize_car_record(item)
        for item in read_json(CARS_FILE)
        if isinstance(item, dict)
    ]
    cars = [item for item in cars if any(item.values())]
    cars.sort(key=lambda item: item["car_number"])
    return cars


def build_car_snapshot(car: dict[str, str]) -> dict[str, str]:
    phone = normalize_phone(car.get("phone"))
    return {
        "carNumber": normalize_car_number(car.get("car_number")),
        "driverName": clean_text(car.get("driver_name")),
        "driverPhoneNumber": phone,
        "driverNumber": phone,
    }


def build_car_snapshot_from_payload(payload: dict[str, Any]) -> dict[str, str]:
    phone = normalize_phone(
        payload.get("driverPhoneNumber")
        or payload.get("driverNumber")
        or payload.get("phone")
    )
    return {
        "carNumber": normalize_car_number(payload.get("carNumber") or payload.get("car_number")),
        "driverName": clean_text(payload.get("driverName") or payload.get("driver_name")),
        "driverPhoneNumber": phone,
        "driverNumber": phone,
    }


def driver_token_from_record(record: dict[str, Any] | None) -> str:
    if not record:
        return ""
    return clean_text(record.get("driverAccessToken"))


def ensure_runtime_secrets(logger) -> dict[str, str]:
    ensure_storage()
    secrets_payload = read_json_object(SECRETS_FILE) if SECRETS_FILE.exists() else {}
    generated_password = ""
    bootstrap_admin_disabled = env_flag("DISABLE_BOOTSTRAP_ADMIN")

    env_secret_key = clean_text(os.environ.get("SECRET_KEY"))
    env_admin_username = clean_text(os.environ.get("ADMIN_USERNAME"))
    env_admin_password = clean_text(os.environ.get("ADMIN_PASSWORD"))
    env_admin_password_hash = ""
    if not env_admin_password:
        env_admin_password_hash = clean_text(os.environ.get("ADMIN_PASSWORD_HASH"))
        if env_admin_password_hash and not password_is_hashed(env_admin_password_hash):
            raise RuntimeError(
                "ADMIN_PASSWORD_HASH must be a recognized password hash. "
                "Use ADMIN_PASSWORD for a temporary plain-text password."
            )

    secret_key = env_secret_key or clean_text(secrets_payload.get("secretKey"))
    if not secret_key:
        secret_key = token_urlsafe(48)
    os.environ.setdefault("SECRET_KEY", secret_key)

    admin_username = env_admin_username or clean_text(secrets_payload.get("adminUsername")) or "admin"
    admin_password_hash = env_admin_password_hash
    if not admin_password_hash:
        if env_admin_password:
            admin_password_hash = hash_password(env_admin_password)
        else:
            admin_password_hash = clean_text(secrets_payload.get("adminPasswordHash"))
            if admin_password_hash and not password_is_hashed(admin_password_hash):
                admin_password_hash = hash_password(admin_password_hash)

    if not admin_password_hash:
        if bootstrap_admin_disabled:
            raise RuntimeError(
                "Admin credentials are required when DISABLE_BOOTSTRAP_ADMIN is enabled."
            )
        generated_password = token_urlsafe(12)
        admin_password_hash = hash_password(generated_password)

    next_payload = {
        "secretKey": secret_key,
        "adminUsername": admin_username,
        "adminPasswordHash": admin_password_hash,
    }
    env_managed_secrets = bool(
        env_secret_key and env_admin_username and (env_admin_password_hash or env_admin_password)
    )
    if not env_managed_secrets and secrets_payload != next_payload:
        write_json_object(SECRETS_FILE, next_payload)

    if generated_password:
        logger.warning(
            "Generated bootstrap admin credentials. Username: %s Password: %s",
            admin_username,
            generated_password,
        )

    return next_payload


def ensure_slip_tokens() -> None:
    slips = read_json(SLIPS_FILE)
    next_slips: list[dict[str, Any]] = []
    needs_write = False

    for slip in slips:
        normalized_slip = dict(slip)
        normalized_number = normalize_slip_number(slip.get("slipNo"))
        if normalized_number and normalized_number != slip.get("slipNo"):
            normalized_slip["slipNo"] = normalized_number
            needs_write = True

        token = clean_text(slip.get("driverAccessToken"))
        if not token:
            normalized_slip["driverAccessToken"] = uuid.uuid4().hex
            needs_write = True
        else:
            normalized_slip["driverAccessToken"] = token
        next_slips.append(normalized_slip)

    if needs_write:
        write_json(SLIPS_FILE, next_slips)


def has_opening_submission(record: dict[str, Any] | None) -> bool:
    if not record:
        return False
    return bool(clean_text(record.get("startMeter")) and clean_text(record.get("openingImage")))


def is_submission_completed(record: dict[str, Any] | None) -> bool:
    if not record:
        return False
    return bool(
        clean_text(record.get("closeDate"))
        and clean_text(record.get("closeTime"))
        and clean_text(record.get("closeMeter"))
        and clean_text(record.get("closingImage"))
    )


def submission_status_from_record(record: dict[str, Any] | None) -> str:
    if not record:
        return "pending"

    explicit_status = clean_text(record.get("submissionStatus")).lower().replace(" ", "_")
    if explicit_status in {"opening_saved", "completed"}:
        return explicit_status
    if is_submission_completed(record):
        return "completed"
    if has_opening_submission(record):
        return "opening_saved"
    return "pending"


def normalize_submission_locations(
    record: dict[str, Any] | None,
    submission_status: str | None = None,
) -> dict[str, str]:
    item = record or {}
    status = submission_status or submission_status_from_record(item)

    opening_latitude = clean_text(
        item.get("openingLatitude")
        or (item.get("latitude") if status != "completed" else "")
    )
    opening_longitude = clean_text(
        item.get("openingLongitude")
        or (item.get("longitude") if status != "completed" else "")
    )
    opening_address = clean_text(
        item.get("openingAddress")
        or (item.get("address") if status != "completed" else "")
    )
    opening_city = clean_text(
        item.get("openingCity")
        or (item.get("city") if status != "completed" else "")
    )

    closing_latitude = clean_text(
        item.get("closingLatitude")
        or (item.get("latitude") if status == "completed" else "")
    )
    closing_longitude = clean_text(
        item.get("closingLongitude")
        or (item.get("longitude") if status == "completed" else "")
    )
    closing_address = clean_text(
        item.get("closingAddress")
        or (item.get("address") if status == "completed" else "")
    )
    closing_city = clean_text(
        item.get("closingCity")
        or (item.get("city") if status == "completed" else "")
    )

    latitude = clean_text(item.get("latitude") or closing_latitude or opening_latitude)
    longitude = clean_text(item.get("longitude") or closing_longitude or opening_longitude)
    address = clean_text(item.get("address") or closing_address or opening_address)
    city = clean_text(item.get("city") or closing_city or opening_city)

    return {
        "latitude": latitude,
        "longitude": longitude,
        "address": address,
        "city": city,
        "openingLatitude": opening_latitude,
        "openingLongitude": opening_longitude,
        "openingAddress": opening_address,
        "openingCity": opening_city,
        "closingLatitude": closing_latitude,
        "closingLongitude": closing_longitude,
        "closingAddress": closing_address,
        "closingCity": closing_city,
    }


def normalize_driver_submission(record: dict[str, Any] | None) -> dict[str, Any] | None:
    if not record:
        return None

    submission_status = submission_status_from_record(record)
    location_fields = normalize_submission_locations(record, submission_status)

    return {
        "slipNo": normalize_slip_number(record.get("slipNo")),
        "guestName": clean_text(record.get("guestName")),
        "guestMobile": normalize_phone(record.get("guestMobile")),
        "carNumber": car_number_from_record(record),
        "driverName": driver_name_from_record(record),
        "driverPhoneNumber": driver_phone_from_record(record),
        "driverNumber": driver_phone_from_record(record),
        "submissionStatus": submission_status,
        "dutyDate": clean_text(record.get("dutyDate")),
        "startTime": clean_text(record.get("startTime")),
        "reportingPlace": clean_text(record.get("reportingPlace")),
        "startMeter": record.get("startMeter", ""),
        "closeDate": clean_text(record.get("closeDate")),
        "closeTime": clean_text(record.get("closeTime")),
        "closeMeter": record.get("closeMeter", ""),
        "openingImage": clean_text(record.get("openingImage")),
        "closingImage": clean_text(record.get("closingImage")),
        "timestamp": clean_text(record.get("timestamp")),
        **location_fields,
        "openingSavedAt": clean_text(
            record.get("openingSavedAt") or record.get("updatedAt") or record.get("submittedAt")
        ),
        "updatedAt": clean_text(record.get("updatedAt") or record.get("submittedAt")),
        "submittedAt": clean_text(record.get("submittedAt")),
    }


def build_submission_snapshot_from_slip(slip: dict[str, Any]) -> dict[str, Any]:
    return {
        "slipNo": slip["slipNo"],
        "carNumber": car_number_from_record(slip),
        "driverName": driver_name_from_record(slip),
        "driverPhoneNumber": driver_phone_from_record(slip),
        "guestName": slip["guestName"],
        "guestMobile": slip["guestMobile"],
        "driverNumber": driver_phone_from_record(slip),
        "dutyDate": slip["dutyDate"],
        "startTime": slip["startTime"],
        "reportingPlace": slip["reportingPlace"],
    }


def sort_submissions(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        records,
        key=lambda item: item.get("submittedAt") or item.get("updatedAt") or "",
        reverse=True,
    )


def driver_access_allowed(slip: dict[str, Any] | None, provided_token: Any) -> bool:
    if not slip:
        return False

    stored_token = driver_token_from_record(slip)
    if not stored_token:
        return False
    provided = clean_text(provided_token)
    if not provided:
        return False
    return compare_digest(stored_token, provided)


def timestamp_now() -> str:
    return datetime.utcnow().isoformat(timespec="seconds") + "Z"


def parse_image_timestamp(value: Any) -> datetime:
    raw = clean_text(value)
    if not raw:
        return datetime.utcnow()

    normalized = raw.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        pass

    try:
        return datetime.strptime(raw, "%Y-%m-%d")
    except ValueError:
        return datetime.utcnow()


def normalize_image_slip_label(value: Any) -> str:
    normalized = normalize_slip_number(value)
    match = re.fullmatch(r"TIC-(\d{4})", normalized)
    if match:
        return normalized

    digits = re.search(r"(\d+)", clean_text(value))
    if digits:
        return f"TIC-{int(digits.group(1)):04d}"

    return "UNKNOWN"


def build_image_destination(prefix: str, slip_no: str, captured_at: Any, extension: str) -> Path:
    image_timestamp = parse_image_timestamp(captured_at)
    month_folder = image_timestamp.strftime("%Y-%m")
    date_label = image_timestamp.strftime("%Y-%m-%d")
    safe_slip_no = secure_filename(normalize_image_slip_label(slip_no)) or "UNKNOWN"
    target_dir = IMAGE_UPLOADS_DIR / month_folder / safe_slip_no
    target_dir.mkdir(parents=True, exist_ok=True)

    file_stem = f"{prefix}_{safe_slip_no}_{date_label}"
    destination = target_dir / f"{file_stem}{extension}"
    counter = 1
    while destination.exists():
        destination = target_dir / f"{file_stem}_{counter}{extension}"
        counter += 1
    return destination


def resolve_upload_path(file_url: str | None) -> Path | None:
    normalized_url = clean_text(file_url).split("?", 1)[0].replace("\\", "/")
    if not normalized_url:
        return None

    if "/uploads/" in normalized_url:
        relative_path = normalized_url.split("/uploads/", 1)[1]
    else:
        relative_path = normalized_url.lstrip("/")
    if not relative_path:
        return None

    uploads_root = UPLOADS_DIR.resolve()
    target = (UPLOADS_DIR / Path(relative_path)).resolve()
    try:
        target.relative_to(uploads_root)
    except ValueError:
        return None
    return target


def safe_next_path(value: str) -> str:
    target = clean_text(value) or "/"
    if not target.startswith("/") or target.startswith("//"):
        return "/"
    return target


def current_request_path() -> str:
    return request.full_path.rstrip("?")


def excel_column_name(index: int) -> str:
    name = ""
    current = index
    while current > 0:
        current, remainder = divmod(current - 1, 26)
        name = chr(65 + remainder) + name
    return name


def xml_safe_text(value: Any) -> str:
    text = clean_text(value)
    text = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F]", "", text)
    return xml_escape(text)


def build_excel_hyperlink(value: Any, target: str) -> dict[str, str]:
    return {
        "type": "hyperlink",
        "value": clean_text(value),
        "target": clean_text(target),
    }


def build_excel_cell(column_index: int, row_index: int, value: Any) -> str:
    reference = f"{excel_column_name(column_index)}{row_index}"

    if isinstance(value, dict) and value.get("type") == "hyperlink":
        return (
            f'<c r="{reference}" t="inlineStr">'
            f'<is><t xml:space="preserve">{xml_safe_text(value.get("value"))}</t></is>'
            f"</c>"
        )

    return (
        f'<c r="{reference}" t="inlineStr">'
        f'<is><t xml:space="preserve">{xml_safe_text(value)}</t></is>'
        f"</c>"
    )


def build_excel_sheet_xml(headers: list[str], rows: list[list[Any]]) -> tuple[str, str]:
    xml_rows: list[str] = []
    hyperlinks: list[str] = []
    hyperlink_relationships: list[str] = []
    hyperlink_index = 1
    all_rows = [headers, *rows]

    for row_index, row_values in enumerate(all_rows, start=1):
        row_cells: list[str] = []
        for column_index, value in enumerate(row_values, start=1):
            row_cells.append(build_excel_cell(column_index, row_index, value))
            if (
                row_index > 1
                and isinstance(value, dict)
                and value.get("type") == "hyperlink"
                and clean_text(value.get("target"))
            ):
                reference = f"{excel_column_name(column_index)}{row_index}"
                relationship_id = f"rId{hyperlink_index}"
                hyperlinks.append(f'<hyperlink ref="{reference}" r:id="{relationship_id}"/>')
                hyperlink_relationships.append(
                    f'<Relationship Id="{relationship_id}" '
                    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
                    f'Target="{xml_safe_text(value.get("target"))}" TargetMode="External"/>'
                )
                hyperlink_index += 1
        cells = "".join(row_cells)
        xml_rows.append(f'<row r="{row_index}">{cells}</row>')

    hyperlinks_xml = f"<hyperlinks>{''.join(hyperlinks)}</hyperlinks>" if hyperlinks else ""
    worksheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<sheetData>"
        f"{''.join(xml_rows)}"
        "</sheetData>"
        f"{hyperlinks_xml}"
        "</worksheet>"
    )
    relationships_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f"{''.join(hyperlink_relationships)}"
        "</Relationships>"
        if hyperlink_relationships
        else ""
    )
    return worksheet_xml, relationships_xml


def normalize_excel_base_url(base_url: str | None = None) -> str:
    raw = clean_text(base_url) or clean_text(os.environ.get("PUBLIC_BASE_URL"))
    if not raw:
        return ""
    if "://" not in raw:
        raw = f"https://{raw}"
    return raw.rstrip("/") + "/"


def build_public_file_url(path: Any, base_url: str | None = None) -> str:
    cleaned_path = clean_text(path)
    normalized_base_url = normalize_excel_base_url(base_url)
    if not cleaned_path:
        return ""
    if cleaned_path.startswith(("http://", "https://")):
        return cleaned_path
    if not normalized_base_url:
        return cleaned_path
    relative_path = posixpath.normpath("/" + cleaned_path.lstrip("/"))
    return urljoin(normalized_base_url, relative_path.lstrip("/"))


def build_sheet_rows(
    records: list[dict[str, Any]],
    columns: list[tuple[str, str]],
    *,
    base_url: str | None = None,
    hyperlink_keys: set[str] | None = None,
) -> list[list[Any]]:
    hyperlink_keys = hyperlink_keys or set()
    rows: list[list[Any]] = []

    for record in records:
        row_values: list[Any] = []
        for key, _label in columns:
            value = record.get(key, "")
            if key in hyperlink_keys:
                target = build_public_file_url(value, base_url)
                row_values.append(build_excel_hyperlink(target, target) if target else "")
            else:
                row_values.append(value)
        rows.append(row_values)

    return rows


def write_excel_workbook(
    destination: Path,
    sheets: list[tuple[str, list[str], list[list[Any]]]],
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp_path = destination.with_suffix(f"{destination.suffix}.tmp")

    content_overrides = "".join(
        f'<Override PartName="/xl/worksheets/sheet{index}.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for index, _sheet in enumerate(sheets, start=1)
    )
    workbook_sheets = "".join(
        f'<sheet name="{xml_safe_text(sheet_name)}" sheetId="{index}" r:id="rId{index}"/>'
        for index, (sheet_name, _headers, _rows) in enumerate(sheets, start=1)
    )
    workbook_rels = "".join(
        f'<Relationship Id="rId{index}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        f'Target="worksheets/sheet{index}.xml"/>'
        for index, _sheet in enumerate(sheets, start=1)
    )
    heading_pairs = (
        '<vt:vector size="2" baseType="variant">'
        "<vt:variant><vt:lpstr>Worksheets</vt:lpstr></vt:variant>"
        f"<vt:variant><vt:i4>{len(sheets)}</vt:i4></vt:variant>"
        "</vt:vector>"
    )
    titles_of_parts = "".join(
        f"<vt:lpstr>{xml_safe_text(sheet_name)}</vt:lpstr>"
        for sheet_name, _headers, _rows in sheets
    )
    timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")

    with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/xl/workbook.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                '<Override PartName="/docProps/core.xml" '
                'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
                '<Override PartName="/docProps/app.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
                f"{content_overrides}"
                "</Types>"
            ),
        )
        archive.writestr(
            "_rels/.rels",
            (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                'Target="xl/workbook.xml"/>'
                '<Relationship Id="rId2" '
                'Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" '
                'Target="docProps/core.xml"/>'
                '<Relationship Id="rId3" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" '
                'Target="docProps/app.xml"/>'
                "</Relationships>"
            ),
        )
        archive.writestr(
            "docProps/core.xml",
            (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<cp:coreProperties '
                'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/" '
                'xmlns:dcterms="http://purl.org/dc/terms/" '
                'xmlns:dcmitype="http://purl.org/dc/dcmitype/" '
                'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                "<dc:creator>Travel Info Center</dc:creator>"
                "<cp:lastModifiedBy>Travel Info Center</cp:lastModifiedBy>"
                f'<dcterms:created xsi:type="dcterms:W3CDTF">{timestamp}</dcterms:created>'
                f'<dcterms:modified xsi:type="dcterms:W3CDTF">{timestamp}</dcterms:modified>'
                "</cp:coreProperties>"
            ),
        )
        archive.writestr(
            "docProps/app.xml",
            (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '
                'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
                "<Application>Travel Info Center</Application>"
                f"<HeadingPairs>{heading_pairs}</HeadingPairs>"
                f'<TitlesOfParts><vt:vector size="{len(sheets)}" baseType="lpstr">{titles_of_parts}</vt:vector></TitlesOfParts>'
                "</Properties>"
            ),
        )
        archive.writestr(
            "xl/workbook.xml",
            (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                f"<sheets>{workbook_sheets}</sheets>"
                "</workbook>"
            ),
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f"{workbook_rels}"
                "</Relationships>"
            ),
        )

        for index, (_sheet_name, headers, rows) in enumerate(sheets, start=1):
            sheet_xml, relationships_xml = build_excel_sheet_xml(headers, rows)
            archive.writestr(
                f"xl/worksheets/sheet{index}.xml",
                sheet_xml,
            )
            if relationships_xml:
                archive.writestr(
                    f"xl/worksheets/_rels/sheet{index}.xml.rels",
                    relationships_xml,
                )

    temp_path.replace(destination)


def parse_month_from_values(*values: Any) -> tuple[int, int]:
    for value in values:
        raw = clean_text(value)
        if not raw:
            continue
        match = re.match(r"^(\d{4})-(\d{2})", raw)
        if match:
            year = int(match.group(1))
            month = int(match.group(2))
            if 1 <= month <= 12:
                return year, month
    now = datetime.utcnow()
    return now.year, now.month


def request_month_year() -> tuple[int, int]:
    now = datetime.utcnow()
    raw_year = clean_text(request.args.get("year"))
    raw_month = clean_text(request.args.get("month"))
    if not raw_year and not raw_month:
        return now.year, now.month

    try:
        year = int(raw_year)
        month = int(raw_month)
    except ValueError as exc:
        raise ValueError("Please select a valid month and year.") from exc

    if year < 2000 or year > 2100 or month < 1 or month > 12:
        raise ValueError("Please select a valid month and year.")
    return year, month


def record_month_key(record: dict[str, Any], *date_keys: str) -> tuple[int, int]:
    values = [record.get(key) for key in date_keys]
    return parse_month_from_values(*values)


def monthly_excel_path(year: int, month: int) -> Path:
    month_name = MONTH_FOLDER_NAMES[month - 1]
    return DATA_DIR / str(year) / month_name / f"{MONTHLY_EXCEL_FILE_PREFIX}_{year}-{month:02d}.xlsx"


def monthly_fleet_excel_path(year: int, month: int) -> Path:
    month_name = MONTH_FOLDER_NAMES[month - 1]
    return DATA_DIR / str(year) / month_name / f"{MONTHLY_FLEET_EXCEL_FILE_PREFIX}_{year}-{month:02d}.xlsx"


def monthly_employees_excel_path(year: int, month: int) -> Path:
    month_name = MONTH_FOLDER_NAMES[month - 1]
    return DATA_DIR / str(year) / month_name / f"{MONTHLY_EMPLOYEES_EXCEL_FILE_PREFIX}_{year}-{month:02d}.xlsx"


def discover_monthly_excel_files() -> list[Path]:
    if not DATA_DIR.exists():
        return []
    monthly_files = [
        path
        for path in DATA_DIR.rglob(f"{MONTHLY_EXCEL_FILE_PREFIX}_*.xlsx")
        if path.is_file()
    ]

    def file_month_key(path: Path) -> tuple[int, int, str]:
        match = re.search(r"(\d{4})-(\d{2})", path.name)
        if match:
            return int(match.group(1)), int(match.group(2)), path.as_posix()
        return 0, 0, path.as_posix()

    return sorted(monthly_files, key=file_month_key)


def discover_excel_files_by_prefix(prefix: str) -> list[Path]:
    if not DATA_DIR.exists():
        return []
    return sorted(
        path
        for path in DATA_DIR.rglob(f"{prefix}_*.xlsx")
        if path.is_file()
    )


def row_record_from_headers(
    headers: list[str],
    row: list[str],
    columns: list[tuple[str, str]],
) -> dict[str, str]:
    label_to_key = {label: key for key, label in columns}
    record: dict[str, str] = {}
    for index, header in enumerate(headers):
        key = label_to_key.get(header)
        if key:
            record[key] = clean_text(row[index] if index < len(row) else "")
    return record


def read_excel_workbook(path: Path) -> dict[str, list[dict[str, str]]]:
    if not path.exists():
        return {}

    namespace = {
        "main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
        "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
        "officeRel": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    }

    try:
        with zipfile.ZipFile(path) as archive:
            workbook_xml = ElementTree.fromstring(archive.read("xl/workbook.xml"))
            rels_xml = ElementTree.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
            rel_targets = {
                rel.attrib.get("Id", ""): rel.attrib.get("Target", "")
                for rel in rels_xml.findall("rel:Relationship", namespace)
            }
            sheets: dict[str, list[dict[str, str]]] = {}
            for sheet in workbook_xml.findall("main:sheets/main:sheet", namespace):
                sheet_name = clean_text(sheet.attrib.get("name"))
                relation_id = sheet.attrib.get(
                    "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id",
                    "",
                )
                target = rel_targets.get(relation_id)
                if not sheet_name or not target:
                    continue

                sheet_path = posixpath.normpath(f"xl/{target}")
                sheet_xml = ElementTree.fromstring(archive.read(sheet_path))
                parsed_rows: list[list[str]] = []
                for row_xml in sheet_xml.findall("main:sheetData/main:row", namespace):
                    row_values: list[str] = []
                    for cell in row_xml.findall("main:c", namespace):
                        text_node = cell.find("main:is/main:t", namespace)
                        row_values.append(text_node.text if text_node is not None and text_node.text else "")
                    parsed_rows.append(row_values)

                if not parsed_rows:
                    sheets[sheet_name] = []
                    continue
                headers = [clean_text(value) for value in parsed_rows[0]]
                sheets[sheet_name] = [
                    dict(zip(headers, row + [""] * max(0, len(headers) - len(row))))
                    for row in parsed_rows[1:]
                ]
            return sheets
    except (KeyError, OSError, zipfile.BadZipFile, ElementTree.ParseError):
        return {}


def excel_sheet_records(
    workbook: dict[str, list[dict[str, str]]],
    sheet_name: str,
    columns: list[tuple[str, str]],
) -> list[dict[str, str]]:
    label_to_key = {label: key for key, label in columns}
    records: list[dict[str, str]] = []
    for row in workbook.get(sheet_name, []):
        record = {
            key: clean_text(row.get(label))
            for label, key in label_to_key.items()
        }
        if any(record.values()):
            records.append(record)
    return records


def merge_unique_records(
    existing: list[dict[str, Any]],
    incoming: list[dict[str, Any]],
    key_name: str,
) -> tuple[list[dict[str, Any]], bool]:
    merged = list(existing)
    index_by_key = {clean_text(item.get(key_name)): position for position, item in enumerate(merged)}
    changed = False
    for record in incoming:
        key = clean_text(record.get(key_name))
        if not key:
            continue
        if key in index_by_key:
            existing_record = merged[index_by_key[key]]
            next_record = {**existing_record, **{k: v for k, v in record.items() if clean_text(v)}}
            if next_record != existing_record:
                merged[index_by_key[key]] = next_record
                changed = True
        else:
            index_by_key[key] = len(merged)
            merged.append(record)
            changed = True
    return merged, changed


def read_json_cache_or_empty(file_path: Path) -> list[dict[str, Any]]:
    try:
        return read_json(file_path)
    except StorageError:
        return []


def restore_json_cache_from_monthly_excels() -> None:
    monthly_files = discover_monthly_excel_files()
    fleet_files = discover_excel_files_by_prefix(MONTHLY_FLEET_EXCEL_FILE_PREFIX)
    employee_files = discover_excel_files_by_prefix(MONTHLY_EMPLOYEES_EXCEL_FILE_PREFIX)
    if not monthly_files and not fleet_files and not employee_files:
        return

    cars_from_excel: list[dict[str, Any]] = []
    employees_from_excel: list[dict[str, Any]] = []
    slips_from_excel: list[dict[str, Any]] = []
    submissions_from_excel: list[dict[str, Any]] = []

    for workbook_path in fleet_files:
        workbook = read_excel_workbook(workbook_path)
        cars_from_excel.extend(
            normalize_car_record(item)
            for item in excel_sheet_records(workbook, "Fleet", CAR_EXPORT_COLUMNS)
        )

    for workbook_path in employee_files:
        workbook = read_excel_workbook(workbook_path)
        employees_from_excel.extend(
            employee_storage_record(item)
            for item in excel_sheet_records(workbook, "Employees", EMPLOYEE_EXPORT_COLUMNS)
        )

    for workbook_path in monthly_files:
        workbook = read_excel_workbook(workbook_path)
        # Backward compatibility for older monthly workbooks that included these sheets.
        cars_from_excel.extend(
            normalize_car_record(item)
            for item in excel_sheet_records(workbook, "Fleet", CAR_EXPORT_COLUMNS)
        )
        employees_from_excel.extend(
            employee_storage_record(item)
            for item in excel_sheet_records(workbook, "Employees", EMPLOYEE_EXPORT_COLUMNS)
        )
        slips_from_excel.extend(
            {
                **item,
                "slipNo": normalize_slip_number(item.get("slipNo")),
                "carNumber": normalize_car_number(item.get("carNumber")),
                "driverPhoneNumber": normalize_phone(item.get("driverPhoneNumber")),
                "driverNumber": normalize_phone(item.get("driverPhoneNumber")),
                "guestMobile": normalize_phone(item.get("guestMobile")),
                "driverSubmission": None,
            }
            for item in excel_sheet_records(workbook, "Slips", SLIP_EXPORT_COLUMNS)
        )
        submissions_from_excel.extend(
            normalize_driver_submission(item) or {}
            for item in excel_sheet_records(workbook, "Submissions", SUBMISSION_EXPORT_COLUMNS)
        )

    with DATA_LOCK:
        cars, cars_changed = merge_unique_records(read_json_cache_or_empty(CARS_FILE), cars_from_excel, "car_number")
        employees, employees_changed = merge_unique_records(
            read_json_cache_or_empty(EMPLOYEES_FILE),
            employees_from_excel,
            "username",
        )
        slips, slips_changed = merge_unique_records(read_json_cache_or_empty(SLIPS_FILE), slips_from_excel, "slipNo")
        submissions, submissions_changed = merge_unique_records(
            read_json_cache_or_empty(SUBMISSIONS_FILE),
            [item for item in submissions_from_excel if item],
            "slipNo",
        )

        submission_map = {
            item["slipNo"]: item
            for item in submissions
            if clean_text(item.get("slipNo"))
        }
        next_slips = []
        for slip in slips:
            slip_no = clean_text(slip.get("slipNo"))
            submission = normalize_driver_submission(slip.get("driverSubmission") or submission_map.get(slip_no))
            next_slips.append({**slip, "driverSubmission": submission})
        if next_slips != slips:
            slips = next_slips
            slips_changed = True

        if cars_changed:
            write_json(CARS_FILE, read_cars_from_payload(cars), sync_excel=False)
        if employees_changed:
            write_json(EMPLOYEES_FILE, employees, sync_excel=False)
        if submissions_changed:
            write_json(SUBMISSIONS_FILE, sort_submissions(submissions), sync_excel=False)
        if slips_changed:
            write_json(SLIPS_FILE, slips, sync_excel=False)


def read_cars_from_payload(payload: list[dict[str, Any]]) -> list[dict[str, str]]:
    cars = [
        normalize_car_record(item)
        for item in payload
        if isinstance(item, dict)
    ]
    cars = [item for item in cars if any(item.values())]
    cars.sort(key=lambda item: item["car_number"])
    return cars


def monthly_workbook_sheets(
    *,
    slips: list[dict[str, Any]],
    submissions: list[dict[str, Any]],
    base_url: str | None = None,
) -> list[tuple[str, list[str], list[list[Any]]]]:
    submission_map = {item["slipNo"]: item for item in submissions if clean_text(item.get("slipNo"))}
    combined_rows = [
        build_combined_record(slip, slip.get("driverSubmission") or submission_map.get(slip["slipNo"]))
        for slip in slips
    ]
    return [
        (
            "Slips",
            [label for _key, label in SLIP_EXPORT_COLUMNS],
            build_sheet_rows(slips, SLIP_EXPORT_COLUMNS),
        ),
        (
            "Submissions",
            [label for _key, label in SUBMISSION_EXPORT_COLUMNS],
            build_sheet_rows(
                submissions,
                SUBMISSION_EXPORT_COLUMNS,
                base_url=base_url,
                hyperlink_keys={"openingImage", "closingImage"},
            ),
        ),
        (
            "Combined Records",
            [label for _key, label in COMBINED_EXPORT_COLUMNS],
            build_sheet_rows(
                combined_rows,
                COMBINED_EXPORT_COLUMNS,
                base_url=base_url,
                hyperlink_keys={"openingImage", "closingImage"},
            ),
        ),
    ]


def write_monthly_excel_workbooks(
    *,
    cars: list[dict[str, Any]],
    employees: list[dict[str, Any]],
    slips: list[dict[str, Any]],
    submissions: list[dict[str, Any]],
    base_url: str | None = None,
) -> None:
    month_keys: set[tuple[int, int]] = {
        record_month_key(slip, "createdAt", "dutyDate")
        for slip in slips
    }
    month_keys.update(
        record_month_key(submission, "submittedAt", "openingSavedAt", "timestamp", "dutyDate")
        for submission in submissions
    )

    for year, month in sorted(month_keys):
        monthly_slips = [
            slip
            for slip in slips
            if record_month_key(slip, "createdAt", "dutyDate") == (year, month)
        ]
        monthly_submissions = [
            submission
            for submission in submissions
            if record_month_key(submission, "submittedAt", "openingSavedAt", "timestamp", "dutyDate") == (year, month)
        ]
        write_excel_workbook(
            monthly_excel_path(year, month),
            monthly_workbook_sheets(
                slips=monthly_slips,
                submissions=monthly_submissions,
                base_url=base_url,
            ),
        )

    if cars or employees:
        year, month = parse_month_from_values(timestamp_now())
        if cars:
            write_excel_workbook(
                monthly_fleet_excel_path(year, month),
                [
                    (
                        "Fleet",
                        [label for _key, label in CAR_EXPORT_COLUMNS],
                        build_sheet_rows(cars, CAR_EXPORT_COLUMNS),
                    )
                ],
            )
        if employees:
            write_excel_workbook(
                monthly_employees_excel_path(year, month),
                [
                    (
                        "Employees",
                        [label for _key, label in EMPLOYEE_EXPORT_COLUMNS],
                        build_sheet_rows(employees, EMPLOYEE_EXPORT_COLUMNS),
                    )
                ],
            )


def ensure_monthly_excel_workbook(year: int, month: int, base_url: str | None = None) -> Path:
    sync_excel_workbook(base_url)
    destination = monthly_excel_path(year, month)
    if destination.exists():
        return destination

    slips = [
        slip
        for slip in read_json(SLIPS_FILE)
        if record_month_key(slip, "createdAt", "dutyDate") == (year, month)
    ]
    submissions = [
        normalized
        for item in read_json(SUBMISSIONS_FILE)
        if isinstance(item, dict)
        for normalized in [normalize_driver_submission(item)]
        if normalized
        and record_month_key(normalized, "submittedAt", "openingSavedAt", "timestamp", "dutyDate") == (year, month)
    ]
    write_excel_workbook(
        destination,
        monthly_workbook_sheets(
            slips=slips,
            submissions=submissions,
            base_url=base_url,
        ),
    )
    return destination


def sync_excel_workbook(base_url: str | None = None) -> None:
    slips = read_json(SLIPS_FILE)
    submissions = [
        normalized
        for item in read_json(SUBMISSIONS_FILE)
        if isinstance(item, dict)
        for normalized in [normalize_driver_submission(item)]
        if normalized
    ]
    cars = read_cars()
    employees = read_json(EMPLOYEES_FILE)
    submission_map = {item["slipNo"]: item for item in submissions}
    combined_rows = [
        build_combined_record(slip, slip.get("driverSubmission") or submission_map.get(slip["slipNo"]))
        for slip in slips
    ]
    sheets = [
        (
            "Slips",
            [label for _key, label in SLIP_EXPORT_COLUMNS],
            build_sheet_rows(slips, SLIP_EXPORT_COLUMNS),
        ),
        (
            "Submissions",
            [label for _key, label in SUBMISSION_EXPORT_COLUMNS],
            build_sheet_rows(
                submissions,
                SUBMISSION_EXPORT_COLUMNS,
                base_url=base_url,
                hyperlink_keys={"openingImage", "closingImage"},
            ),
        ),
        (
            "Combined Records",
            [label for _key, label in COMBINED_EXPORT_COLUMNS],
            build_sheet_rows(
                combined_rows,
                COMBINED_EXPORT_COLUMNS,
                base_url=base_url,
                hyperlink_keys={"openingImage", "closingImage"},
            ),
        ),
    ]
    write_excel_workbook(EXCEL_EXPORT_FILE, sheets)
    write_excel_workbook(
        FLEET_EXCEL_FILE,
        [
            (
                "Fleet",
                [label for _key, label in CAR_EXPORT_COLUMNS],
                build_sheet_rows(cars, CAR_EXPORT_COLUMNS),
            )
        ],
    )
    write_excel_workbook(
        EMPLOYEES_EXCEL_FILE,
        [
            (
                "Employees",
                [label for _key, label in EMPLOYEE_EXPORT_COLUMNS],
                build_sheet_rows(employees, EMPLOYEE_EXPORT_COLUMNS),
            )
        ],
    )
    write_monthly_excel_workbooks(
        cars=cars,
        employees=employees,
        slips=slips,
        submissions=submissions,
        base_url=base_url,
    )


def upload_file_matches_month(file_path: Path, year: int, month: int) -> bool:
    relative_parts = file_path.relative_to(UPLOADS_DIR).parts
    month_label = f"{year}-{month:02d}"
    if month_label in relative_parts:
        return True
    return month_label in file_path.name


def build_image_export_archive(year: int | None = None, month: int | None = None) -> BytesIO:
    archive_buffer = BytesIO()
    with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for file_path in sorted(path for path in UPLOADS_DIR.rglob("*") if path.is_file()):
            if year is not None and month is not None and not upload_file_matches_month(file_path, year, month):
                continue
            archive.write(file_path, arcname=file_path.relative_to(UPLOADS_DIR).as_posix())
    archive_buffer.seek(0)
    return archive_buffer


def remove_uploaded_file(file_url: str | None) -> None:
    if not file_url:
        return
    uploads_root = UPLOADS_DIR.resolve()
    target = resolve_upload_path(file_url)
    if target is None:
        return

    if not target.exists() or not target.is_file():
        return

    target.unlink(missing_ok=True)
    schedule_google_drive_backup("uploaded file removed")

    parent = target.parent
    while parent != uploads_root and parent.exists():
        try:
            parent.rmdir()
        except OSError:
            break
        parent = parent.parent


def convert_uploaded_image_to_jpeg(file_storage, destination: Path) -> None:
    try:
        file_storage.stream.seek(0)
    except (AttributeError, OSError):
        pass

    try:
        with Image.open(file_storage.stream) as source_image:
            image = ImageOps.exif_transpose(source_image)
            if image.mode in {"RGBA", "LA"} or (image.mode == "P" and "transparency" in image.info):
                rgba_image = image.convert("RGBA")
                background = Image.new("RGB", rgba_image.size, (255, 255, 255))
                background.paste(rgba_image, mask=rgba_image.getchannel("A"))
                image = background
            else:
                image = image.convert("RGB")
            image.save(destination, format="JPEG", quality=92, optimize=True)
    except UnidentifiedImageError as exc:
        raise ValueError("Only JPG, PNG, and WEBP images are allowed.") from exc
    finally:
        try:
            file_storage.stream.seek(0)
        except (AttributeError, OSError):
            pass


def save_image(file_storage, prefix: str, slip_no: str, captured_at: Any) -> str:
    if not file_storage or not file_storage.filename:
        raise ValueError("Missing required image upload.")

    file_name = secure_filename(file_storage.filename)
    extension = Path(file_name).suffix.lower()
    if extension and extension not in ALLOWED_EXTENSIONS:
        raise ValueError("Only JPG, PNG, and WEBP images are allowed.")

    destination = build_image_destination(prefix, slip_no, captured_at, ".jpeg")
    convert_uploaded_image_to_jpeg(file_storage, destination)
    return f"/uploads/{destination.relative_to(UPLOADS_DIR).as_posix()}"


def build_dashboard_rows(
    slip_query: str = "",
    duty_date: str = "",
) -> list[dict[str, Any]]:
    slips = read_json(SLIPS_FILE)
    submissions = read_json(SUBMISSIONS_FILE)
    submission_map = {item["slipNo"]: item for item in submissions}
    rows: list[dict[str, Any]] = []

    for slip in slips:
        submission = slip.get("driverSubmission") or submission_map.get(slip["slipNo"])
        row = build_combined_record(slip, submission)
        rows.append(row)

    if slip_query:
        needle = slip_query.lower()
        rows = [row for row in rows if needle in row["slipNo"].lower()]

    if duty_date:
        rows = [row for row in rows if row["dutyDate"] == duty_date]

    rows.sort(key=lambda item: item["createdAt"], reverse=True)
    return rows


def build_combined_record(
    slip: dict[str, Any],
    submission: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_submission = normalize_driver_submission(submission)
    car_number = car_number_from_record(slip) or car_number_from_record(submission)
    driver_name = driver_name_from_record(slip) or driver_name_from_record(submission)
    driver_phone = driver_phone_from_record(slip) or driver_phone_from_record(submission)
    submission_status = (
        normalized_submission.get("submissionStatus", "pending")
        if normalized_submission
        else "pending"
    )
    status_label = {
        "completed": "Submitted",
        "opening_saved": "Opening Saved",
    }.get(submission_status, "Pending")
    map_latitude = (
        normalized_submission.get("closingLatitude")
        or normalized_submission.get("openingLatitude")
        or normalized_submission.get("latitude")
        if normalized_submission
        else ""
    )
    map_longitude = (
        normalized_submission.get("closingLongitude")
        or normalized_submission.get("openingLongitude")
        or normalized_submission.get("longitude")
        if normalized_submission
        else ""
    )
    return {
        "slipNo": slip["slipNo"],
        "carNumber": car_number,
        "driverName": driver_name,
        "driverPhoneNumber": driver_phone,
        "guestName": slip["guestName"],
        "guestMobile": slip["guestMobile"],
        "driverNumber": driver_phone,
        "driverAccessToken": clean_text(slip.get("driverAccessToken")),
        "dutyDate": slip["dutyDate"],
        "startTime": slip["startTime"],
        "reportingPlace": slip["reportingPlace"],
        "createdAt": slip.get("createdAt", ""),
        "status": status_label,
        "submissionStatus": submission_status,
        "startMeter": normalized_submission.get("startMeter", "") if normalized_submission else "",
        "closeMeter": normalized_submission.get("closeMeter", "") if normalized_submission else "",
        "closeDate": normalized_submission.get("closeDate", "") if normalized_submission else "",
        "closeTime": normalized_submission.get("closeTime", "") if normalized_submission else "",
        "timestamp": normalized_submission.get("timestamp", "") if normalized_submission else "",
        "openingSavedAt": normalized_submission.get("openingSavedAt", "") if normalized_submission else "",
        "updatedAt": normalized_submission.get("updatedAt", "") if normalized_submission else "",
        "submittedAt": normalized_submission.get("submittedAt", "") if normalized_submission else "",
        "address": normalized_submission.get("address", "") if normalized_submission else "",
        "city": normalized_submission.get("city", "") if normalized_submission else "",
        "latitude": normalized_submission.get("latitude", "") if normalized_submission else "",
        "longitude": normalized_submission.get("longitude", "") if normalized_submission else "",
        "openingLatitude": normalized_submission.get("openingLatitude", "") if normalized_submission else "",
        "openingLongitude": normalized_submission.get("openingLongitude", "") if normalized_submission else "",
        "openingAddress": normalized_submission.get("openingAddress", "") if normalized_submission else "",
        "openingCity": normalized_submission.get("openingCity", "") if normalized_submission else "",
        "closingLatitude": normalized_submission.get("closingLatitude", "") if normalized_submission else "",
        "closingLongitude": normalized_submission.get("closingLongitude", "") if normalized_submission else "",
        "closingAddress": normalized_submission.get("closingAddress", "") if normalized_submission else "",
        "closingCity": normalized_submission.get("closingCity", "") if normalized_submission else "",
        "openingImage": normalized_submission.get("openingImage", "") if normalized_submission else "",
        "closingImage": normalized_submission.get("closingImage", "") if normalized_submission else "",
        "mapLink": (
            f"https://www.google.com/maps?q={map_latitude},{map_longitude}"
            if map_latitude and map_longitude
            else ""
        ),
    }


def generate_next_slip_number(slips: list[dict[str, Any]] | None = None) -> str:
    records = slips if slips is not None else read_json(SLIPS_FILE)
    highest_number = 0

    for item in records:
        match = re.search(r"(\d+)$", clean_text(item.get("slipNo")))
        if match:
            highest_number = max(highest_number, int(match.group(1)))

    return f"TIC-{highest_number + 1:04d}"


def create_app() -> Flask:
    ensure_storage()
    app = Flask(__name__)
    restore_google_drive_backup_if_needed(app.logger)
    restore_json_cache_from_monthly_excels()
    runtime_secrets = ensure_runtime_secrets(app.logger)
    app.secret_key = runtime_secrets["secretKey"]
    app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = env_flag(
        "SESSION_COOKIE_SECURE",
        normalize_excel_base_url().startswith("https://"),
    )
    app.config["ADMIN_USERNAME"] = runtime_secrets["adminUsername"]
    app.config["ADMIN_PASSWORD_HASH"] = runtime_secrets["adminPasswordHash"]
    read_employees()
    ensure_slip_tokens()
    sync_excel_workbook()
    login_attempts_lock = RLock()
    login_attempts: dict[str, dict[str, Any]] = {}
    login_max_attempts = env_int("LOGIN_MAX_ATTEMPTS", 5, minimum=1)
    login_attempt_window_seconds = env_int("LOGIN_ATTEMPT_WINDOW_SECONDS", 300, minimum=1)
    login_lockout_seconds = env_int("LOGIN_LOCKOUT_SECONDS", 900, minimum=1)

    def login_redirect_response():
        return redirect(f"/login?{urlencode({'next': current_request_path()})}")

    def current_session_role() -> str:
        role = clean_text(session.get("role")).lower()
        if role:
            return role
        return "admin" if session.get("is_admin") else ""

    def role_home_path(role: str) -> str:
        return "/"

    def post_login_redirect_path(role: str, next_path: str) -> str:
        if role != "admin" and (
            next_path.startswith("/admin")
            or next_path.startswith("/employees")
        ):
            return "/"
        if next_path == "/user.html" or next_path.startswith("/login"):
            return "/"
        return next_path

    def find_employee_account(username: str, password: str) -> dict[str, str] | None:
        normalized_username = normalize_login_username(username)

        for account in read_employees():
            if (
                normalize_login_username(account.get("username")) == normalized_username
                and password_matches(
                    password,
                    account.get("passwordHash"),
                    normalizer=normalize_employee_password,
                )
            ):
                return account
        return None

    def login_attempt_key(username: str) -> str:
        forwarded_for = clean_text(request.headers.get("X-Forwarded-For"))
        client_ip = clean_text(forwarded_for.split(",")[0]) if forwarded_for else clean_text(request.remote_addr)
        return f"{client_ip or 'unknown'}|{normalize_login_username(username) or '<blank>'}"

    def active_lockout_seconds(username: str) -> int:
        key = login_attempt_key(username)
        now = datetime.utcnow()
        with login_attempts_lock:
            entry = login_attempts.get(key)
            if not entry:
                return 0

            attempts = [
                attempt
                for attempt in entry.get("attempts", [])
                if now - attempt <= timedelta(seconds=login_attempt_window_seconds)
            ]
            locked_until = entry.get("locked_until")
            if locked_until and locked_until <= now:
                locked_until = None

            if not attempts and not locked_until:
                login_attempts.pop(key, None)
                return 0

            entry["attempts"] = attempts
            entry["locked_until"] = locked_until
            if not locked_until:
                return 0
            return max(1, int((locked_until - now).total_seconds()))

    def register_failed_login(username: str) -> int:
        key = login_attempt_key(username)
        now = datetime.utcnow()
        with login_attempts_lock:
            entry = login_attempts.setdefault(key, {"attempts": [], "locked_until": None})
            attempts = [
                attempt
                for attempt in entry.get("attempts", [])
                if now - attempt <= timedelta(seconds=login_attempt_window_seconds)
            ]
            attempts.append(now)
            locked_until = entry.get("locked_until")
            if len(attempts) >= login_max_attempts:
                locked_until = now + timedelta(seconds=login_lockout_seconds)
                attempts = []

            entry["attempts"] = attempts
            entry["locked_until"] = locked_until
            if not locked_until:
                return 0
            return max(1, int((locked_until - now).total_seconds()))

    def clear_failed_logins(username: str) -> None:
        with login_attempts_lock:
            login_attempts.pop(login_attempt_key(username), None)

    def find_slip_or_restore(slip_no: str) -> dict[str, Any] | None:
        normalized = normalize_slip_number(slip_no)
        if not normalized:
            return None

        slips = read_json(SLIPS_FILE)
        slip = next((item for item in slips if item["slipNo"] == normalized), None)
        if slip or not google_drive_backup_enabled():
            return slip

        try:
            restore_google_drive_backup(force=True)
        except Exception as exc:
            app.logger.warning("Could not restore Google Drive backup while looking for %s: %s", normalized, exc)
            return None

        slips = read_json(SLIPS_FILE)
        return next((item for item in slips if item["slipNo"] == normalized), None)

    def roles_required(*allowed_roles: str):
        login_error = "Admin login required." if allowed_roles == ("admin",) else "Login required."

        def decorator(view_func):
            @wraps(view_func)
            def wrapped(*args, **kwargs):
                role = current_session_role()
                if role in allowed_roles:
                    return view_func(*args, **kwargs)

                if role:
                    if request.path.startswith("/api/"):
                        return jsonify({"error": "You do not have permission to access this resource."}), 403
                    return redirect(role_home_path(role))

                if request.path.startswith("/api/"):
                    return jsonify(
                        {
                            "error": login_error,
                            "loginUrl": f"/login?{urlencode({'next': current_request_path()})}",
                        }
                    ), 401
                return login_redirect_response()

            return wrapped

        return decorator

    def admin_required(view_func):
        return roles_required("admin")(view_func)

    def owner_required(view_func):
        return roles_required("admin")(view_func)

    def staff_required(view_func):
        return roles_required("admin", "employee")(view_func)

    @app.get("/login")
    def login_page():
        role = current_session_role()
        if role in {"admin", "employee"}:
            return redirect(role_home_path(role))
        return send_from_directory(PUBLIC_DIR, "login.html")

    @app.get("/login.html")
    def login_page_alias():
        return redirect("/login")

    @app.get("/")
    @staff_required
    def home():
        return send_from_directory(PUBLIC_DIR, "index.html")

    @app.get("/user.html")
    @staff_required
    def user_page():
        return redirect("/")

    @app.get("/admin.html")
    @admin_required
    def admin_page():
        return send_from_directory(PUBLIC_DIR, "admin.html")

    @app.get("/employees.html")
    @admin_required
    def employees_page():
        return send_from_directory(PUBLIC_DIR, "employees.html")

    @app.get("/driver.html")
    def driver_page():
        slip_no = normalize_slip_number(request.args.get("slip"))
        slip = find_slip_or_restore(slip_no)
        if not driver_access_allowed(slip, request.args.get("token")):
            return "Driver link is invalid or expired.", 403
        return send_from_directory(PUBLIC_DIR, "driver.html")

    @app.get("/css/<path:filename>")
    def css_assets(filename: str):
        return send_from_directory(PUBLIC_DIR / "css", filename)

    @app.get("/js/<path:filename>")
    def js_assets(filename: str):
        return send_from_directory(PUBLIC_DIR / "js", filename)

    @app.get("/assets/<path:filename>")
    def public_assets(filename: str):
        return send_from_directory(PUBLIC_DIR / "assets", filename)

    @app.get("/uploads/<path:filename>")
    @admin_required
    def uploaded_file(filename: str):
        return send_from_directory(UPLOADS_DIR, filename)

    @app.get("/api/health")
    def health():
        return jsonify({"ok": True, "timestamp": timestamp_now()})

    @app.get("/api/backups/google-drive")
    @admin_required
    def google_drive_backup_status():
        with BACKUP_LOCK:
            status = dict(LAST_BACKUP_STATUS)
        status["enabled"] = google_drive_backup_enabled()
        status["configured"] = google_drive_backup_enabled()
        return jsonify(status)

    @app.post("/api/backups/google-drive")
    @admin_required
    def trigger_google_drive_backup():
        if not google_drive_backup_enabled():
            return jsonify(
                {
                    "enabled": False,
                    "ok": False,
                    "error": "Google Drive backup is not configured.",
                }
            ), 400
        schedule_google_drive_backup("manual admin request")
        with BACKUP_LOCK:
            return jsonify(dict(LAST_BACKUP_STATUS)), 202

    @app.post("/api/backups/google-drive/restore")
    @admin_required
    def trigger_google_drive_restore():
        if not google_drive_backup_enabled():
            return jsonify(
                {
                    "enabled": False,
                    "ok": False,
                    "error": "Google Drive backup is not configured.",
                }
            ), 400
        force = env_flag("GOOGLE_DRIVE_ALLOW_MANUAL_RESTORE_OVERWRITE")
        status = restore_google_drive_backup(force=force)
        return jsonify(status), 200 if status.get("ok") else 404

    @app.get("/api/session")
    def session_info():
        role = current_session_role()
        display_name = clean_text(session.get("display_name") or session.get("admin_username"))
        return jsonify(
            {
                "ok": True,
                "authenticated": bool(role),
                "username": display_name,
                "displayName": display_name,
                "role": role,
                "isAdmin": role == "admin",
            }
        )

    @app.post("/api/login")
    def login():
        payload = request.get_json(silent=True) or {}
        username = clean_text(payload.get("username"))
        password = clean_text(payload.get("password"))
        next_path = safe_next_path(payload.get("next"))
        normalized_username = normalize_login_username(username)
        lockout_seconds_remaining = active_lockout_seconds(username)

        session.clear()
        if lockout_seconds_remaining:
            return jsonify(
                {
                    "error": (
                        "Too many login attempts. "
                        f"Try again in {lockout_seconds_remaining} seconds."
                    )
                }
            ), 429

        if (
            normalized_username == normalize_login_username(app.config["ADMIN_USERNAME"])
            and password_matches(password, app.config["ADMIN_PASSWORD_HASH"])
        ):
            clear_failed_logins(username)
            session["role"] = "admin"
            session["is_admin"] = True
            session["admin_username"] = app.config["ADMIN_USERNAME"]
            session["display_name"] = app.config["ADMIN_USERNAME"]
            return jsonify(
                {
                    "ok": True,
                    "role": "admin",
                    "redirectTo": post_login_redirect_path("admin", next_path),
                }
            )

        employee = find_employee_account(username, password)
        if not employee:
            session.clear()
            lockout_seconds_remaining = register_failed_login(username)
            if lockout_seconds_remaining:
                return jsonify(
                    {
                        "error": (
                            "Too many login attempts. "
                            f"Try again in {lockout_seconds_remaining} seconds."
                        )
                    }
                ), 429
            return jsonify({"error": "Invalid username or password."}), 401

        clear_failed_logins(username)
        display_name = clean_text(employee.get("displayName") or employee.get("username"))
        session["role"] = "employee"
        session["is_admin"] = False
        session["employee_username"] = clean_text(employee.get("username"))
        session["display_name"] = display_name
        return jsonify(
            {
                "ok": True,
                "role": "employee",
                "redirectTo": post_login_redirect_path("employee", next_path),
            }
        )

    @app.post("/api/logout")
    def logout():
        session.clear()
        return jsonify({"ok": True})

    @app.get("/api/employees")
    @admin_required
    def list_employees():
        employees = [serialize_employee(item) for item in read_employees()]
        return jsonify({"ok": True, "employees": employees})

    @app.post("/api/employees")
    @admin_required
    def create_employee():
        employee, normalized_password = build_employee_record(request.get_json(silent=True) or {})
        missing_fields = []
        if not employee["username"]:
            missing_fields.append("username")
        if not normalized_password:
            missing_fields.append("password")
        if missing_fields:
            return jsonify({"error": "Please fill all required User fields.", "fields": missing_fields}), 400

        with DATA_LOCK:
            employees = read_employees()
            now = timestamp_now()
            employee["createdAt"] = now
            employee["updatedAt"] = now
            employees.append(employee)
            employees.sort(key=lambda item: normalize_login_username(item["displayName"] or item["username"]))
            write_json(
                EMPLOYEES_FILE,
                [employee_storage_record(item) for item in employees],
                sync_excel=False,
            )
            sync_excel_workbook()

        return jsonify(
            {
                "ok": True,
                "employee": serialize_employee(employee),
                "employees": [serialize_employee(item) for item in employees],
            }
        ), 201

    @app.put("/api/employees/<path:employee_id>")
    @admin_required
    def update_employee(employee_id: str):
        employee_key = clean_text(employee_id)
        fallback_username = normalize_login_username(employee_id)
        payload = request.get_json(silent=True) or {}

        with DATA_LOCK:
            employees = read_employees()
            existing = next(
                (
                    item
                    for item in employees
                    if clean_text(item.get("id")) == employee_key
                    or normalize_login_username(item["username"]) == fallback_username
                ),
                None,
            )
            if not existing:
                return jsonify({"error": "User record not found."}), 404

            updated_employee, _normalized_password = build_employee_record(payload, existing=existing)
            if not updated_employee["username"]:
                return jsonify(
                    {"error": "Please fill all required User fields.", "fields": ["username"]},
                ), 400
            if not updated_employee["passwordHash"]:
                return jsonify(
                    {"error": "Please set a password for this User account.", "fields": ["password"]},
                ), 400

            updated_employee["createdAt"] = existing.get("createdAt", "")
            updated_employee["updatedAt"] = timestamp_now()
            next_employees = [
                updated_employee if clean_text(item.get("id")) == clean_text(existing.get("id")) else item
                for item in employees
            ]
            next_employees.sort(key=lambda item: normalize_login_username(item["displayName"] or item["username"]))
            write_json(
                EMPLOYEES_FILE,
                [employee_storage_record(item) for item in next_employees],
                sync_excel=False,
            )
            sync_excel_workbook()

        return jsonify(
            {
                "ok": True,
                "employee": serialize_employee(updated_employee),
                "employees": [serialize_employee(item) for item in next_employees],
            }
        )

    @app.get("/api/cars")
    @staff_required
    def list_cars():
        restore_fleet_cache_if_missing(app.logger)
        return jsonify({"ok": True, "cars": read_cars()})

    @app.post("/api/cars")
    @admin_required
    def create_car():
        car = normalize_car_record(request.get_json(silent=True) or {})
        missing_fields = [key for key, value in car.items() if not value]
        if missing_fields:
            return jsonify({"error": "Please fill all required car fields.", "fields": missing_fields}), 400

        with DATA_LOCK:
            cars = read_cars()
            if any(item["car_number"] == car["car_number"] for item in cars):
                return jsonify({"error": "Car number already exists."}), 409

            cars.append(car)
            cars.sort(key=lambda item: item["car_number"])
            write_json(CARS_FILE, cars)
        return jsonify({"ok": True, "car": car, "cars": cars}), 201

    @app.put("/api/cars/<car_number>")
    @admin_required
    def update_car(car_number: str):
        original_car_number = normalize_car_number(car_number)
        updated_car = normalize_car_record(request.get_json(silent=True) or {})
        missing_fields = [key for key, value in updated_car.items() if not value]
        if missing_fields:
            return jsonify({"error": "Please fill all required car fields.", "fields": missing_fields}), 400

        with DATA_LOCK:
            cars = read_cars()
            existing = next((item for item in cars if item["car_number"] == original_car_number), None)
            if not existing:
                return jsonify({"error": "Car record not found."}), 404

            if (
                updated_car["car_number"] != original_car_number
                and any(item["car_number"] == updated_car["car_number"] for item in cars)
            ):
                return jsonify({"error": "Car number already exists."}), 409

            next_cars = [
                updated_car if item["car_number"] == original_car_number else item
                for item in cars
            ]
            next_cars.sort(key=lambda item: item["car_number"])
            write_json(CARS_FILE, next_cars)
        return jsonify({"ok": True, "car": updated_car, "cars": next_cars})

    @app.post("/api/slips")
    @staff_required
    def create_slip():
        payload = request.get_json(silent=True) or {}
        restore_fleet_cache_if_missing(app.logger)
        with DATA_LOCK:
            slips = read_json(SLIPS_FILE)
            cars = read_cars()
            selected_car_number = normalize_car_number(payload.get("carNumber") or payload.get("car_number"))
            selected_car = next(
                (item for item in cars if item["car_number"] == selected_car_number),
                None,
            )
            car_snapshot = (
                build_car_snapshot(selected_car)
                if selected_car
                else build_car_snapshot_from_payload(payload)
            )
            if not car_snapshot["carNumber"]:
                return jsonify({"error": "Please select a valid car number.", "fields": ["carNumber"]}), 400

            slip_no = normalize_slip_number(payload.get("slipNo")) or generate_next_slip_number(slips)
            slip = {
                **car_snapshot,
                "guestName": clean_text(payload.get("guestName")),
                "guestMobile": normalize_phone(payload.get("guestMobile")),
                "slipNo": slip_no,
                "dutyDate": clean_text(payload.get("dutyDate")),
                "startTime": clean_text(payload.get("startTime")),
                "reportingPlace": clean_text(payload.get("reportingPlace")),
                "driverAccessToken": uuid.uuid4().hex,
                "driverSubmission": None,
            }

            missing_fields = [
                label
                for label, value in (
                    ("carNumber", slip["carNumber"]),
                    ("driverName", slip["driverName"]),
                    ("driverPhoneNumber", slip["driverPhoneNumber"]),
                    ("guestName", slip["guestName"]),
                    ("guestMobile", slip["guestMobile"]),
                    ("slipNo", slip["slipNo"]),
                    ("dutyDate", slip["dutyDate"]),
                    ("startTime", slip["startTime"]),
                    ("reportingPlace", slip["reportingPlace"]),
                )
                if not value
            ]
            if missing_fields:
                return jsonify({"error": "Please fill all required owner fields.", "fields": missing_fields}), 400

            if any(item["slipNo"] == slip_no for item in slips):
                return jsonify({"error": "Duty slip number already exists."}), 409

            slip["createdAt"] = timestamp_now()
            slips.append(slip)
            write_json(SLIPS_FILE, slips)
        return jsonify({"ok": True, "slip": slip}), 201

    @app.get("/api/slips/next-number")
    @staff_required
    def next_slip_number():
        return jsonify({"ok": True, "slipNo": generate_next_slip_number()})

    @app.get("/api/slips/<slip_no>")
    def get_slip(slip_no: str):
        normalized = normalize_slip_number(slip_no)
        slip = find_slip_or_restore(normalized)
        if not slip:
            return jsonify({"error": "Duty slip not found."}), 404
        if not driver_access_allowed(slip, request.args.get("token")):
            return jsonify({"error": "Driver link is invalid or expired."}), 403
        normalized_slip = {
            **slip,
            "carNumber": car_number_from_record(slip),
            "driverName": driver_name_from_record(slip),
            "driverPhoneNumber": driver_phone_from_record(slip),
            "driverNumber": driver_phone_from_record(slip),
            "driverSubmission": normalize_driver_submission(slip.get("driverSubmission")),
        }
        return jsonify({"ok": True, "slip": normalized_slip})

    @app.get("/api/submissions")
    @admin_required
    def submissions():
        slip_query = clean_text(request.args.get("slip"))
        duty_date = clean_text(request.args.get("date"))
        rows = build_dashboard_rows(slip_query, duty_date)
        return jsonify({"ok": True, "items": [row for row in rows if row["status"] == "Submitted"]})

    @app.get("/api/dashboard")
    @staff_required
    def dashboard():
        slip_query = clean_text(request.args.get("slip"))
        duty_date = clean_text(request.args.get("date"))
        rows = build_dashboard_rows(slip_query, duty_date)
        submitted_count = len([row for row in rows if row["status"] == "Submitted"])
        summary = {
            "total": len(rows),
            "submitted": submitted_count,
            "pending": len(rows) - submitted_count,
        }
        return jsonify({"ok": True, "summary": summary, "items": rows})

    @app.get("/api/exports/excel")
    @staff_required
    def download_excel_export():
        try:
            year, month = request_month_year()
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        excel_file = ensure_monthly_excel_workbook(year, month, request.host_url)
        with excel_file.open("rb") as source:
            excel_buffer = BytesIO(source.read())
        excel_buffer.seek(0)
        return send_file(
            excel_buffer,
            as_attachment=True,
            download_name=excel_file.name,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    @app.get("/api/exports/images")
    @staff_required
    def download_image_export():
        try:
            year, month = request_month_year()
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        archive = build_image_export_archive(year, month)
        download_name = f"travel_info_center_images_{year}-{month:02d}.zip"
        return send_file(
            archive,
            as_attachment=True,
            download_name=download_name,
            mimetype="application/zip",
        )

    @app.get("/api/reverse-geocode")
    def reverse_geocode():
        lat = clean_text(request.args.get("lat"))
        lon = clean_text(request.args.get("lon"))
        if not lat or not lon:
            return jsonify({"error": "Latitude and longitude are required."}), 400

        try:
            response = requests.get(
                "https://nominatim.openstreetmap.org/reverse",
                params={"lat": lat, "lon": lon, "format": "jsonv2"},
                headers={
                    "User-Agent": "TravelInfoCenterDutySlip/1.0",
                    "Accept": "application/json",
                },
                timeout=12,
            )
            response.raise_for_status()
            payload = response.json()
            address = payload.get("display_name", "").strip()
            address_parts = payload.get("address", {})
            city = (
                address_parts.get("city")
                or address_parts.get("town")
                or address_parts.get("village")
                or address_parts.get("county")
                or ""
            )
            return jsonify({"ok": True, "address": address, "city": city})
        except requests.RequestException:
            return jsonify(
                {
                    "ok": False,
                    "address": "",
                    "city": "",
                    "error": "Unable to fetch readable address right now.",
                }
            ), 502

    @app.post("/api/driver-submissions")
    def driver_submission():
        slip_no = normalize_slip_number(request.form.get("slipNo"))
        submission_mode = clean_text(request.form.get("submissionMode")).lower()
        start_meter = clean_text(request.form.get("startMeter"))
        close_date = clean_text(request.form.get("closeDate"))
        close_time = clean_text(request.form.get("closeTime"))
        close_meter = clean_text(request.form.get("closeMeter"))
        timestamp = clean_text(request.form.get("timestamp")) or timestamp_now()
        address = clean_text(request.form.get("address"))
        city = clean_text(request.form.get("city"))
        latitude = clean_text(request.form.get("latitude"))
        longitude = clean_text(request.form.get("longitude"))
        opening_file = request.files.get("openingImage")
        closing_file = request.files.get("closingImage")
        opening_image_path = ""
        closing_image_path = ""
        old_opening_image = ""
        old_closing_image = ""
        try:
            with DATA_LOCK:
                slip = find_slip_or_restore(slip_no)
                if not slip:
                    return jsonify({"error": "Duty slip not found."}), 404
                if not driver_access_allowed(slip, request.form.get("driverToken")):
                    return jsonify({"error": "Driver link is invalid or expired."}), 403
                slips = read_json(SLIPS_FILE)
                if submission_mode not in {"opening", "closing"}:
                    return jsonify({"error": "Invalid driver submission mode."}), 400

                submissions_data = read_json(SUBMISSIONS_FILE)
                existing = next((item for item in submissions_data if item["slipNo"] == slip_no), None)
                existing_status = submission_status_from_record(existing)
                normalized_existing = normalize_driver_submission(existing)
                now = timestamp_now()
                base_submission = build_submission_snapshot_from_slip(slip)

                if submission_mode == "opening":
                    if existing_status == "opening_saved":
                        return jsonify(
                            {
                                "error": "Opening details are already saved for this duty slip. Submit the closing details when the duty ends.",
                            }
                        ), 409
                    if existing_status == "completed":
                        return jsonify({"error": "Closing details were already submitted for this duty slip."}), 409

                    missing_fields = [
                        label
                        for label, value in (
                            ("startMeter", start_meter),
                            ("timestamp", timestamp),
                            ("latitude", latitude),
                            ("longitude", longitude),
                            ("address", address),
                        )
                        if not value
                    ]
                    if opening_file is None:
                        missing_fields.append("openingImage")
                    if missing_fields:
                        return jsonify(
                            {
                                "error": "Please complete the opening details and capture the opening dashboard image.",
                                "fields": sorted(set(missing_fields)),
                            }
                        ), 400

                    try:
                        start_meter_value = float(start_meter)
                    except ValueError:
                        return jsonify({"error": "Start meter must be numeric."}), 400

                    opening_image_path = save_image(opening_file, "opening", slip_no, timestamp)
                    old_opening_image = clean_text(existing.get("openingImage")) if existing else ""
                    submission = {
                        **base_submission,
                        "submissionStatus": "opening_saved",
                        "startMeter": start_meter_value,
                        "closeDate": "",
                        "closeTime": "",
                        "closeMeter": "",
                        "openingImage": opening_image_path,
                        "closingImage": "",
                        "timestamp": timestamp,
                        "latitude": latitude,
                        "longitude": longitude,
                        "address": address,
                        "city": city,
                        "openingLatitude": latitude,
                        "openingLongitude": longitude,
                        "openingAddress": address,
                        "openingCity": city,
                        "closingLatitude": "",
                        "closingLongitude": "",
                        "closingAddress": "",
                        "closingCity": "",
                        "openingSavedAt": now,
                        "updatedAt": now,
                        "submittedAt": "",
                    }
                else:
                    if existing_status == "pending" or not existing:
                        return jsonify({"error": "Save the opening details first, then submit the closing details later."}), 400
                    if existing_status == "completed":
                        return jsonify({"error": "Closing details were already submitted for this duty slip."}), 409

                    missing_fields = [
                        label
                        for label, value in (
                            ("closeDate", close_date),
                            ("closeTime", close_time),
                            ("closeMeter", close_meter),
                            ("timestamp", timestamp),
                            ("latitude", latitude),
                            ("longitude", longitude),
                            ("address", address),
                        )
                        if not value
                    ]
                    if closing_file is None:
                        missing_fields.append("closingImage")
                    if missing_fields:
                        return jsonify(
                            {
                                "error": "Please complete the closing details and capture the closing dashboard image.",
                                "fields": sorted(set(missing_fields)),
                            }
                        ), 400

                    try:
                        start_meter_value = float(existing.get("startMeter"))
                        close_meter_value = float(close_meter)
                    except (TypeError, ValueError):
                        return jsonify({"error": "Meter readings must be numeric."}), 400

                    if close_meter_value < start_meter_value:
                        return jsonify({"error": "Close meter cannot be less than start meter."}), 400

                    if not clean_text(existing.get("openingImage")):
                        return jsonify({"error": "Opening dashboard image is missing. Save the opening details again first."}), 400

                    closing_image_path = save_image(closing_file, "closing", slip_no, timestamp)
                    old_closing_image = clean_text(existing.get("closingImage"))
                    submission = {
                        **base_submission,
                        "submissionStatus": "completed",
                        "startMeter": normalized_existing.get("startMeter") if normalized_existing else existing.get("startMeter"),
                        "closeDate": close_date,
                        "closeTime": close_time,
                        "closeMeter": close_meter_value,
                        "openingImage": normalized_existing.get("openingImage", "") if normalized_existing else existing.get("openingImage", ""),
                        "closingImage": closing_image_path,
                        "timestamp": timestamp,
                        "latitude": latitude,
                        "longitude": longitude,
                        "address": address,
                        "city": city,
                        "openingLatitude": normalized_existing.get("openingLatitude", "") if normalized_existing else "",
                        "openingLongitude": normalized_existing.get("openingLongitude", "") if normalized_existing else "",
                        "openingAddress": normalized_existing.get("openingAddress", "") if normalized_existing else "",
                        "openingCity": normalized_existing.get("openingCity", "") if normalized_existing else "",
                        "closingLatitude": latitude,
                        "closingLongitude": longitude,
                        "closingAddress": address,
                        "closingCity": city,
                        "openingSavedAt": clean_text(
                            (
                                normalized_existing.get("openingSavedAt")
                                if normalized_existing
                                else existing.get("openingSavedAt")
                            )
                            or existing.get("updatedAt")
                            or now
                        ),
                        "updatedAt": now,
                        "submittedAt": now,
                    }

                submissions_without_current = [item for item in submissions_data if item["slipNo"] != slip_no]
                submissions_without_current.append(submission)
                submissions_data = sort_submissions(submissions_without_current)

                updated_slips = []
                for item in slips:
                    if item["slipNo"] == slip_no:
                        updated_slips.append({**item, "driverSubmission": submission})
                    else:
                        updated_slips.append(item)

                write_json(SUBMISSIONS_FILE, submissions_data, sync_excel=False)
                write_json(SLIPS_FILE, updated_slips)
            if old_opening_image and old_opening_image != opening_image_path:
                remove_uploaded_file(old_opening_image)
            if old_closing_image and old_closing_image != closing_image_path:
                remove_uploaded_file(old_closing_image)
            return jsonify({"ok": True, "submission": submission}), 201
        except ValueError as exc:
            remove_uploaded_file(opening_image_path)
            remove_uploaded_file(closing_image_path)
            return jsonify({"error": str(exc)}), 400
        except Exception:
            remove_uploaded_file(opening_image_path)
            remove_uploaded_file(closing_image_path)
            raise

    @app.errorhandler(404)
    def not_found(_error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Resource not found."}), 404
        return "Page not found.", 404

    @app.errorhandler(413)
    def too_large(_error):
        return jsonify({"error": "Upload too large. Keep each image under 20MB."}), 413

    @app.errorhandler(StorageError)
    def handle_storage_error(error):
        app.logger.exception("Storage error: %s", error)
        if request.path.startswith("/api/"):
            return jsonify({"error": str(error)}), 500
        return str(error), 500

    @app.errorhandler(Exception)
    def handle_error(error):
        app.logger.exception("Unhandled error: %s", error)
        return jsonify({"error": "Something went wrong on the server."}), 500

    return app


app = create_app()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "3000"))
    app.run(host="0.0.0.0", port=port, debug=False)
