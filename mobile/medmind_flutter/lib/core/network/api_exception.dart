import 'package:dio/dio.dart';

/// Error from the backend, reduced to what the UI needs.
/// Backend shapes (see integration notes):
///  - 422: {"code":"VALIDATION_ERROR","message":..,"fields":[{field,code,message}]}
///  - other 4xx: {"detail":{"code":"...","message":"..."}}
///  - 500: {"code":"INTERNAL_ERROR","message":..}
class ApiException implements Exception {
  ApiException({
    required this.code,
    required this.message,
    this.statusCode,
    this.fields = const {},
    this.requestId,
    this.details = const {},
  });

  /// Stable value to branch on (e.g. CONTACT_NOT_VERIFIED), or a local
  /// code: NETWORK, TIMEOUT, UNKNOWN.
  final String code;
  final String message;
  final int? statusCode;

  /// field name (without "body.") -> message, for 422 responses.
  final Map<String, String> fields;

  /// X-Request-ID response header (shown on the server-error screen).
  final String? requestId;

  /// Raw detail map (e.g. retry hints) when the server sends one.
  final Map<String, dynamic> details;

  bool get isServerError => (statusCode ?? 0) >= 500;
  bool get isNetwork => code == 'NETWORK' || code == 'TIMEOUT';

  static ApiException from(Object error) {
    if (error is ApiException) return error;
    if (error is DioException) {
      final res = error.response;
      if (res == null) {
        final timeout = error.type == DioExceptionType.connectionTimeout ||
            error.type == DioExceptionType.receiveTimeout ||
            error.type == DioExceptionType.sendTimeout;
        return ApiException(
          code: timeout ? 'TIMEOUT' : 'NETWORK',
          message: timeout ? 'Request timed out' : 'Cannot reach the server',
        );
      }
      final data = res.data;
      var code = 'UNKNOWN';
      var message = 'Unexpected error';
      final fields = <String, String>{};
      var details = <String, dynamic>{};
      if (data is Map) {
        final detail = data['detail'];
        if (detail is Map) {
          details = Map<String, dynamic>.from(detail);
          code = (detail['code'] ?? code).toString();
          message = (detail['message'] ?? message).toString();
        } else {
          code = (data['code'] ?? code).toString();
          message = (data['message'] ?? message).toString();
        }
        final f = data['fields'];
        if (f is List) {
          for (final item in f) {
            if (item is Map && item['field'] != null) {
              final name = item['field'].toString().replaceFirst('body.', '');
              fields[name] = (item['message'] ?? '').toString();
            }
          }
        }
      }
      return ApiException(
        code: code,
        message: message,
        statusCode: res.statusCode,
        fields: fields,
        requestId: res.headers.value('x-request-id'),
        details: details,
      );
    }
    return ApiException(code: 'UNKNOWN', message: error.toString());
  }

  @override
  String toString() => 'ApiException($statusCode $code: $message)';
}
