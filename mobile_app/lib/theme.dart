import 'package:material_ui/material_ui.dart';

/// Colors and type copied from the website (public/static/css/app.css).
class BC {
  static const ink = Color(0xFF173A3A);
  static const ink2 = Color(0xFF315756);
  static const muted = Color(0xFF708887);
  static const line = Color(0xFFDCE8E5);
  static const soft = Color(0xFFF3F8F6);
  static const canvas = Color(0xFFF7FAF9);
  static const teal = Color(0xFF087A70);
  static const tealDark = Color(0xFF075F58);
  static const mint = Color(0xFFDFF2EB);
  static const lime = Color(0xFFB7DD85);
  static const amber = Color(0xFFD88A19);
  static const red = Color(0xFFC44F4B);
  static const blue = Color(0xFF3C7EA8);
  static const violet = Color(0xFF7868AE);

  /// Badge tones: (text, background), same as .bc-badge in the website.
  static const tones = <String, (Color, Color)>{
    'green': (Color(0xFF237565), Color(0xFFE5F5EF)),
    'blue': (Color(0xFF397494), Color(0xFFE9F2F8)),
    'amber': (Color(0xFF9B6518), Color(0xFFFFF3DF)),
    'violet': (Color(0xFF66559B), Color(0xFFEEEBF8)),
    'red': (Color(0xFFA84542), Color(0xFFFBE9E8)),
    'neutral': (ink2, soft),
  };

  static const heading = 'Manrope';
  static const body = 'DM Sans';
}

ThemeData buildTheme() {
  final base = ThemeData(
    useMaterial3: true,
    fontFamily: BC.body,
    colorScheme: ColorScheme.fromSeed(seedColor: BC.teal, primary: BC.teal, surface: Colors.white),
    scaffoldBackgroundColor: BC.canvas,
  );
  const radius = BorderRadius.all(Radius.circular(10));
  OutlineInputBorder border(Color c, [double w = 1]) => OutlineInputBorder(
    borderRadius: radius,
    borderSide: BorderSide(color: c, width: w),
  );
  return base.copyWith(
    textTheme: base.textTheme
        .apply(bodyColor: BC.ink, displayColor: BC.ink)
        .copyWith(
          headlineSmall: const TextStyle(
            fontFamily: BC.heading,
            fontWeight: FontWeight.w700,
            fontSize: 26,
            color: BC.ink,
            letterSpacing: -0.6,
          ),
          titleLarge: const TextStyle(
            fontFamily: BC.heading,
            fontWeight: FontWeight.w700,
            fontSize: 19,
            color: BC.ink,
            letterSpacing: -0.4,
          ),
          titleMedium: const TextStyle(
            fontFamily: BC.heading,
            fontWeight: FontWeight.w700,
            fontSize: 16,
            color: BC.ink,
            letterSpacing: -0.3,
          ),
        ),
    appBarTheme: const AppBarTheme(
      backgroundColor: Colors.white,
      foregroundColor: BC.ink,
      elevation: 0,
      scrolledUnderElevation: 0,
      shape: Border(bottom: BorderSide(color: BC.line)),
      titleTextStyle: TextStyle(fontFamily: BC.heading, fontWeight: FontWeight.w700, fontSize: 17, color: BC.ink),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: Colors.white,
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
      border: border(BC.line),
      enabledBorder: border(BC.line),
      focusedBorder: border(BC.teal, 1.5),
      errorBorder: border(BC.red),
      hintStyle: const TextStyle(color: BC.muted),
      labelStyle: const TextStyle(color: BC.ink2, fontWeight: FontWeight.w600),
      floatingLabelBehavior: FloatingLabelBehavior.always,
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: BC.teal,
        foregroundColor: Colors.white,
        minimumSize: const Size(0, 48),
        shape: const RoundedRectangleBorder(borderRadius: radius),
        textStyle: const TextStyle(fontFamily: BC.body, fontWeight: FontWeight.w700, fontSize: 15),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: BC.ink2,
        minimumSize: const Size(0, 46),
        side: const BorderSide(color: BC.line),
        backgroundColor: Colors.white,
        shape: const RoundedRectangleBorder(borderRadius: radius),
        textStyle: const TextStyle(fontFamily: BC.body, fontWeight: FontWeight.w700, fontSize: 14),
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(
        foregroundColor: BC.teal,
        textStyle: const TextStyle(fontFamily: BC.body, fontWeight: FontWeight.w700),
      ),
    ),
    switchTheme: SwitchThemeData(
      thumbColor: WidgetStateProperty.all(Colors.white),
      trackColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? BC.teal : BC.line),
      trackOutlineColor: WidgetStateProperty.all(Colors.transparent),
    ),
    checkboxTheme: CheckboxThemeData(
      fillColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? BC.teal : Colors.white),
    ),
    dividerTheme: const DividerThemeData(color: BC.line, thickness: 1, space: 1),
    snackBarTheme: const SnackBarThemeData(behavior: SnackBarBehavior.floating, backgroundColor: BC.ink),
  );
}
