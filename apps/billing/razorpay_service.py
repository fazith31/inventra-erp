"""Razorpay order creation, HMAC signature verification & idempotent webhook processing.

Supports safe development mode when RAZORPAY_KEY_ID/SECRET are empty so workflows
can be tested locally without real payment credentials.
"""
import hashlib
import hmac
import json
import secrets
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.platform.models import PlatformAuditLog

from .models import PaymentRecord, Subscription, SubscriptionPlan, WebhookEvent


class BillingError(Exception):
    pass


def is_razorpay_live_configured() -> bool:
    return bool(
        getattr(settings, "RAZORPAY_KEY_ID", "")
        and getattr(settings, "RAZORPAY_KEY_SECRET", "")
    )


def verify_payment_signature(
    *, order_id: str, payment_id: str, signature: str, secret: str | None = None
) -> bool:
    """Verify Razorpay checkout signature using constant-time HMAC-SHA256."""
    secret_key = secret if secret is not None else getattr(settings, "RAZORPAY_KEY_SECRET", "")
    if not secret_key:
        if settings.DEBUG:
            secret_key = "dev_razorpay_secret"
        else:
            return False
    payload = f"{order_id}|{payment_id}".encode("utf-8")
    expected = hmac.new(secret_key.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")


def verify_webhook_signature(
    *, raw_body: bytes, signature: str, webhook_secret: str | None = None
) -> bool:
    """Verify X-Razorpay-Signature against raw request body using HMAC-SHA256."""
    secret_key = (
        webhook_secret
        if webhook_secret is not None
        else getattr(settings, "RAZORPAY_WEBHOOK_SECRET", "")
    )
    if not secret_key:
        return False
    expected = hmac.new(secret_key.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")


def create_checkout_order(
    *, company, plan: SubscriptionPlan, billing_cycle: str
) -> PaymentRecord:
    if billing_cycle not in (Subscription.Cycle.MONTHLY, Subscription.Cycle.ANNUAL):
        raise BillingError("Billing cycle must be 'monthly' or 'annual'.")

    amount = (
        plan.annual_price
        if billing_cycle == Subscription.Cycle.ANNUAL
        else plan.monthly_price
    )
    amount_paise = int((amount * Decimal("100")).to_integral_value())

    sub = Subscription.objects.using("default").filter(company=company).first()
    dev_mode = not is_razorpay_live_configured()

    if dev_mode:
        if not settings.DEBUG:
            raise BillingError("Razorpay credentials are not configured in production.")
        order_id = f"order_dev_{secrets.token_hex(8)}"
    else:
        import razorpay

        client = razorpay.Client(
            auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)
        )
        rzp_order = client.order.create(
            {
                "amount": amount_paise,
                "currency": plan.currency,
                "receipt": f"{company.tenant_code}-{plan.code}"[:40],
                "notes": {"company_id": str(company.id), "plan_code": plan.code},
            }
        )
        order_id = rzp_order["id"]

    return PaymentRecord.objects.using("default").create(
        company=company,
        subscription=sub,
        plan=plan,
        billing_cycle=billing_cycle,
        amount=amount,
        currency=plan.currency,
        status=PaymentRecord.Status.CREATED,
        razorpay_order_id=order_id,
        dev_mode=dev_mode,
        description=f"{plan.name} ({billing_cycle}) subscription",
    )


def _activate_subscription_for_payment(payment: PaymentRecord) -> Subscription:
    now = timezone.now()
    days = 365 if payment.billing_cycle == Subscription.Cycle.ANNUAL else 30
    period_end = now + timedelta(days=days)

    sub, _ = Subscription.objects.using("default").update_or_create(
        company=payment.company,
        defaults={
            "plan": payment.plan,
            "billing_cycle": payment.billing_cycle,
            "status": Subscription.Status.ACTIVE,
            "current_period_start": now,
            "current_period_end": period_end,
            "cancelled_at": None,
            "auto_renew": True,
        },
    )
    payment.subscription = sub
    payment.save(using="default", update_fields=["subscription"])
    return sub


def confirm_checkout_payment(
    *, company, order_id: str, payment_id: str, signature: str, actor_user=None
) -> tuple[PaymentRecord, Subscription]:
    with transaction.atomic(using="default"):
        payment = (
            PaymentRecord.objects.using("default")
            .select_for_update()
            .select_related("plan", "company")
            .filter(company=company, razorpay_order_id=order_id)
            .first()
        )
        if payment is None:
            raise BillingError("Payment order not found for this company.")

        if payment.status == PaymentRecord.Status.CAPTURED:
            return payment, payment.subscription

        if not verify_payment_signature(
            order_id=order_id, payment_id=payment_id, signature=signature
        ):
            payment.status = PaymentRecord.Status.FAILED
            payment.failure_reason = "Invalid payment signature"
            payment.save(using="default", update_fields=["status", "failure_reason"])
            raise BillingError("Payment signature verification failed.")

        payment.razorpay_payment_id = payment_id
        payment.razorpay_signature_verified = True
        payment.status = PaymentRecord.Status.CAPTURED
        payment.paid_at = timezone.now()
        payment.save(
            using="default",
            update_fields=[
                "razorpay_payment_id",
                "razorpay_signature_verified",
                "status",
                "paid_at",
            ],
        )
        sub = _activate_subscription_for_payment(payment)

        PlatformAuditLog.objects.using("default").create(
            actor=actor_user,
            company_id=company.id,
            action="billing.payment_captured",
            target_type="Subscription",
            target_id=str(sub.id),
            metadata={"plan": payment.plan.code, "cycle": payment.billing_cycle, "amount": str(payment.amount)},
        )
        return payment, sub


def process_razorpay_webhook(
    *, raw_body: bytes, signature: str, event_id: str, webhook_secret: str | None = None
) -> dict:
    """Strictly idempotent webhook processor verifying HMAC-SHA256 before mutating state."""
    if not verify_webhook_signature(
        raw_body=raw_body, signature=signature, webhook_secret=webhook_secret
    ):
        return {"ok": False, "status": "invalid_signature", "http_status": 400}

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {"ok": False, "status": "invalid_json", "http_status": 400}

    event_type = payload.get("event", "unknown")
    resolved_event_id = event_id or payload.get("id") or hashlib.sha256(raw_body).hexdigest()

    # Enforce idempotency via unique `event_id`
    try:
        with transaction.atomic(using="default"):
            event = WebhookEvent.objects.using("default").create(
                provider="razorpay",
                event_id=resolved_event_id,
                event_type=event_type,
                payload=payload,
                signature_valid=True,
                processed=False,
            )
    except IntegrityError:
        return {"ok": True, "status": "duplicate_ignored", "event_id": resolved_event_id, "http_status": 200}

    try:
        entity = (
            payload.get("payload", {})
            .get("payment", {})
            .get("entity", {})
        )
        order_id = entity.get("order_id", "")
        payment_id = entity.get("id", "")

        with transaction.atomic(using="default"):
            if event_type in ("payment.captured", "order.paid") and order_id:
                payment = (
                    PaymentRecord.objects.using("default")
                    .select_for_update()
                    .filter(razorpay_order_id=order_id)
                    .first()
                )
                if payment and payment.status != PaymentRecord.Status.CAPTURED:
                    payment.razorpay_payment_id = payment_id or payment.razorpay_payment_id
                    payment.razorpay_signature_verified = True
                    payment.status = PaymentRecord.Status.CAPTURED
                    payment.paid_at = timezone.now()
                    payment.save(using="default")
                    _activate_subscription_for_payment(payment)
            elif event_type == "payment.failed" and order_id:
                payment = (
                    PaymentRecord.objects.using("default")
                    .select_for_update()
                    .filter(razorpay_order_id=order_id)
                    .first()
                )
                if payment and payment.status != PaymentRecord.Status.CAPTURED:
                    payment.status = PaymentRecord.Status.FAILED
                    payment.failure_reason = entity.get("error_description", "Payment failed")
                    payment.save(using="default", update_fields=["status", "failure_reason"])
                    if payment.subscription:
                        payment.subscription.status = Subscription.Status.PAST_DUE
                        payment.subscription.save(using="default", update_fields=["status", "updated_at"])

            event.processed = True
            event.processed_at = timezone.now()
            event.save(using="default", update_fields=["processed", "processed_at"])

        return {"ok": True, "status": "processed", "event_id": resolved_event_id, "http_status": 200}
    except Exception as exc:
        event.processing_error = f"{type(exc).__name__}: {str(exc)[:250]}"
        event.save(using="default", update_fields=["processing_error"])
        return {"ok": False, "status": "processing_error", "http_status": 500}
