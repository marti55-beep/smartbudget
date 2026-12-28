"""Uruchom: python test_app.py"""
import io
import os
import tempfile
import unittest

os.environ["SMARTBUDGET_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["GEMINI_API_KEY"] = ""

import app as aplikacja  # noqa: E402
import kategoryzacja as kt  # noqa: E402


class Testy(unittest.TestCase):
    def setUp(self):
        self.k = aplikacja.app.test_client()
        self.k.get("/")
        with self.k.session_transaction() as s:
            self.csrf = s["csrf"]

    def post(self, url, **dane):
        return self.k.post(url, data={"csrf": self.csrf, **dane}, follow_redirects=True)

    def test_kategorie(self):
        for opis, kat in {
            "ketchup": "Jedzenie", "Kechup Pudliszki 500g": "Jedzenie", "mleko": "Jedzenie",
            "płyn do naczyń": "Dom i chemia", "bilet do kina": "Rozrywka", "Bilet PKP Intercity": "Transport",
            "karma dla kota": "Zwierzęta", "Apteka lekarstwa": "Zdrowie i uroda", "gazeta": None,
            "Książka Python w analizie danych": "Edukacja i rozwój",
        }.items():
            wynik = kt.ze_slownika(opis)
            self.assertEqual(wynik[0] if wynik else None, kat, opis)

    def test_lista(self):
        poz, bledne = aplikacja.parsuj_liste("ketchup 6,99, chleb 5.49\nmleko 3 zł\ncoś bez ceny")
        self.assertEqual([p["kwota"] for p in poz], [6.99, 5.49, 3.0])
        self.assertEqual(bledne, ["coś bez ceny"])

    def test_przeplyw(self):
        self.post("/dodaj", data="2026-12-10", typ="Wydatek", kategoria="AUTO", opis="ketchup", kwota="6,99")
        self.assertIn("Ketchup", self.k.get("/kategoria/Jedzenie?miesiac=2026-12").text)
        with open("przykladowe_transakcje.csv", "rb") as f:
            r = self.post("/import", plik=(io.BytesIO(f.read()), "p.csv"))
        self.assertIn("Zaimportowano rekordów: 4", r.text)
        for url in ["/", "/dodaj", "/wydatki", "/wydatki?q=ketchup", "/przychody", "/kategorie",
                    "/analizy", "/budzet", "/cele", "/dane", "/eksport.csv", "/edytuj/1",
                    "/?miesiac=2030-01", "/?miesiac=bzdura"]:
            self.assertEqual(self.k.get(url).status_code, 200, url)

    def test_uczenie(self):
        self.post("/zapisz_liste", data="2026-11-02", opis="xyzzy", kwota="5", kategoria="Rozrywka",
                  proponowana="Inne", podkategoria="", zrodlo="do sprawdzenia")
        self.assertEqual(kt.kategoryzuj(["xyzzy"], {"xyzzy": ("Rozrywka", "")})[0][0], "Rozrywka")
        self.assertIn("xyzzy → Rozrywka", self.k.get("/dane").text)

    def test_cykliczne_i_cele(self):
        self.post("/cykliczne/dodaj", typ="Wydatek", opis="Netflix", kwota="43", dzien="31")
        self.assertIn("Zaksięgowano płatności: 1", self.post("/cykliczne/ksieguj").text)
        self.assertIn("Zaksięgowano płatności: 0", self.post("/cykliczne/ksieguj").text)
        self.post("/cele", nazwa="Wakacje", kwota="1000", termin="2027-06-01")
        self.assertIn("Wakacje", self.post("/cele/1/wplac", kwota="100").text)

    def test_demo_nie_rusza_wlasnych_wpisow(self):
        baza_testowa = aplikacja.baza.polacz()
        ile = lambda warunek: baza_testowa.execute(f"SELECT COUNT(*) FROM transakcje WHERE {warunek}").fetchone()[0]
        self.post("/dodaj", data="2026-12-10", typ="Wydatek", kategoria="AUTO", opis="mój wpis", kwota="5")
        wlasne = ile("COALESCE(zrodlo,'') != 'demo'")
        self.post("/demo")
        po_pierwszym = ile("zrodlo='demo'")
        self.post("/demo")
        self.assertEqual(ile("zrodlo='demo'"), po_pierwszym)
        self.post("/demo/usun")
        self.assertEqual(ile("zrodlo='demo'"), 0)
        self.assertEqual(ile("1"), wlasne)
        baza_testowa.close()

    def test_osobna_baza_na_sesje(self):
        stare = os.environ.pop("SMARTBUDGET_DB"), aplikacja.baza.DB_NAME, aplikacja.baza.KATALOG_SESJI
        aplikacja.baza.DB_NAME = aplikacja.baza._DOMYSLNA_BAZA
        aplikacja.baza.KATALOG_SESJI = tempfile.mkdtemp()
        try:
            pierwsza, druga = aplikacja.app.test_client(), aplikacja.app.test_client()
            for klient in (pierwsza, druga):
                klient.get("/")
            with pierwsza.session_transaction() as s:
                csrf = s["csrf"]
            pierwsza.post("/dodaj", data={"csrf": csrf, "data": "2026-12-10", "typ": "Wydatek",
                                          "kategoria": "AUTO", "opis": "tajny zakup", "kwota": "5"})
            self.assertIn("tajny zakup", pierwsza.get("/wydatki?miesiac=2026-12").text)
            self.assertNotIn("tajny zakup", druga.get("/wydatki?miesiac=2026-12").text)
        finally:
            os.environ["SMARTBUDGET_DB"], aplikacja.baza.DB_NAME, aplikacja.baza.KATALOG_SESJI = stare

    def test_csrf(self):
        self.assertEqual(self.k.post("/usun/1").status_code, 400)


if __name__ == "__main__":
    unittest.main()
