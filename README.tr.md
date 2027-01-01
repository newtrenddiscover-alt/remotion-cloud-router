# remotion-cloud-router

[Remotion](https://www.remotion.dev) videonu kiralık bir [Runpod](https://runpod.io?ref=tn5iu6k6) ekran kartında 4K çizer, MP4'ü sana indirir ve kartı siler.

[English](README.md)

```bash
git clone https://github.com/newtrenddiscover-alt/remotion-cloud-router
cd remotion-cloud-router
cp .env.example .env          # içine Runpod API anahtarını yaz
python router.py plan         # ücretsiz: stoktaki kartlar ve bütçenin kaç dakika yettiği
python router.py render --dir example --comp Main --out example.mp4
```

Kod bilmiyor musun? Bu sayfanın linkini bilgisayarında çalışan yapay zekâ aracına (Claude Code, Codex, Antigravity) ver ve "Bu sistemi benim projeme kur" yaz. [AGENTS.md](AGENTS.md) dosyasındaki adımları izler. Runpod anahtarını `.env` dosyasına kendin yaz, sohbete yapıştırma.

Gerekenler: Python 3.10 ya da üstü ve bir Runpod anahtarı. Node, Docker, AWS ya da ekran kartı gerekmez. Windows'ta `cp` yerine `copy` yaz.

## Gerçek bir deneme

Bu depodaki örnek (90 kare, 3840x2160, 30 fps), 1 Ocak 2027:

```text
12:20:23 project packed: 0.0 MB
12:20:26 pod i0n5pnl50s0x6w | NVIDIA RTX A4000 | 8 vCPU | $0.25/hour | lives at most 11 min ($0.05)
12:20:43 pod ready after 19 s, uploading
   09:20:29 installing system packages
   09:21:30 installing the project
   09:22:06 Chrome paints with: ANGLE (NVIDIA Corporation, NVIDIA RTX A4000/PCIe/SSE2, OpenGL ES 3.2)
   09:22:07 Main: 90 frames, 3840x2160, 30 fps, Remotion 4.0.548
   09:22:07 NVIDIA RTX A4000 | drawing on the GPU | 6.8 CPU cores | 3 processes x 6 tabs
   09:22:19 estimate $0.012, limit $0.05
   09:22:27 frames 60-89 ok, 3.7 fps | 90/90
12:22:33 pod deleted and checked
12:22:33 DONE example.mp4 | 90 frames, 3840x2160, bt709 | drawn on the GPU at 4.41 fps | 2.1 min, about $0.009
```

Kısa videoda sürenin çoğu kurulumdur. Uzun videoda kart daha verimli çalışır: bu aracın çıktığı programla 15.000-17.000 karelik 4K derslerimiz yaklaşık 9 dakikada, tanesi 0,08-0,10 $ arasında çizildi.

## Kendi projen

```bash
python router.py render --dir ../videom --comp Kompozisyonum --out videom.mp4
```

| Seçenek | Ne yapar |
|---|---|
| `--max-usd 0.50` | Bu iş en çok kaça mal olabilir. `.env` içinde de ayarlanır. |
| `--max-hourly 0.75` | Kiralanacak en pahalı kart, saatlik dolar. |
| `--frames 0-89` | Yalnızca bu kareleri çizer. Önce bununla dene. |
| `--scale 2` | 1080p kompozisyonu 4K çizer. |
| `--props props.json` | Kompozisyona verilecek değerler. |
| `--gpu "RTX A5000"` | Yalnızca adında bu yazı geçen kartlar. |
| `--no-audio` | Ses kanalını atlar. |
| `--crf 19` | H.264 kalitesi. Küçük sayı daha iyi, dosya daha büyük. |

`python router.py clean` bu aracın açık bıraktığı pod'ları siler. Yalnızca adı `rcr-` ile başlayanlara dokunur.

## Senin yerine ne yapar

- **Ekran kartıyla çizer.** Chrome `--gl=angle-egl` ile açılır. Çizimden önce Chrome'un hangi aygıtla çizdiği sorulur ve ekrana yazılır. Bir RTX 4090 pod'umuzda aynı 4K ders böyle saniyede 21 kare, işlemciyle 7 kare çizildi. Senin hızın kompozisyona ve kartın işlemci çekirdeklerine bağlıdır.
- **İşi böler.** Birkaç Remotion süreci en çok 300 karelik parçalar çizer. Bozulan parça en çok üç kez yeniden denenir. Parçalar yeniden kodlanmadan birleşir.
- **Bütçende durur.** İlk 60 kare tek başına çizilir. Kalanın tahmini `--max-usd` değerini aşarsa orada durur.
- **Sonucu kontrol eder.** `ffprobe` her parçanın ve son dosyanın karelerini sayar. İndirilen dosya SHA-256 ile doğrulanır.
- **Renkleri korur.** Çıktı bt709'dur. 4.0.424'ten eski Remotion bazı dosyaları bt601 olduğu hâlde bt709 diye etiketler; etiket düzeltilir.
- **Kartı her durumda siler.** Aşağıda.

## Kartı silen dört önlem

Açık unutulan kart para yazmaya devam eder:

1. `router.py` iş bitince, hata verince ve Ctrl+C'de pod'u siler, sonra gerçekten silindi mi diye Runpod'a sorar.
2. Süre dolunca pod kendini siler, bilgisayarın kapalı olsa bile.
3. Runpod, pod açılırken verilen saatte (`stopAt`) onu durdurur.
4. `python router.py clean`.

Hiçbiri işe yaramazsa [pod sayfana](https://console.runpod.io/pods) bağlantı veren bir uyarı görürsün.

## Runpod şablonu (Python gerekmez)

[**Şablonu Runpod'da aç**](https://console.runpod.io/deploy?template=5ceca5259y&ref=tn5iu6k6)

Şu değişkenleri doldurup başlat:

| Değişken | Anlamı |
|---|---|
| `PROJECT_URL` | Remotion projenin herkese açık git adresi. Dal ya da etiket için sonuna `#dal` ekle. |
| `COMPOSITION` | Kompozisyon adı. |
| `PROJECT_DIR` | Proje deponun en üstünde değilse klasörü. |
| `FRAMES`, `SCALE`, `PROPS` | İsteğe bağlı: `0-89`, `2`, `{"title":"Merhaba"}` |
| `KEEP_MINUTES` | Biten video seni kaç dakika beklesin. Varsayılan 30. |
| `MAX_MINUTES` | Bitse de bitmese de pod bu kadar dakika sonra kendini siler. Varsayılan 60. |

Pod'un kayıt ekranında (Logs) ilerlemeyi ve indirme düğmesini gösteren özel bir bağlantı yazar. Süre dolmadan videoyu indir: dosya pod'la birlikte silinir.

## Güvenlik

- API anahtarın bilgisayarında kalır, pod'a gönderilmez.
- `.env` dosyaları, `.npmrc`, `*.pem`, `*.key`, `.git` ve `node_modules` yüklenmez. Klasördeki diğer her şey yüklenir, önce bir bak.
- Yükleme, durum ve indirme her seferinde yeniden üretilen bir şifre ister.
- Pod, projenin kurulum betiklerini çalıştırır. Yalnızca güvendiğin projeyi çizdir.

## Sınırlar

- Yalnızca Remotion. HyperFrames ve diğer araçlar desteklenmiyor.
- npm projeleri. Saydam zemin yok, çıktı H.264 MP4.
- Tutar, saatlik fiyat çarpı pod'un ömrüdür ve burada hesaplanır. Kesin tutar Runpod fatura sayfandadır.

Remotion'ın kendi [lisansı](https://www.remotion.dev/license) var; belli büyüklüğün üstündeki şirketler ücretli lisans almalı. Bu araç MIT lisanslıdır, Remotion ve Runpod ile bağlantısı yoktur.

Buradaki Runpod bağlantıları yönlendirme linkidir. Google ile ilk kez üye olup en az 10 $ yükleyene en az 5 $ kredi gelir, bize de gelir ([şartlar](https://docs.runpod.io/accounts-billing/referrals)).
