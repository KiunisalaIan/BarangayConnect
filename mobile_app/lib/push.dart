import 'dart:async';

import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/painting.dart' show Color;
import 'package:flutter_local_notifications/flutter_local_notifications.dart';

import 'api.dart';

/// Push notifications through Firebase Cloud Messaging.
///
/// Needs the Firebase config files (android/app/google-services.json and
/// ios/Runner/GoogleService-Info.plist). Without them the app still works and
/// [available] is false: the settings screen then explains that push isn't set up.
class PushService {
  static const channel = AndroidNotificationChannel(
    'updates',
    'Request updates',
    description: 'Updates on your requests, donation drives and account.',
    importance: Importance.high,
  );

  bool available = false;
  String? token;
  Api? _api;
  final _local = FlutterLocalNotificationsPlugin();
  final _subs = <StreamSubscription>[];

  /// Called with the link of a notification the resident tapped, e.g. /requests/REQ-2026-0004.
  void Function(String link)? onOpen;

  /// Pending link from a tap that started the app, handled once the home screen exists.
  String? pendingLink;

  static String deviceLabel() => switch (defaultTargetPlatform) {
    TargetPlatform.iOS => 'iPhone',
    TargetPlatform.android => 'Android phone',
    _ => 'Phone',
  };

  static String platformName() => switch (defaultTargetPlatform) {
    TargetPlatform.iOS => 'ios',
    TargetPlatform.android => 'android',
    _ => 'other',
  };

  Future<void> init() async {
    if (kIsWeb) return;
    try {
      await Firebase.initializeApp();
    } catch (e) {
      debugPrint('Push off: Firebase is not configured ($e)');
      return;
    }
    available = true;
    await _local.initialize(
      settings: const InitializationSettings(
        android: AndroidInitializationSettings('@drawable/ic_notification'),
        iOS: DarwinInitializationSettings(
          requestAlertPermission: false,
          requestBadgePermission: false,
          requestSoundPermission: false,
        ),
      ),
      onDidReceiveNotificationResponse: (r) => _open(r.payload),
    );
    await _local
        .resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>()
        ?.createNotificationChannel(channel);
    final fm = FirebaseMessaging.instance;
    await fm.setForegroundNotificationPresentationOptions(alert: true, badge: true, sound: true);
    // App open: Android does not show FCM notifications itself, so show it here.
    FirebaseMessaging.onMessage.listen((m) {
      final n = m.notification;
      if (n == null || defaultTargetPlatform != TargetPlatform.android) return;
      _local.show(
        id: m.hashCode,
        title: n.title,
        body: n.body,
        payload: m.data['url'] as String?,
        notificationDetails: NotificationDetails(
          android: AndroidNotificationDetails(
            channel.id,
            channel.name,
            channelDescription: channel.description,
            importance: Importance.high,
            priority: Priority.high,
            color: const Color(0xFF087A70),
          ),
        ),
      );
    });
    FirebaseMessaging.onMessageOpenedApp.listen((m) => _open(m.data['url'] as String?));
    final initial = await fm.getInitialMessage();
    if (initial != null) pendingLink = initial.data['url'] as String?;
  }

  void _open(String? link) {
    if (link == null || link.isEmpty) return;
    if (onOpen != null) {
      onOpen!(link);
    } else {
      pendingLink = link;
    }
  }

  /// After sign-in: register this phone if the resident already allowed notifications.
  Future<void> attach(Api api) async {
    _api = api;
    if (!available) return;
    final settings = await FirebaseMessaging.instance.getNotificationSettings();
    if (settings.authorizationStatus == AuthorizationStatus.authorized ||
        settings.authorizationStatus == AuthorizationStatus.provisional) {
      await _register();
    }
  }

  void detach() {
    for (final s in _subs) {
      s.cancel();
    }
    _subs.clear();
    _api = null;
    token = null;
  }

  Future<AuthorizationStatus?> permission() async {
    if (!available) return null;
    return (await FirebaseMessaging.instance.getNotificationSettings()).authorizationStatus;
  }

  /// Ask the phone for permission (shows the system prompt once) and register with the server.
  Future<bool> enable() async {
    if (!available) return false;
    final s = await FirebaseMessaging.instance.requestPermission(alert: true, badge: true, sound: true);
    if (s.authorizationStatus == AuthorizationStatus.denied ||
        s.authorizationStatus == AuthorizationStatus.notDetermined) {
      return false;
    }
    return _register();
  }

  Future<bool> _register() async {
    final api = _api;
    if (api == null) return false;
    // The registration-token API is deprecated in favour of Firebase Installation IDs, but it is still
    // the default and what the server's FCM HTTP v1 sender targets (message.token).
    try {
      // ignore: deprecated_member_use
      token = await FirebaseMessaging.instance.getToken();
    } catch (e) {
      debugPrint('No FCM token: $e');
      return false;
    }
    if (token == null) return false;
    await api.registerDevice(token!, platformName(), deviceLabel());
    if (_subs.isEmpty) {
      _subs.add(
        // ignore: deprecated_member_use
        FirebaseMessaging.instance.onTokenRefresh.listen((t) {
          token = t;
          _api?.registerDevice(t, platformName(), deviceLabel());
        }),
      );
    }
    return true;
  }
}
