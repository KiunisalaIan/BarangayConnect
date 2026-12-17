import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api.dart';
import '../push.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'drives.dart';
import 'new_request.dart';
import 'notifications.dart';
import 'requests.dart';
import 'settings.dart';

/// Signed-in shell: same five places as the website's resident menu.
class HomeShell extends StatefulWidget {
  const HomeShell({super.key});
  @override
  State<HomeShell> createState() => HomeShellState();
}

class HomeShellState extends State<HomeShell> {
  int _tab = 0;
  final _reloads = List.generate(5, (_) => ValueNotifier(0));
  late final PushService _push;

  static HomeShellState of(BuildContext context) => context.findAncestorStateOfType<HomeShellState>()!;

  @override
  void initState() {
    super.initState();
    final push = _push = context.read<Session>().push;
    push.onOpen = openLink;
    final pending = push.pendingLink;
    if (pending != null) {
      push.pendingLink = null;
      WidgetsBinding.instance.addPostFrameCallback((_) => openLink(pending));
    }
  }

  @override
  void dispose() {
    if (_push.onOpen == openLink) _push.onOpen = null;
    super.dispose();
  }

  void go(int tab) {
    _reloads[tab].value++;
    setState(() => _tab = tab);
  }

  /// Open a link from a notification: /requests/REF, /drives/, else the inbox.
  void openLink(String link) {
    final path = Uri.tryParse(link)?.path ?? link;
    final m = RegExp(r'^/requests/([A-Za-z0-9-]+)$').firstMatch(path);
    if (m != null) {
      Navigator.of(context).popUntil((r) => r.isFirst);
      Navigator.of(context).push(MaterialPageRoute(builder: (_) => RequestDetailScreen(ref: m.group(1)!)));
      go(2);
    } else if (path.startsWith('/drives')) {
      go(3);
    } else {
      go(4);
    }
  }

  void openSettings() =>
      Navigator.of(context).push(MaterialPageRoute(builder: (_) => const NotificationSettingsScreen()));

  @override
  Widget build(BuildContext context) {
    final s = context.watch<Session>();
    final pages = [
      DashboardScreen(reload: _reloads[0]),
      NewRequestScreen(reload: _reloads[1]),
      RequestsScreen(reload: _reloads[2]),
      DrivesScreen(reload: _reloads[3]),
      NotificationsScreen(reload: _reloads[4]),
    ];
    return Scaffold(
      appBar: AppBar(
        titleSpacing: 18,
        title: const Logo(size: 16),
        actions: [
          _BellButton(unread: s.unread, active: _tab == 4, onTap: () => go(4)),
          const SizedBox(width: 10),
          _AccountMenu(onSettings: openSettings),
          const SizedBox(width: 14),
        ],
      ),
      body: IndexedStack(index: _tab, children: pages),
      bottomNavigationBar: NavigationBarTheme(
        data: NavigationBarThemeData(
          backgroundColor: BC.tealDark,
          indicatorColor: Colors.white.withValues(alpha: .14),
          iconTheme: WidgetStateProperty.resolveWith(
            (st) => IconThemeData(color: st.contains(WidgetState.selected) ? Colors.white : Colors.white70, size: 22),
          ),
          labelTextStyle: WidgetStateProperty.resolveWith(
            (st) => TextStyle(
              fontSize: 10.5,
              fontWeight: FontWeight.w700,
              color: st.contains(WidgetState.selected) ? Colors.white : Colors.white70,
            ),
          ),
        ),
        child: NavigationBar(
          selectedIndex: _tab,
          height: 66,
          onDestinationSelected: go,
          destinations: [
            const NavigationDestination(icon: Icon(Icons.home_outlined), label: 'Dashboard'),
            const NavigationDestination(icon: Icon(Icons.add_rounded), label: 'New request'),
            const NavigationDestination(icon: Icon(Icons.description_outlined), label: 'My requests'),
            const NavigationDestination(icon: Icon(Icons.campaign_outlined), label: 'Drives'),
            NavigationDestination(
              icon: Badge(
                isLabelVisible: s.unread > 0,
                label: Text('${s.unread}'),
                backgroundColor: BC.lime,
                textColor: BC.tealDark,
                child: const Icon(Icons.notifications_none_rounded),
              ),
              label: 'Notifications',
            ),
          ],
        ),
      ),
    );
  }
}

class _BellButton extends StatelessWidget {
  const _BellButton({required this.unread, required this.active, required this.onTap});
  final int unread;
  final bool active;
  final VoidCallback onTap;
  @override
  Widget build(BuildContext context) => InkWell(
    onTap: onTap,
    borderRadius: BorderRadius.circular(10),
    child: Container(
      width: 38,
      height: 38,
      decoration: BoxDecoration(
        color: active ? BC.mint : Colors.white,
        border: Border.all(color: active ? BC.teal : BC.line),
        borderRadius: BorderRadius.circular(10),
      ),
      child: Stack(
        alignment: Alignment.center,
        children: [
          Icon(Icons.notifications_none_rounded, size: 20, color: active ? BC.teal : BC.ink2),
          if (unread > 0)
            Positioned(
              right: 8,
              top: 8,
              child: Container(
                width: 7,
                height: 7,
                decoration: BoxDecoration(
                  color: BC.red,
                  shape: BoxShape.circle,
                  border: Border.all(color: Colors.white),
                ),
              ),
            ),
        ],
      ),
    ),
  );
}

class _AccountMenu extends StatelessWidget {
  const _AccountMenu({required this.onSettings});
  final VoidCallback onSettings;

  @override
  Widget build(BuildContext context) {
    final s = context.watch<Session>();
    final u = s.user!;
    return PopupMenuButton<String>(
      tooltip: 'Account menu',
      offset: const Offset(0, 46),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: const BorderSide(color: BC.line),
      ),
      color: Colors.white,
      onSelected: (v) async {
        if (v == 'settings') onSettings();
        if (v == 'logout') await context.read<Session>().logout();
      },
      itemBuilder: (_) => [
        PopupMenuItem(
          enabled: false,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                u['full_name'] as String,
                style: const TextStyle(fontWeight: FontWeight.w700, color: BC.ink),
              ),
              Text('Resident · ${u['account_id']}', style: const TextStyle(fontSize: 12, color: BC.muted)),
            ],
          ),
        ),
        const PopupMenuDivider(),
        const PopupMenuItem(value: 'settings', child: _MenuRow(Icons.tune_rounded, 'Notification settings')),
        const PopupMenuItem(value: 'logout', child: _MenuRow(Icons.logout_rounded, 'Sign out')),
      ],
      child: CircleAvatar(
        radius: 18,
        backgroundColor: BC.lime,
        child: Text(
          u['initials'] as String,
          style: const TextStyle(color: BC.tealDark, fontSize: 11.5, fontWeight: FontWeight.w800),
        ),
      ),
    );
  }
}

class _MenuRow extends StatelessWidget {
  const _MenuRow(this.icon, this.label);
  final IconData icon;
  final String label;
  @override
  Widget build(BuildContext context) => Row(
    mainAxisSize: MainAxisSize.min,
    children: [
      Icon(icon, size: 18, color: BC.ink2),
      const SizedBox(width: 10),
      Flexible(
        child: Text(
          label,
          style: const TextStyle(fontWeight: FontWeight.w600, color: BC.ink2),
        ),
      ),
    ],
  );
}

/// Loads data for a tab, with pull-to-refresh, errors and sign-out handling.
mixin Loader<T extends StatefulWidget> on State<T> {
  Map<String, dynamic>? data;
  String? loadError;

  Future<Map<String, dynamic>> fetch(Api api);
  ValueNotifier<int>? get reloadSignal => null;

  @override
  void initState() {
    super.initState();
    reloadSignal?.addListener(load);
    load();
  }

  @override
  void dispose() {
    reloadSignal?.removeListener(load);
    super.dispose();
  }

  Future<void> load() async {
    final session = context.read<Session>();
    try {
      final d = await fetch(session.api);
      if (!mounted) return;
      if (d['unread'] is int) session.setUnread(d['unread'] as int);
      setState(() {
        data = d;
        loadError = null;
      });
    } on ApiException catch (e) {
      if (e.signedOut) {
        await session.expired();
        return;
      }
      if (mounted) setState(() => loadError = e.message);
    }
  }

  Widget loaded(Widget Function(Map<String, dynamic> d) builder) {
    if (data == null && loadError != null) return LoadError(loadError!, onRetry: load);
    if (data == null) return const Center(child: CircularProgressIndicator(color: BC.teal));
    return RefreshIndicator(color: BC.teal, onRefresh: load, child: builder(data!));
  }
}

// ------------------------------------------------------------------- dashboard

class DashboardScreen extends StatefulWidget {
  const DashboardScreen({super.key, this.reload});
  final ValueNotifier<int>? reload;
  @override
  State<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends State<DashboardScreen> with Loader {
  @override
  ValueNotifier<int>? get reloadSignal => widget.reload;

  @override
  Future<Map<String, dynamic>> fetch(Api api) async {
    final d = await api.dashboard();
    if (mounted) context.read<Session>().setUser(d['user'] as Map<String, dynamic>);
    return d;
  }

  @override
  Widget build(BuildContext context) => loaded((d) {
    final u = d['user'] as Map<String, dynamic>;
    final stats = d['stats'] as Map<String, dynamic>;
    final requests = (d['requests'] as List).cast<Map<String, dynamic>>();
    final drives = (d['drives'] as List).cast<Map<String, dynamic>>();
    final shell = HomeShellState.of(context);
    final verified = u['status'] == 'verified';
    return ListView(
      padding: const EdgeInsets.fromLTRB(18, 22, 18, 30),
      children: [
        PageHeader(
          eyebrow: DateFormat('EEEE, MMMM d').format(DateTime.now().toUtc().add(const Duration(hours: 8))),
          title: 'Good day, ${u['first_name']}',
          description: 'Here’s what’s happening with your assistance requests.',
          action: verified
              ? FilledButton.icon(
                  onPressed: () => shell.go(1),
                  icon: const Icon(Icons.add_rounded),
                  label: const Text('New request'),
                )
              : null,
        ),
        switch (u['status']) {
          'verified' => Banner2(
            icon: Icons.verified_user_outlined,
            title: 'Your resident account is verified',
            message: 'Account ID ${u['account_id']} · Purok ${u['purok']}',
            badge: const Badge2('Verified', tone: 'green'),
          ),
          'pending' => const Banner2(
            icon: Icons.verified_user_outlined,
            tone: 'amber',
            title: 'Your account is waiting for verification',
            message: 'The barangay secretary will check your document. You can file requests once verified, or visit the barangay hall and staff can file for you.',
            badge: Badge2('Pending', tone: 'amber'),
          ),
          _ => const Banner2(
            icon: Icons.verified_user_outlined,
            tone: 'red',
            title: 'Your account could not be verified',
            message: 'Please visit the barangay hall to update your details.',
            badge: Badge2('Not verified', tone: 'red'),
          ),
        },
        StatCard(
          label: 'Active requests',
          value: stats['active'] as int,
          detail: 'Being reviewed or prepared',
          icon: Icons.description_outlined,
          tone: 'blue',
        ),
        const SizedBox(height: 12),
        StatCard(
          label: 'Approved',
          value: stats['approved'] as int,
          detail: 'Across all requests',
          icon: Icons.swap_horiz_rounded,
          tone: 'violet',
        ),
        const SizedBox(height: 12),
        StatCard(
          label: 'Completed',
          value: stats['completed'] as int,
          detail: 'Items received',
          icon: Icons.check_rounded,
          tone: 'green',
        ),
        const SizedBox(height: 18),
        if (drives.isNotEmpty)
          Panel(
            title: 'Donation drives for Purok ${u['purok']}',
            subtitle: 'Announced by the barangay.',
            trailing: TextButton(onPressed: () => shell.go(3), child: const Text('View all')),
            padding: const EdgeInsets.all(14),
            children: [for (final dr in drives) DriveCard(dr)],
          ),
        Panel(
          title: 'Recent requests',
          subtitle: 'Your latest assistance requests.',
          trailing: TextButton(onPressed: () => shell.go(2), child: const Text('View all')),
          children: requests.isEmpty
              ? [
                  const EmptyState(
                    icon: Icons.description_outlined,
                    title: 'No requests yet',
                    message: 'When you file a request, you can follow each step here.',
                  ),
                ]
              : [for (final r in requests) RequestTile(r)],
        ),
      ],
    );
  });
}
