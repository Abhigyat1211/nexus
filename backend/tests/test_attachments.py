from datetime import timedelta
from io import BytesIO, StringIO
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from workspaces.services import add_member
from attachments import services, storage
from attachments.models import Attachment, State
from .test_tasks import Scenario
from .test_workspaces import client_for


class FileTests(Scenario, TestCase):
    def setUp(self):
        super().setUp()
        self.files = self.url + "attachments/"
        self.start()

    def upload(self, body=b"draft", name="draft.txt", mime="text/plain", uid=None, client=None):
        return (client or self.worker).post(self.files, {
            "file": SimpleUploadedFile(name, body, content_type=mime),
            "client_upload_id": str(uid or uuid4()),
        }, format="multipart")

    def send(self, *ids):
        return self.worker.post(self.url + "submit/", {"notes": "Review", "attachment_ids": ids}, format="json")

    @override_settings(CLAMDSCAN="clamdscan")
    def test_only_clean_scan_releases_file(self):
        from subprocess import TimeoutExpired

        with patch("attachments.storage.subprocess.run") as scan:
            for code in (1, 2):
                scan.return_value.returncode = code
                self.assertEqual(self.upload().status_code, 503)
            scan.side_effect = TimeoutExpired("clamdscan", 15)
            self.assertEqual(self.upload().status_code, 503)
            self.assertEqual(Attachment.objects.filter(status=State.FAILED).count(), 3)
            scan.side_effect = None
            scan.return_value.returncode = 0
            self.assertEqual(self.upload().status_code, 201)
            self.assertEqual(scan.call_args.kwargs["input"], b"draft")

    def test_versions_history_and_download(self):
        files = []
        for i, decision in enumerate(("reject", "approve")):
            data = f"Version {i}".encode()
            response = self.upload(data)
            self.assertEqual(response.status_code, 201, response.content)
            item = response.json()
            self.assertNotIn("storage_key", item)
            self.assertFalse(item["linked"])
            self.assertTrue(item["expires_at"])
            files.append(item["id"])
            self.assertEqual(self.worker.get(self.files).json()["results"], [item])
            attempt = self.send(item["id"])
            self.assertEqual(attempt.status_code, 201, attempt.content)
            submitted = attempt.json()["submission"]
            self.assertTrue(submitted["attachments"][0]["linked"])
            self.assertIsNone(submitted["attachments"][0]["expires_at"])
            self.assertEqual(self.upload().status_code, 409)
            self.assertEqual(self.admin.delete(self.files + item["id"] + "/").json()["code"], "attachment_referenced")
            self.assertEqual(self.admin.post(self.url + decision + "/", {
                "submission_id": submitted["id"], "feedback": "Feedback"
            }, format="json").status_code, 200)
        history = self.admin.get(self.url + "submissions/").json()["results"]
        self.assertEqual([a["attachments"][0]["id"] for a in history], files[::-1])
        self.assertEqual(self.worker.get(self.files).json()["results"], [])
        url = self.files + files[0] + "/download/"
        download = self.admin.get(url)
        self.assertIn("no-store", download["Cache-Control"])
        self.assertIn("attachment", download["Content-Disposition"])
        self.assertEqual(b"".join(download.streaming_content), b"Version 0")
        self.assertEqual(client_for(self.dan).get(url).status_code, 404)
        self.assertEqual(self.admin.delete(self.url).status_code, 204)
        self.assertEqual(self.admin.get(url).status_code, 404)
        self.assertEqual(Attachment.objects.filter(status="READY").count(), 2)

    def test_collaborator_revocation_and_snapshot(self):
        self.assertEqual(self.upload(client=self.reviewer).status_code, 403)
        people = self.url + "collaborators/"
        self.admin.put(people, {"user_ids": [self.bob.pk]}, format="json")
        uid = self.upload(client=self.reviewer).json()["id"]
        self.assertEqual(self.worker.delete(self.files + uid + "/").status_code, 403)
        self.admin.put(people, {"user_ids": []}, format="json")
        attempt = self.send(uid).json()["submission"]
        roles = {p["user"]["id"]: p["participant_type"] for p in attempt["participant_snapshot"]}
        self.assertEqual(roles[self.bob.pk], "ATTACHMENT_UPLOADER")
        self.assertEqual(self.reviewer.post(self.url + "approve/", {"submission_id": attempt["id"]},
                                            format="json").status_code, 403)

    def test_duplicate_retry_and_quota(self):
        uid = uuid4()
        first = self.upload(uid=uid).json()
        self.assertEqual(self.upload(uid=uid).json(), first)
        self.assertEqual(self.upload(b"changed", uid=uid).status_code, 409)
        self.assertEqual(Attachment.objects.count(), 1)
        with override_settings(MAX_TASK_DRAFTS=1):
            self.assertEqual(self.upload().json()["code"], "draft_limit")
        self.assertEqual(self.worker.delete(self.files + first["id"] + "/").status_code, 204)
        with override_settings(WORKSPACE_STORAGE_QUOTA=5):
            self.assertEqual(self.upload().json()["code"], "storage_quota")
        self.assertEqual(self.send(first["id"]).status_code, 409)
        self.assertEqual(self.send(str(uuid4())).status_code, 404)
        self.assertEqual(self.send(123).status_code, 400)

    def test_content_checks(self):
        self.assertEqual(self.upload(b"<html>unsafe").status_code, 400)
        self.assertEqual(self.upload(b"not an image", "x.png", "image/png").status_code, 400)
        self.assertEqual(self.upload(b"plain", "x.pdf").status_code, 415)
        self.assertEqual(self.upload(b"plain", "x.exe").status_code, 415)
        with override_settings(MAX_FILE_BYTES=4):
            self.assertEqual(self.upload().status_code, 413)
        archive = BytesIO()
        with ZipFile(archive, "w") as z:
            z.writestr("../unsafe.txt", "bad")
        self.assertEqual(self.upload(archive.getvalue(), "test.zip", "application/zip").status_code, 400)
        image = BytesIO()
        Image.new("RGB", (8, 8)).save(image, "PNG")
        self.assertEqual(self.upload(image.getvalue(), "proof.png", "image/png").status_code, 201)

    def test_interrupted_upload_and_cleanup(self):
        file = SimpleUploadedFile("draft.txt", b"draft", content_type="text/plain")
        row, _ = services.reserve(self.cara, self.ws.pk, int(self.url.split("/")[-2]), uuid4(),
                                  storage.inspect_file(file))
        storage.store(row, file)
        url = self.files + str(row.pk) + "/"
        self.assertEqual(self.worker.get(url + "download/").status_code, 409)
        self.assertEqual(self.send(str(row.pk)).status_code, 409)
        old = timezone.now() - timedelta(days=8)
        Attachment.objects.update(updated_at=old)
        call_command("reconcile_files", "--apply", stdout=StringIO())
        row.refresh_from_db()
        self.assertEqual(row.status, State.READY)
        self.assertTrue(storage.path(row).exists())
        Attachment.objects.update(created_at=old)
        call_command("reconcile_files", "--apply", stdout=StringIO())
        row.refresh_from_db()
        self.assertEqual(row.status, State.DELETED)
        Attachment.objects.update(updated_at=old)
        call_command("reconcile_files", "--apply", stdout=StringIO())
        row.refresh_from_db()
        self.assertIsNotNone(row.cleanup_at)
        self.assertFalse(storage.path(row).exists())

    def test_permission_revoked_during_io(self):
        add_member(self.alice, self.ws.pk, username="dan")
        original = storage.store

        def reassign(row, file):
            original(row, file)
            response = self.admin.patch(self.url, {"assigned_to": self.dan.pk}, format="json")
            self.assertEqual(response.status_code, 200)

        with patch("attachments.storage.store", reassign):
            self.assertEqual(self.upload().status_code, 404)
        row = Attachment.objects.get()
        self.assertEqual(row.failure_code, "permission_changed")
        self.assertEqual(client_for(self.dan).get(self.files).json()["results"], [])
        self.assertEqual(self.reviewer.get(self.files).json()["results"][0]["status"], "FAILED")
        self.assertEqual(self.worker.get(self.files).status_code, 404)

    def test_zip_policy_and_rate_limit(self):
        archive = BytesIO()
        with ZipFile(archive, "w") as z:
            z.writestr("draft.txt", "text")
        data = archive.getvalue()
        self.assertEqual(self.upload(data, "proof.zip", "application/zip").status_code, 201)
        encrypted = bytearray(data)
        encrypted[6] |= 1
        encrypted[data.index(bytes.fromhex("504b0102")) + 8] |= 1
        self.assertEqual(self.upload(bytes(encrypted), "proof.zip", "application/zip").status_code, 400)
        uid = uuid4()
        for _ in range(8):
            self.assertIn(self.upload(uid=uid).status_code, [200, 201])
        self.assertEqual(self.upload().status_code, 429)
        self.assertEqual(self.worker.get(self.files).status_code, 200)

    def test_integrity_and_attempt_limit(self):
        item = self.upload().json()
        row = Attachment.objects.get()
        storage.path(row).write_bytes(b"wrong")
        with self.assertLogs("attachments.views", level="ERROR"):
            self.assertEqual(self.worker.get(self.files + item["id"] + "/download/").status_code, 503)
        self.assertEqual(self.send(item["id"], item["id"]).status_code, 400)
        self.assertEqual(self.send(*[str(uuid4()) for _ in range(6)]).status_code, 400)

    def test_storage_failure_and_tombstone(self):
        with override_settings(PRIVATE_FILE_ROOT=None):
            self.assertEqual(self.upload().status_code, 503)
        with patch("attachments.storage.store", side_effect=OSError):
            self.assertEqual(self.upload().status_code, 503)
        with patch("attachments.storage.accept_local", side_effect=OSError):
            self.assertEqual(self.upload().status_code, 503)
        self.assertEqual(Attachment.objects.filter(status="FAILED").count(), 2)
        original = storage.store

        def cancel(row, file):
            original(row, file)
            services.remove(self.cara, self.ws.pk, row.task_id, row.pk)

        with patch("attachments.storage.store", cancel):
            self.assertEqual(self.upload().json()["status"], "DELETED")
        self.assertFalse(Attachment.objects.filter(status=State.READY).exists())
