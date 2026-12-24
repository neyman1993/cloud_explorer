[lang:ru]
• Добавлена полная поддержка двухфакторной аутентификации (2FA) для Mega: одноразовый код можно указать сразу в окне входа или ввести при автоматическом запросе, сессия сохраняется в зашифрованном конфиге, а кнопка «Переавторизовать» для Mega теперь открывает окно повторного входа и 2FA вместо браузера.
• Улучшен многошаговый мастер настройки остальных облачных сервисов (Proton Drive, Seafile, Internxt и др.): запросы одноразовых кодов, паролей и списков выбора теперь корректно открываются без зависания интерфейса, а для iCloud Drive выводится понятное пояснение ограничения rclone вместо технического текста ошибки.
• Обновлена встроенная справка с рекомендациями по входу в Mega с 2FA.

[lang:en]
• Added full Two-Factor Authentication (2FA) support for Mega: enter the 2FA code directly in the login dialog or when prompted automatically after login; the session is saved in the encrypted config, and Reauthorize for Mega now opens the Mega login/2FA dialog instead of trying to open a browser.
• Hardened the multi-step setup wizard for other cloud providers (Proton Drive, Seafile, Internxt, etc.): interactive 2FA/OTP/password/choice prompts now appear reliably without freezing the UI thread, and iCloud Drive shows a clear explanation instead of raw CLI usage errors.
• Updated built-in Help with Mega 2FA instructions.

[lang:tr]
• Mega için tam İki Faktörlü Kimlik Doğrulama (2FA) desteği eklendi: 2FA kodunu giriş penceresinde doğrudan girebilir veya giriş sonrasında otomatik sorulduğunda yazabilirsiniz; oturum şifreli yapılandırmaya kaydedilir ve Mega için Yeniden yetkilendir artık tarayıcı yerine giriş/2FA penceresini açar.
• Diğer bulut sağlayıcıları (Proton Drive, Seafile, Internxt vb.) için çok adımlı kurulum sihirbazı iyileştirildi: 2FA/OTP/parola/seçim istemleri arayüzü dondurmadan açılır ve iCloud Drive için teknik CLI hatası yerine anlaşılır açıklama gösterilir.
• Dahili Yardım belgeleri Mega 2FA yönergeleriyle güncellendi.
