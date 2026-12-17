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

### Keep the same signing key (recommended before sharing)

Android only installs an update over an app signed with the same key. Make one key once and save it as secrets:

```bash
keytool -genkey -v -keystore release.jks -keyalg RSA -keysize 2048 -validity 10000 -alias barangayconnect
base64 -w0 release.jks    # copy the output
```

GitHub → Settings → Secrets and variables → Actions: `ANDROID_KEYSTORE_BASE64` (the base64),
`ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS` (`barangayconnect`), `ANDROID_KEY_PASSWORD`.
Keep `release.jks` and the passwords somewhere safe; losing them means residents must reinstall.

## Turn on push notifications (free)

1. Create a project at <https://console.firebase.google.com> (Spark plan, free).
2. *Add app → Android*, package name `app.barangayconnect.resident`. Download `google-services.json` and paste its
   contents into the GitHub secret `GOOGLE_SERVICES_JSON`. Run the workflow again.
3. Firebase → Project settings → Service accounts → *Generate new private key*. Paste the whole JSON into the
   Vercel variable `FIREBASE_SERVICE_ACCOUNT` and redeploy.
4. Install the app, sign in as a resident, avatar menu → Notification settings → *Turn on push notifications*,
   then *Send a test notification*.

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
