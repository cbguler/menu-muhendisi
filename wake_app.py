# -*- coding: utf-8 -*-
"""wake_app.py - Menu Muhendisi'ni (Streamlit Community Cloud) uyanik tutar.

Ucretsiz katman, 12 saat ziyaret edilmeyen uygulamayi uyutur ("Zzzz - This app has gone to sleep").
curl/requests uygulamayi uyandirmaz (gercek tarayici + WebSocket gerekir); bu yuzden headless Chromium
kullanilir. TrendSurf Optima'nin Almanya surumunde canli denenen betikten uyarlandi (24 Aralik 2026).

Davranis:
1. STREAMLIT_APP_URL adresini acar (yoksa asagidaki varsayilan).
2. "Yes, get this app back up!" dugmesi varsa tiklar ve uygulamanin gercekten acilmasini bekler.
3. Uygulama uyaniksa kisa bir sure bagli kalir; bu ziyaret uyku sayacini sifirlar.
4. Adres yanlissa ya da uygulama acilmazsa cikis kodu 1 verir: is kirmizi gorunur, GitHub e-posta atar.
   (Eski surum her durumda "Tamamlandi" yazip yesil bitiyordu; sorun olsa fark edilmezdi.)

Tetikleme: cron-job.org -> .github/workflows/uygulamayi_uyandir.yml (workflow_dispatch).
"""
import os
import sys
import time

APP_URL = os.environ.get("STREAMLIT_APP_URL") or "https://menu-muhendisi.streamlit.app/"
ILK_YUKLEME_MS = 60_000
UYANMA_BEKLEME_SN = 240      # soguk baslangicta paketler yeniden kurulabilir
ACILMA_BEKLEME_SN = 60       # uyku ekrani yokken uygulama kabugunun gelmesi icin
UYANIK_BEKLEME_SN = 15
UYANDIR = ["button:has-text('get this app back up')", "text=Yes, get this app back up!"]
HATA_METINLERI = ["You do not have access to this app", "app does not exist"]
ACIK_GOSTERGE = "[data-testid='stApp']"


def uyku_butonu(sayfa):
    for secici in UYANDIR:
        try:
            aday = sayfa.locator(secici).first
            if aday.count() > 0 and aday.is_visible():
                return aday
        except Exception:
            continue
    return None


def hata_sayfasi(sayfa):
    try:
        govde = sayfa.inner_text("body", timeout=3000).lower()
    except Exception:
        return False
    return any(m.lower() in govde for m in HATA_METINLERI)


def uygulama_acik(sayfa):
    """Uyku ekrani yok ve Streamlit uygulama kabugu goruluyor (Cloud uygulamayi iframe icinde sunar)."""
    if uyku_butonu(sayfa) is not None:
        return False
    for cerceve in sayfa.frames:
        try:
            if cerceve.locator(ACIK_GOSTERGE).count() > 0:
                return True
        except Exception:
            continue
    return False


def durum_bekle(sayfa, saniye):
    """'acik' / 'uyku' / 'hata' durumlarindan biri gorulene kadar bekler; suresi dolarsa None."""
    bas = time.time()
    while time.time() - bas < saniye:
        if uyku_butonu(sayfa) is not None:
            return "uyku"
        if hata_sayfasi(sayfa):
            return "hata"
        if uygulama_acik(sayfa):
            return "acik"
        sayfa.wait_for_timeout(2000)
    return None


def ziyaret(sayfa):
    sayfa.goto(APP_URL, wait_until="domcontentloaded")
    durum = durum_bekle(sayfa, ACILMA_BEKLEME_SN)

    if durum == "uyku":
        print("[wake_app] uygulama uykuda; uyandirma dugmesine tiklaniyor")
        uyku_butonu(sayfa).click(timeout=5000)
        bas = time.time()
        while not uygulama_acik(sayfa):
            if time.time() - bas > UYANMA_BEKLEME_SN:
                print(f"[wake_app] HATA: {UYANMA_BEKLEME_SN} sn icinde uygulama acilmadi.")
                return 1
            sayfa.wait_for_timeout(3000)
        print(f"[wake_app] uyandi ({time.time() - bas:.0f} sn)")
    elif durum == "acik":
        print("[wake_app] uygulama zaten uyanik")
    elif durum == "hata":
        print("[wake_app] HATA: adres yanlis ya da uygulama herkese acik degil.")
        return 1
    else:
        print("[wake_app] HATA: ne uyku ekrani ne de uygulama goruldu.")
        print("[wake_app] cerceveler:", [c.url[:80] for c in sayfa.frames])
        return 1

    # Bagli kal: WebSocket oturumu ziyaret sayilir, uyku sayaci sifirlanir.
    sayfa.wait_for_timeout(UYANIK_BEKLEME_SN * 1000)
    print("[wake_app] tamam")
    return 0


def main():
    from playwright.sync_api import sync_playwright

    print(f"[wake_app] adres: {APP_URL}")
    with sync_playwright() as p:
        tarayici = p.chromium.launch(headless=True)
        try:
            sayfa = tarayici.new_page()
            sayfa.set_default_timeout(ILK_YUKLEME_MS)
            return ziyaret(sayfa)
        finally:
            tarayici.close()


if __name__ == "__main__":
    sys.exit(main())
