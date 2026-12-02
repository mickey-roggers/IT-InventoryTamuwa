import datetime
from django.test import TestCase
from rest_framework.test import APIClient

from assets.models import Asset, Category, StatusOption
from maintenance.models import MaintenanceLog


class MaintenanceExportTest(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User

        self.user = User.objects.create_user(
            username="export_admin", password="testpass123", is_staff=True
        )
        self.category = Category.objects.create(name="Laptop", short_code="LAP")
        self.status = StatusOption.objects.create(name="Available")
        self.asset = Asset.objects.create(
            asset_id="LAP-001",
            alias_name="Reception laptop",
            category=self.category,
            status=self.status,
            model_description="Test laptop",
            serial_number="SN-001",
            created_by=self.user,
            updated_by=self.user,
        )
        MaintenanceLog.objects.create(
            asset=self.asset,
            date_reported=datetime.date.today(),
            description="Screen flickers",
            maintenance_status="Open",
        )

    def test_authenticated_export_returns_xlsx(self):
        client = APIClient()
        client.force_authenticate(user=self.user)
        response = client.get("/api/maintenance-logs/export/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertIn("maintenance_records.xlsx", response["Content-Disposition"])
        self.assertTrue(response.content.startswith(b"PK"))

    def test_anonymous_export_is_rejected(self):
        response = APIClient().get("/api/maintenance-logs/export/")
        self.assertEqual(response.status_code, 401)
