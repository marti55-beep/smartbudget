"""Obliczenia w pandas. Funkcje dostają DataFrame i zwracają zwykłe typy Pythona."""
import calendar
from datetime import date

import pandas as pd

from kategoryzacja import KATEGORIE, nazwa_produktu

MIESIACE = ["styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec", "lipiec",
            "sierpień", "wrzesień", "październik", "listopad", "grudzień"]


def nazwa_miesiaca(m):
    rok, mies = map(int, m.split("-"))
    return f"{MIESIACE[mies - 1]} {rok}"


def przesun(m, ile):
    rok, mies = map(int, m.split("-"))
    n = rok * 12 + mies - 1 + ile
    return f"{n // 12:04d}-{n % 12 + 1:02d}"


def wczytaj(conn):
    df = pd.read_sql_query("SELECT * FROM transakcje ORDER BY data DESC, id DESC", conn)
    df["miesiac"] = df["data"].str[:7]
    return df


def suma(df, typ):
    return round(float(df.loc[df["typ"] == typ, "kwota"].sum()), 2)


def po_kolumnie(df, kolumna):
    if df.empty:
        return []
    s = df.groupby(df[kolumna].fillna("").replace("", "Pozostałe"))["kwota"].sum().sort_values(ascending=False)
    calosc = s.sum()
    return [{"nazwa": k, "kwota": round(float(v), 2), "procent": round(v / calosc * 100, 1)} for k, v in s.items()]


def produkty(df):
    """Wyodrębnione produkty: ile razy, za ile, średnia i zmiana ceny."""
    if df.empty:
        return []
    d = df.assign(produkt=df["opis"].map(nazwa_produktu)).sort_values(["data", "id"])
    wynik = []
    for nazwa, g in d.groupby("produkt"):
        wynik.append({
            "nazwa": nazwa,
            "podkategoria": g["podkategoria"].iloc[-1] or "Pozostałe",
            "ile": len(g),
            "suma": round(float(g["kwota"].sum()), 2),
            "srednia": round(float(g["kwota"].mean()), 2),
            "ostatnia": round(float(g["kwota"].iloc[-1]), 2),
            "data": g["data"].iloc[-1],
            "zmiana": round(float(g["kwota"].iloc[-1] - g["kwota"].iloc[-2]), 2) if len(g) > 1 else None,
        })
    return sorted(wynik, key=lambda x: -x["suma"])


def trend(df, koniec, ile=12):
    miesiace = [przesun(koniec, -i) for i in range(ile - 1, -1, -1)]
    przych = [suma(df[df["miesiac"] == m], "Przychód") for m in miesiace]
    wyd = [suma(df[df["miesiac"] == m], "Wydatek") for m in miesiace]
    return {
        "miesiace": miesiace,
        "przychody": przych,
        "wydatki": wyd,
        "bilans": [round(p - w, 2) for p, w in zip(przych, wyd)],
        "procent": [round(w / p * 100, 1) if p else None for p, w in zip(przych, wyd)],
    }


def prognoza(df, miesiac, nieoplacone=0.0, dzis=None):
    """Koszty stałe liczone raz, zmienne ekstrapolowane dziennym tempem."""
    dzis = dzis or date.today()
    rok, mies = map(int, miesiac.split("-"))
    dni = calendar.monthrange(rok, mies)[1]
    w = df[(df["miesiac"] == miesiac) & (df["typ"] == "Wydatek")]
    dzienne = w.groupby(w["data"].str[8:10].astype(int))["kwota"].sum() if not w.empty else {}
    biezacy = (rok, mies) == (dzis.year, dzis.month)
    przyszly = (rok, mies) > (dzis.year, dzis.month)
    dzien = dzis.day if biezacy else (0 if przyszly else dni)
    zmienne = w[(w["rodzaj_kosztu"] == "Zmienny") & (w["data"] <= dzis.isoformat())]["kwota"].sum()
    tempo = float(zmienne) / dzien if dzien else 0.0
    razem = float(w["kwota"].sum())
    koniec = razem + (tempo * (dni - dzien) + nieoplacone if biezacy else 0)

    rzeczywiste, linia, narastajaco = [], [], 0.0
    for d in range(1, dni + 1):
        narastajaco += float(dzienne.get(d, 0))
        rzeczywiste.append(round(narastajaco, 2) if d <= dzien else None)
        linia.append(None)
    if biezacy:
        start = rzeczywiste[dzien - 1]
        krok = (koniec - start) / (dni - dzien) if dni > dzien else 0
        for d in range(dzien, dni + 1):
            linia[d - 1] = round(start + krok * (d - dzien), 2)
    return {
        "koniec": round(koniec, 2), "tempo": round(tempo, 2), "biezacy": biezacy,
        "zostalo_dni": dni - dzien + 1 if biezacy else 0,
        "dni": list(range(1, dni + 1)), "rzeczywiste": rzeczywiste, "linia": linia,
    }


def plan_vs_wykonanie(df, plan, miesiac):
    w = df[(df["miesiac"] == miesiac) & (df["typ"] == "Wydatek")]
    wyk = w.groupby("kategoria")["kwota"].sum()
    wynik = []
    for kat in list(KATEGORIE) + [k for k in wyk.index if k not in KATEGORIE]:
        p, x = float(plan.get(kat, 0)), round(float(wyk.get(kat, 0)), 2)
        ikona, kolor, _ = KATEGORIE.get(kat, ("📦", "#868e96", 0))
        wynik.append({
            "nazwa": kat, "ikona": ikona, "kolor": kolor, "plan": p, "kwota": x,
            "roznica": round(x - p, 2),
            "procent": round(x / p * 100) if p else (100 if x else 0),
        })
    return wynik


def kalendarz(df, miesiac):
    """Mapa cieplna wydatków: tygodnie po 7 pól (None poza miesiącem)."""
    rok, mies = map(int, miesiac.split("-"))
    w = df[(df["miesiac"] == miesiac) & (df["typ"] == "Wydatek")]
    dzienne = w.groupby(w["data"].str[8:10].astype(int))["kwota"].sum() if not w.empty else {}
    najwiecej = float(max(dzienne.values)) if len(dzienne) else 0
    return [
        [None if d == 0 else {
            "dzien": d, "kwota": float(dzienne.get(d, 0)),
            "moc": round(0.15 + 0.85 * float(dzienne.get(d, 0)) / najwiecej, 2) if dzienne.get(d, 0) else 0,
        } for d in tydzien]
        for tydzien in calendar.monthcalendar(rok, mies)
    ]


def wnioski(df, plan, miesiac, prog):
    """Krótkie podpowiedzi wyliczone z danych."""
    biez = df[df["miesiac"] == miesiac]
    w = biez[biez["typ"] == "Wydatek"]
    if w.empty:
        return []
    wynik = []
    top = po_kolumnie(w, "kategoria")[0]
    wynik.append(f"Najwięcej idzie na: {top['nazwa']} ({top['procent']}% wydatków).")
    poprz = suma(df[df["miesiac"] == przesun(miesiac, -1)], "Wydatek")
    if poprz and not prog["biezacy"]:
        zm = (suma(biez, "Wydatek") - poprz) / poprz * 100
        wynik.append(f"Wydatki {'wzrosły' if zm > 0 else 'spadły'} o {abs(zm):.0f}% względem poprzedniego miesiąca.")
    przekr = [r["nazwa"] for r in plan_vs_wykonanie(df, plan, miesiac) if r["roznica"] > 0]
    if przekr:
        wynik.append("Przekroczony plan: " + ", ".join(przekr) + ".")
    male = w[w["kwota"] <= 20]
    if len(male) >= 5:
        wynik.append(f"Drobne zakupy (do 20 zł): {len(male)} szt. na łącznie {male['kwota'].sum():.2f} zł.")
    return wynik
