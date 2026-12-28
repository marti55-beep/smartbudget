# SmartBudget — kontrola budżetu i prognoza wydatków

Projekt z przedmiotu **Zaawansowane programowanie w analizie danych** (UMCS).

SmartBudget to aplikacja webowa do prowadzenia domowego budżetu. Zapisuje przychody i wydatki,
sama przypisuje wydatkom kategorie i podkategorie, porównuje je z planem, analizuje w bibliotece
pandas i prognozuje wynik na koniec miesiąca.

## Szybki pokaz
1. Uruchom aplikację i otwórz **Pulpit**.
2. Kliknij **✨ Załaduj demo (6 miesięcy)**. Powstaną przychody i wydatki z ostatnich 6 miesięcy,
   dzięki czemu od razu widać wykresy trendów i kalendarz wydatków.
3. Zajrzyj do **Kategorie → Jedzenie**, **Analizy** i **Budżet**.
4. Kliknij **Usuń demo**, aby usunąć dane przykładowe. Własne wpisy zostają.

Nowy odwiedzający zaczyna z pustą bazą, więc bez danych wykresy są wyzerowane.
Ponowne załadowanie demo zastępuje poprzednie, bez duplikatów. Ręcznie edytowany wpis z demo
jest traktowany jak własny i nie znika po „Usuń demo”.

## Funkcje

| Zakładka | Co robi |
|---|---|
| Pulpit | przychody, wydatki, bilans, kwota do wydania dziennie, prognoza, wnioski, ostatnie operacje |
| Dodaj | pojedynczy wpis, lista zakupów wklejona tekstem, odczyt paragonu ze zdjęcia (Gemini) |
| Wydatki | koszty stałe i zmienne, podział na kategorie, 6 miesięcy, wyszukiwarka |
| Przychody | źródła przychodu i porównanie 6 miesięcy |
| Kategorie | podkategorie, produkty, liczba zakupów, średnia i ostatnia cena, zmiana ceny |
| Analizy | procent wydanego przychodu, 12 miesięcy, kalendarz wydatków, 5 największych, symulator oszczędności |
| Budżet | plan i wykonanie dla każdej kategorii, płatności cykliczne |
| Cele | cele oszczędnościowe, wpłaty i wypłaty, sugerowana kwota miesięczna |
| Dane i AI | test Gemini, import i eksport, wyuczone reguły, czyszczenie transakcji |

Dostępny jest też ciemny motyw.

## Technologie
Python 3, Flask, pandas, SQLite, Jinja2, Bootstrap 5, Chart.js, Google Gemini API (`google-genai`).
Bootstrap i Chart.js są pobierane z CDN, więc wygląd i wykresy wymagają internetu.

## Uruchomienie
```
pip install -r requirements.txt
python app.py
```
Otwórz http://127.0.0.1:5000. Tryb debugowania włącza zmienna `FLASK_DEBUG=1`
(tylko lokalnie, nigdy na serwerze publicznym).

## Konfiguracja (wszystko opcjonalne)

| Zmienna lub plik | Znaczenie |
|---|---|
| `klucz_gemini.txt` albo `GEMINI_API_KEY` | klucz z [Google AI Studio](https://aistudio.google.com/apikey); zmienna ma pierwszeństwo |
| `GEMINI_MODEL` | model Gemini, domyślnie `gemini-3.5-flash-lite` |
| `SMARTBUDGET_DB` | ścieżka jednej wspólnej bazy; **wyłącza** osobne bazy dla sesji |
| `FLASK_DEBUG` | `1` włącza tryb debugowania |

## Dane i prywatność: osobna baza dla każdej sesji
Aplikacja nie ma logowania ani hasła. Zamiast tego:
- przy pierwszej wizycie przeglądarka dostaje losowy identyfikator `uid`, zapisany w podpisanym
  ciasteczku sesji Flaska,
- dane tej przeglądarki trafiają do osobnego pliku `dane_uzytkownikow/<uid>.db`,
- jeden odwiedzający nie widzi w aplikacji danych innego,
- ciasteczko jest ważne 90 dni od ostatniej wizyty,
- formularze są chronione tokenem CSRF.

**Ograniczenia:**
- Inna przeglądarka, inne urządzenie, tryb incognito lub usunięcie ciasteczek oznacza nową,
  pustą bazę. Stary plik zostaje na serwerze, ale aplikacja nie ma funkcji jego odzyskania.
  Warto robić **Eksport CSV**. Cele, reguły, plan i płatności cykliczne nie są eksportowane.
- To izolacja sesji, a nie uwierzytelnianie. Kto przejmie ciasteczko, zobaczy dane, a właściciel
  serwera ma dostęp do wszystkich plików.
- Pliki baz nie są automatycznie usuwane.
- Klucz Gemini jest wspólny, więc odwiedzający zużywają limit właściciela aplikacji.
- Opisy nierozpoznanych wydatków i zdjęcia paragonów są wysyłane do Google.

**Stara baza `budzet.db`** (z wcześniejszej wersji) nie jest wczytywana do sesji. Aby z niej
korzystać lokalnie, ustaw `SMARTBUDGET_DB` na pełną ścieżkę tego pliku. Brakujące kolumny
zostaną dodane przy starcie. Nie rób tego na serwerze publicznym, bo wszyscy zobaczą te dane.

## Publikacja w internecie (np. PythonAnywhere)
1. Wgraj pliki projektu i zainstaluj zależności z `requirements.txt`.
2. W pliku WSGI wskaż folder projektu i zaimportuj aplikację:
   ```python
   import sys
   sys.path.insert(0, "/home/TWOJ_LOGIN/smartbudget")
   from app import app as application
   ```
3. Nie ustawiaj `SMARTBUDGET_DB`, aby każda sesja miała osobną bazę.
4. Folder aplikacji musi być zapisywalny (powstają w nim `.sekret` i `dane_uzytkownikow/`).
5. Zachowaj plik `.sekret`. Po jego usunięciu lub zmianie wszystkie sesje tracą dostęp do swoich baz.
6. Przeładuj aplikację.

## Kategoryzacja wydatków
1. **Reguły wyuczone** z Twoich poprawek (osobne dla każdej bazy).
2. **Słownik produktów**, działa bez internetu i wyłapuje część literówek.
3. **Gemini**, jeśli jest klucz.
4. W przeciwnym razie „Inne” z oznaczeniem **do sprawdzenia**.

Przykład: `ketchup` → Jedzenie / Przyprawy i sosy.

Kategorie: Jedzenie, Mieszkanie i rachunki, Transport, Zdrowie i uroda, Dom i chemia,
Ubrania i obuwie, Rozrywka, Edukacja i rozwój, Zwierzęta, Inne.

## Prognoza
Dla bieżącego miesiąca:

`prognoza = zapisane wydatki + (zmienne do dziś / numer dnia) × pozostałe dni + niezaksięgowane płatności cykliczne`

Koszty stałe nie są ekstrapolowane. Dla innych miesięcy pokazywana jest suma zapisanych wydatków.

## Import danych
Plik CSV lub XLSX, maksymalnie 8 MB. Wymagane kolumny to `data` (RRRR-MM-DD) i `kwota`.
Opcjonalne: `typ`, `kategoria`, `rodzaj_kosztu`, `opis`. Kategoria `AUTO` lub pusta jest
dobierana automatycznie. Przykład: `przykladowe_transakcje.csv`.

Zdjęcia paragonów: JPG, PNG lub WEBP, maksymalnie 8 MB.

## Struktura
```
app.py             trasy Flask, formularze, import, demo
baza.py            SQLite i osobne bazy dla sesji
kategoryzacja.py   słownik, reguły, Gemini
analiza.py         obliczenia w pandas
templates/         widoki HTML
static/            style i skrypty
test_app.py        testy automatyczne
```

## Testy
```
python test_app.py
```
Testy sprawdzają m.in. kategoryzację, import, naukę reguł, płatności cykliczne, cele,
ochronę CSRF, izolację sesji oraz to, że demo nie usuwa własnych wpisów.
