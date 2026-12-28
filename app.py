import io
import os
import re
import secrets
from datetime import date, datetime, timedelta

import pandas as pd
from flask import (Flask, Response, abort, flash, g, redirect, render_template,
                   request, session, url_for)

import analiza as an
import baza
import kategoryzacja as kt
from baza import db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def sekret():
    sciezka = os.path.join(BASE_DIR, ".sekret")
    if not os.path.exists(sciezka):
        with open(sciezka, "w") as f:
            f.write(secrets.token_hex(32))
    with open(sciezka) as f:
        return f.read()


app = Flask(__name__)
app.secret_key = sekret()
app.permanent_session_lifetime = timedelta(days=90)
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
baza.init_db()


@app.teardown_appcontext
def zamknij(_):
    conn = g.pop("db", None)
    if conn:
        conn.close()


@app.before_request
def ochrona():
    # każdy odwiedzający otrzymuje własną, odizolowaną sesję bez konieczności logowania
    session.permanent = True
    if not re.fullmatch(r"[0-9a-f]{32}", str(session.get("uid", ""))):
        session["uid"] = secrets.token_hex(16)
    # ochrona formularzy przed CSRF
    session.setdefault("csrf", secrets.token_hex(16))
    if request.method == "POST" and request.form.get("csrf") != session["csrf"]:
        abort(400, "Sesja wygasła, odśwież stronę i spróbuj ponownie.")


def miesiac():
    m = request.args.get("miesiac") or session.get("miesiac") or date.today().strftime("%Y-%m")
    if not re.fullmatch(r"(19|20)\d\d-(0[1-9]|1[0-2])", m):
        m = date.today().strftime("%Y-%m")
    session["miesiac"] = m
    return m


@app.context_processor
def wspolne():
    m = session.get("miesiac") or date.today().strftime("%Y-%m")
    return dict(
        miesiac=m, miesiac_nazwa=an.nazwa_miesiaca(m), poprzedni=an.przesun(m, -1), nastepny=an.przesun(m, 1),
        KATEGORIE=kt.KATEGORIE, dzis=date.today().isoformat(), ma_klucz=bool(kt.klucz_api()),
        ma_haslo=True, csrf=session.get("csrf"),
    )


@app.template_filter("zl")
def zl(x, znak=False):
    return f"{x:{'+' if znak else ''},.2f}".replace(",", "\u00a0").replace(".", ",") + "\u00a0zł"


def liczba(tekst):
    """Przyjmuje '6,99', '6.99', '1 200 zł'."""
    t = re.sub(r"(zł|zl|pln|\s)", "", str(tekst).lower())
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    x = float(t)
    if not 0 < x < 1e9:
        raise ValueError("kwota poza zakresem")
    return round(x, 2)


def poprawna_data(tekst):
    return datetime.strptime(str(tekst)[:10], "%Y-%m-%d").date().isoformat()


def wroc(domyslnie="pulpit"):
    cel = request.form.get("wroc", "")
    if cel.startswith("/") and not cel.startswith("//") and "\\" not in cel:
        return redirect(cel)
    return redirect(url_for(domyslnie))


def plan():
    return {r["kategoria"]: r["plan_miesieczny"] for r in db().execute("SELECT * FROM plan_budzetu")}


def niezaksiegowane(m):
    """Płatności cykliczne, których jeszcze nie ma w danym miesiącu."""
    return db().execute(
        "SELECT * FROM cykliczne c WHERE NOT EXISTS (SELECT 1 FROM transakcje t "
        "WHERE t.cykliczne_id = CAST(c.id AS TEXT) AND substr(t.data,1,7)=?) ORDER BY dzien", (m,)
    ).fetchall()


# ---------- strony ----------

@app.route("/")
def pulpit():
    m = miesiac()
    df = an.wczytaj(db())
    biez = df[df["miesiac"] == m]
    p = plan()
    czekajace = niezaksiegowane(m)
    do_zaplaty = sum(c["kwota"] for c in czekajace if c["typ"] == "Wydatek")
    prog = an.prognoza(df, m, do_zaplaty)
    przych, wyd = an.suma(biez, "Przychód"), an.suma(biez, "Wydatek")
    plan_suma = sum(p.values())
    wolne = min(plan_suma, przych or plan_suma) - wyd - do_zaplaty
    return render_template(
        "pulpit.html", przychody=przych, wydatki=wyd, bilans=przych - wyd,
        procent=round(wyd / przych * 100, 1) if przych else None,
        plan_suma=plan_suma, prog=prog, czekajace=czekajace,
        dziennie=max(wolne, 0) / prog["zostalo_dni"] if prog["biezacy"] else None,
        kategorie=[r for r in an.plan_vs_wykonanie(df, p, m) if r["kwota"]],
        wnioski=an.wnioski(df, p, m, prog), ostatnie=biez.head(7).to_dict("records"),
        do_sprawdzenia=int((df["zrodlo"] == "do sprawdzenia").sum()),
    )


@app.route("/dodaj")
def dodaj():
    return render_template("dodaj.html", pozycje=None)


@app.route("/dodaj", methods=["POST"])
def dodaj_zapisz():
    f = request.form
    try:
        data, kwota = poprawna_data(f["data"]), liczba(f["kwota"])
    except (ValueError, KeyError):
        flash("Sprawdź datę i kwotę.", "danger")
        return redirect(url_for("dodaj"))
    typ = "Przychód" if f.get("typ") == "Przychód" else "Wydatek"
    opis = f.get("opis", "").strip()[:200]
    if typ == "Przychód":
        baza.dodaj_transakcje(data, typ, "Przychód", "Nie dotyczy", opis, kwota)
        flash(f"Dodano przychód {zl(kwota)}.", "success")
    else:
        rodzaj = "Stały" if f.get("rodzaj_kosztu") == "Stały" else "Zmienny"
        kat, zrodlo = f.get("kategoria"), "ręcznie"
        if kat in kt.KATEGORIE:
            trafienie = kt.ze_slownika(opis)
            pod = trafienie[1] if trafienie and trafienie[0] == kat else ""
            baza.naucz(opis, kat, pod)
        else:
            kat, pod, zrodlo = kt.kategoryzuj([opis], baza.reguly())[0]
        baza.dodaj_transakcje(data, typ, kat, rodzaj, opis, kwota, pod, zrodlo)
        flash(f"{opis}: {zl(kwota)} → {kat}{' / ' + pod if pod else ''} ({zrodlo})", "success")
    db().commit()
    session["miesiac"] = data[:7]
    return redirect(url_for("dodaj"))


def parsuj_liste(tekst):
    """'ketchup 6,99, chleb 5.49' lub po jednej pozycji w wierszu."""
    wzor = re.compile(r"\s*(.+?)\s+(\d+(?:[.,]\d{1,2})?)\s*(?:zł|zl|pln)?\s*(?:[;\n]|,(?!\d)|$)", re.I)
    pozycje, bledne = [], []
    for linia in tekst.splitlines():
        koniec = 0
        for m in wzor.finditer(linia):
            if m.start() != koniec:
                break
            koniec = m.end()
            try:
                pozycje.append({"opis": m[1].strip(" -:"), "kwota": liczba(m[2])})
            except ValueError:
                bledne.append(m[0].strip())
        if linia[koniec:].strip():
            bledne.append(linia[koniec:].strip())
    return pozycje, bledne


@app.route("/szybkie", methods=["POST"])
def szybkie():
    pozycje, bledne = parsuj_liste(request.form.get("lista", ""))
    if bledne:
        flash("Nie rozumiem: " + "; ".join(bledne) + " (wpisz: nazwa kwota)", "warning")
    for p, (kat, pod, zr) in zip(pozycje, kt.kategoryzuj([p["opis"] for p in pozycje], baza.reguly())):
        p.update(kategoria=kat, podkategoria=pod, zrodlo=zr)
    return render_template("dodaj.html", pozycje=pozycje, lista=request.form.get("lista", ""))


@app.route("/paragon", methods=["POST"])
def paragon():
    plik = request.files.get("zdjecie")
    if not kt.klucz_api() or not plik or plik.mimetype not in ("image/jpeg", "image/png", "image/webp"):
        flash("Potrzebny jest klucz Gemini oraz zdjęcie JPG, PNG lub WEBP.", "warning")
        return redirect(url_for("dodaj"))
    wynik = kt.paragon_ze_zdjecia(plik.read(), plik.mimetype)
    if not wynik:
        flash(f"Nie udało się odczytać paragonu. {kt.ostatni_blad or ''}", "danger")
        return redirect(url_for("dodaj"))
    reguly, pozycje = baza.reguly(), []
    for p in wynik:
        if p.get("kwota", 0) <= 0:
            continue
        opis = str(p["opis"])[:200]
        regula = reguly.get(kt.uprosc(kt.nazwa_produktu(opis)))
        trafienie = kt.ze_slownika(opis)
        if regula:
            kat, pod, zr = regula[0], regula[1], "nauczone"
        elif trafienie:
            kat, pod, zr = trafienie[0], trafienie[1], "słownik"
        else:
            kat = p["kategoria"] if p.get("kategoria") in kt.KATEGORIE else "Inne"
            pod = (p.get("podkategoria") or "").strip() or "Pozostałe"
            zr = "AI"
        pozycje.append(dict(opis=opis, kwota=p["kwota"], kategoria=kat, podkategoria=pod, zrodlo=zr))
    return render_template("dodaj.html", pozycje=pozycje)


@app.route("/zapisz_liste", methods=["POST"])
def zapisz_liste():
    f = request.form
    try:
        data = poprawna_data(f["data"])
    except (ValueError, KeyError):
        data = date.today().isoformat()
    ile = 0
    pola = zip(*(f.getlist(n) for n in ("opis", "kwota", "kategoria", "proponowana", "podkategoria", "zrodlo")))
    for opis, kwota, kat, proponowana, pod, zrodlo in pola:
        if kat not in kt.KATEGORIE:
            continue
        try:
            kwota = liczba(kwota)
        except ValueError:
            continue
        if kat != proponowana:  # poprawka użytkownika = nowa reguła
            trafienie = kt.ze_slownika(opis)
            pod, zrodlo = (trafienie[1] if trafienie and trafienie[0] == kat else ""), "ręcznie"
            baza.naucz(opis, kat, pod)
        baza.dodaj_transakcje(data, "Wydatek", kat, "Zmienny", opis[:200], kwota, pod, zrodlo)
        ile += 1
    db().commit()
    session["miesiac"] = data[:7]
    flash(f"Zapisano pozycji: {ile}.", "success")
    return redirect(url_for("pulpit"))


@app.route("/wydatki")
def wydatki():
    m = miesiac()
    df = an.wczytaj(db())
    w = df[(df["miesiac"] == m) & (df["typ"] == "Wydatek")]
    q = request.args.get("q", "").strip()
    lista = w
    if q:  # wyszukiwanie we wszystkich miesiącach
        lista = df[(df["typ"] == "Wydatek") & df["opis"].fillna("").str.contains(q, case=False, regex=False)]
    return render_template(
        "lista.html", tytul="Wydatki", typ="Wydatek", q=q, razem=an.suma(w, "Wydatek"),
        stale=round(float(w[w["rodzaj_kosztu"] == "Stały"]["kwota"].sum()), 2),
        zmienne=round(float(w[w["rodzaj_kosztu"] == "Zmienny"]["kwota"].sum()), 2),
        grupy=an.po_kolumnie(w, "kategoria"), trend=an.trend(df, m, 6), wpisy=lista.to_dict("records"),
    )


@app.route("/przychody")
def przychody():
    m = miesiac()
    df = an.wczytaj(db())
    p = df[(df["miesiac"] == m) & (df["typ"] == "Przychód")]
    return render_template(
        "lista.html", tytul="Przychody", typ="Przychód", q="", razem=an.suma(p, "Przychód"),
        grupy=an.po_kolumnie(p, "opis"), trend=an.trend(df, m, 6), wpisy=p.to_dict("records"),
    )


@app.route("/kategorie")
def kategorie():
    m = miesiac()
    return render_template("kategorie.html", kategorie=an.plan_vs_wykonanie(an.wczytaj(db()), plan(), m))


@app.route("/kategoria/<path:nazwa>")
def kategoria(nazwa):
    if nazwa not in kt.KATEGORIE:
        abort(404)
    m = miesiac()
    caly = request.args.get("zakres") == "wszystko"
    df = an.wczytaj(db())
    k = df[(df["kategoria"] == nazwa) & (df["typ"] == "Wydatek")]
    w = k if caly else k[k["miesiac"] == m]
    pod = request.args.get("pod", "")
    widoczne = w[w["podkategoria"].fillna("").replace("", "Pozostałe") == pod] if pod else w
    return render_template(
        "kategoria.html", nazwa=nazwa, caly=caly, pod=pod, razem=an.suma(w, "Wydatek"),
        podkategorie=an.po_kolumnie(w, "podkategoria"), produkty=an.produkty(widoczne),
        wpisy=widoczne.to_dict("records"), trend=an.trend(k, m, 6),
    )


@app.route("/analizy")
def analizy():
    m = miesiac()
    df = an.wczytaj(db())
    trend = an.trend(df, m, 12)
    w = df[(df["miesiac"] == m) & (df["typ"] == "Wydatek")]
    top = w.sort_values("kwota", ascending=False).head(5).to_dict("records")
    return render_template(
        "analizy.html", trend=trend, kalendarz=an.kalendarz(df, m), top=top,
        przychody=trend["przychody"][-1], wydatki=trend["wydatki"][-1], procent=trend["procent"][-1],
        grupy=an.po_kolumnie(w, "kategoria"),
    )


@app.route("/budzet", methods=["GET", "POST"])
def budzet():
    if request.method == "POST":
        for kat in kt.KATEGORIE:
            try:
                val = float(request.form.get(f"plan_{kat}", "").replace(",", "."))
            except ValueError:
                continue
            if 0 <= val < 1e9:
                db().execute("INSERT OR REPLACE INTO plan_budzetu VALUES (?, ?)", (kat, val))
        db().commit()
        flash("Zapisano plan budżetu.", "info")
        return redirect(url_for("budzet"))
    m = miesiac()
    return render_template(
        "budzet.html", wiersze=an.plan_vs_wykonanie(an.wczytaj(db()), plan(), m),
        cykliczne=db().execute("SELECT * FROM cykliczne ORDER BY dzien").fetchall(),
    )


@app.route("/cykliczne/dodaj", methods=["POST"])
def cykliczne_dodaj():
    f = request.form
    try:
        kwota, dzien = liczba(f["kwota"]), int(f["dzien"])
        assert 1 <= dzien <= 31 and f["opis"].strip()
    except (ValueError, KeyError, AssertionError):
        flash("Sprawdź opis, kwotę i dzień miesiąca.", "danger")
        return redirect(url_for("budzet"))
    typ = "Przychód" if f.get("typ") == "Przychód" else "Wydatek"
    opis = f["opis"].strip()[:200]
    kat = "Przychód" if typ == "Przychód" else kt.kategoryzuj([opis], baza.reguly())[0][0]
    db().execute("INSERT INTO cykliczne (opis, typ, kategoria, kwota, dzien) VALUES (?,?,?,?,?)",
                 (opis, typ, kat, kwota, dzien))
    db().commit()
    return redirect(url_for("budzet"))


@app.route("/cykliczne/ksieguj", methods=["POST"])
def cykliczne_ksieguj():
    m = session.get("miesiac") or date.today().strftime("%Y-%m")
    ostatni = pd.Period(m).days_in_month
    lista = niezaksiegowane(m)
    for c in lista:
        trafienie = kt.ze_slownika(c["opis"])
        pod = trafienie[1] if trafienie and trafienie[0] == c["kategoria"] else ""
        baza.dodaj_transakcje(
            f"{m}-{min(c['dzien'], ostatni):02d}", c["typ"], c["kategoria"],
            "Stały" if c["typ"] == "Wydatek" else "Nie dotyczy", c["opis"], c["kwota"], pod,
            "cykliczne", str(c["id"]))
    db().commit()
    flash(f"Zaksięgowano płatności: {len(lista)}.", "success")
    return wroc()


@app.route("/cykliczne/usun/<int:i>", methods=["POST"])
def cykliczne_usun(i):
    db().execute("DELETE FROM cykliczne WHERE id=?", (i,))
    db().commit()
    return redirect(url_for("budzet"))


@app.route("/cele", methods=["GET", "POST"])
def cele():
    f = request.form
    if request.method == "POST":
        try:
            nazwa, kwota = f["nazwa"].strip()[:100], liczba(f["kwota"])
            termin = poprawna_data(f["termin"]) if f.get("termin") else None
            assert nazwa
            db().execute("INSERT INTO cele (nazwa, kwota, termin) VALUES (?,?,?)", (nazwa, kwota, termin))
            db().commit()
        except (ValueError, KeyError, AssertionError):
            flash("Podaj nazwę i kwotę celu.", "danger")
        return redirect(url_for("cele"))
    lista = []
    for c in db().execute("SELECT * FROM cele ORDER BY id"):
        c = dict(c)
        c["procent"] = min(round(c["odlozone"] / c["kwota"] * 100), 100)
        brakuje = max(c["kwota"] - c["odlozone"], 0)
        c["miesiecznie"] = None
        if c["termin"] and brakuje:
            t, d = date.fromisoformat(c["termin"]), date.today()
            c["miesiecznie"] = brakuje / max((t.year - d.year) * 12 + t.month - d.month, 1)
        lista.append(c)
    trend = an.trend(an.wczytaj(db()), date.today().strftime("%Y-%m"), 4)
    pelne = [b for b, p in zip(trend["bilans"][:-1], trend["przychody"][:-1]) if p]
    return render_template("cele.html", cele=lista, srednia=sum(pelne) / len(pelne) if pelne else None)


@app.route("/cele/<int:i>/<akcja>", methods=["POST"])
def cel_akcja(i, akcja):
    if akcja == "usun":
        db().execute("DELETE FROM cele WHERE id=?", (i,))
    elif akcja in ("wplac", "wyplac"):
        try:
            x = liczba(request.form.get("kwota", "")) * (1 if akcja == "wplac" else -1)
            db().execute("UPDATE cele SET odlozone = MAX(odlozone + ?, 0) WHERE id=?", (x, i))
        except ValueError:
            flash("Podaj kwotę.", "danger")
    db().commit()
    return redirect(url_for("cele"))


@app.route("/edytuj/<int:i>", methods=["GET", "POST"])
def edytuj(i):
    tx = db().execute("SELECT * FROM transakcje WHERE id=?", (i,)).fetchone() or abort(404)
    if request.method == "POST":
        f = request.form
        try:
            data, kwota = poprawna_data(f["data"]), liczba(f["kwota"])
        except (ValueError, KeyError):
            flash("Sprawdź datę i kwotę.", "danger")
            return redirect(url_for("edytuj", i=i))
        opis = f.get("opis", "").strip()[:200]
        kat, pod, rodzaj = "Przychód", "", "Nie dotyczy"
        if tx["typ"] == "Wydatek":
            kat = f.get("kategoria") if f.get("kategoria") in kt.KATEGORIE else "Inne"
            pod = f.get("podkategoria", "").strip()[:60]
            if pod not in kt.SLOWNIK.get(kat, {}) and pod == (tx["podkategoria"] or "") and kat != tx["kategoria"]:
                pod = ""
            rodzaj = "Stały" if f.get("rodzaj_kosztu") == "Stały" else "Zmienny"
            baza.naucz(opis, kat, pod)
        db().execute(
            "UPDATE transakcje SET data=?, opis=?, kwota=?, kategoria=?, podkategoria=?, rodzaj_kosztu=?, zrodlo=? WHERE id=?",
            (data, opis, kwota, kat, pod, rodzaj, "ręcznie", i))
        db().commit()
        flash("Zapisano. Następnym razem ten produkt trafi tam automatycznie.", "success")
        return wroc()
    podpowiedzi = sorted({p for v in kt.SLOWNIK.values() for p in v})
    return render_template("edytuj.html", tx=tx, podpowiedzi=podpowiedzi, powrot=request.args.get("wroc", "/"))


@app.route("/usun/<int:i>", methods=["POST"])
def usun(i):
    db().execute("DELETE FROM transakcje WHERE id=?", (i,))
    db().commit()
    flash("Usunięto wpis.", "secondary")
    return wroc()


# ---------- dane i ustawienia ----------

@app.route("/dane")
def dane():
    ile = db().execute("SELECT COUNT(*) FROM transakcje").fetchone()[0]
    reguly = db().execute("SELECT * FROM reguly ORDER BY produkt").fetchall()
    return render_template("dane.html", ile=ile, reguly=reguly, model=kt.MODEL, blad=kt.ostatni_blad)


@app.route("/test_ai", methods=["POST"])
def test_ai():
    if not kt.klucz_api():
        flash("Brak klucza Gemini.", "warning")
    elif (w := kt.z_gemini(["ketchup"])):
        flash(f"Gemini działa: ketchup → {w['ketchup'][0]}", "success")
    else:
        flash(f"Gemini nie działa. {kt.ostatni_blad or 'Niepoprawna odpowiedź.'}", "danger")
    return redirect(url_for("dane"))


@app.route("/popraw_kategorie", methods=["POST"])
def popraw_kategorie():
    """Ponownie kategoryzuje wpisy z 'Inne', oznaczone jako niepewne lub bez podkategorii."""
    lista = db().execute(
        "SELECT id, opis FROM transakcje WHERE typ='Wydatek' AND (kategoria NOT IN (%s) "
        "OR ((kategoria='Inne' OR zrodlo='do sprawdzenia' OR COALESCE(podkategoria,'')='') "
        "AND COALESCE(zrodlo,'') != 'ręcznie'))"
        % ",".join("?" * len(kt.KATEGORIE)), list(kt.KATEGORIE)).fetchall()
    ile = 0
    for r, (kat, pod, zr) in zip(lista, kt.kategoryzuj([r["opis"] or "" for r in lista], baza.reguly())):
        if zr != "do sprawdzenia":
            db().execute("UPDATE transakcje SET kategoria=?, podkategoria=?, zrodlo=? WHERE id=?", (kat, pod, zr, r["id"]))
            ile += 1
    db().commit()
    flash(f"Poprawiono kategorie: {ile} z {len(lista)}.", "success")
    return redirect(url_for("dane"))


@app.route("/regula/usun", methods=["POST"])
def regula_usun():
    db().execute("DELETE FROM reguly WHERE produkt=?", (request.form.get("produkt"),))
    db().commit()
    return redirect(url_for("dane"))


@app.route("/import", methods=["POST"])
def import_csv():
    plik = request.files.get("plik")
    if not plik or not plik.filename:
        flash("Nie wybrano pliku CSV/XLSX.", "warning")
        return redirect(url_for("dane"))
    try:
        if plik.filename.lower().endswith(".xlsx"):
            df = pd.read_excel(plik)
        else:
            surowe = plik.read()
            try:
                tekst = surowe.decode("utf-8-sig")
            except UnicodeDecodeError:
                tekst = surowe.decode("cp1250")  # polski Excel
            df = pd.read_csv(io.StringIO(tekst), sep=None, engine="python", dtype=str)
        df.columns = [str(c).strip().lower() for c in df.columns]
        if not {"data", "kwota"} <= set(df.columns):
            raise ValueError("plik musi mieć kolumny 'data' i 'kwota'")
    except Exception as e:
        flash(f"Błąd importu: {e}", "danger")
        return redirect(url_for("dane"))

    wiersze, pominiete = [], []
    for nr, r in enumerate(df.fillna("").to_dict("records"), start=2):
        try:
            data = poprawna_data(r["data"])
            kwota = liczba(r["kwota"])
        except ValueError:
            pominiete.append(str(nr))
            continue
        typ = "Przychód" if str(r.get("typ", "")).strip().lower().startswith("przych") else "Wydatek"
        wiersze.append(dict(data=data, kwota=kwota, typ=typ, opis=str(r.get("opis", "")).strip()[:200],
                            kat=str(r.get("kategoria", "")).strip(),
                            rodzaj="Stały" if str(r.get("rodzaj_kosztu", "")).strip() == "Stały" else "Zmienny"))
    do_ai = [w for w in wiersze if w["typ"] == "Wydatek" and w["kat"] not in kt.KATEGORIE]
    for w, wynik in zip(do_ai, kt.kategoryzuj([w["opis"] for w in do_ai], baza.reguly())):
        w["kat"], w["pod"], w["zr"] = wynik
    for w in wiersze:
        if w["typ"] == "Przychód":
            w.update(kat="Przychód", rodzaj="Nie dotyczy")
        elif "pod" not in w:
            t = kt.ze_slownika(w["opis"])
            w["pod"] = t[1] if t and t[0] == w["kat"] else ""
        baza.dodaj_transakcje(w["data"], w["typ"], w["kat"], w["rodzaj"], w["opis"], w["kwota"],
                              w.get("pod", ""), w.get("zr", "import"))
    db().commit()
    if wiersze:
        session["miesiac"] = max(w["data"] for w in wiersze)[:7]
    flash(f"Zaimportowano rekordów: {len(wiersze)}."
          + (f" Pominięte wiersze (zła data lub kwota): {', '.join(pominiete[:10])}" if pominiete else ""), "success")
    return redirect(url_for("pulpit"))


@app.route("/eksport.csv")
def eksport():
    df = pd.read_sql_query(
        "SELECT data, typ, kategoria, podkategoria, rodzaj_kosztu, opis, kwota FROM transakcje ORDER BY data", db())
    for c in ("opis", "podkategoria"):  # ochrona przed formułami w Excelu
        df[c] = df[c].fillna("").map(lambda s: "'" + s if s.startswith(("=", "+", "-", "@")) else s)
    return Response("\ufeff" + df.to_csv(index=False), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=smartbudget.csv"})


@app.route("/demo", methods=["POST"])
def demo():
    """Sześć miesięcy przykładowych danych, żeby wykresy miały co pokazać."""
    # ponowne kliknięcie zastępuje stare demo, własne wpisy zostają
    db().execute("DELETE FROM transakcje WHERE zrodlo='demo'")
    pozycje = [
        (1, "Czynsz i media", 1650, "S"), (3, "Internet i telefon", 120, "S"), (6, "Bilet miesięczny MPK", 110, "S"),
        (2, "Ketchup", 6.99, "Z"), (2, "Mleko", 3.79, "Z"), (4, "Chleb", 6.50, "Z"), (4, "Ser żółty", 12.99, "Z"),
        (5, "Zakupy Biedronka", 184.30, "Z"), (7, "Pomidory", 9.80, "Z"), (8, "Kurczak", 24.50, "Z"),
        (9, "Kawa na mieście", 16, "Z"), (10, "Kino", 32, "Z"), (11, "Apteka", 46.20, "Z"), (12, "Ketchup", 7.49, "Z"),
        (13, "Płyn do naczyń", 8.99, "Z"), (14, "Zakupy Lidl", 212.40, "Z"), (15, "Książka do analizy danych", 89.90, "Z"),
        (16, "Netflix", 43, "S"), (17, "Czekolada", 5.49, "Z"), (18, "Szampon", 21.99, "Z"), (19, "Obiad na mieście", 38, "Z"),
        (21, "Paliwo Orlen", 210, "Z"), (22, "Mleko", 3.99, "Z"), (23, "Koszulka", 59.99, "Z"), (25, "Koncert", 120, "Z"),
        (26, "Karma dla kota", 45, "Z"), (27, "Zakupy świąteczne Lidl", 320, "Z"),
    ]
    m0 = date.today().strftime("%Y-%m")
    wyniki = kt.kategoryzuj([p[1] for p in pozycje], {})
    for i in range(6):
        m = an.przesun(m0, -i)
        baza.dodaj_transakcje(f"{m}-01", "Przychód", "Przychód", "Nie dotyczy", "Wynagrodzenie", 4200, zrodlo="demo")
        baza.dodaj_transakcje(f"{m}-01", "Przychód", "Przychód", "Nie dotyczy", "Stypendium", 1000, zrodlo="demo")
        for n, ((dzien, opis, kwota, r), (kat, pod, _)) in enumerate(zip(pozycje, wyniki)):
            if i == 0 and dzien > date.today().day:
                continue
            k = kwota if r == "S" else round(kwota * (1 + ((i * 7 + n * 3) % 9 - 4) / 30), 2)
            baza.dodaj_transakcje(f"{m}-{dzien:02d}", "Wydatek", kat, "Stały" if r == "S" else "Zmienny", opis, k, pod, "demo")
    db().commit()
    session["miesiac"] = m0
    flash("Załadowano dane demonstracyjne z 6 miesięcy.", "success")
    return redirect(url_for("pulpit"))


@app.route("/demo/usun", methods=["POST"])
def demo_usun():
    ile = db().execute("DELETE FROM transakcje WHERE zrodlo='demo'").rowcount
    db().commit()
    flash(f"Usunięto wpisy demonstracyjne: {ile}.", "secondary")
    return redirect(url_for("pulpit"))


@app.route("/wyczysc", methods=["POST"])
def wyczysc():
    if request.form.get("potwierdz") == "USUŃ":
        db().execute("DELETE FROM transakcje")
        db().commit()
        flash("Usunięto wszystkie transakcje.", "secondary")
    else:
        flash("Aby wyczyścić dane, wpisz USUŃ.", "warning")
    return redirect(url_for("dane"))


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
