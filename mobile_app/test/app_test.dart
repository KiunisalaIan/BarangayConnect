import 'dart:convert';

import 'package:barangayconnect_resident/api.dart';
import 'package:barangayconnect_resident/main.dart';
import 'package:barangayconnect_resident/session.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';

/// A fake BarangayConnect server with one verified resident.
class FakeServer {
  final calls = <String>[];
  Map<String, dynamic> settings = {
    'push_enabled': true,
    'quiet_hours': false,
    'categories': {'request': true, 'decision': true, 'delivery': true, 'drives': true, 'account': true},
    'push_available': true,
  };
  static const user = {
    'id': 1,
    'account_id': 'RES-2026-0001',
    'full_name': 'Maria Santos',
    'first_name': 'Maria',
    'initials': 'MS',
    'email': 'maria@example.com',
    'mobile': '0917',
    'address': 'Gusa',
    'purok': 4,
    'status': 'verified',
    'role': 'resident',
  };
  static const req = {
    'ref': 'REQ-2026-0004',
    'category': 'relief',
    'category_label': 'Emergency / disaster relief',
    'item_name': 'Blanket',
    'quantity': 2,
    'unit': 'pcs',
    'urgency': 'urgent',
    'urgency_label': 'Urgent, within 2 days',
    'status': 'submitted',
    'status_label': 'Submitted',
    'status_tone': 'neutral',
    'is_open': true,
    'created_at': '2026-12-16T12:00:00+00:00',
    'release_date': null,
  };

  late final client = MockClient((r) async {
    final path = r.url.path.replaceFirst('/api/v1', '');
    calls.add('${r.method} $path');
    Map<String, dynamic> body = {};
    if (r.headers['content-type']?.startsWith('application/json') ?? false) {
      body = jsonDecode(r.body) as Map<String, dynamic>;
    }
    http.Response ok(Object o, [int s = 200]) =>
        http.Response(jsonEncode(o), s, headers: {'content-type': 'application/json; charset=utf-8'});
    if (path != '/meta' && path != '/auth/login' && r.headers['authorization'] != 'Bearer t0k') {
      return ok({'error': 'Please sign in again.'}, 401);
    }
    switch ('${r.method} $path') {
      case 'GET /meta':
        return ok({
          'barangay_name': 'Barangay Gusa',
          'purok_count': 18,
          'categories': [],
          'urgency': [],
          'notify_categories': [
            {'key': 'request', 'label': 'Request progress', 'hint': 'Steps'},
            {'key': 'decision', 'label': "Captain's decision", 'hint': 'Approved or not'},
          ],
          'quiet_hours': {'start': 21, 'end': 6},
        });
      case 'POST /auth/login':
        if (body['password'] != 'demo1234') return ok({'error': 'That ID or password is not right.'}, 401);
        return ok({'ok': true, 'token': 't0k', 'user': user});
      case 'GET /dashboard':
        return ok({
          'user': user,
          'stats': {'active': 1, 'approved': 0, 'completed': 0},
          'unread': 2,
          'requests': [req],
          'drives': [],
        });
      case 'GET /settings/notifications':
        return ok({'settings': settings});
      case 'PUT /settings/notifications':
        settings = {...settings, ...body};
        return ok({'ok': true, 'settings': settings});
      case 'POST /auth/logout':
        return ok({'ok': true});
    }
    return ok({'requests': [], 'drives': [], 'notifications': [], 'unread': 2});
  });
}

Future<(FakeServer, Session)> boot(WidgetTester tester) async {
  FlutterSecureStorage.setMockInitialValues({});
  final server = FakeServer();
  final session = Session(
    api: Api(base: 'https://example.test', client: server.client),
  );
  await tester.binding.setSurfaceSize(const Size(412, 900));
  await tester.pumpWidget(BarangayConnectApp(session: session));
  await session.start();
  await tester.pumpAndSettle();
  return (server, session);
}

void main() {
  testWidgets('wrong password shows the server message', (tester) async {
    await boot(tester);
    expect(find.text('Sign in to your account'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('account')), 'maria@example.com');
    await tester.enterText(find.byKey(const Key('password')), 'nope');
    await tester.tap(find.text('Sign in'));
    await tester.pumpAndSettle();
    expect(find.text('That ID or password is not right.'), findsOneWidget);
  });

  testWidgets('sign in opens the resident dashboard, sign out returns to login', (tester) async {
    final (server, session) = await boot(tester);
    await tester.enterText(find.byKey(const Key('account')), 'maria@example.com');
    await tester.enterText(find.byKey(const Key('password')), 'demo1234');
    await tester.tap(find.text('Sign in'));
    await tester.pumpAndSettle();
    expect(find.text('Good day, Maria'), findsOneWidget);
    expect(find.text('Your resident account is verified'), findsOneWidget);
    expect(find.text('Blanket'), findsOneWidget);
    expect(session.unread, 2);

    await tester.tap(find.text('MS'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Sign out'));
    await tester.pumpAndSettle();
    expect(find.text('Sign in to your account'), findsOneWidget);
    expect(server.calls, contains('POST /auth/logout'));
  });

  testWidgets('notification settings save each switch', (tester) async {
    final (server, _) = await boot(tester);
    await tester.enterText(find.byKey(const Key('account')), 'maria@example.com');
    await tester.enterText(find.byKey(const Key('password')), 'demo1234');
    await tester.tap(find.text('Sign in'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('MS'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Notification settings'));
    await tester.pumpAndSettle();
    expect(find.text('What to send to my phone'), findsOneWidget);
    expect(find.text('Not set up'), findsOneWidget); // no Firebase in tests

    await tester.scrollUntilVisible(find.text("Captain's decision"), 200);
    await tester.pumpAndSettle();
    await tester.tap(find.text("Captain's decision"));
    await tester.pumpAndSettle();
    expect(server.calls.last, 'PUT /settings/notifications');
    expect((server.settings['categories'] as Map)['decision'], false);

    await tester.scrollUntilVisible(find.text('Quiet hours'), 200);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Quiet hours'));
    await tester.pumpAndSettle();
    expect(server.settings['quiet_hours'], true);
  });
}
