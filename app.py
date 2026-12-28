# app.py
#
# Ana giris noktasi: Supabase Auth ile giris/kayit, ardindan isletmenin
# aktif abonelik durumunu kontrol eder. pages/ altindaki diger sayfalar
# bu dosyanin urettigi st.session_state degerlerini (isletme_id, plan,
# ozellikler) okuyarak kendi erisim kontrolunu yapar.
#
# Kurulum:
#   pip install -r requirements.txt
#   .streamlit/secrets.toml icine:
#     SUPABASE_URL = "https://xxxx.supabase.co"
#     SUPABASE_ANON_KEY = "xxxx"
#     COOKIE_SIFRESI = "uzun-rastgele-bir-metin"   # "Beni hatirla" cerezini sifrelemek icin

import base64
import hashlib
import os
import time
from datetime import datetime, timedelta, timezone

import extra_streamlit_components as stx
import streamlit as st
from cryptography.fernet import Fernet, InvalidToken

from sidebar_logo import sidebar_logo_goster

from db import get_supabase, supabase_ile_dene, olay_kaydet
from yetkiler import tam_yetkiler, yetki

st.set_page_config(
    page_title="Menü Mühendisliği", page_icon="assets/favicon.png", layout="wide"
)
# NOT (12 Agustos 2026 guncellendi): logo artik burada da,
# kontrol_paneli_sayfasi() icinde de AYRICA cagrilmiyor -- ozel menu
# satirinin icine tasindi (asagida, sayfa gezinmesi bolumu), ve o satir
# HER sayfa gecisinde app.py'nin basinda (pg.run()'dan once) zaten bir
# kez calisiyor. sidebar_logo_goster() artik SADECE nav satirinin henuz
# olmadigi bagimsiz ekranlarda (giris, abonelik suresi dolmus) kullaniliyor.

supabase = get_supabase()


def _sayfalayarak_say(tablo_adi, filtre_uygula=None):
    """Bir tablodaki toplam kayit sayisini, Supabase/PostgREST'in sorgu
    basina varsayilan 1000 satir sinirina TAKILMADAN sayar (sinirin
    uzerindeki satirlar sessizce kesiliyor, bu yuzden .range() ile
    sayfalayarak sayiyoruz -- bkz. pages/5_Tarif_Kutuphanesi.py ve
    pages/6_Abonelik.py'deki ayni yontem). Ana sayfadaki tarif/malzeme
    sayilari boylece kutuphane buyudukce kendiliginden guncel kalir,
    elle "241" gibi sabit bir rakami tekrar tekrar duzeltmek gerekmez."""
    toplam = 0
    offset = 0
    sayfa_boyutu = 1000
    while True:
        sorgu = supabase.table(tablo_adi).select("id")
        if filtre_uygula:
            sorgu = filtre_uygula(sorgu)
        sayfa = sorgu.range(offset, offset + sayfa_boyutu - 1).execute().data
        toplam += len(sayfa)
        if len(sayfa) < sayfa_boyutu:
            break
        offset += sayfa_boyutu
    return toplam


@st.cache_data(ttl=3600)
def _ana_sayfa_kutuphane_sayilari():
    """Ana sayfadaki tanitim metninde kullanilan iki sayi: varsayilan
    (isletme_id NULL olan) tarif kutuphanesinin buyuklugu, ve
    veritabanindaki toplam temel gida malzemesi sayisi."""
    tarif_sayisi = _sayfalayarak_say(
        "receteler", lambda s: s.is_("isletme_id", "null")
    )
    malzeme_sayisi = _sayfalayarak_say("malzemeler")
    return tarif_sayisi, malzeme_sayisi


BENI_HATIRLA_GUN = 30  # profesyonel sitelerde yaygin standart (Streamlit'in kendi
                       # native auth ozelligi de varsayilan olarak 30 gun kullaniyor)


def _fernet_anahtari() -> bytes:
    # COOKIE_SIFRESI herhangi bir uzunlukta bir metin olabilir; Fernet tam
    # olarak 32 bayt url-safe base64 bir anahtar bekliyor -- SHA-256 ile
    # deterministik olarak turetiyoruz, boylece yeni bir secret eklemeye
    # gerek kalmiyor, ayni COOKIE_SIFRESI ayni anahtari uretiyor.
    ozet = hashlib.sha256(st.secrets["COOKIE_SIFRESI"].encode()).digest()
    return base64.urlsafe_b64encode(ozet)


_fernet = Fernet(_fernet_anahtari())


def _sifrele(metin: str) -> str:
    return _fernet.encrypt(metin.encode()).decode()


def _coz(sifreli_metin: str):
    try:
        return _fernet.decrypt(sifreli_metin.encode()).decode()
    except InvalidToken:
        return None


def _cerez_yoneticisi():
    # ONEMLI: burayi @st.cache_resource ile onbelleklemeye CALISMA --
    # stx.CookieManager()'in kendisi bir Streamlit bileseni (widget)
    # render ediyor, ve Streamlit onbelleklenmis bir fonksiyon icinde
    # widget kullanimini kesinlikle yasakliyor (CachedWidgetWarning,
    # bu Streamlit surumunde sert bir hataya donusuyor). Onbellek
    # olmadan her calismada yeniden olusturmak fonksiyonel olarak
    # sorun degil, kutuphanenin resmi ornekleri de bunu boyle kullaniyor.
    return stx.CookieManager()


# "Beni hatırla" için tarayıcıda (kendi şifrelediğimiz) bir çerez tutuyoruz --
# refresh_token burada saklanır, bir sonraki ziyarette oturumu otomatik
# tazelemek için kullanılır. Onceki surumde kullandigimiz kutuphane
# (streamlit-cookies-manager) cerez suresini ayarlamaya izin vermiyordu --
# bu yuzden "beni hatirla" gercekte cok kisa surede (muhtemelen 1 gun ya da
# tarayici kapanana kadar) unutuluyordu. extra-streamlit-components ile
# artik acikca BENI_HATIRLA_GUN kadar bir sure ayarlayabiliyoruz.
cerezler = _cerez_yoneticisi()


def _navigasyon_sidebar_gizle():
    # ON DOKUZUNCU DUZELTME (13 Agustos 2026, Oturum 11 -- kullanici
    # giris ekraninda Streamlit'in cIplak varsayilan pages/ klasoru
    # kenar cubugunu gordu, daha once bu bilinen ama ertelenmis bir
    # sorundu): kimlik dogrulanmamis/engellenmis ekranlarda (cerez
    # bekleme, giris formu, abonelik bloke) st.navigation() HIC
    # cagrilmiyordu -- bu yuzden Streamlit kendi varsayilan sidebar'ina
    # dusuyordu. Bu yardimci, bu ekranlarin HER BIRININ kendi
    # st.stop()'undan hemen once cagrilarak sidebar'i bastiriyor --
    # .run() cagirmiyoruz (zaten hemen ardindan st.stop() var), sadece
    # "bu uygulama kendi navigasyonunu yonetiyor" sinyalini Streamlit'e
    # veriyoruz.
    # NOT: kimlik dogrulanmis (asil nav) yolunda BU FONKSIYON
    # cagrilmiyor -- orada zaten kendi st.navigation() cagrisi var,
    # ayni script calismasinda st.navigation()'i IKI KEZ cagirmanin
    # guvenilir olup olmadigi resmi olarak test edilmedi, bu riski
    # almamak icin path'ler birbirini DISLIYOR (mutually exclusive).
    st.navigation([st.Page(lambda: None, title="Giriş")], position="hidden")


def giris_yap(email: str, sifre: str):
    return supabase.auth.sign_in_with_password({"email": email, "password": sifre})


def giris_hatasi_mesaji(e):
    """26 Aralik 2026: eskiden HER hata "e-posta veya şifre hatalı" diye gosteriliyordu (baglanti hatasi,
    istek siniri dahil). Simdi sadece Supabase gercekten oyle dediginde yaziliyor."""
    kod = getattr(e, "code", None) or ""
    metin = str(e).lower()
    if kod == "invalid_credentials" or "invalid login credentials" in metin:
        return "Giriş başarısız: e-posta veya şifre hatalı."
    if kod == "email_not_confirmed" or "not confirmed" in metin:
        return "E-posta adresin henüz doğrulanmamış. Kayıt sırasında gelen e-postadaki bağlantıya tıkla, sonra giriş yap."
    if kod == "user_banned" or "banned" in metin:
        return "Bu hesap durdurulmuş. İşletme sahibine ya da yöneticiye başvur."
    if kod == "over_request_rate_limit" or "rate limit" in metin:
        return "Kısa sürede çok fazla giriş denemesi yapıldı. Birkaç dakika bekleyip tekrar dene."
    return ("Giriş yapılamadı, ama bu şifrenin yanlış olduğu anlamına gelmiyor: sunucu beklenmeyen bir cevap verdi "
            "ya da ulaşılamadı. Birkaç dakika sonra tekrar dene; sürerse aşağıdaki teknik detayı yöneticiye bildir.")


def sifirlama_hatasi_mesaji(e, kod_onayli):
    """28 Aralik 2026: eskiden her hata "Kod doğrulanamadı: <ingilizce ham hata>" idi; kod dogru olup yeni
    sifre reddedildiginde de oyle yaziyordu."""
    kod = getattr(e, "code", None) or ""
    metin = str(e).lower()
    if type(e).__name__ == "AuthSessionMissingError":
        return "İşlem zaman aşımına uğradı. \"Yeni kod iste\" düğmesiyle baştan başla."
    if kod in ("over_request_rate_limit", "over_email_send_rate_limit") or "rate limit" in metin:
        return "Kısa sürede çok fazla deneme yapıldı. Birkaç dakika bekleyip tekrar dene."
    if not kod_onayli:
        if kod in ("otp_expired", "validation_failed") or "expired" in metin or "invalid" in metin:
            return ("Kod hatalı ya da süresi dolmuş. En son gelen e-postadaki kodu yazdığından emin ol; "
                    "olmazsa \"Yeni kod iste\" düğmesine bas.")
        return "Kod şu anda doğrulanamadı: sunucuya ulaşılamadı ya da beklenmeyen bir cevap geldi. Biraz sonra tekrar dene."
    if kod == "same_password" or "different from the old" in metin:
        neden = "Yeni şifre eskisiyle aynı olamaz. Farklı bir şifre yaz."
    elif kod == "weak_password" or "weak" in metin or "at least" in metin:
        neden = "Şifre yeterince güçlü değil. En az 8 karakter olsun; harf ve rakamı birlikte kullan."
    else:
        neden = "Şifre şu anda değiştirilemedi. Biraz sonra tekrar dene."
    return neden + " Kodun doğrulandı, yeniden girmen gerekmez."


def hesap_olustur(email: str, sifre: str, isletme_adi: str):
    # isletme/kullanici/abonelik satirlari artik veritabani tetikleyicisiyle
    # (05_kullanici_kayit_tetikleyicisi.sql) otomatik olusuyor -- e-posta
    # dogrulamasi bekleniyor olsa bile calisir. Burada sadece isletme adini
    # kullanici metadata'si olarak gonderiyoruz, tetikleyici onu okuyor.
    return supabase.auth.sign_up(
        {
            "email": email,
            "password": sifre,
            "options": {"data": {"isletme_adi": isletme_adi}},
        }
    )


def kayit_hatasi_mesaji(e):
    """16 Ekim 2026 (acik is #10): eskiden her hata "Kayıt başarısız: <ham hata>" olarak gosteriliyordu.
    Bu yaniltici olabiliyordu: ornegin zaman asiminda hesap sunucuda OLUSMUS olabilir (28 Eylul, Emre'nin
    hesabi), ya da Supabase'in kendi e-posta siniri dolmustur. Hata kodu (supabase_auth ErrorCode) ve metnine
    gore kullaniciya ne olduğunu ve ne yapmasi gerektigini soyleyen mesaj doner. Ham hata ayrica
    "Teknik detay" icinde gosterilir."""
    kod = getattr(e, "code", None) or ""
    metin = str(e).lower()
    if kod in ("over_email_send_rate_limit", "over_request_rate_limit") or "rate limit" in metin:
        return ("Şu anda çok fazla kayıt ya da doğrulama e-postası isteği var ve sistemin saatlik sınırı doldu. "
                "Hesabın oluşmamış olabilir. Lütfen bir saat sonra tekrar dene.")
    if kod in ("request_timeout", "hook_timeout", "hook_timeout_after_retry") or "timed out" in metin or "timeout" in metin:
        return ("Sunucu zamanında yanıt vermedi, ama hesabın yine de oluşmuş olabilir. E-postanı (gereksiz/spam "
                "klasörü dahil) kontrol et: doğrulama bağlantısı geldiyse ona tıklayıp giriş yap. Birkaç dakika "
                "içinde gelmezse aynı bilgilerle tekrar kayıt olmayı dene.")
    if kod in ("user_already_exists", "email_exists") or "already registered" in metin or "already exists" in metin:
        return ("Bu e-posta adresiyle zaten bir hesap var. \"Giriş yap\" sekmesinden giriş yapabilir, şifreni "
                "hatırlamıyorsan \"Şifremi unuttum\" ile yenileyebilirsin.")
    if kod == "weak_password" or "password" in metin and ("weak" in metin or "at least" in metin or "characters" in metin):
        return "Şifre yeterince güçlü değil. En az 8 karakter olsun; harf ve rakamı birlikte kullan."
    if kod in ("email_address_invalid", "validation_failed") or "invalid" in metin and "email" in metin:
        return "E-posta adresi geçersiz görünüyor. Yazımını kontrol edip tekrar dene."
    if kod == "email_address_not_authorized":
        return "Bu e-posta adresine şu anda doğrulama e-postası gönderilemiyor. Başka bir adresle dene ya da yöneticiye bildir."
    if kod == "signup_disabled" or "signups not allowed" in metin:
        return "Yeni kayıtlar şu anda kapalı. Yöneticiye bildir."
    if "database error" in metin:
        return ("Hesap kaydedilirken veritabanında bir hata oluştu; bu senin hatan değil. Hesabın oluşmadı. "
                "Lütfen yöneticiye bildir (aşağıdaki teknik detayla birlikte).")
    return "Kayıt tamamlanamadı. Lütfen tekrar dene; sorun sürerse aşağıdaki teknik detayla yöneticiye bildir."


# ---------------------------------------------------------------------
# 1) Oturum yoksa: giris / kayit ekrani goster, geri kalanini render etme
# ---------------------------------------------------------------------

if "oturum" not in st.session_state:
    st.session_state.oturum = None

# --- "Beni hatırla" çerezinden oturumu geri yüklemeyi dene ---
#
# TEKNIK NOT (6 Agustos 2026, ALTINCI DUZELTME -- gorsel flas sorunu):
# extra_streamlit_components.CookieManager arka planda gercek bir
# Streamlit ozel bileseni -- tarayicidaki cerezleri Python'a JS uzerinden
# ASENKRON bir round-trip ile bildiriyor, script'in ILK CALISTIGI ANDA bu
# deger COGU ZAMAN BOS doner. time.sleep() ve zorla st.rerun() (tek
# seferlik ya da dongulu) denendi, ikisi de FONKSIYONEL OLARAK daha kotu
# sonuc verdi -- zorla rerun, bilesenin kendi DOGAL cozunme donguSunu
# tamamlanmadan kesintiye ugratip cerezi hic okutmuyordu.
#
# BESINCI DUZELTME (sadece ILK calistirmada "Yukleniyor" goster, sonra
# dogrudan gercek login/restore mantigina gec) FONKSIYONEL OLARAK
# CALISTI (sifre tekrar istemiyor) ama GORSEL OLARAK hala birden fazla
# ekran art arda flasliyordu -- cunku bilesenin gercek veriyi bildirmesi
# genelde 1 DEGIL, BIRKAC dogal yeniden-calistirma surebiliyor; ilk
# calistirmadan sonrakilerde kod dogrudan (henuz cozulmemis olabilecek)
# gercek login formunu render ediyordu.
#
# ALTINCI DUZELTME: kendi st.rerun()'umuzu YINE eklemeden (bu hala
# yasak -- dogal donguyu bozuyor), "Yukleniyor" gosterme suresini TEK
# calistirmadan SINIRLI SAYIDA (5) dogal calistirmaya genisletiyoruz --
# yani pes etmeden once bilesene birden fazla dogal firsat taniyoruz,
# ama HICBIRINI kendimiz zorlamiyoruz, sadece HAZIR OLANA KADAR gercek
# formu render etmeyi erteliyoruz.
# MOBIL DUZELTMESI (6 Agustos 2026): mobil tarayicilarda "beni hatirla"
# guvenilir calismadigi bildirildi -- muhtemel neden, mobil cihaz/aglarin
# genelde daha yavas olmasi, bilesenin gercek veriyi bildirmesi icin
# yeterli zaman/dogal rerun sayisi olmamasi. Deneme sayisi ve son care
# bekleme suresi arttirildi (masaustunde zaten calisan mekanizmayi
# bozmadan, sadece daha CIMRI davranmayi biraktik).
#
# YEDINCI DUZELTME (12 Agustos 2026 -- Oturum 11, hala TEST EDILMEDI):
# Onceki surumde butce "8 DOGAL RERUN" olarak sayiliyordu -- sure olarak
# degil. Mobilde Streamlit'in websocket baglantisi ekran kilitlenmesi/
# uygulama arka plana atilmasi/ag degisimi gibi nedenlerle sik sik kopup
# yeniden baglanabiliyor, ve bu yeniden baglanmalar da genelde bir rerun
# tetikliyor -- ama bu rerun'lar cerez bileseninin GERCEK VERI tasidigi
# rerun'lar DEGIL, sadece baglanti olaylari. Sonuc: mobilde 8'lik rerun
# butcesi, hicbiri gercek veri getirmeyen "bosa" rerun'larla erkenden
# tukenebiliyor, kod erkenden son careye dusuyor, orada da SADECE BIR
# KEZ 4 saniye bekleyip zorla rerun deniyor -- bu da yetmezse (mobil agda
# round-trip 4 saniyeden uzun surerse) hicbir yedek kalmiyor ve kod
# cerezi "yok" sayip giris ekranini gosteriyor ("her seferinde login
# soruyor" belirtisiyle ortusuyor).
#
# Duzeltme: rerun SAYISI yerine GECEN GERCEK SURE'ye dayali bir butce --
# spurious/baglanti-kaynakli rerun'lar sureyi tuketmiyor, sadece gercek
# zaman tuketiyor, bu yuzden mobildeki fazladan rerun'lardan etkilenmiyor.
# Ayrica son care tek seferden IKI DENEMEYE cikarildi.
CEREZ_BEKLEME_ESIK_SANIYE = 6  # dogal cozunme icin gercek zaman butcesi
CEREZ_SON_CARE_MAX_DENEME = 2  # tek seferlik son care mobilde yetersiz kalabiliyordu

if "cerez_ilk_deneme_zamani" not in st.session_state:
    st.session_state.cerez_ilk_deneme_zamani = None
if "cerez_son_care_sayisi" not in st.session_state:
    st.session_state.cerez_son_care_sayisi = 0

_tum_cerezler = cerezler.get_all() if st.session_state.oturum is None else {}

if st.session_state.oturum is None and not _tum_cerezler:
    if st.session_state.cerez_ilk_deneme_zamani is None:
        st.session_state.cerez_ilk_deneme_zamani = time.time()

    _gecen_sure = time.time() - st.session_state.cerez_ilk_deneme_zamani

    if _gecen_sure < CEREZ_BEKLEME_ESIK_SANIYE:
        st.info("Yükleniyor...")
        _navigasyon_sidebar_gizle()
        st.stop()
    elif st.session_state.cerez_son_care_sayisi < CEREZ_SON_CARE_MAX_DENEME:
        # GUVENLIK AGI: esik sure gecmesine ragmen cerez hala gelmediyse
        # (ör. gercekten hic cerezi olmayan yeni bir kullanici -- ya da
        # mobilde yavas bir round-trip) UZUN bir bekleme sonrasi zorla
        # kontrol ediyoruz. Mobilde tek deneme yetmeyebildigi icin bu
        # artik EN FAZLA IKI KEZ deneniyor.
        st.session_state.cerez_son_care_sayisi += 1
        st.info("Yükleniyor...")
        time.sleep(4)
        st.rerun()

if st.session_state.oturum is None:
    saklanan_sifreli = cerezler.get("refresh_token")
    saklanan_refresh = _coz(saklanan_sifreli) if saklanan_sifreli else None
    if saklanan_refresh:
        try:
            yenilenen = supabase.auth.refresh_session(saklanan_refresh)
            st.session_state.oturum = yenilenen.session
            st.session_state["_giris_turu"] = "hatirla"  # kullanim istatistigi (sql/183)
            st.session_state["_beni_hatirla"] = True  # saatlik yenilemede cerez de guncellensin
            # ONEMLI: Supabase refresh token'lari TEK KULLANIMLIK (rotation) --
            # her basarili yenilemede yeni bir refresh_token doner, eskisi
            # gecersiz olur. Cerezi burada guncellemezsek "beni hatirla"
            # tam olarak BIR KERE calisir, bir sonraki ziyarette eski
            # (artik gecersiz) token cerezde kalir ve yenileme basarisiz olur.
            cerezler.set(
                "refresh_token", _sifrele(yenilenen.session.refresh_token),
                expires_at=datetime.now(timezone.utc) + timedelta(days=BENI_HATIRLA_GUN),
                key="refresh_token_yenile",
            )
            # YUZ OTUZ SEKIZINCI DUZELTME (9 Eylul 2026): Bahri "beni
            # hatirla her seferinde calismiyor" dedi -- DOKUZUNCU
            # DUZELTME'nin (12 Agustos) giris ekranina ekledigi
            # time.sleep(1.5) korumasi, BURADA (oturum YENILEME yolunda)
            # hic yoktu. Teori AYNI: cerez yazma islemi (tarayici
            # bileseni) bitmeden sayfa render'i devam ederse, YENI
            # (rotasyonla gelen) token HIC YAZILMAMIS olabilir -- bir
            # sonraki ziyarette cerezde hala ESKI (Supabase tarafindan
            # zaten gecersiz kilinmis) token kalir, yenileme basarisiz
            # olur, kullanici HER SEFERINDE tekrar giris yapmak zorunda
            # kalir -- tam bildirilen davranis. Ayni koruma buraya da
            # eklendi. DOKUZUNCU DUZELTME'deki gibi bu da dogrulanamadi --
            # Bahri bir kac gun sonra "beni hatirla yine calismadi" dedi,
            # cerez tarayicida HIC YOKTU (didik didik arandi, "refresh_
            # token" adinda bir satir bulunamadi) -- yani sorun OKUMADA
            # degil, YAZMANIN kendisinde. YUZ KIRK BIRINCI DUZELTME (9
            # Eylul 2026): Bu DOSYANIN KENDI belgeledigi kanit (asagidaki
            # "Beni hatırla çerezinden oturumu geri yukle" bolumu) ayni
            # bilesenin OKUMA tarafinin guvenilir olmasi icin 6-14 saniyeye
            # kadar bekleme/tekrar deneme gerektirdigini gosteriyor -- 1.5
            # saniyelik bir YAZMA beklemesi, ayni bilesen icin muhtemelen
            # COK KISA. Sure, bu dosyanin kendi kanitladigi olcege
            # cekildi (5 saniye). HALA REVERSE-TEST EDILMEDI.
            time.sleep(5)
        except Exception:
            # refresh token geçersiz/süresi dolmuş -- sessizce temizleyip
            # normal giriş ekranına düş
            cerezler.delete("refresh_token", key="refresh_token_sil_gecersiz")

if st.session_state.oturum is None:
    sidebar_logo_goster(animasyonlu=False)
    _, giris_sutunu, _ = st.columns([1, 1.3, 1])
    with giris_sutunu:
        st.title("Menü Mühendisliği")
        st.caption("Reçete maliyeti ve kâr marjını tek yerden yönet.")

        sekme_giris, sekme_kayit, sekme_sifre_sifirla = st.tabs(
            ["Giriş yap", "Hesap oluştur", "Şifremi unuttum"]
        )

        # 26 Aralik 2026 DUZELTME (Bahri dogru sifreyle giremedi): alanlar form DISINDAYKEN Streamlit bir
        # text_input'un degerini ancak alandan cikilinca (blur) sunucuya gonderir. Tarayicinin (Edge/Chrome)
        # otomatik doldurdugu alanda blur olmaz -> sunucuya BOS gidiyor, ekranda dolu gorunuyordu ve hata
        # "sifre hatali" diye cikiyordu. st.form icinde her degisiklik kaydedilir ve gonderimde hepsi birlikte
        # gider; Enter ile giris de calisir. Bu alanlari form disina CIKARMA.
        with sekme_giris:
            with st.form("giris_formu", border=False):
                email = st.text_input("E-posta", key="giris_email", autocomplete="username")
                sifre = st.text_input("Şifre", type="password", key="giris_sifre", autocomplete="current-password")
                beni_hatirla = st.checkbox("Beni hatırla", value=True, key="beni_hatirla")
                giris_gonderildi = st.form_submit_button("Giriş yap", type="primary")
            email = (email or "").strip()
            if giris_gonderildi and not (email and sifre):
                st.warning(
                    "E-posta ya da şifre uygulamaya boş ulaştı. Alanları tarayıcı doldurduysa ikisini de silip "
                    "elle yaz, sonra tekrar dene."
                )
            elif giris_gonderildi:
                try:
                    sonuc = giris_yap(email, sifre)
                    st.session_state.oturum = sonuc.session
                    st.session_state["_giris_turu"] = "sifre"  # kullanim istatistigi (sql/183)
                    st.session_state["_beni_hatirla"] = bool(beni_hatirla)
                    st.session_state.pop("_giris_kaydedildi", None)
                    st.success("Giriş başarılı, uygulama açılıyor...")
                    if beni_hatirla:
                        cerezler.set(
                            "refresh_token", _sifrele(sonuc.session.refresh_token),
                            expires_at=datetime.now(timezone.utc) + timedelta(days=BENI_HATIRLA_GUN),
                            key="refresh_token_yeni_giris",
                        )
                        # DOKUZUNCU DUZELTME (12 Agustos 2026 -- Oturum 11,
                        # kullanici hem masaustunde hem mobilde "beni hatirla"
                        # hala calismiyor dedi -- bu ONCEKI (okuma tarafi)
                        # duzeltmemin ISE YARAMADIGINI gosteriyor, yani sorun
                        # muhtemelen okumada degil, cerezin HIC YAZILMAMASINDA.
                        # .set() cagrisindan hemen sonra KENDI st.rerun()'umuzu
                        # tetiklemek, tipki okuma tarafinda daha once ogrendigimiz
                        # gibi, bilesenin cerezi tarayicida GERCEKTEN yazma isini
                        # bitirmeden kesintiye ugratabilir -- yani cerez hic
                        # yazilmamis olabilir. Zorla rerun'dan once kisa bir
                        # bekleme ekleyip bilesene bu isi bitirmesi icin firsat
                        # taniyoruz. YUZ KIRK BIRINCI DUZELTME (9 Eylul 2026):
                        # 1.5 saniye YETERSIZ CIKTI -- Bahri "cerez tarayicida
                        # hic yok" dedi (didik didik arandi, dogrulandi). Bu
                        # dosyanin KENDI OKUMA tarafi ayni bilesenin guvenilir
                        # olmasi icin 6-14 saniyeye kadar bekleme gerektirdigini
                        # kanitliyor -- sure o olcege cekildi.
                        time.sleep(5)
                    # YUZ KIRK IKINCI DUZELTME (9 Eylul 2026, ayni gun):
                    # Bahri'nin talebiyle DAHA KOKTEN bir degisiklik --
                    # asagida ZORLA cagirdigimiz kendi st.rerun()'umuz
                    # KALDIRILDI. Gerekce: st.button(...) tiklamasi zaten
                    # Streamlit'in KENDI DOGAL rerun'unu tetikler (bu script
                    # bitince). Kendi st.rerun()'umuzu EKSTRA cagirmak,
                    # cerez bilesenin bu calismanin NORMAL render/flush
                    # dongusunu TAMAMLAMASINA firsat vermeden yeni bir
                    # calismaya zorluyor olabilir -- yani sorun "ne kadar
                    # beklendigi" degil "zorla rerun'un mevcut calismayi
                    # YARIDA KESMESI" olabilir. st.rerun()'u kaldirip
                    # script'in bu calismayi DOGAL SEKILDE bitirmesine
                    # (digeri sekme icerikleri render edilse bile zararsiz)
                    # izin veriyoruz -- gecis, butonun kendi dogal
                    # rerun'uyla bir sonraki calismada zaten olacak.
                except Exception as e:
                    # ON ALTINCI DUZELTME (12 Agustos 2026, Oturum 11):
                    # bu blok her turlu exception'i (yanlis sifre, ag
                    # hatasi, Supabase API hatasi, RATE LIMIT, vb.) AYNI
                    # "e-posta veya sifre hatali" mesajiyla gosteriyordu --
                    # bu, Bahri'nin KENDI hesabinda basarisiz giris
                    # denemesinde GERCEK nedeni gizleyebilir. Simdi asagida
                    # gercek exception detayi da gosteriliyor (destek icin).
                    st.error(giris_hatasi_mesaji(e))
                    with st.expander("Teknik detay (destek için)"):
                        st.code(f"{type(e).__name__}: {e}")

        with sekme_kayit:
            with st.form("kayit_formu", border=False):
                yeni_email = st.text_input("E-posta", key="kayit_email", autocomplete="email")
                yeni_sifre = st.text_input(
                    "Şifre (en az 8 karakter)", type="password", key="kayit_sifre", autocomplete="new-password"
                )
                isletme_adi = st.text_input("İşletme adı", key="kayit_isletme", autocomplete="organization")
                kayit_gonderildi = st.form_submit_button("Hesap oluştur", type="primary")
            if kayit_gonderildi:
                yeni_email = (yeni_email or "").strip()
                if not (yeni_email and yeni_sifre and isletme_adi.strip()):
                    st.warning("Lütfen tüm alanları doldur.")
                elif "@" not in yeni_email or "." not in yeni_email.split("@")[-1]:
                    st.warning("E-posta adresi geçersiz görünüyor. Yazımını kontrol et.")
                elif len(yeni_sifre) < 8:
                    st.warning("Şifre en az 8 karakter olmalı.")
                else:
                    try:
                        _kayit = hesap_olustur(yeni_email, yeni_sifre, isletme_adi.strip())
                        _kayit_kullanici = getattr(_kayit, "user", None)
                        # Supabase, e-postasi zaten DOGRULANMIS bir hesapla tekrar kayit olunursa hata vermez;
                        # sahte bir kullanici doner ve kimlik (identities) listesi bos olur. Bu durumda
                        # "hesabin olusturuldu" demek yaniltici olurdu.
                        if _kayit_kullanici is not None and getattr(_kayit_kullanici, "identities", None) == []:
                            st.warning(
                                "Bu e-posta adresiyle zaten bir hesap var. \"Giriş yap\" sekmesinden giriş "
                                "yapabilir, şifreni hatırlamıyorsan \"Şifremi unuttum\" ile yenileyebilirsin."
                            )
                        else:
                            st.success(
                                "Hesabın oluşturuldu. E-postana gelen doğrulama bağlantısına tıklayıp giriş yap. "
                                "E-posta birkaç dakika içinde gelmezse gereksiz/spam klasörüne de bak."
                            )
                    except Exception as e:
                        st.error(kayit_hatasi_mesaji(e))
                        with st.expander("Teknik detay (destek için)"):
                            st.code(f"{type(e).__name__}: {getattr(e, 'code', '') or ''} {e}")

        # ON YEDINCI DUZELTME (13 Agustos 2026, Oturum 11 -- Bahri'nin
        # kendi hesabinda yasadigi kilitlenme sonrasi acilen eklendi):
        # "Sifremi unuttum" akisi HIC YOKTU -- tek cikis yolu Supabase
        # Dashboard'a girip SQL ile sifreyi elle degistirmekti. Ayrica
        # Supabase'in varsayilan "sifirlama BAGLANTISI" akisi bu proje
        # icin İKİ SEBEPTEN kirilgan: (1) Site URL ayari su an localhost'a
        # ayarli, baglanti kirik cikar (Bahri'nin yasadigi durum); (2)
        # baglanti tarayicida acildiginda Supabase, token'i URL'nin
        # FRAGMENT kismina (#access_token=...) koyar -- bu kisim
        # TARAYICIDAN SUNUCUYA HIC GONDERILMEZ, yani Streamlit (sunucu
        # tarafinda calisan bir uygulama) bunu OKUYAMAZ bile, ozel bir
        # JS koprusu gerekir.
        #
        # Bunun yerine, Supabase'in AYNI E-POSTADA gonderdigi KODU
        # (email sablonundaki {{ .Token }}) kullaniciya elle
        # girdirip dogrudan supabase.auth.verify_otp(type="recovery")
        # ile dogruluyoruz -- bu, link/redirect/fragment sorunlarinin
        # HICBIRINE takilmiyor (resmi, dokumante edilmis bir Supabase
        # akisi -- bkz. supabase.com/docs/guides/auth/auth-email-passwordless
        # ve Python referansindaki verify_otp). Site URL duzeltilmemis
        # olsa BILE bu akis calisir.
        with sekme_sifre_sifirla:
            if not st.session_state.get("sifirlama_asama"):
                st.session_state.sifirlama_asama = "eposta_gir"

            if st.session_state.sifirlama_asama == "eposta_gir":
                st.caption(
                    "E-postana bir kod göndereceğiz; o kodu bir sonraki adımda gireceksin."
                )
                with st.form("sifirlama_eposta_formu", border=False):
                    sifirlama_eposta = st.text_input("E-posta", key="sifirlama_eposta_girisi", autocomplete="email")
                    kod_gonderildi = st.form_submit_button("Kod gönder")
                if kod_gonderildi:
                    if not sifirlama_eposta.strip():
                        st.warning("E-posta gir.")
                    else:
                        _baglanti_hatasi = None
                        try:
                            supabase.auth.reset_password_for_email(sifirlama_eposta.strip())
                        except Exception as e:
                            # Supabase'ten gelen cevaplar (gonderim siniri vb.) kullaniciya AYRICA soylenmez:
                            # "bu e-posta kayitli mi" bilgisi sizabilir; bir sonraki ekran bu olasiliklari
                            # zaten genel olarak anlatiyor. Loga e-postasiz yazilir. Sunucuya hic
                            # ulasilamadiysa (26 Aralik 2026'ya kadar bu da "gönderildi" diye gorunuyordu) soylenir.
                            print(f"[sifre_sifirlama] {type(e).__name__} {getattr(e, 'code', '') or ''}", flush=True)
                            if not getattr(e, "code", None):
                                _baglanti_hatasi = e
                        if _baglanti_hatasi is not None:
                            st.error("Sunucuya ulaşılamadı, kod gönderilmedi. Birkaç dakika sonra tekrar dene.")
                        else:
                            st.session_state.sifirlama_eposta = sifirlama_eposta.strip()
                            st.session_state.sifirlama_asama = "kod_gir"
                            st.session_state["_sifirlama_kod_onayli"] = False
                            st.rerun()

            elif st.session_state.sifirlama_asama == "kod_gir":
                st.info(
                    f"{st.session_state.sifirlama_eposta} için kod istendi. Bu adres kayıtlıysa kod birkaç dakika "
                    "içinde gelir; spam klasörüne de bak. Gelmezse kısa sürede çok fazla kod istenmiş olabilir: "
                    "tekrar tekrar isteme, bir saat sonra yeniden dene."
                )
                with st.form("sifirlama_kod_formu", border=False):
                    kod = st.text_input("E-postadaki kod", key="sifirlama_kod", autocomplete="one-time-code")
                    sifirlama_yeni_sifre = st.text_input(
                        "Yeni şifre (en az 8 karakter)", type="password", key="sifirlama_yeni_sifre",
                        autocomplete="new-password",
                    )
                    sifirlama_yeni_sifre_tekrar = st.text_input(
                        "Yeni şifre (tekrar)", type="password", key="sifirlama_yeni_sifre_tekrar",
                        autocomplete="new-password",
                    )
                    sifre_sifirla_gonderildi = st.form_submit_button("Şifreyi sıfırla", type="primary")
                c1, c2 = st.columns([2, 1])
                with c1:
                    if sifre_sifirla_gonderildi:
                        # Kod uzunlugu Supabase ayarindan gelir (su an 8 hane), burada sabit sayi YAZILMAZ.
                        kod = "".join(c for c in kod if c.isdigit())
                        # Kod tek kullanimlik: dogrulandiktan sonra sifre reddedilirse (ornegin eskisiyle ayni)
                        # ikinci denemede kod tekrar SORULMAZ, yalnizca yeni sifre gonderilir.
                        _kod_onayli = st.session_state.get("_sifirlama_kod_onayli", False)
                        if not kod and not _kod_onayli:
                            st.warning("E-postadaki kodu gir.")
                        elif len(sifirlama_yeni_sifre) < 8:
                            st.warning("Şifre en az 8 karakter olmalı.")
                        elif sifirlama_yeni_sifre != sifirlama_yeni_sifre_tekrar:
                            st.warning("Şifreler eşleşmiyor.")
                        else:
                            try:
                                if not _kod_onayli:
                                    supabase.auth.verify_otp({
                                        "email": st.session_state.sifirlama_eposta,
                                        "token": kod,
                                        "type": "recovery",
                                    })
                                    st.session_state["_sifirlama_kod_onayli"] = True
                                supabase.auth.update_user({"password": sifirlama_yeni_sifre})
                                supabase.auth.sign_out()
                                st.session_state.sifirlama_asama = None
                                st.session_state.sifirlama_eposta = None
                                st.session_state["_sifirlama_kod_onayli"] = False
                                st.success(
                                    "Şifren değiştirildi. Şimdi \"Giriş yap\" "
                                    "sekmesinden yeni şifrenle giriş yapabilirsin."
                                )
                            except Exception as e:
                                if type(e).__name__ == "AuthSessionMissingError":
                                    st.session_state["_sifirlama_kod_onayli"] = False
                                st.error(sifirlama_hatasi_mesaji(e, st.session_state.get("_sifirlama_kod_onayli", False)))
                                with st.expander("Teknik detay (destek için)"):
                                    st.code(f"{type(e).__name__}: {getattr(e, 'code', '') or ''} {e}")
                with c2:
                    if st.button("Yeni kod iste"):
                        st.session_state.sifirlama_asama = "eposta_gir"
                        st.rerun()

    # 26 Aralik 2026 DUZELTME: basarili giristen sonra uygulamaya gecisi cerez bileseninin kendi rerun'una
    # birakmistik (YUZ KIRK IKINCI DUZELTME). "Beni hatırla" isaretsizken cerez yazilmadigi icin o rerun hic
    # gelmiyor, oturum acildigi halde ekran giris sayfasinda kaliyordu. Bu calisma yine DOGAL SEKILDE bitiyor
    # (cerez yazimi yarida kesilmiyor), ardindan kucuk bir zamanlayici sayfayi bir kez yeniliyor.
    if st.session_state.oturum is not None:
        st.session_state["_giris_gecis_sayaci"] = 0

        @st.fragment(run_every=1)
        def _giristen_uygulamaya_gec():
            st.session_state["_giris_gecis_sayaci"] = st.session_state.get("_giris_gecis_sayaci", 0) + 1
            if st.session_state["_giris_gecis_sayaci"] >= 2:
                st.rerun()

        _giristen_uygulamaya_gec()

    _navigasyon_sidebar_gizle()
    st.stop()

# ---------------------------------------------------------------------
# 2) Oturum var: kullaniciyi isletmeye baglayip abonelik durumunu kontrol et
# ---------------------------------------------------------------------

# YUZ YIRMI BIRINCI DUZELTME (5 Eylul 2026): Bahri gercek bir cokme
# yasadi -- supabase_auth.errors.AuthApiError, set_session() cagrisinda,
# hic yakalanmadan TUM uygulamayi cokertiyordu. Kok sebep: Supabase
# refresh token'lari TEK KULLANIMLIK (rotation) -- st.session_state.oturum
# icindeki refresh_token, BASKA bir yerde (ör. "beni hatirla" cerez
# yenilemesi, ya da Supabase'in kendi arka plan yenilemesi) ZATEN
# kullanilip DEGISTIRILMISSE, burada AYNI (artik gecersiz) token ile
# tekrar set_session cagirmak basarisiz oluyordu. Cozum: ayni "sessizce
# temizleyip giris ekranina don" korumasi (cerez-tabanli yenileme icin
# zaten mevcuttu, satir ~221 civari) BURAYA da eklendi.
# YUZ ... DUZELTME (12 Ekim 2026, "Beni hatirla" kok nedeni -- bkz. db.py
# get_supabase): kutuphanenin arka plan yenilemesi kapatildi. Erisim token'inin
# suresi dolmak uzereyse (2 dk kala) yenilemeyi BURADA biz yapiyoruz ve yeni
# refresh token'i hem oturuma hem -- "Beni hatirla" aciksa -- cereze yaziyoruz.
# Boylece cerezdeki token her zaman GECERLI olan son token oluyor.
try:
    _oturum_simdiki = st.session_state.oturum
    if (_oturum_simdiki.expires_at or 0) - time.time() < 120:
        _yeni_oturum = supabase.auth.refresh_session(_oturum_simdiki.refresh_token).session
        st.session_state.oturum = _yeni_oturum
        if st.session_state.get("_beni_hatirla"):
            cerezler.set(
                "refresh_token", _sifrele(_yeni_oturum.refresh_token),
                expires_at=datetime.now(timezone.utc) + timedelta(days=BENI_HATIRLA_GUN),
                key="refresh_token_suresi_dolan_yenile",
            )
            time.sleep(5)  # cerez yazimi tamamlanmadan calisma bitmesin (bkz. yukaridaki yenileme yolu)
    supabase.auth.set_session(
        st.session_state.oturum.access_token, st.session_state.oturum.refresh_token
    )
except Exception:
    st.session_state.oturum = None
    try:
        cerezler.delete("refresh_token", key="refresh_token_sil_set_session_hata")
    except Exception:
        pass
    st.rerun()

kullanici = supabase_ile_dene(lambda: supabase.auth.get_user())
st.session_state["_kullanici_eposta"] = kullanici.user.email

kullanici_kaydi = supabase_ile_dene(
    lambda: (
        supabase.table("kullanicilar")
        .select("isletme_id, rol")
        .eq("id", kullanici.user.id)
        .single()
        .execute()
    )
)
# YUZ ... DUZELTME (28 Eylul 2026, Menu Muhendisi 9): Isletme / Sube / Personel
# modeli (sql/182). kullanicilar.isletme_id artik ANA isletmedir (abonelik orada).
# Calisilan isletme (ana isletme ya da bir sube) veritabanindaki auth_isletme_id()
# fonksiyonundan okunur -- butun RLS politikalari da ayni fonksiyona bakar, bu
# yuzden session_state.isletme_id ile veritabani her zaman ayni isletmeyi gosterir.
ana_isletme_id = kullanici_kaydi.data["isletme_id"]
kullanici_rolu = kullanici_kaydi.data["rol"]
personel_mi = kullanici_rolu == "personel"

try:
    erisilebilir_isletmeler = supabase_ile_dene(
        lambda: supabase.rpc("erisilebilir_isletmeler").execute()
    ).data or []
    isletme_id = supabase_ile_dene(lambda: supabase.rpc("auth_isletme_id").execute()).data
except Exception:
    # 182 henuz calistirilmadiysa eski davranis: tek isletme
    erisilebilir_isletmeler = []
    isletme_id = ana_isletme_id

if personel_mi and not isletme_id:
    sidebar_logo_goster(animasyonlu=False)
    st.warning(
        "Hesabına henüz bir şube yetkisi tanımlanmamış ya da hesabın durdurulmuş. "
        "İşletme sahibiyle görüşebilirsin."
    )
    if st.button("Çıkış yap"):
        olay_kaydet(supabase, "cikis")
        st.session_state.pop("_giris_kaydedildi", None)
        supabase.auth.sign_out()
        st.session_state.oturum = None
        cerezler.delete("refresh_token", key="refresh_token_cikis_personel")
        st.rerun()
    _navigasyon_sidebar_gizle()
    st.stop()

abonelik_sonuc = supabase_ile_dene(
    lambda: (
        supabase.table("isletme_aktif_abonelik")
        .select("*")
        .eq("isletme_id", ana_isletme_id)
        .execute()
    )
)
abonelik_verisi = abonelik_sonuc.data[0] if abonelik_sonuc.data else None

if abonelik_verisi is None or abonelik_verisi["durum"] in ("suresi_doldu", "iptal_edildi"):
    sidebar_logo_goster(animasyonlu=False)
    st.warning("Aboneliğin bulunmuyor ya da sona ermiş.")
    st.link_button("Plan seç ve devam et", url="https://ORNEK-ODEME-SAYFASI-LINKI")
    if st.button("Çıkış yap"):
        olay_kaydet(supabase, "cikis")
        st.session_state.pop("_giris_kaydedildi", None)
        supabase.auth.sign_out()
        st.session_state.oturum = None
        cerezler.delete("refresh_token", key="refresh_token_cikis_abonelik")
        st.rerun()
    _navigasyon_sidebar_gizle()
    st.stop()

if abonelik_verisi["durum"] == "odeme_gecikti":
    st.warning("Son ödemen alınamadı. Kesintisiz erişim için ödeme yöntemini güncelle.")

# ADMIN TESPITI -- 6 Agustos 2026, kullanicinin acik talebi: admin
# SADECE Bahri'nin kendi hesabina ozgu, HARDCODE edilmis bir e-posta
# kontrolu -- kullanicilar.rol gibi genel bir alan KULLANILMIYOR, cunku
# 'rol' zaten 'sahip' degerini tasiyor ve bu "BU ISLETMENIN sahibi"
# anlamina geliyor -- ileride HER musteri kendi isletmesinde 'sahip'
# rolune sahip olacak. Platform genelinde TEK admin olmasi icin bu
# ayrimin rol alanindan tamamen BAGIMSIZ tutulmasi sart.
# YUZ ... DUZELTME (28 Eylul 2026, Menu Muhendisi 9): admin listesi artik
# TEK yerde, veritabanindaki public.auth_admin_mi() fonksiyonunda (sql/177).
# Bahri'nin kurali: admin SADECE Bahri; ileride YALNIZCA Emre ve Gizem
# eklenebilir, baska hicbir abone asla. Listeyi degistirmek icin yeni bir
# migration gerekir; uygulamadan degistirilemez. Fonksiyon cagrilamazsa
# (ag hatasi, 177 calismamis) guvenli taraf: admin DEGIL.
try:
    st.session_state.admin_mi = bool(supabase.rpc("auth_admin_mi").execute().data)
except Exception:
    st.session_state.admin_mi = False

# YENI ABONELIK DURUMU -- 6 Agustos 2026: "deneme" kavrami tamamen
# kaldirildi (bkz. 41_deneme_plani_kaldir.sql). Yeni akis: kullanici
# parayi oder -> durum='odeme_alindi_onay_bekliyor' olur -> admin
# onaylayinca durum='aktif' olur. Admin bu bekleme durumundan MUAF --
# her zaman tam erisimi var. Herkes icin: sayfaya girebilir (tamamen
# engellenmiyor, suresi_doldu/iptal_edildi'den FARKLI olarak), ama
# Yillik Menu/Recete Uretimi/Ozel Menu Uretimi/Tarif Kutuphanesi
# sayfalarinda SADECE ONIZLEME yapabilir -- o 4 sayfadaki HER etkilesimli
# widget'a disabled=st.session_state.salt_okunur veriliyor.
st.session_state.odeme_onay_bekleniyor = (
    abonelik_verisi["durum"] == "odeme_alindi_onay_bekliyor" and not st.session_state.admin_mi
)
st.session_state.salt_okunur = st.session_state.odeme_onay_bekleniyor
if st.session_state.salt_okunur:
    st.info(
        "Ödemen alındı, teşekkürler! Hesabın admin onayı bekliyor — onaylanana "
        "kadar sayfaları görüntüleyebilirsin ama işlem yapamazsın."
    )

# UCUNCU KADEME -- 6 Agustos 2026: hic odeme yapmamis (yeni kayit olmus)
# kullanici. Bu durumda Yillik Menu/Recete Uretimi/Ozel Menu Uretimi/
# Tarif Kutuphanesi sayfalari NAVIGASYONDA BILE GORUNMUYOR (salt_okunur'dan
# FARKLI -- o sayfalar gorunur ama etkilesimsiz; burada sayfalarin
# kendisi navigasyon listesine hic eklenmiyor, asagida st.navigation
# olusturulurken kullaniliyor).
st.session_state.odeme_bekleniyor = (
    abonelik_verisi["durum"] == "odeme_bekleniyor" and not st.session_state.admin_mi
)

# Diger sayfalarin okuyacagi ortak oturum bilgisi
st.session_state.isletme_id = isletme_id
st.session_state.ana_isletme_id = ana_isletme_id
st.session_state.erisilebilir_isletmeler = erisilebilir_isletmeler
st.session_state.rol = kullanici_rolu
st.session_state.personel_mi = personel_mi
st.session_state.patron_mu = kullanici_rolu == "sahip"
# Yetkiler: patron her seyin en ust seviyesi; personel aktif subedeki yetki seti.
if personel_mi:
    try:
        _yetki_verisi = supabase.rpc("aktif_yetkilerim").execute().data or {}
    except Exception:
        _yetki_verisi = {}
    st.session_state.yetkiler = {k: v for k, v in _yetki_verisi.items() if not k.startswith("_")}
else:
    st.session_state.yetkiler = tam_yetkiler()
# Onbellek imzasi: st.cache_data sonuclari kullanici + aktif isletme basina ayrilsin
# (yetkisi farkli iki kisi ayni isletmede birbirinin onbellege alinmis verisini gormesin).
st.session_state.onbellek_imzasi = f"{kullanici.user.id}|{isletme_id}"
st.session_state.plan_kodu = abonelik_verisi["plan_kodu"]
st.session_state.plan_adi = abonelik_verisi.get("plan_adi")
st.session_state.ozellikler = abonelik_verisi["ozellikler"] or {}
st.session_state.recete_limiti = abonelik_verisi["recete_limiti"]
st.session_state.sube_limiti = abonelik_verisi["sube_limiti"]

# EVDEKILERLE MENU (13 Ekim 2026, sql/194): hizmet isletme duzeyinde acilir/kapanir,
# karari sahip verir. NULL = henuz sorulmadi (Ana Sayfa'da bir kez sorulur).
# 194 calistirilmadiysa ya da okunamazsa hizmet kapali sayilir.
try:
    if personel_mi:
        # Personel ana isletmenin satirini okuyamayabilir (sadece calistigi subeleri gorur): sql/196 fonksiyonu.
        st.session_state.ev_menu_hizmeti = bool(supabase.rpc("ev_menu_hizmeti_acik").execute().data)
    else:
        st.session_state.ev_menu_hizmeti = (
            supabase.table("isletmeler").select("ev_menu_hizmeti").eq("id", ana_isletme_id).single().execute()
        ).data.get("ev_menu_hizmeti")
except Exception:
    st.session_state.ev_menu_hizmeti = False

def kontrol_paneli_sayfasi():
    # NOT (12 Agustos 2026, Oturum 11): logo artik burada cagrilmiyor --
    # ozel menu satirinin icine tasindi (asagida, sayfa gezinmesi bolumu).

    # -------------------------------------------------------------
    # Bu fonksiyon artik bir "kontrol paneli" degil, gercekte bir
    # TANITIM/ONBOARDING sayfasi -- 5 Agustos 2026'da acilir menuler
    # (st.expander) kaldirilip asagi-kaydirmali, gorsel destekli bir
    # duzene cevrildi. Her bolumdeki st.image() cagrisi assets/
    # klasorunde bir dosya bekliyor -- o dosyalar HENUZ orada degil,
    # gercek uygulama ekran goruntuleriyle doldurulmasi gerekiyor (bkz.
    # PROJE_NOTLARI.md'deki liste: hangi sayfanin ekran goruntusunun
    # hangi dosya adiyla kaydedilmesi gerektigi). Dosya yoksa
    # st.image() hata FIRLATIR -- bu yuzden asagida once dosyanin var
    # olup olmadigini kontrol eden kucuk bir yardimci kullaniliyor;
    # dosya henuz yoksa gorsel yerine sessizce bos birakiyor (sayfa
    # kirilmiyor, sadece o gorsel eksik kaliyor).
    # -------------------------------------------------------------
    import os

    def _gorsel_varsa_goster(dosya_adi, *args, **kwargs):
        yol = f"assets/{dosya_adi}"
        if os.path.exists(yol):
            st.image(yol, *args, **kwargs)
        else:
            st.caption(f"(Görsel henüz eklenmedi: assets/{dosya_adi})")

    def _video_varsa_goster(dosya_adi):
        # IKINCI DUZELTME (6 Agustos 2026, mobil sorunu): base64 data-URI
        # hilesi masaustunde calisiyordu ama MOBILDE video hic
        # gorunmuyordu -- muhtemelen mobil tarayicilarin gomulu (data-URI)
        # video kaynaklarina koydugu boyut/uyumluluk kisitlarina takiliyordu
        # (bu video base64'te ~3.6 MB). st.video()'nun artik NATIVE
        # autoplay/loop/muted parametreleri var (eskiden yoktu, sonradan
        # eklenmis) -- Streamlit'in kendi (st.logo() ile ayni turden)
        # duzgun medya sunum mekanizmasini kullaniyor, data-URI degil.
        # BEDEL: native versiyon bazi tarayicilarda kontrol cubugunu
        # gosterebilir (eski hackte hic yoktu) -- islevsellik icin bu
        # kabul edildi.
        yol = f"assets/{dosya_adi}"
        if not os.path.exists(yol):
            st.caption(f"(Video henüz eklenmedi: assets/{dosya_adi})")
            return
        with open(yol, "rb") as f:
            st.video(f.read(), format="video/mp4", autoplay=True, loop=True, muted=True)

    # EVDEKILERLE MENU (13 Ekim 2026): aboneligi aktif sahibe hizmeti bir kez sor.
    if (
        st.session_state.get("patron_mu")
        and st.session_state.get("ev_menu_hizmeti") is None
        and not st.session_state.get("odeme_bekleniyor")
        and not st.session_state.get("salt_okunur")
    ):
        with st.container(border=True):
            st.markdown("**Yeni hizmet: Evdekilerle Menü**")
            st.write(
                "Evdeki malzemeleri ve miktarlarını girersin; sistem bunları önce kullanan bir "
                "haftalık menü kurar ve eksikler için kısa bir alışveriş listesi verir. "
                "Kullanmak ister misin? Kararını sonra Abonelik sayfasından değiştirebilirsin."
            )
            _e1, _e2, _ = st.columns([1, 1, 4])
            for _kolon, _deger, _etiket in ((_e1, True, "Evet, açılsın"), (_e2, False, "Hayır")):
                if _kolon.button(_etiket, key=f"ev_menu_soru_{_deger}", type="primary" if _deger else "secondary"):
                    _sonuc = (
                        supabase.table("isletmeler").update({"ev_menu_hizmeti": _deger})
                        .eq("id", st.session_state.ana_isletme_id).execute()
                    )
                    if _sonuc.data:
                        st.session_state.ev_menu_hizmeti = _deger
                        st.rerun()
                    else:
                        st.error("Kaydedilemedi (veritabanı güncellemeyi reddetti).")

    st.title("Menü Mühendisi'ne Hoş Geldin")
    st.write(
        "Bu sayfa uygulamanın bölümlerini ve her bölümde işlerin hangi sırayla yapıldığını özetler. "
        "İstediğin an üst menüden doğrudan çalışmaya başlayabilirsin. Çıkış yapmak için üst menüdeki "
        "**Abonelik** sayfasının en altındaki \"Çıkış yap\" düğmesini kullan."
    )

    _tarif_sayisi, _malzeme_sayisi = _ana_sayfa_kutuphane_sayilari()

    _video_varsa_goster("tanitim_video.mp4")

    # 15 Ekim 2026: ilk kez kullanan icin sayfalar arasi siralama (Bahri: prosedurleri ozetle).
    st.subheader("İlk kez kullanıyorsan")
    st.markdown(
        "1. **Abonelik:** İşletme bilgilerini (ad, kısaltma) gir. Elektrik, doğalgaz ve personel saat "
        "ücretini kendi rakamlarınla düzelt. Kaç kişiye yemek çıkardığını porsiyon profili olarak tanımla; "
        "istersen profile besin hedefi ekle.\n"
        "2. **Tarif Kütüphanesi:** Hazır tariflere, besin değerlerine ve maliyetlerine göz at.\n"
        "3. **Aylık Menü:** Bölgeyi, beslenme tarzını, ayı ve porsiyon profilini seçip menünü üret. "
        "Sonra kaydet, PDF'ini al, sarf listesini çıkar.\n"
        "4. **Reçete Üretimi:** Kendi yemeklerin için reçete oluştur, gerçek maliyetini gör ve satışa aç. "
        "Bu reçeteleri Aylık Menü'ye de katabilirsin.\n"
        "5. **Evdekilerle Menü** (hizmet açıksa): Evdeki malzemelerle günlük ya da haftalık menü kur, "
        "alışveriş listesini al."
    )
    st.caption(
        "Personel hesabıyla giriş yaptıysan yalnızca yetkin olan sayfaları ve bölümleri görürsün. "
        "Birden fazla işletmen ya da şuben varsa hangisinde çalıştığını sayfanın üstündeki seçiciden "
        "değiştirirsin."
    )

    st.divider()

    # ---- 0) Bu Uygulamanın Amacı ----
    st.header("Bu Uygulamanın Amacı")
    st.write(
        "Menü Mühendisi; ticari işletmelerin, okul kantinlerinin, hastane "
        "mutfaklarının, kurumsal yemekhanelerin ve benzeri kurum/kuruluşların "
        "**bölgesel tarifleri ve mevsimlik ürünleri gözeterek** haftalık, "
        "aylık, mevsimlik ve yıllık menülerini hazırlaması için kuruldu."
    )

    st.markdown(
        """
<svg width="100%" viewBox="0 0 680 116" role="img">
<title>Bölgesel ve mevsimlik tariflerden doğru kitleye ulaşan menü üretim süreci</title>
<defs><marker id="ok1" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M2 1L8 5L2 9" fill="none" stroke="#888780" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></marker></defs>
<rect x="48" y="40" width="101" height="56" rx="8" fill="#FAECE7" stroke="#993C1D" stroke-width="0.5"/>
<text x="98" y="58" text-anchor="middle" dominant-baseline="central" font-size="14" font-weight="500" fill="#712B13">7 bölge</text>
<text x="98" y="78" text-anchor="middle" dominant-baseline="central" font-size="12" fill="#993C1D">+ mevsimlik</text>
<rect x="179" y="40" width="122" height="56" rx="8" fill="#F1EFE8" stroke="#5F5E5A" stroke-width="0.5"/>
<text x="240" y="58" text-anchor="middle" dominant-baseline="central" font-size="14" font-weight="500" fill="#444441">Menü üretimi</text>
<text x="240" y="78" text-anchor="middle" dominant-baseline="central" font-size="12" fill="#5F5E5A">Anayasa kuralı</text>
<rect x="331" y="40" width="144" height="56" rx="8" fill="#E1F5EE" stroke="#0F6E56" stroke-width="0.5"/>
<text x="403" y="58" text-anchor="middle" dominant-baseline="central" font-size="14" font-weight="500" fill="#085041">Besin &amp; alerjen</text>
<text x="403" y="78" text-anchor="middle" dominant-baseline="central" font-size="12" fill="#0F6E56">32 besin ögesi</text>
<rect x="505" y="40" width="128" height="56" rx="8" fill="#FAEEDA" stroke="#854F0B" stroke-width="0.5"/>
<text x="569" y="58" text-anchor="middle" dominant-baseline="central" font-size="14" font-weight="500" fill="#633806">Doğru kitleye</text>
<text x="569" y="78" text-anchor="middle" dominant-baseline="central" font-size="12" fill="#854F0B">Sağlık + kurum</text>
<line x1="149" y1="68" x2="179" y2="68" stroke="#888780" stroke-width="1.5" marker-end="url(#ok1)"/>
<line x1="301" y1="68" x2="331" y2="68" stroke="#888780" stroke-width="1.5" marker-end="url(#ok1)"/>
<line x1="475" y1="68" x2="505" y2="68" stroke="#888780" stroke-width="1.5" marker-end="url(#ok1)"/>
</svg>
""",
        unsafe_allow_html=True,
    )

    st.markdown(
        f"- **Bölge / mevsim gözeten üretim:** Klasik tarifler ve 7 coğrafi bölgeden oluşan "
        f"{_tarif_sayisi} tariflik kütüphaneden, mevsime uygun ürünleri öne alarak seçtiğin ay için "
        "menü üretir; ayları tek tek üretip kaydederek mevsimlik ya da yıllık planını kurarsın. Anayasa "
        "kuralları (grup dengesi, tekrar etmeme, uyumsuz kombinasyonların engellenmesi) her menünün "
        "tutarlı ve dengeli olmasını sağlar.\n"
        "- **Vegan ve vejetaryen seçimi:** Aylık Menü sayfasında "
        "\"Tümü / Vejetaryen / Vegan\" arasından seçim yapabilir, "
        "istersen ayrıca belirli alerjenleri (süt, yumurta, gluten vb.) "
        "içeren tarifleri menüden tamamen hariç tutabilirsin.\n"
        f"- **Geniş malzeme veritabanı:** Veritabanında {_malzeme_sayisi} "
        "temel gıda malzemesi kayıtlı — her birinin güncel piyasa "
        "fiyatı, besin değeri ve (varsa) alerjen bilgisi tutuluyor; tüm "
        "maliyet ve besin hesapları bu veriye dayanıyor.\n"
        "- **Sadece maliyet değil, sağlık bilgisi de:** Her yemek için "
        "hesaplanan kalori, protein, yağ, karbonhidrat ve glisemik indeksin "
        "yanında; E, K, kalsiyum, demir, magnezyum, potasyum, çinko, fosfor, "
        "bakır, manganez, selenyum, iyot gibi 23 vitamin/mineral değeri, "
        "sodyum, lif, şeker, doymuş yağ (toplamda 32 besin ögesi) ve alerjen "
        "bilgisi de hesaplanır — bu "
        "sadece bir maliyet aracı değil, amaçlarımızdan biri de bu bilgiyi "
        "gerçekten ihtiyacı olan insanlara ulaştırmak."
    )

    st.markdown(
        """
<svg width="100%" viewBox="0 0 680 164" role="img">
<title>Menüde takip edilen altı besin ve alerjen veri noktası</title>
<rect x="120" y="40" width="130" height="44" rx="8" fill="#E1F5EE" stroke="#0F6E56" stroke-width="0.5"/>
<text x="185" y="62" text-anchor="middle" dominant-baseline="central" font-size="14" font-weight="500" fill="#085041">Kalori</text>
<rect x="274" y="40" width="130" height="44" rx="8" fill="#E1F5EE" stroke="#0F6E56" stroke-width="0.5"/>
<text x="339" y="62" text-anchor="middle" dominant-baseline="central" font-size="14" font-weight="500" fill="#085041">Protein</text>
<rect x="428" y="40" width="130" height="44" rx="8" fill="#E1F5EE" stroke="#0F6E56" stroke-width="0.5"/>
<text x="493" y="62" text-anchor="middle" dominant-baseline="central" font-size="14" font-weight="500" fill="#085041">Yağ</text>
<rect x="120" y="100" width="130" height="44" rx="8" fill="#E1F5EE" stroke="#0F6E56" stroke-width="0.5"/>
<text x="185" y="122" text-anchor="middle" dominant-baseline="central" font-size="14" font-weight="500" fill="#085041">Karbonhidrat</text>
<rect x="274" y="100" width="130" height="44" rx="8" fill="#E1F5EE" stroke="#0F6E56" stroke-width="0.5"/>
<text x="339" y="122" text-anchor="middle" dominant-baseline="central" font-size="14" font-weight="500" fill="#085041">GI</text>
<rect x="428" y="100" width="130" height="44" rx="8" fill="#E1F5EE" stroke="#0F6E56" stroke-width="0.5"/>
<text x="493" y="122" text-anchor="middle" dominant-baseline="central" font-size="14" font-weight="500" fill="#085041">Alerjen</text>
</svg>
""",
        unsafe_allow_html=True,
    )
    st.caption(
        "GI: Glisemik İndeks. Ayrıca 23 vitamin/mineral ve sodyum/lif/"
        "şeker/doymuş yağ değeri de hesaplanır (toplam 32 besin ögesi) — "
        "burada yer, sık aranan "
        "temel altısına ayrıldı."
    )

    st.write("**Bu verilerin şeffaf sunulması, aşağıdaki gibi pek çok kişi ve kuruma gerçek bir fark yaratabilir:**")
    sutun1, sutun2, sutun3 = st.columns(3)
    with sutun1:
        st.markdown(
            "**Beslenme ve sağlık takibi**\n"
            "- Diyetisyenler ve doktorlar (danışan/hasta başına özel hedef)\n"
            "- Kendi hanesi için besin değerlerini takip eden bireysel kullanıcılar\n"
            "- Diyet yapanlar ve kilo vermek isteyenler\n"
            "- Sporcular\n"
            "- Gelişme çağındaki çocuklar\n"
            "- Hamile ve emziren anneler"
        )
    with sutun2:
        st.markdown(
            "**Kronik durumlar**\n"
            "- Şeker hastaları (glisemik indeks)\n"
            "- Endokrin sistem hastalıkları olanlar\n"
            "- Kalp-damar / hipertansiyon hastaları\n"
            "- Böbrek ve karaciğer hastaları\n"
            "- Bariatrik cerrahi sonrası hastalar"
        )
    with sutun3:
        st.markdown(
            "**Alerjen ve kurumsal ihtiyaçlar**\n"
            "- Alerjik bünyeye sahip olanlar\n"
            "- Çölyak hastaları (gluten takibi)\n"
            "- Kanser tedavisinde beslenme desteği alanlar\n"
            "- Okul kantinleri, hastane mutfakları, kurumsal yemekhaneler"
        )

    st.divider()

    # ANA SAYFA ACIKLAMALARI (15 Ekim 2026, Bahri: "tum sayfalardaki tum prosedurleri ozetleyerek
    # aciklamalara yansit"). Bolumler ust menudeki sirayla: Aylik Menu, Recete Uretimi (+ Satisa Acma),
    # Tarif Kutuphanesi, Evdekilerle Menu, Abonelik. Her bolum sayfadaki gercek adimlari ve dugme
    # adlarini izler; sayfa degisirse bu metin de guncellenmeli. Gorseller ayni dosya adlariyla duruyor.

    # ---- 1) Aylık Menü ----
    st.header("Aylık Menü")
    _gorsel_varsa_goster("tanitim_yillik_menu.png", width="stretch")
    st.write(
        f"{_tarif_sayisi} tariflik genel Türk mutfağı kütüphanesinden (Klasik tarifler + 7 coğrafi bölge) "
        "seçtiğin ay için gün gün menü üretir. Menü ayın gerçek takvim haftalarına (Pazartesi–Pazar) göre "
        "kurulur; ayın ilk ve son haftası komşu aya taşan günleri de içerir. Her gün öğle ve akşam öğünü "
        "vardır, her öğünde üç gruptan birer tarif bulunur: ana yemek, yardımcı yemek, tamamlayıcı."
    )
    st.markdown("**Nasıl kullanılır**")
    st.markdown(
        "1. **Bölge seç:** Hiçbir bölge seçili değilken tüm kütüphane kullanılır. Bir bölge düğmesine "
        "tıklamak sadece o bölgeyi devreye alır; birden fazla bölge seçebilirsin. İşletme kısaltmanla "
        "görünen düğme, Reçete Üretimi'nde oluşturduğun kendi reçetelerini de menüye katar.\n"
        "2. **Beslenme tarzı ve alerjen:** Tümü / Vejetaryen / Vegan arasından seçersin. Hariç tuttuğun "
        "alerjenleri (süt, yumurta, gluten vb.) içeren tarifler menüye hiç girmez.\n"
        "3. **Yıl ve ay:** Seçtiğin ayın mevsimine uygun tarifler öne alınır.\n"
        "4. **Porsiyon profili:** Maliyet ve sarf listesi seçtiğin profilin kişi sayısına göre hesaplanır. "
        "Profilleri Abonelik sayfasında tanımlarsın. Tek seferlik bir davet ya da organizasyon için "
        "\"Özel Hizmet Profili\"ni seçip kişi sayısını girersin. Profilin daha önce kaydedilmiş aylık "
        "menüleri varsa listeden açabilirsin.\n"
        "5. **Besin hedefi (isteğe bağlı):** Profilde kayıtlı besin hedefleri varsa otomatik uygulanır. "
        "Yoksa öğle ve akşam için ayrı ayrı, istediğin besin değerlerinin (32 besin ögesinden seçerek) "
        "alt ve üst sınırını girersin; algoritma bu aralığa uyan öğünleri öne alır.\n"
        "6. **\"Ay için menü üret\"** düğmesine basarsın."
    )
    st.markdown("**Sonuçta neler var**")
    st.markdown(
        "- **Hafta tabloları:** Günler yan yana, öğle ve akşam tarifleri hizalı görünür. Bir yemeğin "
        "adına tıklarsan Tarif Kütüphanesi'nde o tarif, seçtiğin porsiyon sayısıyla açılır.\n"
        "- **Günün ayrıntıları:** Gün düğmesi (mobilde \"Ayrıntılar / Maliyet\") o günün kalori, protein, "
        "yağ, karbonhidrat, glisemik indeks, alerjen ve porsiyon maliyetini gösterir. Besin hedefinin "
        "dışında kalan öğün işaretlenir; \"Tekrar Dene\" kurallara uyan yeni bir öğün önerir, \"Kaydet\" "
        "ile kabul edersin.\n"
        "- **Kurallar:** Bir tarif aynı hafta içinde mümkün olduğunca tekrar etmez; birbiriyle uyuşmayan "
        "yemekler (ör. zeytinyağlı ile etli sebze) aynı öğünde çıkmaz.\n"
        "- **Aylık Menüyü Kaydet:** Menü, seçili profil ve ay için kaydedilir. Aynı ayı yeniden "
        "kaydedersen önceki kaydın üzerine yazılır.\n"
        "- **Aylık Menüyü PDF'e indir:** Sade (tüm ay tek sayfada, yemek adları) ya da Detaylı (her hafta "
        "ayrı sayfada, besin değerleriyle); A4 ya da B3; dikey ya da yatay.\n"
        "- **Aylık Sarf Listesi:** Ayın malzeme ihtiyacı iki bölümde gelir: en az 30 gün saklanabilen "
        "dayanıklı malzemeler ay başında tek seferde alınacak liste olarak, taze malzemeler hafta hafta. "
        "Her hafta için enerji tüketimi (kWh), işçilik saati ve gereken personel; sonunda genel toplam "
        "tutar ve ayın en yoğun haftasına göre gereken en az personel sayısı yazar. Fiyatı tanımlı olmayan "
        "malzemeler toplama katılmaz ve işaretlenir. Liste PDF olarak indirilebilir."
    )

    st.divider()

    # ---- 2) Reçete Üretimi ----
    sutun_metin, sutun_gorsel = st.columns([1.1, 1])
    with sutun_metin:
        st.header("Reçete Üretimi")
        st.write(
            "İşletmene özel reçetelerini burada oluşturursun ve her birinin malzeme, enerji ve işçilik "
            "dahil gerçek porsiyon maliyetini görürsün. Kategoriler: Çorba, Ana Yemek, Salata, Tatlı, "
            "İçecek, Başlangıç, Pizza, Burger."
        )
        st.markdown(
            "1. **Reçeteyi oluştur:** Ad, kategori, hazırlık süresi ve reçetenin sunulabileceği aylar "
            "(boş bırakırsan her ay). Her reçete 10 porsiyon üzerinden girilir; böylece bütün hesaplar "
            "aynı ölçüde kalır. İşletme kısaltman tanımlıysa reçete adının sonuna eklenir, ör. "
            "\"Tavuk Sote (ACM)\". Planındaki reçete sınırı dolduysa yeni reçete eklenemez.\n"
            "2. **Malzemeleri ekle:** Malzemeyi listeden seçip gram olarak girersin. Toplam ve porsiyon "
            "başı malzeme maliyeti, porsiyon kalorisi, protein, yağ, karbonhidrat, glisemik indeks ve "
            "vitamin/mineral değerleri anında görünür.\n"
            "3. **Üretim aşamalarını ekle:** Her aşama için ad, sıra ve toplam süre girersin. Aşamanın büyük "
            "kısmı pasifse (fırın, haşlama, bekletme) personelin gerçekten meşgul olduğu süreyi ayrıca "
            "yazarsın; işçilik bu süreyle hesaplanır. Isıl işlem varsa enerji kaynağını (elektrik ya da "
            "doğalgaz), başlangıç ve hedef sıcaklığı ve verimlilik oranını girersin. O aşamada işlenen "
            "malzemeleri ve hangi aşama bitmeden başlayamayacağını seçersin.\n"
            "4. **Sonucu oku:** Birbirine bağlı olmayan aşamalar aynı anda yapılabilir sayılır. Sistem "
            "gerçek üretim süresini (kritik yol) ve aşamalar sırayla yapılsaydı geçecek süreyi yan yana "
            "gösterir; porsiyon başı gerçek maliyeti malzeme + enerji + işçilik olarak çıkarır."
        )
        st.caption(
            "Elektrik, doğalgaz ve personel saat ücretini Abonelik sayfasındaki \"İşletme Maliyet "
            "Ayarları\"ndan kendi rakamlarınla değiştirirsin. Reçetelerini sadece kendi işletmen ve "
            f"şubelerin görür; {_tarif_sayisi} tariflik genel kütüphaneden ayrıdır. Aylık Menü'de işletme "
            "kısaltmanla görünen düğmeyle menüye katılır. Evdekilerle Menü'de eklediğin tarifler de burada "
            "listelenir; düzenleme ve silme buradan yapılır."
        )
    with sutun_gorsel:
        _gorsel_varsa_goster("tanitim_uretim_asamalari.png", width="stretch")

    st.divider()

    # ---- 3) Satışa Açma (Reçete Üretimi sayfasinin alt bolumu) ----
    sutun_gorsel, sutun_metin = st.columns([1, 1.1])
    with sutun_gorsel:
        _gorsel_varsa_goster("tanitim_menu.png", width="stretch")
    with sutun_metin:
        st.header("Satışa Açma")
        st.write(
            "Reçete Üretimi sayfasının en altındaki bölümdür; ayrı bir sayfaya geçmen gerekmez. Maliyetini "
            "gördüğün reçeteyi buradan satış menüne eklersin."
        )
        st.markdown(
            "- **Menüye ekle:** Menüde görünecek adı, satış fiyatını (€) ve isteğe bağlı bir açıklama "
            "girersin. Aynı reçeteyi farklı ad ve fiyatla birden fazla kez ekleyebilirsin.\n"
            "- **Kâr marjı:** Her ürünün yanında satış fiyatı, porsiyon gerçek maliyeti (malzeme + enerji + "
            "işçilik) ve kâr marjı (€ ve %) görünür. Malzeme fiyatı ya da enerji ve personel ücreti "
            "değişince kâr marjı kendiliğinden yeniden hesaplanır.\n"
            "- **Aktif / Menüden sil:** \"Aktif\" anahtarıyla bir ürünü silmeden satıştan kaldırıp yeniden "
            "açarsın; \"Menüden sil\" ürünü kaldırır, reçete yerinde kalır."
        )

    st.divider()

    # ---- 4) Tarif Kütüphanesi ----
    # 15 Ekim 2026: Bahri tanitimi video olarak hazirladi (Gemini).
    sutun_gorsel, sutun_metin = st.columns([1, 1.1])
    with sutun_gorsel:
        _video_varsa_goster("tanitim_tarif_kutuphanesi.mp4")
    with sutun_metin:
        st.header("Tarif Kütüphanesi")
        st.write(
            f"Uygulamanın {_tarif_sayisi} tariflik genel Türk mutfağı kütüphanesini incelediğin sayfadır. "
            "Aylık Menü'deki yemekler bu kütüphaneden gelir."
        )
        st.markdown(
            "- **Bul:** Bölgeye (Klasik ya da 7 bölgeden biri) ve gruba (Ana Yemek, Yardımcı Yemek, "
            "Tamamlayıcı) göre süzüp tarifi seçersin. Aylık Menü'de bir yemeğin adına tıklayınca da bu sayfa "
            "o tarifle açılır.\n"
            "- **Porsiyon sayısı:** Girdiğin porsiyona göre bütün miktarlar yeniden hesaplanır. Firesi "
            "bilinen malzemelerde tarifteki net miktarın yanında alınması gereken brüt miktar ve hesabı "
            "yazar; porsiyon başına çiğ ağırlık da gösterilir.\n"
            "- **Besin değerleri ve alerjen:** Toplam kalori, protein, yağ, karbonhidrat, glisemik indeks ve "
            "alerjenler.\n"
            "- **Gerçek üretim maliyeti:** Üretim aşaması verisi olan tariflerde malzeme + enerji + işçilik, "
            "senin maliyet ayarlarına göre hesaplanır. Fiyatı eksik malzeme varsa adıyla belirtilir.\n"
            "- **Hazırlık talimatı:** Adım adım hazırlanış. Talimatlar tariflere kademeli olarak ekleniyor; "
            "henüz eklenmemiş tarifte bu sayfada yazar."
        )

    st.divider()

    # ---- 5) Evdekilerle Menü (15 Ekim 2026; oneri: Efe Turkoglu) ----
    sutun_metin, sutun_gorsel = st.columns([1.1, 1])
    with sutun_metin:
        st.header("Evdekilerle Menü")
        st.write(
            "Evdeki (ya da mutfaktaki) malzemeleri ve miktarlarını girersin; sistem bunları önce kullanan "
            "1 ile 7 gün arasında bir menü kurar, eksik kalanlar için kısa bir alışveriş listesi verir. Menü "
            "her durumda tam çıkar: malzeme yetmeyen yerde alışveriş listesi uzar."
        )
        st.markdown(
            "1. **Evdeki malzemeler:** Malzemeyi yazarak arayıp gram, kg, adet, ml ya da litre olarak "
            "eklersin; liste kaydedilir, bir sonraki girişinde hazır gelir. \"Market fişinden ekle\" ile "
            "fişin fotoğrafını yükler, yapıştırır ya da kamerayla çekersin. Gıda dışı satırlar atlanır, "
            "başka dildeki ürün adları Türkçeye çevrilip kataloğumuzdaki malzemeyle eşlenir. Okunan her "
            "satırı tabloda kontrol edip eklersin.\n"
            "2. **Kendi tariflerin:** \"Yeni tarif ekle\" ile tarifi elle girersin ya da bir metinden veya "
            "sosyal medyada gördüğün bir paylaşımın ekran görüntüsünden okutursun. \"3 su bardağı pirinç\", "
            "\"1 tutam maydanoz\" gibi ölçüler grama çevrilir, hesabı Not sütununda yazar; yanlışsa "
            "düzeltirsin. Kaydedilen tarif Reçete Üretimi'nde de görünür.\n"
            "3. **Menü ayarları:** Kişi sayısı, öğün (öğle, akşam ya da ikisi), gün sayısı (1–7), başlangıç "
            "tarihi, öğünde 2 ya da 3 tarif, kendi tariflerini kullanma ve malzeme mevsimi kontrolü (o "
            "mevsimde bulunmayan taze ürünü isteyen tarif önerilmez). \"Evde var\" saydığın temel malzemeler "
            "(tuz, baharat, yağ gibi) alışveriş listesine girmez. \"Çabuk bozulanları önce kullan\" açıksa "
            "evdeki et, balık, süt ürünü ve sebze gibi raf ömrü kısa malzemeler ilk günlere alınır. İstersen öğün "
            "başına besin değeri hedefi koyarsın.\n"
            "4. **\"Menüyü oluştur\"** düğmesine basarsın. Kurallara ve besin hedefine uyan seçenekler "
            "arasından evdeki malzemeyi en çok kullanan seçilir; her öğünün altında evdeki malzemeden ne "
            "kadarının karşılandığı yazar."
        )
        st.markdown(
            "- **Menüyü düzenle:** İstediğin günün tarifini listeden değiştirirsin; alışveriş listesi ve "
            "stok raporu yeniden hesaplanır.\n"
            "- **Alman gerekenler ve stok raporu:** Neyin alınacağını, evdekilerden neyin ne kadar "
            "kullanılıp neyin arttığını görürsün.\n"
            "- **Menüyü onayla:** Menüyü uygulayacaksan onaylarsın; kullanılan miktarlar evdeki malzemeler "
            "listesinden düşülür, biten malzeme listeden çıkar.\n"
            "- **PDF:** \"PDF hazırla\" ile menü, alışveriş listesi (\"Alındı\" kutucuklu), stok raporu ve "
            "tarifler (kişi sayısına göre malzemeleri ve hazırlanışıyla) tek dosyada hazırlanır, "
            "\"PDF'i indir\" ile alırsın.\n"
            "- **E-posta:** \"E-postama gönder\" ile menü ve alınması gerekenler listesi hesabının e-posta "
            "adresine gelir."
        )
        st.caption(
            "Bu hizmet isteğe bağlıdır: aboneliğin başladığında bir kez sorulur, istediğin zaman Abonelik "
            "sayfasından açıp kapatabilirsin. Kapatınca sayfa menüden kalkar, girdiğin malzemeler silinmez."
        )
    with sutun_gorsel:
        # Bahri tanitimi video olarak hazirladi (15 Ekim 2026)
        _video_varsa_goster("tanitim_evdekilerle_menu.mp4")

    st.divider()

    # ---- 6) Abonelik ve ayarlar ----
    sutun_gorsel, sutun_metin = st.columns([1, 1.1])
    with sutun_gorsel:
        _gorsel_varsa_goster("tanitim_abonelik.png", width="stretch")
    with sutun_metin:
        st.header("Abonelik ve Ayarlar")
        st.write(
            "Abonelik sayfası işletmenin bütün ayarlarını toplar. Personel bu sayfada yalnızca hesap "
            "bilgilerini, çıkışı ve yetkisi olan bölümleri görür."
        )
        st.markdown(
            "- **Plan ve onay durumu:** Ödeme yapılmadıysa sadece Ana Sayfa ve Abonelik açıktır. Ödemeden "
            "sonra admin onayına kadar sayfaları görüntüleyebilir ama değişiklik yapamazsın.\n"
            "- **Şubeler:** Her şube ayrı bir işletmedir; kendi reçeteleri, maliyet ayarları, menüleri ve "
            "raporları olur. Merkezin özel tarifleri bütün şubelerde ortaktır. Yeni şubeye merkezin malzeme "
            "fiyatları, maliyet ayarları ve porsiyon profilleri kopyalanır, şube bunları sonra kendine göre "
            "değiştirir. Birden fazla işletmen varsa hangisinde çalıştığını sayfanın üstündeki seçiciden "
            "değiştirirsin. Açabileceğin işletme sayısı planına bağlıdır.\n"
            "- **Personel ve yetkiler:** Personelin e-postasını ve şifresini sen belirlersin, hangi "
            "işletmelerde çalışacağını seçersin. Hazır roller (Aşçı, Yönetici, Muhasebe) bir başlangıçtır; "
            "\"Özel\" seçersen maliyetleri görme, satın alma listeleri, tarifler, reçete üretimi, aylık menü, "
            "PDF raporları, fiyat güncelleme, maliyet ayarları, porsiyon profilleri ve Evdekilerle Menü yetkilerini tek tek "
            "verirsin. Personel sadece yetkisi olan sayfaları görür; değişiklik personelin bir sonraki sayfa "
            "yenilemesinde geçerli olur.\n"
            "- **İşletme bilgileri:** İşletme adı, reçete adlarına eklenen kısaltma, fatura adresi, vergi "
            "dairesi ve vergi numarası.\n"
            "- **Evdekilerle Menü:** Hizmeti açıp kapattığın anahtar.\n"
            "- **İşletme maliyet ayarları:** Elektrik ve doğalgaz birim fiyatı (€/kWh) ve personel saat "
            "ücreti (€). Başlangıçtaki değerler tahminidir; kendi rakamlarını girdiğinde bütün porsiyon "
            "maliyetleri (kütüphane tarifleri dahil) hemen güncellenir.\n"
            "- **Porsiyon profilleri:** Kaç kişiye yemek çıkardığını profil olarak tanımlarsın; birden fazla "
            "müşteriye farklı sayılarda üretim yapıyorsan her biri için ayrı profil açarsın. Her profile özel "
            "besin hedefi koyabilirsin; hazır şablonlardan (Hastane, Sporcu, Diyet / Kilo Verme, Şeker "
            "Hastası, Çocuklar 9-13 yaş, Hamile / Emziren, Kalp-Damar / Hipertansiyon, Akdeniz) başlayıp "
            "değerleri kendine göre değiştirebilirsin. Aylık Menü bu hedefleri otomatik uygular.\n"
            "- **Hesap bilgileri ve çıkış:** Şifre değiştirme (işletme sahibi e-postasını da değiştirebilir; yeni adrese gelen doğrulama bağlantısına tıklayınca geçerli olur); sayfanın en altında \"Çıkış yap\"."
        )

    st.divider()
    st.caption("Üst menüden istediğin bölüme geçip çalışmaya başlayabilirsin.")


# ---------------------------------------------------------------------
# 3) Sayfa gezinmesi -- st.Page ile HER sayfaya istedigimiz ismi
# veriyoruz, dosya adindan bagimsiz olarak. Bu, Streamlit Cloud'un
# deploy-sonrasi degistirilemeyen "main file path" kisitini asan tek
# kod-ici cozum: giris dosyasi hala app.py (Cloud ayari degismiyor),
# ama artik sidebar'da "app" degil "Kontrol Paneli" gorunuyor.
# ---------------------------------------------------------------------

kontrol_sayfasi = st.Page(kontrol_paneli_sayfasi, title="Ana Sayfa", default=True)
yillik_menu_sayfasi = st.Page("pages/0_Yillik_Menu.py", title="Aylık Menü", url_path="Aylik_Menu")
recete_uretimi_sayfasi = st.Page("pages/1_Recete_Uretimi.py", title="Reçete Üretimi")
# OTUZ SEKIZINCI DUZELTME (24 Agustos 2026): "Ozel Menu Uretimi" ayri bir
# sayfa olmaktan cikarildi -- kullanici talebiyle Recete Uretimi'nin
# devami (ayni sayfanin alt bolumu) haline getirildi (bkz. pages/
# 1_Recete_Uretimi.py "Satışa Açma" bolumu). pages/2_Menu.py artik
# navigasyonda yok -- dosyanin kendisi repodan silinmeli (git rm
# pages/2_Menu.py).
tarif_kutuphanesi_sayfasi = st.Page(
    "pages/5_Tarif_Kutuphanesi.py", title="Tarif Kütüphanesi", url_path="tarif-kutuphanesi",
)
abonelik_sayfasi = st.Page("pages/6_Abonelik.py", title="Abonelik")
evdekilerle_menu_sayfasi = st.Page(
    "pages/2_Evdekilerle_Menu.py", title="Evdekilerle Menü", url_path="evdekilerle-menu",
)

sayfa_listesi = [kontrol_sayfasi]
# UCUNCU KADEME: hic odeme yapmamis kullanici icin bu 4 sayfa navigasyona
# HIC EKLENMIYOR (yukarida tanimlanan odeme_bekleniyor bayragi) -- sadece
# Kontrol Paneli + Abonelik goruyor. Odeme sonrasi (onaylansa da
# onaylanmasa da) bu sayfalar navigasyonda goruniyor; onay bekleyen
# durumdaki kisitlama (islem yapamama) salt_okunur ile ayri saglaniyor.
if not st.session_state.odeme_bekleniyor:
    # YUZ ... DUZELTME (28 Eylul 2026): personel sadece yetkisi olan sayfalari gorur
    # (patronun yetkileri her zaman tam oldugu icin onun icin degisiklik yok).
    if yetki("aylik_menu") >= 1:
        sayfa_listesi.append(yillik_menu_sayfasi)
    if yetki("recete_uretimi") >= 1:
        sayfa_listesi.append(recete_uretimi_sayfasi)
    if yetki("uygulama_tarifleri") >= 1:
        sayfa_listesi.append(tarif_kutuphanesi_sayfasi)
    # Evdekilerle Menu: hizmet aciksa sahip; 16 Ekim 2026'dan beri "ev_menu" yetkisi olan personel de.
    if st.session_state.get("ev_menu_hizmeti") and (
        st.session_state.patron_mu or (st.session_state.personel_mi and yetki("ev_menu") >= 1)
    ):
        sayfa_listesi.append(evdekilerle_menu_sayfasi)
# Abonelik sayfasi herkese acik (personel orada sadece Hesap Bilgileri, cikis ve
# yetkisi olan bolumleri gorur).
sayfa_listesi.append(abonelik_sayfasi)
# Admin sayfasi SADECE admin oturumunda navigasyon listesine ekleniyor --
# st.navigation() sadece kendisine verilen sayfalari taniyor, listede
# olmayan bir sayfaya dogrudan URL ile gidilmeye calisilirsa "page not
# found" olur -- yani bu sadece gorsel bir gizleme degil, gercek bir
# erisim kisitlamasi.
if st.session_state.admin_mi:
    admin_sayfasi = st.Page("pages/7_Admin.py", title="Admin")
    sayfa_listesi.append(admin_sayfasi)

# OZEL NAVIGASYON (6 Agustos 2026): Streamlit'in native st.navigation(
# position="top") menusu, kendi GitHub deposunda birden fazla ONAYLANMIS
# hata iceriyor (ornegin ust menu+sidebar'da CIFT gorunmesi, tek sayfali
# gruplarin gizlenmesi) -- kullanicinin mobilde menuyu hic acamamasi da
# muhtemelen bu olgunlasmamisligin bir sonucu (kesin dogrulanmis bir hata
# raporuyla birebir eslesmedi ama cok yakin/iliskili sorunlar bulundu).
#
# COZUM: native menuyu TAMAMEN GIZLEYIP (position="hidden" -- bu SADECE
# GORSEL kismini kapatiyor, st.navigation/pg.run() yine de sayfa
# yonlendirmesini/routing'i yapmaya devam ediyor), KENDI ozel menumuzu
# kuruyoruz: masaustunde yatay bir satir (st.page_link), mobilde
# st.popover ile acilir bir menu -- ikisi de AYNI sayfa listesinden
# besleniyor, hangisinin gorunecegi CSS media query ile (ekran
# genisligine gore) seciliyor. st.popover, Streamlit'in kendi native,
# mobil-uyumlu bir bileseni oldugu icin position="top" menusunun
# yasadigi turden hatalara girme riski cok daha dusuk.
# SEKIZINCI DUZELTME (12 Agustos 2026 -- Oturum 11, kullanici geri
# bildirimi): mobilde sayfa asagi kaydirildiginda "Menü" butonu (normal
# akista render edildigi icin) sayfayla birlikte yukari kayip ekran
# disina cikiyordu. Cozum: menu satiri basligin HEMEN ALTINA
# `position: fixed` ile sabitlendi (asagida).
#
# ON BIRINCI DUZELTME (12 Agustos 2026, ayni oturum -- kullanicinin acik
# talebi): logo artik Streamlit'in kendi basligina (st.logo()) DEGIL,
# DOGRUDAN bu ozel menu satirinin icine, en basa yerlestiriliyor -- ve
# st.logo() TAMAMEN KALDIRILDI (bkz. sidebar_logo.py, artik sadece nav
# satirinin olmadigi bagimsiz ekranlarda -- giris/abonelik suresi dolmus --
# kullaniliyor). Bunun sonucu olarak Streamlit'in native basligi artik
# HICBIR OZEL CSS ile buyutulmuyor/degistirilmiyor -- sadece kendi
# varsayilan (kucuk, Streamlit Cloud'un Share/Fork/GitHub simgelerini
# tasiyan) haliyle kaliyor, "top" ofseti buna gore asagida guncellendi.
#
# Ayrica kullanicinin ikinci talebi: her sayfa "butonu" ayni genislikte
# olsun (en uzun isim -- "Özel Menü Üretimi"/"Tarif Kütüphanesi" -- neyse
# ona gore) ve pastel renkli, gercek bir buton gibi gorunsun. Esit oranli
# st.columns() zaten butun butonlari OTOMATIK OLARAK ayni genislikte
# yapiyor (matematiksel garanti, tahmin degil); pastel stil icin HER
# page_link kendi st.container(key=...) icine sarildi -- bu, projenin
# daha once dogruladigi TEK guvenilir CSS kancasi (.st-key-{key}), page_
# link'in kendi ic DOM yapisini tahmin etmek yerine. Renk paleti (#E1F5EE
# dolgu / #0F6E56 cerceve / #085041 metin) Kontrol Paneli'ndeki mevcut
# pastel kutularla (Kalori/Protein/... SVG'si) BIREBIR AYNI, tutarlilik
# icin.
#
# NOT (DEZAVANTAJ, DURUSTCE BELIRTILMELI): asagidaki oran degerleri
# (LOGO_ORANI/BUTON_ORANI/BOSLUK_ORANI) ve "top"/spacer piksel degerleri
# TAHMINI -- gercek tarayicida (ozellikle 768px'e yakin dar masaustu/
# tablet genisliklerinde) butonlar sikisip satir kayabilir, bu durumda
# oranlarin ince ayara ihtiyaci olur.
#
# KIRK SEKIZINCI DUZELTME (30 Agustos 2026): banner kaldirildi, logo
# eski begenilen boyutuna (144px) dondugu icin LOGO_ORANI da eski
# genis degerine dondu. Yeni: BASLIK_YAZI_ORANI, logonun yanindaki sade
# "Menü Mühendisi" yazisi icin.
# ELLINCI DUZELTME (30 Agustos 2026): logo+yazi ve nav butonlari artik
# AYRI satirlarda (yukarida aciklandi) -- LOGO_ORANI/BASLIK_YAZI_ORANI/
# BOSLUK_ORANI gibi "ayni satirda paylasilan sutun orani" sabitlerine
# artik gerek yok, butonlar basitce esit sutunlara (`[1]*n`) bolunuyor.

st.markdown(
    "<style>"
    "@media (min-width: 768px) { .st-key-mobil_nav { display: none !important; } }"
    "@media (max-width: 767px) { .st-key-masaustu_nav { display: none !important; } }"
    ".st-key-masaustu_nav, .st-key-mobil_nav {"
    "  position: fixed; top: 0; left: 0; right: 0; z-index: 999999;"
    "  background-color: var(--background-color, #ffffff);"
    "  padding: 0.15rem 1rem;"
    "  box-shadow: 0 2px 6px rgba(0,0,0,0.15);"
    "  border-bottom: 1px solid rgba(0,0,0,0.08);"
    "}"
    # YUZ OTUZ BIRINCI DUZELTME (6 Eylul 2026): Bahri "Aralık ayını
    # secemiyorum" dedi -- acilan Ay secim listesi UST MENUNUN
    # ARKASINDA/ALTINDA kaliyordu, tiklamak imkansizdi. Kok sebep: bu
    # sayfadaki ust menu z-index'i (999999) COK yuksek -- Streamlit'in
    # KENDI acilir liste/secim kutusu (BaseWeb kutuphanesi kullaniyor,
    # `data-baseweb="popover"` ile isaretleniyor) bundan DAHA DUSUK bir
    # z-index ile render ediliyordu, bu yuzden ust menunun ALTINDA
    # kaliyordu. Cozum: SADECE "Ay" secimine ozel degil, sayfadaki
    # TUM acilir listeleri (selectbox/multiselect/vb.) kapsayan
    # `data-baseweb="popover"` elemaninin z-index'i, ust menuden DAHA
    # YUKSEGE cekildi -- boylece HERHANGI bir acilir liste artik HER
    # ZAMAN ust menunun ONUNDE, tiklanabilir kaliyor.
    "div[data-baseweb=\"popover\"] { z-index: 1000001 !important; }"
    # YUZ YIRMI YEDINCI DUZELTME (6 Eylul 2026): Bahri'nin AMACINI
    # tam tersine anlamisim -- "otomatik gizle" istegi menu BUTONLARI
    # icin DEGIL, dekoratif logo/baslik kismi icin gecerliymis: "ustteki
    # herseyKAYBOLABILIR yeter ki menu butonlari kaybolmasin". Yani
    # butonlar HER ZAMAN sabit/gorunur kalmali (tipki bu ozellik
    # eklenmeden ONCEKI orijinal davranis gibi) -- hover-ile-gizleme
    # MEKANIZMASI BURADAN TAMAMEN KALDIRILDI. Logo/baslik zaten
    # BUGUNKU erken bir duzeltmede masaustu_nav'in DISINA, normal sayfa
    # akisina tasinmisti -- bu YETERLI: normal icerik gibi sayfa
    # kaydirilinca kendiliginden "kayboluyor" (ekrandan yukari kayiyor),
    # ozel bir hover mekanizmasina GEREK YOK. Butonlar ise ARTIK
    # (yukaridaki temel kural geregi) basitce HER ZAMAN top:0'da sabit.
    ".st-key-masaustu_nav div[data-testid='stHorizontalBlock'] { gap: 0.7rem !important; }"
    # ON IKINCI DUZELTME (12 Agustos 2026): kullanici "mobilde degisiklik
    # olmamis gibi" dedi -- hakliydi. Streamlit varsayilan olarak dar
    # (mobil) ekranlarda st.columns()'u YATAYDAN DIKEYE (alt alta) otomatik
    # ceviriyor -- benim logo+Menu butonunu "yan yana" koyma niyetim bu
    # yuzden mobilde hic gerceklesmemis, eskisi gibi alt alta kalmislar.
    # Asagidaki kural SADECE bizim mobil menu satirimizi hedefleyip bu
    # otomatik alt-alta-cevirmeyi zorla iptal ediyor (DevTools ile
    # dogrulanmadi, Streamlit'in ic CSS yapisina bagli bir tahmin).
    ".st-key-mobil_nav div[data-testid='stHorizontalBlock'] {"
    "  flex-direction: row !important; flex-wrap: nowrap !important;"
    "  align-items: center !important; gap: 0.5rem !important;"
    "}"
    ".st-key-mobil_nav div[data-testid='stColumn'] { width: auto !important; min-width: 0 !important; }"
    # ELLINCI DUZELTME (30 Agustos 2026): masaustunde logo+yazi ARTIK
    # butonlarla ayni satirda DEGIL (ayri satirlara bolundu, bkz. Python
    # kodu) -- bu yuzden bir onceki (KIRK DOKUZUNCU) ":first-child
    # min-width:430px" kurali BURADAN KALDIRILDI (kalsaydi artik ilk
    # NAV BUTONUNU 430px'e zorlayip diger butonlarla farkli boyuta
    # sokardi -- tam da simdi duzelttigimiz "Admin farkli boyutta"
    # hatasinin bir baskasini yaratirdi). Mobildeki kural KALDI, cunku
    # mobilde logo+yazi hala popover butonuyla AYNI satirda (sadece 2
    # eleman oldugu icin tasma riski yok).
    ".st-key-mobil_nav div[data-testid='stHorizontalBlock'] > "
    "div[data-testid='stColumn']:first-child {"
    "  min-width: 200px !important; flex: 0 1 auto !important;"
    "}"
    # KIRK SEKIZINCI DUZELTME (30 Agustos 2026): banner/video tamamen
    # kaldirildi -- kullanici "ust tarafta menu basliklarindan baska
    # islevi olan bir sey yok, alt tarafin genislemesi lazim" dedi.
    # Logo eski begenilen boyutuna (144px/72px) DONDURULDU, yaninda
    # sade bir metin var (CSS gerektirmiyor, dogrudan inline style).
    ".st-key-masaustu_nav [data-testid='stImage'] img { width: 144px !important; height: auto !important; }"
    ".st-key-mobil_nav [data-testid='stImage'] img { width: 72px !important; height: auto !important; }"
    # Pastel "buton" gorunumu -- Kontrol Paneli'ndeki mevcut renk paletiyle
    # birebir ayni (bkz. yukaridaki SVG: fill #E1F5EE, stroke #0F6E56,
    # metin #085041).
    "[class*='st-key-nav_buton_masaustu_'] {"
    "  background-color: #E1F5EE; border: 1px solid #0F6E56;"
    "  border-radius: 8px; padding: 0.25rem 0.3rem; text-align: center;"
    # YUZ ... DUZELTME (13 Ekim 2026): Evdekilerle Menu ile admin oturumunda 7
    # sayfa oldu, Admin alt satira dustu. Genislik artik sayfa sayisina gore:
    # en fazla 190px, ama satira sigmiyorsa butun kutular AYNI olcude daralir
    # (ekran - logo payi 130px - kenar/kaydirma payi - kutu aralari) / sayfa sayisi.
    # 15 Ekim 2026: logo 144px -> 110px oldugu icin logo payi 164px -> 130px.
    f"  width: min(190px, calc((100vw - 130px - 3.5rem - {len(sayfa_listesi) - 1} * 0.7rem) / {len(sayfa_listesi)})) !important;"
    "  white-space: nowrap; overflow: hidden;"
    "}"
    "[class*='st-key-nav_buton_masaustu_'] a {"
    "  color: #085041 !important; text-decoration: none !important;"
    "  font-weight: 500; justify-content: center !important;"
    "}"
    # ELLI UCUNCU DUZELTME (30 Agustos 2026): butonlar "Tarif
    # Kütüphanesi" (en uzun etiket) rahatca sigacak sabit bir genislige
    # (190px) getirildi -- yukarida her butona zaten uygulaniyor. Buton
    # SATIRI da satiri doldurmasin, SOLA YASLI paketlensin diye
    # sutunlar flex:0 0 auto yapildi (esit-oranli "satiri doldur"
    # davranisi iptal edildi). Satir, logonun (144px) SAG kenarindan
    # baslasin diye sol bosluk (padding) logo genisligi + aradaki
    # bosluk kadar (20px) verildi.
    ".st-key-nav_buton_satiri { padding-left: 130px !important; }"  # 110px logo + 20px (15 Ekim 2026)
    ".st-key-nav_buton_satiri div[data-testid='stHorizontalBlock'] {"
    "  justify-content: flex-start !important; flex-wrap: wrap !important;"
    "}"
    ".st-key-nav_buton_satiri div[data-testid='stColumn'] {"
    "  flex: 0 0 auto !important; width: auto !important;"
    "}"
    # YUZ YIRMI BESINCI DUZELTME (6 Eylul 2026): burada ESKIDEN
    # ".st-key-masaustu_nav { top: 60px; }" vardi -- bu, benim BUGUNKU
    # hover-gizleme kuralimdaki "top:0" temel ayarini SESSIZCE
    # eziyordu (CSS'te esit ozgullukte SONRAKI kural kazanir, bu kural
    # ASAGIDA/SONRA geliyordu). SONUC: "gizli" durumdaki
    # translateY(-100%) hesabi, elemanin KENDI yuksekliginden hareket
    # eder (top degerinden BAGIMSIZ) -- yani top:60px + yukseklik~55-
    # 200px arasinda bir sey oldugunda, elemanin ALT kismi (~60px'lik
    # bir dilim) HER ZAMAN ekranda kaliyordu -- Bahri'nin AYNEN
    # bildirdigi "tam gizlenmiyor, bir kismi ustten gorunuyor" hatasi
    # BUYDU. Mobildeki AYNI kural (bir alt satir) BURADAN
    # ETKILENMIYOR/DOKUNULMADI -- mobil nav zaten hep gorunur, hover-
    # gizleme sistemine hic dahil degil.
    "@media (max-width: 767px) { .st-key-mobil_nav { top: 60px; } }"
    # OTUZ DOKUZUNCU DUZELTME: bosluk yukseklikleri, kucuk video +
    # kucuk logo ile YENIDEN TAHMIN edildi (144px logo + buyuk metin
    # bandi kaldirildigi icin eskisinden COK daha az yer kaplamali).
    # YINE DE TAHMINI bir deger -- gercek tarayicida piksel farkı
    # kalirsa bu iki sayi ince ayar gerektirir.
    # KIRK IKINCI DUZELTME: video tam genislige (~3:1 oraninda) cikinca
    # yuksekligi de OTOMATIK olarak ~400px+ civarina cikiyor (bkz. yukarida
    # video CSS'indeki not) -- bosluk da buna gore GECICI olarak
    # buyutuldu. BU DURUM, kullanicinin bir onceki "cok fazla yer
    # kapliyor" sikayetini YENIDEN yaratabilir -- kullaniciya acikca
    # soruldu, onay/tercih bekleniyor.
    # KIRK ALTINCI DUZELTME: yeni banner ~7.2:1 oraninda -- tam
    # genislikte masaustu ~180px, mobilde (dar viewport genisligi
    # yuzunden) ~55px yukseklige denk geliyor. Bosluklar buna gore
    # (video+logo/buton satiri+padding toplami) yeniden hesaplandi.
    # KIRK SEKIZINCI DUZELTME: artik TEK satir var (144px logo + yazi +
    # butonlar, alt-hizali) -- ayri banner satiri tamamen kalktigi icin
    # bosluk da buyuk olcude kuculdu.
    # YUZ YIRMI BESINCI DUZELTME (6 Eylul 2026): logo/baslik artik BU
    # bosluğun kapsamindan CIKTI (normal akista, kendi yerini kendi
    # ayirir) -- bu bosluk artik SADECE kucuk buton satirini (~50px +
    # ~15px dolgu = ~65px) telafi ediyor, eskisi gibi logo+buton
    # toplamini (200px) DEGIL.
    ".ust_menu_bosluk_masaustu { height: 65px; }"
    ".ust_menu_bosluk_mobil { height: 90px; }"
    "@media (min-width: 768px) { .ust_menu_bosluk_mobil { display: none !important; } }"
    "@media (max-width: 767px) { .ust_menu_bosluk_masaustu { display: none !important; } }"
    # YUZ YIRMI YEDINCI DUZELTME (6 Eylul 2026, devam): butonlar artik
    # HER ZAMAN gorunur oldugu icin (bir onceki yorum), ozel bir
    # hover-modu bosluk kucultmesine GEREK KALMADI -- taban 65px
    # bosluk HER durumda (hover destegi olsun olmasin) gecerli.
    # YIRMI BIRINCI DUZELTME (13 Agustos 2026, Oturum 11): kullanici
    # sayfa basliklarinin (ör. "Yıllık Menü Üretim Motoru") gereksiz
    # asagida kaldigini bildirdi. Sebep: Streamlit'in KENDI varsayilan
    # ust-bosluğu (.block-container'in varsayilan padding-top'u, "wide"
    # duzende arac cubugu icin ayrilan pay -- genelde birkac rem) bizim
    # zaten eklediğimiz sabit menu-bosluğu (yukarida) ile ÜST ÜSTE
    # bindigi icin toplam bosluk gereğinden fazla oluyordu. Kendi
    # bosluğumuz zaten sabit menunun tam yuksekliğini karsiladigindan,
    # Streamlit'in kendi varsayilan payini kucultuyoruz.
    ".block-container { padding-top: 1rem !important; }"
    # ON UCUNCU DUZELTME (12 Agustos 2026): Kontrol Paneli'ndeki tanitim
    # videosunun native tarayici kontrol cubugu (oynat/durdur, sure,
    # sessize al, tam ekran, "..." menusu) temizlensin istendi. st.video()
    # bunu kaldirmak icin resmi bir parametre SUNMUYOR (dogrulandi) --
    # tek yol tarayicinin kendi ic (WebKit/Blink) video kontrol
    # elemanlarini CSS ile gizlemek. BILINCLI KISIT: bu SADECE Chrome/
    # Edge/Safari (WebKit/Blink tabanli) tarayicilarda calisir, Firefox
    # bu ozel secicileri desteklemiyor -- orada kontroller GORUNMEYE DEVAM
    # EDER. Eski base64/data-URI video hilesine KASITLI OLARAK donulmedi
    # -- o yontem mobilde videoyu tamamen calistiramiyordu (bkz. yukaridaki
    # IKINCI DUZELTME notu), bu riski tekrar almiyoruz.
    "video::-webkit-media-controls { display: none !important; }"
    "video::-webkit-media-controls-enclosure { display: none !important; }"
    "video::-webkit-media-controls-panel { display: none !important; }"
    "</style>",
    unsafe_allow_html=True,
)

# YUZ YIRMI BESINCI/YEDINCI DUZELTME (6 Eylul 2026): Bahri "otomatik
# gizle" istegini ACIKLADI -- amac, menu BUTONLARINI degil, dekoratif
# logo/baslik kismini gizlemekti: "ustteki herseyKAYBOLABILIR yeter ki
# menu butonlari kaybolmasin". Yani BUTONLAR HER ZAMAN sabit/gorunur
# kalmali, SADECE logo/baslik "kaybolabilir" (ozel bir hover mekanizmasi
# bile GEREKMEDEN -- normal sayfa akisinda oldugu icin, sayfa
# kaydirilinca zaten kendiliginden ekrandan yukari kayip "kayboluyor").
#
# YAPISAL DURUM: logo+baslik artik `masaustu_nav` kapsayicisinin
# ICINDE DEGIL -- NORMAL sayfa akisinda (sabit/fixed DEGIL), sayfa her
# zaman ACILDIGINDA ustte gorunuyor, kaydirinca normal icerik gibi
# yukari kayip gozden kayboluyor (Bahri'nin istedigi TAM OLARAK buydu).
# `masaustu_nav` artik SADECE buton satirini (nav_buton_satiri)
# iceriyor -- ve butonlar, temel CSS kuraliyla (yukarida,
# ".st-key-masaustu_nav, .st-key-mobil_nav { position:fixed; top:0;
# ...}") HER ZAMAN, hicbir hover mekanizmasi olmadan, sabit ve gorunur
# kaliyor.
#
# ESKI (30 Agustos 2026 tarihli) yorumlar asagida GENEL BASLIK
# TASARIMI GECMISI olarak korunuyor -- hala gecerli (144px logo, sade
# yazi, vb.), sadece ARTIK fixed/hover-gizleme kapsaminin DISINDA.
# OTUZ DOKUZUNCU DUZELTME (30 Agustos 2026): eskiden burada
# (OTUZ UCUNCU DUZELTME, 13 Agustos) SVG ikonlar + base64 PNG kose
# susleri + "Menü Mühendisi" buyuk metniyle olusan bir bant vardi --
# kullanici istegiyle YERINE kendi gonderdigi dongulu tanitim
# videosu kondu (assets/baslik_video.mp4 -- orijinal 1280x720/3MB
# dosya, sadece kucuk gosterilecegi icin 640x360'a kucultulup ses
# izi kaldirilarak ~176KB'a indirildi). st.video()'nun autoplay/
# loop/muted parametreleri Kontrol Paneli'ndeki tanitim videosuyla
# AYNI yontem (bkz. _video_varsa_goster). Video dosyasi yoksa sayfa
# kirilmasin diye once varligi kontrol ediliyor.
# KIRK BIRINCI DUZELTME (30 Agustos 2026): `st.video()` bu Streamlit
# surumunde `key` parametresi KABUL ETMIYOR (TypeError verdi, canli
# hata mesajindan dogrudan goruldu, tahmin edilmedi) -- key
# yaklasimi TAMAMEN TERK EDILDI. Bunun yerine masaustu ve mobil icin
# FARKLI dosyalar kullaniliyor (zaten farkli boyutlarda olmalari
# gerekiyordu) -- farkli byte icerigi, Streamlit'in ayni-icerikli
# elemanlari "duplicate" sayma sorununu da dogal olarak ortadan
# kaldiriyor. Video ayrica videonun ORIJINALINDEN yeniden kirpildi:
# 720px'lik kaynak yukseklikte 153-573 araligi disinda (ust/alt)
# sadece bos krem alan vardi -- o kirpilip video artik doganl olarak
# ~3:1 (genis-kisa banner) oranina sahip, CSS'te zorlama kırpmaya
# ihtiyac kalmadi.
# KIRK ALTINCI DUZELTME (30 Agustos 2026): bir onceki deneme
# (st.image + CSS zorlama) TAMAMEN BASARISIZ oldu -- gorsel kucuk
# kaldi VE bosluk devasa bos alan yaratti (kullanici ekran
# goruntusuyle dogruladi). CSS hack'i TAMAMEN TERK EDILDI. Bunun
# yerine bu dosyada ZATEN KANITLANMIS yontem kullanildi: base64 ile
# dogrudan HTML'e gomme (bkz. eski baslik_susu_sol/sag.png yorumu,
# "Streamlit'in ozel CSS/HTML enjeksiyonunda st.image() guvenilir
# CALISMIYOR, base64 veri-URI en saglam yontem"). AYRICA iki sorun
# kaynaginda cozuldu: (1) banner.jpg'deki dama deseni piksel piksel
# tespit edilip (iki kesin renk: beyaz #FFFFFF ve acik gri #C6C6C4)
# GERCEK PNG SEFFAFLIGINA cevrildi -- artik arka planla (beyaz)
# sorunsuz harmanlaniyor; (2) 2816x1536'lik (~1.83:1, COK uzun)
# orijinal yerine sadece yazi+yakin malzemeleri iceren bir serit
# (0,470)-(2816,860) kirpildi -- yeni oran ~7.2:1, tam genislikte
# (~1300px) ~180px yukseklik demek (709px'e kiyasla COK makul).
# KIRK SEKIZINCI DUZELTME (30 Agustos 2026): kullanici bircok video/
# banner denemesinden sonra en temiz cozumde karar kildi -- ayri
# banner SATIRI TAMAMEN KALDIRILDI (en cok yer kaplayan sey oydu),
# logo eski begenilen boyutuna (144px) DONDURULDU, yaninda SADE bir
# "Menü Mühendisi" yazisi (agir SVG/PNG suslemesi OLMADAN) ayni
# SATIRDA (nav butonlariyla birlikte, TEK satir) gosteriliyor.
# Gerekce: "ust tarafta menu basliklarindan baska hicbir seyin
# islevi yok, alt tarafin genislemesi lazim" -- ayri bir banner
# satiri tamamen ortadan kalkinca ust kisim ARTIK SADECE bu tek
# (144px) satir kadar yer kapliyor.
# KIRK DOKUZUNCU DUZELTME (30 Agustos 2026): kullanici ekran
# goruntusuyle dogruladi -- yazi sutunu ("Menü Mühendisi") yeterince
# genis degildi, ilk nav butonunun ("Kontrol Paneli") UZERINE tasti.
# Ayrica logo ile yazi vertical_alignment="bottom" yuzunden ayri
# hizada duruyordu (yazi alt kisimda, logo yukarida) -- gorsel olarak
# kopuk duruyordu. Iki ayri sutun yerine logo+yazi TEK BIR flex
# HTML blogunda birlestirildi (align-items:center ile dogal olarak
# ayni hizada) -- bu da yaziya ayrilan genislik tahminine olan
# bagimliligi ortadan kaldirmiyor, o yuzden asagida ayrica bu ILK
# SUTUNA (CSS ile) GARANTI bir minimum genislik veriliyor (bkz.
# asagidaki min-width kurali) -- oran tahmini az yanlis olsa bile
# artik tasma olmuyor.
# ELLINCI DUZELTME (30 Agustos 2026): kullanici iki sey istedi --
# (1) yazi 5 KAT buyutulsun (1.6rem -> 8rem), (2) ortalanmali. Bu
# boyutta bir yazi + 144px logo + 6 buton ARTIK TEK SATIRA hicbir
# sekilde sigmaz -- zorlarsak bir onceki hata (Admin butonunun
# tasip tek basina genislemesi) kacinilmaz olurdu. YAPISAL COZUM:
# logo+buyuk yazi KENDI satirinda (ortalanmis), nav butonlari
# AYRI, kendi satirinda (esit sutun paylarinda, digerleriyle YER
# KAVGASI YOK) -- butonlar artik HER ZAMAN standart/esit boyutta,
# logo/yazi boyutundan tamamen bagimsiz.
with open("assets/logo.png", "rb") as _f:
    _logo_b64 = base64.b64encode(_f.read()).decode("ascii")
# ELLI IKINCI DUZELTME (30 Agustos 2026): kullanici logo SOLA
# YASLANSIN, yazi ORTADA kalsin dedi -- yani ikisi ARTIK BIRBIRINE
# BAGLI DEGIL (once "grupca ortalama" yapiliyordu, logo yaziyla
# birlikte kayiyordu). Coz: disaridaki kutuyu `position:relative`
# yapip logoyu `position:absolute; left:0` ile SOLA SABITLEDIK,
# yaziyi ise `width:100%; text-align:center` ile TUM SATIRIN
# ORTASINA (logonun konumundan BAGIMSIZ) yerlestirdik.
#
# YUZ ELLI IKINCI DUZELTME (21 Eylul 2026): Bahri KIRK SEKIZINCI
# DUZELTME'de (banner "cok yer kapliyor" gerekcesiyle) TAMAMEN
# kaldirilan video banner'i YENI bir videoyla TEKRAR denemek istedi.
# KOLAYCA GERI ALINABILIR sekilde kuruldu: assets/baslik_video_
# masaustu.mp4 dosyasi VARSA video gosterilir, YOKSA (veya
# begenilmeyip dosya silinirse) otomatik olarak ASAGIDAKI eski
# logo+buyuk-yazi tasarimina DUSULUR -- kod degistirmeye GEREK YOK,
# sadece dosyayi silmek yeterli. Video, ESKI denemedeki gibi TAM
# GENISLIKTE ~400px yukseklige CIKMASIN diye bilincli olarak KUCUK
# islendi (960x296, ~144px logo satirinin sadece bir miktar uzeri) --
# yine de nihai boyut/begeni kararini Bahri kendi gozlemleyip verecek.
# BEDEL: st.video() nativ oynatici KONTROL CUBUGU gosterebilir (eski
# gizli/temiz video hilesinde yoktu) -- bu, mobil uyumluluk icin
# BILINCLI kabul edilen bir taviz (bkz. _video_varsa_goster yorumu).
# YUZ ... DUZELTME (15 Ekim 2026, Bahri): basliktaki video KALDIRILDI; logo solda, "Menü Mühendisi"
# ortada eski yerlerine dondu ve baslik inceltildi (144px -> 110px, yazi 4rem -> 2.6rem). Yazinin
# soluna ve sagina serpistirilmis malzeme susleri (Gemini ile uretilecek) icin yer acildi:
# assets/baslik_malzeme_sol.png ve assets/baslik_malzeme_sag.png VARSA gosterilir, yoksa bos kalir
# (sayfa kirilmaz). Eski baslik_susu_sol/sag.png bilincli olarak kullanilmiyor (eski tasarim).
# Gorseller base64 ile gomuluyor (bu dosyada kanitlanmis yontem: st.image ozel HTML icinde
# guvenilir degil -- bkz. yukaridaki KIRK ALTINCI DUZELTME).
_BASLIK_YUKSEKLIK_PX = 110  # Bahri 15 Ekim: 84 yerine 110 (susler daha iyi gorunsun)


def _png_b64(yol):
    if not os.path.exists(yol):
        return None
    with open(yol, "rb") as _f:
        return base64.b64encode(_f.read()).decode("ascii")


_sus_sol_b64 = _png_b64("assets/baslik_malzeme_sol.png")
_sus_sag_b64 = _png_b64("assets/baslik_malzeme_sag.png")


def _sus_img(b64):
    if not b64:
        return ""
    # 15 Ekim 2026: dar ekranda sol sus logonun ustune biniyordu. Susler artik daralabiliyor
    # (flex-shrink + min-width:0); oran object-fit:contain ile korunur, gorsel kuculur.
    return (f"<img src='data:image/png;base64,{b64}' style='height:{_BASLIK_YUKSEKLIK_PX}px; width:auto; "
            "max-width:24vw; min-width:0; flex:0 1 auto; object-fit:contain;'/>")


st.markdown(
    f"<div style='position:relative; height:{_BASLIK_YUKSEKLIK_PX}px; margin:0; padding:0;'>"
    f"<img src='data:image/png;base64,{_logo_b64}' style='height:{_BASLIK_YUKSEKLIK_PX}px; width:auto; "
    "position:absolute; left:0; top:0;'/>"
    # Iki yanda logo payi (110px logo + 20px) birakilir: yazi tam ortada kalir, susler logoya degmez.
    "<div style='height:100%; display:flex; align-items:center; justify-content:center; gap:20px; "
    "padding:0 130px; box-sizing:border-box;'>"
    + _sus_img(_sus_sol_b64)
    + "<span style='font-size:2.6rem; font-weight:700; color:#0F6E56; line-height:1; "
    "white-space:nowrap;'>Menü Mühendisi</span>"
    + _sus_img(_sus_sag_b64)
    + "</div></div>",
    unsafe_allow_html=True,
)

with st.container(key="masaustu_nav"):
    # ELLI UCUNCU DUZELTME (30 Agustos 2026): kullanici -- (1) butonlar
    # cok buyuk, hepsi "Tarif Kütüphanesi" kadar (en uzun etiket) sabit
    # genislikte olsun (esit-oranli sutunlarin TAM SATIRA gerilmesi
    # yerine); (2) buton satiri logonun SOL kenarindan degil, logonun
    # SAG kenarindan (izdüşümünden) baslasin. Esit-oranli st.columns
    # dogal olarak "satiri doldur" mantigiyla calisir (icerige gore
    # kucuk kalmaz) -- bu yuzden CSS ile butonlara SABIT piksel genislik
    # zorlanip satir "sola yaslı" hale getirildi, ayrica logo genisligi
    # (144px) kadar sol bosluk eklendi.
    with st.container(key="nav_buton_satiri"):

        _buton_kolonlari = st.columns([1] * len(sayfa_listesi))
        for _i, (_kolon, _sayfa) in enumerate(zip(_buton_kolonlari, sayfa_listesi)):
            with _kolon:
                with st.container(key=f"nav_buton_masaustu_{_i}"):
                    st.page_link(_sayfa, width="stretch")

with st.container(key="mobil_nav"):
    # Mobilde tek buton (popover) oldugu icin "Admin tasar" turu bir
    # risk yok -- logo+yazi ve popover butonu ayni satirda kalabilir.
    _logo_yazi_kolonu, _menu_kolonu = st.columns([3, 2], vertical_alignment="center")
    with _logo_yazi_kolonu:
        # 15 Ekim 2026: mobilde de video yok; logo + yazi (inceltilmis: 72px -> 52px). Susler mobilde
        # yer olmadigi icin gosterilmez.
        st.markdown(
            f"<div style='display:flex; align-items:center; gap:8px;'>"
            f"<img src='data:image/png;base64,{_logo_b64}' style='width:52px; height:auto; flex-shrink:0;'/>"
            "<span style='font-size:1.05rem; font-weight:700; color:#0F6E56; "
            "white-space:nowrap;'>Menü Mühendisi</span></div>",
            unsafe_allow_html=True,
        )
    with _menu_kolonu:
        with st.popover("Menü"):
            for _sayfa in sayfa_listesi:
                st.page_link(_sayfa, width="stretch")

# Menu satiri artik `position: fixed` oldugu icin normal akistan cikti --
# altindaki sayfa icerigi menu tarafindan ortulmesin diye bosluk birakiyoruz.
st.markdown(
    "<div class='ust_menu_bosluk_masaustu'></div>"
    "<div class='ust_menu_bosluk_mobil'></div>",
    unsafe_allow_html=True,
)

# SUBE SECICI (28 Eylul 2026, sql/182): birden fazla isletmeye (ana + subeler)
# erisimi olan kisi hangi isletmede calistigini buradan secer. Secim veritabanina
# (aktif_sube_sec) yazilir; RLS ve sayfalar ayni isletmeyi kullanir.
if len(erisilebilir_isletmeler) > 1:
    _isletme_idleri = [i["id"] for i in erisilebilir_isletmeler]
    _isletme_adlari = {
        i["id"]: (i["ad"] + (" (merkez)" if not i.get("ust_isletme_id") else ""))
        for i in erisilebilir_isletmeler
    }
    _secili = st.selectbox(
        "Çalıştığın işletme / şube",
        _isletme_idleri,
        index=_isletme_idleri.index(isletme_id) if isletme_id in _isletme_idleri else 0,
        format_func=lambda i: _isletme_adlari.get(i, "?"),
        key="sube_secici",
    )
    if _secili != isletme_id:
        if supabase.rpc("aktif_sube_sec", {"p_isletme": _secili}).execute().data:
            st.rerun()
        else:
            st.error("Bu şubeye erişim yetkin yok.")

pg = st.navigation(sayfa_listesi, position="hidden")

# Sayfa bazli salt okunur: odeme onayi beklerken (eski kural) VEYA personelin o
# sayfadaki yetkisi "Duzenler" degilse sayfadaki islem dugmeleri kapali.
_sayfa_yetki_anahtari = {
    "Aylık Menü": "aylik_menu",
    "Reçete Üretimi": "recete_uretimi",
    "Tarif Kütüphanesi": "uygulama_tarifleri",
    "Evdekilerle Menü": "ev_menu",
}.get(pg.title)
st.session_state.salt_okunur = st.session_state.get("odeme_onay_bekleniyor", False) or (
    _sayfa_yetki_anahtari is not None
    and _sayfa_yetki_anahtari != "uygulama_tarifleri"
    and yetki(_sayfa_yetki_anahtari) < 2
)

# KULLANIM ISTATISTIGI (29 Eylul 2026, sql/183): oturumun ilk calismasinda
# "giris", sonra sayfa degisince ya da ayni sayfada en az 60 saniye arayla
# "sayfa" olayi yazilir (her widget tiklamasinda yazmamak icin kisitli).
# Yazilamazsa uygulama etkilenmez (olay_kaydet hatalari yutar).
if not st.session_state.get("_giris_kaydedildi"):
    olay_kaydet(supabase, "giris", detay=st.session_state.get("_giris_turu") or "oturum")
    st.session_state["_giris_kaydedildi"] = True
    st.session_state["_son_sayfa_olayi"] = None
_simdi = time.time()
_son = st.session_state.get("_son_sayfa_olayi")
if not _son or _son[0] != pg.title or _simdi - _son[1] >= 60:
    olay_kaydet(supabase, "sayfa", sayfa=pg.title)
    st.session_state["_son_sayfa_olayi"] = (pg.title, _simdi)
pg.run()
