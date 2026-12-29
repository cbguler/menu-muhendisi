# eposta.py
#
# 16 Ekim 2026 (acik is #8): uygulamadan e-posta gonderimi (SMTP).
# Simdilik Bahri'nin Gmail hesabindan gonderilir (Bahri: "daha sonra baska e-posta alirim").
# Ayarlar SADECE Streamlit Cloud Secrets'ta durur, kodda ve depoda sifre yoktur:
#   SMTP_KULLANICI   gonderen hesap (ör. Gmail adresi)
#   SMTP_SIFRE       Gmail "uygulama sifresi" (16 harf; normal Gmail sifresi CALISMAZ)
#   SMTP_GONDEREN_AD (istege bagli) gorunen ad, varsayilan "Menü Mühendisi"
#   SMTP_SUNUCU      (istege bagli) varsayilan smtp.gmail.com
#   SMTP_PORT        (istege bagli) varsayilan 465 (SSL)
# Ileride baska bir adrese gecilirse sadece Secrets degisir, kod degismez.
#
# Kotuye kullanim onlemi: uygulama e-postayi SADECE giris yapan kullanicinin kendi hesap adresine gonderir
# (sayfa alici adresini kullanicidan almaz).

import html
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

import streamlit as st

import besin_ozet as B


class EpostaHatasi(Exception):
    pass


def _secret(ad, varsayilan=None):
    try:
        return st.secrets.get(ad, varsayilan)
    except Exception:
        return varsayilan


def hazir_mi():
    """SMTP kullanici adi ve sifresi Secrets'ta tanimli mi."""
    return bool(_secret("SMTP_KULLANICI") and _secret("SMTP_SIFRE"))


def gonder(alici, konu, html_govde, duz_metin):
    if not hazir_mi():
        raise EpostaHatasi(
            "E-posta gönderimi henüz kurulmadı (SMTP_KULLANICI ve SMTP_SIFRE Streamlit Cloud Secrets'ta yok)."
        )
    kullanici = str(_secret("SMTP_KULLANICI")).strip()
    sifre = str(_secret("SMTP_SIFRE")).replace(" ", "")  # Gmail uygulama sifresi bosluklu gosterilir
    sunucu = str(_secret("SMTP_SUNUCU", "smtp.gmail.com"))
    port = int(_secret("SMTP_PORT", 465))
    ad = str(_secret("SMTP_GONDEREN_AD", "Menü Mühendisi"))

    mesaj = EmailMessage()
    mesaj["Subject"] = konu
    mesaj["From"] = formataddr((ad, kullanici))
    mesaj["To"] = alici
    mesaj.set_content(duz_metin)
    mesaj.add_alternative(html_govde, subtype="html")

    try:
        if port == 465:
            with smtplib.SMTP_SSL(sunucu, port, context=ssl.create_default_context(), timeout=20) as s:
                s.login(kullanici, sifre)
                s.send_message(mesaj)
        else:
            with smtplib.SMTP(sunucu, port, timeout=20) as s:
                s.starttls(context=ssl.create_default_context())
                s.login(kullanici, sifre)
                s.send_message(mesaj)
    except smtplib.SMTPAuthenticationError:
        raise EpostaHatasi(
            "E-posta hesabına giriş yapılamadı. Secrets'taki SMTP_SIFRE bir Gmail uygulama şifresi olmalı "
            "(normal Gmail şifresi çalışmaz)."
        )
    except smtplib.SMTPRecipientsRefused:
        raise EpostaHatasi(f"Alıcı adres kabul edilmedi: {alici}")
    except (smtplib.SMTPException, OSError) as e:
        raise EpostaHatasi(f"E-posta gönderilemedi: {e}")


# ---------------------------------------------------------------------
# Evdekilerle Menu: menu + alinmasi gerekenler
# ---------------------------------------------------------------------
_GUNLER = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
_GUN_KISA = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"]
_YESIL = "#0F6E56"


_FONT = "font-family:Arial,Helvetica,sans-serif;"  # her hucrede ACIKCA: Outlook tabloda govde fontunu yok sayar
_GRI = "#666666"
_MAVI = "#2C5F8A"
_KIRMIZI = "#C0392B"


def _h(icerik, stil="", etiket="td"):
    return f"<{etiket} valign='top' style='{_FONT}padding:2px 5px;border-bottom:1px solid #ddd;font-size:12px;" \
           f"line-height:1.25;text-align:left;{stil}'>{icerik}</{etiket}>"


def _baslik_h(icerik, stil=""):
    return _h(icerik, f"background:{_YESIL};color:#ffffff;font-weight:bold;{stil}", "th")


def _tablo(basliklar, satirlar, sag_sutunlar=()):
    def st(i):
        return "text-align:right;" if i in sag_sutunlar else ""
    h = "".join(_baslik_h(html.escape(b), st(i)) for i, b in enumerate(basliklar))
    govde = "".join("<tr>" + "".join(_h(x, st(i)) for i, x in enumerate(r)) + "</tr>" for r in satirlar)
    return (f"<table width='100%' cellspacing='0' cellpadding='0' style='border-collapse:collapse;width:100%;'>"
            f"<thead><tr>{h}</tr></thead><tbody>{govde}</tbody></table>")


def _bolum(metin):
    return f"<p style='{_FONT}color:{_YESIL};font-size:15px;font-weight:bold;margin:14px 0 4px 0;'>{html.escape(metin)}</p>"


def _not(metin):
    return f"<p style='{_FONT}color:{_GRI};font-size:11px;line-height:1.3;margin:4px 0 0 0;'>{html.escape(metin)}</p>"


def _iki_blok(basliklar, satirlar, genislikler):
    """Uzun listeyi yan yana iki blokta gosterir (sayfa kaybi yarilanir). Sira: once sol blok yukaridan asagi."""
    n = (len(satirlar) + 1) // 2
    bosluk = "border-bottom:0;padding:0;background:#ffffff;"
    b = [_baslik_h(html.escape(x), f"width:{g}%;") for x, g in zip(basliklar, genislikler)]
    ust = "".join(b) + _h("&nbsp;", bosluk + "width:2%;") + "".join(b)
    govde = ""
    for i in range(n):
        sol = "".join(_h(html.escape(x)) for x in satirlar[i])
        if n + i < len(satirlar):
            sag = "".join(_h(html.escape(x)) for x in satirlar[n + i])
        else:
            sag = "".join(_h("&nbsp;", "border-bottom:0;") for _ in basliklar)
        govde += f"<tr>{sol}{_h('&nbsp;', bosluk)}{sag}</tr>"
    return (f"<table width='100%' cellspacing='0' cellpadding='0' style='border-collapse:collapse;width:100%;'>"
            f"<thead><tr>{ust}</tr></thead><tbody>{govde}</tbody></table>")


def ev_menu_epostasi(isletme_adi, tarihler, gunler, porsiyon, alinacaklar, detay=None, evden=()):
    """gunler: E.menu_olustur sonucundaki 'gunler' listesi ({'ogunler': {ad: {'tarifler': [...], 'stoktan_yuzde': x}}}).
    alinacaklar: [(malzeme adi, gereken yazisi, onerilen alim yazisi)], Turkce alfabe sirasinda.
    detay: {tarif adi: 1 kisilik besin degerleri + alerjenler} (bkz. besin_ozet.py); yoksa besin bolumleri yazilmaz.
    evden: [(malzeme adi, kullanilan yazisi)] -- evdeki stoktan kullanilacaklar.
    Donus: (konu, html, duz metin).
    29 Aralik 2026 (Bahri: "cok fazla bosluk, 3 sayfa, az bilgi"): gun basina tek satir (ogunler yan yana), alisveris
    listesi iki blok, besin degerleri + alerjenler eklendi."""
    detay = detay or {}
    bas, son = tarihler[0], tarihler[-1]
    aralik = bas.strftime("%d.%m.%Y") + ("" if bas == son else " - " + son.strftime("%d.%m.%Y"))
    konu = f"Evdekilerle Menü: {aralik} ({porsiyon} kişilik)"
    ogun_adlari = list(gunler[0]["ogunler"]) if gunler else []

    # 1) Menu
    menu_satirlari, duz = "", [konu, ""]
    ogun_g = 88 // max(1, len(ogun_adlari))
    for gun, tarih in zip(gunler, tarihler):
        gun_adi = _GUNLER[tarih.weekday()]
        duz.append(f"{tarih.strftime('%d.%m.%Y')} {gun_adi}")
        hucreler = _h(f"<b>{tarih.strftime('%d.%m')}</b><br>{gun_adi}")
        for ogun in ogun_adlari:
            o = gun["ogunler"].get(ogun) or {}
            tarifler = list(o.get("tarifler") or [])
            icerik = "<br>".join(html.escape(t) for t in tarifler)
            duz.append(f"  {ogun}: " + ", ".join(tarifler))
            t = B.toplam(tarifler, detay)
            if t:
                icerik += (f"<br><span style='color:{_MAVI};font-size:11px;'>{html.escape(B.temel_metin(t))}</span>"
                           f"<br><span style='color:{_KIRMIZI};font-size:11px;'>Alerjen: "
                           f"{html.escape(B.alerjen_metni(t))}</span>")
                duz += [f"    {B.temel_metin(t)}", f"    Alerjen: {B.alerjen_metni(t)}"]
            if o.get("stoktan_yuzde"):
                icerik += (f"<br><span style='color:{_YESIL};font-size:11px;'>Evdeki malzemeden: "
                           f"%{o['stoktan_yuzde']:.0f}</span>")
                duz.append(f"    Evdeki malzemeden: %{o['stoktan_yuzde']:.0f}")
            hucreler += _h(icerik)
        menu_satirlari += f"<tr>{hucreler}</tr>"
    menu_html = (
        "<table width='100%' cellspacing='0' cellpadding='0' style='border-collapse:collapse;width:100%;'><thead><tr>"
        + _baslik_h("Gün", "width:12%;")
        + "".join(_baslik_h(html.escape(o), f"width:{ogun_g}%;") for o in ogun_adlari) + f"</tr></thead><tbody>{menu_satirlari}</tbody></table>"
    )
    duz.append("")

    # 2) Besin degerleri (1 kisi)
    besin_html = ""
    gunluk = B.gunluk(gunler, detay)
    ort = B.ortalama(gunluk)
    if ort:
        kolonlar = ["kalori", "protein", "yag", "karbonhidrat", "gi", *B.DIGER]
        basliklar = ["Gün", "Kalori kcal", "Protein g", "Yağ g", "Karb. g", "Gİ", "Lif g", "Şeker g", "Doymuş yağ g",
                     "Sodyum mg"]
        satirlar = []
        for t, tarih in zip(gunluk, tarihler):
            satirlar.append([f"{tarih.strftime('%d.%m')} {_GUN_KISA[tarih.weekday()]}"]
                            + [B.sayi(t.get(k)) if t else "-" for k in kolonlar])
        if len(satirlar) > 1:
            satirlar.append(["<b>Ortalama</b>"] + [f"<b>{B.sayi(ort.get(k))}</b>" for k in kolonlar])
        kapsam = " + ".join(ogun_adlari)
        aciklama = (f"1 kişi için, menüdeki öğünlerin ({kapsam}) günlük toplamı; menüde olmayan öğünler dahil değildir. "
                    "Değerler tariflerdeki malzemelerden hesaplanır; verisi eksik malzemeler toplamı olduğundan düşük "
                    "gösterebilir. Gİ: glisemik indeks.")
        besin_html = _bolum("Besin değerleri (1 kişi, günlük)") + _tablo(basliklar, satirlar, range(1, 10))
        duz.append("BESİN DEĞERLERİ (1 kişi, günlük ortalama)")
        duz.append(B.temel_metin(ort))
        for ad, grup in (("Diğer", B.DIGER), ("Vitaminler", B.VITAMIN), ("Mineraller", B.MINERAL)):
            metin = B.grup_metni(grup, ort)
            if metin:
                duz.append(f"{ad}: {metin}")
                if ad != "Diğer":
                    besin_html += (f"<p style='{_FONT}font-size:11px;line-height:1.35;margin:5px 0 0 0;color:#222;'>"
                                   f"<b>{ad} (günlük ortalama):</b> {html.escape(metin)}</p>")
        besin_html += _not(aciklama)
        duz += [aciklama, ""]

    # 3) Alisveris listesi
    duz.append("ALINMASI GEREKENLER")
    if alinacaklar:
        liste_html = _iki_blok(["Malzeme", "Gereken", "Önerilen alım"], alinacaklar, [25, 11, 13])
        duz += [f"- {a}: {g} (önerilen alım {o})" for a, g, o in alinacaklar]
        baslik_liste = f"Alınması gerekenler ({len(alinacaklar)} kalem)"
    else:
        liste_html = _not("Evdeki malzemeler bu menü için yetiyor; alman gereken bir şey yok.")
        duz.append("Evdeki malzemeler bu menü için yetiyor; alman gereken bir şey yok.")
        baslik_liste = "Alınması gerekenler"
    not_metni = ("Temel malzemeler (tuz, baharat, yağ gibi evde var saydıkların) listeye girmez. Miktarlar tarif "
                 "gramlarıdır; kabuklu ya da kemikli ürünlerde biraz fazla almak gerekebilir.")
    duz += ["", not_metni]
    evden_html = ""
    if evden:
        metin = ", ".join(f"{a} {g}" for a, g in evden)
        evden_html = (_bolum("Evdekilerden kullanılacaklar")
                      + f"<p style='{_FONT}font-size:12px;line-height:1.35;margin:0;'>{html.escape(metin)}</p>")
        duz += ["", "EVDEKİLERDEN KULLANILACAKLAR", metin]
    son_not = "Bu e-posta Menü Mühendisi'nden senin isteğinle gönderildi."
    duz += ["", son_not]

    baslik = html.escape(isletme_adi) + " &middot; " if isletme_adi else ""
    html_govde = f"""<!doctype html><html><body style="{_FONT}color:#222;margin:0;padding:0;">
<div style="max-width:760px;margin:0 auto;">
<p style="{_FONT}margin:0;font-size:13px;color:{_GRI};"><span style="color:{_YESIL};font-size:19px;font-weight:bold;">Evdekilerle Menü</span>
&nbsp; {baslik}{html.escape(aralik)} &middot; {porsiyon} kişilik</p>
{_bolum("Menü")}{menu_html}
{_not("Öğün altındaki besin değerleri 1 kişi içindir.") if ort else ""}
{besin_html}
{_bolum(baslik_liste)}{liste_html}
{_not(not_metni) if alinacaklar else ""}
{evden_html}
<p style="{_FONT}color:#999;font-size:11px;margin:12px 0 0 0;">{html.escape(son_not)}</p>
</div></body></html>"""
    return konu, html_govde, "\n".join(duz)
