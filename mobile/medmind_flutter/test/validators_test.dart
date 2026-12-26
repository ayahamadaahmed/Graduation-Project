import 'package:flutter_test/flutter_test.dart';
import 'package:medmind_flutter/features/auth/UI/widgets/validators.dart';

void main() {
  test('national id needs 14 digits (Arabic digits accepted)', () {
    expect(Validators.nationalId('30001010101010'), isNull);
    expect(Validators.nationalId('٣٠٠٠١٠١٠١٠١٠١٠'), isNull);
    expect(Validators.nationalId('123'), 'err.nid');
  });
  test('password min 10', () {
    expect(Validators.newPassword('short'), 'err.pw.short');
    expect(Validators.newPassword('longenough1'), isNull);
  });
  test('code 6 digits', () {
    expect(Validators.code('123456'), isNull);
    expect(Validators.code('12345'), 'err.code');
  });
}
