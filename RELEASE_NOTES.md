[lang:ru]
• Исправлена авторизация OneDrive и других многошаговых OAuth-провайдеров через `--non-interactive --continue` (выбор типа аккаунта и диска OneDrive в доступном диалоге, запись ошибок OAuth в error.log, исправлена маршрутизация Koofr/SugarSync/Zoho и включён `--obscure`).
• Поддержка монтирования облака в локальную папку Windows (как в Air Live Drive) и монтирования конкретной подпапки облака в качестве корня, с автозапоминанием, поддержкой контекстного меню Проводника и увеличенным таймаутом подключения (до 24 с).
• Полностью обновлена встроенная справка (help_ru.html, help_en.html, help_tr.html): добавлены разделы про синхронизацию с папкой ПК, поиск дубликатов, режимы Google Диска, шифрование crypt, OneDrive/Mail.ru, монтирование в папку/подпапку и вкладку «Передача и диски».

[lang:en]
• Fixed OneDrive and multi-step OAuth provider setup via `--non-interactive --continue` (accessible choice dialog when multiple OneDrive types/drives exist, full OAuth errors logged to error.log, proper Koofr/SugarSync/Zoho routing, and `--obscure`).
• Added mounting clouds to a local Windows folder path (as in Air Live Drive) and mounting a specific cloud subfolder as root, with saved state restore, Windows Explorer link menu support, and extended mount timeout (24s).
• Completely updated built-in Help (help_ru.html, help_en.html, help_tr.html) covering PC folder sync, duplicate finder, Google Drive views, crypt drives, OneDrive/Mail.ru notes, folder/subfolder mounts, and Transfers & Drives settings.

[lang:tr]
• OneDrive ve çok adımlı OAuth sağlayıcıları `--non-interactive --continue` akışıyla düzeltildi (birden fazla OneDrive türü/sürücüsü varsa erişilebilir seçim penceresi, OAuth hatalarının error.log dosyasına kaydı, Koofr/SugarSync/Zoho yönlendirmesi ve `--obscure`).
• Bulutları yerel bir Windows klasörüne bağlama (Air Live Drive benzeri) ve bulut içindeki belirli bir alt klasörü bağlama eklendi; durum hatırlama, Gezgin bağlantı menüsü desteği ve 24 sn bağlanma zaman aşımı sağlandı.
• Dahili yardım dosyaları (help_ru.html, help_en.html, help_tr.html) PC eşitleme, yinelenenler, Google Drive görünümleri, crypt, OneDrive/Mail.ru notları, klasör/alt klasör bağlama ve Aktarım/Sürücü ayarlarıyla tamamen güncellendi.
