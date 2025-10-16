from django.contrib import admin
from django.http import JsonResponse
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from articles.views import ArticleViewSet

def alive(_):
    return JsonResponse({"status": "ok"})

router = DefaultRouter()
router.register("articles", ArticleViewSet, basename="articles")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("alive/", alive),
    path("", include(router.urls)),
]
