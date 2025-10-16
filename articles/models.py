from django.db import models

class Article(models.Model):
    title = models.CharField(max_length=500)
    content_html = models.TextField()
    content_text = models.TextField()
    source_url = models.URLField(unique=True, db_index=True)
    source_domain = models.CharField(max_length=255, db_index=True)
    published_at = models.DateTimeField(null=True, blank=True)  # TZ-aware (USE_TZ=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-published_at", "-created_at"]

    def __str__(self):
        return self.title or self.source_url