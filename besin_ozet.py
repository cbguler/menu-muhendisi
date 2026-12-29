# besin_ozet.py
#
# 29 Aralik 2026: Evdekilerle Menu'de (ekran, PDF, e-posta) ogun ve gun bazinda besin degerleri + alerjenler.
# Kurallar 0_Yillik_Menu.py'deki _ogun_toplami / _pdf_besin_* ile AYNIDIR:
#   - degerler 1 kisi (porsiyon) icindir,
#   - hicbir malzemede verisi olmayan oge "0" degil "bilinmiyor" (None) sayilir ve yazilmaz,
#   - glisemik indeks karbonhidrat agirlikli ortalamadir,
#   - 5'in altindaki degerler 2 ondalik, digerleri tam sayi yazilir.
# Streamlit'ten bagimsizdir. detay: {tarif_adi: {"kalori", "protein", ..., "gi", "alerjenler": kume}}.

from besin_sabitleri import BESIN_ETIKET, TUM_BESIN_ALANLARI

TEMEL = ("kalori", "protein", "yag", "karbonhidrat")
DIGER = ("lif_g", "seker_g", "doymus_yag_g", "sodyum_mg")
_EK = [a for a, *_ in TUM_BESIN_ALANLARI if a not in TEMEL and a != "gi"]
VITAMIN = [a for a in _EK if a.startswith("vitamin_")]
MINERAL = [a for a in _EK if a not in VITAMIN and a not in DIGER]


def toplam(adlar, detay):
    """Verilen tariflerin 1 kisilik besin toplami + alerjen birlesimi. Bilinen tarif yoksa None."""
    bulunan = [detay[a] for a in adlar if a in detay]
    if not bulunan:
        return None
    t = {k: sum(b.get(k) or 0.0 for b in bulunan) for k in TEMEL}
    for k in _EK:
        degerler = [b[k] for b in bulunan if b.get(k) is not None]
        t[k] = sum(degerler) if degerler else None
    gi = [(b["gi"], b["karbonhidrat"]) for b in bulunan if b.get("gi") is not None and (b.get("karbonhidrat") or 0) > 0]
    karb = sum(k for _, k in gi)
    t["gi"] = sum(g * k for g, k in gi) / karb if karb > 0 else None
    t["alerjenler"] = set().union(*(b.get("alerjenler") or set() for b in bulunan))
    return t


def gunluk(gunler, detay):
    """Her gun icin menudeki ogunlerin toplami (toplam() ciktisi ya da None)."""
    return [toplam([a for o in g["ogunler"].values() for a in o["tarifler"]], detay) for g in gunler]


def ortalama(toplamlar):
    """Gunluk toplamlarin ortalamasi; bir oge yalniz verisi olan gunler uzerinden ortalanir."""
    dolu = [t for t in toplamlar if t]
    if not dolu:
        return None
    sonuc = {}
    for k in (*TEMEL, "gi", *_EK):
        d = [t[k] for t in dolu if t.get(k) is not None]
        sonuc[k] = sum(d) / len(d) if d else None
    return sonuc


def sayi(deger):
    if deger is None:
        return "-"
    return f"{deger:.2f}".replace(".", ",") if 0 < deger < 5 else f"{round(deger)}"


def kisa_ad(anahtar):
    return BESIN_ETIKET[anahtar].split(" (")[0].split(" — ")[0]


def birim(anahtar):
    e = BESIN_ETIKET[anahtar]
    return e[e.rfind("(") + 1:e.rfind(")")] if "(" in e else ""


def temel_metin(t):
    gi = f" · Gİ {round(t['gi'])}" if t.get("gi") is not None else ""
    return (f"{round(t['kalori'])} kcal · Protein {round(t['protein'])} g · Yağ {round(t['yag'])} g · "
            f"Karb. {round(t['karbonhidrat'])} g{gi}")


def grup_metni(anahtarlar, t):
    """'Lif 5 g, Şeker 12 g' -- verisi olmayan oge atlanir."""
    return ", ".join(f"{kisa_ad(a).replace('Vitamin ', '')} {sayi(t[a])} {birim(a)}" for a in anahtarlar
                     if t.get(a) is not None)


def alerjen_metni(t):
    return ", ".join(sorted(t["alerjenler"])) if t["alerjenler"] else "Yok"
