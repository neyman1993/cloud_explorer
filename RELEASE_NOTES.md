[lang:ru]
• Исправлено добавление и переавторизация iCloud Drive (`iclouddrive`): вход переведён в однопроцессный интерактивный режим с поддержкой запроса кода 2FA (и `sms`) без ошибки `unknown state "authenticate"`, исправлено автоименование по Apple ID и добавлено понятное сообщение при ошибке 401 / пароле приложения.
• Из универсального окна добавления сервисов (`GenericProviderDlg`) скрыты внутренние служебные поля rclone (`Hide != 0`, такие как `trust_token`, `cookies`, `_auth_session`), а кнопка «Переавторизовать» для Mail.ru, iCloud Drive и остальных сервисов теперь работает через доступные диалоги и интерактивный ввод вместо шаблона `"y\ny\ny\n"`.
• Обновлена встроенная справка с инструкцией по подключению iCloud Drive.

[lang:en]
• Fixed iCloud Drive (`iclouddrive`) setup and reauthorization: authentication now runs in a single interactive process with full 2FA/`sms` prompting instead of failing with `unknown state "authenticate"`, auto-naming uses the Apple ID, and 401/app-password errors show clear guidance.
• Hidden internal rclone configuration fields (`Hide != 0` such as `trust_token`, `cookies`, `_auth_session`) in the universal provider setup dialog, and upgraded Reauthorize for Mail.ru, iCloud Drive, and generic providers to use proper dialogs and interactive prompts instead of blind `"y\ny\ny\n"` input.
• Updated built-in Help with iCloud Drive instructions.

[lang:tr]
• iCloud Drive (`iclouddrive`) ekleme ve yeniden yetkilendirme düzeltildi: giriş artık `unknown state "authenticate"` hatası vermeden tek süreçli etkileşimli kipte 2FA/`sms` kodu sorarak tamamlanıyor, Apple ID ile otomatik adlandırma ve 401/uygulama parolası için açıklayıcı hata mesajı eklendi.
• Evrensel servis kurulum penceresinde dahili rclone alanları (`trust_token`, `cookies`, `_auth_session` gibi `Hide != 0` alanları) gizlendi; Mail.ru, iCloud Drive ve diğer servisler için Yeniden yetkilendir artık kör `"y\ny\ny\n"` girişi yerine gerçek iletişim kutularını ve etkileşimli istemleri kullanıyor.
• Dahili Yardım belgeleri iCloud Drive yönergeleriyle güncellendi.
