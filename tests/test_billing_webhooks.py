"""Unit tests for Razorpay HMAC verification, webhook signature checks & plan definitions."""
import hashlib
import hmac

from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from apps.billing.enforcement import check_plan_quota, has_plan_feature
from apps.billing.razorpay_service import (
    verify_payment_signature,
    verify_webhook_signature,
)
from apps.billing.seed import DEFAULT_PLANS


class BillingSecurityUnitTests(SimpleTestCase):
    def test_payment_signature_hmac_verification(self):
        secret = "test_rzp_secret"
        order_id = "order_ABC123"
        payment_id = "pay_XYZ789"
        valid_sig = hmac.new(
            secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256
        ).hexdigest()

        self.assertTrue(
            verify_payment_signature(
                order_id=order_id, payment_id=payment_id, signature=valid_sig, secret=secret
            )
        )
        self.assertFalse(
            verify_payment_signature(
                order_id=order_id, payment_id=payment_id, signature="bad_sig", secret=secret
            )
        )

    def test_webhook_signature_hmac_verification(self):
        secret = "wh_secret_123"
        raw_body = b'{"event":"payment.captured","id":"evt_001"}'
        valid_sig = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()

        self.assertTrue(
            verify_webhook_signature(
                raw_body=raw_body, signature=valid_sig, webhook_secret=secret
            )
        )
        self.assertFalse(
            verify_webhook_signature(
                raw_body=b'{"event":"tampered"}', signature=valid_sig, webhook_secret=secret
            )
        )

    def test_default_plans_cover_starter_business_enterprise(self):
        codes = [p["code"] for p in DEFAULT_PLANS]
        self.assertEqual(codes, ["starter", "business", "enterprise"])
        by_code = {p["code"]: p for p in DEFAULT_PLANS}
        self.assertFalse(by_code["starter"]["has_manufacturing"])
        self.assertTrue(by_code["business"]["has_manufacturing"])
        self.assertEqual(by_code["enterprise"]["max_warehouses"], 0)  # Unlimited

    @patch("apps.billing.enforcement.get_company_subscription")
    def test_plan_quota_and_feature_enforcement(self, mock_get_sub):
        starter_plan = MagicMock(max_employees=5, max_warehouses=1, has_manufacturing=False, has_reports=True)
        sub = MagicMock(is_valid_access=True, plan=starter_plan)
        mock_get_sub.return_value = sub

        self.assertEqual(check_plan_quota(object(), "max_employees", 4), (True, 5))
        self.assertEqual(check_plan_quota(object(), "max_employees", 5), (False, 5))
        self.assertFalse(has_plan_feature(object(), "has_manufacturing"))
        self.assertTrue(has_plan_feature(object(), "has_reports"))

        # Expired subscription blocks access
        sub.is_valid_access = False
        self.assertEqual(check_plan_quota(object(), "max_employees", 0), (False, 0))
        self.assertFalse(has_plan_feature(object(), "has_reports"))
