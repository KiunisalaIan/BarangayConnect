import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'home.dart';

class NotificationsScreen extends StatefulWidget {
  const NotificationsScreen({super.key, this.reload});
  final ValueNotifier<int>? reload;
  @override
  State<NotificationsScreen> createState() => _NotificationsScreenState();
}

class _NotificationsScreenState extends State<NotificationsScreen> with Loader {
  bool _unreadOnly = false;
  @override
  ValueNotifier<int>? get reloadSignal => widget.reload;
  @override
  Future<Map<String, dynamic>> fetch(Api api) => api.notifications(unreadOnly: _unreadOnly);

  Future<void> _open(Map<String, dynamic> n) async {
    final session = context.read<Session>();
    final shell = HomeShellState.of(context);
    if (n['read'] != true) {
      try {
        final r = await session.api.markRead(n['id'] as int);
        session.setUnread(r['unread'] as int);
        load();
      } catch (_) {}
    }
    final link = n['link'] as String?;
    if (link != null && link.isNotEmpty && !link.startsWith('/notifications')) shell.openLink(link);
  }

  Future<void> _readAll() async {
    final session = context.read<Session>();
    try {
      await session.api.markAllRead();
      session.setUnread(0);
      await load();
    } on ApiException catch (e) {
      if (mounted) toast(context, e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    final unread = context.watch<Session>().unread;
    return loaded((d) {
      final rows = (d['notifications'] as List).cast<Map<String, dynamic>>();
      return ListView(
        padding: const EdgeInsets.fromLTRB(18, 22, 18, 30),
        children: [
          PageHeader(
            eyebrow: 'Notification center',
            title: 'Notifications',
            description: 'Updates on requests, accounts, and assistance progress.',
            action: Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                OutlinedButton.icon(
                  onPressed: () => HomeShellState.of(context).openSettings(),
                  icon: const Icon(Icons.tune_rounded, size: 18),
                  label: const Text('Settings'),
                ),
                OutlinedButton.icon(
                  onPressed: unread == 0 ? null : _readAll,
                  icon: const Icon(Icons.check_rounded, size: 18),
                  label: const Text('Mark all as read'),
                ),
              ],
            ),
          ),
          Panel(
            children: [
              Padding(
                padding: const EdgeInsets.all(12),
                child: Row(
                  children: [
                    ChoiceChip(
                      label: const Text('All'),
                      selected: !_unreadOnly,
                      onSelected: (_) {
                        setState(() => _unreadOnly = false);
                        load();
                      },
                    ),
                    const SizedBox(width: 8),
                    ChoiceChip(
                      label: Text('Unread ($unread)'),
                      selected: _unreadOnly,
                      onSelected: (_) {
                        setState(() => _unreadOnly = true);
                        load();
                      },
                    ),
                  ],
                ),
              ),
              const Divider(),
              if (rows.isEmpty)
                EmptyState(
                  icon: Icons.notifications_none_rounded,
                  title: 'You’re all caught up',
                  message: 'There are no ${_unreadOnly ? 'unread ' : ''}notifications right now.',
                )
              else
                for (final n in rows) _NotificationRow(n, onTap: () => _open(n)),
            ],
          ),
        ],
      );
    });
  }
}

class _NotificationRow extends StatelessWidget {
  const _NotificationRow(this.n, {required this.onTap});
  final Map<String, dynamic> n;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final unread = n['read'] != true;
    return InkWell(
      onTap: onTap,
      child: Container(
        color: unread ? const Color(0xFFF2FBF7) : Colors.white,
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            IconTile(notificationIcon(n['icon'] as String?), size: 38),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(n['title'] as String, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14)),
                  const SizedBox(height: 2),
                  Text(n['message'] as String, style: const TextStyle(color: BC.ink2, fontSize: 13, height: 1.4)),
                  const SizedBox(height: 4),
                  Text(fmtDateTime(n['created_at'] as String?), style: const TextStyle(color: BC.muted, fontSize: 11)),
                ],
              ),
            ),
            if (unread)
              Container(
                margin: const EdgeInsets.only(top: 6, left: 8),
                width: 8,
                height: 8,
                decoration: const BoxDecoration(color: BC.teal, shape: BoxShape.circle),
              ),
          ],
        ),
      ),
    );
  }
}
