[lang:ru]
• Исправлен вход в iCloud Drive (`iclouddrive`) полностью внутри программы (без терминала): вместо `rclone config create` (который автоматически отправлял пустой код 2FA и вызывал `2FA codes can't be blank` и `unknown state "authenticate"`) настройка переведена в изолированный интерактивный мастер `rclone config`.
• Добавлена защита от отправки пустого 2FA-кода в iCloud (диалог предупреждает и не отправляет пустую строку в Apple, поддерживается команда `sms`) и понятные сообщения при ограничениях Apple (`-900007` / защита учётной записи и `409` / Расширенная защита данных).
• Обновлена встроенная справка с рекомендациями по безопасной авторизации в iCloud Drive.

[lang:en]
• Fixed iCloud Drive (`iclouddrive`) sign-in completely inside the app (no terminal needed): switched from `rclone config create` (which auto-submitted an empty default 2FA string causing `2FA codes can't be blank` and `unknown state "authenticate"`) to an isolated interactive `rclone config` wizard flow.
• Blocked submitting blank 2FA codes to Apple (supports entering `sms` cleanly) and added clear guidance for Apple rate-limit/lockout (`-900007`) and HTTP `409` / Advanced Data Protection errors.
• Updated built-in Help with safe iCloud Drive authentication notes.

[lang:tr]
• iCloud Drive (`iclouddrive`) girişi tamamen uygulama içinden çalışacak şekilde düzeltildi (terminal gerekmez): varsayılan boş 2FA dizesi gönderip `2FA codes can't be blank` ve `unknown state "authenticate"` hatasına yol açan `rclone config create` yerine yalıtılmış etkileşimli `rclone config` sihirbazına geçildi.
• Apple'a boş 2FA kodu gönderilmesi engellendi (`sms` komutu desteklenir) ve Apple hız sınırı/kilitleme (`-900007`) ile HTTP `409` / İleri Düzey Veri Koruma hataları için açıklayıcı mesajlar eklendi.
• Dahili Yardım belgeleri güvenli iCloud Drive yönergeleriyle güncellendi.
