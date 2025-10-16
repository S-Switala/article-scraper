# articles/tests.py
from datetime import datetime, timezone as dt_timezone
import zoneinfo

from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from rest_framework import status

from articles.utils import parse_any_date, pl_text_date_to_datetime, WARSZAWA
from articles.models import Article
from articles.serializers import ArticleSerializer

from unittest.mock import patch
from django.core.management import call_command
from datetime import datetime, timezone as dt_timezone
from articles.models import Article
from articles.scraper import ArticleData


# ---------- PARSING ----------
class TestDateParsing(SimpleTestCase):
    def test_iso_zulu(self):
        dt = parse_any_date("2025-10-16T13:38:55Z", page_tz="Europe/Warsaw")
        self.assertIsNotNone(dt)
        # UTC
        self.assertEqual(str(dt.tzinfo), "UTC")
        self.assertEqual((dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second),
                         (2025, 10, 16, 13, 38, 55))

    def test_numeric_dmy(self):
        dt = parse_any_date("31.03.2025", page_tz="Europe/Warsaw")
        self.assertEqual((dt.year, dt.month, dt.day), (2025, 3, 31))
        self.assertEqual((dt.hour, dt.minute, dt.second), (0, 0, 0))
        self.assertIn("Europe/Warsaw", getattr(dt.tzinfo, "key", str(dt.tzinfo)))

    def test_polish_textual(self):
        dt = pl_text_date_to_datetime("12 października 2025", zoneinfo.ZoneInfo("Europe/Warsaw"))
        self.assertIsNotNone(dt)
        self.assertEqual((dt.year, dt.month, dt.day), (2025, 10, 12))
        self.assertEqual((dt.hour, dt.minute, dt.second), (0, 0, 0))

    def test_english_textual(self):
        dt = parse_any_date("October 14, 2024", page_tz="Europe/Warsaw")
        self.assertEqual((dt.year, dt.month, dt.day), (2024, 10, 14))
        self.assertEqual((dt.hour, dt.minute, dt.second), (0, 0, 0))

    def test_relative_hours_keep_clock(self):
        # Nie testujemy dokładnej godziny (zależna od "teraz"),
        # ale sprawdzamy, że NIE jest zerowana do północy.
        before = parse_any_date("3 hours ago", page_tz="Europe/Warsaw")
        self.assertIsNotNone(before)
        self.assertNotEqual((before.hour, before.minute, before.second), (0, 0, 0))

    def test_relative_days_zero_clock(self):
        dt = parse_any_date("yesterday", page_tz="Europe/Warsaw")
        self.assertIsNotNone(dt)
        self.assertEqual((dt.hour, dt.minute, dt.second), (0, 0, 0))


# ---------- SERIALIZER ----------
class TestSerializerFormat(TestCase):
    def test_published_at_is_dd_mm_yyyy_hh_mm_ss_warsaw(self):
        a = Article.objects.create(
            title="T",
            content_html="<p>x</p>",
            content_text="x",
            source_url="https://example.com/a",
            source_domain="example.com",
            # zapis w DB w UTC
            published_at=datetime(2025, 10, 16, 13, 38, 55, tzinfo=dt_timezone.utc),
        )
        data = ArticleSerializer(a).data
        # Warszawa (CEST) = UTC+2 w październiku
        self.assertEqual(data["published_at"], "16.10.2025 15:38:55")
        # created_at/updated_at NIE są eksponowane
        self.assertNotIn("created_at", data)
        self.assertNotIn("updated_at", data)


# ---------- API ----------
class TestAPIEndpoints(TestCase):
    def setUp(self):
        Article.objects.create(
            title="A1",
            content_html="<p>h1</p>",
            content_text="one",
            source_url="https://d1/a1",
            source_domain="d1",
            published_at=datetime(2025, 3, 31, 0, 0, 0, tzinfo=dt_timezone.utc),
        )
        Article.objects.create(
            title="A2",
            content_html="<p>h2</p>",
            content_text="two",
            source_url="https://d2/a2",
            source_domain="d2",
            published_at=datetime(2024, 10, 14, 0, 0, 0, tzinfo=dt_timezone.utc),
        )

    def test_list_articles(self):
        resp = self.client.get("/articles/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(resp.json()), 2)

    def test_retrieve_article(self):
        a = Article.objects.first()
        resp = self.client.get(f"/articles/{a.pk}/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.json()["id"], a.pk)

    def test_filter_by_source_domain(self):
        resp = self.client.get("/articles/", {"source": "d2"})
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        items = resp.json()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["source_domain"], "d2")


# ---------- MANAGEMENT COMMAND ----------
from unittest.mock import patch
from articles.scraper import ArticleData

URLS = [
    "https://example.com/1",
    "https://example.com/2",
]

class TestScrapeArticlesCommand(TestCase):
    def test_command_creates_articles_and_skips_duplicates(self):
        from articles.management.commands import scrape_articles as cmd

        def _fake_fetch(url):
            return ArticleData(
                title=f"Title for {url}",
                content_html="<p>content</p>",
                content_text="content",
                source_url=url,
                source_domain="example.com",
                published_at=datetime(2025, 10, 16, 13, 0, 0, tzinfo=dt_timezone.utc),
            )

        with patch.object(cmd, "fetch_article", side_effect=_fake_fetch):
            self.assertEqual(Article.objects.count(), 0)

            # 1. pierwsze uruchomienie – coś musi powstać
            call_command("scrape_articles", verbosity=0)
            first_count = Article.objects.count()
            self.assertGreater(first_count, 0)

            # 2. drugie uruchomienie – liczba rekordów nie rośnie (walidacja po URL)
            call_command("scrape_articles", verbosity=0)
            self.assertEqual(Article.objects.count(), first_count)