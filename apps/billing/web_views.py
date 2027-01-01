"""Session-authenticated web UI views for Billing, Notifications & Support Tickets."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.notifications.models import Notification
from apps.platform.models import PlatformAnnouncement, SupportTicket

from .models import PaymentRecord, Subscription, SubscriptionPlan
from .razorpay_service import BillingError, create_checkout_order


@login_required
def billing_page_view(request):
    company = getattr(request, "tenant_company", None)
    if company is None:
        return redirect("login")

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "start_checkout":
            plan = get_object_or_404(SubscriptionPlan, code=request.POST.get("plan_code"), is_active=True)
            cycle = request.POST.get("billing_cycle", "monthly")
            try:
                order = create_checkout_order(company=company, plan=plan, billing_cycle=cycle)
                messages.success(
                    request,
                    f"Order {order.razorpay_order_id} created ({order.currency} {order.amount})"
                    + (" [DEV MODE]" if order.dev_mode else "")
                    + ". Complete payment verification via Razorpay checkout / webhook.",
                )
            except BillingError as exc:
                messages.error(request, str(exc))
        elif action == "cancel":
            sub = Subscription.objects.using("default").filter(company=company).first()
            if sub:
                sub.status = Subscription.Status.CANCELLED
                sub.auto_renew = False
                sub.cancelled_at = timezone.now()
                sub.save(using="default")
                messages.info(request, "Subscription marked as cancelled.")
        elif action == "submit_ticket":
            SupportTicket.objects.using("default").create(
                company=company,
                submitted_by=request.user,
                subject=(request.POST.get("subject") or "").strip(),
                description=(request.POST.get("description") or "").strip(),
                priority=request.POST.get("priority") or "normal",
            )
            messages.success(request, "Support ticket submitted.")
        return redirect("billing-page")

    sub = Subscription.objects.using("default").select_related("plan").filter(company=company).first()
    plans = SubscriptionPlan.objects.using("default").filter(is_active=True)
    payments = PaymentRecord.objects.using("default").select_related("plan").filter(company=company)[:20]
    tickets = SupportTicket.objects.using("default").filter(company=company)[:10]

    return render(
        request,
        "erp/billing.html",
        {
            "active_nav": "billing",
            "subscription": sub,
            "plans": plans,
            "payments": payments,
            "tickets": tickets,
        },
    )


@login_required
def notifications_page_view(request):
    company = getattr(request, "tenant_company", None)
    if company is None:
        return redirect("login")

    if request.method == "POST":
        nid = request.POST.get("notification_id")
        if nid:
            Notification.objects.filter(
                Q(id=nid) & (Q(recipient_user_id__isnull=True) | Q(recipient_user_id=request.user.id))
            ).update(is_read=True, read_at=timezone.now())
        elif request.POST.get("action") == "mark_all":
            Notification.objects.filter(
                Q(recipient_user_id__isnull=True) | Q(recipient_user_id=request.user.id),
                is_read=False,
            ).update(is_read=True, read_at=timezone.now())
        return redirect("notifications-page")

    notifs = Notification.objects.filter(
        Q(recipient_user_id__isnull=True) | Q(recipient_user_id=request.user.id)
    )[:100]
    announcements = PlatformAnnouncement.objects.using("default").filter(is_active=True)[:5]

    return render(
        request,
        "erp/notifications.html",
        {
            "active_nav": "notifications",
            "notifications": notifs,
            "announcements": announcements,
        },
    )
