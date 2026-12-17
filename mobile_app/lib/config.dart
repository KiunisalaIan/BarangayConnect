/// Where the app finds the BarangayConnect server. Override when building:
///   flutter build apk --dart-define=API_BASE=https://your-site.vercel.app
const String apiBase = String.fromEnvironment('API_BASE', defaultValue: 'https://barangayconnect-pearl.vercel.app');
