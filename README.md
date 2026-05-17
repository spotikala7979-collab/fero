---
title: Fero Radar
emoji: 🎯
colorFrom: green
colorTo: blue
sdk: docker
pinned: false
app_port: 7860
---

# Fero Radar v3

Canlı Binance futures pump/radar ve whale dashboard uygulaması.

Bu sürüm iki şekilde çalışabilir:

1. **Local monolith mod**: API, frontend, radar collector ve whale collector aynı Python process'i içinde çalışır. En kolay Windows VPS kullanımıdır.
2. **v3 production mod**: API ve collector'lar ayrı servislerdir; ortak state Redis üzerinde tutulur. Daha dayanıklı ve ölçeklenebilir önerilen mimaridir.

> Finansal tavsiye değildir. Bu uygulama yalnızca piyasa hareketlerini izlemek için teknik bir dashboard sağlar.

---

## Mimari

```text
Fero Radar v3
├─ web / FastAPI
│  ├─ frontend HTML/CSS/JS
│  ├─ /api/radar
│  ├─ /api/whale
│  └─ /health
├─ radar-worker
│  └─ Binance futures 24hr ticker polling
├─ whale-worker
│  └─ Binance websocket aggTrade + liquidation stream
└─ Redis
   ├─ live collector metadata
   ├─ radar signal history
   ├─ whale events
   └─ short rolling buffers
```

### Neden v3 daha iyi?

- API restart olursa collector mimarisi bozulmaz.
- Worker servisleri ayrı ayrı izlenebilir ve yeniden başlatılabilir.
- State sadece RAM'de kalmaz; Redis üzerinden servisler arası paylaşılır.
- `uvicorn --workers` kaynaklı çoklu collector başlatma riski ortadan kalkar.
- `/health` artık backend ve collector canlılığını ayrı ayrı gösterir.

---

## Hızlı başlangıç: Docker Compose önerilen yol

Docker ve Docker Compose kuruluysa:

```bash
docker compose up -d --build
```

Aç:

```text
http://SUNUCU_IP:8000
http://SUNUCU_IP:8000/whale
http://SUNUCU_IP:8000/health
```

Log görmek için:

```bash
docker compose logs -f web
docker compose logs -f radar-worker
docker compose logs -f whale-worker
```

Durdurmak için:

```bash
docker compose down
```

Redis verisini de silmek için:

```bash
docker compose down -v
```

---

## Windows kolay mod

Docker kullanmak istemiyorsan `run.bat` çalıştır.

```bat
run.bat
```

Bu modda:

- `STORE_BACKEND=memory`
- `ENABLE_COLLECTORS=true`
- API ve collector'lar aynı process içinde çalışır.

Bu en kolay kurulumdur ama v3 production mimarisi kadar dayanıklı değildir. Tek VPS / kişisel kullanım için uygundur.


---

## macOS / MacBook kolay mod

Windows için `run.bat` korunmuştur. MacBook üzerinde Docker kullanmadan çalıştırmak için bu pakete `run_mac.command` ve `run_mac.sh` eklendi.

Terminal ile:

```bash
cd webapp_fixed
chmod +x run_mac.command run_mac.sh
./run_mac.command
```

Tarayıcı adresi:

```text
http://127.0.0.1:8000
```

8000 portu doluysa:

```bash
APP_PORT=8001 ./run_mac.command
```

macOS güvenlik uyarısı verirse:

```bash
xattr -dr com.apple.quarantine .
chmod +x run_mac.command run_mac.sh
./run_mac.command
```

Daha detaylı Mac yönergeleri için `README_MAC.md` dosyasına bak.

---

## Environment değişkenleri

Örnek ayarlar `.env.example` içinde.

En önemlileri:

| Değişken | Varsayılan | Açıklama |
|---|---:|---|
| `STORE_BACKEND` | `memory` | `memory` veya `redis` |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis bağlantısı |
| `ENABLE_COLLECTORS` | `false` | API process'i içinde collector başlatır mı? |
| `RADAR_POLL_SECONDS` | `1` | Radar REST polling aralığı |
| `WHALE_SYMBOLS` | liste | İzlenen coin listesi |
| `WHALE_MIN_IMPACT` | `0.20` | Whale hareket eşiği |
| `WHALE_MIN_VOL_LIMIT` | `25000` | Minimum hacim filtresi |

Docker Compose modunda `web` için `ENABLE_COLLECTORS=false`; `radar-worker` ve `whale-worker` ayrı servislerdir.

---

## API endpointleri

### Radar

```text
GET /api/radar
```

Döner:

- `live`
- `backend`
- `last_heartbeat`
- `total_pairs`
- `signals`
- `top_activity`
- `last_error`

### Whale

```text
GET /api/whale
```

Döner:

- `live`
- `backend`
- `last_sync`
- `btc_move`
- `events`
- `last_error`

### Health

```text
GET /health
```

Döner:

- store backend sağlığı
- radar collector canlılığı
- whale collector canlılığı
- son hata mesajları

---

## Testler

```bash
python -m pytest -q
```

Testler memory store ile çalışır; Redis gerekmez.

---

## Production notları

- Docker Compose kullanırken API servisinde collector çalıştırma: `ENABLE_COLLECTORS=false`.
- `web` servisini birden fazla instance'a çıkarmak mümkündür; collector'ları tek instance bırakmak daha güvenlidir.
- Redis volume açık olduğu için container restart sonrası son state korunur.
- Gerçek public kullanımda `CORS_ORIGINS=*` yerine domain belirt.
- Reverse proxy kullanıyorsan 8000 portunu sadece proxy'ye açman daha güvenlidir.
- Binance bağlantı hatalarını `/health` ve worker loglarından takip et.

---

## Klasör yapısı

```text
app/
├─ api/
│  └─ routes.py
├─ core/
│  ├─ config.py
│  ├─ logging.py
│  └─ store.py
├─ engines/
│  ├─ radar.py
│  └─ whale.py
├─ static/
└─ templates/
collectors/
├─ radar_worker.py
└─ whale_worker.py
tests/
├─ test_radar_logic.py
└─ test_whale_logic.py
```

---

## Mimari puan

Bu sürüm MVP sürümüne göre ciddi şekilde daha sağlamdır.

- Tek VPS pratik kullanım: **8/10**
- Docker + Redis ayrı worker kullanımı: **8.8/10**
- Büyük ürün seviyesi için kalan eksikler: auth, metrics dashboard, alerting, persistent analytics DB, CI/CD.


## BTC kısa vade göstergesi

Üst barda BTCUSDT için iki canlı yüzde değişim gösterilir:

- `5dk`: mevcut BTC fiyatının yaklaşık 5 dakika önceki fiyata göre değişimi
- `15dk`: mevcut BTC fiyatının yaklaşık 15 dakika önceki fiyata göre değişimi

Veri `/api/btc-change` endpointinden gelir ve Binance Futures 1 dakikalık kline verisiyle hesaplanır. API tarafında kısa cache kullanıldığı için sayfa yenilendikçe Binance'a gereksiz istek yağmaz. Pozitif değerler yeşil, negatif değerler kırmızı gösterilir.
