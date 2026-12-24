from unittest.mock import patch

from django.db import transaction
from django.test import TestCase

from activity.models import ActivityLog
from comments.models import TaskComment
from events.models import OutboxEvent
from tasks.models import Task, TaskContributor, SubmissionParticipant
from workspaces.services import add_member
from .test_tasks import Scenario
from .test_workspaces import client_for


class CollaborationTests(Scenario, TestCase):
    def setUp(self):
        super().setUp()
        self.dan_member = add_member(self.alice, self.ws.pk, username="dan")
        self.partner = client_for(self.dan)
        self.people = self.url + "collaborators/"
        self.comments = self.url + "comments/"

    def replace(self, *users):
        return self.admin.put(self.people, {"user_ids": [u.pk for u in users]}, format="json")

    def test_owner_and_collaborator_scopes(self):
        self.assertEqual(self.partner.get(self.url).status_code, 404)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.replace(self.dan).status_code, 200)
        events = OutboxEvent.objects.count()
        self.replace(self.dan)
        self.assertEqual(OutboxEvent.objects.count(), events)
        item = self.partner.get(self.url).json()
        self.assertEqual(item["participation_role"], "COLLABORATOR")
        self.assertEqual(item["allowed_actions"], ["comment"])
        self.assertNotIn("email", item["collaborators"][0])
        self.assertEqual(self.partner.post(self.url + "start/").status_code, 403)
        self.assertEqual(self.partner.put(self.people, {"user_ids": []}, format="json").status_code, 403)
        self.assertEqual(self.admin.delete(f"{self.root}members/{self.dan_member.pk}/").status_code, 409)
        for query, count in [("participation=owned", 0), ("participation=collaborating", 1),
                             ("participation=all_mine", 1), ("assigned_to_me=true", 0)]:
            self.assertEqual(self.partner.get(self.tasks + "?" + query).json()["count"], count)
        dash = self.partner.get(self.root + "dashboard/").json()
        self.assertEqual([dash[k]["total"] for k in ("assigned_to_me", "collaborating_on", "summary")], [0, 1, 1])
        self.assertTrue(self.partner.get(self.root + "activity/").json()["count"])
        self.start()
        self.assertEqual(self.partner.post(self.url + "submit/", {"notes": "x"}, format="json").status_code, 403)
        with self.captureOnCommitCallbacks(execute=True):
            self.replace()
        self.assertEqual(self.partner.get(self.root + "dashboard/").json()["summary"]["total"], 0)
        self.assertEqual(self.partner.get(self.url).status_code, 404)
        self.assertEqual(self.partner.get(self.root + "activity/").json()["count"], 0)

    def test_create_validation_and_atomic_outbox(self):
        before = OutboxEvent.objects.count()
        for ids in [[self.cara.pk], [self.dan.pk]*2, [999999999], [True], ["3"], "bad"]:
            r = self.admin.post(self.tasks, dict(self.data, collaborator_ids=ids), format="json")
            self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(OutboxEvent.objects.count(), before)
        self.assertEqual(Task.objects.count(), 1)
        self.assertEqual(self.admin.patch(self.url, {"collaborator_ids": []}, format="json").status_code, 400)
        with transaction.atomic():
            self.create(collaborator_ids=[self.dan.pk])
            self.assertTrue(OutboxEvent.objects.filter(event_type="COLLABORATOR_ADDED").exists())
            transaction.set_rollback(True)
        self.assertEqual(OutboxEvent.objects.count(), before)
        self.assertEqual(Task.objects.count(), 1)

    def test_snapshots_and_independent_review(self):
        self.replace(self.bob, self.dan)
        self.replace(self.dan)
        self.start()
        pk = self.submit()
        self.assertEqual(self.replace().status_code, 409)
        states = dict(SubmissionParticipant.objects.filter(submission_id=pk).values_list("user_id", "participant_type"))
        self.assertEqual(states, {self.cara.pk: "OWNER", self.dan.pk: "COLLABORATOR", self.bob.pk: "FORMER_CONTRIBUTOR"})
        self.assertEqual(OutboxEvent.objects.get(event_type="TASK_SUBMITTED").payload["candidate_ids"], [self.alice.pk])
        self.assertFalse(self.reviewer.get(self.url).json()["current_submission"]["reviewer_eligible"])
        self.assertEqual(self.reviewer.post(self.url + "approve/", {"submission_id": pk}, format="json").status_code, 403)
        # Even with two admins left, both would be participants.
        self.admin.patch(f"{self.root}members/{self.dan_member.pk}/", {"role": "ADMIN"}, format="json")
        alice_id = self.ws.memberships.get(user=self.alice).pk
        self.assertEqual(self.admin.delete(f"{self.root}members/{alice_id}/").status_code, 409)
        self.assertEqual(self.admin.post(self.url + "reject/", {"submission_id": pk, "feedback": "redo"},
                                         format="json").status_code, 200)
        self.replace()
        self.submit()
        history = self.admin.get(self.url + "submissions/").json()["results"]
        self.assertEqual(len(history), 2)
        self.assertNotEqual(history[0]["participant_snapshot"], history[1]["participant_snapshot"])

    def test_no_independent_reviewer_and_promotion(self):
        self.replace(self.alice, self.bob)
        self.start()
        response = self.worker.post(self.url + "submit/", {"notes": "ready"}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "no_independent_reviewer")
        r = self.admin.patch(self.url, {"assigned_to": self.bob.pk}, format="json")
        self.assertEqual([u["id"] for u in r.json()["collaborators"]], [self.alice.pk])
        self.assertEqual(TaskContributor.objects.count(), 3)

    def test_mentions_moderation_and_tombstones(self):
        def post(ids):
            return self.worker.post(self.comments, {"body": "  private draft  ", "mentioned_user_ids": ids}, format="json")
        original = Task.objects.get().updated_at
        self.assertEqual(post([self.dan.pk]).status_code, 400)
        self.assertEqual(post([self.bob.pk]*2).status_code, 400)
        self.assertEqual(self.partner.get(self.comments).status_code, 404)
        self.replace(self.dan)
        result = post([self.dan.pk])
        self.assertEqual(result.status_code, 201, result.content)
        path = self.comments + str(result.json()["id"]) + "/"
        self.assertEqual(self.admin.patch(path, {"body": "rewritten"}, format="json").status_code, 403)
        self.assertEqual(self.partner.delete(path).status_code, 403)
        for ids in [[self.dan.pk], [self.dan.pk, self.bob.pk]]:
            self.assertEqual(self.worker.patch(path, {"body": "edited", "mentioned_user_ids": ids},
                                               format="json").status_code, 200)
        self.assertEqual(OutboxEvent.objects.filter(event_type="COMMENT_MENTIONED").count(), 2)
        self.replace()
        page = self.worker.get(self.comments).json()
        self.assertEqual([u["id"] for u in page["results"][0]["mentioned_users"]], [self.bob.pk])
        self.assertEqual(self.admin.delete(path).status_code, 204)
        tombstone = self.worker.get(self.comments).json()["results"][0]
        self.assertEqual(tombstone["body"], "")
        self.assertFalse(tombstone["can_edit"])
        self.assertEqual(Task.objects.get().updated_at, original)
        self.assertNotIn("private draft", str(list(ActivityLog.objects.values_list("details"))))
        self.assertNotIn("private draft", str(list(OutboxEvent.objects.values_list("payload"))))

    def test_comment_scope_and_throttle(self):
        from time import time
        from django.core.cache import caches
        comment = self.worker.post(self.comments, {"body": "<b>plain text</b>"}, format="json").json()
        self.assertEqual(comment["body"], "<b>plain text</b>")
        other = self.create()
        path = other + "comments/" + str(comment["id"]) + "/"
        self.assertEqual(self.admin.delete(path).status_code, 404)
        self.assertEqual(self.worker.post(self.comments, {"body": "   "}, format="json").status_code, 400)
        caches["default"].set(f"throttle_comment_{self.cara.pk}", [time()] * 30, 60)
        self.assertEqual(self.worker.post(self.comments, {"body": "x"}, format="json").status_code, 429)
        self.assertEqual(self.worker.get(self.comments).status_code, 200)
        self.assertEqual(self.admin.delete(self.url).status_code, 204)
        self.assertEqual(self.admin.get(self.comments).status_code, 404)

    def test_cursor_and_event_failure(self):
        # DRF converts unexpected exceptions to a safe error after the service rolls back.
        with patch("comments.services.emit", side_effect=RuntimeError("fail")), self.assertLogs("common.errors"):
            response = self.worker.post(self.comments, {"body": "x", "mentioned_user_ids": [self.bob.pk]}, format="json")
        self.assertEqual(response.status_code, 500)
        self.assertFalse(ActivityLog.objects.filter(action="COMMENT_CREATED").exists())
        self.assertFalse(TaskComment.objects.exists())
        for msg in ["one", "two"]:
            self.worker.post(self.comments, {"body": msg}, format="json")
        page = self.worker.get(self.comments + "?page_size=1").json()
        self.assertEqual(page["results"][0]["body"], "two")
        self.assertEqual(self.worker.get(page["next"]).json()["results"][0]["body"], "one")
        self.assertEqual(self.worker.get(self.comments + "?page_size=0").status_code, 400)
