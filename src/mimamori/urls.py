from django.contrib import admin
from django.urls import path, include
from . import views



app_name = "mimamori"

urlpatterns = [
    # path('admin/', admin.site.urls),
    # path('top', mimamori.views.root),
    # path('mimamori/', include('mimamori.urls')),
    path('index/', views.index, name = "index"),
    path('timeline/', views.timeline, name = "timeline"),
    path('postAPI/', views.postPhotoAPI, name = "photo"),
    path('photos/<int:photo_id>/comments/', views.addCommentAPI, name="addComment"),
    path('deletePhotoAPI/<int:photo_id>/', views.deletePhotoAPI, name="deletePhoto"),
    path('getPairTokenAPI/', views.getPairTokenAPI, name = "getPairToken"),
    path('makePairAPI/', views.makePairAPI, name = "makePair"),
    path('invite/<str:token>', views.invite, name = "invite"),
    path('doTask/<int:taskId>', views.doTask, name = "doTask"),
    path('pairLst', views.pair, name="pair"),
    path("recentAPI/", views.recent_tasks, name="recentAPI"),
    path("quiz/", views.quiz, name="quiz"),
    path("quiz/questionAPI/", views.quiz_question_api, name="quizQuestionAPI"),
    path("quiz/answerAPI/", views.quiz_answer_api, name="quizAnswerAPI"),
]
