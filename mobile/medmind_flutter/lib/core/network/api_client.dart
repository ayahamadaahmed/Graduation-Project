import 'dart:async';

import 'package:dio/dio.dart';

import '../config/app_config.dart';
import '../session/session_kind.dart';
import '../storage/token_storage.dart';

/// Dio wrapper: base URL from [AppConfig], Bearer token, the organisation
/// header for staff routes, and one automatic token refresh on 401 using the
/// refresh route of the active session kind.
class ApiClient {
  ApiClient({required TokenStorage tokens, Dio? dio})
      : _tokens = tokens,
        dio = dio ?? Dio() {
    this.dio.options = BaseOptions(
      baseUrl: AppConfig.baseUrl,
      connectTimeout: AppConfig.connectTimeout,
      receiveTimeout: AppConfig.receiveTimeout,
      headers: {'Accept': 'application/json'},
    );
    this.dio.interceptors.add(
          InterceptorsWrapper(
            onRequest: _onRequest,
            onError: _onError,
          ),
        );
  }

  final Dio dio;
  final TokenStorage _tokens;

  /// Emits the session kind that just ended, so each auth bloc can ignore
  /// the other side's expiry.
  final StreamController<SessionKind> _sessionExpired =
      StreamController<SessionKind>.broadcast();
  Stream<SessionKind> get onSessionExpired => _sessionExpired.stream;

  Future<void>? _refreshing;

  /// Routes that must not carry a bearer token.
  static const _noAuthPaths = [
    '/api/v1/patient-auth/login',
    '/api/v1/patient-auth/register',
    '/api/v1/patient-auth/verify',
    '/api/v1/patient-auth/refresh',
    '/api/v1/patient-auth/password-reset',
    '/api/v1/auth/login',
    '/api/v1/auth/mfa/verify',
    '/api/v1/auth/refresh',
    '/api/v1/invitations/accept',
  ];

  bool _isNoAuth(String path) => _noAuthPaths.any(path.startsWith);

  Future<void> _onRequest(
      RequestOptions o, RequestInterceptorHandler h) async {
    if (!_isNoAuth(o.path)) {
      final t = await _tokens.accessToken;
      if (t != null) o.headers['Authorization'] = 'Bearer $t';
    }
    // Staff routes need X-Tenant-ID. The code is typed at sign-in and stored
    // with the session; patient routes never send it.
    if (!o.headers.containsKey('X-Tenant-ID')) {
      final kind = await _tokens.kind;
      final stored = await _tokens.tenantId;
      final value = (stored != null && stored.isNotEmpty)
          ? stored
          : AppConfig.tenantKey;
      final needed = kind == SessionKind.staff || o.extra['tenant'] == true;
      if (needed && value.isNotEmpty) o.headers['X-Tenant-ID'] = value;
    }
    h.next(o);
  }

  Future<void> _onError(DioException e, ErrorInterceptorHandler h) async {
    final req = e.requestOptions;
    final is401 = e.response?.statusCode == 401;
    if (!is401 || _isNoAuth(req.path) || req.extra['retried'] == true) {
      return h.next(e);
    }
    final kind = await _tokens.kind;
    try {
      _refreshing ??= _refresh(kind).whenComplete(() => _refreshing = null);
      await _refreshing;
      req.extra['retried'] = true;
      final t = await _tokens.accessToken;
      req.headers['Authorization'] = 'Bearer $t';
      final res = await dio.fetch(req);
      h.resolve(res);
    } catch (_) {
      await _tokens.clear();
      if (!_sessionExpired.isClosed) _sessionExpired.add(kind);
      h.next(e);
    }
  }

  Future<void> _refresh(SessionKind kind) async {
    final refresh = await _tokens.refreshToken;
    if (refresh == null) throw StateError('no refresh token');
    final path = kind == SessionKind.staff
        ? AppConfig.staffRefreshPath
        : AppConfig.patientRefreshPath;
    // Separate Dio so this call skips our interceptors.
    final plain = Dio(BaseOptions(
      baseUrl: AppConfig.baseUrl,
      connectTimeout: AppConfig.connectTimeout,
      receiveTimeout: AppConfig.receiveTimeout,
    ));
    final headers = <String, dynamic>{};
    if (kind == SessionKind.staff) {
      final tenant = await _tokens.tenantId;
      if (tenant != null && tenant.isNotEmpty) headers['X-Tenant-ID'] = tenant;
    }
    final res = await plain.post(
      path,
      data: {'refresh_token': refresh},
      options: Options(headers: headers),
    );
    final m = res.data as Map<String, dynamic>;
    // Both sides rotate refresh tokens: always store the new one.
    await _tokens.save(
      access: m['access_token'] as String,
      refresh: (m['refresh_token'] as String?) ?? refresh,
    );
  }

  Future<void> dispose() => _sessionExpired.close();
}
