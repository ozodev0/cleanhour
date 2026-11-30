# CleanHour – Türkiye saatlik karbon yoğunluğu

Türkiye elektrik şebekesinin **günün hangi saatinde ne kadar "kirli"** olduğunu gösteren küçük bir demo.
EPİAŞ Şeffaflık Platformu'ndan son 30 günün kaynak bazlı gerçek zamanlı üretim verisini çeker,
saatlik karbon yoğunluğunu (gCO₂/kWh) hesaplar ve bunu üç zamanlı elektrik tarifesiyle yan yana gösterir.

## Dosyalar

| Dosya | Görev |
|---|---|
| `fetch.py` | EPİAŞ'tan veriyi çeker (eptr2), hesaplar, `data.json` yazar ve özeti terminale basar |
| `data.json` | Hesaplanan çıktı; `index.html` bunu okur |
| `index.html` | Tek dosyalık statik sayfa (harici kütüphane yok) |
| `.env.example` | Kimlik bilgisi şablonu. Gerçek `.env` `.gitignore`'da, **asla commit edilmez** |

## Çalıştırma

1. EPİAŞ Şeffaflık Platformu'nda ücretsiz hesap açın: <https://kayit.epias.com.tr>
2. Kurulum:
   ```bash
   python -m venv .venv
   # Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
   pip install -r requirements.txt
   ```
3. `.env.example` dosyasını `.env` adıyla kopyalayın ve bilgilerinizi girin:
   ```
   EPTR_USERNAME=eposta@ornek.com
   EPTR_PASSWORD=sifreniz
   ```
4. Veriyi çekin:
   ```bash
   python fetch.py
   ```
   Bu komut dünü son gün sayarak 30 tam günü çeker, `data.json` dosyasını yazar ve şunları yazdırır:
   saat bazında ortalama/min/maks CI, 30 günlük ortalama, 17–22 ile 10–15 ortalamaları arasındaki fark.
5. Sayfayı yerelde açın. `fetch()` çağrısı `file://` üzerinden çalışmadığı için küçük bir sunucu gerekir:
   ```bash
   python -m http.server 8000
   # → http://localhost:8000
   ```

## GitHub Pages'te yayınlama

```bash
git add .            # .env, .gitignore sayesinde dışarıda kalır
git commit -m "CleanHour demo"
git remote add origin https://github.com/<kullanici>/cleanhour.git
git push -u origin main
```
GitHub'da **Settings → Pages → Source: Deploy from a branch → `main` / `(root)`** seçin.
Sayfa birkaç dakika içinde `https://<kullanici>.github.io/cleanhour/` adresinde yayında olur.
`data.json` repoda bulunmalı: Pages statik çalışır ve veriyi tarayıcıda çekmez.
Veriyi güncellemek için `python fetch.py` komutunu yeniden çalıştırıp `data.json`'ı commit edin.
(`.nojekyll` dosyası Jekyll işlemesini kapatır.)

## Yöntem

Her saat *h* için:

```
CI(h) = Σ üretim_kaynak(h) × EF_kaynak / Σ üretim_kaynak(h)
```

Emisyon faktörleri: IPCC AR5 (WG3, Annex III) yaşam döngüsü medyanları, gCO₂eq/kWh:

Üretim iki veri setinin saatlik toplamıdır: **lisanslı** santraller (`rt-gen`, gerçek zamanlı üretim) ve **lisanssız** santraller (`ren-ul-gen`, YEKDEM lisanssız üretim miktarı; çatı ve küçük GES'lerin çoğu burada). Lisanssız veri olmadan güneş payı çok düşük görünür ve profil yanıltıcı biçimde düz çıkar. Lisanssız veri yaklaşık bir ay gecikmeli yayımlandığı için `fetch.py` dönemi, lisanssız verinin bulunduğu son 30 tam gün olarak seçer; ayrıca Temmuz 2026'yı da karşılaştırma için hesaplar (`data.json` → `summer`).

| Grup | rt-gen sütunları | ren-ul-gen sütunları | EF |
|---|---|---|---|
| Kömür | `lignite`, `blackCoal`, `importCoal`, `asphaltiteCoal` | – | 820 |
| Doğalgaz | `naturalGas`, `lng` | – | 490 |
| Güneş | `sun` | `gunes` | 45 |
| Rüzgar | `wind` | `ruzgar` | 11 |
| Hidro | `dammedHydro`, `river` | `kanalTipi` | 24 |
| Jeotermal | `geothermal` | – | 38 |
| Biyokütle | `biomass` | `biyokutle`, `biyogaz` | 230 |

### "Diğer" kaynaklar

Yukarıdaki listede olmayan üretim sütunları **"diğer"** sayılır. Bunlar tipik olarak
fuel-oil (`fueloil`), nafta (`naphta`), motorin (`gasOil`), atık ısı (`wasteheat`), nükleer ve diğer
kalemlerdir. Bu kaynaklar için tanımlı bir EF olmadığından **CI, sınıflandırılmış üretim üzerinden
hesaplanır**: "diğer" hem paydan hem paydadan çıkarılır. "Diğer"in toplam üretimdeki payı ve hangi
sütunlardan oluştuğu `data.json` içinde (`mix_share_pct.diğer`, `other_columns`) raporlanır ve
terminale yazdırılır. Pay genellikle %1'in altındadır. Nükleer üretim arttıkça bu varsayım
gözden geçirilmelidir (AR5 medyanı 12 g/kWh).

Diğer notlar:
- `importExport` (dış ticaret) ve `total` üretim olarak sayılmaz. CI yalnızca yurt içi üretime aittir.
- Aynı zaman damgasına sahip yinelenen satırlar atılır, negatif değerler 0'a kırpılır.
- Saat dilimi EPİAŞ'ın verdiği gibidir (TSİ, UTC+3).
- Tarife bantları (gece 22–06 3,26 TL, gündüz 06–17 4,92 TL, puant 17–22 7,00 TL) sayfada sabit
  olarak tanımlıdır. Güncel EPDK tarifesiyle karşılaştırıp gerekirse `index.html`'de güncelleyin.

---
Veri: EPİAŞ Şeffaflık Platformu; emisyon faktörleri: IPCC AR5
