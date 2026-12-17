import 'package:file_picker/file_picker.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'home.dart';
import 'requests.dart';

class NewRequestScreen extends StatefulWidget {
  const NewRequestScreen({super.key, this.reload});
  final ValueNotifier<int>? reload;
  @override
  State<NewRequestScreen> createState() => _NewRequestScreenState();
}

class _NewRequestScreenState extends State<NewRequestScreen> {
  final _item = TextEditingController();
  final _qty = TextEditingController(text: '1');
  final _unit = TextEditingController(text: 'pcs');
  final _clearanceNo = TextEditingController();
  final _why = TextEditingController();
  String? _category;
  String? _urgency;
  Upload? _clearance;
  final List<Upload> _docs = [];
  bool _confirm = false;
  bool _busy = false;
  List<String> _errors = [];
  final _scroll = ScrollController();

  @override
  void initState() {
    super.initState();
    context.read<Session>().ensureMeta().catchError((_) {});
  }

  Future<Upload?> _pick(String field) async {
    final files = await FilePicker.pickFiles(type: FileType.custom, allowedExtensions: ['pdf', 'jpg', 'jpeg', 'png']);
    if (files.isEmpty) return null;
    final bytes = await files.first.readAsBytes();
    if (bytes.length > 4 * 1024 * 1024) {
      if (mounted) toast(context, 'That file is over 4 MB. Choose a smaller photo or PDF.');
      return null;
    }
    return Upload(field, files.first.name, bytes);
  }

  void _reset() {
    _item.clear();
    _qty.text = '1';
    _unit.text = 'pcs';
    _clearanceNo.clear();
    _why.clear();
    setState(() {
      _category = null;
      _urgency = null;
      _clearance = null;
      _docs.clear();
      _confirm = false;
      _errors = [];
    });
  }

  Future<void> _submit() async {
    final errors = <String>[];
    if (_category == null) errors.add('Choose a resource category.');
    if (_item.text.trim().isEmpty) errors.add('Name the item needed.');
    if ((int.tryParse(_qty.text) ?? 0) < 1) errors.add('Enter a quantity of 1 or more.');
    if (_urgency == null) errors.add('Choose an urgency level.');
    if (_why.text.trim().isEmpty) errors.add('Explain why the item is needed.');
    if (_clearanceNo.text.trim().isEmpty && _clearance == null) {
      errors.add('Add the purok clearance number or upload the clearance.');
    }
    if (!_confirm) errors.add('Confirm the request is for donated physical items, not cash.');
    setState(() => _errors = errors);
    if (errors.isNotEmpty) {
      _scroll.animateTo(0, duration: const Duration(milliseconds: 250), curve: Curves.easeOut);
      return;
    }
    setState(() => _busy = true);
    final session = context.read<Session>();
    try {
      final r = await session.api.fileRequest(
        {
          'category': _category!,
          'item_name': _item.text.trim(),
          'quantity': _qty.text.trim(),
          'unit': _unit.text.trim(),
          'urgency': _urgency!,
          'explanation': _why.text.trim(),
          'purok_clearance_no': _clearanceNo.text.trim(),
          'confirm': '1',
        },
        [?_clearance, ..._docs],
      );
      if (!mounted) return;
      final ref = (r['request'] as Map)['ref'] as String;
      _reset();
      final shell = HomeShellState.of(context);
      shell.go(2);
      shell.go(0);
      shell.go(2);
      Navigator.of(context).push(MaterialPageRoute(builder: (_) => RequestDetailScreen(ref: ref, justFiled: true)));
    } on ApiException catch (e) {
      if (e.signedOut) return session.expired();
      if (mounted) setState(() => _errors = e.errors.isEmpty ? [e.message] : e.errors);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = context.watch<Session>();
    if (!s.verified) {
      return ListView(
        padding: const EdgeInsets.all(18),
        children: const [
          PageHeader(eyebrow: 'Assistance request', title: 'New request'),
          Banner2(
            icon: Icons.verified_user_outlined,
            tone: 'amber',
            title: 'Your account must be verified first',
            message: 'The barangay secretary checks your document before you can file requests. You can also visit the barangay hall and staff can file for you.',
          ),
        ],
      );
    }
    final categories = s.list('categories');
    final urgency = s.list('urgency');
    return ListView(
      controller: _scroll,
      padding: const EdgeInsets.fromLTRB(18, 22, 18, 30),
      children: [
        const PageHeader(
          eyebrow: 'Assistance request',
          title: 'New request',
          description: 'Ask the barangay for donated physical items: health supplies, school items or relief goods.',
        ),
        for (final e in _errors)
          Container(
            margin: const EdgeInsets.only(bottom: 10),
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(color: const Color(0xFFFBE9E8), borderRadius: BorderRadius.circular(10)),
            child: Text(
              e,
              style: const TextStyle(color: Color(0xFFA84542), fontWeight: FontWeight.w600),
            ),
          ),
        Panel(
          title: 'Item details',
          subtitle: 'Choose the category that fits the need.',
          padding: const EdgeInsets.all(16),
          children: [
            for (final c in categories)
              _ChoiceCard(
                selected: _category == c['key'],
                icon: categoryIcon(c['key'] as String),
                title: c['label'] as String,
                hint: c['hint'] as String,
                onTap: () => setState(() => _category = c['key'] as String),
              ),
            const SizedBox(height: 8),
            TextField(
              controller: _item,
              decoration: const InputDecoration(
                labelText: 'Item needed *',
                hintText: 'e.g. Wheelchair, school supply set, family food pack',
              ),
            ),
            const SizedBox(height: 16),
            Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _qty,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(labelText: 'Quantity *'),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: TextField(
                    controller: _unit,
                    decoration: const InputDecoration(labelText: 'Unit', hintText: 'pcs, packs, sets'),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 16),
            const Text(
              'Urgency *',
              style: TextStyle(color: BC.ink2, fontWeight: FontWeight.w600, fontSize: 13),
            ),
            const SizedBox(height: 6),
            RadioGroup<String>(
              groupValue: _urgency,
              onChanged: (v) => setState(() => _urgency = v),
              child: Column(
                children: [
                  for (final u in urgency)
                    RadioListTile<String>(
                      value: u['key'] as String,
                      title: Text(u['label'] as String, style: const TextStyle(fontSize: 14)),
                      contentPadding: EdgeInsets.zero,
                      dense: true,
                      activeColor: BC.teal,
                    ),
                ],
              ),
            ),
          ],
        ),
        Panel(
          title: 'Purok clearance & supporting information',
          subtitle: 'Get a purok clearance from your purok chairperson first. It proves you live in ${s.barangay}.',
          padding: const EdgeInsets.all(16),
          children: [
            TextField(
              controller: _clearanceNo,
              decoration: const InputDecoration(
                labelText: 'Purok clearance number',
                hintText: 'As written on the clearance',
              ),
            ),
            const SizedBox(height: 12),
            OutlinedButton.icon(
              onPressed: () async {
                final f = await _pick('clearance');
                if (f != null) setState(() => _clearance = f);
              },
              icon: Icon(_clearance == null ? Icons.upload_file_rounded : Icons.check_circle_rounded, color: BC.teal),
              label: Text(_clearance?.name ?? 'Upload clearance (photo or PDF)', overflow: TextOverflow.ellipsis),
            ),
            const SizedBox(height: 16),
            TextField(
              controller: _why,
              minLines: 4,
              maxLines: 8,
              decoration: const InputDecoration(
                labelText: 'Why is this item needed? *',
                hintText: 'Describe the situation the barangay should consider…',
              ),
            ),
            const SizedBox(height: 12),
            const Text(
              'Supporting documents (optional)',
              style: TextStyle(color: BC.ink2, fontWeight: FontWeight.w600, fontSize: 13),
            ),
            const SizedBox(height: 6),
            for (final d in _docs)
              ListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.attach_file_rounded, color: BC.teal),
                title: Text(d.name, overflow: TextOverflow.ellipsis),
                trailing: IconButton(
                  icon: const Icon(Icons.close_rounded),
                  onPressed: () => setState(() => _docs.remove(d)),
                ),
              ),
            TextButton.icon(
              onPressed: () async {
                final f = await _pick('documents');
                if (f != null) setState(() => _docs.add(f));
              },
              icon: const Icon(Icons.add_rounded),
              label: const Text('Add a document'),
            ),
            CheckboxListTile(
              value: _confirm,
              onChanged: (v) => setState(() => _confirm = v ?? false),
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              title: const Text(
                'This request is for donated physical items only, not cash, loans, or medicine dispensing.',
                style: TextStyle(fontSize: 13.5, color: BC.ink2),
              ),
            ),
            const SizedBox(height: 8),
            FilledButton(onPressed: _busy ? null : _submit, child: Text(_busy ? 'Submitting…' : 'Submit request')),
          ],
        ),
        const Banner2(
          icon: Icons.groups_outlined,
          title: 'People review every request',
          message: 'Priority scores and donor suggestions help barangay officials. They never replace the captain’s decision.',
        ),
      ],
    );
  }
}

class _ChoiceCard extends StatelessWidget {
  const _ChoiceCard({
    required this.selected,
    required this.icon,
    required this.title,
    required this.hint,
    required this.onTap,
  });
  final bool selected;
  final IconData icon;
  final String title;
  final String hint;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 10),
    child: InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(12),
      child: Container(
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(
          color: selected ? const Color(0xFFF2FBF7) : Colors.white,
          border: Border.all(color: selected ? BC.teal : BC.line, width: selected ? 1.5 : 1),
          borderRadius: BorderRadius.circular(12),
        ),
        child: Row(
          children: [
            IconTile(icon, size: 36),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(title, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14)),
                  Text(hint, style: const TextStyle(color: BC.muted, fontSize: 12)),
                ],
              ),
            ),
            Icon(
              selected ? Icons.radio_button_checked_rounded : Icons.radio_button_off_rounded,
              color: selected ? BC.teal : BC.line,
            ),
          ],
        ),
      ),
    ),
  );
}
