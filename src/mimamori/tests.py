import json
import tempfile
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from mimamori.models import PairRelationship, Photo, QuizAttempt
from mimamori.quiz_services import format_quiz_date_label
from notifications.models import NotificationSetting

User = get_user_model()


@override_settings(MEDIA_ROOT=tempfile.gettempdir())
class DeletePhotoTests(TestCase):
    def setUp(self):
        self.watcher = User.objects.create_user(
            email="watcher@example.com",
            account_id="watcher1",
            password="pass",
            name="見守る人",
            role="A",
        )
        self.watched = User.objects.create_user(
            email="watched@example.com",
            account_id="watched1",
            password="pass",
            name="見守られる人",
            role="B",
        )
        PairRelationship.objects.create(a_user=self.watcher, b_user=self.watched)

        self.noti = NotificationSetting.objects.create(
            created_user=self.watcher,
            receive_user=self.watched,
            task_theme="今日のお花",
            notify_at=timezone.now() - timedelta(minutes=5),
        )
        image_file = SimpleUploadedFile(
            "test.jpg", b"fake-image-content", content_type="image/jpeg"
        )
        self.photo = Photo.objects.create(
            posted_user=self.watched,
            image=image_file,
            task=self.noti,
        )
        self.noti.task_ended = self.photo
        self.noti.save(update_fields=["task_ended"])

    def test_owner_can_soft_delete_and_preserves_watcher_record(self):
        self.client.force_login(self.watched)
        url = reverse("mimamori:deletePhoto", args=[self.photo.id])
        res = self.client.post(url)

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), {"success": True})

        self.photo.refresh_from_db()
        self.assertTrue(self.photo.is_deleted)
        self.assertIsNotNone(self.photo.deleted_at)
        self.assertFalse(bool(self.photo.image))

        # お題の完了状態は保持される
        self.noti.refresh_from_db()
        self.assertEqual(self.noti.task_ended_id, self.photo.id)

        # アルバムからは非表示、ただし見守る側の「最後の投稿」には残る
        self.client.force_login(self.watcher)
        timeline_res = self.client.get(reverse("mimamori:timeline"))
        self.assertEqual(timeline_res.status_code, 200)
        self.assertNotIn(self.photo, timeline_res.context["photos"])
        last_posts = timeline_res.context["last_posts"]
        self.assertEqual(last_posts[0]["user"].id, self.watched.id)
        self.assertEqual(last_posts[0]["last"], self.photo.created_at)

        # 通知APIでも done=True を維持しつつ、削除済み写真へのリンクは返さない
        noti_res = self.client.post(
            reverse("notifications:getNotification"),
            data=json.dumps({"target": self.watched.account_id}),
            content_type="application/json",
        )
        self.assertEqual(noti_res.status_code, 200)
        item = noti_res.json()["notificationLst"][0]
        self.assertTrue(item["done"])
        self.assertTrue(item["photo_deleted"])
        self.assertIsNone(item["photo_id"])
        self.assertIsNone(item["task_ended"])

    def test_other_user_cannot_delete_photo(self):
        self.client.force_login(self.watcher)
        url = reverse("mimamori:deletePhoto", args=[self.photo.id])
        res = self.client.post(url)

        self.assertEqual(res.status_code, 404)
        self.photo.refresh_from_db()
        self.assertFalse(self.photo.is_deleted)

    def test_unauthenticated_user_redirected(self):
        url = reverse("mimamori:deletePhoto", args=[self.photo.id])
        res = self.client.post(url)
        self.assertEqual(res.status_code, 302)

    def test_get_method_not_allowed(self):
        self.client.force_login(self.watched)
        url = reverse("mimamori:deletePhoto", args=[self.photo.id])
        res = self.client.get(url)
        self.assertEqual(res.status_code, 405)

    def test_cannot_delete_already_deleted_photo(self):
        self.client.force_login(self.watched)
        url = reverse("mimamori:deletePhoto", args=[self.photo.id])
        self.assertEqual(self.client.post(url).status_code, 200)
        self.assertEqual(self.client.post(url).status_code, 404)

    def test_timeline_shows_delete_button_only_for_owner(self):
        self.client.force_login(self.watched)
        res_owner = self.client.get(reverse("mimamori:timeline"))
        self.assertContains(res_owner, f'data-photo-id="{self.photo.id}"')

        self.client.force_login(self.watcher)
        res_watcher = self.client.get(reverse("mimamori:timeline"))
        self.assertNotContains(res_watcher, f'data-photo-id="{self.photo.id}"')


@override_settings(MEDIA_ROOT=tempfile.gettempdir())
class PhotoQuizTests(TestCase):
    def _create_user(self, email, account_id, name, role):
        user = User(email=email, account_id=account_id, name=name, role=role)
        user.set_password("pass")
        user.save()
        return user

    def setUp(self):
        self.watcher = self._create_user(
            email="quiz_watcher@example.com",
            account_id="qwatcher1",
            name="見守る人",
            role="A",
        )
        self.watched = self._create_user(
            email="quiz_watched@example.com",
            account_id="qwatched1",
            name="見守られる人",
            role="B",
        )
        self.other_watched = self._create_user(
            email="quiz_other@example.com",
            account_id="qother1",
            name="別の高齢者",
            role="B",
        )

    def _create_photo(self, user, days_ago, is_deleted=False):
        image_file = SimpleUploadedFile(
            f"photo_{days_ago}.jpg", b"fake-image", content_type="image/jpeg"
        )
        return Photo.objects.create(
            posted_user=user,
            image=None if is_deleted else image_file,
            created_at=timezone.now() - timedelta(days=days_ago),
            is_deleted=is_deleted,
        )

    def test_format_quiz_date_label(self):
        today = timezone.localdate()
        self.assertEqual(format_quiz_date_label(today, today), "今日")
        self.assertEqual(format_quiz_date_label(today - timedelta(days=1), today), "昨日")
        self.assertEqual(format_quiz_date_label(today - timedelta(days=2), today), "一昨日")
        self.assertEqual(format_quiz_date_label(today - timedelta(days=4), today), "4日前")

    def test_not_enough_distinct_days_returns_unavailable(self):
        # 同じ日に3枚投稿しても異なる日数が1日なので出題不可
        for _ in range(3):
            self._create_photo(self.watched, days_ago=1)

        self.client.force_login(self.watched)
        res = self.client.get(reverse("mimamori:quizQuestionAPI"))
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertFalse(data["available"])
        self.assertEqual(data["reason"], "not_enough_photos")
        self.assertEqual(data["remaining_days"], 2)

    def test_deleted_photos_are_excluded(self):
        self._create_photo(self.watched, days_ago=1)
        self._create_photo(self.watched, days_ago=2)
        self._create_photo(self.watched, days_ago=3, is_deleted=True)

        self.client.force_login(self.watched)
        res = self.client.get(reverse("mimamori:quizQuestionAPI"))
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.json()["available"])

    def test_creates_quiz_with_distinct_dates_and_answer_flow(self):
        self._create_photo(self.watched, days_ago=0)
        self._create_photo(self.watched, days_ago=1)
        self._create_photo(self.watched, days_ago=2)
        self._create_photo(self.watched, days_ago=2)

        self.client.force_login(self.watched)
        res = self.client.get(reverse("mimamori:quizQuestionAPI"))
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["available"])
        self.assertEqual(len(data["choices"]), 3)

        choice_ids = [c["id"] for c in data["choices"]]
        choice_dates = {
            timezone.localtime(p.created_at).date()
            for p in Photo.objects.filter(id__in=choice_ids)
        }
        self.assertEqual(len(choice_dates), 3)

        attempt = QuizAttempt.objects.get(id=data["quiz_id"])
        answer_url = reverse("mimamori:quizAnswerAPI")

        # 正解を送信
        ans_res = self.client.post(
            answer_url,
            data=json.dumps({"quiz_id": attempt.id, "photo_id": attempt.target_photo_id}),
            content_type="application/json",
        )
        self.assertEqual(ans_res.status_code, 200)
        ans_data = ans_res.json()
        self.assertTrue(ans_data["is_correct"])
        self.assertEqual(ans_data["correct_photo_id"], attempt.target_photo_id)

        attempt.refresh_from_db()
        self.assertTrue(attempt.is_correct)
        self.assertIsNotNone(attempt.answered_at)

        # 二重回答は 404
        dup_res = self.client.post(
            answer_url,
            data=json.dumps({"quiz_id": attempt.id, "photo_id": attempt.target_photo_id}),
            content_type="application/json",
        )
        self.assertEqual(dup_res.status_code, 404)

    def test_wrong_answer_and_invalid_choice_and_other_user(self):
        self._create_photo(self.watched, days_ago=1)
        self._create_photo(self.watched, days_ago=2)
        self._create_photo(self.watched, days_ago=3)
        unrelated_photo = self._create_photo(self.other_watched, days_ago=1)

        self.client.force_login(self.watched)
        q_data = self.client.get(reverse("mimamori:quizQuestionAPI")).json()
        attempt = QuizAttempt.objects.get(id=q_data["quiz_id"])
        wrong_choice_id = next(
            c["id"] for c in q_data["choices"] if c["id"] != attempt.target_photo_id
        )

        # 選択肢に含まれない写真IDは 400
        bad_res = self.client.post(
            reverse("mimamori:quizAnswerAPI"),
            data=json.dumps({"quiz_id": attempt.id, "photo_id": unrelated_photo.id}),
            content_type="application/json",
        )
        self.assertEqual(bad_res.status_code, 400)

        # 他人のユーザーからは回答できない (404)
        self.client.force_login(self.other_watched)
        other_res = self.client.post(
            reverse("mimamori:quizAnswerAPI"),
            data=json.dumps({"quiz_id": attempt.id, "photo_id": attempt.target_photo_id}),
            content_type="application/json",
        )
        self.assertEqual(other_res.status_code, 404)

        # 不正解の選択肢を送信
        self.client.force_login(self.watched)
        wrong_res = self.client.post(
            reverse("mimamori:quizAnswerAPI"),
            data=json.dumps({"quiz_id": attempt.id, "photo_id": wrong_choice_id}),
            content_type="application/json",
        )
        self.assertEqual(wrong_res.status_code, 200)
        self.assertFalse(wrong_res.json()["is_correct"])
        self.assertEqual(wrong_res.json()["correct_photo_id"], attempt.target_photo_id)

    def test_watcher_role_restricted(self):
        self.client.force_login(self.watcher)
        page_res = self.client.get(reverse("mimamori:quiz"))
        self.assertEqual(page_res.status_code, 302)

        q_res = self.client.get(reverse("mimamori:quizQuestionAPI"))
        self.assertEqual(q_res.status_code, 403)

        a_res = self.client.post(
            reverse("mimamori:quizAnswerAPI"),
            data=json.dumps({"quiz_id": 1, "photo_id": 1}),
            content_type="application/json",
        )
        self.assertEqual(a_res.status_code, 403)

