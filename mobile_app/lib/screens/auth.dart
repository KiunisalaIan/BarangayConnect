import 'package:file_picker/file_picker.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key});
  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _account = TextEditingController();
  final _password = TextEditingController();
  bool _hide = true;
  bool _busy = false;
  String? _error;

  Future<void> _submit() async {
    if (_account.text.trim().isEmpty || _password.text.isEmpty) {
      setState(() => _error = 'Enter your account ID or email and your password.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await context.read<Session>().login(_account.text.trim(), _password.text);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.white,
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(22, 28, 22, 28),
          children: [
            const Align(alignment: Alignment.centerLeft, child: Logo(size: 20)),
            const SizedBox(height: 44),
            const Eyebrow('Welcome back'),
            Text('Sign in to your account', style: Theme.of(context).textTheme.headlineSmall),
            const SizedBox(height: 8),
            const Text(
              'Use the account ID issued when your resident account was verified, or your email.',
              style: TextStyle(color: BC.muted, fontSize: 15, height: 1.45),
            ),
            const SizedBox(height: 28),
            if (_error != null) _ErrorBox(_error!),
            TextField(
              key: const Key('account'),
              controller: _account,
              decoration: const InputDecoration(labelText: 'Account ID or email', hintText: 'e.g. RES-2026-0001'),
              keyboardType: TextInputType.emailAddress,
              autocorrect: false,
              textInputAction: TextInputAction.next,
            ),
            const SizedBox(height: 18),
            TextField(
              key: const Key('password'),
              controller: _password,
              obscureText: _hide,
              decoration: InputDecoration(
                labelText: 'Password',
                suffixIcon: TextButton(
                  onPressed: () => setState(() => _hide = !_hide),
                  child: Text(_hide ? 'Show' : 'Hide'),
                ),
              ),
              onSubmitted: (_) => _submit(),
            ),
            const SizedBox(height: 10),
            const Text('Forgot it? Ask the barangay office.', style: TextStyle(color: BC.muted, fontSize: 13)),
            const SizedBox(height: 22),
            FilledButton(
              onPressed: _busy ? null : _submit,
              child: _busy
                  ? const SizedBox(
                      width: 20,
                      height: 20,
                      child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                    )
                  : const Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [Text('Sign in'), SizedBox(width: 8), Icon(Icons.arrow_forward_rounded, size: 18)],
                    ),
            ),
            const SizedBox(height: 30),
            Wrap(
              alignment: WrapAlignment.center,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                const Text('New to BarangayConnect?', style: TextStyle(color: BC.ink2)),
                TextButton(
                  onPressed: () =>
                      Navigator.of(context).push(MaterialPageRoute(builder: (_) => const RegisterScreen())),
                  child: const Text('Create an account'),
                ),
              ],
            ),
            const SizedBox(height: 18),
            Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(color: BC.soft, borderRadius: BorderRadius.circular(12)),
              child: const Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(Icons.verified_user_outlined, color: BC.teal, size: 18),
                  SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      'This app is for residents. Barangay staff and donor organizations use the BarangayConnect website.',
                      style: TextStyle(color: BC.ink2, fontSize: 12.5, height: 1.45),
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _ErrorBox extends StatelessWidget {
  const _ErrorBox(this.message);
  final String message;
  @override
  Widget build(BuildContext context) => Container(
    margin: const EdgeInsets.only(bottom: 18),
    padding: const EdgeInsets.all(13),
    decoration: BoxDecoration(
      color: const Color(0xFFFBE9E8),
      borderRadius: BorderRadius.circular(10),
      border: Border.all(color: const Color(0xFFF0CFCD)),
    ),
    child: Text(
      message,
      style: const TextStyle(color: Color(0xFFA84542), fontWeight: FontWeight.w600, fontSize: 13.5),
    ),
  );
}

// --------------------------------------------------------------------- sign up

class RegisterScreen extends StatefulWidget {
  const RegisterScreen({super.key});
  @override
  State<RegisterScreen> createState() => _RegisterScreenState();
}

class _RegisterScreenState extends State<RegisterScreen> {
  final _name = TextEditingController();
  final _mobile = TextEditingController();
  final _address = TextEditingController();
  final _email = TextEditingController();
  final _pw = TextEditingController();
  final _pw2 = TextEditingController();
  int? _purok;
  Upload? _doc;
  bool _consent = false;
  bool _busy = false;
  List<String> _errors = [];

  @override
  void initState() {
    super.initState();
    context.read<Session>().ensureMeta().catchError((_) {});
  }

  Future<void> _pick() async {
    final files = await FilePicker.pickFiles(type: FileType.custom, allowedExtensions: ['pdf', 'jpg', 'jpeg', 'png']);
    if (files.isEmpty) return;
    final f = files.first;
    final bytes = await f.readAsBytes();
    if (bytes.length > 4 * 1024 * 1024) {
      if (mounted) toast(context, 'That file is over 4 MB. Choose a smaller photo or PDF.');
      return;
    }
    setState(() => _doc = Upload('document', f.name, bytes));
  }

  Future<void> _submit() async {
    final errors = <String>[];
    if (_name.text.trim().isEmpty ||
        _mobile.text.trim().isEmpty ||
        _email.text.trim().isEmpty ||
        _address.text.trim().isEmpty) {
      errors.add('Fill in every required field.');
    }
    if (_purok == null) errors.add('Choose your purok.');
    if (_pw.text.length < 8) errors.add('Use a password of at least 8 characters.');
    if (_pw.text != _pw2.text) errors.add('The two passwords do not match.');
    if (_doc == null) errors.add('Attach a verification document.');
    if (!_consent) errors.add('Please confirm the information is true and accept the privacy policy.');
    setState(() => _errors = errors);
    if (errors.isNotEmpty) return;
    setState(() => _busy = true);
    try {
      final r = await context.read<Session>().api.register({
        'full_name': _name.text.trim(),
        'purok': '$_purok',
        'mobile': _mobile.text.trim(),
        'address': _address.text.trim(),
        'email': _email.text.trim(),
        'password': _pw.text,
        'password2': _pw2.text,
        'consent': '1',
      }, _doc!);
      if (!mounted) return;
      Navigator.of(context)
          .pushReplacement(MaterialPageRoute(builder: (_) => RegisteredScreen(accountId: r['account_id'] as String)));
    } on ApiException catch (e) {
      if (mounted) setState(() => _errors = e.errors.isEmpty ? [e.message] : e.errors);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = context.watch<Session>();
    return Scaffold(
      appBar: AppBar(title: const Logo(size: 16), titleSpacing: 0),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(18, 24, 18, 32),
        children: [
          const Eyebrow('Join BarangayConnect'),
          Text('Create your account', style: Theme.of(context).textTheme.headlineSmall),
          const SizedBox(height: 6),
          Text(
            'Register as a ${s.barangay} resident. Donor organizations sign up on the BarangayConnect website.',
            style: const TextStyle(color: BC.muted, fontSize: 14, height: 1.45),
          ),
          const SizedBox(height: 20),
          for (final e in _errors) _ErrorBox(e),
          Panel(
            padding: const EdgeInsets.all(18),
            children: [
              const _Section('01', 'Personal information', 'Tell us who you are.'),
              _field(_name, 'Full name', 'Juan Dela Cruz', key: 'full_name'),
              DropdownButtonFormField<int>(
                key: const Key('purok'),
                initialValue: _purok,
                decoration: const InputDecoration(labelText: 'Purok *'),
                hint: const Text('Select purok'),
                items: [for (var n = 1; n <= s.purokCount; n++) DropdownMenuItem(value: n, child: Text('Purok $n'))],
                onChanged: (v) => setState(() => _purok = v),
              ),
              const SizedBox(height: 16),
              _field(_mobile, 'Mobile number', '09XX XXX XXXX', type: TextInputType.phone, key: 'mobile'),
              _field(_address, 'Complete address', 'House no., street, purok, Gusa, Cagayan de Oro', key: 'address'),
              const Divider(height: 28),
              const _Section(
                '02',
                'Account & verification',
                'The barangay checks your document before activating the account.',
              ),
              _field(_email, 'Email address', 'name@email.com', type: TextInputType.emailAddress, key: 'email'),
              _field(_pw, 'Create password', 'At least 8 characters', obscure: true, key: 'pw'),
              _field(_pw2, 'Confirm password', 'Type the password again', obscure: true, key: 'pw2'),
              const Text(
                'Verification document *',
                style: TextStyle(color: BC.ink2, fontWeight: FontWeight.w600, fontSize: 13),
              ),
              const SizedBox(height: 8),
              OutlinedButton.icon(
                onPressed: _pick,
                icon: Icon(_doc == null ? Icons.upload_file_rounded : Icons.check_circle_rounded, color: BC.teal),
                label: Text(_doc?.name ?? 'Choose a photo or PDF', overflow: TextOverflow.ellipsis),
              ),
              const SizedBox(height: 6),
              const Text(
                'Government ID or proof of residence in Gusa · PDF, JPG or PNG up to 4 MB',
                style: TextStyle(color: BC.muted, fontSize: 12),
              ),
              const SizedBox(height: 14),
              CheckboxListTile(
                key: const Key('consent'),
                value: _consent,
                onChanged: (v) => setState(() => _consent = v ?? false),
                contentPadding: EdgeInsets.zero,
                controlAffinity: ListTileControlAffinity.leading,
                title: const Text(
                  'I confirm the information is true and agree to the privacy policy.',
                  style: TextStyle(fontSize: 13.5, color: BC.ink2),
                ),
              ),
              const SizedBox(height: 8),
              FilledButton(
                onPressed: _busy ? null : _submit,
                child: Text(_busy ? 'Submitting…' : 'Submit registration'),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _field(
    TextEditingController c,
    String label,
    String hint, {
    TextInputType? type,
    bool obscure = false,
    required String key,
  }) => Padding(
    padding: const EdgeInsets.only(bottom: 16),
    child: TextField(
      key: Key(key),
      controller: c,
      keyboardType: type,
      obscureText: obscure,
      decoration: InputDecoration(labelText: '$label *', hintText: hint),
    ),
  );
}

class _Section extends StatelessWidget {
  const _Section(this.number, this.title, this.subtitle);
  final String number;
  final String title;
  final String subtitle;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 18),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Container(
          width: 32,
          height: 32,
          alignment: Alignment.center,
          decoration: BoxDecoration(color: BC.mint, borderRadius: BorderRadius.circular(9)),
          child: Text(
            number,
            style: const TextStyle(color: BC.teal, fontWeight: FontWeight.w800, fontSize: 12),
          ),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title, style: Theme.of(context).textTheme.titleMedium),
              Text(subtitle, style: const TextStyle(color: BC.muted, fontSize: 12.5)),
            ],
          ),
        ),
      ],
    ),
  );
}

class RegisteredScreen extends StatelessWidget {
  const RegisteredScreen({super.key, required this.accountId});
  final String accountId;
  @override
  Widget build(BuildContext context) => Scaffold(
    body: SafeArea(
      child: Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(22),
          child: Panel(
            padding: const EdgeInsets.all(26),
            children: [
              const Center(child: IconTile(Icons.check_rounded, size: 56)),
              const SizedBox(height: 18),
              const Center(child: Eyebrow('Application received')),
              Text(
                'Your account is pending verification',
                textAlign: TextAlign.center,
                style: Theme.of(context).textTheme.titleLarge,
              ),
              const SizedBox(height: 10),
              const Text(
                'The barangay will review your information and document. You can sign in now and will get a notification when your account is verified.',
                textAlign: TextAlign.center,
                style: TextStyle(color: BC.muted, height: 1.5),
              ),
              const SizedBox(height: 18),
              Container(
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(color: BC.soft, borderRadius: BorderRadius.circular(12)),
                child: Column(
                  children: [
                    const Text('Your account ID', style: TextStyle(color: BC.muted, fontSize: 12)),
                    const SizedBox(height: 4),
                    SelectableText(
                      accountId,
                      style: const TextStyle(fontFamily: BC.heading, fontWeight: FontWeight.w800, fontSize: 20),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 18),
              FilledButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Go to sign in')),
            ],
          ),
        ),
      ),
    ),
  );
}
