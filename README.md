# Article Scraper (Django + DRF)

Prosty system do scrapowania artykułów i udostępniania ich przez REST API.  
Obsługuje fallback dla stron bez SSR (render przez Playwright).

---

## Spis treści
- [Funkcje](#funkcje)
- [Wymagania](#wymagania)
- [Instalacja](#instalacja)
- [Konfiguracja bazy danych](#konfiguracja-bazy-danych)
- [Migracje i uruchomienie](#migracje-i-uruchomienie)
- [Scraping](#scraping)
- [REST API](#rest-api)
- [Testy](#testy)
- [Reset danych (dev)](#reset-danych-dev)
- [Założenia i ograniczenia](#założenia-i-ograniczenia)
- [Stack](#stack)
- [Licencja](#licencja)

---

## Funkcje

- **Scraping wskazanych artykułów** (z fallbackiem dla stron bez SSR):
  - https://galicjaexpress.pl/ford-c-max-jaki-silnik-benzynowy-wybrac-aby-zaoszczedzic-na-paliwie  
  - https://galicjaexpress.pl/bmw-e9-30-cs-szczegolowe-informacje-o-osiagach-i-historii-modelu  
  - https://take-group.github.io/example-blog-without-ssr/jak-kroic-piers-z-kurczaka-aby-uniknac-suchych-kawalkow-miesa  
  - https://take-group.github.io/example-blog-without-ssr/co-mozna-zrobic-ze-schabu-oprocz-kotletow-5-zaskakujacych-przepisow

- **Zbierane dane per artykuł:**
  - `title` — tytuł
  - `content_html` — oryginalna treść HTML
  - `content_text` — treść w plain text (bez tagów, znormalizowany whitespace)
  - `source_url`, `source_domain`
  - `published_at` — data publikacji sformatowana **dd.mm.yyyy HH:mm:ss** (na wyjściu API zawsze strefa **Europe/Warsaw**; w DB UTC)

- **Uniwersalny parser dat** (priorytet: ISO z offsetem):
  - ISO z offsetem: `2025-10-16T13:38:55Z`, `+02:00`
  - Numeryczne: `2024-10-14`, `31.03.2025`
  - Słowne PL/EN: `12 października 2025`, `October 14, 2024`
  - Relative: `yesterday`, `2 days ago`, `3 hours ago` (dla h/m/s zachowujemy wyliczony czas)  
  - Jeśli strona **nie podaje godziny** → ustawiane `00:00:00`

- **Walidacja URL i duplikaty**
  - Walidacja i pomijanie duplikatów po `source_url`
  - Dodatkowy `UniqueConstraint` na `source_url` (w migracjach)

- **Management Command:**  
  `python manage.py scrape_articles`

- **REST API (DRF):**
  - lista, szczegół
  - filtr po domenie (`?source=domain.com`)

- **Testy**: parser dat, serializer (formatowanie `published_at`), endpointy API, komenda management

---

## Wymagania

- **Python** 3.11+ (działa też na 3.10/3.12)  
- **PostgreSQL** 14+  
- **(Opcjonalnie)** Playwright do renderu stron JS (np. GitHub Pages bez SSR)

---

## Instalacja

```bash
python -m venv .venv
# Windows PowerShell:
. .venv\Scripts\Activate.ps1
# (CMD):
.venv\Scripts\activate

pip install -r requirements.txt
```

**Opcjonalnie (render JS przez Playwright):**
```bash
python -m playwright install chromium
```

---

## Konfiguracja bazy danych

Skonfiguruj połączenie PostgreSQL w `settings.py` lub przez zmienne środowiskowe.

**PowerShell (Windows):**
```powershell
$env:DB_NAME = "articles"
$env:DB_USER = "articles"
$env:DB_PASSWORD = "articles"
$env:DB_HOST = "localhost"
$env:DB_PORT = "5432"
```

> W modelu jest walidacja duplikatów po `source_url`. Zalecany dodatkowo `UniqueConstraint` na `source_url` (uwzględniony w migracjach).

---

## Migracje i uruchomienie

```bash
python manage.py migrate
python manage.py runserver
```

Aplikacja API będzie dostępna pod:  
**http://127.0.0.1:8000/**

---

## Scraping

Uruchom scraper dla wbudowanej listy URL-i:

```bash
python manage.py scrape_articles
```

W logach zobaczysz postęp w formacie:  
`[i/N] Processing ...`, `Saved` / `Skipping`.

**Jak działa scraper:**
- pobiera HTML przez **httpx** (timeout/retry),
- wyciąga treść **readability-lxml**; jeśli uboga → render przez **Playwright** i próba ponowna **lub** wybór największego sensownego kontenera z DOM,
- wykrywa datę z **JSON-LD/meta/<time>/tekstu** (PL/EN/numeryczne/relative), honoruje offsety,
- brak godziny → `00:00:00`,
- zapisuje datę w **UTC (TZ-aware)** w DB; w API formatuje do **Europe/Warsaw**.

---

## REST API

### Endpointy
- `GET /articles/` — lista artykułów
- `GET /articles/{id}/` — szczegóły artykułu
- `GET /articles/?source=domain.com` — filtr po `source_domain`

### Przykłady
```bash
curl http://127.0.0.1:8000/articles/
curl "http://127.0.0.1:8000/articles/?source=galicjaexpress.pl"
curl http://127.0.0.1:8000/articles/1/
```

### Format danych
- **W API:** `published_at` zawsze w **dd.mm.yyyy HH:mm:ss** (strefa **Europe/Warsaw**)
- **W bazie:** data przechowywana w **UTC**

**Pola (JSON):**
```json
{
  "id": 1,
  "title": "Tytuł artykułu",
  "content_html": "<p>…</p>",
  "content_text": "…",
  "source_url": "https://example.com/artykul",
  "source_domain": "example.com",
  "published_at": "16.10.2025 13:38:55"
}
```

---

## Testy

Uruchom cały zestaw testów (unit + integracyjne):

```bash
python manage.py test -v 2
```

**Zakres testów:**
- parser dat (ISO/PL/EN/numeryczne/relative),
- formatowanie `published_at` w serializerze (Europe/Warsaw),
- endpointy API (lista, szczegół, filtr),
- management command (mock `fetch_article`, brak duplikatów).

---

## Reset danych (dev)

```bash
python manage.py flush --noinput
```

---

## Założenia i ograniczenia

- Bez zainstalowanego **Playwrighta** treść stron renderowanych JS może być niepełna (data nadal próbowana z meta/JSON-LD).
- Parser dat preferuje jednoznaczne źródła (**ISO z offsetem ma najwyższy priorytet**).
- `source_domain` wyliczany z `source_url` (tldextract).
- Relative w innych językach można łatwo rozszerzyć przez dodanie języków do **dateparser**.

---

## Stack

- **Django 5.x**, **Django REST Framework**
- **PostgreSQL** (psycopg 3)
- **httpx**, **beautifulsoup4**, **lxml**, **readability-lxml**, **tldextract**
- **dateparser**
- **(opcjonalnie)** **playwright**

---

## Licencja

**MIT**.
