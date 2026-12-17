import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import 'screens/auth.dart';
import 'screens/home.dart';
import 'session.dart';
import 'theme.dart';
import 'widgets.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final session = Session();
  await session.push.init();
  runApp(BarangayConnectApp(session: session));
  session.start();
}

class BarangayConnectApp extends StatelessWidget {
  const BarangayConnectApp({super.key, required this.session});
  final Session session;

  @override
  Widget build(BuildContext context) => ChangeNotifierProvider.value(
    value: session,
    child: MaterialApp(
      title: 'BarangayConnect',
      debugShowCheckedModeBanner: false,
      theme: buildTheme(),
      home: const _Root(),
    ),
  );
}

class _Root extends StatelessWidget {
  const _Root();
  @override
  Widget build(BuildContext context) {
    final s = context.watch<Session>();
    if (!s.ready) {
      return const Scaffold(
        backgroundColor: Colors.white,
        body: Center(child: Logo(size: 22)),
      );
    }
    // Keyed so signing out drops every screen of the previous account.
    return s.signedIn ? HomeShell(key: ValueKey(s.user!['id'])) : const LoginScreen();
  }
}
