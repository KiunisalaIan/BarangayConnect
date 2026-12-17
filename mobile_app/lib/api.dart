import 'dart:convert';
import 'dart:typed_data';

import 'package:http/http.dart' as http;
import 'package:http_parser/http_parser.dart';

import 'config.dart';

class ApiException implements Exception {
  ApiException(this.message, {this.status = 0, this.errors = const []});
  final String message;
  final int status;
  final List<String> errors;
  bool get signedOut => status == 401;
  @override
  String toString() => message;
}

/// A file picked on the phone, ready to upload.
class Upload {
  Upload(this.field, this.name, this.bytes);
  final String field;
  final String name;
  final Uint8List bytes;

  MediaType get mediaType {
    final ext = name.split('.').last.toLowerCase();
    return switch (ext) {
      'pdf' => MediaType('application', 'pdf'),
      'png' => MediaType('image', 'png'),
      _ => MediaType('image', 'jpeg'),
    };
  }
}

/// Talks to /api/v1 on the BarangayConnect server (bcapp/views/api.py).
class Api {
  Api({String? base, http.Client? client})
    : base = (base ?? apiBase).replaceAll(RegExp(r'/+$'), ''),
      _client = client ?? http.Client();

  final String base;
  final http.Client _client;
  String? token;

  Uri _uri(String path, [Map<String, String>? query]) => Uri.parse('$base/api/v1$path').replace(queryParameters: query);

  Map<String, String> get _headers => {
    'Accept': 'application/json',
    if (token != null) 'Authorization': 'Bearer $token',
  };

  Future<Map<String, dynamic>> _send(Future<http.Response> Function() call) async {
    http.Response resp;
    try {
      resp = await call().timeout(const Duration(seconds: 30));
    } catch (_) {
      throw ApiException('Can\'t reach BarangayConnect. Check your internet connection and try again.');
    }
    Map<String, dynamic> body = {};
    try {
      final decoded = jsonDecode(utf8.decode(resp.bodyBytes));
      if (decoded is Map<String, dynamic>) body = decoded;
    } catch (_) {}
    if (resp.statusCode >= 400) {
      throw ApiException(
        (body['error'] as String?) ?? 'Something went wrong (error ${resp.statusCode}). Please try again.',
        status: resp.statusCode,
        errors: ((body['errors'] as List?) ?? const []).cast<String>(),
      );
    }
    return body;
  }

  Future<Map<String, dynamic>> get(String path, [Map<String, String>? query]) =>
      _send(() => _client.get(_uri(path, query), headers: _headers));

  Future<Map<String, dynamic>> post(String path, [Map<String, dynamic>? json]) => _send(
    () => _client.post(
      _uri(path),
      headers: {..._headers, 'Content-Type': 'application/json'},
      body: jsonEncode(json ?? {}),
    ),
  );

  Future<Map<String, dynamic>> put(String path, Map<String, dynamic> json) => _send(
    () => _client.put(_uri(path), headers: {..._headers, 'Content-Type': 'application/json'}, body: jsonEncode(json)),
  );

  Future<Map<String, dynamic>> delete(String path, Map<String, dynamic> json) => _send(
    () =>
        _client.delete(_uri(path), headers: {..._headers, 'Content-Type': 'application/json'}, body: jsonEncode(json)),
  );

  Future<Map<String, dynamic>> multipart(String path, Map<String, String> fields, List<Upload> files) =>
      _send(() async {
        final req = http.MultipartRequest('POST', _uri(path))
          ..headers.addAll(_headers)
          ..fields.addAll(fields);
        for (final f in files) {
          req.files.add(http.MultipartFile.fromBytes(f.field, f.bytes, filename: f.name, contentType: f.mediaType));
        }
        return http.Response.fromStream(await _client.send(req));
      });

  // ------------------------------------------------------------------ endpoints

  Future<Map<String, dynamic>> meta() => get('/meta');
  Future<Map<String, dynamic>> login(String account, String password, String device) =>
      post('/auth/login', {'account': account, 'password': password, 'device': device});
  Future<Map<String, dynamic>> register(Map<String, String> fields, Upload document) =>
      multipart('/auth/register', fields, [document]);
  Future<void> logout({String? pushToken}) => post('/auth/logout', {'push_token': ?pushToken});
  Future<Map<String, dynamic>> me() => get('/me');
  Future<Map<String, dynamic>> dashboard() => get('/dashboard');
  Future<Map<String, dynamic>> requests() => get('/requests');
  Future<Map<String, dynamic>> request(String ref) => get('/requests/$ref');
  Future<Map<String, dynamic>> fileRequest(Map<String, String> fields, List<Upload> files) =>
      multipart('/requests', fields, files);
  Future<Map<String, dynamic>> acknowledge(String ref) => post('/requests/$ref/acknowledge');
  Future<Map<String, dynamic>> cancel(String ref, String reason) => post('/requests/$ref/cancel', {'reason': reason});
  Future<Map<String, dynamic>> drives() => get('/drives');
  Future<Map<String, dynamic>> notifications({bool unreadOnly = false}) =>
      get('/notifications', unreadOnly ? {'unread': '1'} : null);
  Future<Map<String, dynamic>> markRead(int id) => post('/notifications/$id/read');
  Future<Map<String, dynamic>> markAllRead() => post('/notifications/read-all');
  Future<Map<String, dynamic>> settings() => get('/settings/notifications');
  Future<Map<String, dynamic>> saveSettings(Map<String, dynamic> s) => put('/settings/notifications', s);
  Future<void> registerDevice(String token, String platform, String device) =>
      post('/devices', {'token': token, 'platform': platform, 'device': device});
  Future<void> removeDevice(String token) => delete('/devices', {'token': token});
  Future<Map<String, dynamic>> testPush() => post('/devices/test');
}
