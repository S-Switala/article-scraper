from django.core.management.base import BaseCommand
from django.db import IntegrityError
from django.conf import settings
import logging

from articles.models import Article
from articles.scraper import fetch_article

log = logging.getLogger(__name__)

DEFAULT_URLS = [
    "https://galicjaexpress.pl/ford-c-max-jaki-silnik-benzynowy-wybrac-aby-zaoszczedzic-na-paliwie",
    "https://galicjaexpress.pl/bmw-e9-30-cs-szczegolowe-informacje-o-osiagach-i-historii-modelu",
    "https://take-group.github.io/example-blog-without-ssr/jak-kroic-piers-z-kurczaka-aby-uniknac-suchych-kawalkow-miesa",
    "https://take-group.github.io/example-blog-without-ssr/co-mozna-zrobic-ze-schabu-oprocz-kotletow-5-zaskakujacych-przepisow",
]

class Command(BaseCommand):
    help = "Scrape predefined list of articles and save to DB (deduplicated by source_url)."

    def add_arguments(self, parser):
        parser.add_argument("--urls", nargs="*", help="Optional explicit list of URLs to scrape")

    def handle(self, *args, **options):
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
        urls = options.get("urls") or getattr(settings, "SCRAPE_URLS", None) or DEFAULT_URLS
        total = len(urls)
        self.stdout.write(self.style.NOTICE(f"Starting scraping of {total} article(s)..."))

        for i, url in enumerate(urls, start=1):
            self.stdout.write(f"[{i}/{total}] Processing: {url}")
            if Article.objects.filter(source_url=url).exists():
                self.stdout.write(self.style.WARNING("  - Skipping (already in DB)"))
                continue
            try:
                data = fetch_article(url)
                article = Article.objects.create(
                    title=data.title,
                    content_html=data.content_html,
                    content_text=data.content_text,
                    source_url=data.source_url,
                    source_domain=data.source_domain,
                    published_at=data.published_at,
                )
                self.stdout.write(self.style.SUCCESS(f"  - Saved: id={article.id}, domain={article.source_domain}"))
            except IntegrityError:
                self.stdout.write(self.style.WARNING("  - Duplicate detected (unique URL), skipped"))
            except Exception as e:
                log.exception("Error scraping %s", url)
                self.stderr.write(self.style.ERROR(f"  - ERROR: {e}"))
        self.stdout.write(self.style.SUCCESS("Done."))
