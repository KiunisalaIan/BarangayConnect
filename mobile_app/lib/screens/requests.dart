import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'home.dart';

class RequestTile extends StatelessWidget {
  const RequestTile(this.r, {super.key});
  final Map<String, dynamic> r;

  @override
  Widget build(BuildContext context) => InkWell(
    onTap: () =>
        Navigator.of(context).push(MaterialPageRoute(builder: (_) => RequestDetailScreen(ref: r['ref'] as String))),
    child: Container(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      decoration: const BoxDecoration(
        border: Border(bottom: BorderSide(color: BC.line)),
      ),
      child: Row(
        children: [
          IconTile(categoryIcon(r['category'] as String?), size: 38),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('${r['item_name']}', style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14)),
                const SizedBox(height: 2),
                Text(
                  '${r['ref']} · ${r['quantity']} ${r['unit']} · ${fmtDate(r['created_at'] as String?)}',
                  style: const TextStyle(color: BC.muted, fontSize: 12),
                ),
                const SizedBox(height: 7),
                Badge2(r['status_label'] as String, tone: r['status_tone'] as String),
              ],
            ),
          ),
          const Icon(Icons.chevron_right_rounded, color: BC.muted),
        ],
      ),
    ),
  );
}

class RequestsScreen extends StatefulWidget {
  const RequestsScreen({super.key, this.reload});
  final ValueNotifier<int>? reload;
  @override
  State<RequestsScreen> createState() => _RequestsScreenState();
}

class _RequestsScreenState extends State<RequestsScreen> with Loader {
  String _filter = 'all';
  @override
  ValueNotifier<int>? get reloadSignal => widget.reload;
  @override
  Future<Map<String, dynamic>> fetch(Api api) => api.requests();

  @override
  Widget build(BuildContext context) => loaded((d) {
    final all = (d['requests'] as List).cast<Map<String, dynamic>>();
    final rows = switch (_filter) {
      'open' => all.where((r) => r['is_open'] == true).toList(),
      'closed' => all.where((r) => r['is_open'] != true).toList(),
      _ => all,
    };
    return ListView(
      padding: const EdgeInsets.fromLTRB(18, 22, 18, 30),
      children: [
        const PageHeader(
          eyebrow: 'Request tracking',
          title: 'My requests',
          description: 'Follow each request from review to handover.',
        ),
        SegmentedButton<String>(
          segments: const [
            ButtonSegment(value: 'all', label: Text('All')),
            ButtonSegment(value: 'open', label: Text('In progress')),
            ButtonSegment(value: 'closed', label: Text('Closed')),
          ],
          selected: {_filter},
          showSelectedIcon: false,
          onSelectionChanged: (v) => setState(() => _filter = v.first),
          style: SegmentedButton.styleFrom(
            selectedBackgroundColor: BC.mint,
            selectedForegroundColor: BC.tealDark,
            side: const BorderSide(color: BC.line),
          ),
        ),
        const SizedBox(height: 16),
        Panel(
          children: rows.isEmpty
              ? [
                  EmptyState(
                    icon: Icons.description_outlined,
                    title: 'No requests here',
                    message: 'Requests you file appear here with their current step.',
                    action: OutlinedButton(
                      onPressed: () => HomeShellState.of(context).go(1),
                      child: const Text('File a request'),
                    ),
                  ),
                ]
              : [for (final r in rows) RequestTile(r)],
        ),
      ],
    );
  });
}

class RequestDetailScreen extends StatefulWidget {
  const RequestDetailScreen({super.key, required this.ref, this.justFiled = false});
  final String ref;
  final bool justFiled;
  @override
  State<RequestDetailScreen> createState() => _RequestDetailScreenState();
}

class _RequestDetailScreenState extends State<RequestDetailScreen> with Loader {
  bool _busy = false;
  @override
  Future<Map<String, dynamic>> fetch(Api api) => api.request(widget.ref);

  Future<void> _act(Future<Map<String, dynamic>> Function(Api) action, String done) async {
    setState(() => _busy = true);
    final session = context.read<Session>();
    try {
      final d = await action(session.api);
      if (!mounted) return;
      setState(() => data = d);
      toast(context, done);
    } on ApiException catch (e) {
      if (e.signedOut) return session.expired();
      if (mounted) toast(context, e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _cancel() async {
    final reason = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: const Text('Withdraw this request?'),
        content: TextField(
          controller: reason,
          autofocus: true,
          maxLines: 3,
          decoration: const InputDecoration(labelText: 'Reason *', hintText: 'e.g. We already received help'),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Keep it')),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Withdraw')),
        ],
      ),
    );
    if (ok == true) await _act((api) => api.cancel(widget.ref, reason.text.trim()), 'Request withdrawn.');
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(widget.ref)),
    body: loaded((d) {
      final r = d['request'] as Map<String, dynamic>;
      final steps = (r['steps'] as List).cast<Map<String, dynamic>>();
      return ListView(
        padding: const EdgeInsets.fromLTRB(18, 20, 18, 30),
        children: [
          if (widget.justFiled)
            const Banner2(
              icon: Icons.check_rounded,
              title: 'Request submitted',
              message: 'A kagawad will review it next. You’ll get a notification at every step.',
            ),
          Eyebrow(r['category_label'] as String),
          Text('${r['item_name']}', style: Theme.of(context).textTheme.headlineSmall),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Badge2(r['status_label'] as String, tone: r['status_tone'] as String),
              Text(
                '${r['quantity']} ${r['unit']} · ${r['urgency_label']}',
                style: const TextStyle(color: BC.muted, fontSize: 13),
              ),
            ],
          ),
          const SizedBox(height: 18),
          if (r['can_acknowledge'] == true)
            Padding(
              padding: const EdgeInsets.only(bottom: 18),
              child: FilledButton.icon(
                onPressed: _busy
                    ? null
                    : () => _act((api) => api.acknowledge(widget.ref), 'Thank you. Receipt confirmed.'),
                icon: const Icon(Icons.check_rounded),
                label: const Text('I received the items'),
              ),
            ),
          Panel(
            title: 'Progress',
            subtitle: 'Every request follows the same review order.',
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 4),
            children: [for (var i = 0; i < steps.length; i++) _Step(steps[i], last: i == steps.length - 1)],
          ),
          Panel(
            title: 'Request details',
            padding: const EdgeInsets.all(16),
            children: [
              _Detail('Reference', r['ref'] as String),
              _Detail('Filed', fmtDateTime(r['created_at'] as String?)),
              _Detail('Purok', 'Purok ${r['purok']}'),
              if (r['purok_clearance_no'] != null) _Detail('Purok clearance no.', r['purok_clearance_no'] as String),
              if (r['release_date'] != null) _Detail('Release date', fmtDate(r['release_date'] as String?)),
              if (r['decision_reason'] != null) _Detail('Captain’s note', r['decision_reason'] as String),
              _Detail('Why it’s needed', r['explanation'] as String),
              if ((r['attachments'] as List).isNotEmpty)
                _Detail('Documents', (r['attachments'] as List).map((a) => a['filename']).join('\n')),
            ],
          ),
          if (r['can_cancel'] == true)
            OutlinedButton(onPressed: _busy ? null : _cancel, child: const Text('Withdraw request')),
        ],
      );
    }),
  );
}

class _Step extends StatelessWidget {
  const _Step(this.s, {required this.last});
  final Map<String, dynamic> s;
  final bool last;

  @override
  Widget build(BuildContext context) {
    final state = s['state'] as String;
    final (color, icon) = switch (state) {
      'done' => (BC.teal, Icons.check_rounded),
      'rejected' => (BC.red, Icons.close_rounded),
      _ => (BC.line, null),
    };
    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Column(
            children: [
              Container(
                width: 24,
                height: 24,
                decoration: BoxDecoration(
                  color: state == 'pending' ? Colors.white : color,
                  shape: BoxShape.circle,
                  border: Border.all(color: color, width: 2),
                ),
                child: icon == null ? null : Icon(icon, size: 14, color: Colors.white),
              ),
              if (!last) Expanded(child: Container(width: 2, color: state == 'done' ? BC.teal : BC.line)),
            ],
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Padding(
              padding: const EdgeInsets.only(bottom: 16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    s['title'] as String,
                    style: TextStyle(
                      fontWeight: FontWeight.w700,
                      fontSize: 14,
                      color: state == 'pending' ? BC.muted : BC.ink,
                    ),
                  ),
                  if (s['at'] != null)
                    Text(fmtDateTime(s['at'] as String?), style: const TextStyle(color: BC.muted, fontSize: 11.5)),
                  const SizedBox(height: 3),
                  Text(s['note'] as String, style: const TextStyle(color: BC.ink2, fontSize: 12.5, height: 1.4)),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _Detail extends StatelessWidget {
  const _Detail(this.label, this.value);
  final String label;
  final String value;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: const TextStyle(color: BC.muted, fontSize: 12)),
        const SizedBox(height: 2),
        Text(value, style: const TextStyle(fontSize: 14, height: 1.4)),
      ],
    ),
  );
}
