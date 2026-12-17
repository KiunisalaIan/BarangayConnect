import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../theme.dart';
import '../widgets.dart';
import 'home.dart';

class DriveCard extends StatelessWidget {
  const DriveCard(this.d, {super.key});
  final Map<String, dynamic> d;

  @override
  Widget build(BuildContext context) {
    final ends = d['ends_on'] as String?;
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: BC.soft,
        border: Border.all(color: BC.line),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Eyebrow(d['category_label'] as String),
          Text(d['title'] as String, style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 4),
          Text(d['details'] as String, style: const TextStyle(color: BC.ink2, fontSize: 13, height: 1.45)),
          const SizedBox(height: 10),
          Wrap(
            spacing: 8,
            runSpacing: 6,
            children: [
              Badge2(d['puroks'] as String),
              Badge2(
                '${fmtDate(d['starts_on'] as String?)}${ends != null ? ' to ${fmtDate(ends)}' : ' onward'}',
                tone: 'blue',
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class DrivesScreen extends StatefulWidget {
  const DrivesScreen({super.key, this.reload});
  final ValueNotifier<int>? reload;
  @override
  State<DrivesScreen> createState() => _DrivesScreenState();
}

class _DrivesScreenState extends State<DrivesScreen> with Loader {
  @override
  ValueNotifier<int>? get reloadSignal => widget.reload;
  @override
  Future<Map<String, dynamic>> fetch(Api api) => api.drives();

  @override
  Widget build(BuildContext context) => loaded((d) {
    final rows = (d['drives'] as List).cast<Map<String, dynamic>>();
    return ListView(
      padding: const EdgeInsets.fromLTRB(18, 22, 18, 30),
      children: [
        const PageHeader(
          eyebrow: 'Barangay announcements',
          title: 'Donation drives',
          description: 'Drives the barangay announced for your purok.',
        ),
        if (rows.isEmpty)
          const Panel(
            children: [
              EmptyState(
                icon: Icons.campaign_outlined,
                title: 'No open drives',
                message: 'New drives for your purok will appear here.',
              ),
            ],
          )
        else
          for (final dr in rows) DriveCard(dr),
      ],
    );
  });
}
