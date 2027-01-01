"""Idempotent management command populating a rich Demo Company & Super Admin for walkthroughs.

Usage:
    python manage.py seed_demo

Creates:
- Demo Super Admin: admin@inventorypro.local / AdminDemo@2027!
- Demo Company: Demo Industrial Supplies Pvt Ltd (own isolated MySQL database)
- Demo Owner + 6 role-based employees (all using password: DemoPass@2027!)
- Active Business subscription + payment record (so /billing/ & /platform/ MRR work)
- 2 warehouses, 5 categories, 15 products (incl. low-stock & out-of-stock examples)
- Opening stock, 1 received transfer + 1 in-transit transfer ready to receive
- 5 suppliers, POs (received + pending approval), GRNs (with damaged qty), supplier payment
- 5 customers, 3 sales orders across dates (for rich Chart.js charts), shipment, return, invoices
- BOM v1 & v2, 1 completed production order + 1 planned order ready to issue
- In-app notifications, 1 support ticket, and 1 platform announcement

Never touches any existing non-demo company (e.g. erp_tenant_0001).
"""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.models import User
from apps.billing.models import PaymentRecord, Subscription, SubscriptionPlan
from apps.billing.seed import seed_default_plans
from apps.customers.models import Customer
from apps.employees.models import Employee, Role
from apps.inventory.models import Category, Product, UnitOfMeasure
from apps.inventory.services import (
    dispatch_warehouse_transfer,
    next_doc_number,
    receive_warehouse_transfer,
    record_opening_stock,
)
from apps.manufacturing.services import (
    clone_bom_new_version,
    create_bom,
    create_production_order,
    issue_raw_materials,
    record_production_output,
)
from apps.notifications.models import Notification
from apps.platform.models import PlatformAnnouncement, SupportTicket
from apps.purchases.services import (
    approve_purchase_order,
    create_purchase_order,
    post_goods_receipt,
    record_supplier_payment,
    submit_po_for_approval,
)
from apps.sales.services import (
    confirm_sales_order,
    create_sales_order,
    create_shipment,
    generate_invoice_from_sales_order,
    process_sales_return,
    record_invoice_payment,
)
from apps.suppliers.models import Supplier
from apps.tenants.connections import ensure_tenant_connection
from apps.tenants.context import tenant_context
from apps.tenants.models import Company, CompanyMembership
from apps.tenants.provisioning import provision_company_tenant
from apps.warehouses.models import StockTransfer, StockTransferItem, Warehouse, WarehouseAssignment

DEMO_OWNER_EMAIL = "demo@inventorypro.local"
DEMO_STAFF_PASSWORD = "DemoPass@2027!"
DEMO_ADMIN_EMAIL = "admin@inventorypro.local"
DEMO_ADMIN_PASSWORD = "AdminDemo@2027!"


class Command(BaseCommand):
    help = "Seed an isolated Demo Company, role-based demo users, and sample ERP data."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            self.stdout.write(
                self.style.WARNING(
                    "Note: running seed_demo with DEBUG=False creates demo accounts with known passwords. "
                    "Only use for staging/demo environments."
                )
            )

        seed_default_plans()

        # 1. Demo Super Admin
        admin_user, admin_created = User.objects.using("default").get_or_create(
            email=DEMO_ADMIN_EMAIL,
            defaults={
                "full_name": "Platform Demo Admin",
                "is_staff": True,
                "is_superuser": True,
                "is_verified": True,
                "is_active": True,
            },
        )
        if admin_created:
            admin_user.set_password(DEMO_ADMIN_PASSWORD)
            admin_user.save(using="default")
            self.stdout.write(self.style.SUCCESS(f"Created Super Admin: {DEMO_ADMIN_EMAIL}"))

        # 2. Check if Demo Company already exists
        existing_owner = User.objects.using("default").filter(email=DEMO_OWNER_EMAIL).first()
        if existing_owner:
            existing_company = Company.objects.using("default").filter(
                created_by=existing_owner
            ).first()
            if existing_company:
                self.stdout.write(
                    self.style.WARNING(
                        f"Demo company '{existing_company.name}' ({existing_company.tenant_code}) "
                        "already exists. Skipping duplicate seed."
                    )
                )
                self._print_credentials(existing_company)
                return

        # 3. Create Demo Owner + isolated MySQL tenant DB
        owner = existing_owner or User.objects.create_user(
            email=DEMO_OWNER_EMAIL,
            password=DEMO_STAFF_PASSWORD,
            full_name="Arjun Kumar",
            phone="+91 44 2654 1234",
            is_verified=True,
        )
        company, tenant_db, _membership = provision_company_tenant(
            owner=owner,
            company_name="Demo Industrial Supplies Pvt Ltd",
            legal_name="Demo Industrial Supplies Private Limited",
            company_email="contact@demo-industrial.local",
            phone="+91 44 2654 1200",
            address="No. 45, Guindy Industrial Estate, Chennai, Tamil Nadu 600032",
            tax_id="33AABCD1234F1Z5",
            currency="INR",
            company_timezone="Asia/Kolkata",
        )
        alias = ensure_tenant_connection(tenant_db)
        self.stdout.write(
            self.style.SUCCESS(f"Provisioned Demo Company DB: {tenant_db.db_name}")
        )

        # 4. Active Business Subscription + PaymentRecord (powers /billing/ & /platform/ MRR)
        business_plan = SubscriptionPlan.objects.using("default").get(code="business")
        now = timezone.now()
        sub = Subscription.objects.using("default").create(
            company=company,
            plan=business_plan,
            billing_cycle=Subscription.Cycle.MONTHLY,
            status=Subscription.Status.ACTIVE,
            current_period_start=now,
            current_period_end=now + timedelta(days=30),
        )
        PaymentRecord.objects.using("default").create(
            company=company,
            subscription=sub,
            plan=business_plan,
            billing_cycle=Subscription.Cycle.MONTHLY,
            amount=business_plan.monthly_price,
            currency=business_plan.currency,
            status=PaymentRecord.Status.CAPTURED,
            razorpay_order_id="order_demo_business_001",
            razorpay_payment_id="pay_demo_business_001",
            razorpay_signature_verified=True,
            dev_mode=True,
            description="Business (monthly) demo subscription",
            paid_at=now,
        )

        # 5. Platform Announcement & Support Ticket
        PlatformAnnouncement.objects.using("default").get_or_create(
            title="Welcome to InventoryPro ERP Demo",
            defaults={
                "message": "Explore all modules using the pre-loaded Demo Industrial Supplies workspace.",
                "severity": PlatformAnnouncement.Severity.INFO,
                "created_by": admin_user,
            },
        )
        SupportTicket.objects.using("default").create(
            company=company,
            submitted_by=owner,
            subject="Sample Support Ticket: GST Invoice Format",
            description="Can we customize the footer terms on exported PDF tax invoices?",
            priority=SupportTicket.Priority.NORMAL,
            status=SupportTicket.Status.OPEN,
        )

        # 6. Populate Tenant Database
        with tenant_context(
            company_id=company.id,
            tenant_code=company.tenant_code,
            company_name=company.name,
            db_alias=alias,
        ):
            roles = {r.name: r for r in Role.objects.all()}
            staff_specs = [
                ("inventory@inventorypro.local", "Priya Krishnan", "Inventory Manager", "Operations"),
                ("warehouse@inventorypro.local", "Suresh Babu", "Warehouse Staff", "Logistics"),
                ("purchase@inventorypro.local", "Lakshmi Narayanan", "Purchase Manager", "Procurement"),
                ("sales@inventorypro.local", "Deepak Verma", "Sales Manager", "Sales"),
                ("accountant@inventorypro.local", "Anitha Rao", "Accountant", "Finance"),
                ("production@inventorypro.local", "Vijay Anand", "Production Manager", "Manufacturing"),
            ]
            employees = {}
            for idx, (email, name, role_name, dept) in enumerate(staff_specs, start=2):
                u = User.objects.using("default").filter(email=email).first()
                if u is None:
                    u = User.objects.create_user(
                        email=email,
                        password=DEMO_STAFF_PASSWORD,
                        full_name=name,
                        is_verified=True,
                    )
                CompanyMembership.objects.using("default").get_or_create(
                    user=u,
                    company=company,
                    defaults={
                        "role_name": role_name,
                        "status": CompanyMembership.Status.ACTIVE,
                        "is_default": True,
                    },
                )
                emp = Employee.objects.create(
                    central_user_id=u.id,
                    employee_code=f"EMP-{idx:04d}",
                    email=email,
                    full_name=name,
                    job_title=role_name,
                    department=dept,
                    role=roles[role_name],
                    is_owner=False,
                    is_active=True,
                )
                employees[role_name] = emp

            # Warehouses
            wh_a = Warehouse.objects.get(code="WH-001")
            wh_a.city = "Chennai"
            wh_a.state = "Tamil Nadu"
            wh_a.save(update_fields=["city", "state"])
            wh_b = Warehouse.objects.create(
                code="WH-002",
                name="South Distribution Hub",
                address="GST Road, Tambaram",
                city="Chennai",
                state="Tamil Nadu",
                postal_code="600045",
                manager=employees["Warehouse Staff"],
                is_active=True,
            )
            WarehouseAssignment.objects.get_or_create(
                warehouse=wh_a, employee=employees["Inventory Manager"]
            )
            WarehouseAssignment.objects.get_or_create(
                warehouse=wh_b, employee=employees["Warehouse Staff"]
            )

            # Categories & Units
            units = {u.abbreviation: u for u in UnitOfMeasure.objects.all()}
            cat_map = {}
            for cname in ("Bearings", "Electric Motors", "Electricals", "Fasteners", "Hydraulics"):
                cat_map[cname], _ = Category.objects.get_or_create(name=cname)

            # 15 Realistic Products
            product_specs = [
                ("Industrial Bearing 6205", "IND-BRG-001", "890111100001", "Bearings", "pcs", "trading_good", "500.00", "750.00", "18.00", "20"),
                ("Electric Motor 5HP", "ELC-MTR-001", "890111100002", "Electric Motors", "pcs", "raw_material", "8000.00", "12000.00", "18.00", "6"),
                ("Copper Wire 2.5mm", "COP-WIR-001", "890111100003", "Electricals", "mtr", "raw_material", "120.00", "180.00", "18.00", "25"),
                ("Hex Bolt M12 (Pack)", "HEX-BLT-012", "890111100004", "Fasteners", "box", "trading_good", "250.00", "400.00", "12.00", "15"),
                ("Hex Nut M12 (Pack)", "HEX-NUT-012", "890111100005", "Fasteners", "box", "trading_good", "150.00", "260.00", "12.00", "15"),
                ("Ball Valve 2 Inch", "HYD-BLV-002", "890111100006", "Hydraulics", "pcs", "trading_good", "900.00", "1450.00", "18.00", "10"),
                ("Hydraulic Hose 5m", "HYD-HOS-005", "890111100007", "Hydraulics", "pcs", "trading_good", "1100.00", "1700.00", "18.00", "8"),
                ("Pillow Block Bearing", "IND-BRG-002", "890111100008", "Bearings", "pcs", "trading_good", "850.00", "1300.00", "18.00", "10"),
                ("V-Belt B42", "ELC-VBT-042", "890111100009", "Electric Motors", "pcs", "consumable", "220.00", "360.00", "18.00", "12"),
                ("Circuit Breaker 32A", "ELC-MCB-032", "890111100010", "Electricals", "pcs", "trading_good", "450.00", "700.00", "18.00", "10"),
                ("Magnetic Contactor 25A", "ELC-CON-025", "890111100011", "Electricals", "pcs", "trading_good", "650.00", "1050.00", "18.00", "8"),
                ("Stainless Washer M12", "SS-WSH-012", "890111100012", "Fasteners", "box", "consumable", "180.00", "300.00", "12.00", "10"),
                ("Oil Seal 40x60mm", "HYD-OSL-040", "890111100013", "Hydraulics", "pcs", "consumable", "95.00", "180.00", "18.00", "25"),
                ("Pressure Gauge 10 Bar", "HYD-PRG-010", "890111100014", "Hydraulics", "pcs", "trading_good", "550.00", "900.00", "18.00", "6"),
                ("Motor Drive Assembly", "ASM-MTR-001", "890111100015", "Electric Motors", "pcs", "finished_good", "10000.00", "16500.00", "18.00", "3"),
            ]
            products = {}
            for name, sku, bc, cat, unit, ptype, buy, sell, tax, min_s in product_specs:
                products[sku] = Product.objects.create(
                    name=name,
                    sku=sku,
                    barcode=bc,
                    category=cat_map[cat],
                    unit=units[unit],
                    product_type=ptype,
                    purchase_price=Decimal(buy),
                    selling_price=Decimal(sell),
                    tax_percentage=Decimal(tax),
                    min_stock_level=Decimal(min_s),
                    max_stock_level=Decimal("500.0000"),
                    description=f"Industrial-grade {name} for wholesale & manufacturing.",
                )

            # Opening stock for selected items (leaving Oil Seal & Contactor low/zero for alert demo!)
            opening_map = [
                ("HEX-BLT-012", "80"),
                ("HEX-NUT-012", "90"),
                ("HYD-BLV-002", "25"),
                ("HYD-HOS-005", "18"),
                ("IND-BRG-002", "8"),   # intentionally below min 10 -> low stock!
                ("ELC-VBT-042", "40"),
                ("ELC-MCB-032", "30"),
                ("SS-WSH-012", "50"),
                ("HYD-PRG-010", "4"),   # intentionally below min 6 -> low stock!
            ]
            for sku, qty in opening_map:
                record_opening_stock(
                    product=products[sku],
                    warehouse=wh_a,
                    quantity=Decimal(qty),
                    unit_cost=products[sku].purchase_price,
                    notes="Demo opening balance",
                    actor_user=owner,
                )

            # 5 Suppliers
            suppliers = []
            for idx, (sname, contact, city) in enumerate(
                [
                    ("Bharat Bearings Corp", "Senthil Nathan", "Chennai"),
                    ("Kirloskar Motors Dist", "Mahesh Rao", "Coimbatore"),
                    ("Southern Copper Mart", "Kavitha Devi", "Chennai"),
                    ("Madras Fasteners Ltd", "Ravi Shankar", "Madurai"),
                    ("Tamilnadu Hydraulics", "Bala Murugan", "Trichy"),
                ],
                start=1,
            ):
                suppliers.append(
                    Supplier.objects.create(
                        code=f"SUP-{idx:04d}",
                        name=sname,
                        contact_person=contact,
                        email=f"sales{idx}@demo-supplier.local",
                        phone=f"+91 44 2000 000{idx}",
                        city=city,
                        state="Tamil Nadu",
                        tax_id=f"33SUPPL000{idx}C1Z5",
                        payment_terms_days=30,
                        payment_terms="Net 30",
                    )
                )

            # 5 Customers
            customers = []
            for idx, (cname, addr) in enumerate(
                [
                    ("TVS Ancillary Works", "Plot 12, Ambattur Industrial Estate, Chennai"),
                    ("Ashok Machinery Ltd", "Ennore High Road, Chennai"),
                    ("Ambattur Fabricators", "SIDCO Industrial Park, Chennai"),
                    ("Sriperumbudur Auto Parts", "Oragadam Industrial Corridor, Tamil Nadu"),
                    ("Guindy Precision Tools", "Guindy Estate, Chennai"),
                ],
                start=1,
            ):
                customers.append(
                    Customer.objects.create(
                        code=f"CUST-{idx:04d}",
                        name=cname,
                        company_name=cname,
                        email=f"accounts{idx}@demo-customer.local",
                        phone=f"+91 44 3000 000{idx}",
                        billing_address=addr,
                        delivery_address=addr,
                        city="Chennai",
                        state="Tamil Nadu",
                        tax_id=f"33CUSTM000{idx}C1Z5",
                        credit_limit=Decimal("500000.00"),
                    )
                )

            # PO-000001: Approved -> Partial GRN (with 2 damaged) -> Final GRN -> Payment
            po1 = create_purchase_order(
                supplier=suppliers[0],
                warehouse=wh_a,
                items_data=[
                    {"product": products["IND-BRG-001"], "quantity": Decimal("100"), "unit_price": Decimal("500.00")},
                    {"product": products["ELC-MTR-001"], "quantity": Decimal("20"), "unit_price": Decimal("8000.00")},
                    {"product": products["COP-WIR-001"], "quantity": Decimal("60"), "unit_price": Decimal("120.00")},
                ],
                notes="Quarterly core restock",
                actor_user=owner,
            )
            submit_po_for_approval(po=po1, actor_user=owner)
            approve_purchase_order(po=po1, actor_user=owner)
            po1_items = {it.product.sku: it for it in po1.items.all()}
            post_goods_receipt(
                po=po1,
                supplier_invoice_ref="BB-INV-2027-01",
                receipt_lines=[
                    {"po_item_id": po1_items["IND-BRG-001"].id, "accepted_quantity": Decimal("60"), "damaged_quantity": Decimal("2")},
                    {"po_item_id": po1_items["ELC-MTR-001"].id, "accepted_quantity": Decimal("10")},
                    {"po_item_id": po1_items["COP-WIR-001"].id, "accepted_quantity": Decimal("35")},
                ],
                actor_user=owner,
            )
            post_goods_receipt(
                po=po1,
                supplier_invoice_ref="BB-INV-2027-02",
                receipt_lines=[
                    {"po_item_id": po1_items["IND-BRG-001"].id, "accepted_quantity": Decimal("40")},
                    {"po_item_id": po1_items["ELC-MTR-001"].id, "accepted_quantity": Decimal("10")},
                    {"po_item_id": po1_items["COP-WIR-001"].id, "accepted_quantity": Decimal("25")},
                ],
                actor_user=owner,
            )
            record_supplier_payment(
                supplier=suppliers[0],
                amount=Decimal("100000.00"),
                purchase_order=po1,
                reference="NEFT-DEMO-001",
                actor_user=owner,
            )

            # PO-000002: Pending Approval (ready for user to click Approve!)
            po2 = create_purchase_order(
                supplier=suppliers[4],
                warehouse=wh_a,
                items_data=[
                    {"product": products["HYD-OSL-040"], "quantity": Decimal("100"), "unit_price": Decimal("95.00")},
                    {"product": products["HYD-PRG-010"], "quantity": Decimal("15"), "unit_price": Decimal("550.00")},
                ],
                notes="Urgent low-stock replenishment",
                actor_user=owner,
            )
            submit_po_for_approval(po=po2, actor_user=owner)

            # Transfers: 1 received (20 Bearings), 1 in-transit (5 Hoses ready to Receive!)
            trf1 = StockTransfer.objects.create(
                transfer_number=next_doc_number("TRF"),
                source_warehouse=wh_a,
                destination_warehouse=wh_b,
                notes="Stock balancing to South Hub",
                created_by_user_id=owner.id,
                created_by_email=owner.email,
            )
            StockTransferItem.objects.create(
                transfer=trf1, product=products["IND-BRG-001"], requested_quantity=Decimal("20")
            )
            trf1 = dispatch_warehouse_transfer(transfer=trf1, actor_user=owner)
            receive_warehouse_transfer(
                transfer=trf1, receipts={str(products["IND-BRG-001"].id): Decimal("20")}, actor_user=owner
            )

            trf2 = StockTransfer.objects.create(
                transfer_number=next_doc_number("TRF"),
                source_warehouse=wh_a,
                destination_warehouse=wh_b,
                notes="In-transit demo — click Receive All!",
                created_by_user_id=owner.id,
                created_by_email=owner.email,
            )
            StockTransferItem.objects.create(
                transfer=trf2, product=products["HYD-HOS-005"], requested_quantity=Decimal("5")
            )
            dispatch_warehouse_transfer(transfer=trf2, actor_user=owner)

            # Sales Orders (across multiple dates for Chart.js trend lines!)
            today = timezone.localdate()
            so1 = create_sales_order(
                customer=customers[0],
                warehouse=wh_a,
                items_data=[
                    {"product": products["IND-BRG-001"], "quantity": Decimal("10")},
                    {"product": products["ELC-MTR-001"], "quantity": Decimal("2")},
                    {"product": products["COP-WIR-001"], "quantity": Decimal("5")},
                ],
                actor_user=owner,
            )
            so1.order_date = today - timedelta(days=6)
            so1.save(update_fields=["order_date"])
            confirm_sales_order(so=so1, actor_user=owner)
            create_shipment(
                so=so1,
                carrier="BlueDart",
                tracking_number="BD-DEMO-1001",
                shipment_lines=[{"so_item_id": it.id, "quantity": it.quantity} for it in so1.items.all()],
                actor_user=owner,
            )
            inv1 = generate_invoice_from_sales_order(so=so1, actor_user=owner)
            inv1.invoice_date = today - timedelta(days=6)
            inv1.save(update_fields=["invoice_date"])
            record_invoice_payment(
                invoice=inv1,
                amount=inv1.grand_total,
                reference="UPI-DEMO-1001",
                actor_user=owner,
            )

            so2 = create_sales_order(
                customer=customers[1],
                warehouse=wh_a,
                items_data=[
                    {"product": products["HYD-BLV-002"], "quantity": Decimal("6")},
                    {"product": products["HEX-BLT-012"], "quantity": Decimal("15")},
                ],
                actor_user=owner,
            )
            so2.order_date = today - timedelta(days=2)
            so2.save(update_fields=["order_date"])
            confirm_sales_order(so=so2, actor_user=owner)
            create_shipment(
                so=so2,
                carrier="Delhivery",
                tracking_number="DLV-DEMO-2002",
                shipment_lines=[{"so_item_id": it.id, "quantity": it.quantity} for it in so2.items.all()],
                actor_user=owner,
            )
            so2_valve = so2.items.get(product=products["HYD-BLV-002"])
            process_sales_return(
                so=so2,
                reason="1 excess valve returned unopened",
                return_lines=[{"so_item_id": so2_valve.id, "quantity": Decimal("1"), "restock": True}],
                actor_user=owner,
            )
            inv2 = generate_invoice_from_sales_order(so=so2, actor_user=owner)
            record_invoice_payment(
                invoice=inv2,
                amount=Decimal("5000.00"),
                reference="NEFT-DEMO-2002",
                actor_user=owner,
            )

            # SO-000003: Confirmed (reserved stock visible, ready to Dispatch or Cancel!)
            so3 = create_sales_order(
                customer=customers[2],
                warehouse=wh_a,
                items_data=[
                    {"product": products["ELC-MCB-032"], "quantity": Decimal("5")},
                    {"product": products["ELC-VBT-042"], "quantity": Decimal("8")},
                ],
                notes="Ready to dispatch or test cancellation",
                actor_user=owner,
            )
            confirm_sales_order(so=so3, actor_user=owner)

            # Manufacturing: BOM v1 + v2, 1 completed order + 1 planned order
            bom_v1 = create_bom(
                finished_product=products["ASM-MTR-001"],
                name="Motor Drive Assembly Standard BOM",
                output_quantity=Decimal("1"),
                labor_cost_per_batch=Decimal("500.00"),
                overhead_cost_per_batch=Decimal("200.00"),
                items_data=[
                    {"raw_material": products["IND-BRG-001"], "quantity_per_batch": Decimal("2"), "wastage_percentage": Decimal("0")},
                    {"raw_material": products["ELC-MTR-001"], "quantity_per_batch": Decimal("1"), "wastage_percentage": Decimal("0")},
                ],
                actor_user=owner,
            )
            clone_bom_new_version(bom=bom_v1, actor_user=owner)

            prd1 = create_production_order(
                bom=bom_v1,
                raw_material_warehouse=wh_a,
                finished_goods_warehouse=wh_a,
                planned_quantity=Decimal("3"),
                notes="Completed demo batch",
                actor_user=owner,
            )
            issue_raw_materials(order=prd1, actor_user=owner)
            record_production_output(
                order=prd1, good_quantity=Decimal("2"), wastage_quantity=Decimal("0.5"), actor_user=owner
            )
            record_production_output(
                order=prd1, good_quantity=Decimal("1"), wastage_quantity=Decimal("0"), actor_user=owner
            )

            create_production_order(
                bom=bom_v1,
                raw_material_warehouse=wh_a,
                finished_goods_warehouse=wh_a,
                planned_quantity=Decimal("2"),
                notes="Planned demo batch — click Issue Materials!",
                actor_user=owner,
            )

            # Notifications
            Notification.objects.bulk_create(
                [
                    Notification(
                        category=Notification.Category.LOW_STOCK,
                        title="Low stock alert: HYD-OSL-040 & ELC-CON-025",
                        message="Oil Seal 40x60mm and Magnetic Contactor 25A are at 0 stock. Review PO-000002.",
                        link_url="/inventory/",
                    ),
                    Notification(
                        category=Notification.Category.PURCHASE_APPROVAL,
                        title="Approval requested: PO-000002",
                        message="Purchase Order PO-000002 from Tamilnadu Hydraulics is awaiting approval.",
                        link_url="/purchases/",
                    ),
                    Notification(
                        category=Notification.Category.TRANSFER_UPDATE,
                        title="Transfer in transit: TRF-000002",
                        message="5 Hydraulic Hose 5m are in transit from WH-001 to WH-002.",
                        link_url="/transfers/",
                    ),
                    Notification(
                        category=Notification.Category.PRODUCTION_UPDATE,
                        title="Production completed: PRD-000001",
                        message="3 Motor Drive Assemblies completed (85.71% yield).",
                        link_url="/manufacturing/",
                    ),
                ]
            )

        self.stdout.write(self.style.SUCCESS("Demo company populated cleanly!"))
        self._print_credentials(company)

    def _print_credentials(self, company):
        self.stdout.write("")
        self.stdout.write(f"Demo Company : {company.name} (Tenant #{company.tenant_code})")
        self.stdout.write(f"Owner Login  : {DEMO_OWNER_EMAIL} / {DEMO_STAFF_PASSWORD}")
        self.stdout.write(f"Super Admin  : {DEMO_ADMIN_EMAIL} / {DEMO_ADMIN_PASSWORD}  (/platform/)")
        self.stdout.write(
            "Role Logins  : inventory@, warehouse@, purchase@, sales@, accountant@, production@inventorypro.local"
            f" / {DEMO_STAFF_PASSWORD}"
        )
