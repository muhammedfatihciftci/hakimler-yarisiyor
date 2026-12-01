# Özel PDF OCR aktarımı

Bu iş akışı kaynak PDF'leri veya soru içeriğini GitHub'a kaydetmez. GitHub Actions loglarında sadece sayısal durum bilgisi bulunur. Kaynaklar Supabase `question-pdfs` özel bucket'ında saklanır.

## İlk kurulum
1. Supabase Auth'ta yalnızca OCR için ayrı, doğrulanmış bir kullanıcı oluşturun. Bu kullanıcıya normal yönetici yetkisi vermeyin. Proje yöneticisi bu UUID'yi `game_private.ocr_importers` tablosunda yetkilendirir.
2. GitHub repository Settings > Secrets and variables > Actions bölümünde OCR hesabının e-posta adresini `OCR_EMAIL`, güçlü parolasını `OCR_PASSWORD` adıyla secret olarak ekleyin. Yönetici hesabını, service_role anahtarını veya veritabanı parolasını kullanmayın.
3. PDF'yi özel bucket'a yükleyin. Pilot dosya: işaretlenmemiş ANAYASA(2).pdf, yükleme adı anayasa.pdf. Dosyanın içeriği değişmemeli; SHA-256 eşleşmesi kontrol edilir.
4. Actions > Private PDF OCR > Run workflow: book=anayasa, pilot_pages=12. Pilot sonuçlarını kaynak görüntülerle kontrol edin.
5. Pilot doğrulandıktan sonra kalan dosyaları aşağıdaki adlarla yükleyip book=all, pilot_pages=0 seçin.

| Orijinal temiz dosya | Bucket nesne adı |
|---|---|
| ANAYASA(2).pdf | anayasa.pdf |
| BORÇLAR(1).pdf | borclar.pdf |
| CEZA GENEL(1).pdf | ceza-genel.pdf |
| CEZA ÖZEL-CMK(1).pdf | cezaozel-cmk.pdf |
| MEDENİ HUKUK(1).pdf | medeni.pdf |
| MEDENİ USUL(1).pdf | medeni-usul.pdf |
| Milletlerarası(1).pdf | milletlerarasi.pdf |
| TİCARET(1).pdf | ticaret.pdf |
| VERGİ(1).pdf | vergi.pdf |
| İCRA VE İFLAS(1).pdf | icra.pdf |
| İDARE(1).pdf | idare.pdf |
| İYUK(1).pdf | iyuk.pdf |
| İŞ(1).pdf | is.pdf |

## Kalite ve durum
- OCR metinleri private DB'de sayfa ve PDF SHA-256 ile tutulur; yeniden çalıştırma mevcut OCR sayfalarını kullanır.
- Başlık, yıl, A–E seçenekleri ve kaynak çözümdeki açık cevap harfi bulunmadan kayıt üretilmez. Eksik adaylar private ocr_review tablosuna gönderilir. OCR'nin hiç tanımadığı soru başlangıçlarını yakalamak için kaynak soru sayısı ve görsel örneklem denetimi ayrıca gerekir.
- Yapısal kontrol hukuki doğruluğu veya karakter düzeyinde kusursuzluğu ispatlamaz. Yeni kayıtlar aktif=false olarak eklenir; otomatik yayın henüz etkin değildir.
- Mevcut sorular, oyuncular ve kupalar değiştirilmez. Olası mükerrerler incelemeye ayrılır.
- Kaynak veya yetkilendirme değişirse yeni hash haritası/izin gerekir.

V2 pilot runs with `pilot_pages>0` sample separated windows near beginning, middle and end. V2 candidates and rejected candidates are saved privately for audit. A full run (`pilot_pages=0`) also defaults to private quality assessment; enable `stage_drafts` only after reviewing quality. Existing drafts and OCR v1 pages are preserved.
