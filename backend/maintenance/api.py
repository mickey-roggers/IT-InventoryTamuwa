from django.http import HttpResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated

from .models import MaintenanceLog, ActionTakenOption
from .serializers import MaintenanceLogSerializer, ActionTakenOptionSerializer


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def export_maintenance_logs(request):
    """Download all maintenance records as an Excel workbook."""
    logs = MaintenanceLog.objects.select_related(
        "asset", "action_taken", "performed_by"
    ).order_by("-timestamp")

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Maintenance Records"
    headers = [
        "AssetId",
        "Alias Name",
        "Date Reported",
        "Issue",
        "Solution",
        "Technician",
        "Cost",
        "Date Completed",
        "Status",
    ]
    sheet.append(headers)

    header_fill = PatternFill(fill_type="solid", fgColor="366092")
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for log in logs:
        solution = log.action_taken.name if log.action_taken else ""
        if log.notes:
            solution = f"{solution} — {log.notes}" if solution else log.notes
        sheet.append([
            log.asset.asset_id if log.asset else "",
            log.asset.alias_name if log.asset else "",
            log.date_reported,
            log.description,
            solution,
            log.performed_by.technician_name if log.performed_by else "",
            float(log.cost_of_repair) if log.cost_of_repair is not None else None,
            log.date_completed,
            log.maintenance_status,
        ])
        row = sheet.max_row
        sheet.cell(row=row, column=3).number_format = "yyyy-mm-dd"
        sheet.cell(row=row, column=7).number_format = '#,##0.00'
        sheet.cell(row=row, column=8).number_format = "yyyy-mm-dd"

    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for column, width in {
        "A": 16, "B": 24, "C": 16, "D": 40, "E": 40,
        "F": 24, "G": 14, "H": 16, "I": 14,
    }.items():
        sheet.column_dimensions[column].width = width
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = 'attachment; filename="maintenance_records.xlsx"'
    workbook.save(response)
    return response


class ActionTakenOptionViewSet(viewsets.ModelViewSet):
    queryset = ActionTakenOption.objects.all().order_by("name")
    serializer_class = ActionTakenOptionSerializer
    permission_classes = [permissions.IsAuthenticated]


class MaintenanceLogViewSet(viewsets.ModelViewSet):
    queryset = (
        MaintenanceLog.objects.select_related("asset", "action_taken")
        .all()
        .order_by("-timestamp")
    )
    serializer_class = MaintenanceLogSerializer
    permission_classes = [permissions.IsAuthenticated]
