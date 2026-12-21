[lang:ru]
• В комплект программы возвращён стабильный релиз rclone v1.76.1, а в Настройках добавлен выбор ветки обновлений rclone (Релизная / Бета) с возможностью переключения и отката между ветками.
• Исправлена критическая ошибка при добавлении MEGA (UnboundLocalError в add_mega) и другие скрытые конфликты локальных переменных перевода, улучшена диагностика ошибки 401 при входе в Mail.ru (использован --obscure).
• Google Диск: добавлено подменю «Вид → Google Диск» («Мой диск», «Доступные мне», «Избранные», «Корзина Google Диска»), восстановление файлов из корзины (untrash), просмотр общих дисков Google Workspace и настройка форматов экспорта Google Документов.
• Добавлены удаление навсегда (Shift+Delete, мимо корзины для Яндекс.Диска, Google Диска и MEGA), синхронизация с папкой ПК (sync), поиск/очистка дубликатов (dedupe по имени или хешу), контрольные суммы в «Свойствах», отзыв публичной ссылки (--unlink) и ссылки со сроком действия (--expire).
• В Настройки добавлена вкладка «Передача и диски» (ограничение скорости, число потоков, режим и размер кэша VFS при монтировании, пауза после загрузки на Яндекс.Диск для крупных файлов). В Управлении аккаунтами добавлено создание зашифрованного диска (crypt).

[lang:en]
• Restored stable rclone v1.76.1 in the release bundle and added an rclone update channel selector (Release / Beta) in Settings with full switching and downgrade support.
• Fixed a crash when adding MEGA (UnboundLocalError in add_mega) and similar hidden gettext shadowing bugs across the codebase, and improved Mail.ru 401 app-password error reporting (--obscure).
• Google Drive: added View → Google Drive submenu (My Drive, Shared with me, Starred, Trash), restoring items from trash (untrash), listing Google Workspace Shared Drives, and configurable Google Docs export formats.
• Added permanent deletion (Shift+Delete bypassing trash for Yandex Disk, Google Drive, and MEGA), PC folder sync, duplicate finder/cleaner (dedupe by name or hash), file checksums in Properties, public link removal (--unlink), and expiring public links (--expire).
• Added a Transfers & Drives Settings tab (bandwidth limit, transfer concurrency, VFS cache mode/max size, Yandex post-upload wait) and encrypted drive (crypt) creation in Accounts management.

[lang:tr]
• Pakette kararlı rclone v1.76.1 sürümüne dönüldü ve Ayarlara sürüm geçişi ve geri alma destekli rclone güncelleme kanalı seçimi (Kararlı / Beta) eklendi.
• MEGA eklerken oluşan çökme hatası (add_mega içindeki UnboundLocalError) ve benzer yerel değişken çakışmaları düzeltildi; Mail.ru 401 uygulama parolası hata mesajı ve --obscure desteği iyileştirildi.
• Google Drive: Görünüm → Google Drive alt menüsü (Drive'ım, Benimle paylaşılanlar, Yıldızlı, Çöp Kutusu), çöp kutusundan geri yükleme (untrash), Google Workspace Ortak Drive listesi ve Google Dokümanlar dışa aktarma biçimi eklendi.
• Kalıcı silme (Shift+Delete ile Yandex Disk, Google Drive ve MEGA için çöp kutusunu atlama), PC klasörü eşitleme (sync), yinelenen dosya bulma/temizleme (dedupe), Özellikler içinde sağlama toplamları, genel bağlantıyı kaldırma (--unlink) ve süreli bağlantı (--expire) eklendi.
• Ayarlara Aktarım ve Sürücüler sekmesi (hız sınırı, aktarım sayısı, VFS önbellek modu/boyutu, Yandex yükleme sonrası bekleme) ve Hesap yönetiminde şifreli disk (crypt) oluşturma eklendi.
