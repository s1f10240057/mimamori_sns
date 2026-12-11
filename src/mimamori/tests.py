import json
import tempfile
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from mimamori.models import PairRelationship, Photo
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
