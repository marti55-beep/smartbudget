# SmartBudget — kontrola budżetu i prognoza wydatków

Projekt z przedmiotu **Zaawansowane programowanie w analizie danych** (UMCS).

## Uruchomienie
```
pip install -r requirements.txt
python app.py
```
Otwórz http://127.0.0.1:5000

## Klucz Gemini (opcjonalny)
Utwórz plik `klucz_gemini.txt` z kluczem z Google AI Studio albo ustaw zmienną `GEMINI_API_KEY`.
Model można zmienić zmienną `GEMINI_MODEL`. Nie wysyłaj klucza do repozytorium.

## Publikacja w internecie
Ustaw zmienną `SMARTBUDGET_HASLO`, inaczej każdy z linkiem zobaczy Twoje dane.

## Zakładki
Pulpit, Dodaj (lista, paragon, pojedynczy wpis), Wydatki, Przychody, Kategorie (produkty i ceny),
Analizy, Budżet (plan i płatności cykliczne), Cele, Dane i AI.

## Kategoryzacja
1. reguły wyuczone z poprawek, 2. słownik z obsługą literówek, 3. Gemini, 4. „do sprawdzenia”.

## Prognoza
Koszty stałe są liczone raz, a koszty zmienne ekstrapolowane średnim dziennym tempem.
Niezaksięgowane płatności cykliczne są doliczane.

## Struktura
`app.py` (trasy), `baza.py` (SQLite), `kategoryzacja.py`, `analiza.py` (pandas),
`templates/`, `static/`, `test_app.py`.

Stara baza `budzet.db` działa dalej: brakujące kolumny są dodawane przy starcie.
