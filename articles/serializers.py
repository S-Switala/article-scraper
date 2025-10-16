import zoneinfo
from datetime import timezone as dt_timezone
from rest_framework import serializers
from .models import Article

WARSZAWA = zoneinfo.ZoneInfo("Europe/Warsaw")

class ArticleSerializer(serializers.ModelSerializer):
    published_at = serializers.SerializerMethodField()

    class Meta:
        model = Article
        fields = [
            "id","title","content_html","content_text",
            "source_url","source_domain","published_at",
        ]

    def get_published_at(self, obj):
        dt = obj.published_at
        if dt is None:
            return None
        # jeśli ktoś kiedyś zapisał naive – potraktuj jako UTC
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=dt_timezone.utc)
        return dt.astimezone(WARSZAWA).strftime("%d.%m.%Y %H:%M:%S")