[lang:ru]
• Интерфейс и меню теперь автоматически скрывают функции, не поддерживаемые выбранным облаком (определяется через `rclone backend features` и тип хранилища): для iCloud Drive и других сервисов без поддержки соответствующих возможностей скрываются «Публичная ссылка / со сроком / удалить ссылку», «Вид → Объём диска» (`Ctrl+1/2/3`), «Очистить корзину», «Удалить навсегда» и «Вид → Google Диск» (остаётся только для Google Диска).
• При нажатии горячих клавиш `Ctrl+L` или `Ctrl+1/2/3` на неподдерживаемом облаке программа сразу озвучивает понятное сообщение вместо английского текста ошибки rclone.
• Встроенная справка дополнена описанием ограничений iCloud Drive (нет публичных ссылок, объёма диска и очистки корзины).

[lang:en]
• Menus now automatically hide features unsupported by the active cloud (detected via `rclone backend features` and provider capabilities): for iCloud Drive and other limited backends, unsupported Public Link actions, View → Disk Space (`Ctrl+1/2/3`), Empty Trash, Permanent Delete, and View → Google Drive are omitted from menus so users never hit dead ends.
• Pressing `Ctrl+L` or `Ctrl+1/2/3` on an unsupported backend announces a localized explanation instead of showing raw English rclone errors.
• Built-in Help updated with documented iCloud Drive limitations.

[lang:tr]
• Menüler artık seçili bulut tarafından desteklenmeyen özellikleri otomatik olarak gizler (`rclone backend features` ve sağlayıcı yetenekleriyle belirlenir): iCloud Drive ve benzeri kısıtlı servislerde desteklenmeyen Genel Bağlantı işlemleri, Görünüm → Disk Alanı (`Ctrl+1/2/3`), Çöp Kutusunu Boşalt, Kalıcı Sil ve Görünüm → Google Drive menülerden gizlenir.
• Desteklenmeyen bir bulutta `Ctrl+L` veya `Ctrl+1/2/3` kısayollarına basıldığında ham İngilizce rclone hatası yerine yerelleştirilmiş açıklama okunur.
• Dahili Yardım belgeleri iCloud Drive kısıtlamalarıyla güncellendi.
