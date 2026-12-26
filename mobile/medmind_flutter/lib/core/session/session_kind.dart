/// Which kind of session the app currently holds. One at a time: the
/// patient app and the professional (staff) app share the same build but
/// never share a session.
enum SessionKind { patient, staff }

/// Roles the backend can put in a staff membership (see InvitationCreate).
class StaffRole {
  StaffRole._();

  static const providerAdmin = 'provider_admin';
  static const doctor = 'doctor';
  static const receptionist = 'receptionist';
  static const labStaff = 'lab_staff';

  /// Which staff portal a role opens. The provider admin keeps the web
  /// console: there is no admin portal in the app.
  static const doctorApp = 'doctor';
  static const receptionApp = 'reception';
  static const labApp = 'lab';

  /// The professional app carries the doctor, the front desk and the
  /// laboratory. Any other staff role lands on the access-denied screen
  /// (ST-08).
  static bool canUseStaffApp(String? role) =>
      portalFor(role) != null;

  static String? portalFor(String? role) {
    switch (role) {
      case doctor:
        return doctorApp;
      case receptionist:
        return receptionApp;
      case labStaff:
        return labApp;
      default:
        return null;
    }
  }

  static String label(String? role, bool ar) {
    switch (role) {
      case doctor:
        return ar ? 'طبيب' : 'Doctor';
      case providerAdmin:
        return ar ? 'مسؤول مقدم خدمة' : 'Provider admin';
      case receptionist:
        return ar ? 'موظف استقبال' : 'Receptionist';
      case labStaff:
        return ar ? 'موظف معمل' : 'Lab staff';
      default:
        return role ?? (ar ? 'غير معروف' : 'Unknown');
    }
  }
}
