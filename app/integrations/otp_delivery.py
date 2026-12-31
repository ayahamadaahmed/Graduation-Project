"""Delivery of one-time codes. The service only knows this small interface, so the real WhatsApp/SMS sender can be plugged in later
(needs a secure provider and previously verified patient contact details, and your approval). Nothing here logs a code through the
logging system, and nothing here prints a phone number, a national ID or a patient name."""
import sys
from datetime import datetime, timezone
from typing import Protocol


class OtpDeliveryError(RuntimeError):
    """The code could not be handed to the delivery channel."""


class OtpSender(Protocol):
    def send(self, *, destination: str, code: str, language: str, channel: str, reference: str) -> None: ...


class DisabledOtpSender:
    """Secure default: no real channel is configured, so nothing is sent."""

    def send(self, *, destination: str, code: str, language: str, channel: str, reference: str) -> None:
        raise OtpDeliveryError("No OTP delivery channel is configured.")


class TestOutboxSender:
    """Keeps codes in memory so automated tests can read them. Refused outside APP_ENV=test (start-up check and build_sender)."""

    __test__ = False  # not a pytest class

    outbox: list[dict] = []

    def send(self, *, destination: str, code: str, language: str, channel: str, reference: str) -> None:
        type(self).outbox.append(
            {"destination": destination, "code": code, "language": language, "channel": channel, "reference": reference}
        )

    @classmethod
    def clear(cls) -> None:
        cls.outbox.clear()

    @classmethod
    def last_code_for(cls, destination: str) -> str | None:
        for item in reversed(cls.outbox):
            if item["destination"] == destination:
                return item["code"]
        return None


class ConsoleOtpSender:
    """TEST ENVIRONMENT ONLY (APP_ENV=test): prints the code in the server window, the way a message would appear on the patient's
    phone during a demonstration. It prints the code, the challenge reference, the channel and the time. It never prints the
    destination phone, the national ID or the name, and it writes to the console only (not to the logging system, so the code can
    never reach a log file or a log collector)."""

    def __init__(self, stream=None) -> None:
        self._stream = stream

    def send(self, *, destination: str, code: str, language: str, channel: str, reference: str) -> None:
        stream = self._stream or sys.stderr
        stamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
        print(
            f"[TEST-ONLY OTP {stamp}Z] challenge={reference} channel={channel} code={code}  (test console only: nothing was sent by {channel})",
            file=stream,
            flush=True,
        )


def build_sender(settings) -> OtpSender:
    mode = settings.patient_otp_delivery
    if mode in ("test_outbox", "console"):
        if settings.app_env.lower() != "test":
            raise OtpDeliveryError(f"PATIENT_OTP_DELIVERY={mode} is allowed only when APP_ENV=test.")
        return TestOutboxSender() if mode == "test_outbox" else ConsoleOtpSender()
    return DisabledOtpSender()