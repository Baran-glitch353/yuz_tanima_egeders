import os
import math
import time
import threading
import tkinter as tk
from tkinter import messagebox
import cv2
import numpy as np
from PIL import Image, ImageTk
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

# --- AYARLAR ---
EGEDERS_GIRIS_URL = "https://egeders.ege.edu.tr/login/index.php"
OTOMATIK_ENTER_BAS = True  # False yaparsan bilgileri yazar ama Giriş butonuna basmaz

ESIK_DEGER = 0.65          # %65 ve üzeri eşleşmede yüz doğru kabul edilir
DOGRULAMA_SURESI = 0.7     # Yüzü 0.7 sn tutunca kilit açılır
KILIT_BEKLEME = 2.5        # Kilitle'ye basınca 2.5 sn bekleme
KAYIT_DOSYASI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kayitli_yuz.jpg")

MASKE_128 = np.zeros((128, 128), dtype=np.uint8)
cv2.ellipse(MASKE_128, (64, 64), (44, 56), 0, 0, 360, 255, -1)
MASKE_48 = cv2.resize(MASKE_128, (48, 48), interpolation=cv2.INTER_NEAREST) > 127
KAYDIRMALAR = [(0, 0), (-2, 0), (2, 0), (0, -2), (0, 2)]

calisiyor = True
veri_kilidi = threading.Lock()
durum = {
    "asama": "KAYIT",            # KAYIT -> SIFRE_GIR -> KILITLI -> ACILDI
    "kare_rgb": None,
    "ham_kare": None,
    "yuz_var": False,
    "anlik_imza": None,
    "anlik_kutu": None,
    "kayitli_imza": None,
    "kullanici_adi": "",
    "sifre": "",
    "kilit_zamani": 0.0,
    "eslesme": 0.0,
    "kamera_bilgi": "Kamera başlatılıyor...",
    "tarayici_durum": "",
}

dogrulama_baslangic = None
ekran_foto_ref = None
kayit_foto_ref = None


def haar_yolu_bul():
    hedef = "haarcascade_frontalface_default.xml"
    if hasattr(cv2, "data") and hasattr(cv2.data, "haarcascades"):
        yol = os.path.join(cv2.data.haarcascades, hedef)
        if os.path.exists(yol):
            return yol

    cv2_klasor = os.path.dirname(cv2.__file__)
    for kok, _, dosyalar in os.walk(cv2_klasor):
        if hedef in dosyalar:
            return os.path.join(kok, hedef)
    return None


def kamera_ac():
    denemeler = [
        (0, cv2.CAP_DSHOW),
        (0, cv2.CAP_ANY),
        (1, cv2.CAP_DSHOW),
        (1, cv2.CAP_ANY),
    ]
    for indeks, backend in denemeler:
        cap = cv2.VideoCapture(indeks, backend)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            ok, kare = cap.read()
            if ok and kare is not None:
                return cap
        cap.release()
    return None


def egeders_otomatik_giris_thread(kullanici, parola):
    """Yüz doğrulandığında ayrı Thread'de tarayıcıyı açar, EgeSSO'ya geçer ve bilgileri girer."""
    with veri_kilidi:
        durum["tarayici_durum"] = "Tarayıcı başlatılıyor..."

    driver = None
    try:
        try:
            options = webdriver.ChromeOptions()
            options.add_experimental_option("detach", True)
            options.add_argument("--start-maximized")
            driver = webdriver.Chrome(options=options)
        except Exception:
            options = webdriver.EdgeOptions()
            options.add_experimental_option("detach", True)
            options.add_argument("--start-maximized")
            driver = webdriver.Edge(options=options)

        with veri_kilidi:
            durum["tarayici_durum"] = "EgeSSO butonuna basılıyor..."

        driver.get(EGEDERS_GIRIS_URL)
        bekle = WebDriverWait(driver, 15)

        # EgeSSO butonunu bulup tıkla
        egesso_btn = bekle.until(
            EC.element_to_be_clickable(
                (
                    By.XPATH,
                    "//*[contains(translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'egesso')]"
                    "[self::a or self::button or ancestor::a[1] or ancestor::button[1]]",
                )
            )
        )
        try:
            egesso_btn.click()
        except Exception:
            driver.execute_script("arguments[0].click();", egesso_btn)

        with veri_kilidi:
            durum["tarayici_durum"] = "Kimlik ve şifre kutuları bekleniyor..."

        # Açılan SSO / Moodle giriş formundaki kullanıcı adı ve şifre kutularını bul
        k_kutusu = bekle.until(
            EC.visibility_of_element_located(
                (
                    By.CSS_SELECTOR,
                    "input#username, input[name='username'], input[name='j_username'], "
                    "input[id*='user' i], input[name*='user' i], input[name*='kimlik' i], "
                    "input[name*='tc' i], input[type='text']",
                )
            )
        )
        s_kutusu = bekle.until(
            EC.visibility_of_element_located(
                (By.CSS_SELECTOR, "input[type='password'], input#password, input[name='password']")
            )
        )

        k_kutusu.clear()
        k_kutusu.send_keys(kullanici)
        time.sleep(0.2)
        s_kutusu.clear()
        s_kutusu.send_keys(parola)

        if OTOMATIK_ENTER_BAS:
            time.sleep(0.3)
            try:
                giris_btn = driver.find_element(
                    By.CSS_SELECTOR, "button#loginbtn, button[type='submit'], input[type='submit']"
                )
                giris_btn.click()
            except Exception:
                s_kutusu.send_keys(Keys.RETURN)

        with veri_kilidi:
            durum["tarayici_durum"] = "EgeSSO bilgileri otomatik girildi ✓"

    except Exception as hata:
        print("SELENIUM HATASI:", hata)
        with veri_kilidi:
            durum["tarayici_durum"] = f"Tarayıcı hatası: {str(hata).splitlines()[0]}"


def lbp_histogram_cikar(gri_128):
    merkez = gri_128[1:-1, 1:-1]
    lbp = np.zeros_like(merkez, dtype=np.uint8)
    komsular = [
        gri_128[:-2, :-2], gri_128[:-2, 1:-1], gri_128[:-2, 2:],
        gri_128[1:-1, 2:], gri_128[2:, 2:],    gri_128[2:, 1:-1],
        gri_128[2:, :-2],  gri_128[1:-1, :-2],
    ]
    for bit, komsu in enumerate(komsular):
        lbp |= ((komsu >= merkez).astype(np.uint8) << bit)

    m = MASKE_128[1:-1, 1:-1] > 0
    h, w = lbp.shape
    ch, cw = h // 4, w // 4
    histler = []
    for r in range(4):
        for c in range(4):
            blok = lbp[r * ch:(r + 1) * ch, c * cw:(c + 1) * cw]
            blok_m = m[r * ch:(r + 1) * ch, c * cw:(c + 1) * cw]
            pikseller = blok[blok_m]
            if pikseller.size > 0:
                hist, _ = np.histogram(pikseller, bins=32, range=(0, 256))
                hist = hist.astype(np.float32)
                hist /= (hist.sum() + 1e-6)
            else:
                hist = np.zeros(32, dtype=np.float32)
            histler.append(hist)
    return np.concatenate(histler)


def yuz_imzasi_cikar(gri_kare, kutu):
    x1, y1, x2, y2 = kutu
    kirpik = gri_kare[y1:y2, x1:x2]
    if kirpik.size == 0 or kirpik.shape[0] < 40 or kirpik.shape[1] < 40:
        return None

    kirpik_128 = cv2.resize(kirpik, (128, 128), interpolation=cv2.INTER_AREA)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    norm_128 = clahe.apply(kirpik_128)

    gorunum_48 = cv2.GaussianBlur(cv2.resize(norm_128, (48, 48)), (5, 5), 0).astype(np.float32)

    gx = cv2.Sobel(gorunum_48, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gorunum_48, cv2.CV_32F, 0, 1, ksize=3)
    kenar_48 = cv2.magnitude(gx, gy)

    doku_hist = lbp_histogram_cikar(norm_128)

    return {
        "gorunum": gorunum_48,
        "kenar": kenar_48,
        "doku": doku_hist,
    }


def kaydirmali_korelasyon(mat1, mat2):
    v1 = mat1[MASKE_48]
    v1 = (v1 - v1.mean()) / (v1.std() + 1e-6)
    en_iyi = 0.0
    for dy, dx in KAYDIRMALAR:
        if dy == 0 and dx == 0:
            v2 = mat2[MASKE_48]
        else:
            kaymis = np.roll(np.roll(mat2, dy, axis=0), dx, axis=1)
            v2 = kaymis[MASKE_48]
        v2 = (v2 - v2.mean()) / (v2.std() + 1e-6)
        skor = float(np.mean(v1 * v2))
        if skor > en_iyi:
            en_iyi = skor
    return en_iyi


def yuzleri_karsilastir(imza1, imza2):
    if imza1 is None or imza2 is None:
        return 0.0

    sim_gorunum = kaydirmali_korelasyon(imza1["gorunum"], imza2["gorunum"])
    sim_kenar = kaydirmali_korelasyon(imza1["kenar"], imza2["kenar"])

    h1, h2 = imza1["doku"], imza2["doku"]
    chi2 = 0.5 * float(np.sum(((h1 - h2) ** 2) / (h1 + h2 + 1e-6))) / 16.0
    sim_doku = math.exp(-3.0 * chi2)

    return 0.45 * sim_gorunum + 0.30 * sim_doku + 0.25 * sim_kenar


def kamera_tarama_thread():
    cap = None
    try:
        haar_yolu = haar_yolu_bul()
        if not haar_yolu:
            with veri_kilidi:
                durum["kamera_bilgi"] = "Hata: OpenCV haarcascade XML dosyası bulunamadı!"
            return

        yuz_detektor = cv2.CascadeClassifier(haar_yolu)
        if yuz_detektor.empty():
            with veri_kilidi:
                durum["kamera_bilgi"] = "Hata: Yüz dedektörü yüklenemedi!"
            return

        cap = kamera_ac()
        if cap is None:
            with veri_kilidi:
                durum["kamera_bilgi"] = "Kamera açılamadı! Başka bir uygulama kullanıyor olabilir."
            return

        with veri_kilidi:
            durum["kamera_bilgi"] = "Kamera aktif (Thread çalışıyor)"

        while calisiyor:
            ok, kare = cap.read()
            if not ok or kare is None:
                time.sleep(0.03)
                continue

            kare = cv2.flip(kare, 1)
            ham_kopya = kare.copy()
            gri = cv2.cvtColor(kare, cv2.COLOR_BGR2GRAY)
            rgb = cv2.cvtColor(kare, cv2.COLOR_BGR2RGB)

            yuzler = yuz_detektor.detectMultiScale(
                gri, scaleFactor=1.15, minNeighbors=5, minSize=(90, 90)
            )

            with veri_kilidi:
                mevcut_asama = durum["asama"]
                kayitli = durum["kayitli_imza"]
                kilit_t = durum["kilit_zamani"]

            yuz_var = False
            imza = None
            kutu = None
            eslesme = 0.0

            if len(yuzler) > 0:
                x, y, w, h = max(yuzler, key=lambda r: r[2] * r[3])
                kutu = (int(x), int(y), int(x + w), int(y + h))
                imza = yuz_imzasi_cikar(gri, kutu)
                if imza is not None:
                    yuz_var = True
                    if kayitli is not None:
                        eslesme = yuzleri_karsilastir(kayitli, imza)

            if yuz_var and kutu is not None:
                x1, y1, x2, y2 = kutu
                if mevcut_asama == "KAYIT":
                    renk, yazi = (56, 189, 248), "Yuz Hazir"
                elif mevcut_asama == "KILITLI":
                    kalan = KILIT_BEKLEME - (time.time() - kilit_t)
                    if kalan > 0:
                        renk, yazi = (245, 158, 11), f"Tarama basliyor ({kalan:.1f}s)"
                    elif eslesme >= ESIK_DEGER:
                        renk, yazi = (34, 197, 94), f"Eslesme: %{int(eslesme * 100)} - Dogrulaniyor"
                    else:
                        renk, yazi = (239, 68, 68), f"Taninmayan Yuz (%{int(eslesme * 100)})"
                elif mevcut_asama == "ACILDI":
                    renk, yazi = (34, 197, 94), "Kilit Acildi"
                else:
                    renk, yazi = (148, 163, 184), "Yuz Kaydedildi"

                cv2.rectangle(rgb, (x1, y1), (x2, y2), renk, 2)
                cv2.putText(
                    rgb, yazi, (x1, max(24, y1 - 10)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.65, renk, 2, cv2.LINE_AA
                )

            with veri_kilidi:
                durum["kare_rgb"] = rgb
                durum["ham_kare"] = ham_kopya
                durum["yuz_var"] = yuz_var
                durum["anlik_imza"] = imza
                durum["anlik_kutu"] = kutu
                durum["eslesme"] = eslesme

            time.sleep(0.01)

    except Exception as hata:
        with veri_kilidi:
            durum["kamera_bilgi"] = f"Kamera Hatası: {hata}"
    finally:
        if cap is not None:
            cap.release()


def yuz_kaydet():
    global kayit_foto_ref
    with veri_kilidi:
        if not durum["yuz_var"] or durum["anlik_imza"] is None or durum["ham_kare"] is None:
            messagebox.showwarning("Yüz Bulunamadı", "Lütfen yüzünü kameraya düz gösterip tekrar dene!")
            return

        ham = durum["ham_kare"].copy()
        kutu = durum["anlik_kutu"]
        durum["kayitli_imza"] = durum["anlik_imza"]
        durum["asama"] = "SIFRE_GIR"

    cv2.imwrite(KAYIT_DOSYASI, ham)

    if kutu is not None:
        x1, y1, x2, y2 = kutu
        onizleme_bgr = ham[max(0, y1 - 15):y2 + 15, max(0, x1 - 15):x2 + 15]
        if onizleme_bgr.size == 0:
            onizleme_bgr = ham
    else:
        onizleme_bgr = ham

    onizleme_rgb = cv2.cvtColor(onizleme_bgr, cv2.COLOR_BGR2RGB)
    img = Image.fromarray(onizleme_rgb).resize((100, 100))
    kayit_foto_ref = ImageTk.PhotoImage(img)
    kayit_foto_etiketi.config(image=kayit_foto_ref, text="")

    panel_guncelle()


def bilgileri_kilitle(event=None):
    global dogrulama_baslangic
    k_adi = kullanici_kutusu.get().strip()
    parola = sifre_kutusu.get().strip()

    if not k_adi or not parola:
        messagebox.showwarning("Eksik Bilgi", "Lütfen Ege Ders kullanıcı adı/kimlik ve şifre alanlarını doldur!")
        return

    dogrulama_baslangic = None
    with veri_kilidi:
        durum["kullanici_adi"] = k_adi
        durum["sifre"] = parola
        durum["kilit_zamani"] = time.time()
        durum["tarayici_durum"] = ""
        durum["asama"] = "KILITLI"

    kullanici_kutusu.delete(0, tk.END)
    sifre_kutusu.delete(0, tk.END)
    panel_guncelle()


def tekrar_kilitle():
    global dogrulama_baslangic
    dogrulama_baslangic = None
    with veri_kilidi:
        durum["kilit_zamani"] = time.time()
        durum["tarayici_durum"] = ""
        durum["asama"] = "KILITLI"
    panel_guncelle()


def sifirla():
    global dogrulama_baslangic, kayit_foto_ref
    dogrulama_baslangic = None
    with veri_kilidi:
        durum["asama"] = "KAYIT"
        durum["kayitli_imza"] = None
        durum["kullanici_adi"] = ""
        durum["sifre"] = ""
        durum["eslesme"] = 0.0
        durum["tarayici_durum"] = ""
    kayit_foto_ref = None
    kayit_foto_etiketi.config(image="", text="Kayıtlı\nYüz Yok")
    panel_guncelle()


def panel_guncelle():
    with veri_kilidi:
        asama = durum["asama"]
        k_adi = durum["kullanici_adi"]

    for cerceve in (cerceve_kayit, cerceve_sifre, cerceve_kilitli, cerceve_acildi):
        cerceve.pack_forget()

    if asama == "KAYIT":
        asama_etiketi.config(text="1. ADIM: YÜZ KAYDI", fg="#38bdf8")
        cerceve_kayit.pack(fill="x", pady=6)
    elif asama == "SIFRE_GIR":
        asama_etiketi.config(text="2. ADIM: EGE DERS BİLGİLERİ", fg="#facc15")
        cerceve_sifre.pack(fill="x", pady=6)
        kullanici_kutusu.focus_set()
    elif asama == "KILITLI":
        asama_etiketi.config(text="3. ADIM: KİLİTLİ — YÜZÜNÜ GÖSTER", fg="#ef4444")
        cerceve_kilitli.pack(fill="x", pady=6)
    elif asama == "ACILDI":
        asama_etiketi.config(text="4. ADIM: DOĞRULANDI ✓", fg="#22c55e")
        acilan_kullanici_etiketi.config(text=f"Hesap: {k_adi}")
        cerceve_acildi.pack(fill="x", pady=6)


def ekran_guncelle():
    global ekran_foto_ref, dogrulama_baslangic

    if not calisiyor:
        return

    with veri_kilidi:
        kare_rgb = durum["kare_rgb"]
        asama = durum["asama"]
        yuz_var = durum["yuz_var"]
        eslesme = durum["eslesme"]
        kilit_t = durum["kilit_zamani"]
        bilgi = durum["kamera_bilgi"]
        t_durum = durum["tarayici_durum"]
        k_adi = durum["kullanici_adi"]
        parola = durum["sifre"]

    if kare_rgb is not None:
        img = Image.fromarray(kare_rgb).resize((520, 390))
        ekran_foto_ref = ImageTk.PhotoImage(img)
        kamera_etiketi.config(image=ekran_foto_ref, text="")
    else:
        kamera_etiketi.config(image="", text=bilgi)

    if asama == "KILITLI":
        kalan = KILIT_BEKLEME - (time.time() - kilit_t)
        if kalan > 0:
            kilit_alt_etiket.config(
                text=f"Kilitlendi! Tarama {kalan:.1f} sn sonra başlıyor...",
                fg="#f59e0b",
            )
            dogrulama_baslangic = None
        elif yuz_var and eslesme >= ESIK_DEGER:
            if dogrulama_baslangic is None:
                dogrulama_baslangic = time.time()
            gecen = time.time() - dogrulama_baslangic
            kilit_alt_etiket.config(
                text=f"Doğru yüz algılandı (%{int(eslesme * 100)}) — Ege Ders açılıyor...",
                fg="#22c55e",
            )
            if gecen >= DOGRULAMA_SURESI:
                with veri_kilidi:
                    durum["asama"] = "ACILDI"
                panel_guncelle()
                threading.Thread(
                    target=egeders_otomatik_giris_thread,
                    args=(k_adi, parola),
                    daemon=True,
                ).start()
        else:
            dogrulama_baslangic = None
            if yuz_var:
                kilit_alt_etiket.config(
                    text=f"Yüz eşleşmedi (%{int(eslesme * 100)}) — Kayıtlı yüzü göster",
                    fg="#ef4444",
                )
            else:
                kilit_alt_etiket.config(
                    text="Yüzünü kameraya göster...",
                    fg="#cbd5e1",
                )

    if asama == "ACILDI":
        tarayici_durum_etiketi.config(text=t_durum)

    alt_durum_etiketi.config(text=f"Thread Durumu: {bilgi.splitlines()[0]}")
    pencere.after(30, ekran_guncelle)


def kapatirken():
    global calisiyor
    calisiyor = False
    pencere.destroy()


pencere = tk.Tk()
pencere.title("Yüz Tanımalı Ege Ders Kilidi")
pencere.geometry("900x530")
pencere.configure(bg="#0b1120")
pencere.protocol("WM_DELETE_WINDOW", kapatirken)

ust_bar = tk.Frame(pencere, bg="#0b1120")
ust_bar.pack(fill="x", padx=20, pady=(12, 6))

tk.Label(
    ust_bar, text="Yüz Tanımalı Ege Ders Kilidi",
    bg="#0b1120", fg="#f8fafc", font=("Segoe UI", 16, "bold")
).pack(side="left")

asama_etiketi = tk.Label(ust_bar, text="", bg="#0b1120", font=("Segoe UI", 12, "bold"))
asama_etiketi.pack(side="right")

ana_cerceve = tk.Frame(pencere, bg="#0b1120")
ana_cerceve.pack(fill="both", expand=True, padx=20, pady=6)

kamera_cerceve = tk.Frame(ana_cerceve, width=520, height=390, bg="#0f172a")
kamera_cerceve.pack(side="left", padx=(0, 16))
kamera_cerceve.pack_propagate(False)

kamera_etiketi = tk.Label(
    kamera_cerceve, text="Kamera açılıyor...", bg="#0f172a", fg="#94a3b8",
    font=("Segoe UI", 11), wraplength=460, justify="center"
)
kamera_etiketi.pack(fill="both", expand=True)

sag_panel = tk.Frame(ana_cerceve, bg="#111827", padx=16, pady=12, highlightbackground="#1e293b", highlightthickness=1)
sag_panel.pack(side="right", fill="both", expand=True)

kayit_foto_etiketi = tk.Label(
    sag_panel, text="Kayıtlı\nYüz Yok", bg="#1e293b", fg="#64748b",
    font=("Segoe UI", 9), width=13, height=5
)
kayit_foto_etiketi.pack(pady=(0, 8))

cerceve_kayit = tk.Frame(sag_panel, bg="#111827")
tk.Label(
    cerceve_kayit,
    text="Kameraya düz bakıp yüzünün\nfotoğrafını çek ve kaydet.",
    bg="#111827", fg="#cbd5e1", font=("Segoe UI", 10), justify="center"
).pack(pady=(0, 12))
tk.Button(
    cerceve_kayit, text="📸 Fotoğraf Çek ve Kaydet", command=yuz_kaydet,
    bg="#2563eb", fg="white", font=("Segoe UI", 11, "bold"),
    padx=14, pady=10, relief="flat", cursor="hand2"
).pack(fill="x")

cerceve_sifre = tk.Frame(sag_panel, bg="#111827")
tk.Label(
    cerceve_sifre, text="Ege Ders Kullanıcı Adı / Kimlik No:",
    bg="#111827", fg="#cbd5e1", font=("Segoe UI", 9, "bold"), anchor="w"
).pack(fill="x")
kullanici_kutusu = tk.Entry(
    cerceve_sifre, font=("Segoe UI", 12),
    bg="#1e293b", fg="#f8fafc", insertbackground="white", relief="flat"
)
kullanici_kutusu.pack(fill="x", ipady=5, pady=(2, 8))

tk.Label(
    cerceve_sifre, text="Ege Ders Şifresi:",
    bg="#111827", fg="#cbd5e1", font=("Segoe UI", 9, "bold"), anchor="w"
).pack(fill="x")
sifre_kutusu = tk.Entry(
    cerceve_sifre, font=("Segoe UI", 12), show="•",
    bg="#1e293b", fg="#f8fafc", insertbackground="white", relief="flat"
)
sifre_kutusu.pack(fill="x", ipady=5, pady=(2, 12))
sifre_kutusu.bind("<Return>", bilgileri_kilitle)

tk.Button(
    cerceve_sifre, text="🔒 Bilgileri Kilitle", command=bilgileri_kilitle,
    bg="#eab308", fg="#0f172a", font=("Segoe UI", 11, "bold"),
    padx=14, pady=9, relief="flat", cursor="hand2"
).pack(fill="x")

cerceve_kilitli = tk.Frame(sag_panel, bg="#111827")
tk.Label(
    cerceve_kilitli, text="🔒 EGE DERS KİLİTLİ", bg="#111827", fg="#ef4444",
    font=("Segoe UI", 17, "bold")
).pack(pady=(4, 4))
tk.Label(
    cerceve_kilitli, text="••••••••", bg="#1e293b", fg="#94a3b8",
    font=("Segoe UI", 20, "bold"), pady=6
).pack(fill="x", pady=6)
kilit_alt_etiket = tk.Label(
    cerceve_kilitli, text="Yüzünü göster...", bg="#111827", fg="#cbd5e1",
    font=("Segoe UI", 10, "bold"), wraplength=270, justify="center"
)
kilit_alt_etiket.pack(pady=6)

cerceve_acildi = tk.Frame(sag_panel, bg="#111827")
tk.Label(
    cerceve_acildi, text="🔓 KİLİT AÇILDI!", bg="#111827", fg="#22c55e",
    font=("Segoe UI", 17, "bold")
).pack(pady=(2, 4))
acilan_kullanici_etiketi = tk.Label(
    cerceve_acildi, text="", bg="#052e16", fg="#4ade80",
    font=("Segoe UI", 11, "bold"), pady=6
)
acilan_kullanici_etiketi.pack(fill="x", pady=4)
tarayici_durum_etiketi = tk.Label(
    cerceve_acildi, text="", bg="#111827", fg="#38bdf8",
    font=("Segoe UI", 9, "bold"), wraplength=270, justify="center"
)
tarayici_durum_etiketi.pack(pady=4)
tk.Button(
    cerceve_acildi, text="🔒 Tekrar Kilitle", command=tekrar_kilitle,
    bg="#2563eb", fg="white", font=("Segoe UI", 10, "bold"),
    pady=7, relief="flat", cursor="hand2"
).pack(fill="x", pady=(6, 0))

tk.Button(
    sag_panel, text="↺ Sıfırla (Yeni Yüz Kaydet)", command=sifirla,
    bg="#334155", fg="#e2e8f0", font=("Segoe UI", 9),
    pady=5, relief="flat", cursor="hand2"
).pack(side="bottom", fill="x")

alt_durum_etiketi = tk.Label(pencere, text="", bg="#0b1120", fg="#64748b", font=("Segoe UI", 9))
alt_durum_etiketi.pack(pady=(0, 8))

panel_guncelle()

kamera_thread = threading.Thread(target=kamera_tarama_thread, daemon=True)
kamera_thread.start()

ekran_guncelle()
pencere.mainloop()