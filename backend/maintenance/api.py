from django.http import HttpResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from django.db.models import Prefetch
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated

from .models import MaintenanceLog, MaintenanceWorkEntry


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def export_maintenance_logs(request):
    """Download all maintenance records as a formatted Excel workbook."""
    logs = (
        MaintenanceLog.objects.select_related(
            "asset", "action_taken", "performed_by"
        )
        .prefetch_related(
            Prefetch(
                "work_entries",
                queryset=MaintenanceWorkEntry.objects.order_by("performed_at", "id"),
            )
        )
        .order_by("-date_reported", "-timestamp")
    )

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
    sheet.row_dimensions[1].height = 24

    for log in logs:
        solution_parts = []
        if log.action_taken:
            solution_parts.append(log.action_taken.name)
        if log.notes:
            solution_parts.append(log.notes.strip())

        # Include dated work updates so the export captures the repair history,
        # not only the initial action selected on the maintenance form.
        for entry in log.work_entries.all():
            work_summary = entry.task.strip()
            if entry.outcome and entry.outcome.strip():
                work_summary = f"{work_summary}: {entry.outcome.strip()}"
            if work_summary:
                solution_parts.append(work_summary)

        technician = ""
        if log.performed_by:
            technician = log.performed_by.technician_name
            if log.performed_by.company_name:
                technician = f"{technician} ({log.performed_by.company_name})"

        sheet.append([
            log.asset.asset_id if log.asset else "",
            log.asset.alias_name if log.asset else "",
            log.date_reported,
            log.description,
            "\n".join(solution_parts),
            technician,
            float(log.cost_of_repair) if log.cost_of_repair is not None else None,
            log.date_completed,
            log.maintenance_status,
        ])

        row_number = sheet.max_row
        sheet.cell(row=row_number, column=3).number_format = "dd-mmm-yyyy"
        sheet.cell(row=row_number, column=7).number_format = '#,##0.00'
        sheet.cell(row=row_number, column=8).number_format = "dd-mmm-yyyy"
        for cell in sheet[row_number]:
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for column, width in {
        "A": 16,
        "B": 24,
        "C": 18,
        "D": 42,
        "E": 48,
        "F": 30,
        "G": 16,
        "H": 18,
        "I": 14,
    }.items():
        sheet.column_dimensions[column].width = width

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = 'attachment; filename="maintenance_records.xlsx"'
    workbook.save(response)
    return response
