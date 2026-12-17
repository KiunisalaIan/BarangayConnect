# BarangayConnect resident app (Flutter)

The resident side of BarangayConnect for Android and iPhone: same theme, sign up, sign in and dashboard as the
website, plus Notification settings and push notifications. It talks to the Flask server's `/api/v1`.

Screens: sign in, sign up (with verification document), dashboard, new request (with purok clearance upload),
my requests and request progress (withdraw, confirm receipt), donation drives, notifications, notification settings.

## Run it

```bash
cd mobile_app
flutter pub get
flutter run                                   # uses the live site, https://barangayconnect-pearl.vercel.app
flutter run --dart-define=API_BASE=http://10.0.2.2:5000   # Android emulator against a local `flask run`
flutter test
```

## Turn on push notifications (one-time, about 20 minutes)

The app runs without this; it just can't receive push until Firebase is set up.

1. Create a project at <https://console.firebase.google.com> (free plan is enough).
2. **Android:** *Add app → Android*, package name `app.barangayconnect.resident`. Download
   `google-services.json` into `mobile_app/android/app/`.
3. **iPhone:** *Add app → iOS*, bundle ID `app.barangayconnect.resident`. Download `GoogleService-Info.plist`
   and add it to `ios/Runner` in Xcode (drag into the Runner group, "Copy items if needed").
   Then, with an Apple Developer account (US$99/year, needed for push on iPhone):
   - developer.apple.com → Keys → create a key with **Apple Push Notifications service (APNs)**, download the `.p8`.
   - Firebase → Project settings → Cloud Messaging → *Apple app configuration* → upload the `.p8`, Key ID and Team ID.
   - In Xcode, Runner → Signing & Capabilities: pick your team. *Push Notifications* is already set through
     `Runner/Runner.entitlements`; add *Background Modes → Remote notifications* if Xcode asks.
4. **Server:** Firebase → Project settings → Service accounts → *Generate new private key*. Paste the whole JSON
   into the Vercel environment variable `FIREBASE_SERVICE_ACCOUNT` and redeploy.
5. Install the app, sign in as a resident, open the avatar menu → Notification settings → *Turn on push
   notifications*, then *Send a test notification*.

## Publish

- **Android:** `flutter build appbundle`, then upload to Google Play Console (one-time US$25). For a pilot you can
  share the APK from `flutter build apk` directly. Set up a release signing key first
  (<https://docs.flutter.dev/deployment/android>).
- **iPhone:** needs a Mac with Xcode. `flutter build ipa`, then upload with Transporter for TestFlight or the App Store.

## Notes

- Fonts (DM Sans, Manrope) and colors are the website's; the theme lives in `lib/theme.dart`.
- Sign-in is a bearer token stored in the phone's secure storage. Changing the password on the website, or an
  admin disabling the account, signs the app out.
- Push messages carry a `url` (e.g. `/requests/REQ-2026-0004`); tapping one opens that request in the app.
