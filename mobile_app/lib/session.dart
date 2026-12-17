import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'api.dart';
import 'push.dart';

/// Who is signed in, plus the form choices from /meta. One per app.
class Session extends ChangeNotifier {
  Session({Api? api, FlutterSecureStorage? storage, PushService? push})
    : api = api ?? Api(),
      _storage = storage ?? const FlutterSecureStorage(),
      push = push ?? PushService();

  final Api api;
  final PushService push;
  final FlutterSecureStorage _storage;
  static const _tokenKey = 'bc_token';

  Map<String, dynamic>? user;
  Map<String, dynamic>? meta;
  int unread = 0;
  bool ready = false;

  bool get signedIn => user != null;
  bool get verified => user?['status'] == 'verified';
  String get barangay => (meta?['barangay_name'] as String?) ?? 'Barangay Gusa';
  int get purokCount => (meta?['purok_count'] as int?) ?? 18;
  List<Map<String, dynamic>> list(String key) => ((meta?[key] as List?) ?? const []).cast<Map<String, dynamic>>();

  Future<void> start() async {
    try {
      meta = await api.meta();
    } catch (_) {}
    final saved = await _storage.read(key: _tokenKey);
    if (saved != null) {
      api.token = saved;
      try {
        final me = await api.me();
        user = me['user'] as Map<String, dynamic>;
        unread = (me['unread'] as int?) ?? 0;
        push.attach(api);
      } on ApiException catch (e) {
        if (e.signedOut || e.status == 403) await _forget();
      }
    }
    ready = true;
    notifyListeners();
  }

  Future<void> ensureMeta() async {
    if (meta != null) return;
    meta = await api.meta();
    notifyListeners();
  }

  Future<void> login(String account, String password) async {
    final r = await api.login(account, password, PushService.deviceLabel());
    api.token = r['token'] as String;
    await _storage.write(key: _tokenKey, value: api.token);
    user = r['user'] as Map<String, dynamic>;
    notifyListeners();
    push.attach(api);
  }

  Future<void> logout() async {
    try {
      await api.logout(pushToken: push.token);
    } catch (_) {}
    await _forget();
  }

  /// Called when the server says the token is no longer valid.
  Future<void> expired() => _forget();

  Future<void> _forget() async {
    api.token = null;
    user = null;
    unread = 0;
    push.detach();
    await _storage.delete(key: _tokenKey);
    notifyListeners();
  }

  void setUser(Map<String, dynamic> u) {
    user = u;
    notifyListeners();
  }

  void setUnread(int n) {
    if (n == unread) return;
    unread = n;
    notifyListeners();
  }
}
