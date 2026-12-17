import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'home.dart';

/// The one screen the website doesn't have in the same form: which updates reach the phone.
class NotificationSettingsScreen extends StatefulWidget {
  const NotificationSettingsScreen({super.key});
  @override
  State<NotificationSettingsScreen> createState() => _NotificationSettingsScreenState();
}

class _NotificationSettingsScreenState extends State<NotificationSettingsScreen> with Loader {
  AuthorizationStatus? _permission;
  bool _saving = false;

  @override
  Future<Map<String, dynamic>> fetch(Api api) async {
    final d = await api.settings();
    if (!mounted) return d;
    _permission = await context.read<Session>().push.permission();
    return d;
  }

  Map<String, dynamic> get _s => data!['settings'] as Map<String, dynamic>;

  Future<void> _save(Map<String, dynamic> change) async {
    final session = context.read<Session>();
    final next = {..._s, ...change};
    setState(() {
      data = {'settings': next};
      _saving = true;
    });
    try {
      final r = await session.api.saveSettings({
        'push_enabled': next['push_enabled'],
        'quiet_hours': next['quiet_hours'],
        'categories': next['categories'],
      });
      if (mounted) setState(() => data = {'settings': r['settings']});
    } on ApiException catch (e) {
      if (e.signedOut) return session.expired();
      if (mounted) toast(context, e.message);
      load();
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _enable() async {
    final push = context.read<Session>().push;
    final ok = await push.enable();
    final p = await push.permission();
    if (!mounted) return;
    setState(() => _permission = p);
    toast(context, ok ? 'Push notifications are on for this phone.' : 'Notifications are blocked for BarangayConnect.');
  }

  Future<void> _test() async {
    try {
      final r = await context.read<Session>().api.testPush();
      if (!mounted) return;
      toast(
        context,
        r['sent'] as int > 0
            ? 'Test notification sent. It should arrive in a few seconds.'
            : 'The test notification could not be delivered.',
      );
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    final session = context.watch<Session>();
    final cats = session.list('notify_categories');
    return Scaffold(
      appBar: AppBar(title: const Text('Notification settings')),
      body: loaded((_) {
        final s = _s;
        final on = s['push_enabled'] == true;
        final enabledHere =
            _permission == AuthorizationStatus.authorized || _permission == AuthorizationStatus.provisional;
        final quiet = (session.meta?['quiet_hours'] as Map?) ?? {'start': 21, 'end': 6};
        return ListView(
          padding: const EdgeInsets.fromLTRB(18, 20, 18, 30),
          children: [
            const PageHeader(
              eyebrow: 'Push notifications',
              title: 'Notification settings',
              description: 'Choose which updates are sent to your phone. Every update still appears in your Notifications inbox.',
            ),
            Panel(
              title: 'This phone',
              subtitle: 'Notifications arrive even when the app is closed.',
              trailing: Badge2(
                !session.push.available
                    ? 'Not set up'
                    : enabledHere
                    ? 'On'
                    : _permission == AuthorizationStatus.denied
                    ? 'Blocked'
                    : 'Off',
                tone: enabledHere ? 'green' : (_permission == AuthorizationStatus.denied ? 'red' : 'neutral'),
              ),
              padding: const EdgeInsets.all(16),
              children: [
                Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const IconTile(Icons.smartphone_rounded, tone: 'solid', size: 42),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Text(
                        !session.push.available
                            ? 'Push notifications aren’t set up in this build of the app yet. You can still see every update in Notifications.'
                            : enabledHere
                            ? 'Push notifications are on for this phone.'
                            : _permission == AuthorizationStatus.denied
                            ? 'Notifications are blocked for BarangayConnect. Allow them in your phone’s Settings › Notifications, then come back.'
                            : 'Turn on push notifications and allow them when your phone asks.',
                        style: const TextStyle(color: BC.ink2, fontSize: 13.5, height: 1.45),
                      ),
                    ),
                  ],
                ),
                if (session.push.available && !enabledHere && _permission != AuthorizationStatus.denied) ...[
                  const SizedBox(height: 14),
                  FilledButton.icon(
                    onPressed: _enable,
                    icon: const Icon(Icons.notifications_active_outlined),
                    label: const Text('Turn on push notifications'),
                  ),
                ],
                if (enabledHere && s['push_available'] == true) ...[
                  const SizedBox(height: 8),
                  Align(
                    alignment: Alignment.centerLeft,
                    child: TextButton.icon(
                      onPressed: _test,
                      icon: const Icon(Icons.notifications_none_rounded, size: 18),
                      label: const Text('Send a test notification'),
                    ),
                  ),
                ],
              ],
            ),
            Panel(
              title: 'What to send to my phone',
              subtitle: 'Turn off anything you only want to see in the inbox.',
              children: [
                _SettingRow(
                  title: 'Push notifications',
                  hint: 'Master switch for every phone you signed in on.',
                  value: on,
                  highlight: true,
                  onChanged: _saving ? null : (v) => _save({'push_enabled': v}),
                ),
                for (final c in cats)
                  Opacity(
                    opacity: on ? 1 : .45,
                    child: _SettingRow(
                      title: c['label'] as String,
                      hint: c['hint'] as String,
                      value: (s['categories'] as Map)[c['key']] == true,
                      onChanged: _saving || !on
                          ? null
                          : (v) => _save({
                              'categories': {...(s['categories'] as Map), c['key']: v},
                            }),
                    ),
                  ),
                _SettingRow(
                  icon: Icons.bedtime_outlined,
                  title: 'Quiet hours',
                  hint:
                      'No push notifications from ${(quiet['start'] as int) - 12} PM to ${quiet['end']} AM. You’ll still see them in the inbox.',
                  value: s['quiet_hours'] == true,
                  last: true,
                  onChanged: _saving ? null : (v) => _save({'quiet_hours': v}),
                ),
              ],
            ),
            const Text(
              'Changes save right away and apply to every phone signed in with this account.',
              textAlign: TextAlign.center,
              style: TextStyle(color: BC.muted, fontSize: 12),
            ),
          ],
        );
      }),
    );
  }
}

class _SettingRow extends StatelessWidget {
  const _SettingRow({
    required this.title,
    required this.hint,
    required this.value,
    required this.onChanged,
    this.icon,
    this.highlight = false,
    this.last = false,
  });
  final String title;
  final String hint;
  final bool value;
  final ValueChanged<bool>? onChanged;
  final IconData? icon;
  final bool highlight;
  final bool last;

  @override
  Widget build(BuildContext context) => Material(
    color: highlight ? BC.soft : Colors.white,
    shape: last ? null : const Border(bottom: BorderSide(color: BC.line)),
    child: SwitchListTile(
      value: value,
      onChanged: onChanged,
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
      title: Row(
        children: [
          if (icon != null) ...[Icon(icon, size: 16, color: BC.ink), const SizedBox(width: 6)],
          Flexible(
            child: Text(title, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14)),
          ),
        ],
      ),
      subtitle: Text(hint, style: const TextStyle(color: BC.muted, fontSize: 12, height: 1.4)),
    ),
  );
}
