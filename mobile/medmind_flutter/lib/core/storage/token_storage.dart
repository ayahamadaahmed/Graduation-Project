import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../session/session_kind.dart';

/// Secure storage for the one active session: tokens, which kind of session
/// it is, the staff organisation code and the staff profile the backend
/// returned at sign-in.
class TokenStorage {
  TokenStorage([FlutterSecureStorage? storage])
      : _s = storage ?? const FlutterSecureStorage();

  final FlutterSecureStorage _s;
  static const _kAccess = 'access_token';
  static const _kRefresh = 'refresh_token';
  static const _kKind = 'session_kind';
  static const _kTenant = 'tenant_code';
  static const _kStaff = 'staff_profile';

  String? _accessCache;
  SessionKind? _kindCache;
  Map<String, dynamic>? _staffCache;

  Future<String?> get accessToken async =>
      _accessCache ??= await _s.read(key: _kAccess);

  Future<String?> get refreshToken => _s.read(key: _kRefresh);

  /// Defaults to patient when nothing is stored, so an existing patient
  /// install keeps working after the update.
  Future<SessionKind> get kind async {
    final cached = _kindCache;
    if (cached != null) return cached;
    final raw = await _s.read(key: _kKind);
    return _kindCache = raw == SessionKind.staff.name
        ? SessionKind.staff
        : SessionKind.patient;
  }

  Future<String?> get tenantId => _s.read(key: _kTenant);

  Future<Map<String, dynamic>?> get staffProfile async {
    final cached = _staffCache;
    if (cached != null) return cached;
    final raw = await _s.read(key: _kStaff);
    if (raw == null || raw.isEmpty) return null;
    try {
      return _staffCache = Map<String, dynamic>.from(jsonDecode(raw) as Map);
    } catch (_) {
      return null;
    }
  }

  Future<bool> hasSession(SessionKind k) async =>
      (await kind) == k && (await refreshToken) != null;

  /// Rotates the tokens of the active session without touching its kind.
  Future<void> save({required String access, String? refresh}) async {
    _accessCache = access;
    await _s.write(key: _kAccess, value: access);
    if (refresh != null) await _s.write(key: _kRefresh, value: refresh);
  }

  Future<void> saveSession({
    required SessionKind kind,
    required String access,
    String? refresh,
    String? tenantId,
    Map<String, dynamic>? staff,
  }) async {
    _kindCache = kind;
    _staffCache = staff;
    await _s.write(key: _kKind, value: kind.name);
    await save(access: access, refresh: refresh);
    if (tenantId != null) await _s.write(key: _kTenant, value: tenantId);
    if (staff != null) {
      await _s.write(key: _kStaff, value: jsonEncode(staff));
    } else if (kind == SessionKind.patient) {
      await _s.delete(key: _kStaff);
      await _s.delete(key: _kTenant);
    }
  }

  Future<void> clear() async {
    _accessCache = null;
    _kindCache = null;
    _staffCache = null;
    await _s.delete(key: _kAccess);
    await _s.delete(key: _kRefresh);
    await _s.delete(key: _kKind);
    await _s.delete(key: _kTenant);
    await _s.delete(key: _kStaff);
  }
}
