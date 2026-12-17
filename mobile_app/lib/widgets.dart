import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';

import 'theme.dart';

/// Same mark as the website: a heart in a teal tile, "Barangay" bold + "Connect".
class Logo extends StatelessWidget {
  const Logo({super.key, this.size = 18, this.light = false});
  final double size;
  final bool light;

  @override
  Widget build(BuildContext context) {
    final color = light ? Colors.white : BC.ink;
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Container(
          width: size * 1.9,
          height: size * 1.9,
          decoration: BoxDecoration(
            color: light ? Colors.white.withValues(alpha: .14) : BC.teal,
            borderRadius: BorderRadius.circular(size * .5),
          ),
          child: Icon(Icons.favorite_border_rounded, color: Colors.white, size: size * 1.1),
        ),
        SizedBox(width: size * .55),
        Text.rich(
          TextSpan(
            children: [
              TextSpan(
                text: 'Barangay',
                style: TextStyle(fontWeight: FontWeight.w800, color: color),
              ),
              TextSpan(
                text: 'Connect',
                style: TextStyle(fontWeight: FontWeight.w600, color: color),
              ),
            ],
          ),
          style: TextStyle(fontFamily: BC.heading, fontSize: size, letterSpacing: -.4),
        ),
      ],
    );
  }
}

class Eyebrow extends StatelessWidget {
  const Eyebrow(this.text, {super.key});
  final String text;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 8),
    child: Text(
      text.toUpperCase(),
      style: const TextStyle(color: BC.teal, fontSize: 11.5, fontWeight: FontWeight.w700, letterSpacing: 1.4),
    ),
  );
}

class PageHeader extends StatelessWidget {
  const PageHeader({super.key, required this.title, this.description, this.eyebrow, this.action});
  final String title;
  final String? description;
  final String? eyebrow;
  final Widget? action;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 20),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (eyebrow != null) Eyebrow(eyebrow!),
        Text(title, style: Theme.of(context).textTheme.headlineSmall),
        if (description != null)
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Text(description!, style: const TextStyle(color: BC.muted, fontSize: 14, height: 1.45)),
          ),
        if (action != null) Padding(padding: const EdgeInsets.only(top: 16), child: action),
      ],
    ),
  );
}

class Badge2 extends StatelessWidget {
  const Badge2(this.text, {super.key, this.tone = 'neutral'});
  final String text;
  final String tone;

  @override
  Widget build(BuildContext context) {
    final (fg, bg) = BC.tones[tone] ?? BC.tones['neutral']!;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
      decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(99)),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: 6,
            height: 6,
            decoration: BoxDecoration(color: fg, shape: BoxShape.circle),
          ),
          const SizedBox(width: 6),
          Text(
            text,
            style: TextStyle(color: fg, fontSize: 11, fontWeight: FontWeight.w700),
          ),
        ],
      ),
    );
  }
}

class Panel extends StatelessWidget {
  const Panel({super.key, this.title, this.subtitle, this.trailing, required this.children, this.padding});
  final String? title;
  final String? subtitle;
  final Widget? trailing;
  final List<Widget> children;
  final EdgeInsets? padding;

  @override
  Widget build(BuildContext context) => Container(
    margin: const EdgeInsets.only(bottom: 18),
    decoration: BoxDecoration(
      borderRadius: BorderRadius.circular(15),
      boxShadow: const [BoxShadow(color: Color(0x0918403D), blurRadius: 20, offset: Offset(0, 5))],
    ),
    // A Material (not a colored box) so list tiles inside keep their ink and tap feedback.
    child: Material(
      color: Colors.white,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(15),
        side: const BorderSide(color: BC.line),
      ),
      clipBehavior: Clip.antiAlias,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (title != null)
            Container(
              padding: const EdgeInsets.fromLTRB(18, 16, 14, 14),
              decoration: const BoxDecoration(
                border: Border(bottom: BorderSide(color: BC.line)),
              ),
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(title!, style: Theme.of(context).textTheme.titleMedium),
                        if (subtitle != null)
                          Padding(
                            padding: const EdgeInsets.only(top: 3),
                            child: Text(subtitle!, style: const TextStyle(color: BC.muted, fontSize: 12)),
                          ),
                      ],
                    ),
                  ),
                  ?trailing,
                ],
              ),
            ),
          if (padding != null)
            Padding(
              padding: padding!,
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: children),
            )
          else
            ...children,
        ],
      ),
    ),
  );
}

class IconTile extends StatelessWidget {
  const IconTile(this.icon, {super.key, this.tone = 'teal', this.size = 40});
  final IconData icon;
  final String tone;
  final double size;

  static const _tones = <String, (Color, Color)>{
    'teal': (BC.teal, BC.mint),
    'blue': (BC.blue, Color(0xFFE9F2F8)),
    'violet': (BC.violet, Color(0xFFEEEBF8)),
    'green': (Color(0xFF237565), Color(0xFFE5F5EF)),
    'amber': (BC.amber, Color(0xFFFFF3DF)),
    'red': (BC.red, Color(0xFFFBE9E8)),
    'solid': (Colors.white, BC.teal),
  };

  @override
  Widget build(BuildContext context) {
    final (fg, bg) = _tones[tone] ?? _tones['teal']!;
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(size * .27)),
      child: Icon(icon, color: fg, size: size * .5),
    );
  }
}

class StatCard extends StatelessWidget {
  const StatCard({
    super.key,
    required this.label,
    required this.value,
    required this.detail,
    required this.icon,
    this.tone = 'teal',
  });
  final String label;
  final int value;
  final String detail;
  final IconData icon;
  final String tone;

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(16),
    decoration: BoxDecoration(
      color: Colors.white,
      border: Border.all(color: BC.line),
      borderRadius: BorderRadius.circular(13),
    ),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        IconTile(icon, tone: tone),
        const SizedBox(width: 14),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(label, style: const TextStyle(color: BC.muted, fontSize: 12.5)),
              const SizedBox(height: 2),
              Row(
                crossAxisAlignment: CrossAxisAlignment.baseline,
                textBaseline: TextBaseline.alphabetic,
                children: [
                  Text(
                    '$value',
                    style: const TextStyle(fontFamily: BC.heading, fontSize: 24, fontWeight: FontWeight.w800),
                  ),
                  const SizedBox(width: 8),
                  Flexible(
                    child: Text(detail, style: const TextStyle(color: BC.muted, fontSize: 11.5)),
                  ),
                ],
              ),
            ],
          ),
        ),
      ],
    ),
  );
}

class EmptyState extends StatelessWidget {
  const EmptyState({super.key, required this.icon, required this.title, required this.message, this.action});
  final IconData icon;
  final String title;
  final String message;
  final Widget? action;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 40, horizontal: 24),
    child: Column(
      children: [
        Container(
          width: 52,
          height: 52,
          decoration: const BoxDecoration(color: BC.mint, shape: BoxShape.circle),
          child: Icon(icon, color: BC.teal),
        ),
        const SizedBox(height: 14),
        Text(title, style: Theme.of(context).textTheme.titleMedium, textAlign: TextAlign.center),
        const SizedBox(height: 6),
        Text(
          message,
          style: const TextStyle(color: BC.muted, fontSize: 13),
          textAlign: TextAlign.center,
        ),
        if (action != null) Padding(padding: const EdgeInsets.only(top: 16), child: action),
      ],
    ),
  );
}

/// Error with a retry button, for screens that failed to load.
class LoadError extends StatelessWidget {
  const LoadError(this.message, {super.key, required this.onRetry});
  final String message;
  final VoidCallback onRetry;
  @override
  Widget build(BuildContext context) => EmptyState(
    icon: Icons.wifi_off_rounded,
    title: 'Couldn\'t load this page',
    message: message,
    action: OutlinedButton(onPressed: onRetry, child: const Text('Try again')),
  );
}

class Banner2 extends StatelessWidget {
  const Banner2({
    super.key,
    required this.icon,
    required this.title,
    required this.message,
    this.badge,
    this.tone = 'green',
  });
  final IconData icon;
  final String title;
  final String message;
  final Widget? badge;
  final String tone;

  @override
  Widget build(BuildContext context) {
    final (border, bg) = switch (tone) {
      'amber' => (const Color(0xFFF2DDB6), const Color(0xFFFFF9EE)),
      'red' => (const Color(0xFFF0CFCD), const Color(0xFFFDF4F3)),
      _ => (const Color(0xFFCCE5DC), const Color(0xFFF2FBF7)),
    };
    return Container(
      margin: const EdgeInsets.only(bottom: 18),
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: bg,
        border: Border.all(color: border),
        borderRadius: BorderRadius.circular(13),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          IconTile(icon, tone: tone == 'green' ? 'teal' : tone),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(title, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14)),
                const SizedBox(height: 3),
                Text(message, style: const TextStyle(color: BC.ink2, fontSize: 12.5, height: 1.45)),
                if (badge != null) Padding(padding: const EdgeInsets.only(top: 10), child: badge),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------- dates

final _manila = const Duration(hours: 8);

DateTime? parseDate(String? iso) => iso == null ? null : DateTime.tryParse(iso);

/// Dates as the website shows them, in Philippine time.
String fmtDate(String? iso) {
  final d = parseDate(iso);
  if (d == null) return '';
  final local = iso!.length <= 10 ? d : d.toUtc().add(_manila);
  return DateFormat('MMM d, y').format(local);
}

String fmtDateTime(String? iso) {
  final d = parseDate(iso);
  if (d == null) return '';
  return DateFormat("MMM d, y '·' h:mm a").format(d.toUtc().add(_manila));
}

IconData categoryIcon(String? category) => switch (category) {
  'health' => Icons.favorite_border_rounded,
  'education' => Icons.menu_book_outlined,
  'relief' => Icons.shield_outlined,
  _ => Icons.inventory_2_outlined,
};

IconData notificationIcon(String? icon) => switch (icon) {
  'check' => Icons.check_rounded,
  'file' => Icons.description_outlined,
  'user' => Icons.person_outline_rounded,
  'resource' => Icons.inventory_2_outlined,
  'match' => Icons.swap_horiz_rounded,
  'shield' => Icons.verified_user_outlined,
  'megaphone' => Icons.campaign_outlined,
  'history' => Icons.history_rounded,
  _ => Icons.notifications_none_rounded,
};

void toast(BuildContext context, String message) => ScaffoldMessenger.of(context)
  ..hideCurrentSnackBar()
  ..showSnackBar(SnackBar(content: Text(message)));
