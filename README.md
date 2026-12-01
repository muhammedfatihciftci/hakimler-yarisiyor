# Hukuk Arena

Türkçe hukuk eğitimi ve bilgi yarışması platformu.

## Altyapı

- Supabase: mevcut oyuncu profilleri, soru bankası ve yarışma kuralları.
- Cloudflare Workers: ana uygulama Worker adı **hukuk-arena**.
- GitHub: kaynak kodu ve sürüm yönetimi.

## Dağıtım

Ana site: https://hukuk-arena.avmuhammedfatihciftci.workers.dev/

Yönetim: https://hukuk-arena.avmuhammedfatihciftci.workers.dev/admin

Yeni sürümleri `hukuk-arena` adlı ana Worker'a dağıtın. Eski `hakimler-yarisiyor` Worker'ı yalnızca eski adresi ve tarayıcıya bağlı mevcut oturumlara erişimi korumak amacıyla ana Worker'a service binding üzerinden istek iletir; uygulama kodunu bu uyumluluk Worker'ına dağıtmayın.

Supabase proje referansı ve oturum depolama anahtarları değişmemiştir. Yeni hostname tarayıcıda farklı bir origin olduğundan mevcut yerel oturumlar otomatik taşınmaz; mevcut oyuncular eski adresi kullanabilir.

GitHub, Supabase ve ana Cloudflare Worker proje adları `hukuk-arena` olarak doğrulanmıştır.

## Güvenlik

Gizli anahtarlar, giriş bilgileri, kaynak PDF dosyaları ve özel OCR metinleri bu depoya eklenmemelidir. Gerçek oyuncu ve yönetici oturumlarıyla uçtan uca testler tamamlanmalıdır.
