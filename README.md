# Claude Limit

Claude kullanım limitlerini (5 saatlik oturum, haftalık, Fable) Windows görev çubuğunda canlı gösteren küçük bir tepsi uygulaması.

![Claude Limit açılır penceresi](docs/ekran.png)

- Simgedeki sayı: 5 saatlik oturumun yüzdesi. Renk en kritik limite göre değişir.
- Sol tık: tüm limitler, sıfırlanma sayaçları ve tempo çizgisi.
- %80 ve %95'te Windows bildirimi.

## Kurulum (Windows)

1. Python 3 kurulu olmalı: https://www.python.org/downloads/ (kurarken "Add to PATH" işaretli olsun).
2. Depoyu indir: **Code → Download ZIP** ya da `git clone`, ardından kalıcı bir klasöre çıkar.
3. `kur.bat` dosyasına çift tıkla.
4. Açılan pencereden Claude hesabına bir kez giriş yap.
5. Simgeye sağ tıkla → **Windows ile başlat**.

Ayrıntılar için `BENIOKU.txt`. Sorun olursa `hata_ayikla.bat` ile çalıştır.

## Notlar

Veri, claude.ai/settings/usage sayfasını besleyen resmi olmayan kaynaktan kullanıcının kendi oturumuyla alınır. Giriş bilgileri yalnızca bilgisayardaki `%LOCALAPPDATA%\ClaudeLimit` profilinde saklanır; depoda hiçbir kişisel veri yoktur. Anthropic bu kaynağı değiştirirse güncelleme gerekebilir. Bu proje Anthropic ile ilişkili değildir.

## Lisans

MIT. Ayrıntılar için `LICENSE` dosyasına bakın.
