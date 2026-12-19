[lang:ru]
• Запрет запуска второй копии программы (единая блокировка для установочной и портативной версий): при повторном запуске активируется и поднимается уже открытое окно.
• Новое меню «Вид» с подменю «Сортировка» (по имени, размеру, типу, дате изменения; по возрастанию/убыванию) и «Объём диска», а также перегруппированные меню «Файл» и «Справка».
• Горячие клавиши сортировки (Ctrl+Shift+1..4 по столбцам, Ctrl+Shift+5 — направление, переназначаются в Настройках) с озвучиванием через NVDA и сохранением выбранной сортировки.
• Google Drive / Google Photos: добавлены необязательные поля Client ID / Client Secret, импорт client_secret.json, запоминание введённых ключей и подробная инструкция для NVDA (включая добавление адресов в Test users и обновление токена раз в 7 дней в режиме Testing).
• Предупреждение о самостоятельной настройке API-ключей добавлено в лицензионное соглашение и окно авторизации: если не хотите настраивать Google Cloud, можно подождать сброса лимита у общего клиента rclone или пока не добавлять Google-аккаунт.
• Исправлено ложное сообщение об успешном монтировании, если диск не появился в системе; добавлено ведение журнала (флажок debug.log и кнопка папки логов в Настройках) и автоматическая запись критических сбоев запуска и ошибок в error.log.

[lang:en]
• Single-instance enforcement across both installed and portable builds: launching a second copy brings the existing window (including from tray) to the front.
• Added View menu with Sort submenu (name, size, type, date modified; ascending/descending) and Drive quota submenu, with cleaner File and Help menus.
• Added sorting hotkeys (Ctrl+Shift+1..4 for columns, Ctrl+Shift+5 to toggle order; customizable in Settings) with NVDA announcements and persistent sort preferences.
• Google Drive / Google Photos: added optional Client ID / Client Secret fields, client_secret.json import, saved credential reuse, and step-by-step NVDA guide (covering Test users and the 7-day token refresh in Testing mode).
• Added disclaimer in the License agreement and authorization dialog regarding custom API keys: users can configure their own Client ID at their own risk, wait for Google's shared rclone limit to reset, or skip adding Google accounts.
• Fixed false-positive mount success when a drive letter failed to appear in Windows; added debug logging option (debug.log checkbox and Open logs folder button in Settings) plus automatic error.log recording for startup crashes and critical failures.

[lang:tr]
• İkinci kopyanın açılmasını engelleme (kurulumlu ve taşınabilir sürümler arasında ortak kilit): tekrar açıldığında mevcut pencere (tepsiden bile) öne getirilir.
• Sıralama (ada, boyuta, türe, tarihe göre; artan/azalan) ve Disk alanı alt menülerini içeren yeni Görünüm menüsü; Dosya ve Yardım menüleri düzenlendi.
• Ayarlarda özelleştirilebilen sıralama kısayolları (Ctrl+Shift+1..4 ve yön için Ctrl+Shift+5), NVDA sesli bildirimi ve sıralama tercihini kaydetme eklendi.
• Google Drive / Google Photos: isteğe bağlı Client ID / Client Secret alanları, client_secret.json içe aktarma, anahtarları hatırlama ve NVDA için adım adım rehber (Test users ekleme ve Testing modunda 7 günlük belirteç yenileme dahil) eklendi.
• Lisans sözleşmesi ve yetkilendirme penceresine sorumluluk uyarısı eklendi: kullanıcılar kendi sorumluluğuyla Client ID kullanabilir, ortak rclone sınırının sıfırlanmasını bekleyebilir veya şimdilik Google hesabı eklemeyebilir.
• Sürücü harfi sistemde görünmediğinde verilen hatalı "bağlandı" bildirimi düzeltildi; Ayarlara hata ayıklama günlüğü (debug.log ve günlük klasörünü aç düğmesi) ile kritik başlatma/çökme hataları için otomatik error.log kaydı eklendi.
