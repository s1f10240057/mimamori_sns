from collections import defaultdict
from datetime import date
import random

from django.db import transaction
from django.utils import timezone

from mimamori.models import Photo, QuizAttempt


MIN_QUIZ_DAYS = 3


def format_quiz_date_label(target_date: date, today: date) -> str:
    """クイズ設問用の相対日付ラベルを返す。"""
    diff = (today - target_date).days
    if diff == 0:
        return "今日"
    if diff == 1:
        return "昨日"
    if diff == 2:
        return "一昨日"
    if 3 <= diff <= 6:
        return f"{diff}日前"
    if target_date.year != today.year:
        return f"{target_date.year}年{target_date.month}月{target_date.day}日"
    return f"{target_date.month}月{target_date.day}日"


def _valid_photos_by_date(user):
    photos = (
        Photo.objects.filter(posted_user=user, is_deleted=False)
        .exclude(image="")
        .exclude(image__isnull=True)
        .select_related("task")
    )
    by_date = defaultdict(list)
    for photo in photos:
        local_date = timezone.localtime(photo.created_at).date()
        by_date[local_date].append(photo)
    return by_date


def create_photo_quiz(user):
    """異なる撮影日の写真を3枚選出して QuizAttempt を生成する。"""
    by_date = _valid_photos_by_date(user)
    distinct_days = len(by_date)
    if distinct_days < MIN_QUIZ_DAYS:
        return None, [], MIN_QUIZ_DAYS - distinct_days

    selected_dates = random.sample(list(by_date.keys()), MIN_QUIZ_DAYS)
    picked_photos = [random.choice(by_date[d]) for d in selected_dates]

    today = timezone.localdate()
    non_today_photos = [
        p for p in picked_photos
        if timezone.localtime(p.created_at).date() != today
    ]
    target = random.choice(non_today_photos or picked_photos)

    target_date = timezone.localtime(target.created_at).date()
    date_label = format_quiz_date_label(target_date, today)
    question_text = f"{date_label}撮影した写真は次のうちどれでしょう？"

    random.shuffle(picked_photos)
    attempt = QuizAttempt.objects.create(
        user=user,
        target_photo=target,
        question_text=question_text,
    )
    attempt.choices.set(picked_photos)
    return attempt, picked_photos, 0


def build_quiz_explanation(target_photo: Photo) -> str:
    """回答後に表示する撮影日・お題の振り返りメッセージを返す。"""
    today = timezone.localdate()
    target_date = timezone.localtime(target_photo.created_at).date()
    date_label = format_quiz_date_label(target_date, today)
    base = f"この写真は {date_label}（{target_date.month}月{target_date.day}日）に撮影した写真です。"
    if target_photo.task and target_photo.task.task_theme:
        base += f"（お題: {target_photo.task.task_theme}）"
    return base


def submit_quiz_answer(user, quiz_id: int, photo_id: int):
    """回答を検証・保存し、結果辞書を返す。"""
    with transaction.atomic():
        attempt = (
            QuizAttempt.objects.select_for_update()
            .filter(id=quiz_id, user=user, answered_at__isnull=True)
            .first()
        )
        if attempt is None:
            return None, "unavailable"

        selected_photo = attempt.choices.filter(id=photo_id, is_deleted=False).first()
        if selected_photo is None:
            return None, "invalid_choice"

        is_correct = attempt.target_photo_id == selected_photo.id
        attempt.selected_photo = selected_photo
        attempt.is_correct = is_correct
        attempt.answered_at = timezone.now()
        attempt.save(update_fields=["selected_photo", "is_correct", "answered_at"])

    return {
        "is_correct": is_correct,
        "correct_photo_id": attempt.target_photo_id,
        "explanation": build_quiz_explanation(attempt.target_photo),
    }, None
