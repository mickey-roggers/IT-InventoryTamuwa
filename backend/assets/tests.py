"""
Assets app tests — models, views, signals, and DRF API.
Run with: python manage.py test assets
"""
from decimal import Decimal
from django.test import TestCase, Client
from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework import status

from assets.models import (
    Asset, Category, Department, Person,
    StatusOption, AssignmentHistory, ActivityLog, AssetLink, AssetLinkHistory,
)
from assets.linking import create_bidirectional_link, synchronize_healthy_chain
from assets.serializers import AssetSerializer


# ──────────────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────────────

def make_status(name="Available"):
    return StatusOption.objects.get_or_create(name=name, defaults={"color": "#aaa"})[0]


def make_category(name="Laptop", short_code="LAP"):
    return Category.objects.get_or_create(name=name, defaults={"short_code": short_code})[0]


def make_department(name="IT"):
    return Department.objects.get_or_create(name=name)[0]


def make_person(first="John", last="Doe", dept=None):
    return Person.objects.create(first_name=first, last_name=last, department=dept)


def make_admin_user(username="admin_user"):
    user = User.objects.create_user(username=username, password="testpass123")
    user.is_staff = True
    user.is_superuser = True
    user.save()
    from users.models import UserProfile
    UserProfile.objects.get_or_create(
        user=user,
        defaults={"role": "super_admin", "is_first_login": False, "must_change_password": False},
    )
    return user


def make_viewer_user(username="viewer_user"):
    user = User.objects.create_user(username=username, password="testpass123")
    from users.models import UserProfile
    UserProfile.objects.get_or_create(
        user=user,
        defaults={"role": "viewer", "is_first_login": False, "must_change_password": False},
    )
    return user


def make_asset(asset_id="LAP-001", category=None, status=None, user=None, **kwargs):
    """Create an asset; user is required because Asset.save() calls full_clean()."""
    if user is None:
        user = User.objects.filter(is_superuser=True).first()
        if user is None:
            user = make_admin_user("_asset_owner")
    category = category or make_category()
    status = status or make_status()
    return Asset.objects.create(
        asset_id=asset_id,
        category=category,
        status=status,
        model_description="Test Laptop",
        serial_number=f"SN-{asset_id}",
        created_by=user,
        updated_by=user,
        **kwargs,
    )


# ──────────────────────────────────────────────────────────────────────────────
# Model Tests
# ──────────────────────────────────────────────────────────────────────────────

class CategoryModelTest(TestCase):
    def test_create_and_str(self):
        cat = make_category("Monitor", "MON")
        self.assertEqual(str(cat), "Monitor")
        self.assertEqual(cat.short_code, "MON")

    def test_unique_name(self):
        make_category("Printer", "PRT")
        with self.assertRaises(Exception):
            Category.objects.create(name="Printer", short_code="PRT2")


class StatusOptionModelTest(TestCase):
    def test_create_and_str(self):
        st = make_status("In Use")
        self.assertEqual(str(st), "In Use")
        self.assertTrue(st.is_active)


class DepartmentModelTest(TestCase):
    def test_create_and_str(self):
        dept = make_department("Finance")
        self.assertEqual(str(dept), "Finance")


class PersonModelTest(TestCase):
    def test_full_name(self):
        person = make_person("Jane", "Smith")
        self.assertEqual(person.full_name, "Jane Smith")
        self.assertEqual(str(person), "Jane Smith")

    def test_department_link(self):
        dept = make_department("HR")
        person = make_person("Bob", "Brown", dept=dept)
        self.assertEqual(person.department, dept)


class AssetModelTest(TestCase):
    def setUp(self):
        self.user = make_admin_user()

    def test_create_asset(self):
        asset = make_asset("LAP-001", user=self.user)
        self.assertEqual(asset.asset_id, "LAP-001")
        self.assertFalse(asset.is_deleted)
        self.assertEqual(str(asset), "LAP-001 - Test Laptop")

    def test_alias_name_is_used_as_the_friendly_display_name(self):
        asset = make_asset("LAP-ALIAS", user=self.user, alias_name="Front desk laptop")
        self.assertEqual(asset.alias_name, "Front desk laptop")
        self.assertIn("Front desk laptop", str(asset))

    def test_cannot_set_in_use_without_assignment(self):
        from django.core.exceptions import ValidationError
        status_in_use = make_status("In Use")
        with self.assertRaises((ValidationError, Exception)):
            make_asset("LAP-002", status=status_in_use, user=self.user)

    def test_in_use_with_person_is_valid(self):
        status_in_use = make_status("In Use")
        person = make_person()
        asset = make_asset(
            "LAP-003", status=status_in_use, assigned_to=person, user=self.user
        )
        self.assertEqual(asset.status.name, "In Use")
        self.assertEqual(asset.assigned_to, person)

    def test_soft_delete(self):
        asset = make_asset("LAP-004", user=self.user)
        asset.is_deleted = True
        asset.save()
        self.assertFalse(Asset.objects.filter(asset_id="LAP-004", is_deleted=False).exists())
        self.assertTrue(Asset.objects.filter(asset_id="LAP-004", is_deleted=True).exists())

    def test_unique_serial_per_category(self):
        cat = make_category("Keyboard", "KBD")
        make_asset("KBD-001", category=cat, user=self.user)
        with self.assertRaises(Exception):
            Asset.objects.create(
                asset_id="KBD-002",
                category=cat,
                status=make_status(),
                model_description="Another Keyboard",
                serial_number="SN-KBD-001",
                created_by=self.user,
                updated_by=self.user,
            )


# ──────────────────────────────────────────────────────────────────────────────
# Signal Tests
# ──────────────────────────────────────────────────────────────────────────────

class AssetMaintenanceSignalTest(TestCase):
    def setUp(self):
        self.user = make_admin_user("sig_user")
        make_status("Available")
        make_status("Under Maintenance")

    def test_asset_to_maintenance_status_creates_log(self):
        from maintenance.models import MaintenanceLog
        asset = make_asset("SIG-001", user=self.user)
        maintenance_status = make_status("Under Maintenance")
        asset.status = maintenance_status
        asset.save()
        self.assertTrue(
            MaintenanceLog.objects.filter(asset=asset, maintenance_status="Open").exists()
        )

    def test_closing_maintenance_log_updates_asset_status(self):
        import datetime
        from maintenance.models import MaintenanceLog
        asset = make_asset("SIG-002", user=self.user)
        maint_status = make_status("Under Maintenance")
        asset.status = maint_status
        asset.save()

        log = MaintenanceLog.objects.filter(asset=asset, maintenance_status="Open").first()
        self.assertIsNotNone(log)
        log.maintenance_status = "Closed"
        log.date_completed = datetime.date.today()
        log.save()

        asset.refresh_from_db()
        self.assertEqual(asset.status.name, "Available")

    def test_status_change_requires_and_uses_maintenance_description(self):
        from maintenance.models import MaintenanceLog

        asset = make_asset("SIG-DESCRIPTION", user=self.user)
        maintenance_status = make_status("Under Maintenance")
        missing_description = AssetSerializer(
            asset,
            data={"status_id": maintenance_status.pk},
            partial=True,
        )
        self.assertFalse(missing_description.is_valid())
        self.assertIn("maintenance_description", missing_description.errors)

        serializer = AssetSerializer(
            asset,
            data={
                "status_id": maintenance_status.pk,
                "maintenance_description": "Charging port is loose and disconnects intermittently.",
            },
            partial=True,
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save(updated_by=self.user)

        log = MaintenanceLog.objects.get(asset=asset, maintenance_status="Open")
        self.assertEqual(
            log.description,
            "Charging port is loose and disconnects intermittently.",
        )

    def test_new_assigned_asset_can_start_under_maintenance_with_description(self):
        from maintenance.models import MaintenanceLog

        person = make_person("New", "Owner")
        serializer = AssetSerializer(data={
            "asset_id": "SIG-NEW-MAINTENANCE",
            "category_id": make_category().pk,
            "status_id": make_status("Under Maintenance").pk,
            "assigned_to_id": person.pk,
            "model_description": "Damaged new device",
            "serial_number": "SN-SIG-NEW-MAINTENANCE",
            "maintenance_description": "Screen was cracked before deployment.",
        })
        self.assertTrue(serializer.is_valid(), serializer.errors)
        asset = serializer.save(created_by=self.user, updated_by=self.user)

        self.assertEqual(asset.status.name, "Under Maintenance")
        self.assertEqual(
            MaintenanceLog.objects.get(asset=asset).description,
            "Screen was cracked before deployment.",
        )


class AssetLinkChainTest(TestCase):
    def setUp(self):
        self.user = make_admin_user("chain_user")
        self.available = make_status("Available")
        self.in_use = make_status("In Use")
        self.missing = make_status("Missing")
        self.person = make_person("Jane", "Owner")

    def test_linking_maintenance_asset_inherits_connected_owner_without_changing_status(self):
        owned = make_asset(
            "LAP-OWNED", status=self.in_use, assigned_to=self.person, user=self.user
        )
        maintenance = make_asset(
            "CHG-MAINT", status=make_status("Under Maintenance"), user=self.user
        )
        create_bidirectional_link(owned, maintenance, created_by=self.user)

        conflicts = synchronize_healthy_chain(owned, updated_by=self.user)

        self.assertEqual(conflicts, [])
        maintenance.refresh_from_db()
        self.assertEqual(maintenance.assigned_to, self.person)
        self.assertEqual(maintenance.status.name, "Under Maintenance")

    def test_unavailable_component_pauses_chain_and_replacement_can_be_used(self):
        phone = make_asset(
            "PHN-CHAIN", status=self.in_use, assigned_to=self.person, user=self.user
        )
        charger = make_asset(
            "CHG-CHAIN", status=self.in_use, assigned_to=self.person, user=self.user
        )
        headset = make_asset(
            "HST-CHAIN", status=self.in_use, assigned_to=self.person, user=self.user
        )
        replacement = make_asset("CHG-NEW", status=self.available, user=self.user)

        create_bidirectional_link(phone, charger, created_by=self.user)
        create_bidirectional_link(charger, headset, created_by=self.user)

        charger.status = self.missing
        charger.updated_by = self.user
        charger.save()

        phone.refresh_from_db()
        charger.refresh_from_db()
        headset.refresh_from_db()
        self.assertEqual(phone.status.name, "Available")
        self.assertEqual(headset.status.name, "Available")
        self.assertEqual(charger.status.name, "Missing")

        client = APIClient()
        client.force_authenticate(user=self.user)
        alerts = client.get("/api/system-alerts/")
        self.assertTrue(any(
            item["category"] == "Asset Links" and "interrupted" in item["title"]
            for item in alerts.data["results"]
        ))

        create_bidirectional_link(phone, replacement, created_by=self.user)
        synchronize_healthy_chain(phone, updated_by=self.user)

        phone.refresh_from_db()
        replacement.refresh_from_db()
        headset.refresh_from_db()
        self.assertEqual(phone.status.name, "In Use")
        self.assertEqual(replacement.status.name, "In Use")
        self.assertEqual(replacement.assigned_to, self.person)
        self.assertEqual(headset.status.name, "Available")
        alerts = client.get("/api/system-alerts/")
        self.assertFalse(any(
            item["category"] == "Asset Links" and "PHN-CHAIN" in item["title"]
            for item in alerts.data["results"]
        ))

    def test_unlinking_in_use_assets_creates_alert_until_replacement_is_linked(self):
        phone = make_asset(
            "PHN-BROKEN-LINK", status=self.in_use, assigned_to=self.person, user=self.user
        )
        charger = make_asset(
            "CHG-BROKEN-LINK", status=self.in_use, assigned_to=self.person, user=self.user
        )
        replacement = make_asset("CHG-REPLACEMENT", status=self.available, user=self.user)
        forward, _ = create_bidirectional_link(phone, charger, created_by=self.user)

        client = APIClient()
        client.force_authenticate(user=self.user)
        response = client.delete(f"/api/asset-links/{forward.pk}/")
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        incident = AssetLinkHistory.objects.get(attention_required=True)
        self.assertIsNone(incident.attention_resolved_at)
        alerts = client.get("/api/system-alerts/")
        self.assertTrue(any(item["category"] == "Asset Links" for item in alerts.data["results"]))

        create_bidirectional_link(phone, replacement, created_by=self.user)
        incident.refresh_from_db()
        self.assertIsNotNone(incident.attention_resolved_at)


class AssignmentHistoryAPITest(TestCase):
    def setUp(self):
        self.user = make_admin_user("assignment_admin")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.asset = make_asset("ASSIGN-DATED", user=self.user)
        self.person = make_person("Mary", "Wanjiku")
        make_status("In Use")

    def test_can_record_historical_assignment_with_dates(self):
        response = self.client.post(
            "/api/assignment-history/",
            {
                "asset": self.asset.asset_id,
                "person_id": self.person.pk,
                "start_date": "2025-01-01T08:00:00Z",
                "end_date": "2025-06-30T17:00:00Z",
                "notes": "Temporary project assignment",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        history = AssignmentHistory.objects.get(pk=response.data["id"])
        self.assertEqual(history.person, self.person)
        self.assertIsNotNone(history.end_date)

    def test_open_dated_assignment_becomes_current_asset_assignment(self):
        response = self.client.post(
            "/api/assignment-history/",
            {
                "asset": self.asset.asset_id,
                "person_id": self.person.pk,
                "start_date": timezone.now().isoformat(),
                "end_date": None,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.asset.refresh_from_db()
        self.assertEqual(self.asset.assigned_to, self.person)
        self.assertEqual(self.asset.status.name, "In Use")


# ──────────────────────────────────────────────────────────────────────────────
# View Tests
# ──────────────────────────────────────────────────────────────────────────────

class AssetViewTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin = make_admin_user()
        self.viewer = make_viewer_user()
        self.asset = make_asset("LAP-010", user=self.admin)

    def test_list_requires_login(self):
        resp = self.client.get(reverse("assets:list"))
        self.assertRedirects(resp, "/accounts/login/?next=/assets/")

    def test_list_accessible_to_authenticated(self):
        self.client.login(username="admin_user", password="testpass123")
        resp = self.client.get(reverse("assets:list"))
        self.assertEqual(resp.status_code, 200)

    def test_detail_view(self):
        self.client.login(username="admin_user", password="testpass123")
        resp = self.client.get(reverse("assets:detail", args=[self.asset.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "LAP-010")

    def test_viewer_cannot_create_asset(self):
        self.client.login(username="viewer_user", password="testpass123")
        resp = self.client.get(reverse("assets:create"))
        self.assertEqual(resp.status_code, 302)

    def test_admin_can_create_asset(self):
        self.client.login(username="admin_user", password="testpass123")
        resp = self.client.get(reverse("assets:create"))
        self.assertEqual(resp.status_code, 200)

    def test_soft_delete_via_post(self):
        asset = make_asset("DEL-001", user=self.admin)
        self.client.login(username="admin_user", password="testpass123")
        resp = self.client.post(reverse("assets:delete", args=[asset.pk]))
        self.assertRedirects(resp, reverse("assets:list"))
        asset.refresh_from_db()
        self.assertTrue(asset.is_deleted)

    def test_excel_export(self):
        self.client.login(username="admin_user", password="testpass123")
        resp = self.client.get(reverse("assets:export_excel"))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("application/vnd", resp["Content-Type"])

    def test_get_next_asset_id(self):
        self.client.login(username="admin_user", password="testpass123")
        cat = make_category()
        resp = self.client.get(
            reverse("assets:get_next_asset_id"), {"category_id": cat.pk}
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("asset_id", data)


# ──────────────────────────────────────────────────────────────────────────────
# DRF API Tests
# ──────────────────────────────────────────────────────────────────────────────

class AssetAPITest(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = make_admin_user("api_admin")
        self.viewer = make_viewer_user("api_viewer")
        self.asset = make_asset("API-001", user=self.admin)

    def test_api_list_unauthenticated(self):
        resp = self.client.get("/api/assets/")
        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_api_list_authenticated(self):
        self.client.force_authenticate(user=self.viewer)
        resp = self.client.get("/api/assets/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertIn("results", resp.data)

    def test_api_detail(self):
        self.client.force_authenticate(user=self.viewer)
        resp = self.client.get(f"/api/assets/{self.asset.pk}/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["asset_id"], "API-001")

    def test_api_filter_by_category(self):
        self.client.force_authenticate(user=self.viewer)
        cat = make_category()
        resp = self.client.get(f"/api/assets/?category={cat.pk}")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

    def test_api_search(self):
        self.client.force_authenticate(user=self.viewer)
        resp = self.client.get("/api/assets/?search=API-001")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(resp.data["count"], 1)

    def test_api_search_by_alias_name(self):
        self.asset.alias_name = "Boardroom display"
        self.asset.save()
        self.client.force_authenticate(user=self.viewer)
        resp = self.client.get("/api/assets/?search=Boardroom")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["results"][0]["alias_name"], "Boardroom display")

    def test_api_partial_update_does_not_require_is_deleted(self):
        self.client.force_authenticate(user=self.admin)
        resp = self.client.patch(
            f"/api/assets/{self.asset.pk}/",
            {"alias_name": "Reception laptop"},
            format="json",
        )

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.asset.refresh_from_db()
        self.assertEqual(self.asset.alias_name, "Reception laptop")

    def test_api_partial_update_rejects_duplicate_active_serial(self):
        duplicate = make_asset("API-002", category=self.asset.category, user=self.admin)
        self.client.force_authenticate(user=self.admin)
        resp = self.client.patch(
            f"/api/assets/{duplicate.pk}/",
            {"serial_number": self.asset.serial_number},
            format="json",
        )

        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("serial_number", resp.data)

    def test_api_categories_list(self):
        self.client.force_authenticate(user=self.viewer)
        resp = self.client.get("/api/categories/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

    def test_api_statuses_list(self):
        self.client.force_authenticate(user=self.viewer)
        resp = self.client.get("/api/status-options/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

    def test_api_departments_list(self):
        self.client.force_authenticate(user=self.viewer)
        resp = self.client.get("/api/departments/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

    def test_api_viewer_cannot_delete_asset(self):
        self.client.force_authenticate(user=self.viewer)
        resp = self.client.delete(f"/api/assets/{self.asset.pk}/")
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_activity_logs(self):
        self.client.force_authenticate(user=self.admin)
        resp = self.client.get("/api/activity-logs/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

    def test_api_maintenance_logs(self):
        self.client.force_authenticate(user=self.admin)
        resp = self.client.get("/api/maintenance-logs/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

    def test_api_assignment_history(self):
        self.client.force_authenticate(user=self.admin)
        resp = self.client.get("/api/assignment-history/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

    def test_api_technicians(self):
        self.client.force_authenticate(user=self.admin)
        resp = self.client.get("/api/technicians/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
