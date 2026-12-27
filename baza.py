import os
import re
import secrets
import sqlite3

from flask import g, has_request_context, session

from kategoryzacja import KATEGORIE, nazwa_produktu, uprosc, ze_slownika

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_DOMYSLNA_BAZA = os.path.join(BASE_DIR, "budzet.db")
DB_NAME = os.environ.get("SMARTBUDGET_DB", _DOMYSLNA_BAZA)
KATALOG_SESJI = os.path.join(BASE_DIR, "dane_uzytkownikow")

SCHEMAT = """
CREATE TABLE IF NOT EXISTS transakcje (
    id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT NOT NULL, typ TEXT NOT NULL,
    kategoria TEXT NOT NULL, rodzaj_kosztu TEXT NOT NULL, opis TEXT, kwota REAL NOT NULL);
CREATE TABLE IF NOT EXISTS plan_budzetu (kategoria TEXT PRIMARY KEY, plan_miesieczny REAL NOT NULL);
CREATE TABLE IF NOT EXISTS reguly (produkt TEXT PRIMARY KEY, kategoria TEXT NOT NULL, podkategoria TEXT);
CREATE TABLE IF NOT EXISTS cele (
    id INTEGER PRIMARY KEY AUTOINCREMENT, nazwa TEXT NOT NULL, kwota REAL NOT NULL,
    odlozone REAL NOT NULL DEFAULT 0, termin TEXT);
CREATE TABLE IF NOT EXISTS cykliczne (
    id INTEGER PRIMARY KEY AUTOINCREMENT, opis TEXT NOT NULL, typ TEXT NOT NULL,
    kategoria TEXT NOT NULL, kwota REAL NOT NULL, dzien INTEGER NOT NULL);
"""


def _sciezka_bazy():
    """Zwraca osobną bazę SQLite dla każdej sesji przeglądarki (bez logowania)."""
    wymuszona = os.environ.get("SMARTBUDGET_DB")
    if wymuszona:
        return wymuszona
    if DB_NAME != _DOMYSLNA_BAZA:
        return DB_NAME
    if has_request_context():
        uid = session.get("uid", "")
        if not re.fullmatch(r"[0-9a-f]{32}", str(uid)):
            uid = secrets.token_hex(16)
            session["uid"] = uid
            session.permanent = True
        os.makedirs(KATALOG_SESJI, exist_ok=True)
        return os.path.join(KATALOG_SESJI, f"{uid}.db")
    return DB_NAME


def polacz(sciezka=None):
    conn = sqlite3.connect(sciezka or _sciezka_bazy())
    conn.row_factory = sqlite3.Row
    return conn


def db():
    if "db" not in g:
        sciezka = _sciezka_bazy()
        nowa = not os.path.exists(sciezka) or os.path.getsize(sciezka) == 0
        if nowa:
            init_db(sciezka)
        g.db = polacz(sciezka)
    return g.db


def init_db(sciezka=None):
    """Tworzy tabele i rozszerza starą bazę bez utraty danych."""
    conn = polacz(sciezka)
    conn.executescript(SCHEMAT)
    kolumny = {r["name"] for r in conn.execute("PRAGMA table_info(transakcje)")}
    for nazwa in ("podkategoria", "zrodlo", "cykliczne_id"):
        if nazwa not in kolumny:
            conn.execute(f"ALTER TABLE transakcje ADD COLUMN {nazwa} TEXT")
    conn.executemany(
        "INSERT OR IGNORE INTO plan_budzetu VALUES (?, ?)",
        [(k, v[2]) for k, v in KATEGORIE.items()],
    )
    # uzupełnij podkategorie dla starych wpisów
    stare = conn.execute(
        "SELECT id, opis, kategoria FROM transakcje WHERE typ='Wydatek' AND podkategoria IS NULL"
    ).fetchall()
    for r in stare:
        t = ze_slownika(r["opis"])
        conn.execute(
            "UPDATE transakcje SET podkategoria=? WHERE id=?",
            (t[1] if t and t[0] == r["kategoria"] else "", r["id"]),
        )
    conn.commit()
    conn.close()


def reguly():
    return {r["produkt"]: (r["kategoria"], r["podkategoria"] or "") for r in db().execute("SELECT * FROM reguly")}


def naucz(opis, kategoria, podkategoria):
    klucz = uprosc(nazwa_produktu(opis))
    if klucz:
        db().execute("INSERT OR REPLACE INTO reguly VALUES (?, ?, ?)", (klucz, kategoria, podkategoria))


def dodaj_transakcje(data, typ, kategoria, rodzaj, opis, kwota, podkategoria="", zrodlo="ręcznie", cykliczne_id=None):
    db().execute(
        "INSERT INTO transakcje (data, typ, kategoria, rodzaj_kosztu, opis, kwota, podkategoria, zrodlo, cykliczne_id)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (data, typ, kategoria, rodzaj, opis, kwota, podkategoria, zrodlo, cykliczne_id),
    )
