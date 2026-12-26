from django.db import transaction
from django.db.models import Max, Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.http import HttpResponse, JsonResponse
import json
from accounts.models import User
from mimamori.models import Photo, PhotoComment, Invitation, PairRelationship
from mimamori.quiz_services import create_photo_quiz, submit_quiz_answer
from datetime import timedelta
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from django.contrib.auth.decorators import login_required
from django.db.models import Max

from notifications.models import NotificationSetting

DEFAULT_WINDOW_MINUTES = 3
MAX_WINDOW_MINUTES = 60

def _open_task_qs(user):
    """自分宛てで、未提出・未スキップ・有効なタスク"""
    return NotificationSetting.objects.filter(
        receive_user=user,
        task_ended__isnull=True,
        skipped_at__isnull=True,
    )

def root(request):
    return HttpResponse("Hello Django and Docker")

def index(request):
    if request.user.is_authenticated and request.user.role == "A":
        return redirect("mimamori:timeline")
    return render(request, "mimamori/index.html", {})

def get_pairs(user):
    relations = (
        PairRelationship.objects
        .filter(Q(a_user=user) | Q(b_user=user))
        .select_related("a_user", "b_user")
    )
    return [
        r.b_user if r.a_user_id == user.id else r.a_user
        for r in relations
    ]



@login_required
def timeline(request):
    pairs = get_pairs(request.user)
    pair_ids = [u.id for u in pairs]

    base_photos = (
        Photo.objects
        .filter(is_deleted=False)
        .select_related("posted_user", "task")
        .prefetch_related(
            Prefetch(
                "comments",
                queryset=PhotoComment.objects.select_related("author").order_by("created_at"),
            )
        )
        .order_by("-created_at")
    )
    if request.user.role == "A":
        photos = base_photos.filter(posted_user_id__in=pair_ids)
    else:
        photos = base_photos

    last_map = dict(
        Photo.objects
        .filter(posted_user_id__in=pair_ids)
        .values("posted_user_id")
        .annotate(last=Max("created_at"))
        .values_list("posted_user_id", "last")
    )
    last_posts = sorted(
        [{"user": u, "last": last_map.get(u.id)} for u in pairs],
        key=lambda x: (x["last"] is None, -(x["last"].timestamp() if x["last"] else 0)),
    )

    return render(request, "mimamori/timeline.html", {
        "photos": photos,
        "last_posts": last_posts,
        "is_watcher": request.user.role == "A",
    })

@require_POST
def getPairTokenAPI(request):
    try:
        invitation = Invitation.objects.create(
        inviter=request.user,
        expires_at=timezone.now() + timedelta(days=1),
        )
        link = request.build_absolute_uri(f"/mimamori/invite/{invitation.token}")
        response_data = {
            "success" : True,
            "link" : link
        }
    except:
        response_data = {"success" : False, "link": None}
    return JsonResponse(response_data)

@login_required
@require_POST
def makePairAPI(request):
    try:
        data = json.loads(request.body.decode('utf-8'))
        inv = Invitation.objects.get(token = data.get('token'))
        PairRelationship.objects.get_or_create(
            a_user=inv.inviter,
            b_user=request.user,
        )
        response_data = {
            "success" : True
        }
    except Exception as e:
        print(e)
        response_data = {"success" : False}
    return JsonResponse(response_data)

@login_required
def invite(request, token):
    context = {}
    invitation = Invitation.objects.get(token = token)
    context["inviter"] = invitation.inviter
    context["token"] = token
    return render(request, "mimamori/invite.html", context)

@login_required
def pair(request):
    relations = (
        PairRelationship.objects
        .filter(Q(a_user=request.user) | Q(b_user=request.user))
        .select_related("a_user", "b_user")
        .order_by("-created_at")
    )
    pairs = [
        {
            "user": r.b_user if r.a_user_id == request.user.id else r.a_user,
            "created_at": r.created_at,
        }
        for r in relations
    ]
    return render(request, "mimamori/pair.html", {
        "pairs": pairs,
        "is_watcher": request.user.role == "A",
    })


def _get_my_open_task(user, task_id):
    return NotificationSetting.objects.filter(
        id=task_id,
        receive_user=user,
        task_ended__isnull=True,
    ).first()


@require_GET
def recent_tasks(request):
    if not request.user.is_authenticated:
        return JsonResponse({"detail": "ログインが必要です"}, status=401)

    try:
        minutes = int(request.GET.get("minutes", DEFAULT_WINDOW_MINUTES))
    except ValueError:
        return JsonResponse({"detail": "minutes は整数で指定してください"}, status=400)
    minutes = max(1, min(minutes, MAX_WINDOW_MINUTES))

    since = timezone.now() - timedelta(minutes=minutes)
    tasks = list(
        NotificationSetting.objects.filter(
            receive_user=request.user,
            task_ended__isnull=True,
            notify_at__gte=since,
        ).order_by("notify_at")[:50]
    )

    return JsonResponse({
        "has_new": bool(tasks),
        "tasks": [{"id": t.id, "notify_at": t.notify_at.isoformat()} for t in tasks],
    })

@login_required
def doTask(request, taskId):
    task = _get_my_open_task(request.user, taskId)
    if task is None:
        n = NotificationSetting.objects.filter(id=taskId).first()
        print("DEBUG doTask:", {
            "login_user": request.user.id,
            "exists": n is not None,
            "receive_user": n.receive_user_id if n else None,
            "enabled": n.enabled if n else None,
            "task_ended": n.task_ended_id if n else None,
            "skipped_at": n.skipped_at if n else None,
        })
    return render(request, "mimamori/task.html", {
        "task_id": task.id if task else "",
        "task_available": task is not None,
        "task_theme": task.task_theme if task else "",
    })

@login_required
@require_POST
def postPhotoAPI(request):
    photo_data = request.FILES.get('photo')
    task_id = request.POST.get('task_id')
    skip = request.POST.get('skip') == "true"
    caption = request.POST.get('caption', '').strip()

    if len(caption) > 500:
        return JsonResponse({"success": False, "error": "caption_too_long"}, status=400)

    if photo_data is None and not skip:
        return JsonResponse({"success": False, "error": "no_photo"}, status=400)

    if not task_id:
        if skip:
            return JsonResponse({"success": False, "error": "bad_task"}, status=400)
        Photo.objects.create(image=photo_data, caption=caption, posted_user=request.user)
        return JsonResponse({"success": True})

    try:
        task_id = int(task_id)
    except ValueError:
        return JsonResponse({"success": False, "error": "bad_task"}, status=400)


    with transaction.atomic():
        noti = (
            _open_task_qs(request.user)
            .select_for_update()
            .filter(id=task_id)
            .first()
        )
        if noti is None:
            return JsonResponse({"success": False, "error": "unavailable"}, status=404)

        if skip:
            noti.skipped_at = timezone.now()
            noti.save(update_fields=["skipped_at"])
        else:
            photo = Photo.objects.create(
                image=photo_data,
                caption=caption,
                posted_user=request.user,
                task=NotificationSetting.objects.get(id=task_id),
            )
            noti.task_ended = photo
            noti.save(update_fields=["task_ended"])

    return JsonResponse({"success": True})


@login_required
@require_POST
def addCommentAPI(request, photo_id):
    photo = get_object_or_404(Photo, id=photo_id, is_deleted=False)
    is_owner = photo.posted_user_id == request.user.id
    is_pair = PairRelationship.objects.filter(
        Q(a_user=request.user, b_user=photo.posted_user)
        | Q(a_user=photo.posted_user, b_user=request.user)
    ).exists()
    if not (is_owner or is_pair):
        return JsonResponse({"success": False, "error": "forbidden"}, status=403)

    body = ""
    if request.content_type and "application/json" in request.content_type:
        try:
            data = json.loads(request.body.decode("utf-8"))
            body = str(data.get("body", "")).strip()
        except (TypeError, ValueError, json.JSONDecodeError):
            return JsonResponse({"success": False, "error": "invalid_payload"}, status=400)
    else:
        body = request.POST.get("body", "").strip()

    if not body:
        return JsonResponse({"success": False, "error": "empty_body"}, status=400)
    if len(body) > 500:
        return JsonResponse({"success": False, "error": "body_too_long"}, status=400)

    comment = PhotoComment.objects.create(
        photo=photo,
        author=request.user,
        body=body,
    )
    author_name = getattr(request.user, "name", "") or getattr(request.user, "account_id", "") or str(request.user)
    return JsonResponse({
        "success": True,
        "comment": {
            "id": comment.id,
            "author_name": author_name,
            "body": comment.body,
            "created_at": timezone.localtime(comment.created_at).strftime("%Y/%m/%d %H:%M"),
        },
    })


@login_required
@require_POST
def deletePhotoAPI(request, photo_id):
    with transaction.atomic():
        photo = get_object_or_404(
            Photo.objects.select_for_update(),
            id=photo_id,
            posted_user=request.user,
            is_deleted=False,
        )
        if photo.image:
            photo.image.delete(save=False)
            photo.image = None
        photo.is_deleted = True
        photo.deleted_at = timezone.now()
        photo.save(update_fields=["image", "is_deleted", "deleted_at"])

    return JsonResponse({"success": True})


@login_required
def quiz(request):
    if request.user.role == "A":
        return redirect("mimamori:timeline")
    return render(request, "mimamori/quiz.html", {
        "is_watcher": False,
    })


@login_required
@require_GET
def quiz_question_api(request):
    if request.user.role == "A":
        return JsonResponse({"detail": "高齢者側専用の機能です"}, status=403)

    attempt, choices, remaining_days = create_photo_quiz(request.user)
    if attempt is None:
        return JsonResponse({
            "available": False,
            "reason": "not_enough_photos",
            "remaining_days": remaining_days,
        })

    return JsonResponse({
        "available": True,
        "quiz_id": attempt.id,
        "question": attempt.question_text,
        "choices": [
            {"id": photo.id, "url": photo.image.url}
            for photo in choices
        ],
    })


@login_required
@require_POST
def quiz_answer_api(request):
    if request.user.role == "A":
        return JsonResponse({"detail": "高齢者側専用の機能です"}, status=403)

    try:
        data = json.loads(request.body.decode("utf-8"))
        quiz_id = int(data.get("quiz_id"))
        photo_id = int(data.get("photo_id"))
    except (TypeError, ValueError, json.JSONDecodeError):
        return JsonResponse({"error": "invalid_payload"}, status=400)

    result, error = submit_quiz_answer(request.user, quiz_id, photo_id)
    if error == "unavailable":
        return JsonResponse({"error": error}, status=404)
    if error == "invalid_choice":
        return JsonResponse({"error": error}, status=400)

    return JsonResponse(result)
