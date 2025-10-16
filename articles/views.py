from rest_framework import mixins, viewsets
from rest_framework.response import Response
from rest_framework.request import Request
from .models import Article
from .serializers import ArticleSerializer

class ArticleViewSet(mixins.ListModelMixin,
                     mixins.RetrieveModelMixin,
                     viewsets.GenericViewSet):
    serializer_class = ArticleSerializer
    queryset = Article.objects.all()

    def get_queryset(self):
        qs = super().get_queryset()
        source = self.request.query_params.get("source")
        if source:
            qs = qs.filter(source_domain__iexact=source)
        return qs.order_by("-published_at", "-created_at")
