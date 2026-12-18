# BarangayConnect resident app for Android (Flutter)

The resident side of BarangayConnect for Android phones: same theme, sign up, sign in and dashboard as the
website, plus Notification settings and push notifications. It talks to the Flask server's `/api/v1`.

iPhone residents don't use this app (an iPhone app needs a paid Apple Developer account). They add the website to
their home screen in Safari and turn on notifications there; see the main README.

Screens: sign in, sign up (with verification document), dashboard, new request (with purok clearance upload),
my requests and request progress (withdraw, confirm receipt), donation drives, notifications, notification settings.

## Get the APK (free, no computer setup)

1. GitHub → **Actions** → *Android app* → *Run workflow* (it also runs on every push that changes `mobile_app/`).
2. When it finishes, download **barangayconnect-android** under *Artifacts* and unzip it: `app-release.apk`.
3. Upload the APK to Google Drive (or similar), share the link, and put it in the Vercel variable
   `ANDROID_APP_URL`. The website then shows "Get the app" to residents on Android phones.
4. Residents open the link, allow "Install unknown apps" for their browser or Drive when Android asks, and install.

Google Play is optional (one-time US$25). The free route above is fine for the pilot.

### 1. Release signing key (clears "No release key")

Android only installs an update over an app signed with the same key. Without one, every build gets a new
throwaway key and residents must uninstall before each update. Make the key **once** on your computer:

1. You need `keytool`, which comes with Java. If Android Studio is installed it is already there:
   - Windows: `"C:\Program Files\Android\Android Studio\jbr\bin\keytool.exe"`
   - Mac: `"/Applications/Android Studio.app/Contents/jbr/Contents/Home/bin/keytool"`

   Otherwise install the free Temurin JDK 17 from <https://adoptium.net> and use `keytool`.
2. In a terminal (PowerShell on Windows), in a folder you will back up:

   ```
   keytool -genkeypair -v -keystore barangayconnect-release.jks -storetype PKCS12 -keyalg RSA -keysize 2048 -validity 10000 -alias barangayconnect
   ```

   It asks for a password (at least 6 characters; remember it) and your name/organization (any values are fine).
3. Copy the file as base64 text:
   - Windows PowerShell: `[Convert]::ToBase64String([IO.File]::ReadAllBytes("$PWD\barangayconnect-release.jks")) | Set-Clipboard`
   - Mac: `base64 -i barangayconnect-release.jks | pbcopy`
4. GitHub → the repository → **Settings → Secrets and variables → Actions → New repository secret**:
   - `ANDROID_KEYSTORE_BASE64`: paste the clipboard.
   - `ANDROID_KEYSTORE_PASSWORD`: the password from step 2.

   `ANDROID_KEY_ALIAS` and `ANDROID_KEY_PASSWORD` are optional: they default to `barangayconnect` and the same password.
5. Back up `barangayconnect-release.jks` and the password (e.g. a password manager or a private Drive folder).
   **Never commit it.** If it is lost, every resident has to uninstall and reinstall the app.

Phones that installed a build signed with the throwaway key must uninstall it once before installing the first
build signed with this key. After that, updates install over the old version.

### 2. Firebase (clears "GOOGLE_SERVICES_JSON is not set") and push notifications

Free (Spark plan, no card needed).

1. <https://console.firebase.google.com> → **Create a project** (e.g. "BarangayConnect"). Google Analytics is not needed.
2. On the project page click the **Android** icon (*Add app*). Package name: `app.barangayconnect.resident`
   (exactly). Nickname optional; leave the SHA-1 empty. **Register app**.
3. **Download google-services.json**. Skip the remaining SDK steps (the app already has them).
4. Open the file in a text editor, copy everything, and add the GitHub secret `GOOGLE_SERVICES_JSON` with it.
5. Firebase → gear icon → **Project settings → Service accounts → Generate new private key**. A JSON file downloads.
   This one is a password for sending pushes: keep it private and never commit it.
6. Vercel → the barangayconnect project → **Settings → Environment Variables** → add `FIREBASE_SERVICE_ACCOUNT`
   with the whole content of that file, for Production (and Preview if you test there). Save, then
   **Deployments → ⋯ → Redeploy** the latest production deployment so it picks the variable up.

### 3. Build and check

1. GitHub → **Actions → Android app → Run workflow** (branch `master`).
2. The run should show no warnings. Its "Release signing key" step prints the key's SHA-256 fingerprint and the
   Firebase step prints your Firebase project id. A wrong paste stops the run with an error saying which secret to fix.
3. Install the new APK, sign in as a resident, open Settings → Notification settings, allow notifications,
   and tap *Send a test notification*.

Without Firebase the app still works; residents just see updates in the Notifications inbox.

## Develop

```bash
cd mobile_app
flutter pub get
flutter run                                              # uses the live site
flutter run --dart-define=API_BASE=http://10.0.2.2:5000  # Android emulator against a local `flask run`
flutter test
```

- Fonts (DM Sans, Manrope) and colors are the website's; the theme lives in `lib/theme.dart`.
- Sign-in is a bearer token in the phone's secure storage. Changing the password on the website, or an admin
  disabling the account, signs the app out.
- Push messages carry a `url` (e.g. `/requests/REQ-2026-0004`); tapping one opens that request in the app.
