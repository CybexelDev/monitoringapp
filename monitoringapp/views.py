from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib import messages
from django.views.decorators.csrf import csrf_protect
from django.contrib.auth.models import User  
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from .models import User as Employee, Branch
from .models import *
from django.utils import timezone
from collections import Counter
from .models import User as EmployeeUser
from datetime import datetime
from django.views.decorators.csrf import csrf_exempt
from datetime import date
from django.urls import reverse
import openpyxl
from django.utils.dateparse import parse_date
from django.views.decorators.http import (
    require_GET,
    require_POST,
    require_http_methods,
)
from .master_chat_identity import master_chat_user
import json
from decimal import Decimal, InvalidOperation
from django.http import HttpResponse, HttpResponseForbidden
from openpyxl import Workbook
from openpyxl.styles import Alignment
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.contrib.auth.hashers import check_password, make_password
import random
from django.core.mail import send_mail
from datetime import time, timedelta
from django.utils.dateparse import parse_datetime,parse_time, parse_date
from django.utils.timezone import localtime, make_aware, is_naive
from django.views.decorators.cache import never_cache
from django.utils.cache import add_never_cache_headers
from .models import AnnouncementRecipient
from django.utils.dateparse import parse_time
from django.http import JsonResponse
from django.db import transaction
from django.db.models.functions import Lower, Trim
from openpyxl.utils import get_column_letter
from django.utils.dateparse import parse_time
from django.db import IntegrityError
from django.db.models import Q
from chat.models import Conversation
import calendar

def _retain_work_location(previous_value, submitted_value):
    """Never overwrite a stored location with an omitted/empty/placeholder form value."""
    candidate = (submitted_value or "").strip()
    if not candidate or candidate.casefold() in {"none", "null", "undefined"}:
        return previous_value
    return candidate


@never_cache
def index(request):
    return render(request,'index.html')




def admin_logout(request):
    logout(request)
    request.session.flush()
    return redirect("index")



@never_cache
@require_http_methods(["DELETE"])
def delete_department(request, pk):
    from django.db.models.deletion import ProtectedError, RestrictedError

    if _admin_notepad_owner(request) is None:
        return JsonResponse({"ok": False, "message": "Admin access required."}, status=403)
    item = get_object_or_404(Department, pk=pk)
    try:
        item.delete()
    except (ProtectedError, RestrictedError):
        return JsonResponse(
            {"ok": False, "message": "This department is still in use and cannot be deleted."},
            status=409,
        )
    return JsonResponse({"ok": True, "message": "Department deleted successfully."})


@never_cache
@require_POST
def delete_team(request, pk):
    from django.http import HttpResponseForbidden, JsonResponse
    from django.db.models.deletion import ProtectedError, RestrictedError

    if _admin_notepad_owner(request) is None:
        return HttpResponseForbidden("Admin access required.")
    ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    item = get_object_or_404(Team, pk=pk)
    try:
        item.delete()
    except (ProtectedError, RestrictedError):
        message = "This team is still in use and cannot be deleted."
        if ajax:
            return JsonResponse({"ok": False, "message": message}, status=409)
        messages.error(request, message)
        return redirect("admin_dashboard")
    message = "Team deleted successfully."
    if ajax:
        return JsonResponse({"ok": True, "message": message})
    messages.success(request, message)
    return redirect("admin_dashboard")

@never_cache
@require_GET
def admin_reports(request):
    from django.http import HttpResponseForbidden
    if _admin_notepad_owner(request) is None:
        return HttpResponseForbidden("Admin access required.")
    from django.utils.dateparse import parse_date

    report_tab = request.GET.get("tab", "leads")
    if report_tab not in {"leads", "members", "hr"}:
        report_tab = "leads"
    from django.db.models.functions import Lower, Trim

    role = "Team Lead" if report_tab == "leads" else "Team Member"

    from .models import Branch

    branches = Branch.objects.order_by(
        "-is_head_office", "name"
    )

    branch = request.GET.get("branch", "").strip()

    if branch and branch != "none":
        if (
            not branch.isascii()
            or not branch.isdigit()
            or len(branch) > 18
            or not branches.filter(pk=int(branch)).exists()
        ):
            return HttpResponse(
                "Choose a valid branch.",
                status=400
            )

        branch = str(int(branch))

    def reports_for_role(model):

        qs = model.objects.select_related(
            "user", "user__branch"
        )

        if report_tab == "hr":

            qs = qs.annotate(
                hr_role=Lower(Trim("user__job_Position"))
            ).filter(
                hr_role__in=["hr", "hr_team", "hr team"]
            )

        else:

            qs = qs.filter(
                user__job_Position__iexact=role
            )

        if branch == "none":
            qs = qs.filter(user__branch__isnull=True)

        elif branch:
            qs = qs.filter(user__branch_id=int(branch))

        return qs  

    show_all = request.GET.get("all") == "1"
    export = request.GET.get("export", "").strip().lower()
    filter_date = None
    raw_date = request.GET.get("date", "").strip()
    if raw_date and raw_date != "None":
        try:
            selected_date = parse_date(raw_date)
        except ValueError:
            selected_date = None
        if selected_date:
            filter_date = selected_date.isoformat()
        else:
            messages.error(request, "Choose a valid report date.")

    morning_reports = reports_for_role(MorningReport).select_related("user").order_by("-created_at", "-id")
    evening_reports = reports_for_role(EveningReport).select_related("user").order_by("-created_at", "-id")

    # Filter a local calendar day with a timestamp range. This avoids
    # applying a date-conversion function to every stored timestamp.
    day = parse_date(filter_date) if filter_date else (None if show_all else timezone.localdate())
    if day is not None:
        from datetime import datetime as report_datetime, time as report_time, timedelta as report_delta
        from django.conf import settings as report_settings

        start = report_datetime.combine(day, report_time.min)
        end = report_datetime.combine(day + report_delta(days=1), report_time.min)
        if report_settings.USE_TZ:
            tz = timezone.get_current_timezone()
            start = timezone.make_aware(start, tz)
            end = timezone.make_aware(end, tz)
        morning_reports = morning_reports.filter(created_at__gte=start, created_at__lt=end)
        evening_reports = evening_reports.filter(created_at__gte=start, created_at__lt=end)

    # Export filtered reports to Excel

    # Export Daily / Monthly reports to Excel
    if export in {"daily", "monthly"}:
        import calendar
        from datetime import datetime as report_datetime
        from datetime import time as report_time
        from datetime import timedelta as report_delta
        from django.conf import settings as report_settings

        if export == "daily":
            raw_export_date = request.GET.get("date", "").strip()
            export_date = (
                parse_date(raw_export_date)
                if raw_export_date
                else timezone.localdate()
            )

            if not export_date:
                return HttpResponse("Invalid export date.", status=400)

            start = report_datetime.combine(export_date, report_time.min)
            end = start + report_delta(days=1)
            filename = f"{report_tab}_reports_daily_{export_date:%Y-%m-%d}.xlsx"

        else:
            month_str = request.GET.get("month", "").strip()

            try:
                month_start = report_datetime.strptime(
                    month_str, "%Y-%m"
                ).date()
            except ValueError:
                return HttpResponse("Invalid export month.", status=400)

            month_end = month_start.replace(
                day=calendar.monthrange(
                    month_start.year, month_start.month
                )[1]
            )

            start = report_datetime.combine(month_start, report_time.min)
            end = report_datetime.combine(
                month_end + report_delta(days=1),
                report_time.min
            )

            filename = f"{report_tab}_reports_monthly_{month_str}.xlsx"

        if report_settings.USE_TZ:
            tz = timezone.get_current_timezone()
            start = timezone.make_aware(start, tz)
            end = timezone.make_aware(end, tz)

        # Start from the selected role, not the page's current date filter.
        export_morning = reports_for_role(MorningReport).filter(
            created_at__gte=start,
            created_at__lt=end,
        ).select_related("user").order_by("created_at", "id")

        export_evening = reports_for_role(EveningReport).filter(
            created_at__gte=start,
            created_at__lt=end,
        ).select_related("user").order_by("created_at", "id")

        wb = Workbook()
        ws = wb.active
        ws.title = "HR Reports" if report_tab == "hr" else "Team Reports"

        ws.append([
            "Report Type",
            "Date",
            "Time",
            "Name",
            "Department",
            "Report",
            "Status",
        ] + (["Branch"] if report_tab == "hr" else []))

        def add_report_to_sheet(report_list, report_type):
            for report in report_list:
                local_dt = timezone.localtime(report.created_at)

                ws.append([
                    report_type,
                    local_dt.strftime("%Y-%m-%d"),
                    local_dt.strftime("%I:%M %p"),
                    getattr(report.user, "name", report.user.username),
                    str(report.department or ""),
                    str(report.report_text or ""),
                    str(getattr(report, "status", "") or ""),
                ] + ([str(getattr(report.user.branch, "name", "") or "")] if report_tab == "hr" else []))

        add_report_to_sheet(export_morning, "Morning")
        add_report_to_sheet(export_evening, "Evening")

        # Prevent Excel formula injection.
        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and cell.value.startswith(
                    ("=", "+", "-", "@")
                ):
                    cell.value = "'" + cell.value

        for cell in ws[1]:
            cell.alignment = Alignment(
                horizontal="center",
                vertical="center"
            )

        for row in ws.iter_rows(min_row=2, min_col=6, max_col=6):
            for cell in row:
                cell.alignment = Alignment(
                    wrap_text=True,
                    vertical="top"
                )

        column_widths = [15, 15, 12, 20, 20, 50, 15] + ([22] if report_tab == "hr" else [])

        for i, width in enumerate(column_widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = width

        response = HttpResponse(
            content_type=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            )
        )
        response["Content-Disposition"] = (
            f'attachment; filename="{filename}"'
        )

        wb.save(response)
        return response

    context = {
        'report_tab': report_tab,
        'branches': branches,
        'branch': branch,
        'morning_reports': morning_reports,
        'evening_reports': evening_reports,
        'show_all': show_all,
        'filter_date': filter_date,
        'report_date': day or timezone.localdate(),
    }
    return render(request, 'admin_panel/admin_reports.html', context)



@never_cache
@require_http_methods(["GET", "POST"])
def admin_profile(request):
    from django.http import HttpResponseForbidden
    if _admin_notepad_owner(request) is None:
        return HttpResponseForbidden("Admin access required.")
    user = _admin_chat_user(request)
    if user is None:
        return HttpResponseForbidden("A Management employee login is required for this profile.")

    if request.method == "POST":
        action = request.POST.get("action")
        print("HR PROFILE ACTION:", action)
        print("HR PROFILE FILES:", list(request.FILES.keys()))        

        # AJAX Profile Image Update
        if action == "edit_profile" and request.FILES.get("profile_image"):
            user.profile_image = request.FILES["profile_image"]
            user.save()
            return JsonResponse({
                "success": True,
                "image_url": user.profile_image.url
            })

        # Normal form update for other details
        elif action == "edit_profile":
            user.name = request.POST.get("name")
            user.email = request.POST.get("email")
            user.phone = request.POST.get("phone")
            user.work_location = _retain_work_location(user.work_location, request.POST.get("work_location"))
            user.save()
            messages.success(request, "Profile updated successfully!")
            return redirect("admin_profile")

    # Render page
    response = render(request, "admin_panel/admin_profile.html", {"user": user})
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    return response


from django.views.decorators.http import require_http_methods, require_POST


def _admin_managed_users(request):
    """Admin portal access; only Team Leads and Team Members are managed here."""
    from django.db.models import Q

    allowed = (
        request.user.is_authenticated
        and request.user.is_active
        and request.user.is_superuser
    )

    if not allowed:
        user_id = request.session.get("user_id")
        position = str(request.session.get("position", "")).strip().lower()

        session_user = User.objects.filter(
            pk=user_id,
            job_Position__in=["Management", "Admin"],
            status__iexact="active",
        ).first() if user_id and position in {"management", "admin"} else None

        allowed = session_user is not None

    if not allowed:
        return None

    return User.objects.filter(
        Q(job_Position__iexact="Team Lead")
        | Q(job_Position__iexact="Team Member")
    )

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from .models import Announcement, AnnouncementRecipient, User as MonitoringUser

def _announcement_role_user(request, role):
    if request.session.get("position") != role:
        return None
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    return MonitoringUser.objects.filter(
        pk=user_id,
        job_Position__iexact={"team_lead": "Team Lead", "team_member": "Team Member"}[role],
    ).first()


def _announcement_inbox(user):

    return AnnouncementRecipient.objects.filter(
        recipient=user,
        announcement__is_active=True
    ).annotate(
        sender_role=Lower(
            Trim("announcement__created_by__job_Position")
        )
    ).filter(
        Q(announcement__is_admin_announcement=True)
        | Q(
            announcement__is_master_admin_announcement=True
        )
        | Q(
            sender_role__in=[
                "team lead",
                "hr",
                "hr_team",
                "hr team"
            ]
        )
    ).select_related(
        "announcement",
        "announcement__created_by",
        "announcement__created_by__branch",
        "announcement__admin_created_by"
    )

def _teamlead_received_announcements(user):

    return AnnouncementRecipient.objects.filter(
        recipient=user,
        announcement__is_active=True
    ).annotate(
        sender_role=Lower(
            Trim("announcement__created_by__job_Position")
        )
    ).filter(
        Q(announcement__is_admin_announcement=True)
        | Q(announcement__is_master_admin_announcement=True)
        | Q(
            sender_role__in=["hr", "hr_team", "hr team"],
            announcement__is_admin_announcement=False,
            announcement__is_master_admin_announcement=False
        )
    ).select_related(
        "announcement",
        "announcement__created_by",
        "announcement__created_by__branch",
        "announcement__admin_created_by"
    )

@never_cache
@require_POST
def teamlead_admin_announcement_seen(request, pk):

    user = _announcement_role_user(
        request, "team_lead"
    )

    if user is None:
        return JsonResponse({
            "ok": False,
            "message": "Please sign in again."
        }, status=403)

    rows = _teamlead_received_announcements(user)

    row = get_object_or_404(
        rows,
        announcement_id=pk
    )

    first_seen = rows.filter(
        pk=row.pk,
        read_at__isnull=True
    ).update(
        read_at=timezone.now()
    )

    if first_seen and (
        row.announcement.is_admin_announcement
        or row.announcement.is_master_admin_announcement
    ):
        from .admin_notification_events import (
            admin_announcement_was_seen
        )

        admin_announcement_was_seen(
            row.announcement,
            user
        )

    return JsonResponse({
        "ok": True,
        "unread_count": rows.filter(
            read_at__isnull=True
        ).count(),
    })




from .models import Designation
from django.db import transaction, IntegrityError
from django.http import JsonResponse


def _department_designation_options():
    options = {}
    for item in Designation.objects.order_by("name", "id"):
        options.setdefault(str(item.department_id), []).append(item.name)
    return options


def _valid_department_designation(department_id, designation):
    try:
        department_id = int(department_id)
    except (ValueError, TypeError):
        return False
    return Designation.objects.filter(
        department_id=department_id, name=designation
    ).exists()


@never_cache
@require_http_methods(["GET", "POST"])
def admin_dashboard(request):
    if _admin_notepad_owner(request) is None:
        request.session.flush()
        return redirect("login_view")
    ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    def finish(message, ok=True):
        if ajax:
            return JsonResponse({"ok": ok, "message": message}, status=200 if ok else 400)
        (messages.success if ok else messages.error)(request, message)
        return redirect("admin_dashboard")

    if request.method == "POST":
        names = [value.strip() for value in request.POST.getlist("designation_names") if value.strip()]
        # Discard duplicate names within this form, ignoring case.
        names = list({name.casefold(): name for name in names}.values())
        if any(len(name) > 100 for name in names):
            return finish("Designation names must be 100 characters or fewer.", False)
        try:
            with transaction.atomic():
                if "edit_department" in request.POST:
                    try:
                        department_id = int(request.POST.get("department_id", ""))
                    except (ValueError, TypeError):
                        return finish("Choose a valid department.", False)
                    department = Department.objects.select_for_update().filter(pk=department_id).first()
                    if department is None:
                        return finish("Department not found.", False)
                    
                    department_name = request.POST.get("department_name", "").strip()
                    employee_id_code = request.POST.get("employee_id_code", "").strip().upper()

                    if not department_name or len(department_name) > 100:
                        return finish("Enter a department name with up to 100 characters.", False)

                    if not employee_id_code or len(employee_id_code) > 10:
                        return finish("Enter an Employee ID Code with up to 10 characters.", False)

                    if not employee_id_code.isalnum():
                        return finish("Employee ID Code must contain only letters and numbers.", False)

                    if Department.objects.exclude(pk=department.pk).filter(name__iexact=department_name).exists():
                        return finish("This department name already exists.", False)

                    if Department.objects.exclude(pk=department.pk).filter(employee_id_code__iexact=employee_id_code).exists():
                        return finish("This Employee ID Code is already assigned to another department.", False)

                    raw_names = request.POST.getlist("designation_names")
                    raw_ids = request.POST.getlist("designation_ids")
                    if len(raw_names) != len(raw_ids) or not raw_names:
                        return finish("Add at least one designation.", False)
                    existing = {str(item.pk): item for item in department.designations.select_for_update()}
                    changes = []; seen_names = set(); seen_ids = set()
                    for item_id, raw_name in zip(raw_ids, raw_names):
                        name = raw_name.strip()
                        if not name or len(name) > 100 or name.casefold() in seen_names:
                            return finish("Use unique designation names, each up to 100 characters.", False)
                        if item_id and (item_id not in existing or item_id in seen_ids):
                            return finish("Invalid designation selection.", False)
                        seen_names.add(name.casefold()); seen_ids.add(item_id)
                        changes.append((item_id, name))
                    removed = [item for key, item in existing.items() if key not in seen_ids]
                    for item in removed:
                        if User.objects.filter(department=department, designation__iexact=item.name).exists():
                            return finish(f"{item.name} is assigned to employees. Reassign them before removing it.", False)
                    # Temporarily rename retained rows to permit swapping two designation names.
                    from uuid import uuid4
                    for item_id, name in changes:
                        if item_id:
                            Designation.objects.filter(pk=existing[item_id].pk).update(name="tmp-" + uuid4().hex)
                    for item in removed:
                        item.delete()
                    # Match employees against original values before renaming to avoid swap collisions.
                    employee_changes = []
                    for item_id, name in changes:
                        if item_id:
                            item = existing[item_id]
                            employee_ids = list(User.objects.filter(department=department, designation=item.name).values_list("pk", flat=True))
                            employee_changes.append((employee_ids, name))
                            item.name = name; item.save(update_fields=["name"])
                        else:
                            Designation.objects.create(department=department, name=name)
                    for employee_ids, name in employee_changes:
                        User.objects.filter(pk__in=employee_ids).update(designation=name)
                    department.name = department_name
                    department.employee_id_code = employee_id_code
                    department.save(update_fields=["name", "employee_id_code"])
                    return finish("Department updated successfully.")
                
                if "add_department" in request.POST:
                        name = request.POST.get("department_name", "").strip()
                        employee_id_code = request.POST.get("employee_id_code", "").strip().upper()

                        if not name or len(name) > 100:
                            return finish("Enter a department name with up to 100 characters.", False)

                        if not employee_id_code or len(employee_id_code) > 10:
                            return finish("Enter an Employee ID Code with up to 10 characters.", False)

                        if not employee_id_code.isalnum():
                            return finish("Employee ID Code must contain only letters and numbers.", False)

                        if not names:
                            return finish("Add at least one designation.", False)

                        if Department.objects.filter(name__iexact=name).exists():
                            return finish("This department already exists. Add designations to its existing row.", False)

                        if Department.objects.filter(employee_id_code__iexact=employee_id_code).exists():
                            return finish("This Employee ID Code is already assigned to another department.", False)

                        department = Department.objects.create(
                            name=name,
                            employee_id_code=employee_id_code
                        )

                        for designation in names:
                            Designation.objects.create(department=department, name=designation)

                        return finish("Department and designations added successfully.")

                if "add_designation" in request.POST:
                    try:
                        department_id = int(request.POST.get("department_id", ""))
                    except (ValueError, TypeError):
                        return finish("Choose a valid department.", False)
                    department = Department.objects.filter(pk=department_id).first()
                    if department is None or not names:
                        return finish("Choose a department and enter a designation.", False)
                    for name in names:
                        if not Designation.objects.filter(department=department, name__iexact=name).exists():
                            Designation.objects.create(department=department, name=name)
                    return finish("Designations saved successfully.")
                return finish("Invalid dashboard action.", False)
        except IntegrityError:
            return finish("This department or designation already exists.", False)

    from django.core.paginator import Paginator
    from django.db.models import Count, Q

    managed = _admin_managed_users(request)
    if managed is None:
        request.session.flush()
        return redirect("login_view")
    department_ids = set(Department.objects.values_list("pk", flat=True))

    def selected_id(name, allowed):
        try:
            value = int(request.GET.get(name, ""))
        except (ValueError, TypeError):
            return None
        return value if value in allowed else None

    department_id = selected_id("department", department_ids)

    employees = managed
    if department_id:
        employees = employees.filter(department_id=department_id)

    employee_counts = employees.aggregate(
        total=Count("pk"),
        leads=Count("pk", filter=Q(job_Position__iexact="Team Lead")),
        members=Count("pk", filter=Q(job_Position__iexact="Team Member")),
        active=Count("pk", filter=Q(status__iexact="active")),
        inactive=Count("pk", filter=Q(status__iexact="inactive")),
    )
    employee_page = Paginator(employees.select_related("department").order_by("name", "pk"), 25).get_page(request.GET.get("page"))

    departments = list(Department.objects.prefetch_related("designations").order_by("name"))
    return render(request, "admin_panel/admin_dashboard.html", {
        "departments": departments,
        "department_editor_items": {
    str(dept.pk): {
        "name": dept.name,
        "employee_id_code": dept.employee_id_code or "",
        "designations": [
            {"id": item.pk, "name": item.name}
            for item in dept.designations.all()
        ]
    }
    for dept in departments
},
        "filter_department": str(department_id) if department_id else "",
        "employee_page": employee_page,
        "employee_counts": employee_counts,
    })


from django.db import IntegrityError, transaction   

@never_cache
@require_http_methods(["GET", "POST"])
def admin_usermanagement(request):
    from django.http import HttpResponseForbidden
    managed_users = _admin_managed_users(request)
    if managed_users is None:
        return HttpResponseForbidden("Admin access required.")

    if request.method == "GET" and "designation_department" in request.GET:
        from django.http import JsonResponse
        from .models import Designation
        try:
            department_id = int(request.GET.get("designation_department", ""))
        except (TypeError, ValueError):
            return JsonResponse({"ok": False, "message": "Invalid department."}, status=400)
        if not Department.objects.filter(pk=department_id).exists():
            return JsonResponse({"ok": False, "message": "Department not found."}, status=404)
        names = list(Designation.objects.filter(
            department_id=department_id
        ).order_by("name").values_list("name", flat=True))
        return JsonResponse({"ok": True, "items": names})

    users = managed_users.select_related("department", "branch").order_by("-id")

    # Hide currently logged-in management/admin user
    current_user_id = request.session.get("user_id")

    if current_user_id:
        users = users.exclude(id=current_user_id)
    departments = Department.objects.all()
    job_positions = (
        managed_users.exclude(job_Position__isnull=True)
        .exclude(job_Position__exact="")
        .values_list('job_Position', flat=True)
        .distinct()
        .order_by('job_Position')
    )

    if request.method == "POST":
        if request.POST.get("job_Position", "") not in {"Team Lead", "Team Member"}:
            messages.error(request, "Choose Team Lead or Team Member.")
            return redirect("admin_usermanagement")
        date_value = request.POST.get("joining_date", "")
        if date_value:
            try:
                datetime.strptime(date_value, "%Y-%m-%d")
            except ValueError:
                messages.error(request, "Enter a valid joining date.")
                return redirect("admin_usermanagement")
        user_id = request.POST.get("id")  # for edit (None for new user)
        name = request.POST.get("name")
        email = request.POST.get("email")
        phone = request.POST.get("phone")
        department_id = request.POST.get("department")
        job_Position = request.POST.get("job_Position")
        designation = request.POST.get("designation")
        work_location = _retain_work_location("", request.POST.get("work_location"))
        username = request.POST.get("username")
        password = request.POST.get("password")
        status = request.POST.get("status")
        image = request.FILES.get("profile_image")
        joining_date = request.POST.get("joining_date")

        designation = (designation or "").strip()
        if not _valid_department_designation(department_id, designation):
            messages.error(request, "Choose a designation belonging to the selected department.")
            return redirect("admin_usermanagement")

        branch = None
        branch_value = (request.POST.get("branch") or "").strip()
        if branch_value:
            branch = Branch.objects.filter(pk=branch_value, is_active=True).first() if branch_value.isdigit() else None
            if branch is None:
                messages.error(request, "Choose a valid active branch.")
                return redirect("admin_usermanagement")
        elif not user_id:
            messages.error(request, "Please select a branch.")
            return redirect("admin_usermanagement")

        # Foreign key fetch
        department = Department.objects.get(id=department_id) if department_id else None

        # Helper for uniqueness validation
        def check_unique(field_name, value):
            qs = User.objects.filter(**{field_name: value})
            if user_id:
                qs = qs.exclude(id=user_id)
            return qs.exists()

        # ========== EDIT EXISTING USER ==========
        if user_id:
            user = get_object_or_404(managed_users, id=user_id)

            # Uniqueness checks

            if check_unique("username", username):
                messages.error(request, "⚠️ Username already exists for another user.")
                return redirect("admin_usermanagement")
            if check_unique("email", email):
                messages.error(request, "⚠️ Email already exists for another user.")
                return redirect("admin_usermanagement")

            # Update details
            user.name = name
            user.email = email
            user.phone = phone
            user.department = department
            user.job_Position = job_Position
            user.designation = designation
            user.work_location = _retain_work_location(user.work_location, work_location)
            user.username = username
            user.status = status

            if password:
                user.password = make_password(password)
            if image:
                user.profile_image = image
            if joining_date:
                try:
                    user.joining_date = datetime.strptime(joining_date, "%Y-%m-%d").date()
                except ValueError:
                    messages.error(request, "❌ Invalid date format! Use YYYY-MM-DD.")
                    return redirect("admin_usermanagement")

            try:
                user.save()
                messages.success(request, "✅ User updated successfully!")
            except IntegrityError as e:
                messages.error(request, f"⚠️ Cannot update user. Unique field conflict ({str(e)})")
                return redirect("admin_usermanagement")


        # ========== CREATE NEW USER ==========
        else:

            if not department:
                messages.error(request, "Please select a department.")
                return redirect("admin_usermanagement")

            # Check username and email before creating
            if check_unique("username", username):
                messages.error(
                    request,
                    "⚠️ Username already exists. Please choose another one."
                )
                return redirect("admin_usermanagement")

            if check_unique("email", email):
                messages.error(
                    request,
                    "⚠️ Email already exists. Please choose another one."
                )
                return redirect("admin_usermanagement")

            try:
                with transaction.atomic():

                    generated_employee_id = _generate_department_employee_id(
                        department.pk
                    )

                    User.objects.create(
                        name=name,
                        employee_id=generated_employee_id,
                        email=email,
                        phone=phone,
                        department=department,
                        job_Position=job_Position,
                        designation=designation,
                        work_location=work_location,
                        branch=branch,
                        username=username,
                        password=make_password(password) if password else "",
                        status=status,
                        profile_image=image,
                        joining_date=datetime.strptime(
                            joining_date, "%Y-%m-%d"
                        ).date() if joining_date else None,
                    )

                messages.success(request, "✅ User created successfully!")

            except ValueError as error:
                messages.error(request, str(error))
                return redirect("admin_usermanagement")

            except IntegrityError:
                messages.error(
                    request,
                    "⚠️ Employee ID, username or email is already in use."
                )
                return redirect("admin_usermanagement")

    # =======================================================
    # ===============   GET REQUEST (FILTERS)   =============
    # =======================================================

    search = request.GET.get("search", "").strip()
    department_filter = request.GET.get("department", "")
    position_filter = request.GET.get("position", "")

    if search:
        users = users.filter(
            Q(name__icontains=search) |
            Q(email__icontains=search) |
            Q(employee_id__icontains=search)
        )

    if department_filter:
        users = users.filter(department__name=department_filter)

    if position_filter:
        users = users.filter(job_Position=position_filter)

    branch_filter = request.GET.get("branch", "")
    if branch_filter.isdigit():
        users = users.filter(branch_id=int(branch_filter))
    elif branch_filter == "none":
        users = users.filter(branch__isnull=True)

    context = {
        "users": users,
        "departments": departments,
        "job_positions": job_positions,
        "designation_options": _department_designation_options(),
        "branches": Branch.objects.order_by("-is_head_office", "name"),
    }
    return render(request, "admin_panel/admin_usermanagement.html", context)



from django.views.decorators.http import require_POST, require_http_methods



@never_cache
@require_POST
def edit_user(request):
    from django.http import HttpResponseForbidden, JsonResponse

    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    def finish(message, ok=False, status=400):
        if is_ajax:
            payload = {"ok": ok, "message": message}
            if ok:
                payload["id"] = user.pk
            return JsonResponse(payload, status=200 if ok else status)
        if ok:
            messages.success(request, message)
        else:
            messages.error(request, message)
        return redirect("admin_usermanagement")
    managed_users = _admin_managed_users(request)
    if managed_users is None:
        if is_ajax:
            return JsonResponse({"ok": False, "message": "Admin access required."}, status=403)
        return HttpResponseForbidden("Admin access required.")

    if request.method == "POST":
        if request.POST.get("edit_job_position", "") not in {"Team Lead", "Team Member"}:
            return finish("Choose Team Lead or Team Member.")
        date_value = request.POST.get("edit_joining_date", "")
        if date_value:
            try:
                datetime.strptime(date_value, "%Y-%m-%d")
            except ValueError:
                return finish("Enter a valid joining date.")
        user_id = request.POST.get("id")
        user = get_object_or_404(managed_users, id=user_id)

        # Get form values
        # Preserve the existing Employee ID during edit
        employee_id = user.employee_id
        username = request.POST.get("edit_username")
        email = request.POST.get("edit_email")
        name = request.POST.get("edit_name")
        phone = request.POST.get("edit_phone")
        job_position = request.POST.get("edit_job_position")
        designation = request.POST.get("edit_designation")
        work_location = request.POST.get("edit_work_location")
        status = request.POST.get("edit_status")
        password = request.POST.get("edit_password")
        joining_date = request.POST.get("edit_joining_date")
        dept_id = request.POST.get("edit_department")

        designation = (designation or "").strip()
        if not _valid_department_designation(dept_id, designation):
            return finish("Choose a designation belonging to the selected department.")

        # Branch: keep the saved branch if the field is missing (stale page) or unchanged.
        new_branch = user.branch
        if "edit_branch" in request.POST:
            branch_value = (request.POST.get("edit_branch") or "").strip()
            if not branch_value:
                new_branch = None
            elif not branch_value.isdigit():
                return finish("Choose a valid branch.")
            elif str(user.branch_id or "") != branch_value:
                new_branch = Branch.objects.filter(pk=branch_value, is_active=True).first()
                if new_branch is None:
                    return finish("Choose a valid active branch.")

        # ========== Check uniqueness before saving ==========

        if User.objects.filter(username=username).exclude(id=user.id).exists():
            return finish("⚠️ Username already exists for another user.")

        if User.objects.filter(email=email).exclude(id=user.id).exists():
            return finish("⚠️ Email already exists for another user.")

        # ========== Update fields ==========
        user.employee_id = employee_id
        user.username = username
        user.email = email
        user.name = name
        user.phone = phone
        user.job_Position = job_position
        user.designation = designation
        user.work_location = _retain_work_location(user.work_location, work_location)
        user.status = status
        user.branch = new_branch

        if password:
            user.password = make_password(password)


        # Department
        try:
            user.department = Department.objects.get(id=dept_id) if dept_id else None
        except (Department.DoesNotExist, ValueError, TypeError):
            return finish("Choose a valid department.")

        # Joining Date
        if joining_date:
            try:
                user.joining_date = datetime.strptime(joining_date, "%Y-%m-%d").date()
            except ValueError:
                return finish("❌ Invalid date format! Use YYYY-MM-DD.")

        # Profile Image
        if request.FILES.get("edit_profile_upload"):
            user.profile_image = request.FILES["edit_profile_upload"]

        # ========== Save with try-except ==========
        try:
            user.save()

        except IntegrityError as e:
            return finish("Cannot update user: employee ID, username or email is already in use.")

        return finish("User updated successfully!", ok=True)

    return redirect("admin_usermanagement")



@never_cache
@require_http_methods(["DELETE"])
def delete_user(request, id):
    managed_users = _admin_managed_users(request)
    if managed_users is None:
        return JsonResponse({"ok": False, "message": "Admin access required."}, status=403)

    user = get_object_or_404(managed_users, id=id)
    user.delete()
    return JsonResponse({"ok": True, "message": "Employee deleted successfully."})


from datetime import datetime, timedelta
from urllib.parse import urlsplit
from django.http import JsonResponse
from django.db import transaction
from django.db.models import Q
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_time
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from .models import GoogleMeeting, Department, User


from urllib.parse import urlencode
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_http_methods
from .models import AdminNotepad, User as MonitoringUser


def _admin_notepad_owner(request):
    auth_user = request.user

    if auth_user.is_authenticated and auth_user.is_active and auth_user.is_superuser:
        return {"auth_owner": auth_user}

    position = str(request.session.get("position", "")).strip().lower()
    if position not in {"management", "admin"}:
        return None

    user_id = request.session.get("user_id")
    if not user_id:
        return None

    user = MonitoringUser.objects.filter(
        pk=user_id,
        job_Position__in=["Management", "Admin"],
        status__iexact="active",
    ).first()

    if user is None:
        return None

    return {"management_owner": user}

@never_cache
@require_http_methods(["GET", "POST"])
def admin_notepad(request):
    owner = _admin_notepad_owner(request)
    if owner is None:
        return redirect("login_view")
    owned = AdminNotepad.objects.filter(**owner)
    params = request.POST if request.method == "POST" else request.GET
    query = params.get("q", "").strip()[:200]
    sort = params.get("sort", "updated")
    orderings = {"updated": ("-updated_at", "-id"), "created": ("-created_at", "-id"), "title": ("title", "id")}
    if sort not in orderings:
        sort = "updated"
    notes = owned
    if query:
        notes = notes.filter(Q(title__icontains=query) | Q(content__icontains=query))
    page_obj = Paginator(notes.order_by(*orderings[sort]), 4).get_page(params.get("page"))
    selected_id = request.POST.get("note_id") if request.method == "POST" else None
    note = None
    if selected_id:
        try:
            selected_id = int(selected_id)
        except (ValueError, TypeError):
            return HttpResponseBadRequest("Invalid note ID.")
        note = get_object_or_404(owned, pk=selected_id)
    error = ""
    title = note.title if note else ""
    content = (note.content or "") if note else ""
    if request.method == "POST":
        title = request.POST.get("title", "").strip() or "Untitled"
        content = request.POST.get("content", "")
        if len(title) > 255:
            error = "Title must be 255 characters or fewer."
        elif not content.strip():
            error = "Write some content before saving the note."
        else:
            if note:
                note.title, note.content = title, content
                note.save()
                if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse({
                        "ok": True, "id": note.pk, "title": note.title,
                        "content": note.content or "",
                        "updated_at": timezone.localtime(note.updated_at).strftime("%d %b %Y, %I:%M %p"),
                    })
                messages.success(request, "Note updated successfully.")
            else:
                note = AdminNotepad.objects.create(**owner, title=title, content=content)
                messages.success(request, "Note created successfully.")
            return redirect(reverse("admin_notepad") + "?" + urlencode({
                "q": query if selected_id else "", "sort": sort if selected_id else "updated", "page": page_obj.number if selected_id else 1,
            }))
    if error and selected_id and request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": False, "message": error}, status=400)
    response = render(request, "admin_panel/admin_notepad.html", {
        "note": None, "page_obj": page_obj, "query": query, "sort": sort,
        "form_title": title if not selected_id else "", "form_content": content if not selected_id else "", "note_error": error,
        "total_notes": owned.count(),
    })
    if error:
        response.status_code = 400
    return response




@never_cache
@require_http_methods(["DELETE"])
def admin_notepad_delete(request, pk):
    owner = _admin_notepad_owner(request)
    if owner is None:
        return JsonResponse({"ok": False, "message": "Please sign in again."}, status=403)
    note = get_object_or_404(AdminNotepad, pk=pk, **owner)
    note.delete()
    return JsonResponse({"ok": True, "message": "Note deleted successfully."})

# Add imports and helpers to monitoringapp/views.py ONCE.
from pathlib import Path
from types import SimpleNamespace
from django.http import FileResponse, Http404
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib import messages
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_http_methods
from django.urls import reverse
from .models import AdminKnowledge, Knowledge, User as MonitoringUser


def _repository_role_user(request, role):
    if request.session.get("position") != role:
        return None
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    db_role = {"team_lead": "Team Lead", "team_member": "Team Member"}[role]
    return MonitoringUser.objects.filter(pk=user_id, job_Position__iexact=db_role).first()


def _repository_card(resource, source):
    is_admin = source == "admin"
    uploader = (resource.auth_owner or resource.management_owner) if is_admin else resource.user
    label = "Admin" if is_admin else resource.user.job_Position
    file = None
    if resource.file:
        file = SimpleNamespace(
            name=resource.file.name,
            url=reverse("admin_repository_file", args=[resource.pk]) if is_admin else resource.file.url,
        )
    return SimpleNamespace(
        id=resource.pk, card_key=f"{source}-{resource.pk}",
        title=resource.title, description=resource.description or "",
        link=resource.link or "", file=file, created_at=resource.created_at,
        user=uploader, owner_username=uploader.username if uploader else "Admin",
        source_label=label, is_admin_resource=is_admin,
    )


@never_cache
@require_http_methods(["GET"])
def admin_repository_file(request, pk):
    if _admin_notepad_owner(request) is None and _repository_role_user(request, "team_lead") is None:
        raise Http404("Resource not found.")
    resource = get_object_or_404(AdminKnowledge, pk=pk)
    if not resource.file:
        raise Http404("File not found.")
    try:
        stream = resource.file.open("rb")
    except (FileNotFoundError, OSError):
        raise Http404("File not found.")
    return FileResponse(stream, as_attachment=True, filename=Path(resource.file.name).name)

@never_cache
@require_http_methods(["GET", "POST"])
def admin_repository(request):
    owner = _admin_notepad_owner(request)
    if owner is None:
        return redirect("login_view")

    error = ""
    if request.method == "POST":
        title = request.POST.get("title", "").strip()
        description = request.POST.get("description", "").strip()
        link = request.POST.get("link", "").strip()
        file = request.FILES.get("file")

        if not title or len(title) > 255:
            error = "Enter a title with a maximum of 255 characters."
        elif link:
            try:
                URLValidator(schemes=["http", "https"])(link)
                if len(link) > 200:
                    raise ValidationError("Link is too long.")
            except ValidationError:
                error = "Enter a valid HTTP/HTTPS link with a maximum of 200 characters."

        if not error:
            AdminKnowledge.objects.create(
                **owner, title=title, description=description,
                link=link, file=file,
            )
            messages.success(request, "Resource added successfully.")
            return redirect("admin_repository")

    admin_items = AdminKnowledge.objects.select_related("auth_owner", "management_owner")
    team_items = Knowledge.objects.select_related("user", "department").filter(
        user__job_Position__iexact="Team Lead"
    ) | Knowledge.objects.select_related("user", "department").filter(
        user__job_Position__iexact="Team Member"
    )
    knowledge_items = [_repository_card(item, "admin") for item in admin_items]
    knowledge_items += [_repository_card(item, "team") for item in team_items]
    knowledge_items.sort(key=lambda item: (item.created_at, item.card_key), reverse=True)
    return render(request, "admin_panel/admin_repository.html", {
        "knowledge_items": knowledge_items,
        "repository_error": error,
        "form_title": request.POST.get("title", "") if error else "",
        "form_description": request.POST.get("description", "") if error else "",
        "form_link": request.POST.get("link", "") if error else "",
    }, status=400 if error else 200)


@never_cache
@require_http_methods(["DELETE"])
def admin_repository_delete(request, pk):
    if _admin_notepad_owner(request) is None:
        return JsonResponse({"ok": False, "message": "Please sign in again."}, status=403)
    resource = get_object_or_404(AdminKnowledge, pk=pk)
    resource.delete()
    return JsonResponse({"ok": True, "message": "Resource deleted successfully."})



@never_cache
@require_http_methods(["GET", "POST"])
def teamlead_repository(request):
    user = _repository_role_user(request, "team_lead")
    if user is None:
        return redirect("index")

    if request.method == "POST":
        title = request.POST.get("title", "").strip()
        description = request.POST.get("description")
        link = request.POST.get("link")
        file = request.FILES.get("file")

        if not title or len(title) > 255:
            messages.error(request, "Enter a title with a maximum of 255 characters.")
            return redirect("teamlead_repository")
        if user.department_id is None:
            messages.error(request, "Set your department before adding a resource.")
            return redirect("teamlead_repository")
        if link:
            try:
                URLValidator(schemes=["http", "https"])(link)
            except ValidationError:
                messages.error(request, "Enter a valid HTTP/HTTPS link.")
                return redirect("teamlead_repository")
        Knowledge.objects.create(
            department=user.department,
            user=user,
            title=title,
            description=description,
            link=link,
            file=file
        )

        messages.success(request, "Resource added successfully.")
        return redirect("teamlead_repository")

    team_items = Knowledge.objects.filter(department=user.department).select_related("user") if user.department_id else Knowledge.objects.none()
    knowledge_items = [_repository_card(item, "team") for item in team_items]
    knowledge_items += [_repository_card(item, "admin") for item in AdminKnowledge.objects.select_related("auth_owner", "management_owner")]
    knowledge_items.sort(key=lambda item: (item.created_at, item.card_key), reverse=True)

    response = render(request, "team_lead/teamlead_repository.html", {"knowledge_items": knowledge_items, "user": user})
    
    # Extra cache protection
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    
    return response

# @never_cache
# @require_POST
# def teamlead_repository_delete(request, pk):
#     user = _repository_role_user(request, "team_lead")
#     if user is None:
#         return redirect("index")
#     resource = get_object_or_404(Knowledge, pk=pk, department=user.department)
#     resource.delete()
#     messages.success(request, "Resource deleted successfully.")
#     return redirect("teamlead_repository")

@never_cache
@require_http_methods(["DELETE"])
def teamlead_repository_delete(request, pk):
    user = _repository_role_user(request, "team_lead")
    if user is None:
        return JsonResponse({"ok": False, "message": "Please sign in again."}, status=403)
    resource = get_object_or_404(Knowledge, pk=pk, department=user.department)
    resource.delete()
    return JsonResponse({"ok": True, "message": "Resource deleted successfully."})


@never_cache
def teammember_repository(request):
    user = _repository_role_user(request, "team_member")
    if user is None:
        return redirect("index")

    department = user.department if hasattr(user, "department") and user.department else Department.objects.first()

    if request.method == "POST":
        title = request.POST.get("title")
        description = request.POST.get("description")
        link = request.POST.get("link")
        file = request.FILES.get("file")

        if not (title or "").strip():
            messages.error(request, "Please enter a resource title.")
            return redirect("teammember_repository")

        # ✅ Make sure department is not None before saving
        if not department:
            messages.error(request, "No department found for this user or in database.")
            return redirect("teammember_repository")

        Knowledge.objects.create(
            department=department,
            user=user,
            title=title,
            description=description,
            link=link,
            file=file
        )

        messages.success(request, "Resource added successfully.")
        return redirect("teammember_repository")

    # ✅ Fetch repository items department-wise
    knowledge_items = Knowledge.objects.filter(department=department).order_by("-created_at")

    return render(request, "team_member/teammember_repository.html", {
        "knowledge_items": knowledge_items
    })

# @require_POST
# @never_cache
# def teammember_repository_delete(request, pk):
#     user = _repository_role_user(request, "team_member")
#     if user is None:
#         return redirect("index")

#     department = user.department if hasattr(user, "department") and user.department else Department.objects.first()
#     resource = get_object_or_404(Knowledge, id=pk, department=department)

#     # Delete only after the confirmation form submits.
#     resource.delete()
#     messages.success(request, "Resource deleted successfully.")
#     return redirect("teammember_repository")

@never_cache
@require_http_methods(["DELETE"])
def teammember_repository_delete(request, pk):
    user = _repository_role_user(request, "team_member")
    if user is None:
        return JsonResponse({"ok": False, "message": "Please sign in again."}, status=403)

    department = user.department if hasattr(user, "department") and user.department else Department.objects.first()
    resource = get_object_or_404(Knowledge, id=pk, department=department)
    resource.delete()
    return JsonResponse({"ok": True, "message": "Resource deleted successfully."})

from chat.models import Conversation
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from .models import User, Group, GroupMember, GroupMessage





def _admin_chat_user(request):
    position = (
        str(request.session.get("position", ""))
        .strip()
        .lower()
        .replace(" ", "_")
    )

    if position not in {"management", "admin"}:
        return None

    user_id = request.session.get("user_id")
    if not user_id:
        return None

    # Accept both existing database role values:
    # "Management" and "Admin".
    return User.objects.filter(
        pk=user_id,
        job_Position__in=["Management", "Admin"],
    ).first()


@never_cache
@require_http_methods(["GET", "POST"])
def admin_chat(request):
    current_user = _admin_chat_user(request)
    if current_user is None:
        return redirect("index")

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "create_group":
            return _member_chat_create_group(
                request,
                current_user,
                group_view_name="admin_group_chat",
            )

        return _member_chat_error("Invalid action.")

    context = _member_chat_context(current_user)
    context["user_role"] = "management"

    return render(
        request,
        "admin_panel/admin_chat.html",
        context,
    )


@never_cache
@require_http_methods(["GET", "POST"])
def admin_chat_room(request, user_id):
    from .member_chat_actions import chat_action

    current_user = _admin_chat_user(request)
    if current_user is None:
        return redirect("index")

    other_user = get_object_or_404(
        User,
        pk=user_id,
    )

    if current_user.pk == other_user.pk:
        return redirect("admin_chat")

    # Preserve existing conversations in either user ordering.
    room = (
        Conversation.objects.filter(
            Q(user1=current_user, user2=other_user)
            | Q(user1=other_user, user2=current_user)
        )
        .order_by("pk")
        .first()
    )

    if room is None:
        first, second = sorted(
            [current_user, other_user],
            key=lambda person: person.pk,
        )

        room, _ = Conversation.objects.get_or_create(
            user1=first,
            user2=second,
        )

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "create_group":
            return _member_chat_create_group(
                request,
                current_user,
                group_view_name="admin_group_chat",
            )

        return chat_action(
            request,
            current_user,
            room,
            group=False,
        )

    messages_qs = (
        room.messages
        .exclude(hidden_for=current_user)
        .select_related("sender")
        .order_by("created_at", "pk")
    )

    # Used by the chat UI to reconcile messages without refreshing.
    if request.GET.get("messages") == "1":
        return JsonResponse({
            "ok": True,
            "items": [
                _member_chat_payload(message)
                for message in messages_qs
            ],
        })

    context = _member_chat_context(current_user)

    context.update({
        "user_role": "management",
        "room": room,
        "other_user": other_user,
        "messages": messages_qs,
    })

    return render(
        request,
        "admin_panel/admin_chat_room.html",
        context,
    )


@never_cache
@require_http_methods(["GET", "POST"])
def admin_group_chat(request, group_id):
    import logging

    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer

    from .chat_receipts import broadcast_chat_activity    
    from .member_chat_actions import chat_action

    current_user = _admin_chat_user(request)
    if current_user is None:
        return redirect("index")
    group = get_object_or_404(Group, pk=group_id)

    membership = get_object_or_404(
        GroupMember,
        group=group,
        user=current_user,
    )

    can_manage = (
        group.created_by_id == current_user.pk
        or membership.role == "admin"
    )

    def member_state():
        current_membership = GroupMember.objects.filter(
            group=group,
            user=current_user,
        ).first()

        permitted = bool(
            current_membership
            and (
                group.created_by_id == current_user.pk
                or current_membership.role == "admin"
            )
        )

        entries = list(
            GroupMember.objects.filter(group=group)
            .select_related("user")
            .order_by("user__name", "pk")
        )

        available_users = []

        if permitted:
            available_users = [
                {
                    "id": person.pk,
                    "name": person.name,
                }
                for person in User.objects.exclude(
                    group_memberships__group=group
                ).order_by("name", "pk")
            ]

        return {
            "ok": True,
            "can_manage": permitted,
            "count": len(entries),
            "members": [
                {
                    "id": entry.user_id,
                    "name": entry.user.name,
                    "role": entry.role,
                    "is_creator": (
                        entry.user_id == group.created_by_id
                    ),
                    "is_self": (
                        entry.user_id == current_user.pk
                    ),
                    "profile": (
                        entry.user.profile_image.url
                        if entry.user.profile_image
                        else None
                    ),
                }
                for entry in entries
            ],
            "all_users": available_users,
        }

    def notify_members():
        layer = get_channel_layer()

        if layer:
            try:
                async_to_sync(layer.group_send)(
                    f"group_{group.pk}",
                    {"type": "chat_change"},
                )
            except Exception:
                logging.getLogger(__name__).exception(
                    "Group membership update delivery failed."
                )

        async_to_sync(broadcast_chat_activity)(
            True,
            group.pk,
        )

    if request.method == "POST":
        action = request.POST.get("action", "")

        if action == "create_group":
            return _member_chat_create_group(
                request,
                current_user,
                group_view_name="admin_group_chat",
            )

        if action in {
            "edit_message",
            "delete_for_me",
            "delete_for_everyone",
            "clear_chat",
        }:
            return chat_action(
                request,
                current_user,
                group,
                group=True,
            )

        if action not in {
            "add_member",
            "remove_member",
            "make_admin",
            "remove_admin",
        }:
            return _member_chat_error("Invalid action.")

        if not can_manage:
            return _member_chat_error(
                "Only the group creator or an admin "
                "can manage members.",
                403,
            )

        try:
            target_id = int(
                request.POST.get("user_id", "")
            )
        except (ValueError, TypeError):
            return _member_chat_error(
                "Select a valid member."
            )

        with transaction.atomic():
            # Serialize membership changes for this group.
            locked_group = (
                Group.objects.select_for_update()
                .get(pk=group.pk)
            )

            membership = get_object_or_404(
                GroupMember,
                group=group,
                user=current_user,
            )

            if (
                locked_group.created_by_id != current_user.pk
                and membership.role != "admin"
            ):
                return _member_chat_error(
                    "You no longer have permission "
                    "to manage this group.",
                    403,
                )

            if action == "add_member":
                target_user = get_object_or_404(
                    User,
                    pk=target_id,
                )

                _, created = (
                    GroupMember.objects.get_or_create(
                        group=group,
                        user=target_user,
                    )
                )

                notice = (
                    f"{target_user.name} added to the group."
                    if created
                    else f"{target_user.name} is already a member."
                )

            else:
                target = get_object_or_404(
                    GroupMember.objects.select_related("user"),
                    group=group,
                    user_id=target_id,
                )

                if target_id == locked_group.created_by_id:
                    return _member_chat_error(
                        "The group creator cannot be "
                        "removed or demoted."
                    )

                if target_id == current_user.pk:
                    return _member_chat_error(
                        "You cannot remove yourself or "
                        "change your own admin role here."
                    )

                if action == "remove_member":
                    member_count = (
                        GroupMember.objects.filter(
                            group=group
                        ).count()
                    )

                    if member_count <= 2:
                        return _member_chat_error(
                            "Keep at least two people "
                            "in the group."
                        )

                    name = target.user.name
                    target.delete()

                    notice = (
                        f"{name} removed from the group."
                    )

                else:
                    target.role = (
                        "admin"
                        if action == "make_admin"
                        else "member"
                    )

                    target.save(update_fields=["role"])

                    notice = (
                        f"{target.user.name} is now an admin."
                        if action == "make_admin"
                        else (
                            "Admin access removed for "
                            f"{target.user.name}."
                        )
                    )

            transaction.on_commit(notify_members)

        return JsonResponse({
            **member_state(),
            "message": notice,
        })

    if request.GET.get("members") == "1":
        return JsonResponse(member_state())

    messages_qs = (
        GroupMessage.objects.filter(group=group)
        .exclude(hidden_for=current_user)
        .select_related("sender")
        .order_by("timestamp", "pk")
    )

    if request.GET.get("messages") == "1":
        return JsonResponse({
            "ok": True,
            "items": [
                _member_chat_payload(message, True)
                for message in messages_qs
            ],
        })

    context = _member_chat_context(current_user)

    context.update({
        "user_role": "management",
        "group": group,
        "messages": messages_qs,
        "members": (
            GroupMember.objects.filter(group=group)
            .select_related("user")
            .order_by("user__name", "pk")
        ),
        "all_users": (
            User.objects.exclude(
                group_memberships__group=group
            ).order_by("name", "pk")
        ),
        "can_manage_group": can_manage,
    })

    return render(
        request,
        "admin_panel/admin_group_chat.html",
        context,
    )



def add_contact(request):
    if request.method == "POST":
        name = request.POST.get("name")
        phone = request.POST.get("phone")

        # prevent duplicate phone numbers
        if ExtraContact.objects.filter(phone=phone).exists():
            messages.error(request, "Contact with this phone already exists!")
        else:
            ExtraContact.objects.create(name=name, phone=phone)
            messages.success(request, "Contact added successfully!")

        return redirect("admin_chat")  # back to chat page

    return redirect("admin_chat")

from .models import AdminNotification
from django.http import JsonResponse
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST
from django.shortcuts import redirect, get_object_or_404, render


def _admin_notification_owned(request):
    owner = _admin_notepad_owner(request)
    if owner is None:
        return None
    _process_admin_reminders(owner)
    return AdminNotification.objects.filter(**owner)

def _create_admin_notification(owner, *, kind, title, message="", url="", event_key=None):
    """Call after a successful Admin operation; owner comes from _admin_notepad_owner.
    A stable event_key avoids duplicates on repeated processing.
    """
    if owner is None:
        return None
    values = dict(owner, kind=kind, title=title, message=message, url=url)
    if event_key:
        owner_id = next(iter(owner.values())).pk
        key = f"admin:{next(iter(owner))}:{owner_id}:{event_key}"
        if len(key) > 180:
            raise ValueError("Notification event key is too long.")
        return AdminNotification.objects.get_or_create(event_key=key, defaults=values)[0]
    return AdminNotification.objects.create(**values)


def _admin_notification_count(owned):
    return owned.filter(is_read=False, is_archived=False).count()


@never_cache
@require_GET
def admin_notifications(request):
    owned = _admin_notification_owned(request)
    if owned is None:
        if request.GET.get("format") == "json":
            return JsonResponse({"ok": False, "message": "Please sign in again."}, status=403)
        return redirect("login_view")
    context = {"items": owned.order_by("-created_at", "-id"), "unread_count": _admin_notification_count(owned)}
    if request.GET.get("format") == "json":
        data = {"ok": True, "unread_count": context["unread_count"]}
        if request.GET.get("counts") != "1":
            data["html"] = render_to_string("admin_panel/admin_notifications.html", context, request=request)
        return JsonResponse(data)
    return render(request, "admin_panel/admin_notifications.html", context)


@never_cache
@require_POST
def admin_notifications_read_all(request):
    owned = _admin_notification_owned(request)
    if owned is None:
        return JsonResponse({"ok": False, "message": "Admin access denied."}, status=403)
    owned.filter(is_read=False, is_archived=False).update(is_read=True)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": True, "message": "All notifications marked as read.", "unread_count": _admin_notification_count(owned)})
    return redirect("admin_notifications")


@never_cache
@require_POST
def admin_notification_open(request, notification_id):
    owned = _admin_notification_owned(request)
    if owned is None:
        return JsonResponse({"ok": False, "message": "Admin access denied."}, status=403)
    item = get_object_or_404(owned, pk=notification_id)
    action = request.POST.get("action", "open")
    changes = {"mark_read": {"is_read": True}, "mark_unread": {"is_read": False}, "archive": {"is_archived": True}, "restore": {"is_archived": False}, "open": {"is_read": True}}
    if action not in changes:
        return JsonResponse({"ok": False, "message": "Invalid notification action."}, status=400)
    owned.filter(pk=item.pk).update(**changes[action])
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": True, "message": "Notification updated.", "unread_count": _admin_notification_count(owned)})
    return redirect("admin_notifications")

import calendar
from datetime import date, datetime, time
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from .models import AdminReminder, AdminNotification


def _process_admin_reminders(owner=None):
    import logging

    from monitoringapp.components.windows_push.delivery import (
        send_windows_push,
    )
    from monitoringapp.master_chat_identity import master_chat_user

    push_logger = logging.getLogger(__name__)
    now = timezone.now()

    due = AdminReminder.objects.filter(
        is_completed=False,
        notified_at__isnull=True,
        remind_at__lte=now,
    )

    if owner is not None:
        due = due.filter(**owner)

    created = 0

    for reminder_id in due.values_list("pk", flat=True).iterator():
        with transaction.atomic():
            reminder = (
                AdminReminder.objects
                .select_for_update(of=("self",))
                .select_related("management_owner", "auth_owner")
                .filter(
                    pk=reminder_id,
                    is_completed=False,
                    notified_at__isnull=True,
                    remind_at__lte=now,
                )
                .first()
            )

            if reminder is None:
                continue

            if reminder.management_owner_id:
                notification_owner = {
                    "management_owner_id": reminder.management_owner_id
                }
                push_recipient = reminder.management_owner
                portal = "management"
                push_url = "/admin-panel/reminders/"

            elif reminder.auth_owner_id:
                notification_owner = {
                    "auth_owner_id": reminder.auth_owner_id
                }
                push_recipient = master_chat_user(
                    reminder.auth_owner,
                    create=False,
                )
                portal = "master_admin"
                push_url = "/master-admin/reminders/"

            else:
                push_logger.error(
                    "Reminder %s has no notification owner.",
                    reminder.pk,
                )
                continue

            event = timezone.localtime(
                reminder.event_at
            ).strftime("%d %b %Y, %I:%M %p")

            message = (
                f"Event: {event}\n{reminder.description}"
            ).strip()

            notification, added = AdminNotification.objects.get_or_create(
                event_key=(
                    f"admin-reminder:{reminder.pk}:"
                    f"{reminder.schedule_version}"
                ),
                defaults={
                    **notification_owner,
                    "kind": "reminder",
                    "title": reminder.title,
                    "message": message,
                    "url": push_url,
                },
            )

            reminder.notification = notification
            reminder.notified_at = now
            reminder.save(
                update_fields=[
                    "notification",
                    "notified_at",
                    "updated_at",
                ]
            )

            created += int(added)

            if push_recipient is None:
                push_logger.error(
                    "No mapped push recipient for reminder %s.",
                    reminder.pk,
                )
                continue

            push_tag = (
                f"cybexel-reminder-{portal}-"
                f"{reminder.pk}-v{reminder.schedule_version}"
            )

            def deliver_push(
                recipient=push_recipient,
                target_portal=portal,
                title=reminder.title,
                body=message,
                url=push_url,
                tag=push_tag,
                reminder_pk=reminder.pk,
            ):
                try:
                    result = send_windows_push(
                        recipient=recipient,
                        portal=target_portal,
                        title=title,
                        message=body,
                        url=url,
                        tag=tag,
                    )

                    if result["sent"] == 0:
                        push_logger.warning(
                            "Reminder %s push had no successful "
                            "deliveries: %s",
                            reminder_pk,
                            result,
                        )

                except Exception:
                    push_logger.exception(
                        "Windows Push failed for reminder %s.",
                        reminder_pk,
                    )

            transaction.on_commit(deliver_push)

    return created


def _admin_reminder_item(reminder):
    event = timezone.localtime(reminder.event_at)
    remind = timezone.localtime(reminder.remind_at)
    return {"id": reminder.pk, "title": reminder.title, "description": reminder.description,
            "date": event.strftime("%Y-%m-%d"), "event_at": event.strftime("%Y-%m-%dT%H:%M"),
            "remind_at": remind.strftime("%Y-%m-%dT%H:%M"), "is_completed": reminder.is_completed}


def _admin_reminder_time(value):
    try:
        parsed = parse_datetime(value or "")
        if parsed and timezone.is_naive(parsed):
            parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
        return parsed
    except (TypeError, ValueError, OverflowError):
        return None


@never_cache
@require_http_methods(["GET", "POST"])
def admin_reminders(request):
    owner = _admin_notepad_owner(request)
    ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    if owner is None:
        if ajax or request.GET.get("format") == "json":
            return JsonResponse({"ok": False, "message": "Admin access required."}, status=403)
        return redirect("login_view")
    reminders = AdminReminder.objects.filter(**owner)

    def failure(message, status=400):
        if ajax:
            return JsonResponse({"ok": False, "message": message}, status=status)
        messages.error(request, message)
        return redirect("admin_reminders")

    def success(message, reminder=None, deleted_id=None):
        if ajax:
            return JsonResponse({"ok": True, "message": message, "id": reminder.pk if reminder else deleted_id,
                                 "item": _admin_reminder_item(reminder) if reminder else None,
                                 "is_completed": reminder.is_completed if reminder else None})
        messages.success(request, message)
        return redirect("admin_reminders")

    if request.method == "POST":
        action = request.POST.get("action", "")
        if action not in {"create", "update", "complete", "reopen"}:
            return failure("Invalid reminder action.")
        with transaction.atomic():
            reminder = None
            if action != "create":
                try:
                    reminder_id = int(request.POST.get("reminder_id", ""))
                except (TypeError, ValueError):
                    return failure("Invalid reminder ID.")
                reminder = reminders.select_for_update().filter(pk=reminder_id).first()
                if reminder is None:
                    return failure("Reminder not found.", 404)
            if action in {"complete", "reopen"}:
                reminder.is_completed = action == "complete"
                reminder.save(update_fields=["is_completed", "updated_at"])
                if reminder.notification_id and reminder.is_completed:
                    AdminNotification.objects.filter(pk=reminder.notification_id, **owner).update(is_read=True)
                # Reopening keeps an already-delivered alert delivered; reschedule to get a new alert.
                return success("Reminder completed." if reminder.is_completed else "Reminder reopened.", reminder)
            title = request.POST.get("title", "").strip()
            description = request.POST.get("description", "").strip()
            event_at = _admin_reminder_time(request.POST.get("event_at"))
            remind_at = _admin_reminder_time(request.POST.get("remind_at"))
            if not title or len(title) > 180:
                return failure("Enter a title with a maximum of 180 characters.")
            if event_at is None or remind_at is None:
                return failure("Enter valid event and reminder dates and times.")
            if remind_at > event_at:
                return failure("Reminder must be on or before the event.")
            changed = reminder is None or reminder.event_at != event_at or reminder.remind_at != remind_at
            if changed and remind_at <= timezone.now():
                return failure("Choose a future reminder time.")
            if reminder is None:
                reminder = AdminReminder(**owner)
            elif changed:
                if reminder.notification_id:
                    AdminNotification.objects.filter(pk=reminder.notification_id, **owner).update(is_archived=True)
                reminder.schedule_version += 1
            if changed:
                reminder.notified_at = None
                reminder.notification = None
                reminder.is_completed = False
            reminder.title, reminder.description = title, description
            reminder.event_at, reminder.remind_at = event_at, remind_at
            reminder.save()
            return success("Reminder created." if action == "create" else "Reminder updated.", reminder)

    _process_admin_reminders(owner)
    today = timezone.localdate()
    try:
        selected = date.fromisoformat(request.GET.get("month", today.strftime("%Y-%m")) + "-01")
        next_month = selected.replace(year=selected.year + 1, month=1) if selected.month == 12 else selected.replace(month=selected.month + 1)
    except (TypeError, ValueError):
        selected = today.replace(day=1)
        next_month = selected.replace(year=selected.year + 1, month=1) if selected.month == 12 else selected.replace(month=selected.month + 1)
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(selected, time.min), tz)
    end = timezone.make_aware(datetime.combine(next_month, time.min), tz)
    monthly = reminders.filter(event_at__gte=start, event_at__lt=end).order_by("event_at", "id")
    context = {"selected_month": selected.strftime("%Y-%m"), "month_label": selected.strftime("%B %Y"),
               "calendar_weeks": calendar.Calendar(firstweekday=0).monthdayscalendar(selected.year, selected.month),
               "calendar_items": [_admin_reminder_item(r) for r in monthly], "today": today.isoformat(), "reminders": monthly}
    if request.GET.get("format") == "json":
        return JsonResponse({"ok": True, "items": context["calendar_items"], "selected_month": context["selected_month"],
                             "month_label": context["month_label"], "calendar_weeks": context["calendar_weeks"], "today": context["today"]})
    return render(request, "admin_panel/admin_reminders.html", context)

@never_cache
@require_http_methods(["DELETE"])
def admin_reminder_delete(request, pk):
    owner = _admin_notepad_owner(request)

    if owner is None:
        return JsonResponse({
            "ok": False,
            "message": "Please sign in again."
        }, status=403)

    with transaction.atomic():
        reminder = AdminReminder.objects.select_for_update().filter(
            pk=pk, **owner
        ).first()

        if reminder is None:
            return JsonResponse({
                "ok": False,
                "message": "Reminder not found."
            }, status=404)

        if reminder.notification_id:
            AdminNotification.objects.filter(
                pk=reminder.notification_id,
                **owner
            ).update(is_archived=True)

        reminder.delete()

    return JsonResponse({
        "ok": True,
        "message": "Reminder deleted."
    })


@never_cache
def login_view(request):
    # Already logged in → redirect
    if request.session.get("user_id") and request.session.get("position"):
        position = request.session["position"]
        if position == "team_lead":
            return redirect("teamlead_dashboard")
        elif str(position).strip().lower().replace(" ", "_") in {"accounts", "accounts_team"}:
            return redirect("accounts_dashboard")
        elif str(position).strip().lower().replace(" ", "_") in {"hr", "hr_team"}:   # ← ADD
            return redirect("hr_dashboard")   
        elif position in {"management", "admin"}:
            return redirect("admin_dashboard")
        else:
            return redirect("teammember_dashboard")

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "").strip()

        # Fetch user from DB
        try:
            user = User.objects.get(username=username)
        except User.DoesNotExist:
            messages.error(request, "Invalid username or password")
            return render(request, "user_login.html")

        # Check hashed password
        if not check_password(password, user.password):
            messages.error(request, "Invalid username or password")
            return render(request, "user_login.html")

        # ✅ Update user status and last login time (normalize status explicitly)
        now = timezone.now()
        user.status = "active"                # canonical value (no spaces, lowercase)
        user.last_login_time = now
        user.last_activity = now

        # if model happens to have is_active (boolean), keep it in sync
        if hasattr(user, "is_active"):
            try:
                setattr(user, "is_active", True)
            except Exception:
                pass

        user.save()

        # Normalize DB position
        db_position = user.job_Position.strip().lower().replace(" ", "_")

        # Save session
        request.session["user_id"] = user.id
        request.session["position"] = db_position
        request.session["login_time"] = str(now)

        # Redirect based on DB position only
        if db_position == "team_lead":
            return redirect("teamlead_dashboard")
        elif db_position in {"accounts", "accounts_team"}:
            return redirect("accounts_dashboard")
        elif db_position in {"hr", "hr_team"}:                                        # ← ADD
            return redirect("hr_dashboard") 
        elif db_position in {"management", "admin"}:
            return redirect("admin_dashboard")
        else:
            return redirect("teammember_dashboard")

    return render(request, "user_login.html")



def get_logged_in_user_api(request):
    user_id = request.session.get("user_id")
    if not user_id:
        return JsonResponse({"name": None, "profile_image_url": None})
    user = User.objects.filter(id=user_id).first()
    if user is None:
        return JsonResponse({"name": None, "profile_image_url": None})
    return JsonResponse({
        "name": user.name,
        "username": user.username,
        "job_position": user.job_Position,
        "profile_image_url": user.profile_image.url if user.profile_image else None,
    })



@never_cache
def teamlead_edit_member(request):

    # -----------------------------------------
    # TEAM LEAD ACCESS CHECK
    # -----------------------------------------
    if (
        not request.session.get("user_id")
        or request.session.get("position") != "team_lead"
    ):
        return redirect("index")

    try:
        team_lead = User.objects.get(
            id=request.session["user_id"]
        )
    except User.DoesNotExist:
        request.session.flush()
        return redirect("index")


    # -----------------------------------------
    # ONLY POST ALLOWED
    # -----------------------------------------
    if request.method != "POST":
        return redirect("teamlead_dashboard")


    member_id = request.POST.get("id")

    if not member_id:
        messages.error(request, "Member ID is missing.")
        return redirect("teamlead_dashboard")


    # -----------------------------------------
    # SECURITY:
    # ONLY TEAM MEMBERS FROM TL'S DEPARTMENT
    # -----------------------------------------
    user = get_object_or_404(
        User,
        id=member_id,
        department=team_lead.department,
        job_Position__iexact="Team Member",
    )


    # -----------------------------------------
    # FORM VALUES
    # -----------------------------------------
    employee_id = request.POST.get("employee_id", "").strip()
    username = request.POST.get("username", "").strip()
    email = request.POST.get("email", "").strip()
    name = request.POST.get("name", "").strip()
    phone = request.POST.get("phone", "").strip()

    job_position = request.POST.get(
        "job_position",
        "Team Member"
    ).strip()

    designation = request.POST.get(
        "designation",
        ""
    ).strip()

    work_location = request.POST.get(
        "work_location",
        ""
    ).strip()

    status = request.POST.get(
        "status",
        ""
    ).strip()

    password = request.POST.get(
        "password",
        ""
    ).strip()

    joining_date = request.POST.get(
        "joining_date",
        ""
    ).strip()

    department_name = request.POST.get(
        "department",
        ""
    ).strip()



    # -----------------------------------------
    # UNIQUENESS CHECKS
    # -----------------------------------------
    if User.objects.filter(
        employee_id=employee_id
    ).exclude(id=user.id).exists():

        messages.error(
            request,
            "Employee ID already exists for another user."
        )

        return redirect("teamlead_dashboard")


    if User.objects.filter(
        username=username
    ).exclude(id=user.id).exists():

        messages.error(
            request,
            "Username already exists for another user."
        )

        return redirect("teamlead_dashboard")


    if User.objects.filter(
        email=email
    ).exclude(id=user.id).exists():

        messages.error(
            request,
            "Email already exists for another user."
        )

        return redirect("teamlead_dashboard")


    # -----------------------------------------
    # UPDATE BASIC DETAILS
    # -----------------------------------------
    user.employee_id = employee_id
    user.username = username
    user.email = email
    user.name = name
    user.phone = phone

    user.designation = designation
    user.work_location = _retain_work_location(user.work_location, work_location)
    user.status = status


    # -----------------------------------------
    # KEEP JOB POSITION AS TEAM MEMBER
    # -----------------------------------------
    user.job_Position = "Team Member"


    # -----------------------------------------
    # DEPARTMENT
    # -----------------------------------------
    if department_name:

        try:
            department = Department.objects.get(
                name__iexact=department_name
            )

            # Team Lead can only keep member
            # inside their own department.
            if department.id != team_lead.department_id:
                messages.error(
                    request,
                    "You can only edit members from your department."
                )

                return redirect("teamlead_dashboard")

            user.department = department

        except Department.DoesNotExist:

            messages.error(
                request,
                "Selected department does not exist."
            )

            return redirect("teamlead_dashboard")




    # -----------------------------------------
    # JOINING DATE
    # -----------------------------------------
    if joining_date:

        try:

            user.joining_date = datetime.strptime(
                joining_date,
                "%Y-%m-%d"
            ).date()

        except ValueError:

            messages.error(
                request,
                "Invalid joining date."
            )

    if joining_date:
        try:
            user.joining_date = datetime.strptime(
                joining_date,
                "%Y-%m-%d"
            ).date()

        except ValueError:
            messages.error(request, "Invalid joining date.")
            return redirect("teamlead_dashboard")
    # Blank date: keep the existing joining date (the column cannot be NULL).



    # -----------------------------------------
    # PASSWORD
    # Blank = Keep Existing Password
    # -----------------------------------------
    if password:

        user.password = make_password(
            password
        )


    # -----------------------------------------
    # PROFILE IMAGE
    # -----------------------------------------
    if request.FILES.get("profile_image"):

        user.profile_image = request.FILES[
            "profile_image"
        ]


    # -----------------------------------------
    # SAVE
    # -----------------------------------------
    try:

        user.save()

        messages.success(
            request,
            "Team member updated successfully."
        )

    except IntegrityError:

        messages.error(
            request,
            "Unable to update member because of a unique field conflict."
        )

        return redirect("teamlead_dashboard")


    return redirect("teamlead_dashboard")

@never_cache
def teamlead_dashboard(request):
    # 🔒 Restrict access
    if not request.session.get("user_id") or request.session.get("position") != "team_lead":
        return redirect("index")

    try:
        team_lead = User.objects.get(id=request.session['user_id'])
    except User.DoesNotExist:
        request.session.flush()
        return redirect("index")

        # Save default Morning and Evening times from an effective date.
    if (
        request.method == "POST"
        and request.POST.get("action") == "save_default_report_schedule"
    ):
        from django.utils import timezone
        from django.utils.dateparse import parse_date

        day_kind = request.POST.get("day_kind", "regular")
        try:
            effective_from = parse_date(
                request.POST.get("effective_from", "")
            )
        except ValueError:
            effective_from = None

        if day_kind not in ("regular", "saturday") or effective_from is None:
            messages.error(request, "Select a valid schedule and start date.")
            return redirect("teamlead_dashboard")

        if effective_from < timezone.localdate():
            messages.error(request, "Start date must be today or later.")
            return redirect("teamlead_dashboard")

        timings = []
        for report_type in ("morning", "evening"):
            start_time = parse_time(
                request.POST.get(f"{report_type}_start", "")
            )
            end_time = parse_time(
                request.POST.get(f"{report_type}_end", "")
            )

            if not start_time or not end_time or start_time >= end_time:
                messages.error(
                    request,
                    f"Enter valid {report_type} start and end times."
                )
                return redirect("teamlead_dashboard")

            timings.append((report_type, start_time, end_time))

        with transaction.atomic():
            for report_type, start_time, end_time in timings:
                ReportDefaultSchedule.objects.update_or_create(
                    team_lead=team_lead,
                    effective_from=effective_from,
                    day_kind=day_kind,
                    report_type=report_type,
                    defaults={
                        "start_time": start_time,
                        "end_time": end_time,
                        "is_active": True,
                    },
                )

        messages.success(
            request,
            f"Default report times saved from {effective_from:%d %B %Y}."
        )
        return redirect(
            f"{request.path}?month={effective_from:%Y-%m}"
        )

    # Save morning/evening windows for one calendar date.
    if request.method == "POST" and request.POST.get("action") == "save_date_report_schedule":
        from django.utils.dateparse import parse_date

        try:
            schedule_date = parse_date(request.POST.get("schedule_date", ""))
        except ValueError:
            schedule_date = None

        if schedule_date is None:
            messages.error(request, "Select a valid report date.")
            return redirect("teamlead_dashboard")

        changes = []

        for report_type in ("morning", "evening"):
            enabled = request.POST.get(f"{report_type}_enabled") == "on"
            start_value = request.POST.get(f"{report_type}_start", "")
            end_value = request.POST.get(f"{report_type}_end", "")

            if enabled:
                start_time = parse_time(start_value)
                end_time = parse_time(end_value)

                if not start_time or not end_time or start_time >= end_time:
                    messages.error(
                        request,
                        f"Enter a valid {report_type} start and end time."
                    )
                    return redirect(
                        f"{request.path}?month={schedule_date:%Y-%m}"
                    )

                changes.append((report_type, True, start_time, end_time))
            else:
                changes.append((report_type, False, None, None))

        with transaction.atomic():
            for report_type, enabled, start_time, end_time in changes:
                if enabled:
                    ReportDateSchedule.objects.update_or_create(
                        team_lead=team_lead,
                        date=schedule_date,
                        report_type=report_type,
                        defaults={
                            "start_time": start_time,
                            "end_time": end_time,
                            "is_active": True,
                        },
                    )
                else:
                    date_setting = ReportDateSchedule.objects.filter(
                        team_lead=team_lead,
                        date=schedule_date,
                        report_type=report_type,
                    ).first()

                    if date_setting is not None:
                        date_setting.is_active = False
                        date_setting.save(update_fields=["is_active"])
                        continue

                    # Save an inactive date override so the default
                    # does not apply to this date.
                    start_value = request.POST.get(
                        f"{report_type}_start", ""
                    )
                    end_value = request.POST.get(
                        f"{report_type}_end", ""
                    )
                    disabled_start = parse_time(start_value)
                    disabled_end = parse_time(end_value)

                    if not disabled_start or not disabled_end:
                        kinds = (
                            ("saturday", "regular")
                            if schedule_date.weekday() == 5
                            else ("regular",)
                        )
                        for kind in kinds:
                            default_setting = (
                                ReportDefaultSchedule.objects.filter(
                                    team_lead=team_lead,
                                    effective_from__lte=schedule_date,
                                    day_kind=kind,
                                    report_type=report_type,
                                )
                                .order_by("-effective_from", "-id")
                                .first()
                            )
                            if default_setting is not None:
                                disabled_start = default_setting.start_time
                                disabled_end = default_setting.end_time
                                break

                    if disabled_start and disabled_end:
                        ReportDateSchedule.objects.create(
                            team_lead=team_lead,
                            date=schedule_date,
                            report_type=report_type,
                            start_time=disabled_start,
                            end_time=disabled_end,
                            is_active=False,
                        )

        messages.success(
            request,
            f"Report times saved for {schedule_date:%d %B %Y}."
        )
        return redirect(f"{request.path}?month={schedule_date:%Y-%m}")
    if request.method == "POST" and request.POST.get("action") == "mark_sundays_holiday":
        month_value = request.POST.get("month", "")

        try:
            first_day = date.fromisoformat(f"{month_value}-01")
        except ValueError:
            messages.error(request, "Select a valid month.")
            return redirect("teamlead_dashboard")

        last_day = calendar.monthrange(first_day.year, first_day.month)[1]

        with transaction.atomic():
            for number in range(1, last_day + 1):
                holiday_date = date(first_day.year, first_day.month, number)
                if holiday_date.weekday() == 6:
                    TeamReportLeave.objects.update_or_create(
                        team_lead=team_lead,
                        date=holiday_date,
                        defaults={
                            "morning_leave": True,
                            "evening_leave": True,
                            "reason": "Sunday holiday",
                        },
                    )

        messages.success(request, "All Sundays marked as Holiday.")
        return redirect(f"{request.path}?month={month_value}")

    # Save one-date leave for the team lead and all members of the team.
    if request.method == "POST" and request.POST.get("action") == "save_team_report_leave":
        from django.utils import timezone
        from django.utils.dateparse import parse_date

        leave_date = parse_date(request.POST.get("leave_date", ""))
        if leave_date is None or leave_date < timezone.localdate():
            messages.error(request, "Select a valid date today or later.")
            return redirect("teamlead_dashboard")

        morning_leave = request.POST.get("morning_leave") == "on"
        evening_leave = request.POST.get("evening_leave") == "on"
        if not morning_leave and not evening_leave:
            # Clearing both selections removes any previous leave on this date.
            TeamReportLeave.objects.filter(team_lead=team_lead, date=leave_date).delete()
            messages.success(request, f"Report leave cleared for {leave_date}.")
        else:
            TeamReportLeave.objects.update_or_create(
                team_lead=team_lead,
                date=leave_date,
                defaults={
                    "morning_leave": morning_leave,
                    "evening_leave": evening_leave,
                    "reason": request.POST.get("reason", "").strip()[:255],
                },
            )
            messages.success(request, f"Report leave saved for {leave_date}.")

        return redirect(f"{request.path}?month={leave_date:%Y-%m}")
    # =========================================================
    # ⚙️ REPORT SCHEDULE CONFIGURATION
    # =========================================================

    report_days = [
        (0, "Monday"),
        (1, "Tuesday"),
        (2, "Wednesday"),
        (3, "Thursday"),
        (4, "Friday"),
        (5, "Saturday"),
    ]

    # ---------------------------------------------------------
    # SAVE REPORT SCHEDULE FROM DASHBOARD MODAL
    # ---------------------------------------------------------
    if (
        request.method == "POST"
        and request.POST.get("action") == "update_report_schedule"
    ):

        for day_value, day_name in report_days:

            # =========================
            # MORNING
            # =========================

            morning_start = request.POST.get(
                f"morning_start_{day_value}"
            )

            morning_end = request.POST.get(
                f"morning_end_{day_value}"
            )

            morning_enabled = request.POST.get(
                f"morning_enabled_{day_value}"
            )

            morning_setting = ReportTimeSetting.objects.filter(
                team_lead=team_lead,
                day_of_week=day_value,
                report_type="morning",
            ).first()

            if (
                morning_enabled == "on"
                and morning_start
                and morning_end
            ):

                ReportTimeSetting.objects.update_or_create(
                    team_lead=team_lead,
                    day_of_week=day_value,
                    report_type="morning",
                    defaults={
                        "start_time": morning_start,
                        "end_time": morning_end,
                        "is_active": True,
                    },
                )

            elif morning_setting:

                morning_setting.is_active = False

                morning_setting.save(
                    update_fields=["is_active"]
                )

            # =========================
            # EVENING
            # =========================

            evening_start = request.POST.get(
                f"evening_start_{day_value}"
            )

            evening_end = request.POST.get(
                f"evening_end_{day_value}"
            )

            evening_enabled = request.POST.get(
                f"evening_enabled_{day_value}"
            )

            evening_setting = ReportTimeSetting.objects.filter(
                team_lead=team_lead,
                day_of_week=day_value,
                report_type="evening",
            ).first()

            if (
                evening_enabled == "on"
                and evening_start
                and evening_end
            ):

                ReportTimeSetting.objects.update_or_create(
                    team_lead=team_lead,
                    day_of_week=day_value,
                    report_type="evening",
                    defaults={
                        "start_time": evening_start,
                        "end_time": evening_end,
                        "is_active": True,
                    },
                )

            elif evening_setting:

                evening_setting.is_active = False

                evening_setting.save(
                    update_fields=["is_active"]
                )

            messages.success(request, "Report schedule updated successfully.")
        return redirect("teamlead_dashboard")

    # ---------------------------------
    # 📢 Team Lead Announcements
    # ---------------------------------
    
    if request.method == "POST" and request.POST.get("announcement_submit") == "1":

        announcement_message = request.POST.get("message", "").strip()
        send_to = request.POST.get("send_to", "team")
        selected_member_ids = request.POST.getlist("recipient_ids")

        if not announcement_message:
            messages.error(request, "Please enter an announcement message.")
            return redirect("teamlead_dashboard")

        # Create announcement
        announcement = Announcement.objects.create(
            title="Team Lead Announcement",
            message=announcement_message,
            created_by=team_lead
        )

        # Only Team Members under this Team Lead's department
        eligible_members = User.objects.filter(
            department=team_lead.department,
            job_Position__iexact="Team Member"
        ).exclude(
            id=team_lead.id
        )

        # ---------------------------------
        # Send to Entire Team
        # ---------------------------------
        if send_to == "team":

            recipients = [
                AnnouncementRecipient(
                    announcement=announcement,
                    recipient=member
                )
                for member in eligible_members
            ]

            if recipients:
                AnnouncementRecipient.objects.bulk_create(recipients)

            messages.success(
                request,
                "Announcement sent to the entire team."
            )

        # ---------------------------------
        # Send to Selected Members
        # ---------------------------------
        elif send_to == "selected":

            selected_members = eligible_members.filter(
                id__in=selected_member_ids
            )

            if not selected_members.exists():
                announcement.delete()
                messages.error(
                    request,
                    "Please select at least one team member."
                )
                return redirect("teamlead_dashboard")

            recipients = [
                AnnouncementRecipient(
                    announcement=announcement,
                    recipient=member
                )
                for member in selected_members
            ]

            AnnouncementRecipient.objects.bulk_create(recipients)

            messages.success(
                request,
                "Announcement sent to selected members."
            )


    # --- existing code for login_time, report times, etc. ---

    # ------------------------------
    # 🧩 Team Members
    # ------------------------------

    team_members_qs = User.objects.filter(
        department=team_lead.department,
        job_Position__iexact="Team Member"
    ).exclude(
        id=team_lead.id
    )

    # Get filters from GET request
    search = request.GET.get("search", "").strip()
    
    position_filter = request.GET.get("position", "")
    department_filter = request.GET.get("department", "")

    # Apply filters dynamically
    if search:
        team_members_qs = team_members_qs.filter(
            Q(name__icontains=search) | Q(email__icontains=search)
        )
    if position_filter:
        team_members_qs = team_members_qs.filter(job_Position__iexact=position_filter)
    if department_filter:
        team_members_qs = team_members_qs.filter(department__name__iexact=department_filter)

    # Dropdown data
    positions = User.objects.filter(job_Position__isnull=False).values_list('job_Position', flat=True).distinct()
    departments = User.objects.filter(department__isnull=False).values_list('department__name', flat=True).distinct()

    # --- Keep your existing stats and report context below ---
    annotated = team_members_qs.annotate(status_clean=Lower(Trim('status')))
    active_members = annotated.filter(status_clean='active').count()
    inactive_members = annotated.filter(status_clean='inactive').count()
    total_users = team_members_qs.count()

        # =========================================================
    # 🕒 CURRENT DAY REPORT SCHEDULE
    # =========================================================

    today = localtime().date()
    current_day = today.weekday()

    today_leave = TeamReportLeave.objects.filter(
        team_lead=team_lead,
        date=today,
    ).first()

    morning_on_leave = bool(today_leave and today_leave.morning_leave)
    evening_on_leave = bool(today_leave and today_leave.evening_leave)

    def get_today_schedule(report_type, on_leave):
        if on_leave:
            return None

        # A date-specific setting has first priority.
        date_setting = ReportDateSchedule.objects.filter(
            team_lead=team_lead,
            date=today,
            report_type=report_type,
        ).first()

        if date_setting is not None:
            return date_setting if date_setting.is_active else None

        # Saturday timing, if saved; otherwise regular timing.
        kinds = (
            ("saturday", "regular")
            if today.weekday() == 5
            else ("regular",)
        )

        for kind in kinds:
            default_setting = (
                ReportDefaultSchedule.objects.filter(
                    team_lead=team_lead,
                    effective_from__lte=today,
                    day_kind=kind,
                    report_type=report_type,
                )
                .order_by("-effective_from", "-id")
                .first()
            )
            if default_setting is not None:
                return default_setting if default_setting.is_active else None

        return None

    current_morning = get_today_schedule(
        "morning", morning_on_leave
    )
    current_evening = get_today_schedule(
        "evening", evening_on_leave
    )

    morning_start = (
        current_morning.start_time if current_morning else None
    )
    morning_end = (
        current_morning.end_time if current_morning else None
    )
    evening_start = (
        current_evening.start_time if current_evening else None
    )
    evening_end = (
        current_evening.end_time if current_evening else None
    )

        # =========================================================
    # 📝 TEAM LEAD REPORT SUBMISSION
    # =========================================================

    morning_allowed = (
        is_within_time_range(
            morning_start,
            morning_end
        )
        if morning_start and morning_end
        else False
    )

    evening_allowed = (
        is_within_time_range(
            evening_start,
            evening_end
        )
        if evening_start and evening_end
        else False
    )

    # ---------------------------------------------------------
    # HANDLE MORNING / EVENING REPORT SUBMISSION
    # ---------------------------------------------------------

    if request.method == "POST":

        now_time = localtime().time()

        # =====================================================
        # 🌅 MORNING REPORT
        # =====================================================

        if "morning_submit" in request.POST:

            if not current_morning:

                messages.error(
                    request,
                    "Morning report submission is not available today."
                )

            elif is_within_time_range(
                morning_start,
                morning_end,
                now_time
            ):

                report_text = request.POST.get(
                    "morning_report",
                    ""
                ).strip()

                status = request.POST.get(
                    "morning_status"
                )

                if report_text and status:

                    MorningReport.objects.create(
                        user=team_lead,
                        department=(
                            str(team_lead.department.name)
                            if team_lead.department
                            else "Unassigned"
                        ),
                        team=(
                            str(team_lead.team.name)
                            if team_lead.team
                            else "Unassigned"
                        ),
                        report_text=report_text,
                        status=status,
                    )
                    _notify_hr_report_received(team_lead, "morning")
                    messages.success(request, "Morning report submitted successfully.")

                    return redirect(
                        "teamlead_dashboard"
                    )

                else:

                    messages.error(
                        request,
                        "Please fill in all fields before submitting."
                    )

            else:

                messages.error(
                    request,
                    f"You can only submit morning reports between "
                    f"{morning_start.strftime('%I:%M %p')} and "
                    f"{morning_end.strftime('%I:%M %p')}."
                )

        # =====================================================
        # 🌇 EVENING REPORT
        # =====================================================

        elif "evening_submit" in request.POST:

            if not current_evening:

                messages.error(
                    request,
                    "Evening report submission is not available today."
                )

            elif is_within_time_range(
                evening_start,
                evening_end,
                now_time
            ):

                report_text = request.POST.get(
                    "evening_report",
                    ""
                ).strip()

                status = request.POST.get(
                    "evening_status"
                )

                if report_text and status:

                    EveningReport.objects.create(
                        user=team_lead,
                        department=(
                            str(team_lead.department.name)
                            if team_lead.department
                            else "Unassigned"
                        ),
                        team=(
                            str(team_lead.team.name)
                            if team_lead.team
                            else "Unassigned"
                        ),
                        report_text=report_text,
                        status=status,
                    )
                    _notify_hr_report_received(team_lead, "evening")
                    messages.success(request, "Evening report submitted successfully.")
                    return redirect(
                        "teamlead_dashboard"
                    )

                else:

                    messages.error(
                        request,
                        "Please fill in all fields before submitting."
                    )

            else:

                messages.error(
                    request,
                    f"You can only submit evening reports between "
                    f"{evening_start.strftime('%I:%M %p')} and "
                    f"{evening_end.strftime('%I:%M %p')}."
                )

    # =========================================================
    # 📊 TEAM LEAD REPORTS — LAST 24 HOURS
    # =========================================================

    report_cutoff = now() - timedelta(hours=24)

    morning_reports = MorningReport.objects.filter(
        user=team_lead,
        created_at__gte=report_cutoff
    ).values(
        "report_text",
        "status",
        "created_at"
    )

    for report in morning_reports:
        report["type"] = "Morning"

    evening_reports = EveningReport.objects.filter(
        user=team_lead,
        created_at__gte=report_cutoff
    ).values(
        "report_text",
        "status",
        "created_at"
    )

    for report in evening_reports:
        report["type"] = "Evening"

    all_reports = sorted(
        list(morning_reports) + list(evening_reports),
        key=lambda report: report["created_at"],
        reverse=True
    )


    # =========================================================
    # 📅 ALL SAVED REPORT SCHEDULES
    # =========================================================

    schedule_qs = ReportTimeSetting.objects.filter(
        team_lead=team_lead
    ).order_by(
        "day_of_week",
        "report_type"
    )

    # report_schedule = {}

    # for day_value, day_name in report_days:

    #     morning = schedule_qs.filter(
    #         day_of_week=day_value,
    #         report_type="morning",
    #     ).first()

    #     evening = schedule_qs.filter(
    #         day_of_week=day_value,
    #         report_type="evening",
    #     ).first()

    #     report_schedule[day_value] = {
    #         "day_name": day_name,
    #         "morning": morning,
    #         "evening": evening,
    #     }

    report_schedule = []

    for day_value, day_name in report_days:

        morning = schedule_qs.filter(
            day_of_week=day_value,
            report_type="morning",
        ).first()

        evening = schedule_qs.filter(
            day_of_week=day_value,
            report_type="evening",
        ).first()

        report_schedule.append({
            "day_value": day_value,
            "day_name": day_name,
            "morning": morning,
            "evening": evening,
        })
            # Dates to show in the report schedule modal
    selected_month = request.GET.get("month", "")
    try:
        year, month = map(int, selected_month.split("-"))
        if not 1 <= month <= 12:
            raise ValueError
        first_date = date(year, month, 1)
    except (ValueError, TypeError):
        first_date = localtime().date().replace(day=1)

    year, month = first_date.year, first_date.month
    days_in_month = calendar.monthrange(year, month)[1]

    saved_schedules = {
        (item.date, item.report_type): item
        for item in ReportDateSchedule.objects.filter(
            team_lead=team_lead,
            date__year=year,
            date__month=month,
        )
    }

    saved_leaves = {
        item.date: item
        for item in TeamReportLeave.objects.filter(
            team_lead=team_lead,
            date__year=year,
            date__month=month,
        )
    }

    last_date = date(year, month, days_in_month)
    default_schedules = list(
        ReportDefaultSchedule.objects.filter(
            team_lead=team_lead,
            effective_from__lte=last_date,
        ).order_by("-effective_from", "-id")
    )

    def timing_for(report_date, report_type):
        # A saved date setting takes priority, even when disabled.
        date_setting = saved_schedules.get((report_date, report_type))
        if date_setting is not None:
            return date_setting, "date"

        # Saturday can have its own default. Otherwise use regular timing.
        kinds = (
            ("saturday", "regular")
            if report_date.weekday() == 5
            else ("regular",)
        )

        for kind in kinds:
            for setting in default_schedules:
                if (
                    setting.effective_from <= report_date
                    and setting.day_kind == kind
                    and setting.report_type == report_type
                ):
                    return setting, kind

        return None, None

    date_report_schedule = []
    for day_number in range(1, days_in_month + 1):
        report_date = date(year, month, day_number)
        morning, morning_source = timing_for(report_date, "morning")
        evening, evening_source = timing_for(report_date, "evening")

        date_report_schedule.append({
            "date": report_date,
            "weekday": report_date.strftime("%A"),
            "is_sunday": report_date.weekday() == 6,
            "morning": morning,
            "evening": evening,
            "morning_source": morning_source,
            "evening_source": evening_source,
            "leave": saved_leaves.get(report_date),
        })

        # My tasks and assigned tasks currently in progress
        ongoing_tasks = Task.objects.filter(
        created_by=team_lead,
        status="in_progress",
    ).select_related(
        "assigned_to"
    ).order_by("-created_at", "-id")

    return render(
        request,
        "team_lead/teamlead_dashboard.html",
        {
            "team_lead": team_lead,
            "ongoing_tasks": ongoing_tasks,
            "team_members": team_members_qs,
            "positions": positions,
            "departments": departments,

            "total_users": total_users,
            "active_members": active_members,
            "inactive_members": inactive_members,

            "morning_start": morning_start,
            "morning_end": morning_end,
            "evening_start": evening_start,
            "evening_end": evening_end,
            "morning_allowed": morning_allowed,
            "evening_allowed": evening_allowed,
            "all_reports": all_reports,
            "morning_on_leave": morning_on_leave,
            "evening_on_leave": evening_on_leave,

            "report_schedule": report_schedule,
            "date_report_schedule": date_report_schedule,
            "selected_month": first_date.strftime("%Y-%m"),
            "selected_month_label": first_date.strftime("%B %Y"),
            "current_day": current_day,
        }
    )


def is_within_time_range(start_time, end_time, now=None):
    now = now or localtime().time()
    return start_time <= now <= end_time


from django.contrib.auth import get_user_model

def _queue_google_meet_windows_push(
    meeting_id, *, edited=False, notify_master_admin=False
):
    import logging

    from django.db import transaction
    from django.urls import reverse

    from .components.windows_push.delivery import send_windows_push
    from .models import GoogleMeeting, MasterAdminChatIdentity

    logger = logging.getLogger(__name__)

    # Identify recipient portal.
    def route_for_role(job_position):

        role = (
            str(job_position or "")
            .strip()
            .lower()
            .replace(" ", "_")
        )

        if role in {
            "team_lead",
            "teamleader",
            "team_leader",
            "teamlead",
        }:
            return "team_lead", "teamlead_google_meet"

        if role in {
            "team_member",
            "team_members",
            "teammember",
        }:
            return "team_member", "teammember_google_meet"

        if role in {"admin", "management"}:
            return "management", "admin_google_meet"

        if role in {"hr", "hr_team"}:
            return "hr", "hr_google_meet"

        return None

    # Deliver after successful database commit.
    def deliver():

        meeting = GoogleMeeting.objects.filter(
            pk=meeting_id
        ).first()

        if meeting is None:
            return

        title = (
            "Google Meet Updated"
            if edited
            else "New Google Meet Scheduled"
        )

        message = (
            f"{meeting.purpose}\n"
            f"Date: {meeting.date:%d %b %Y}\n"
            f"Time: {meeting.time:%I:%M %p}"
        )

        sent_targets = set()

        def push_to(recipient, portal, route_name):

            target = (recipient.pk, portal)

            if target in sent_targets:
                return

            sent_targets.add(target)

            try:

                result = send_windows_push(
                    recipient=recipient,
                    portal=portal,
                    title=title,
                    message=message,
                    url=reverse(route_name),
                    tag=(
                        f"google-meet-{meeting.pk}-"
                        f"{portal}-{recipient.pk}"
                    ),
                )

                logger.info(
                    "Google Meet Windows Push: "
                    "meeting=%s recipient=%s "
                    "portal=%s result=%s",
                    meeting.pk,
                    recipient.pk,
                    portal,
                    result,
                )

            except Exception:

                logger.exception(
                    "Google Meet Windows Push failed: "
                    "meeting=%s recipient=%s",
                    meeting.pk,
                    recipient.pk,
                )

        # Selected employee participants.
        for person in meeting.participants.all():

            route = route_for_role(person.job_Position)

            if route is None:
                continue

            portal, route_name = route

            # HR should not receive their own meeting popup.
            if (
                portal == "hr"
                and meeting.created_by_id == person.pk
            ):
                continue

            push_to(
                recipient=person,
                portal=portal,
                route_name=route_name,
            )

        # Selected Master Admin / auth participants.
        for auth_person in meeting.auth_participants.filter(
            is_active=True
        ):

            identity = (
                MasterAdminChatIdentity.objects
                .select_related("chat_user")
                .filter(account_id=auth_person.pk)
                .first()
            )

            if identity is None:
                continue

            if auth_person.is_superuser:

                push_to(
                    recipient=identity.chat_user,
                    portal="master_admin",
                    route_name="master_admin_google_meet",
                )

                continue

            route = route_for_role(
                identity.chat_user.job_Position
            )

            if route is None:
                continue

            portal, route_name = route

            push_to(
                recipient=identity.chat_user,
                portal=portal,
                route_name=route_name,
            )
                    # HR meeting notification to Master Admin.
        if notify_master_admin:

            admins = get_user_model().objects.filter(
                is_active=True,
                is_superuser=True,
            )

            for admin in admins.iterator():

                identity = (
                    MasterAdminChatIdentity.objects
                    .select_related("chat_user")
                    .filter(account_id=admin.pk)
                    .first()
                )

                if identity is None:
                    continue

                push_to(
                    recipient=identity.chat_user,
                    portal="master_admin",
                    route_name="master_admin_google_meet",
                )

    transaction.on_commit(deliver)




@never_cache
def teamlead_google_meet(request):

    # =====================================================
    # 🔒 TEAM LEAD ONLY
    # =====================================================
    if (
        not request.session.get("user_id")
        or request.session.get("position") != "team_lead"
    ):
        return redirect("index")

    # =====================================================
    # 👤 LOGGED-IN TEAM LEAD
    # =====================================================
    team_lead = get_object_or_404(
        User,
        id=request.session["user_id"]
    )

    # =====================================================
    # 👥 TEAM MEMBERS
    # =====================================================
    team_members = User.objects.filter(
        department=team_lead.department,
        job_Position__iexact="Team Member"
    ).exclude(
        id=team_lead.id
    ).order_by("name")

    # =====================================================
    # 📋 ELIGIBLE MEMBERS
    # =====================================================
    eligible_members = User.objects.filter(
        department=team_lead.department,
        job_Position__iexact="Team Member"
    ).exclude(
        id=team_lead.id
    )

    # =====================================================
    # 📩 POST
    # =====================================================
    if request.method == "POST":

        action = request.POST.get(
            "action",
            "create_meeting"
        ).strip()

        # =================================================
        # COMMON FORM DATA
        # =================================================
        purpose = request.POST.get(
            "purpose",
            ""
        ).strip()

        meeting_date = request.POST.get(
            "date",
            ""
        ).strip()

        meeting_time = request.POST.get(
            "time",
            ""
        ).strip()

        meeting_link = request.POST.get(
            "meeting_link",
            ""
        ).strip()

        participant_type = request.POST.get(
            "participant_type",
            "all"
        ).strip()

        selected_member_ids = request.POST.getlist(
            "participants"
        )

        # =================================================
        # REQUIRED VALIDATION
        # =================================================
        if not purpose:
            messages.error(
                request,
                "Please enter the meeting purpose."
            )
            return redirect("teamlead_google_meet")

        if not meeting_date:
            messages.error(
                request,
                "Please select a meeting date."
            )
            return redirect("teamlead_google_meet")

        if not meeting_time:
            messages.error(
                request,
                "Please select a meeting time."
            )
            return redirect("teamlead_google_meet")

        if not meeting_link:
            messages.error(
                request,
                "Please enter the Google Meet link."
            )
            return redirect("teamlead_google_meet")

        # =================================================
        # DATE VALIDATION
        # =================================================
        try:
            parsed_date = datetime.strptime(
                meeting_date,
                "%Y-%m-%d"
            ).date()

        except ValueError:
            messages.error(
                request,
                "Invalid meeting date."
            )
            return redirect("teamlead_google_meet")

        # =================================================
        # TIME VALIDATION
        # =================================================
        try:
            parsed_time = datetime.strptime(
                meeting_time,
                "%H:%M"
            ).time()

        except ValueError:
            messages.error(
                request,
                "Invalid meeting time."
            )
            return redirect("teamlead_google_meet")

        # =================================================
        # GOOGLE MEET LINK VALIDATION
        # =================================================
        if not (
            meeting_link.startswith(
                "https://meet.google.com/"
            )
            or meeting_link.startswith(
                "http://meet.google.com/"
            )
        ):
            messages.error(
                request,
                "Please enter a valid Google Meet link."
            )
            return redirect("teamlead_google_meet")

        # =================================================
        # 👥 PARTICIPANTS VALIDATION
        # =================================================
        if participant_type == "all":

            final_members = eligible_members

        elif participant_type == "selected":

            if not selected_member_ids:

                messages.error(
                    request,
                    "Please select at least one team member."
                )

                return redirect(
                    "teamlead_google_meet"
                )

            final_members = eligible_members.filter(
                id__in=selected_member_ids
            )

            if not final_members.exists():

                messages.error(
                    request,
                    "Selected team members are not valid."
                )

                return redirect(
                    "teamlead_google_meet"
                )

        else:

            messages.error(
                request,
                "Invalid participant selection."
            )

            return redirect(
                "teamlead_google_meet"
            )

        # =================================================
        # ✏️ EDIT MEETING
        # =================================================
        if action == "edit_meeting":

            meeting_id = request.POST.get(
                "meeting_id"
            )

            if not meeting_id:

                messages.error(
                    request,
                    "Meeting ID is missing."
                )

                return redirect(
                    "teamlead_google_meet"
                )

            meeting = get_object_or_404(
                GoogleMeeting,
                id=meeting_id,
                created_by=team_lead
            )
            # ---------------------------------------------
            # PREVENT EDITING ENDED MEETINGS
            # ---------------------------------------------
            if meeting.meeting_status == "ended":
                messages.error(
                    request,
                    "This meeting has already ended and can no longer be edited."
                )
                return redirect("teamlead_google_meet")

            # ---------------------------------------------
            # UPDATE
            # ---------------------------------------------
            meeting.purpose = purpose
            meeting.date = parsed_date
            meeting.time = parsed_time
            meeting.meeting_link = meeting_link

            meeting.save()

            # ---------------------------------------------
            # UPDATE PARTICIPANTS
            # ---------------------------------------------
            meeting.participants.set(
                final_members
            )
            _queue_google_meet_windows_push(meeting.pk, edited=True)
            

            messages.success(
                request,
                "Google Meet updated successfully."
            )

            return redirect(
                "teamlead_google_meet"
            )

        # =================================================
        # ➕ CREATE MEETING
        # =================================================
        meeting = GoogleMeeting.objects.create(
            created_by=team_lead,
            date=parsed_date,
            time=parsed_time,
            meeting_link=meeting_link,
            purpose=purpose,
        )

        meeting.participants.set(
            final_members
        )
        _queue_google_meet_windows_push(meeting.pk, edited=False)

        messages.success(
            request,
            "Google Meet scheduled successfully."
        )

        return redirect(
            "teamlead_google_meet"
        )

    # =====================================================
    # 📅 MEETINGS
    # =====================================================
    meetings = GoogleMeeting.objects.filter(
        Q(created_by=team_lead) | Q(participants=team_lead)
    ).distinct().prefetch_related(
        "participants"
    ).order_by(
        "date",
        "time"
    )

    # =====================================================
    # CONTEXT
    # =====================================================
    context = {
        "team_lead": team_lead,
        "team_members": team_members,
        "meetings": meetings,
    }

    return render(
        request,
        "team_lead/teamlead_google_meet.html",
        context
    )



@never_cache
def teamlead_announcements(request):
    # 🔒 Restrict access
    if (
        not request.session.get("user_id")
        or request.session.get("position") != "team_lead"
    ):
        return redirect("index")

    try:
        team_lead = User.objects.get(
            id=request.session["user_id"]
        )
    except User.DoesNotExist:
        request.session.flush()
        return redirect("index")

    if team_lead.job_Position.lower() != "team lead":
        return redirect("index")

    # =========================================================
    # 📢 ANNOUNCEMENT ACTIONS
    # =========================================================

    if request.method == "POST":

        action = request.POST.get("action", "").strip()

        # =====================================================
        # ✏️ EDIT ANNOUNCEMENT
        # =====================================================

        if action == "edit_announcement":

            announcement_id = request.POST.get(
                "announcement_id"
            )

            edited_message = request.POST.get(
                "message", ""
            ).strip()

            if not edited_message:
                messages.error(
                    request,
                    "Announcement message cannot be empty."
                )
                return redirect(
                    "teamlead_announcements"
                )

            try:
                announcement = Announcement.objects.get(
                    id=announcement_id,
                    created_by=team_lead,
                    is_active=True
                )
            except Announcement.DoesNotExist:
                messages.error(
                    request,
                    "Announcement not found."
                )
                return redirect(
                    "teamlead_announcements"
                )

            # Update the SAME announcement.
            # All existing recipients will see the
            # updated message.
            announcement.message = edited_message
            announcement.save()
            from .notification_signals import (
                queue_announcement_recipient_notifications,
            )

            queue_announcement_recipient_notifications(
                announcement.pk,
                event_type="updated",
            )

            messages.success(
                request,
                "Announcement updated successfully."
            )

            return redirect(
                "teamlead_announcements"
            )


        # =====================================================
        # 🗑️ DELETE ANNOUNCEMENT
        # =====================================================

        elif action == "delete_announcement":

            announcement_id = request.POST.get(
                "announcement_id"
            )

            try:
                announcement = Announcement.objects.get(
                    id=announcement_id,
                    created_by=team_lead,
                    is_active=True
                )
            except Announcement.DoesNotExist:
                messages.error(
                    request,
                    "Announcement not found."
                )
                return redirect(
                    "teamlead_announcements"
                )

            # Soft delete.
            # Recipient records stay safe, but the
            # announcement will no longer be displayed.
            announcement.is_active = False
            announcement.save(
                update_fields=["is_active"]
            )
            from .notification_signals import (
                queue_announcement_recipient_notifications,
            )

            queue_announcement_recipient_notifications(
                announcement.pk,
                event_type="deleted",
            )

            messages.success(
                request,
                "Announcement deleted successfully."
            )

            return redirect(
                "teamlead_announcements"
            )


        # =====================================================
        # 📢 CREATE ANNOUNCEMENT
        # =====================================================

        elif action == "create_announcement":

            announcement_message = request.POST.get(
                "message", ""
            ).strip()

            send_to = request.POST.get(
                "send_to",
                "team"
            )

            selected_member_ids = request.POST.getlist(
                "recipient_ids"
            )

            # Empty message validation
            if not announcement_message:
                messages.error(
                    request,
                    "Please enter an announcement message."
                )
                return redirect(
                    "teamlead_announcements"
                )

            # -------------------------------------------------
            # Create announcement
            # -------------------------------------------------

            announcement = Announcement.objects.create(
                title="Team Lead Announcement",
                message=announcement_message,
                created_by=team_lead
            )

            # -------------------------------------------------
            # Only Team Members under this Team Lead's
            # department
            # -------------------------------------------------

            eligible_members = User.objects.filter(
                department=team_lead.department,
                job_Position__iexact="Team Member"
            ).exclude(
                id=team_lead.id
            )

            # -------------------------------------------------
            # Send to Entire Team
            # -------------------------------------------------

            if send_to == "team":

                recipients = [
                    AnnouncementRecipient(
                        announcement=announcement,
                        recipient=member
                    )
                    for member in eligible_members
                ]

                if recipients:
                    AnnouncementRecipient.objects.bulk_create(
                        recipients
                    )

                messages.success(
                    request,
                    "Announcement sent to the entire team."
                )


            # -------------------------------------------------
            # Send to Selected Members
            # -------------------------------------------------

            elif send_to == "selected":

                selected_members = eligible_members.filter(
                    id__in=selected_member_ids
                )

                if not selected_members.exists():

                    announcement.delete()

                    messages.error(
                        request,
                        "Please select at least one team member."
                    )

                    return redirect(
                        "teamlead_announcements"
                    )

                recipients = [
                    AnnouncementRecipient(
                        announcement=announcement,
                        recipient=member
                    )
                    for member in selected_members
                ]

                AnnouncementRecipient.objects.bulk_create(
                    recipients
                )

            #     messages.success(
            #         request,
            #         "Announcement sent to selected members."
            #     )

            # return redirect(
            #     "teamlead_announcements"
            # )

            messages.success(
                    request,
                    "Announcement sent to selected members."
                )

            from .notification_signals import (
                queue_announcement_recipient_notifications,
            )
            queue_announcement_recipient_notifications(announcement.pk)

            return redirect(
                "teamlead_announcements"
            )


    # =========================================================
    # 📢 PREVIOUS ANNOUNCEMENTS
    # =========================================================

    announcements = Announcement.objects.filter(
    created_by=team_lead,
    is_active=True
).prefetch_related(
    "recipients__recipient"
).order_by(
    "-created_at"
)[:20]


    # =========================================================
    # 👥 TEAM MEMBERS
    # =========================================================

    team_members = User.objects.filter(
        department=team_lead.department,
        job_Position__iexact="Team Member"
    ).exclude(
        id=team_lead.id
    ).order_by("name")

    # =========================================================
    # 📢 SEPARATE ANNOUNCEMENT INBOXES + UNREAD COUNTS
    # =========================================================

    announcement_inbox = _teamlead_received_announcements(
        team_lead
    )
    # Admin and Master Admin announcements are intentionally separate.
    admin_received = announcement_inbox.filter(
        announcement__is_admin_announcement=True,
        announcement__is_master_admin_announcement=False,
    ).order_by("-announcement__created_at", "-pk")

    master_admin_received = announcement_inbox.filter(
        announcement__is_master_admin_announcement=True,
    ).order_by("-announcement__created_at", "-pk")

    admin_announcement_unread_count = admin_received.filter(
        read_at__isnull=True
    ).count()

    master_admin_announcement_unread_count = master_admin_received.filter(
        read_at__isnull=True
    ).count()
    hr_received = announcement_inbox.filter(
        sender_role__in=["hr", "hr_team", "hr team"],
        announcement__is_admin_announcement=False,
        announcement__is_master_admin_announcement=False
    ).order_by("-announcement__created_at", "-pk")

    hr_announcement_unread_count = hr_received.filter(
        read_at__isnull=True
    ).count()

    response = render(
        request,
        "team_lead/teamlead_announcements.html",
        # {
        #     "announcements": announcements,
        #     "team_members": team_members,
        #     "team_lead": team_lead,
        #     "admin_received": _announcement_inbox(team_lead).filter(announcement__is_admin_announcement=True).order_by("-announcement__created_at", "-pk"),
        # }
        {
            "announcements": announcements,
            "team_members": team_members,
            "team_lead": team_lead,
            "admin_received": admin_received,
            "master_admin_received": master_admin_received,
            "admin_announcement_unread_count": admin_announcement_unread_count,
            "master_admin_announcement_unread_count": master_admin_announcement_unread_count,
            "hr_received": hr_received,
"hr_announcement_unread_count": hr_announcement_unread_count,
        }
    )

    if request.method == "GET" and request.GET.get("format") == "json":
        return JsonResponse({"ok": True, "html": response.content.decode(response.charset)})
    return response


@never_cache
def teamlead_chat(request):
    user_id = request.session.get("user_id")

    position = (
        str(request.session.get("position", ""))
        .strip()
        .lower()
        .replace(" ", "_")
    )

    if not user_id or position != "team_lead":
        return redirect("index")

    current_user = get_object_or_404(User, pk=user_id)

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "create_group":
            return _member_chat_create_group(
                request,
                current_user,
                group_view_name="teamlead_group_chat_view",
            )

        return _member_chat_error("Invalid action.")

    context = _member_chat_context(current_user)
    context["user_role"] = "team_lead"

    return render(
        request,
        "team_lead/teamlead_chat.html",
        context,
    )


@never_cache
def teamlead_chat_room(request, user_id):
    from .member_chat_actions import chat_action

    session_user_id = request.session.get("user_id")

    position = (
        str(request.session.get("position", ""))
        .strip()
        .lower()
        .replace(" ", "_")
    )

    if not session_user_id or position != "team_lead":
        return redirect("index")

    current_user = get_object_or_404(
        User,
        pk=session_user_id,
    )

    other_user = get_object_or_404(
        User,
        pk=user_id,
    )

    if current_user.pk == other_user.pk:
        return redirect("teamlead_chat")

    # Preserve existing conversations in either user ordering.
    room = (
        Conversation.objects.filter(
            Q(user1=current_user, user2=other_user)
            | Q(user1=other_user, user2=current_user)
        )
        .order_by("pk")
        .first()
    )

    if room is None:
        first, second = sorted(
            [current_user, other_user],
            key=lambda person: person.pk,
        )

        room, _ = Conversation.objects.get_or_create(
            user1=first,
            user2=second,
        )

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "create_group":
            return _member_chat_create_group(
                request,
                current_user,
                group_view_name="teamlead_group_chat_view",
            )

        return chat_action(
            request,
            current_user,
            room,
            group=False,
        )

    messages_qs = (
        room.messages
        .exclude(hidden_for=current_user)
        .select_related("sender")
        .order_by("created_at", "pk")
    )

    # Used by the chat UI to reconcile messages without refreshing.
    if request.GET.get("messages") == "1":
        return JsonResponse({
            "ok": True,
            "items": [
                _member_chat_payload(message)
                for message in messages_qs
            ],
        })

    context = _member_chat_context(current_user)

    context.update({
        "user_role": "team_lead",
        "room": room,
        "other_user": other_user,
        "messages": messages_qs,
    })

    return render(
        request,
        "team_lead/teamlead_chat_room.html",
        context,
    )

@never_cache
def teamlead_group_chat_view(request, group_id):
    import logging

    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer

    from .chat_receipts import broadcast_chat_activity
    from .member_chat_actions import chat_action

    user_id = request.session.get("user_id")

    position = (
        str(request.session.get("position", ""))
        .strip()
        .lower()
        .replace(" ", "_")
    )

    if not user_id or position != "team_lead":
        return redirect("index")

    current_user = get_object_or_404(User, pk=user_id)
    group = get_object_or_404(Group, pk=group_id)

    membership = get_object_or_404(
        GroupMember,
        group=group,
        user=current_user,
    )

    can_manage = (
        group.created_by_id == current_user.pk
        or membership.role == "admin"
    )

    def member_state():
        current_membership = GroupMember.objects.filter(
            group=group,
            user=current_user,
        ).first()

        permitted = bool(
            current_membership
            and (
                group.created_by_id == current_user.pk
                or current_membership.role == "admin"
            )
        )

        entries = list(
            GroupMember.objects.filter(group=group)
            .select_related("user")
            .order_by("user__name", "pk")
        )

        available_users = []

        if permitted:
            available_users = [
                {
                    "id": person.pk,
                    "name": person.name,
                }
                for person in User.objects.exclude(
                    group_memberships__group=group
                ).order_by("name", "pk")
            ]

        return {
            "ok": True,
            "can_manage": permitted,
            "count": len(entries),
            "members": [
                {
                    "id": entry.user_id,
                    "name": entry.user.name,
                    "role": entry.role,
                    "is_creator": (
                        entry.user_id == group.created_by_id
                    ),
                    "is_self": (
                        entry.user_id == current_user.pk
                    ),
                    "profile": (
                        entry.user.profile_image.url
                        if entry.user.profile_image
                        else None
                    ),
                }
                for entry in entries
            ],
            "all_users": available_users,
        }

    def notify_members():
        layer = get_channel_layer()

        if layer:
            try:
                async_to_sync(layer.group_send)(
                    f"group_{group.pk}",
                    {"type": "chat_change"},
                )
            except Exception:
                logging.getLogger(__name__).exception(
                    "Group membership update delivery failed."
                )

        async_to_sync(broadcast_chat_activity)(
            True,
            group.pk,
        )

    if request.method == "POST":
        action = request.POST.get("action", "")

        if action == "create_group":
            return _member_chat_create_group(
                request,
                current_user,
                group_view_name="teamlead_group_chat_view",
            )

        if action in {
            "edit_message",
            "delete_for_me",
            "delete_for_everyone",
            "clear_chat",
        }:
            return chat_action(
                request,
                current_user,
                group,
                group=True,
            )

        if action not in {
            "add_member",
            "remove_member",
            "make_admin",
            "remove_admin",
        }:
            return _member_chat_error("Invalid action.")

        if not can_manage:
            return _member_chat_error(
                "Only the group creator or an admin "
                "can manage members.",
                403,
            )

        try:
            target_id = int(
                request.POST.get("user_id", "")
            )
        except (ValueError, TypeError):
            return _member_chat_error(
                "Select a valid member."
            )

        with transaction.atomic():
            # Serialize membership changes for this group.
            locked_group = (
                Group.objects.select_for_update()
                .get(pk=group.pk)
            )

            membership = get_object_or_404(
                GroupMember,
                group=group,
                user=current_user,
            )

            if (
                locked_group.created_by_id != current_user.pk
                and membership.role != "admin"
            ):
                return _member_chat_error(
                    "You no longer have permission "
                    "to manage this group.",
                    403,
                )

            if action == "add_member":
                target_user = get_object_or_404(
                    User,
                    pk=target_id,
                )

                _, created = (
                    GroupMember.objects.get_or_create(
                        group=group,
                        user=target_user,
                    )
                )

                notice = (
                    f"{target_user.name} added to the group."
                    if created
                    else f"{target_user.name} is already a member."
                )

            else:
                target = get_object_or_404(
                    GroupMember.objects.select_related("user"),
                    group=group,
                    user_id=target_id,
                )

                if target_id == locked_group.created_by_id:
                    return _member_chat_error(
                        "The group creator cannot be "
                        "removed or demoted."
                    )

                if target_id == current_user.pk:
                    return _member_chat_error(
                        "You cannot remove yourself or "
                        "change your own admin role here."
                    )

                if action == "remove_member":
                    member_count = (
                        GroupMember.objects.filter(
                            group=group
                        ).count()
                    )

                    if member_count <= 2:
                        return _member_chat_error(
                            "Keep at least two people "
                            "in the group."
                        )

                    name = target.user.name
                    target.delete()

                    notice = (
                        f"{name} removed from the group."
                    )

                else:
                    target.role = (
                        "admin"
                        if action == "make_admin"
                        else "member"
                    )

                    target.save(update_fields=["role"])

                    notice = (
                        f"{target.user.name} is now an admin."
                        if action == "make_admin"
                        else (
                            "Admin access removed for "
                            f"{target.user.name}."
                        )
                    )

            transaction.on_commit(notify_members)

        return JsonResponse({
            **member_state(),
            "message": notice,
        })

    if request.GET.get("members") == "1":
        return JsonResponse(member_state())

    messages_qs = (
        GroupMessage.objects.filter(group=group)
        .exclude(hidden_for=current_user)
        .select_related("sender")
        .order_by("timestamp", "pk")
    )

    if request.GET.get("messages") == "1":
        return JsonResponse({
            "ok": True,
            "items": [
                _member_chat_payload(message, True)
                for message in messages_qs
            ],
        })

    context = _member_chat_context(current_user)

    context.update({
        "user_role": "team_lead",
        "group": group,
        "messages": messages_qs,
        "members": (
            GroupMember.objects.filter(group=group)
            .select_related("user")
            .order_by("user__name", "pk")
        ),
        "all_users": (
            User.objects.exclude(
                group_memberships__group=group
            ).order_by("name", "pk")
        ),
        "can_manage_group": can_manage,
    })

    return render(
        request,
        "team_lead/teamlead_group_chat.html",
        context,
    )



def teammember_chat(request):
    # Check session-based login
    user_id = request.session.get("user_id")
    if not user_id:
        return redirect("login_view")

    current_user = get_object_or_404(User, id=user_id)

    # Users list excluding current user
    users = list(User.objects.exclude(id=current_user.id))
    users.sort(key=lambda u: u.name.lower())

    extra_contacts = ExtraContact.objects.all()
    groups = Group.objects.filter(memberships__user=current_user).distinct()

    # Handle Create Group from modal
    if request.method == "POST" and request.POST.get("action") == "create_group":
        group_name = request.POST.get("group_name")
        member_ids = request.POST.getlist("members")  # list of user ids

        if group_name:
            with transaction.atomic():
                # ✅ Create group with required created_by field
                group = Group.objects.create(name=group_name, created_by=current_user)

                # Add creator as group member
                GroupMember.objects.create(group=group, user=current_user)

                # Add other selected members
                for uid in member_ids:
                    user = User.objects.get(id=uid)
                    GroupMember.objects.get_or_create(group=group, user=user)

            messages.success(request, f"Group '{group_name}' created successfully!")
            return redirect("teammember_chat")
        else:
            messages.error(request, "Please provide a group name.")

    context = {
        "current_user": current_user,
        "users": users,
        "extra_contacts": extra_contacts,
        "groups": groups,
        "role": "teammember",
    }

    return render(request, "team_member/teammember_chat.html", context)

def get_or_create_room(user1, user2):
    
    if user1.id > user2.id:
        user1, user2 = user2, user1
    room, created = ChatRoom.objects.get_or_create(user1=user1, user2=user2)
    return room



from .models import ReportDateSchedule, ReportDefaultSchedule, TeamReportLeave

@never_cache
def teammember_dashboard(request):
    if (
        not request.session.get("user_id")
        or request.session.get("position") != "team_member"
    ):
        return redirect("login_view")

    # ✅ Fetch logged-in team member
    try:
        team_member = User.objects.get(
            id=request.session["user_id"]
        )
    except (User.DoesNotExist, ValueError, TypeError):
        request.session.flush()
        return redirect("login_view")

    team_name = team_member.team

    # =========================================================
    # 🕒 LOGIN TIME
    # =========================================================
    login_time_str = request.session.get("login_time")
    try:
        login_time = parse_datetime(login_time_str) if login_time_str else None
    except (ValueError, TypeError):
        login_time = None

    if login_time:
        if is_naive(login_time):
            login_time = make_aware(login_time)
        login_time = localtime(login_time)

    # =========================================================
    # 📅 TODAY'S DAY
    # Monday = 0
    # Tuesday = 1
    # ...
    # Saturday = 5
    # Sunday = 6
    # =========================================================
    current_datetime = localtime()
    today = current_datetime.date()
    current_day = today.weekday()

    # Use the lead of this member's team.
    # team_lead = None
    # if team_member.team_id:
    #     team_lead = User.objects.filter(
    #         team_id=team_member.team_id,
    #         job_Position__iexact="Team Lead",
    #     ).first()
    
    # Find the Team Lead assigned to this member's department.
    team_lead = None

    if team_member.department_id:
        team_lead = User.objects.filter(
            department_id=team_member.department_id,
            job_Position__iexact="Team Lead",
        ).order_by("id").first()


    today_leave = (
        TeamReportLeave.objects.filter(team_lead=team_lead, date=today).first()
        if team_lead else None
    )
    morning_on_leave = bool(today_leave and today_leave.morning_leave)
    evening_on_leave = bool(today_leave and today_leave.evening_leave)

    def get_today_schedule(report_type, on_leave):
        # This follows the same precedence as the Team Lead dashboard.
        if team_lead is None or on_leave:
            return None
        date_setting = ReportDateSchedule.objects.filter(
            team_lead=team_lead, date=today, report_type=report_type,
        ).first()
        if date_setting is not None:
            # An explicitly disabled date must not fall back to default timings.
            return date_setting if date_setting.is_active else None
        kinds = ("saturday", "regular") if today.weekday() == 5 else ("regular",)
        for kind in kinds:
            default_setting = ReportDefaultSchedule.objects.filter(
                team_lead=team_lead, effective_from__lte=today,
                day_kind=kind, report_type=report_type,
            ).order_by("-effective_from", "-id").first()
            if default_setting is not None:
                return default_setting if default_setting.is_active else None
        return None

    morning_setting = get_today_schedule("morning", morning_on_leave)
    evening_setting = get_today_schedule("evening", evening_on_leave)
    morning_start = morning_setting.start_time if morning_setting else None
    morning_end = morning_setting.end_time if morning_setting else None
    evening_start = evening_setting.start_time if evening_setting else None
    evening_end = evening_setting.end_time if evening_setting else None

    # =========================================================
    # 📝 HANDLE REPORT SUBMISSIONS
    # =========================================================
    if request.method == "POST":
        now_time = localtime().time()

        # =====================================================
        # 🌅 MORNING REPORT
        # =====================================================
        if "morning_submit" in request.POST:

            # No schedule configured for today
            if morning_on_leave:
                messages.warning(request, "Morning report is marked as leave/holiday today.")
            elif not morning_setting:
                messages.error(
                    request,
                    "Morning report submission is not available today."
                )

            elif is_within_time_range(
                morning_start,
                morning_end,
                now_time
            ):
                report_text = request.POST.get("morning_report", "").strip()
                status = request.POST.get("morning_status")

                if report_text and status in {"Pending", "In Progress", "Completed"}:
                    MorningReport.objects.create(
                        user=team_member,
                        department=(
                            str(team_member.department.name)
                            if team_member.department
                            else "Unassigned"
                        ),
                        team=(
                            str(team_member.team.name)
                            if team_member.team
                            else "Unassigned"
                        ),
                        report_text=report_text,
                        status=status,
                    )
                    _notify_hr_report_received(team_member, "morning")

                    messages.success(
                        request,
                        "Morning report submitted successfully."
                    )

                    return redirect("teammember_dashboard")

                else:
                    messages.error(
                        request,
                        "Please fill in all fields before submitting."
                    )

            else:
                messages.error(
                    request,
                    f"You can only submit morning reports between "
                    f"{morning_start.strftime('%I:%M %p')} and "
                    f"{morning_end.strftime('%I:%M %p')}."
                )

        # =====================================================
        # 🌇 EVENING REPORT
        # =====================================================
        elif "evening_submit" in request.POST:

            # No schedule configured for today
            if evening_on_leave:
                messages.warning(request, "Evening report is marked as leave/holiday today.")
            elif not evening_setting:
                messages.error(
                    request,
                    "Evening report submission is not available today."
                )

            elif is_within_time_range(
                evening_start,
                evening_end,
                now_time
            ):
                report_text = request.POST.get("evening_report", "").strip()
                status = request.POST.get("evening_status")

                if report_text and status in {"Pending", "In Progress", "Completed"}:
                    EveningReport.objects.create(
                        user=team_member,
                        department=(
                            str(team_member.department.name)
                            if team_member.department
                            else "Unassigned"
                        ),
                        team=(
                            str(team_member.team.name)
                            if team_member.team
                            else "Unassigned"
                        ),
                        report_text=report_text,
                        status=status,
                    )
                    _notify_hr_report_received(team_member, "evening")

                    messages.success(
                        request,
                        "Evening report submitted successfully."
                    )

                    return redirect("teammember_dashboard")

                else:
                    messages.error(
                        request,
                        "Please fill in all fields before submitting."
                    )

            else:
                messages.error(
                    request,
                    f"You can only submit evening reports between "
                    f"{evening_start.strftime('%I:%M %p')} and "
                    f"{evening_end.strftime('%I:%M %p')}."
                )

    if request.method == "POST":
        return redirect("teammember_dashboard")

    # =========================================================
    # 📊 FETCH REPORTS FROM LAST 24 HOURS
    # =========================================================
    report_cutoff = now() - timedelta(hours=24)

    morning_reports = list(MorningReport.objects.filter(
        user=team_member,
        created_at__gte=report_cutoff
    ).values(
        "report_text",
        "status",
        "created_at"
    ))

    for r in morning_reports:
        r["type"] = "Morning"

    evening_reports = list(EveningReport.objects.filter(
        user=team_member,
        created_at__gte=report_cutoff
    ).values(
        "report_text",
        "status",
        "created_at"
    ))

    for r in evening_reports:
        r["type"] = "Evening"

    # =========================================================
    # 🔄 COMBINE + SORT REPORTS
    # =========================================================
    all_reports = sorted(
        list(morning_reports) + list(evening_reports),
        key=lambda x: x["created_at"],
        reverse=True
    )

    # =========================================================
    # 📢 TEAM MEMBER ANNOUNCEMENTS
    # =========================================================
    announcements = Announcement.objects.filter(
        recipients__recipient=team_member,
        is_active=True,
        created_at__gte=now() - timedelta(hours=12)
    ).distinct().order_by("-created_at")

    # Seen is recorded only when the member selects an announcement card.
    # Loading the dashboard does not change read receipts.

    # =========================================================
    # 🧭 RENDER DASHBOARD
    # =========================================================
    return render(
        request,
        "team_member/teammember_dashboard.html",
        {
            "user": team_member,
            "team_name": team_name,
            "announcements": announcements,

            # Report availability
            "morning_allowed": (
                is_within_time_range(
                    morning_start,
                    morning_end
                )
                if morning_start and morning_end
                else False
            ),

            "evening_allowed": (
                is_within_time_range(
                    evening_start,
                    evening_end
                )
                if evening_start and evening_end
                else False
            ),

            # Login
            "login_time": login_time,

            # Reports
            "all_reports": all_reports,

            # Morning timing
            "morning_start": morning_start,
            "morning_end": morning_end,

            # Evening timing
            "evening_start": evening_start,
            "evening_end": evening_end,

            # Optional extra context
            "current_day": current_day,
            "team_lead": team_lead,
            "morning_on_leave": morning_on_leave,
            "evening_on_leave": evening_on_leave,
        },
    )


@never_cache
def teamlead_reports(request):
    """Team lead report list, daily holiday rows, and matching Excel export."""
    if (
        not request.session.get("user_id")
        or request.session.get("position") != "team_lead"
    ):
        return redirect("index")

    team_lead = get_object_or_404(User, id=request.session["user_id"])
    report_tab = request.GET.get("tab", "members")
    if report_tab not in ("my", "members"):
        report_tab = "members"

    show_all = request.GET.get("all") == "1"
    filter_date = None
    filter_date_str = request.GET.get("date")
    if filter_date_str:
        try:
            filter_date = datetime.strptime(filter_date_str, "%Y-%m-%d").date()
        except ValueError:
            messages.error(request, "Invalid date format.")
            return redirect("teamlead_reports")

    report_date = filter_date or localtime().date()
    if report_tab == "my":
        report_filters = {"user": team_lead}
    elif team_lead.department_id:
        report_filters = {
            "user__department_id": team_lead.department_id,
            "user__job_Position__iexact": "Team Member",
        }
    else:
        # No department assigned: do not show other members' reports.
        report_filters = {"user__id__in": []}

    morning_reports = MorningReport.objects.filter(
        **report_filters
    ).select_related(
        "user", "user__branch"
    ).order_by("-created_at")

    evening_reports = EveningReport.objects.filter(
        **report_filters
    ).select_related(
        "user", "user__branch"
    ).order_by("-created_at")

    report_day_leave = None
    holiday_users = []
    if not show_all:
        morning_reports = morning_reports.filter(created_at__date=report_date)
        evening_reports = evening_reports.filter(created_at__date=report_date)
        report_day_leave = TeamReportLeave.objects.filter(
            team_lead=team_lead, date=report_date
        ).first()
        if report_day_leave and (
            report_day_leave.morning_leave or report_day_leave.evening_leave
        ):
            if report_tab == "my":
                holiday_users = [team_lead]
            elif team_lead.department_id:
                holiday_users = list(
                    User.objects.filter(
                        department_id=team_lead.department_id,
                        job_Position__iexact="Team Member",
                    ).exclude(
                        pk=team_lead.pk
                    ).select_related("department", "branch").order_by("name")
                )

    if request.GET.get("export") in ("daily", "monthly"):
        export_period = request.GET.get("export")

        if export_period == "monthly":
            month_value = (
                request.GET.get("month")
                or report_date.strftime("%Y-%m")
            )

            try:
                selected_month = datetime.strptime(
                    month_value, "%Y-%m"
                ).date()
            except ValueError:
                messages.error(request, "Invalid month format.")
                return redirect("teamlead_reports")

            from calendar import monthrange

            export_start_date = selected_month.replace(day=1)
            export_end_date = selected_month.replace(
                day=monthrange(
                    selected_month.year,
                    selected_month.month
                )[1]
            )
            export_label = selected_month.strftime("%Y-%m")

        else:
            export_start_date = report_date
            export_end_date = report_date
            export_label = report_date.strftime("%Y-%m-%d")

        # Apply the selected date/month independently of Show All.
        export_filters = dict(report_filters)
        export_filters["created_at__date__range"] = (
            export_start_date,
            export_end_date,
        )

        export_morning_reports = (
            MorningReport.objects.filter(**export_filters)
            .select_related("user")
            .order_by("-created_at")
        )

        export_evening_reports = (
            EveningReport.objects.filter(**export_filters)
            .select_related("user")
            .order_by("-created_at")
        )

        wb = Workbook()
        ws = wb.active
        ws.title = (
            "My Reports"
            if report_tab == "my"
            else "Team Members Reports"
        )

        ws.append([
            "Date", "Time", "Report Type", "Name",
            "Department", "Report", "Status",
        ])

        for reports, report_type in (
            (export_morning_reports, "Morning"),
            (export_evening_reports, "Evening"),
        ):
            for report in reports:
                report_time = localtime(report.created_at)

                ws.append([
                    report_time.strftime("%Y-%m-%d"),
                    report_time.strftime("%I:%M %p"),
                    report_type,
                    str(report.user.name),
                    str(report.department or ""),
                    str(report.report_text or ""),
                    str(report.status or ""),
                ])

        # Include the relevant holiday rows in the selected period.
        if report_tab == "my":
            export_holiday_users = [team_lead]
        elif team_lead.department_id:
            export_holiday_users = list(
                User.objects.filter(
                    department_id=team_lead.department_id,
                    job_Position__iexact="Team Member",
                ).exclude(
                    pk=team_lead.pk
                ).order_by("name")
            )
        else:
            export_holiday_users = []

        export_leaves = TeamReportLeave.objects.filter(
            team_lead=team_lead,
            date__range=(
                export_start_date,
                export_end_date,
            ),
        ).order_by("date")

        for leave in export_leaves:
            for report_type, is_holiday in (
                ("Morning", leave.morning_leave),
                ("Evening", leave.evening_leave),
            ):
                if is_holiday:
                    for person in export_holiday_users:
                        ws.append([
                            leave.date.strftime("%Y-%m-%d"),
                            "",
                            report_type,
                            str(person.name),
                            (
                                str(person.department.name)
                                if person.department else ""
                            ),
                            leave.reason or "Holiday",
                            "Holiday",
                        ])

        for cell in ws[1]:
            cell.alignment = Alignment(
                horizontal="center",
                vertical="center",
            )

        for row in ws.iter_rows(
            min_row=2, min_col=6, max_col=6
        ):
            for cell in row:
                cell.alignment = Alignment(
                    wrap_text=True,
                    vertical="top",
                )

        for column, width in enumerate(
            [15, 12, 14, 22, 22, 50, 16],
            start=1,
        ):
            ws.column_dimensions[
                get_column_letter(column)
            ].width = width

        response = HttpResponse(
            content_type=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            )
        )

        base_filename = (
            "my_reports"
            if report_tab == "my"
            else "team_members_reports"
        )

        filename = f"{base_filename}_{export_label}.xlsx"

        response["Content-Disposition"] = (
            f'attachment; filename="{filename}"'
        )

        wb.save(response)
        return response


    return render(
        request,
        "team_lead/teamlead_reports.html",
        {
            "morning_reports": morning_reports,
            "evening_reports": evening_reports,
            "show_all": show_all,
            "filter_date": filter_date,
            "report_tab": report_tab,
            "report_date": report_date,
            "report_day_leave": report_day_leave,
            "holiday_users": holiday_users,
        },
    )


@never_cache
def teamlead_project_assigning(request):
    if not request.session.get("user_id") or request.session.get("position") != "team_lead":
        return redirect("index")

    team_lead = get_object_or_404(User, id=request.session["user_id"])

    # Show only Team Members from the logged-in Team Lead's department.
    team_members = User.objects.filter(
        department_id=team_lead.department_id,
        job_Position__iexact="Team Member"
    ).exclude(id=team_lead.id)

    if not team_lead.department_id:
        team_members = User.objects.none()

    if request.method == "POST":
        if not team_lead.department_id:
            messages.error(
                request,
                "Your account is not assigned to a department. Please contact Admin."
            )
            return redirect("teamlead_project_assigning")

        assignee = get_object_or_404(
            team_members,
            pk=request.POST.get("assign_to")
        )

        project = ProjectAssign.objects.create(
            department=team_lead.department,
            assign_to=assignee,
            assigned_by=team_lead,
            work_name=request.POST.get("work_name"),
            work_type=request.POST.get("work_type"),
            category=request.POST.get("category"),
            description=request.POST.get("description"),
            deadline=request.POST.get("deadline") or None,
            additional_notes=request.POST.get("additional_notes"),
            color_preference=request.POST.get("color_preference"),
            content_example=request.POST.get("content_example"),
            priority=request.POST.get("priority"),
        )

        for file in request.FILES.getlist("upload_file[]"):
            ProjectFile.objects.create(project=project, file=file)

        for image in request.FILES.getlist("upload_image[]"):
            ProjectImage.objects.create(project=project, image=image)

        messages.success(request, "Project assigned successfully.")
        return redirect("teamlead_project_assigning")

    projects = ProjectAssign.objects.filter(
        assigned_by=team_lead
    ).order_by("-assigned_date", "-pk")

    return render(request, "team_lead/teamlead_project_assigning.html", {
        "team_lead": team_lead,
        "team_members": team_members,
        "projects": projects,
    })




def project_assign_edit(request, pk):
    if not request.session.get("user_id") or request.session.get("position") != "team_lead":
        return redirect("index")
    team_lead = get_object_or_404(User, pk=request.session["user_id"])
    project = get_object_or_404(ProjectAssign, id=pk, assigned_by=team_lead)
    
    # Master Admin → Team Lead project status update only.
    if request.method == "POST" and request.POST.get("mode") == "status":

        # Only projects directly assigned to this Team Lead.
        if project.assign_to_id != team_lead.pk:
            messages.error(
                request,
                "You cannot update the status of this project."
            )
            return redirect("teamlead_project_assigning")

        new_status = request.POST.get("status", "").strip()

        if new_status not in dict(ProjectAssign.STATUS_CHOICES):
            messages.error(request, "Invalid project status.")
            return redirect("teamlead_project_assigning")

        old_status = project.status
        project.status = new_status
        project.save(update_fields=["status"])

        messages.success(
            request,
            f"Project status updated from {old_status} to {new_status}."
        )

        return redirect("teamlead_project_assigning")

    team_members = User.objects.filter(
        department_id=team_lead.department_id,
        job_Position__iexact="Team Member"
    ).exclude(id=team_lead.id)

    if not team_lead.department_id:
        team_members = User.objects.none()
    

    if request.method == "POST":
        # project.department = get_object_or_404(Department, pk=request.POST.get("department"))
        # project.assign_to = get_object_or_404(team_members, pk=request.POST.get("assign_to"))
        if not team_lead.department_id:
            messages.error(
                request,
                "Your account is not assigned to a department. Please contact Admin."
            )
            return redirect("teamlead_project_assigning")

        project.department = team_lead.department
        project.assign_to = get_object_or_404(
            team_members,
            pk=request.POST.get("assign_to")
        )
        project.work_name = request.POST.get("work_name")
        project.work_type = request.POST.get("work_type")
        project.category = request.POST.get("category")
        project.description = request.POST.get("description")

        deadline = request.POST.get("deadline")
        project.deadline = deadline if deadline else None

        project.additional_notes = request.POST.get("additional_notes")
        project.color_preference = request.POST.get("color_preference")
        project.content_example = request.POST.get("content_example")
        project.priority = request.POST.get("priority")
        project.save()

        # ✅ Save new files (without removing old ones)
        for file in request.FILES.getlist("upload_file[]"):
            ProjectFile.objects.create(project=project, file=file)

        # ✅ Save new images (without removing old ones)
        for image in request.FILES.getlist("upload_image[]"):
            ProjectImage.objects.create(project=project, image=image)

        messages.success(request, "Project updated successfully.")

        return redirect("teamlead_project_assigning")

    return render(request, "team_lead/teamlead_project_assigning.html", {
        "project": project,
        "team_lead": team_lead,
        "projects": ProjectAssign.objects.filter(assigned_by=team_lead).order_by("-assigned_date", "-pk"),
        "team_members": team_members,
    })

@never_cache
@require_http_methods(["DELETE"])
def project_assign_delete(request, pk):
    if not request.session.get("user_id") or request.session.get("position") != "team_lead":
        return JsonResponse({"ok": False, "message": "Please sign in again."}, status=403)
    team_lead = get_object_or_404(User, pk=request.session["user_id"])
    project = get_object_or_404(ProjectAssign, id=pk, assigned_by=team_lead)
    project.delete()
    return JsonResponse({"ok": True, "message": "Project deleted successfully."})


def update_project_status(request, pk):
    user_id = request.session.get("user_id")  
    if not user_id:
        messages.error(request, "You must be logged in to update status.")
        return redirect("index")  # or your login page

    user = get_object_or_404(User, id=user_id)
    project = get_object_or_404(ProjectAssign, pk=pk, assign_to=user)

    if request.method == "POST":
        new_status = request.POST.get("status")
        if new_status in dict(ProjectAssign.STATUS_CHOICES):
            project.status = new_status
            project.save()
            messages.success(request, f"Project status updated to {new_status}")
        else:
            messages.error(request, "Invalid status selected.")

    return redirect("teammember_project")


from urllib.parse import urlencode
from django.db.models import Q
from django.core.paginator import Paginator
from django.http import HttpResponseBadRequest, JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST


@never_cache
def teamlead_notepad(request):
    user_id = request.session.get("user_id")
    if not user_id or request.session.get("position") != "team_lead":
        return redirect("index")
    user = get_object_or_404(User, pk=user_id)
    owned = Notepad.objects.filter(user=user)
    params = request.POST if request.method == "POST" else request.GET
    query = params.get("q", "").strip()[:200]
    sort = params.get("sort", "updated")
    orderings = {"updated": ("-updated_at", "-id"), "created": ("-created_at", "-id"), "title": ("title", "id")}
    if sort not in orderings:
        sort = "updated"
    notes = owned
    if query:
        notes = notes.filter(Q(title__icontains=query) | Q(content__icontains=query))
    page_obj = Paginator(notes.order_by(*orderings[sort]), 4).get_page(params.get("page"))
    selected_id = request.POST.get("note_id") if request.method == "POST" else None
    note = None
    if selected_id:
        try:
            selected_id = int(selected_id)
        except (ValueError, TypeError):
            return HttpResponseBadRequest("Invalid note ID.")
        note = get_object_or_404(owned, pk=selected_id)
    error = ""
    title = note.title if note else ""
    content = (note.content or "") if note else ""
    if request.method == "POST":
        title = request.POST.get("title", "").strip() or "Untitled"
        content = request.POST.get("content", "")
        if len(title) > 255:
            error = "Title must be 255 characters or fewer."
        elif not content.strip():
            error = "Write some content before saving the note."
        else:
            if note:
                note.title, note.content = title, content
                note.save()
                if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse({
                        "ok": True, "id": note.pk, "title": note.title,
                        "content": note.content or "",
                        "updated_at": timezone.localtime(note.updated_at).strftime("%d %b %Y, %I:%M %p"),
                    })
                messages.success(request, "Note updated successfully.")
            else:
                note = Notepad.objects.create(user=user, title=title, content=content)
                messages.success(request, "Note created successfully.")
            return redirect(reverse("teamlead_notepad") + "?" + urlencode({
                "q": query if selected_id else "", "sort": sort if selected_id else "updated", "page": page_obj.number if selected_id else 1,
            }))
    if error and selected_id and request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": False, "message": error}, status=400)
    response = render(request, "team_lead/teamlead_notepad.html", {
        "note": None, "page_obj": page_obj, "query": query, "sort": sort,
        "form_title": title if not selected_id else "", "form_content": content if not selected_id else "", "note_error": error,
        "total_notes": owned.count(),
    })
    if error:
        response.status_code = 400
    return response


@never_cache
@require_http_methods(["DELETE"])
def teamlead_notepad_delete(request, pk):
    user_id = request.session.get("user_id")
    if not user_id or request.session.get("position") != "team_lead":
        return JsonResponse({"ok": False, "message": "Please sign in again."}, status=403)
    user = get_object_or_404(User, pk=user_id)
    note = get_object_or_404(Notepad, pk=pk, user=user)
    note.delete()
    return JsonResponse({"ok": True, "message": "Note deleted successfully."})

from urllib.parse import urlencode
from django.db.models import Q
from django.core.paginator import Paginator
from django.http import HttpResponseBadRequest, JsonResponse
from django.urls import reverse
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib import messages
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

@never_cache
def teammember_notepad(request):
    user_id = request.session.get("user_id")
    if not user_id or request.session.get("position") != "team_member":
        return redirect("index")
    user = get_object_or_404(User, pk=user_id)
    owned = Notepad.objects.filter(user=user)
    params = request.POST if request.method == "POST" else request.GET
    query = params.get("q", "").strip()[:200]
    sort = params.get("sort", "updated")
    orderings = {"updated": ("-updated_at", "-id"), "created": ("-created_at", "-id"), "title": ("title", "id")}
    if sort not in orderings:
        sort = "updated"
    notes = owned
    if query:
        notes = notes.filter(Q(title__icontains=query) | Q(content__icontains=query))
    page_obj = Paginator(notes.order_by(*orderings[sort]), 4).get_page(params.get("page"))
    selected_id = request.POST.get("note_id") if request.method == "POST" else None
    note = None
    if selected_id:
        try:
            selected_id = int(selected_id)
        except (ValueError, TypeError):
            return HttpResponseBadRequest("Invalid note ID.")
        note = get_object_or_404(owned, pk=selected_id)
    error = ""
    title = note.title if note else ""
    content = (note.content or "") if note else ""
    if request.method == "POST":
        title = request.POST.get("title", "").strip() or "Untitled"
        content = request.POST.get("content", "")
        if len(title) > 255:
            error = "Title must be 255 characters or fewer."
        elif not content.strip():
            error = "Write some content before saving the note."
        else:
            if note:
                note.title, note.content = title, content
                note.save()
                if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse({
                        "ok": True, "id": note.pk, "title": note.title,
                        "content": note.content or "",
                        "updated_at": timezone.localtime(note.updated_at).strftime("%d %b %Y, %I:%M %p"),
                    })
                messages.success(request, "Note updated successfully.")
            else:
                note = Notepad.objects.create(user=user, title=title, content=content)
                messages.success(request, "Note created successfully.")
            return redirect(reverse("teammember_notepad") + "?" + urlencode({
                "q": query if selected_id else "", "sort": sort if selected_id else "updated", "page": page_obj.number if selected_id else 1,
            }))
    if error and selected_id and request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": False, "message": error}, status=400)
    response = render(request, "team_member/teammember_notepad.html", {
        "note": None, "page_obj": page_obj, "query": query, "sort": sort,
        "form_title": title if not selected_id else "", "form_content": content if not selected_id else "", "note_error": error,
        "total_notes": owned.count(),
    })
    if error:
        response.status_code = 400
    return response

@never_cache
@require_http_methods(["DELETE"])
def teammember_notepad_delete(request, pk):
    user_id = request.session.get("user_id")
    if not user_id or request.session.get("position") != "team_member":
        return JsonResponse({"ok": False, "message": "Please sign in again."}, status=403)
    user = get_object_or_404(User, pk=user_id)
    note = get_object_or_404(Notepad, pk=pk, user=user)
    note.delete()
    return JsonResponse({"ok": True, "message": "Note deleted successfully."})

from django.shortcuts import redirect, get_object_or_404
from django.views.decorators.cache import never_cache
from .models import Client

@never_cache
def teamlead_profile(request):
    user_id = request.session.get("user_id")
    if not user_id:
        return redirect("index")

    user = get_object_or_404(User, id=user_id)

    if request.method == "POST":
        action = request.POST.get("action")

        # AJAX Profile Image Update
        if action == "edit_profile" and request.FILES.get("profile_image"):
            user.profile_image = request.FILES["profile_image"]
            user.save()
            return JsonResponse({
                "success": True,
                "image_url": user.profile_image.url
            })

        # Normal form update for other details
        elif action == "edit_profile":
            user.name = request.POST.get("name")
            user.email = request.POST.get("email")
            user.phone = request.POST.get("phone")
            user.work_location = _retain_work_location(user.work_location, request.POST.get("work_location"))
            user.save()
            messages.success(request, "Profile updated successfully!")
            return redirect("teamlead_profile")

    # Render page
    response = render(request, "team_lead/teamlead_profile.html", {"user": user})
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    return response

@never_cache
def teamlead_client_details(request):
    if request.session.get("position") != "team_lead":
        return redirect("index")

    user_id = request.session.get("user_id")

    if not user_id:
        return redirect("index")

    user = get_object_or_404(User, pk=user_id)

    clients = Client.objects.filter(
        team_lead=user
    ).order_by("-created_at", "-id")

    context = {
        "user": user,
        "clients": clients,
        "total_clients": clients.count(),
        "active_clients": clients.filter(status="active").count(),
        "inactive_clients": clients.filter(status="inactive").count(),
    }

    return render(
        request,
        "team_lead/teamlead_client_details.html",
        context
    )


@require_POST
def teamlead_add_client(request):

    # 1. Team Lead session validation
    if request.session.get("position") != "team_lead":
        return JsonResponse({
            "success": False,
            "message": "Unauthorized access."
        }, status=403)

    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse({
            "success": False,
            "message": "Session expired. Please login again."
        }, status=401)

    user = get_object_or_404(EmployeeUser, pk=user_id)

    # 2. Get submitted form data
    data = request.POST

    client_name = data.get("client_name", "").strip()
    company_name = data.get("company_name", "").strip()
    contact_person = data.get("contact_person", "").strip()
    email = data.get("email", "").strip()
    phone_number = data.get("phone_number", "").strip()
    address = data.get("address", "").strip()
    branch = data.get("branch", "").strip()
    project_details = data.get("project_details", "").strip()
    status = data.get("status", "active").strip() or "active"

    # 3. Required field validation
    required_fields = {
        "client_name": client_name,
        "company_name": company_name,
        "contact_person": contact_person,
        "email": email,
        "phone_number": phone_number,
        "address": address,
        "branch": branch,
    }

    errors = {}

    for field, value in required_fields.items():
        if not value:
            errors[field] = "This field is required."

    if errors:
        return JsonResponse({
            "success": False,
            "message": "Please fill all required fields.",
            "errors": errors
        }, status=400)

    # 4. Create client with logged-in Team Lead
    client = Client(
        team_lead=user,
        client_name=client_name,
        company_name=company_name,
        contact_person=contact_person,
        email=email,
        phone_number=phone_number,
        address=address,
        branch=branch,
        project_details=project_details,
        status=status,
    )

    # 5. Model-level validation
    try:
        client.full_clean()
        client.save()

    except ValidationError as exc:
        if hasattr(exc, "message_dict"):
            errors = {
                field: messages[0]
                for field, messages in exc.message_dict.items()
            }
        else:
            errors = {"__all__": exc.messages[0]}

        return JsonResponse({
            "success": False,
            "message": "Please check the submitted details.",
            "errors": errors
        }, status=400)

    # 6. Return saved client details
    return JsonResponse({
        "success": True,
        "message": "Client added successfully!",
        "client": {
            "id": client.id,
            "client_name": client.client_name,
            "company_name": client.company_name,
            "contact_person": client.contact_person,
            "email": client.email,
            "phone_number": client.phone_number,
            "address": client.address,
            "branch": client.branch,
            "branch_display": client.get_branch_display(),
            "project_details": client.project_details,
            "status": client.status,
            "status_display": client.get_status_display(),
        }
    }, status=201)


@require_GET
def teamlead_view_client(request, pk):

    # Team Lead session validation
    if request.session.get("position") != "team_lead":
        return JsonResponse({
            "success": False,
            "message": "Unauthorized access."
        }, status=403)

    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse({
            "success": False,
            "message": "Session expired. Please login again."
        }, status=401)

    user = get_object_or_404(EmployeeUser, pk=user_id)

    # Only allow the logged-in Team Lead to view their own clients
    client = get_object_or_404(
        Client,
        pk=pk,
        team_lead=user
    )

    return JsonResponse({
        "success": True,
        "client": {
            "id": client.id,
            "client_name": client.client_name,
            "company_name": client.company_name,
            "contact_person": client.contact_person,
            "email": client.email,
            "phone_number": client.phone_number,
            "address": client.address,
            "branch": client.branch,
            "branch_display": client.get_branch_display(),
            "project_details": client.project_details,
            "status": client.status,
            "status_display": client.get_status_display(),
        }
    })


@require_POST
def teamlead_edit_client(request, pk):

    if request.session.get("position") != "team_lead":
        return JsonResponse({
            "success": False,
            "message": "Unauthorized access."
        }, status=403)

    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse({
            "success": False,
            "message": "Session expired. Please login again."
        }, status=401)

    user = get_object_or_404(EmployeeUser, pk=user_id)

    client = get_object_or_404(
        Client,
        pk=pk,
        team_lead=user
    )

    data = request.POST

    client.client_name = data.get("client_name", "").strip()
    client.company_name = data.get("company_name", "").strip()
    client.contact_person = data.get("contact_person", "").strip()
    client.email = data.get("email", "").strip()
    client.phone_number = data.get("phone_number", "").strip()
    client.address = data.get("address", "").strip()
    client.branch = data.get("branch", "").strip()
    client.project_details = data.get("project_details", "").strip()
    client.status = data.get("status", "").strip()

    try:
        client.full_clean()
        client.save()

    except ValidationError as exc:
        if hasattr(exc, "message_dict"):
            errors = {
                field: messages[0]
                for field, messages in exc.message_dict.items()
            }
        else:
            errors = {"__all__": exc.messages[0]}

        return JsonResponse({
            "success": False,
            "message": "Please check the submitted details.",
            "errors": errors
        }, status=400)

    return JsonResponse({
        "success": True,
        "message": "Client updated successfully!",
        "client": {
            "id": client.id,
            "client_name": client.client_name,
            "company_name": client.company_name,
            "contact_person": client.contact_person,
            "email": client.email,
            "phone_number": client.phone_number,
            "address": client.address,
            "branch": client.branch,
            "branch_display": client.get_branch_display(),
            "project_details": client.project_details,
            "status": client.status,
            "status_display": client.get_status_display(),
        }
    })



@require_http_methods(["DELETE"])
def teamlead_delete_client(request, pk):

    if request.session.get("position") != "team_lead":
        return JsonResponse({
            "success": False,
            "message": "Unauthorized access."
        }, status=403)

    user_id = request.session.get("user_id")

    if not user_id:
        return JsonResponse({
            "success": False,
            "message": "Session expired. Please login again."
        }, status=401)

    user = get_object_or_404(EmployeeUser, pk=user_id)

    client = get_object_or_404(
        Client,
        pk=pk,
        team_lead=user
    )

    client.delete()

    return JsonResponse({
        "success": True,
        "message": "Client deleted successfully!",
        "client_id": pk
    })



@never_cache
@require_GET
def teammember_announcements(request):

    user = _announcement_role_user(
        request, "team_member"
    )

    if user is None:
        return redirect("index")

    recipients = _announcement_inbox(user)

    source = request.GET.get("source", "lead")

    if source not in {"lead", "admin", "hr"}:
        source = "lead"

    # TEAM LEAD ANNOUNCEMENTS

    lead_rows = recipients.filter(
        announcement__is_admin_announcement=False,
        announcement__is_master_admin_announcement=False,
        sender_role="team lead"
    )

    # ADMIN + MASTER ADMIN ANNOUNCEMENTS

    admin_rows = recipients.filter(
        Q(announcement__is_admin_announcement=True)
        | Q(
            announcement__is_master_admin_announcement=True
        )
    )

    # HR ANNOUNCEMENTS

    hr_rows = recipients.filter(
        announcement__is_admin_announcement=False,
        announcement__is_master_admin_announcement=False,
        sender_role__in=[
            "hr", "hr_team", "hr team"
        ]
    )

    sources = {
        "lead": lead_rows,
        "admin": admin_rows,
        "hr": hr_rows,
    }

    selected = sources[source]

    page_obj = Paginator(
        selected.order_by(
            "-announcement__created_at", "-pk"
        ), 10
    ).get_page(request.GET.get("page"))

    return render(
        request,
        "team_member/teammember_announcements.html",
        {
            "user": user,
            "page_obj": page_obj,

            "unread_count": recipients.filter(
                read_at__isnull=True
            ).count(),

            "announcement_source": source,

            "lead_announcement_count": lead_rows.filter(
                read_at__isnull=True
            ).count(),

            "admin_announcement_count": admin_rows.filter(
                read_at__isnull=True
            ).count(),

            "hr_announcement_count": hr_rows.filter(
                read_at__isnull=True
            ).count(),
        }
    )
@never_cache
@require_http_methods(["DELETE"])
def teamlead_announcement_delete(request, pk):
    if request.session.get("position") != "team_lead" or not request.session.get("user_id"):
        return JsonResponse({"ok": False, "message": "Please sign in again."}, status=403)
    team_lead = User.objects.filter(pk=request.session["user_id"]).first()
    if team_lead is None:
        return JsonResponse({"ok": False, "message": "Please sign in again."}, status=403)

    announcement = Announcement.objects.filter(
        id=pk, created_by=team_lead, is_active=True
    ).first()
    if announcement is None:
        return JsonResponse({"ok": False, "message": "Announcement not found."}, status=404)

    # Soft delete, same as before.
    announcement.is_active = False
    announcement.save(update_fields=["is_active"])

    from .notification_signals import queue_announcement_recipient_notifications
    queue_announcement_recipient_notifications(announcement.pk, event_type="deleted")

    return JsonResponse({"ok": True, "message": "Announcement deleted successfully."})

@never_cache
@require_POST
def teammember_announcement_seen(request, pk):
    """Opening a member's own announcement records its first read time."""
    member = _announcement_role_user(request, "team_member")
    if member is None:
        return JsonResponse({"ok": False, "message": "Please sign in again."}, status=403)
    user_id = member.pk
    recipients = _announcement_inbox(member)
    row = get_object_or_404(
        recipients.select_related("announcement", "announcement__created_by"),
        announcement_id=pk,
    )
    # Keep the first read timestamp; repeated views must not overwrite it.
    first_seen = recipients.filter(announcement_id=pk, read_at__isnull=True).update(read_at=timezone.now())
    if (
        first_seen
        and not row.announcement.is_admin_announcement
        and not row.announcement.is_master_admin_announcement
        and row.sender_role == "team lead"
    ):
        from .admin_notification_events import admin_announcement_was_seen
        admin_announcement_was_seen(row.announcement, member)
    if first_seen and (
        row.announcement.is_admin_announcement
        or row.announcement.is_master_admin_announcement
    ):        
        member = get_object_or_404(User, pk=user_id)
    TeamLeadNotification.objects.get_or_create(
            event_key=f"announcement-seen:{pk}:{user_id}",
            defaults={
                "recipient": row.announcement.created_by, "kind": "announcement",
                "title": "Announcement seen",
                "message": f"{member.name} saw your announcement: {row.announcement.title}",
                "url": reverse("teamlead_announcements"),
            },
        )
    announcement = row.announcement
    author_name = announcement.author_name
    created = timezone.localtime(announcement.created_at).strftime("%d %b %Y, %I:%M %p")
    return JsonResponse({
        "ok": True,
        "title": announcement.title or "Team Announcement",
        "message": announcement.message,
        "meta": f"Posted by {author_name} · {created}",
        "unread_count": recipients.filter(read_at__isnull=True).count(),
    })


from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET


@never_cache
@require_GET
def teammember_google_meet(request):
    user_id = request.session.get("user_id")
    if not user_id or request.session.get("position") != "team_member":
        return redirect("index")

    user = get_object_or_404(User, pk=user_id)

    meetings = GoogleMeeting.objects.filter(
        participants=user,
    ).select_related(
        "created_by",
    ).prefetch_related(
        "participants",
    ).distinct().order_by(
        "-date", "-time", "-id",
    )
    return render(request, "team_member/teammember_google_meet.html", {
        "user": user,
        "meetings": meetings,
    })


from datetime import datetime
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.timezone import localtime
from django.views.decorators.cache import never_cache
from openpyxl import Workbook
from openpyxl.styles import Alignment
from openpyxl.utils import get_column_letter


@never_cache
def teammember_reports(request):
    """Current member reports, team holidays, and matching Excel export."""
    if (
        not request.session.get("user_id")
        or request.session.get("position") != "team_member"
    ):
        return redirect("index")
    user = get_object_or_404(
        User.objects.select_related("department", "branch"),
        id=request.session["user_id"]
    )
    report_tab = "my"
    # Resolve the same team lead used by the existing Member dashboard.
    team_lead = None
    if user.team_id:
        team_lead = User.objects.filter(
            team_id=user.team_id, job_Position__iexact="Team Lead",
        ).first()

    show_all = request.GET.get("all") == "1" and not request.GET.get("date")
    filter_date = None
    filter_date_str = request.GET.get("date")
    if filter_date_str:
        try:
            filter_date = datetime.strptime(filter_date_str, "%Y-%m-%d").date()
        except ValueError:
            messages.error(request, "Invalid date format.")
            return redirect("teammember_reports")

    report_date = filter_date or localtime().date()
    report_filters = {"user": user}

    morning_reports = MorningReport.objects.filter(
        **report_filters
    ).select_related(
        "user", "user__branch"
    ).order_by("-created_at")

    evening_reports = EveningReport.objects.filter(
        **report_filters
    ).select_related(
        "user", "user__branch"
    ).order_by("-created_at")

    report_day_leave = None
    holiday_users = []
    if not show_all:
        morning_reports = morning_reports.filter(created_at__date=report_date)
        evening_reports = evening_reports.filter(created_at__date=report_date)
        if team_lead:
            report_day_leave = TeamReportLeave.objects.filter(
                team_lead=team_lead, date=report_date
            ).first()
        if report_day_leave and (
            report_day_leave.morning_leave or report_day_leave.evening_leave
        ):
            holiday_users = [user]


    export_type = request.GET.get("export")

    if export_type in ("daily", "monthly"):
        import calendar

        export_morning = MorningReport.objects.filter(
            user=user
        ).select_related("user").order_by("created_at")

        export_evening = EveningReport.objects.filter(
            user=user
        ).select_related("user").order_by("created_at")

        if export_type == "daily":
            export_date_str = request.GET.get("date")

            try:
                export_date = (
                    datetime.strptime(export_date_str, "%Y-%m-%d").date()
                    if export_date_str
                    else report_date
                )
            except ValueError:
                return HttpResponse("Invalid export date.", status=400)

            export_morning = export_morning.filter(
                created_at__date=export_date
            )
            export_evening = export_evening.filter(
                created_at__date=export_date
            )

            export_leave = TeamReportLeave.objects.filter(
                team_lead=team_lead,
                date=export_date
            ).first() if team_lead else None

            filename = f"my_reports_{export_date:%Y-%m-%d}.xlsx"

        else:
            month_str = request.GET.get("month", "")

            try:
                month_start = datetime.strptime(
                    month_str, "%Y-%m"
                ).date()

                month_end = month_start.replace(
                    day=calendar.monthrange(
                        month_start.year, month_start.month
                    )[1]
                )
            except ValueError:
                return HttpResponse("Invalid export month.", status=400)

            export_morning = export_morning.filter(
                created_at__date__range=(month_start, month_end)
            )
            export_evening = export_evening.filter(
                created_at__date__range=(month_start, month_end)
            )

            export_leave = None

            filename = f"my_reports_{month_str}.xlsx"

        wb = Workbook()
        ws = wb.active
        ws.title = "My Reports"

        ws.append([
            "Date", "Time", "Report Type", "Name",
             "Department", "Report", "Status",
        ])

        for reports, report_type in (
            (export_morning, "Morning"),
            (export_evening, "Evening"),
        ):
            for report in reports:
                report_time = localtime(report.created_at)

                ws.append([
                    report_time.strftime("%Y-%m-%d"),
                    report_time.strftime("%I:%M %p"),
                    report_type,
                    str(report.user.name),
                    str(report.department or ""),
                    str(report.report_text or ""),
                    str(report.status or ""),
                ])

        if export_type == "daily" and export_leave:
            for report_type, is_holiday in (
                ("Morning", export_leave.morning_leave),
                ("Evening", export_leave.evening_leave),
            ):
                if is_holiday:
                    ws.append([
                        export_date.strftime("%Y-%m-%d"),
                        "",
                        report_type,
                        str(user.name),
                        str(user.team.name) if user.team else "",
                        str(user.department.name) if user.department else "",
                        export_leave.reason or "Holiday",
                        "Holiday",
                    ])

        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and cell.value.startswith(
                    ("=", "+", "-", "@")
                ):
                    cell.value = "'" + cell.value

        for cell in ws[1]:
            cell.alignment = Alignment(
                horizontal="center",
                vertical="center"
            )

        for row in ws.iter_rows(min_row=2, min_col=7, max_col=7):
            for cell in row:
                cell.alignment = Alignment(
                    wrap_text=True,
                    vertical="top"
                )

        for column, width in enumerate(
            [15, 12, 14, 22, 22, 50, 16], start=1
        ):
            ws.column_dimensions[
                get_column_letter(column)
            ].width = width

        response = HttpResponse(
            content_type=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            )
        )

        response["Content-Disposition"] = (
            f'attachment; filename="{filename}"'
        )

        wb.save(response)
        return response


    return render(
        request,
        "team_member/teammember_reports.html",
        {
            "user": user,
            "morning_reports": morning_reports,
            "evening_reports": evening_reports,
            "show_all": show_all,
            "filter_date": filter_date,
            "report_tab": report_tab,
            "report_date": report_date,
            "report_day_leave": report_day_leave,
            "holiday_users": holiday_users,
        },
    )



@never_cache
@require_POST
def teammember_project_seen(request, pk):
    if request.session.get("position") != "team_member":
        return JsonResponse({"ok": False}, status=403)

    user_id = request.session.get("user_id")
    user = User.objects.filter(
        pk=user_id,
        job_Position__iexact="Team Member"
    ).first()

    if user is None:
        return JsonResponse({"ok": False}, status=403)

    project = get_object_or_404(
        ProjectAssign.objects.select_related("assigned_by"),
        pk=pk,
        assign_to=user,
    )

    with transaction.atomic():
        updated = ProjectAssign.objects.filter(
            pk=project.pk,
            seen_at__isnull=True,
        ).update(seen_at=timezone.now())

        if updated and project.assigned_by_id != user.pk:
            team_lead = project.assigned_by

            if (
                team_lead
                and (team_lead.job_Position or "").strip().lower()
                == "team lead"
            ):
                TeamLeadNotification.objects.create(
                    recipient=team_lead,
                    kind="project",
                    title="Project Viewed",
                    message=(
                        f"{user.name} viewed the assigned project "
                        f"'{project.work_name}'."
                    ),
                    url=reverse("teamlead_project_assigning"),
                )

    return JsonResponse({
        "ok": True,
        "first_view": bool(updated),
    })



from django.contrib import messages
from django.db.models import Q
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST


@never_cache
def teammember_task(request):
    user_id = request.session.get("user_id")
    if not user_id or request.session.get("position") != "team_member":
        return redirect("index")
    user = get_object_or_404(User, pk=user_id)

    if request.method == "POST":
        title = request.POST.get("title", "").strip()
        description = request.POST.get("description", "").strip()
        if not title:
            messages.error(request, "Please enter a task title.")
            return redirect("teammember_task")
        Task.objects.create(
            title=title,
            description=description,
            assigned_to=user,
            created_by=user,
            status="pending",
            progress=0,
        )
        messages.success(request, "Your task has been created successfully.")
        return redirect("teammember_task")

    # Include older personal tasks that have no assignee.
    personal_filter = Q(created_by=user) & (
        Q(assigned_to=user) | Q(assigned_to__isnull=True)
    )
    received_filter = Q(assigned_to=user) & ~Q(created_by=user)
    tasks = Task.objects.filter(personal_filter | received_filter).select_related(
        "created_by", "assigned_to"
    ).order_by("-created_at", "-id")
    my_tasks = tasks.filter(personal_filter)
    assigned_tasks = tasks.filter(received_filter)
    return render(request, "team_member/teammember_task.html", {
        "user": user,
        "tasks": tasks,
        "my_tasks": my_tasks,
        "assigned_tasks": assigned_tasks,
        "total_tasks": tasks.count(),
        "pending_tasks": tasks.filter(status="pending").count(),
        "completed_tasks": tasks.filter(status="completed").count(),
    })


# @never_cache
# @require_POST
# def delete_task(request, task_id):
#     user_id = request.session.get("user_id")
#     if not user_id or request.session.get("position") != "team_member":
#         return redirect("index")
#     user = get_object_or_404(User, pk=user_id)
#     # A member cannot delete a task assigned by their team lead.
#     personal_tasks = Task.objects.filter(created_by=user).filter(
#         Q(assigned_to=user) | Q(assigned_to__isnull=True)
#     )
#     task = get_object_or_404(personal_tasks, pk=task_id)
#     task.delete()
#     messages.success(request, "Task deleted successfully.")
#     return redirect("teammember_task")

@never_cache
@require_http_methods(["DELETE"])
def delete_task(request, task_id):
    user_id = request.session.get("user_id")
    if not user_id or request.session.get("position") != "team_member":
        return JsonResponse({"ok": False, "message": "Please sign in again."}, status=403)
    user = get_object_or_404(User, pk=user_id)
    # A member cannot delete a task assigned by their team lead.
    personal_tasks = Task.objects.filter(created_by=user).filter(
        Q(assigned_to=user) | Q(assigned_to__isnull=True)
    )
    task = get_object_or_404(personal_tasks, pk=task_id)
    task.delete()
    messages.success(request, "Task deleted successfully.")
    return JsonResponse({"ok": True, "message": "Task deleted successfully."})

@never_cache
def teamlead_task(request):

    user_id = request.session.get("user_id")

    if not user_id or request.session.get("position") != "team_lead":
        return redirect("index")

    user = get_object_or_404(User, id=user_id)


    # =========================================================
    # TEAM MEMBERS
    # =========================================================

    if user.department_id:
        team_members = User.objects.filter(
            department_id=user.department_id,
            job_Position__iexact="Team Member",
        ).exclude(id=user.id).order_by("name")
    else:
        team_members = User.objects.none()


    # =========================================================
    # MY TASKS
    # =========================================================

    my_tasks = Task.objects.filter(assigned_to=user).order_by("-created_at")


    # =========================================================
    # ASSIGNED TASKS
    # =========================================================

    assigned_tasks = Task.objects.filter(
        created_by=user
    ).exclude(
        assigned_to=user
    ).select_related(
        "assigned_to"
    ).order_by("-created_at")


    # =========================================================
    # ALL TASKS
    # Used for summary cards
    # =========================================================

    all_tasks = Task.objects.filter(Q(created_by=user) | Q(assigned_to=user))


    total_tasks = all_tasks.count()


    pending_tasks = all_tasks.filter(
        status="pending"
    ).count()


    completed_tasks = all_tasks.filter(
        status="completed"
    ).count()


    # =========================================================
    # CREATE / ASSIGN TASK
    # =========================================================

    if request.method == "POST":

        title = request.POST.get(
            "title",
            ""
        ).strip()

        description = request.POST.get(
            "description",
            ""
        ).strip()

        task_mode = request.POST.get(
            "task_mode",
            "personal"
        )

        assigned_to_id = request.POST.get(
            "assigned_to"
        )


        # =====================================================
        # TITLE VALIDATION
        # =====================================================

        if not title:

            messages.error(
                request,
                "Please enter a task title."
            )

            return redirect("teamlead_task")


        # =====================================================
        # MY TASK
        # =====================================================

        if task_mode == "personal":

            Task.objects.create(
                title=title,
                description=description,
                assigned_to=user,
                created_by=user,
                status="pending",
                progress=0
            )

            messages.success(
                request,
                "Your task has been created successfully."
            )

            return redirect("teamlead_task")


        # =====================================================
        # ASSIGN TASK
        # =====================================================

        if task_mode == "assign":

            if not assigned_to_id:

                messages.error(
                    request,
                    "Please select a team member."
                )

                return redirect("teamlead_task")


            # -------------------------------------------------
            # ONLY CURRENT TEAM MEMBERS ARE ALLOWED
            # -------------------------------------------------

            assigned_user = get_object_or_404(
                team_members,
                id=assigned_to_id,
            )


            Task.objects.create(
                title=title,
                description=description,
                assigned_to=assigned_user,
                created_by=user,
                status="pending",
                progress=0
            )


            messages.success(
                request,
                f"Task assigned to {assigned_user.name} successfully."
            )

            return redirect("teamlead_task")


        # =====================================================
        # INVALID TASK MODE
        # =====================================================

        messages.error(
            request,
            "Invalid task request."
        )

        return redirect("teamlead_task")


    # =========================================================
    # PAGE
    # =========================================================

    response = render(
        request,
        "team_lead/teamlead_task.html",
        {
            "my_tasks": my_tasks,
            "assigned_tasks": assigned_tasks,
            "team_members": team_members,
            "team_lead": user,

            # Summary cards
            "total_tasks": total_tasks,
            "pending_tasks": pending_tasks,
            "completed_tasks": completed_tasks,
        }
    )


    response["Cache-Control"] = (
        "no-store, no-cache, "
        "must-revalidate, max-age=0"
    )

    response["Pragma"] = "no-cache"

    response["Expires"] = "0"


    return response

@never_cache
@require_POST
def update_task_teamlead(request, task_id):
    user_id = request.session.get("user_id")
    if not user_id or request.session.get("position") != "team_lead":
        return redirect("index")
    user = get_object_or_404(User, pk=user_id)
    task = get_object_or_404(Task.objects.filter(Q(created_by=user) | Q(assigned_to=user)), pk=task_id)
    status = request.POST.get("status", "")
    progress = {"pending": 0, "in_progress": 50, "completed": 100}
    if status not in progress:
        messages.error(request, "Invalid task status.")
    else:
        task.status, task.progress = status, progress[status]
        task.save(update_fields=["status", "progress"])
        messages.success(request, "Task status updated successfully.")
    return redirect("teamlead_task")



# def delete_task_teamlead(request, task_id):
#     user_id = request.session.get("user_id")
#     if not user_id:
#         return redirect("login_view")

#     user = User.objects.get(id=user_id)
#     task = get_object_or_404(Task, id=task_id, created_by=user)

#     if request.method == "POST":
#         task.delete()
#         messages.success(request, "Task deleted successfully.")

#     return redirect("teamlead_task")

@never_cache
@require_http_methods(["DELETE"])
def delete_task_teamlead(request, task_id):
    user_id = request.session.get("user_id")
    if not user_id or request.session.get("position") != "team_lead":
        return JsonResponse({"ok": False, "message": "Please sign in again."}, status=403)
    user = get_object_or_404(User, pk=user_id)
    task = get_object_or_404(Task, id=task_id, created_by=user)
    task.delete()
    return JsonResponse({"ok": True, "message": "Task deleted successfully."})

@never_cache
def teamlead_logout(request):
    if "user_id" in request.session:
        try:
            user = User.objects.get(id=request.session["user_id"])
            user.status = "inactive"
            user.last_logout_time = timezone.now()
            user.save()
        except User.DoesNotExist:
            pass

    request.session.flush()
    response = redirect("index")
    response["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    return response

@never_cache
def teammember_logout(request):
    if "user_id" in request.session:
        try:
            user = User.objects.get(id=request.session["user_id"])
            user.status = "inactive"
            user.last_logout_time = timezone.now()

            if hasattr(user, "is_active"):
                try:
                    setattr(user, "is_active", False)
                except Exception:
                    pass

            user.save()
        except User.DoesNotExist:
            pass

    request.session.flush()

    response = redirect("index")
    response["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    return response


def update_inactive_users():
    from django.core.cache import cache

    if not cache.add("monitoring:inactive-presence-sweep:v1", True, timeout=30):
        return
    cutoff_time = timezone.now() - timedelta(minutes=20)
    try:
        User.objects.filter(
            status="active", last_activity__lt=cutoff_time
        ).update(status="inactive")
    except Exception:
        cache.delete("monitoring:inactive-presence-sweep:v1")
        raise

@csrf_exempt
def update_activity(request):
    if request.method != "POST":
        return JsonResponse({"success": False, "message": "Invalid request"}, status=400)

    user_id = request.session.get("user_id")
    if not user_id:
        return JsonResponse({"success": False, "message": "Not logged in"}, status=401)


    updated = User.objects.filter(pk=user_id).update(
        last_activity=timezone.now(), status="active"
    )
    if not updated:
        return JsonResponse({"success": False, "message": "User not found"}, status=404)

    update_inactive_users()
    return JsonResponse({"success": True, "status": "active"})


def get_user_status(request, user_id):
    from datetime import timedelta
    from django.http import JsonResponse
    from django.utils import timezone

    user = User.objects.filter(pk=user_id).values("status", "last_activity").first()
    if user is None:
        return JsonResponse({"success": False, "message": "User not found"}, status=404)

    cutoff = timezone.now() - timedelta(minutes=20)
    last_activity = user["last_activity"]
    active = (
        str(user["status"] or "").strip().lower() == "active"
        and last_activity is not None
        and last_activity > cutoff
    )
    response = JsonResponse({
        "success": True,
        "status": "active" if active else "inactive",
    })
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response

from django.views.decorators.http import require_POST
from django.utils.http import url_has_allowed_host_and_scheme


def _notification_teamlead(request):
    if (
        not request.session.get("user_id")
        or request.session.get("position") != "team_lead"
    ):
        return None

    return User.objects.filter(
        pk=request.session["user_id"]
    ).first()
    


def _notification_hr(request):
    if (
        not request.session.get("user_id")
        or str(request.session.get("position", "")).strip().lower()
        not in {"hr", "hr_team"}
    ):
        return None

    return User.objects.filter(
        pk=request.session["user_id"]
    ).first()



@never_cache
def teamlead_notifications(request):
    team_lead = _notification_teamlead(request)

    if team_lead is None:
        return redirect("login_view")

    notifications = TeamLeadNotification.objects.filter(
        recipient=team_lead
    ).order_by("-created_at", "-id")

    return render(
        request,
        "team_lead/teamlead_notifications.html",
        {
            "items": notifications,
            "unread_count": notifications.filter(
                is_read=False,
                is_archived=False,
            ).count(),
        },
    )


@require_POST
def teamlead_notifications_read_all(request):
    team_lead = _notification_teamlead(request)

    if team_lead is None:
        return redirect("login_view")

    TeamLeadNotification.objects.filter(
        recipient=team_lead,
        is_read=False,
        is_archived=False,
    ).update(is_read=True)

    return redirect("teamlead_notifications")


@require_POST
def teamlead_notification_open(request, notification_id):
    team_lead = _notification_teamlead(request)

    if team_lead is None:
        return redirect("login_view")

    notification = get_object_or_404(
        TeamLeadNotification,
        pk=notification_id,
        recipient=team_lead,
    )

    action = request.POST.get("action", "open")

    changes = {
        "mark_read": {"is_read": True},
        "mark_unread": {"is_read": False},
        "archive": {"is_archived": True},
        "restore": {"is_archived": False},
    }

    if action in changes:
        TeamLeadNotification.objects.filter(
            pk=notification.pk,
            recipient=team_lead,
        ).update(**changes[action])

        return redirect("teamlead_notifications")

    if action != "open":
        return redirect("teamlead_notifications")

    if not notification.is_read:
        notification.is_read = True
        notification.save(update_fields=["is_read"])

    if notification.url and url_has_allowed_host_and_scheme(
        notification.url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(notification.url)

    return redirect("teamlead_notifications")


# -----------------------------
# TEAM LEAD REMINDERS
# -----------------------------
import calendar
from datetime import datetime as reminder_datetime

from django.contrib import messages as reminder_messages
from django.utils import timezone as reminder_timezone
from django.utils.dateparse import parse_datetime as reminder_parse_datetime
from django.views.decorators.http import require_http_methods

from .models import TeamLeadReminder


def _parse_reminder_datetime(value):
    try:
        parsed = reminder_parse_datetime(value or "")

        if parsed and reminder_timezone.is_naive(parsed):
            parsed = reminder_timezone.make_aware(
                parsed,
                reminder_timezone.get_current_timezone(),
            )

        return parsed
    except (ValueError, TypeError, OverflowError):
        return None


@never_cache
@require_http_methods(["GET", "POST"])
def teamlead_reminders(request):
    team_lead = _notification_teamlead(request)

    if team_lead is None:
        return redirect("login_view")

    # All queries are restricted to this team lead.
    reminders = TeamLeadReminder.objects.filter(owner=team_lead)

    if request.method == "POST":
        action = request.POST.get("action", "")
        reminder = None

        if action in {"update", "delete", "complete", "reopen"}:
            reminder = get_object_or_404(
                reminders,
                pk=request.POST.get("reminder_id"),
            )

        if action in {"complete", "reopen"}:
            reminder.is_completed = action == "complete"
            reminder.save(
                update_fields=["is_completed", "updated_at"]
            )

            response_message = (
                "Reminder completed."
                if reminder.is_completed
                else "Reminder reopened."
            )

            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
               

                return JsonResponse({
                    "ok": True,
                    "id": reminder.pk,
                    "is_completed": reminder.is_completed,
                    "message": response_message,
                })

            reminder_messages.success(
                request,
                response_message,
            )
            return redirect("teamlead_reminders")

        if action not in {"create", "update"}:
            reminder_messages.error(request, "Invalid reminder action.")
            return redirect("teamlead_reminders")

        title = request.POST.get("title", "").strip()
        description = request.POST.get("description", "").strip()
        event_at = _parse_reminder_datetime(
            request.POST.get("event_at")
        )
        remind_at = _parse_reminder_datetime(
            request.POST.get("remind_at")
        )

        if not title or len(title) > 180:
            reminder_messages.error(
                request,
                "Enter a title with a maximum of 180 characters.",
            )
            return redirect("teamlead_reminders")

        if event_at is None or remind_at is None:
            reminder_messages.error(
                request,
                "Enter valid event and reminder dates and times.",
            )
            return redirect("teamlead_reminders")

        if remind_at > event_at:
            reminder_messages.error(
                request,
                "Reminder time must be on or before the event time.",
            )
            return redirect("teamlead_reminders")

        if remind_at <= reminder_timezone.now():
            reminder_messages.error(
                request,
                "Choose a future reminder time.",
            )
            return redirect("teamlead_reminders")

        if reminder is None:
            reminder = TeamLeadReminder(owner=team_lead)

        # Changing the dates allows a new notification to be scheduled.
        schedule_changed = (
            reminder.pk is None
            or reminder.event_at != event_at
            or reminder.remind_at != remind_at
        )

        reminder.title = title
        reminder.description = description
        reminder.event_at = event_at
        reminder.remind_at = remind_at

        if schedule_changed:
            reminder.notified_at = None
            reminder.notification = None
            reminder.is_completed = False

        reminder.save()

        reminder_messages.success(
            request,
            "Reminder created."
            if action == "create"
            else "Reminder updated.",
        )
        return redirect("teamlead_reminders")

    today = reminder_timezone.localdate()

    try:
        selected_month = reminder_datetime.strptime(
            request.GET.get("month", today.strftime("%Y-%m")),
            "%Y-%m",
        ).date()
    except (ValueError, TypeError):
        selected_month = today.replace(day=1)

    month_reminders = reminders.filter(
        event_at__year=selected_month.year,
        event_at__month=selected_month.month,
    ).order_by("event_at", "id")

    calendar_items = []

    for reminder in month_reminders:
        local_event = reminder_timezone.localtime(reminder.event_at)
        local_remind = reminder_timezone.localtime(reminder.remind_at)

        calendar_items.append({
            "id": reminder.pk,
            "title": reminder.title,
            "description": reminder.description,
            "date": local_event.strftime("%Y-%m-%d"),
            "event_at": local_event.strftime("%Y-%m-%dT%H:%M"),
            "remind_at": local_remind.strftime("%Y-%m-%dT%H:%M"),
            "is_completed": reminder.is_completed,
        })

    return render(
        request,
        "team_lead/teamlead_reminders.html",
        {
            "selected_month": selected_month.strftime("%Y-%m"),
            "month_label": selected_month.strftime("%B %Y"),
            "calendar_weeks": calendar.monthcalendar(
                selected_month.year,
                selected_month.month,
            ),
            "calendar_items": calendar_items,
            "today": today.isoformat(),
            "reminders": month_reminders,
        },
    )

@never_cache
@require_http_methods(["DELETE"])
def teamlead_reminder_delete(request, pk):
    team_lead = _notification_teamlead(request)
    if team_lead is None:
        return JsonResponse({"ok": False, "message": "Please sign in again."}, status=403)

    reminder = TeamLeadReminder.objects.filter(pk=pk, owner=team_lead).first()
    if reminder is None:
        return JsonResponse({"ok": False, "message": "Reminder not found."}, status=404)

    reminder.delete()
    return JsonResponse({"ok": True, "message": "Reminder deleted."})


def _clean_leave(user, form, today):
    """Validate the form. Returns (error_message, values). error_message is "" when valid."""
    if user.branch_id is None:
        return "Your account has no branch, so HR can’t receive this request. Contact HR.", None
    if form["duration"] not in ("Full Day", "Half Day"):
        return "Choose Full Day or Half Day.", None

    start = _parse_date(form["from_date"])
    if start is None:
        return "Choose a valid date.", None
    if start < today:
        return "You can’t request leave for a past date.", None

    if form["duration"] == "Half Day":
        if form["session"] not in ("Morning", "Afternoon"):
            return "Choose Morning or Afternoon for a half day.", None
        end, days, session = start, Decimal("0.5"), form["session"]
    else:
        end = _parse_date(form["to_date"]) or start
        if end < start:
            return "The end date can’t be before the start date.", None
        days, session = Decimal((end - start).days + 1), ""

    if not form["reason"]:
        return "Write a short reason.", None
    if len(form["reason"]) > 500:
        return "Keep the reason under 500 characters.", None

    clash = LeaveRequest.objects.filter(
        user=user, status__in=["Pending", "Approved"],
        from_date__lte=end, to_date__gte=start,
    ).exists()
    if clash:
        return "You already have a pending or approved leave on these dates.", None

    return "", {"from_date": start, "to_date": end, "days": days, "session": session}



def _leave_user(request, position):
    """Logged-in User whose job_Position matches ("Team Lead" / "team_member"), else None."""
    uid = request.session.get("user_id")
    user = User.objects.filter(pk=uid).first() if uid else None
    if not user:
        return None
    actual = (user.job_Position or "").strip().lower()
    expected = position.replace("_", " ").strip().lower()
    return user if actual == expected else None


def _my_leave_page(request, user, *, template, url_name, eyebrow):
    today = timezone.localdate()
    tab = request.GET.get("tab", "request")
    if tab not in ("request", "mine"):
        tab = "request"

    form = {"duration": "Full Day", "session": "Morning", 
            "from_date": "", "to_date": "", "reason": ""}

    if request.method == "POST":

        tab = "request"

        form.update({
            key: request.POST.get(key, "").strip()
            for key in form
        })

        error, values = _clean_leave(user, form, today)

        if error:

            messages.error(request, error)

        else:

            with transaction.atomic():

                leave = LeaveRequest.objects.create(
                    user=user,
                    branch=user.branch,
                    duration=form["duration"],
                    reason=form["reason"],
                    **values,
                )

                _notify_hr_leave_received(leave)

            messages.success(
                request,
                "Leave request sent to HR."
            )

            return redirect(
                f"{reverse(url_name)}?tab=mine"
            )

    mine = LeaveRequest.objects.filter(user=user).order_by("-created_at")
    return render(request, template, {
        "current_user": user, "user": user,    # your sidebars read "user"
        "url_name": url_name, "eyebrow": eyebrow,
        "tab": tab, "form": form, "today": today.isoformat(),
        "branch_name": user.branch.name if user.branch_id else "",
        "leaves": list(mine) if tab == "mine" else [],
        "pending_count": mine.filter(status="Pending").count(),
    })


@never_cache
@require_http_methods(["GET", "POST"])
def teamlead_leave(request):
    user = _leave_user(request, "Team Lead")
    if user is None:
        return redirect("index")
    return _my_leave_page(
        request, user,
        template="team_lead/teamlead_leave_management.html",
        url_name="teamlead_leave",
        eyebrow="CYBEXEL TEAM LEAD PANEL",
    )


@never_cache
@require_http_methods(["GET", "POST"])
def member_leave(request):
    user = _leave_user(request, "team_member")
    if user is None:
        return redirect("index")
    return _my_leave_page(
        request, user,
        template="team_member/teammember_leave_management.html",   # <- the new Team Member file
        url_name="member_leave",
        eyebrow="CYBEXEL TEAM MEMBER PANEL",
    )




from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from .models import User, TeamLeadReminder
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from .models import User, TeamLeadNotification
from .member_notifications import sync_member_notifications

def _notification_teammember(request):
    if (
        not request.session.get("user_id")
        or request.session.get("position") != "team_member"
    ):
        return None

    return User.objects.filter(
        pk=request.session["user_id"]
    ).first()

@never_cache
def teammember_notifications(request):
    team_member = _notification_teammember(request)

    if team_member is None:
        return redirect("login_view")

    sync_member_notifications(team_member)

    notifications = TeamLeadNotification.objects.filter(
        recipient=team_member
    ).order_by("-created_at", "-id")

    if request.GET.get("counts") == "1":
        return JsonResponse({"ok": True, "unread_count": notifications.filter(is_read=False, is_archived=False).count()})

    return render(
        request,
        "team_member/teammember_notifications.html",
        {
            "user": team_member,
            "items": notifications,
            "unread_count": notifications.filter(
                is_read=False,
                is_archived=False,
            ).count(),
        },
    )

from django.http import JsonResponse
from django.views.decorators.http import require_POST

def _notify_member_operation(user, kind, title, message, route):
    return TeamLeadNotification.objects.create(
        recipient=user, kind=kind, title=title, message=message, url=reverse(route),
    )

@never_cache
def teammember_project(request):
    user_id = request.session.get("user_id")
    if not user_id:   # if session expired or user logged out
        return redirect("index")

    user = get_object_or_404(User, id=user_id)
    projects = ProjectAssign.objects.filter(assign_to=user).order_by("-assigned_date")

    if request.method == "POST":
        project_id = request.POST.get("project_id")
        status = request.POST.get("status")
        project = get_object_or_404(ProjectAssign, id=project_id, assign_to=user)
        if status not in dict(ProjectAssign.STATUS_CHOICES):
            messages.error(request, "Invalid status selected.")
            return redirect("teammember_project")
        # project.status = status
        # project.save()
        # messages.success(request, f"Project status updated to {status}.")
        # return redirect("teammember_project")
        
        old_status = project.status

        project.status = status
        project.save()

        # Notify the assigned Team Lead only when status changes.
        if old_status != status:
            team_lead = project.assigned_by

            if (
                team_lead
                and team_lead.pk != user.pk
                and (team_lead.job_Position or "").strip().lower() == "team lead"
            ):
                TeamLeadNotification.objects.create(
                    recipient=team_lead,
                    kind="project",
                    title="Project Status Updated",
                    message=(
                        f"{user.name} updated the project "
                        f"'{project.work_name}' from "
                        f"{old_status} to {status}."
                    ),
                    url=reverse("teamlead_project_assigning"),
                )

        messages.success(request, f"Project status updated to {status}.")
        return redirect("teammember_project")


    return render(request, "team_member/teammember_project.html", {"projects": projects})

@never_cache
def teammember_profile(request):
    user_id = request.session.get("user_id")
    if not user_id:
        return redirect("index")

    user = get_object_or_404(User, id=user_id)

    if request.method == "POST":
        action = request.POST.get("action")

        # Profile image AJAX upload
        if action == "edit_profile" and request.FILES.get("profile_image"):
            user.profile_image = request.FILES["profile_image"]
            user.save()
            _notify_member_operation(user, "profile", "Profile image updated", "Your profile image was updated.", "teammember_profile")

            # Check if AJAX
            if request.headers.get("x-requested-with") == "XMLHttpRequest":
                return JsonResponse({
                    "success": True,
                    "image_url": user.profile_image.url
                })

            # fallback redirect for normal form submit
            messages.success(request, "Profile image updated successfully!")
            return redirect("teammember_profile")

        # Normal form update (other details)
        elif action == "edit_profile":
            user.name = request.POST.get("name")
            user.email = request.POST.get("email")
            user.phone = request.POST.get("phone")
            user.work_location = _retain_work_location(user.work_location, request.POST.get("work_location"))

            if "profile_image" in request.FILES:
                user.profile_image = request.FILES["profile_image"]

            user.save()
            _notify_member_operation(user, "profile", "Profile updated", "Your profile details were updated.", "teammember_profile")
            messages.success(request, "Profile updated successfully!")
            return redirect("teammember_profile")

    return render(request, "team_member/teammember_profile.html", {"user": user})

@never_cache
@require_POST
def update_task(request, task_id):
    user_id = request.session.get("user_id")
    if not user_id or request.session.get("position") != "team_member":
        return redirect("index")
    user = get_object_or_404(User, pk=user_id)
    # Members may update received tasks and their own personal tasks.
    permitted = Task.objects.filter(
        Q(assigned_to=user) |
        (Q(created_by=user) & Q(assigned_to__isnull=True))
    )
    task = get_object_or_404(permitted, pk=task_id)
    status = request.POST.get("status", "")
    progress_by_status = {"pending": 0, "in_progress": 50, "completed": 100}
    if status not in progress_by_status:
        messages.error(request, "Invalid task status.")
        return redirect("teammember_task")

    old_status = task.status

    task.status = status
    task.progress = progress_by_status[status]
    task.save(update_fields=["status", "progress"])

    # Notify Team Lead only when an assigned task changes status.
    if old_status != status and task.created_by_id != user.pk:
        team_lead = task.created_by

        if (
            team_lead
            and (team_lead.job_Position or "").strip().lower()
            == "team lead"
        ):
            status_labels = {
                "pending": "Pending",
                "in_progress": "In Progress",
                "completed": "Completed",
            }

            new_status = status_labels.get(status, status)

            notification_title = (
                "Task Completed"
                if status == "completed"
                else "Task Status Updated"
            )

            TeamLeadNotification.objects.create(
                recipient=team_lead,
                kind="task",
                title=notification_title,
                message=(
                    f"{user.name} updated the task "
                    f"'{task.title}' to {new_status}."
                ),
                url=reverse("teamlead_task"),
            )

    messages.success(request, "Task status updated successfully.")

    tab = "my" if task.created_by_id == user.pk else "assigned"
    return redirect(reverse("teammember_task") + "?tab=" + tab)


@never_cache
@require_http_methods(["GET", "POST"])
def teammember_reminders(request):
    user_id = request.session.get("user_id")
    if not user_id or request.session.get("position") != "team_member":
        return redirect("index")
    team_member = get_object_or_404(User, pk=user_id)

    # All reads and writes are restricted to this member.
    reminders = TeamLeadReminder.objects.filter(owner=team_member)

    # The shared Member sidebar polls this endpoint while the site is open.
    # It does not consume or change the background processor's notified_at field.
    if request.method == "GET" and request.GET.get("alerts") == "1":
        due = reminders.filter(
            is_completed=False, remind_at__lte=reminder_timezone.now()
        ).order_by("-remind_at", "-pk")[:100]
        return JsonResponse({"ok": True, "items": [{
            "id": item.pk,
            "title": item.title,
            "remind_at": item.remind_at.isoformat(),
            "event_at": reminder_timezone.localtime(item.event_at).strftime("%d %b %Y, %I:%M %p"),
        } for item in due]})

    if request.method == "POST":
        action = request.POST.get("action", "")
        reminder = None

        if action in {"update", "delete", "complete", "reopen"}:
            reminder = get_object_or_404(
                reminders,
                pk=request.POST.get("reminder_id"),
            )


        if action in {"complete", "reopen"}:
            reminder.is_completed = action == "complete"
            reminder.save(
                update_fields=["is_completed", "updated_at"]
            )

            response_message = (
                "Reminder completed."
                if reminder.is_completed
                else "Reminder reopened."
            )

            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse({
                    "ok": True,
                    "id": reminder.pk,
                    "is_completed": reminder.is_completed,
                    "message": response_message,
                })

            reminder_messages.success(
                request,
                response_message,
            )
            return redirect("teammember_reminders")

        if action not in {"create", "update"}:
            reminder_messages.error(request, "Invalid reminder action.")
            return redirect("teammember_reminders")

        title = request.POST.get("title", "").strip()
        description = request.POST.get("description", "").strip()
        event_at = _parse_reminder_datetime(
            request.POST.get("event_at")
        )
        remind_at = _parse_reminder_datetime(
            request.POST.get("remind_at")
        )

        if not title or len(title) > 180:
            reminder_messages.error(
                request,
                "Enter a title with a maximum of 180 characters.",
            )
            return redirect("teammember_reminders")

        if event_at is None or remind_at is None:
            reminder_messages.error(
                request,
                "Enter valid event and reminder dates and times.",
            )
            return redirect("teammember_reminders")

        if remind_at > event_at:
            reminder_messages.error(
                request,
                "Reminder time must be on or before the event time.",
            )
            return redirect("teammember_reminders")

        if remind_at <= reminder_timezone.now():
            reminder_messages.error(
                request,
                "Choose a future reminder time.",
            )
            return redirect("teammember_reminders")

        if reminder is None:
            reminder = TeamLeadReminder(owner=team_member)

        # Changing the dates allows a new notification to be scheduled.
        schedule_changed = (
            reminder.pk is None
            or reminder.event_at != event_at
            or reminder.remind_at != remind_at
        )

        reminder.title = title
        reminder.description = description
        reminder.event_at = event_at
        reminder.remind_at = remind_at

        if schedule_changed:
            reminder.notified_at = None
            reminder.notification = None
            reminder.is_completed = False

        reminder.save()

        reminder_messages.success(
            request,
            "Reminder created."
            if action == "create"
            else "Reminder updated.",
        )
        return redirect("teammember_reminders")

    today = reminder_timezone.localdate()

    try:
        selected_month = reminder_datetime.strptime(
            request.GET.get("month", today.strftime("%Y-%m")),
            "%Y-%m",
        ).date()
    except (ValueError, TypeError):
        selected_month = today.replace(day=1)

    month_reminders = reminders.filter(
        event_at__year=selected_month.year,
        event_at__month=selected_month.month,
    ).order_by("event_at", "id")

    calendar_items = []

    for reminder in month_reminders:
        local_event = reminder_timezone.localtime(reminder.event_at)
        local_remind = reminder_timezone.localtime(reminder.remind_at)

        calendar_items.append({
            "id": reminder.pk,
            "title": reminder.title,
            "description": reminder.description,
            "date": local_event.strftime("%Y-%m-%d"),
            "event_at": local_event.strftime("%Y-%m-%dT%H:%M"),
            "remind_at": local_remind.strftime("%Y-%m-%dT%H:%M"),
            "is_completed": reminder.is_completed,
            "event_at_iso": reminder.event_at.isoformat(),
            "remind_at_iso": reminder.remind_at.isoformat(),
        })

    return render(
        request,
        "team_member/teammember_reminders.html",
        {
            "user": team_member,
            "selected_month": selected_month.strftime("%Y-%m"),
            "month_label": selected_month.strftime("%B %Y"),
            "calendar_weeks": calendar.monthcalendar(
                selected_month.year,
                selected_month.month,
            ),
            "calendar_items": calendar_items,
            "today": today.isoformat(),
            "reminders": month_reminders,
        },
    )

@never_cache
@require_http_methods(["DELETE"])
def teammember_reminder_delete(request, pk):
    team_member = _notification_teammember(request)
    if team_member is None:
        return JsonResponse({"ok": False, "message": "Please sign in again."}, status=403)

    reminder = TeamLeadReminder.objects.filter(pk=pk, owner=team_member).first()
    if reminder is None:
        return JsonResponse({"ok": False, "message": "Reminder not found."}, status=404)

    reminder.delete()
    return JsonResponse({"ok": True, "message": "Reminder deleted."})

@require_POST
def teammember_notifications_read_all(request):
    team_member = _notification_teammember(request)

    if team_member is None:
        return redirect("login_view")

    TeamLeadNotification.objects.filter(
        recipient=team_member,
        is_read=False,
        is_archived=False,
    ).update(is_read=True)

    messages.success(request, "All notifications marked as read.")
    return redirect("teammember_notifications")


@require_POST
def teammember_notification_open(request, notification_id):
    team_member = _notification_teammember(request)

    if team_member is None:
        return redirect("login_view")

    notification = get_object_or_404(
        TeamLeadNotification,
        pk=notification_id,
        recipient=team_member,
    )

    action = request.POST.get("action", "open")

    changes = {
        "mark_read": {"is_read": True},
        "mark_unread": {"is_read": False},
        "archive": {"is_archived": True},
        "restore": {"is_archived": False},
    }

    if action in changes:
        TeamLeadNotification.objects.filter(
            pk=notification.pk,
            recipient=team_member,
        ).update(**changes[action])

        labels = {"mark_read": "Notification marked as read.", "mark_unread": "Notification marked as unread.", "archive": "Notification archived.", "restore": "Notification restored."}
        messages.success(request, labels[action])
        return redirect("teammember_notifications")

    if action != "open":
        return redirect("teammember_notifications")

    if not notification.is_read:
        notification.is_read = True
        notification.save(update_fields=["is_read"])

    # Older member notifications may contain Lead links: route them by category.
    routes = {
        "meeting": "teammember_google_meet", "profile": "teammember_profile",
        "announcement": "teammember_announcements", "project": "teammember_project",
        "task": "teammember_task", "note": "teammember_notepad",
        "resource": "teammember_repository", "report": "teammember_reports",
        "schedule": "teammember_dashboard", "reminder": "teammember_reminders",
    }
    route = routes.get(notification.kind)
    if route:
        target = reverse(route)
        # Preserve a reminder's date query only for the correct Member page.
        if notification.url and notification.url.split("?", 1)[0] == target:
            target = notification.url
        return redirect(target)
    return redirect("teammember_notifications")


"""Team Member chat pages, sharing Lead conversations and group messages."""
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from chat.models import Conversation
from .models import User, Group, GroupMember, GroupMessage, ExtraContact
from .member_chat_actions import chat_action


def _member_chat_member(request):
    position = str(request.session.get('position', '')).strip().lower().replace(' ', '_')
    if position != 'team_member' or not request.session.get('user_id'):
        return None
    return get_object_or_404(User, pk=request.session['user_id'])


def _member_chat_context(user):
    return {'current_user': user, 'user': user,
            'users': User.objects.exclude(pk=user.pk).order_by('name', 'pk'),
            'groups': Group.objects.filter(memberships__user=user).distinct().order_by('name'),
            'extra_contacts': ExtraContact.objects.all(), 'user_role': 'team_member'}


def _member_chat_error(message, status=400):
    return JsonResponse({'ok': False, 'message': message}, status=status)


def _member_chat_create_group(request, user , group_view_name="teammember_group_chat"):
    name = request.POST.get('group_name', '').strip()
    ids = request.POST.getlist('members')
    if not name or len(name) > 150:
        return _member_chat_error('Enter a group name of 150 characters or fewer.')
    try:
        ids = set(int(value) for value in ids) - {user.pk}
    except (ValueError, TypeError):
        return _member_chat_error('Select valid group members.')
    if not ids:
        return _member_chat_error('Select at least one other member (two people including you).')
    people = list(User.objects.filter(pk__in=ids))
    if len(people) != len(ids):
        return _member_chat_error('One of the selected members no longer exists.')
    with transaction.atomic():
        group = Group.objects.create(name=name, created_by=user)
        GroupMember.objects.create(group=group, user=user, role='admin')
        GroupMember.objects.bulk_create([GroupMember(group=group, user=person) for person in people])
    return JsonResponse({'ok': True, 'message': 'Group created successfully.',
                         'url': reverse(group_view_name, args=[group.pk])})


def _member_chat_payload(message, group=False):
    sender = message.sender
    return {'message_id': message.pk, 'message': message.message if group else message.content,
            'sender_id': sender.pk, 'sender': sender.name,
            'sender_profile': sender.profile_image.url if sender.profile_image else None,
            'timestamp': (message.timestamp if group else message.created_at).isoformat(),
            'edited_at': message.edited_at.isoformat() if message.edited_at else None,
            'deleted': message.deleted_for_everyone}


@never_cache
def teammember_chat(request):
    user = _member_chat_member(request)
    if user is None:
        return redirect('index')
    if request.method == 'POST':
        return _member_chat_create_group(request, user) if request.POST.get('action') == 'create_group' else _member_chat_error('Invalid action.')
    return render(request, 'team_member/teammember_chat.html', _member_chat_context(user))


@never_cache
def teammember_chat_room(request, user_id):
    user = _member_chat_member(request)
    if user is None:
        return redirect('index')
    other = get_object_or_404(User, pk=user_id)
    if user.pk == other.pk:
        return redirect('teammember_chat')
    room = Conversation.objects.filter(Q(user1=user, user2=other) | Q(user1=other, user2=user)).order_by('pk').first()
    if room is None:
        first, second = sorted([user, other], key=lambda person: person.pk)
        room, _ = Conversation.objects.get_or_create(user1=first, user2=second)
    if request.method == 'POST':
        return _member_chat_create_group(request, user) if request.POST.get('action') == 'create_group' else chat_action(request, user, room, False)
    messages_qs = room.messages.exclude(hidden_for=user).select_related('sender').order_by('created_at', 'pk')
    if request.GET.get('messages') == '1':
        return JsonResponse({'ok': True, 'items': [_member_chat_payload(message) for message in messages_qs]})
    context = _member_chat_context(user)
    context.update(room=room, other_user=other, messages=messages_qs)
    return render(request, 'team_member/teammember_chat_room.html', context)

@never_cache
def teammember_group_chat(request, group_id):
    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer
    import logging

    user = _member_chat_member(request)
    if user is None:
        return redirect('index')
    group = get_object_or_404(Group, pk=group_id)
    membership = get_object_or_404(GroupMember, group=group, user=user)
    can_manage = group.created_by_id == user.pk or membership.role == 'admin'

    def member_state():
        current = GroupMember.objects.filter(group=group, user=user).first()
        permitted = bool(current and (group.created_by_id == user.pk or current.role == 'admin'))
        entries = list(GroupMember.objects.filter(group=group).select_related('user').order_by('user__name', 'pk'))
        return {
            'ok': True, 'can_manage': permitted, 'count': len(entries),
            'members': [{
                'id': entry.user_id, 'name': entry.user.name,
                'role': entry.role, 'is_creator': entry.user_id == group.created_by_id,
                'is_self': entry.user_id == user.pk,
                'profile': entry.user.profile_image.url if entry.user.profile_image else None,
            } for entry in entries],
            'all_users': [{'id': person.pk, 'name': person.name} for person in
                          User.objects.exclude(group_memberships__group=group).order_by('name', 'pk')] if permitted else [],
        }

    if request.method == 'POST':
        action = request.POST.get('action', '')
        if action == 'create_group':
            return _member_chat_create_group(request, user)
        if action in {'edit_message', 'delete_for_me', 'delete_for_everyone', 'clear_chat'}:
            return chat_action(request, user, group, True)
        if action not in {'add_member', 'remove_member', 'make_admin', 'remove_admin'}:
            return _member_chat_error('Invalid action.')
        if not can_manage:
            return _member_chat_error('Only the group creator or an admin can manage members.', 403)
        try:
            target_id = int(request.POST.get('user_id', ''))
        except (ValueError, TypeError):
            return _member_chat_error('Select a valid member.')
        with transaction.atomic():
            Group.objects.select_for_update().get(pk=group.pk)
            # Check permission again after obtaining the same lock used by all membership changes.
            membership = get_object_or_404(GroupMember, group=group, user=user)
            if group.created_by_id != user.pk and membership.role != 'admin':
                return _member_chat_error('You no longer have permission to manage this group.', 403)
            if action == 'add_member':
                target_user = get_object_or_404(User, pk=target_id)
                _, created = GroupMember.objects.get_or_create(group=group, user=target_user)
                notice = f'{target_user.name} added to the group.' if created else f'{target_user.name} is already a member.'
            else:
                target = get_object_or_404(GroupMember.objects.select_related('user'), group=group, user_id=target_id)
                if target_id == group.created_by_id:
                    return _member_chat_error('The group creator cannot be removed or demoted.')
                if target_id == user.pk:
                    return _member_chat_error('You cannot remove yourself or change your own admin role here.')
                if action == 'remove_member':
                    if GroupMember.objects.filter(group=group).count() <= 2:
                        return _member_chat_error('Keep at least two people in the group.')
                    name = target.user.name
                    target.delete()
                    notice = f'{name} removed from the group.'
                else:
                    target.role = 'admin' if action == 'make_admin' else 'member'
                    target.save(update_fields=['role'])
                    notice = f'{target.user.name} is now an admin.' if action == 'make_admin' else f'Admin access removed for {target.user.name}.'

            def notify_members():
                layer = get_channel_layer()
                if layer:
                    try:
                        async_to_sync(layer.group_send)(f'group_{group.pk}', {'type': 'chat_change'})
                    except Exception:
                        logging.getLogger(__name__).exception('Membership broadcast failed; member polling will reconcile.')
            transaction.on_commit(notify_members)
        return JsonResponse({**member_state(), 'message': notice})

    if request.GET.get('members') == '1':
        return JsonResponse(member_state())
    messages_qs = GroupMessage.objects.filter(group=group).exclude(hidden_for=user).select_related('sender').order_by('timestamp', 'pk')
    if request.GET.get('messages') == '1':
        return JsonResponse({'ok': True, 'items': [_member_chat_payload(message, True) for message in messages_qs]})
    context = _member_chat_context(user)
    context.update(group=group, messages=messages_qs,
                   members=GroupMember.objects.filter(group=group).select_related('user').order_by('user__name', 'pk'),
                   all_users=User.objects.exclude(group_memberships__group=group).order_by('name', 'pk'),
                   can_manage_group=can_manage)
    return render(request, 'team_member/teammember_group_chat.html', context)



# <----------------------------ACCOUNTS TEAM ()--------------------->

@never_cache
@require_GET
def accounts_dashboard(request):
    import calendar
    import re
    from datetime import date
    from decimal import Decimal
    from django.db.models import F, Sum
    from django.http import HttpResponseForbidden
    from django.shortcuts import redirect, render
    from django.urls import reverse
    from django.utils import timezone
    from .models import AccountsIncome, AccountsExpense, AccountsSale

    if not request.session.get("user_id"):
        return redirect("login_view")
    current_user = _accounts_user(request)
    if current_user is None:
        return HttpResponseForbidden("You do not have access to the Accounts dashboard.")

    today = timezone.localdate()
    period = request.GET.get("period", "monthly").strip()
    selected_date = request.GET.get("date", "").strip() or today.isoformat()
    selected_month = request.GET.get("month", "").strip() or today.strftime("%Y-%m")
    from_date = request.GET.get("start", "").strip()
    to_date = request.GET.get("end", "").strip()
    range_start = range_end = None
    filter_error = ""

    def read_date(value):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Choose a valid date.")
        return date.fromisoformat(value)

    try:
        if period == "monthly":
            if not re.fullmatch(r"\d{4}-\d{2}", selected_month):
                raise ValueError("Choose a valid month.")
            year, month = map(int, selected_month.split("-"))
            range_start = date(year, month, 1)
            range_end = date(year, month, calendar.monthrange(year, month)[1])
        elif period == "weekly":
            anchor = read_date(selected_date)
            ordinal = max(date.min.toordinal(), anchor.toordinal() - anchor.weekday())
            range_start = date.fromordinal(ordinal)
            range_end = date.fromordinal(min(date.max.toordinal(), ordinal + 6))
        elif period == "custom":
            if not from_date or not to_date:
                raise ValueError("Choose both From Date and To Date.")
            range_start, range_end = read_date(from_date), read_date(to_date)
            if range_start > range_end:
                raise ValueError("From Date must be on or before To Date.")
        elif period != "all":
            raise ValueError("Choose a valid period.")
    except (ValueError, OverflowError) as error:
        filter_error = str(error) if period == "custom" else "Choose a valid date, month or period."
        range_start = range_end = None

    income_qs = AccountsIncome.objects.select_related("created_by")
    expense_qs = AccountsExpense.objects.select_related("created_by")
    sales_qs = AccountsSale.objects.select_related("created_by")
    if filter_error:
        income_qs, expense_qs, sales_qs = income_qs.none(), expense_qs.none(), sales_qs.none()
    elif range_start is not None:
        income_qs = income_qs.filter(date__range=(range_start, range_end))
        expense_qs = expense_qs.filter(date__range=(range_start, range_end))
        sales_qs = sales_qs.filter(date__range=(range_start, range_end))

    def total(queryset, field="amount"):
        return queryset.aggregate(total=Sum(field))["total"] or Decimal("0.00")

    income_total, expense_total = total(income_qs), total(expense_qs)
    sales_totals = sales_qs.aggregate(amount=Sum("amount"), received=Sum("received_amount"))
    sales_total = sales_totals["amount"] or Decimal("0.00")
    received_total = sales_totals["received"] or Decimal("0.00")
    overdue_qs = sales_qs.filter(due_date__lt=today, received_amount__lt=F("amount"))
    overdue_totals = overdue_qs.aggregate(amount=Sum("amount"), received=Sum("received_amount"))
    overdue_balance = (overdue_totals["amount"] or Decimal("0.00")) - (overdue_totals["received"] or Decimal("0.00"))
    recent = []
    # Ten rows from each ledger suffice to find the latest ten overall.
    for queryset, kind, route in [(income_qs, "income", "accounts_income"),
                                  (expense_qs, "expense", "accounts_expenses")]:
        for entry in queryset.order_by("-date", "-created_at", "-pk")[:10]:
            recent.append({"date": entry.date, "created_at": entry.created_at, "pk": entry.pk,
                "kind": kind, "description": entry.description, "category": entry.category,
                "amount": entry.amount, "reference": entry.reference,
                "recorded_by": getattr(entry.created_by, "name", "") or "—",
                "url": reverse(route)})
    recent.sort(key=lambda item: (item["date"], item["created_at"], item["pk"], item["kind"]), reverse=True)
    period_label = "All dates" if period == "all" else (
        f"{range_start:%d %b %Y} – {range_end:%d %b %Y}" if range_start else "Invalid date filter")
    return render(request, "accounts/accounts_dashboard.html", {
        "current_user": current_user, "accounts_active": "dashboard",
        "period": period, "selected_date": selected_date, "selected_month": selected_month,
        "from_date": from_date, "to_date": to_date, "filter_error": filter_error,
        "period_label": period_label,
        "account_summary": {"income": income_total, "expenses": expense_total,
            "net_movement": income_total - expense_total, "sales": sales_total,
            "received": received_total, "outstanding": sales_total - received_total,
            "overdue": overdue_balance, "overdue_count": overdue_qs.count()},
        "recent_transactions": recent[:10],
        "overdue_sales": overdue_qs.order_by("due_date", "-pk")[:10],
        "income_count": income_qs.count(), "expense_count": expense_qs.count(),
        "sales_count": sales_qs.count(),
    }, status=400 if filter_error else 200)



@never_cache
@require_POST
def accounts_logout(request):
    user_id = request.session.get("user_id")
    session_role = str(request.session.get("position", "")).strip().lower().replace(" ", "_")
    if user_id and session_role not in {"accounts", "accounts_team"}:
        return HttpResponseForbidden("Use your own account's logout option.")

    if user_id:
        User.objects.filter(pk=user_id).update(
            status="inactive",
            last_logout_time=timezone.now(),
        )

    request.session.flush()
    return redirect("login_view")


from decimal import Decimal
from django.db.models import Sum
from .forms import AccountsIncomeForm
from .models import AccountsIncome
from django.views.decorators.http import require_http_methods


def _accounts_user(request):
    """Return an Accounts user only when both DB and session roles match."""
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    user = User.objects.filter(pk=user_id).first()
    if user is None:
        return None
    roles = {"accounts", "accounts_team"}
    database_role = str(user.job_Position or "").strip().lower().replace(" ", "_")
    session_role = str(request.session.get("position", "")).strip().lower().replace(" ", "_")
    return user if database_role in roles and session_role in roles else None


def _create_accounts_notification(*, kind, title, message, actor=None):
    """Create a separate notification for every Accounts user."""
    from uuid import uuid4

    from django.db import transaction
    from django.db.models import Value
    from django.db.models.functions import Lower, Replace, Trim
    from django.urls import reverse

    from .models import AccountsNotification, User

    routes = {
        "income": "accounts_income",
        "expense": "accounts_expenses",
        "sale": "accounts_sales",
        "payment": "accounts_sales",
        "reminder": "accounts_reminders",
    }

    if kind not in routes:
        raise ValueError("Unsupported Accounts notification kind.")

    recipient_ids = list(
        User.objects.annotate(
            accounts_role=Replace(
                Lower(Trim("job_Position")),
                Value(" "),
                Value("_"),
            )
        )
        .filter(accounts_role__in=["accounts", "accounts_team"])
        .values_list("pk", flat=True)
    )

    if not recipient_ids:
        return 0

    event_id = uuid4().hex
    target_url = reverse(routes[kind])

    notifications = [
        AccountsNotification(
            recipient_id=recipient_id,
            actor=actor,
            kind=kind,
            title=title,
            message=message,
            url=target_url,
            event_key=f"accounts:{event_id}:{recipient_id}",
        )
        for recipient_id in recipient_ids
    ]

    with transaction.atomic():
        AccountsNotification.objects.bulk_create(notifications)

    return len(notifications)

from pathlib import Path
from django.db import transaction
from django.db.models import F, Q
from django.http import FileResponse, JsonResponse
from django.urls import reverse
from .models import AccountsIncome, AccountsIncomeHistory
from .forms import AccountsIncomeForm
from django.contrib import messages
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_http_methods


def _income_snapshot(entry):
    return {
        "date": entry.date.isoformat(), "category": entry.category,
        "amount": str(entry.amount),
        "payment_method": entry.get_payment_method_display(),
        "description": entry.description, "reference": entry.reference,
        "receipt": Path(entry.receipt.name).name if entry.receipt else "",
        "branch": str(entry.branch_id or ""),
    }


def _income_audit(entry, actor, action, before=None):
    before = before or {}
    after = {} if action == "deleted" else _income_snapshot(entry)
    changes = {key: {"before": before.get(key, ""), "after": after.get(key, "")}
               for key in (before.keys() | after.keys()) if before.get(key, "") != after.get(key, "")}
    if changes or action != "updated":
        AccountsIncomeHistory.objects.create(income=entry, income_number=entry.pk,
            actor=actor, actor_name=getattr(actor, "name", "") or str(actor),
            action=action, changes=changes)


def _income_duplicate(form, exclude_pk=None):
    values = form.cleaned_data
    matches = AccountsIncome.objects.all()
    if exclude_pk:
        matches = matches.exclude(pk=exclude_pk)
    if values.get("reference"):
        matches = matches.filter(reference__iexact=values["reference"])
    else:
        matches = matches.filter(date=values["date"], amount=values["amount"],
            category__iexact=values["category"])
    return matches.exists()


def _income_duplicate_response():
    return JsonResponse({"ok": False, "duplicate": True,
        "message": "A similar income or the same reference already exists. Review it before saving again."}, status=409)



@never_cache
@require_http_methods(["GET", "POST"])
def accounts_income(request):
    import calendar
    import re
    from datetime import date
    from decimal import Decimal
    from io import BytesIO

    from django.core.paginator import Paginator
    from django.db.models import Q, Sum
    from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
    from django.shortcuts import redirect, render
    from django.utils import timezone

    if not request.session.get("user_id"):
        return redirect("login_view")
    current_user = _accounts_user(request)
    if current_user is None:
        return HttpResponseForbidden("You do not have access to Accounts income.")

    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    form = AccountsIncomeForm(request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        if _income_duplicate(form) and request.POST.get("confirm_duplicate") != "1":
            if is_ajax:
                return _income_duplicate_response()
            form.add_error(None, "A similar income already exists. Review the entry and use Save Anyway to confirm.")
        else:
            with transaction.atomic():
                income = form.save(commit=False)
                income.created_by = current_user
                income.branch_id = current_user.branch_id
                income.save()
                _income_audit(income, current_user, "created")
                _create_accounts_notification(
                    kind="income",
                    title="Income added",
                    message=(
                        f"{current_user.name} added income "
                        f"#{income.pk}: {income.category}, "
                        f"₹{income.amount:,.2f} "
                        f"on {income.date:%d %b %Y}."
                    ),
                    actor=current_user,
                )
            if is_ajax:
                return JsonResponse({"ok": True, "message": "Income added successfully.", "id": income.pk}, status=201)
            messages.success(request, "Income added successfully.")
            return redirect("accounts_income")

    if request.method == "POST" and is_ajax:
        return JsonResponse({
            "ok": False,
            "message": "Please correct the highlighted fields.",
            "errors": form.errors.get_json_data(),
        }, status=400)

    today = timezone.localdate()
    month_start = today.replace(day=1)
    month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    all_entries = AccountsIncome.objects.select_related(
        "created_by",
        "branch"
    )
    entries = all_entries
    query = request.GET.get("q", "").strip()[:200]
    if query:
        entries = entries.filter(
            Q(category__icontains=query)
            | Q(description__icontains=query)
            | Q(reference__icontains=query)
        )

    category_filter = request.GET.get("category", "").strip()[:100]
    if category_filter:
        entries = entries.filter(category__iexact=category_filter)

    period = request.GET.get("period", "all").strip()
    selected_date = request.GET.get("date", "").strip() or today.isoformat()
    selected_month = request.GET.get("month", "").strip() or today.strftime("%Y-%m")
    from_date = request.GET.get("start", "").strip()
    to_date = request.GET.get("end", "").strip()
    range_start = range_end = None
    filter_error = ""

    def read_date(value):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Invalid date format.")
        return date.fromisoformat(value)

    try:
        if period == "weekly":
            anchor = read_date(selected_date)
            monday_ordinal = max(date.min.toordinal(), anchor.toordinal() - anchor.weekday())
            range_start = date.fromordinal(monday_ordinal)
            range_end = date.fromordinal(min(date.max.toordinal(), monday_ordinal + 6))
        elif period == "monthly":
            if not re.fullmatch(r"\d{4}-\d{2}", selected_month):
                raise ValueError("Invalid month format.")
            year, month = map(int, selected_month.split("-"))
            range_start = date(year, month, 1)
            range_end = date(year, month, calendar.monthrange(year, month)[1])
        elif period == "custom":
            if not from_date or not to_date:
                raise ValueError("Choose both From Date and To Date.")
            range_start, range_end = read_date(from_date), read_date(to_date)
            if range_start > range_end:
                raise ValueError("From Date must be on or before To Date.")
        elif period != "all":
            raise ValueError("Choose a valid period.")
    except (ValueError, OverflowError) as error:
        filter_error = (
            str(error) if period == "custom"
            else "Choose a valid date, month or period."
        )
        range_start = range_end = None
        entries = entries.none()

    if range_start is not None and not filter_error:
        entries = entries.filter(date__range=(range_start, range_end))
    entries = entries.order_by("-date", "-id")

    def income_total(queryset):
        return queryset.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

    # Export the entire filtered queryset before applying pagination.
    if request.method == "GET" and request.GET.get("export") == "xlsx" and not filter_error:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Income"
        headers = ["Date", "Category", "Description", "Payment Method", "Reference", "Recorded By", "Amount (INR)"]
        sheet.append(headers)
        total = Decimal("0.00")
        for entry in entries.iterator():
            creator = getattr(entry.created_by, "name", "") or "—"
            sheet.append([
                entry.date, entry.category, entry.description,
                entry.get_payment_method_display(), entry.reference or "—",
                creator, entry.amount,
            ])
            row = sheet.max_row
            # User-entered strings must remain text, including values starting with '='.
            for column in range(2, 7):
                cell = sheet.cell(row, column)
                cell.value = str(cell.value or "")
                cell.data_type = "s"
                cell.alignment = Alignment(vertical="top", wrap_text=True)
            sheet.cell(row, 1).number_format = "dd mmm yyyy"
            for column in (7,):
                sheet.cell(row, column).number_format = "#,##0.00"
            total += entry.amount

        last_data_row = sheet.max_row
        sheet.append(["Total", None, None, None, None, None, total])
        total_row = sheet.max_row
        sheet.merge_cells(start_row=total_row, start_column=1, end_row=total_row, end_column=6)
        for column in (7,):
            sheet.cell(total_row, column).number_format = "#,##0.00"
        for cell in sheet[1]:
            cell.fill = PatternFill("solid", fgColor="5B32A7")
            cell.font = Font(color="FFFFFF", bold=True)
            cell.alignment = Alignment(vertical="center")
        for cell in sheet[total_row]:
            cell.fill = PatternFill("solid", fgColor="EDE9FE")
            cell.font = Font(bold=True)
        for column, width in enumerate([18, 25, 50, 22, 25, 25, 20], start=1):
            sheet.column_dimensions[get_column_letter(column)].width = width
        sheet.row_dimensions[1].height = 26
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = f"A1:G{last_data_row}"
        sheet.sheet_view.showGridLines = False
        output = BytesIO()
        workbook.save(output)
        workbook.close()
        response = HttpResponse(
            output.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="income_{today.isoformat()}.xlsx"'
        response["Cache-Control"] = "no-store"
        return response

    page_obj = Paginator(entries, 20).get_page(request.GET.get("page"))
    return render(request, "accounts/accounts_income.html", {
        "current_user": current_user,
        "accounts_active": "income",
        "form": form,
        "query": query,
        "period": period,
        "selected_date": selected_date,
        "selected_month": selected_month,
        "from_date": from_date,
        "to_date": to_date,
        "range_start": range_start,
        "range_end": range_end,
        "filter_error": filter_error,
        "has_filters": bool(query or period != "all" or category_filter),
        "category_filter": category_filter,
        "categories": all_entries.order_by("category").values_list("category", flat=True).distinct(),
        "page_obj": page_obj,
        "total_entries": entries.count(),
        "total_income": income_total(entries),
        "today_income": income_total(all_entries.filter(date=today)),
        "month_income": income_total(all_entries.filter(date__range=(month_start, month_end))),
        "month_label": month_start.strftime("%B %Y"),
    }, status=400 if request.method == "POST" or filter_error else 200)

@never_cache
@require_http_methods(["DELETE"]) 
def accounts_income_delete(request, pk):
    actor = _accounts_user(request)
    if actor is None:
        return JsonResponse({"ok": False, "message": "Please log in with an Accounts account."},
            status=403 if request.session.get("user_id") else 401)
    with transaction.atomic():
        entry = AccountsIncome.objects.select_for_update().filter(pk=pk).first()
        if entry is None:
            return JsonResponse({"ok": False, "message": "This income no longer exists."}, status=404)
        _income_audit(entry, actor, "deleted", _income_snapshot(entry))
        _create_accounts_notification(
            kind="income",
            title="Income deleted",
            message=(
                f"{actor.name} deleted income "
                f"#{entry.pk}: {entry.category}, "
                f"₹{entry.amount:,.2f} "
                f"on {entry.date:%d %b %Y}."
            ),
            actor=actor,
        )
        entry.delete()
    return JsonResponse({"ok": True, "message": "Income deleted successfully.", "id": pk})


@never_cache
@require_http_methods(["GET"])
def accounts_income_receipt(request, pk):
    if _accounts_user(request) is None:
        return JsonResponse({"ok": False, "message": "Accounts access required."}, status=403)
    entry = AccountsIncome.objects.filter(pk=pk).first()
    if entry is None or not entry.receipt:
        return JsonResponse({"ok": False, "message": "Receipt not available."}, status=404)
    try:
        handle = entry.receipt.open("rb")
    except (FileNotFoundError, OSError):
        return JsonResponse({"ok": False, "message": "Receipt file not available."}, status=404)
    suffix = Path(entry.receipt.name).suffix.lower()
    mime = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(suffix, "application/octet-stream")
    response = FileResponse(handle, as_attachment=request.GET.get("download") == "1",
        filename=f"income_{pk}_receipt{suffix}", content_type=mime)
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@require_http_methods(["GET"])
def accounts_income_history(request, pk):
    if _accounts_user(request) is None:
        return JsonResponse({"ok": False, "message": "Accounts access required."}, status=403)
    if not AccountsIncome.objects.filter(pk=pk).exists():
        return JsonResponse({"ok": False, "message": "This income no longer exists."}, status=404)
    items = AccountsIncomeHistory.objects.filter(income_id=pk)[:50]
    return JsonResponse({"ok": True, "items": [{"action": item.get_action_display(),
        "actor": item.actor_name or "—", "time": timezone.localtime(item.created_at).strftime("%d %b %Y, %I:%M %p"),
        "changes": item.changes} for item in items]})

from decimal import Decimal
from django.db.models import Q, Sum
from django.core.paginator import Paginator
from django.http import JsonResponse, HttpResponseForbidden
from django.contrib import messages
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from .forms import AccountsExpenseForm
from .models import AccountsExpense
from pathlib import Path
from django.db import transaction
from django.db.models import F, Q
from django.http import FileResponse, JsonResponse
from django.urls import reverse
from .models import AccountsExpenseHistory


def _expense_snapshot(entry):
    return {
        "date": entry.date.isoformat(), "category": entry.category,
        "amount": str(entry.amount), "paid_amount": str(entry.effective_paid_amount),
        "payment_method": entry.get_payment_method_display(), "paid_to": entry.paid_to,
        "description": entry.description, "reference": entry.reference,
        "receipt": Path(entry.receipt.name).name if entry.receipt else "",
        "branch": str(entry.branch_id or ""),
    }


def _expense_audit(entry, actor, action, before=None):
    before = before or {}
    after = {} if action == "deleted" else _expense_snapshot(entry)
    changes = {key: {"before": before.get(key, ""), "after": after.get(key, "")}
               for key in (before.keys() | after.keys()) if before.get(key, "") != after.get(key, "")}
    if changes or action != "updated":
        AccountsExpenseHistory.objects.create(expense=entry, expense_number=entry.pk,
            actor=actor, actor_name=getattr(actor, "name", "") or str(actor),
            action=action, changes=changes)


def _expense_duplicate(form, exclude_pk=None):
    values = form.cleaned_data
    matches = AccountsExpense.objects.all()
    if exclude_pk:
        matches = matches.exclude(pk=exclude_pk)
    if values.get("reference"):
        matches = matches.filter(reference__iexact=values["reference"])
    else:
        matches = matches.filter(date=values["date"], amount=values["amount"],
            category__iexact=values["category"], paid_to__iexact=values.get("paid_to", ""))
    return matches.exists()


def _expense_duplicate_response():
    return JsonResponse({"ok": False, "duplicate": True,
        "message": "A similar expense or the same reference already exists. Review it before saving again."}, status=409)



@never_cache
@require_http_methods(["GET", "POST"])
def accounts_expenses(request):
    import calendar
    import re
    from datetime import date
    from decimal import Decimal
    from io import BytesIO

    from django.core.paginator import Paginator
    from django.db.models import Q, Sum
    from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
    from django.shortcuts import redirect, render
    from django.utils import timezone

    if not request.session.get("user_id"):
        return redirect("login_view")
    current_user = _accounts_user(request)
    if current_user is None:
        return HttpResponseForbidden("You do not have access to Accounts expense.")

    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    form = AccountsExpenseForm(request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        if _expense_duplicate(form) and request.POST.get("confirm_duplicate") != "1":
            if is_ajax:
                return _expense_duplicate_response()
            form.add_error(None, "A similar expense already exists. Review the entry and use Save Anyway to confirm.")
        else:
            with transaction.atomic():
                expense = form.save(commit=False)
                expense.created_by = current_user
                expense.branch_id = current_user.branch_id
                expense.save()
                _expense_audit(expense, current_user, "created")
                _create_accounts_notification(
                    kind="expense",
                    title="Expense added",
                    message=(
                        f"{current_user.name} added expense "
                        f"#{expense.pk}: {expense.category}, "
                        f"₹{expense.amount:,.2f} "
                        f"on {expense.date:%d %b %Y}."
                    ),
                    actor=current_user,
                )
            if is_ajax:
                return JsonResponse({"ok": True, "message": "Expense added successfully.", "id": expense.pk}, status=201)
            messages.success(request, "Expense added successfully.")
            return redirect("accounts_expenses")

    if request.method == "POST" and is_ajax:
        return JsonResponse({
            "ok": False,
            "message": "Please correct the highlighted fields.",
            "errors": form.errors.get_json_data(),
        }, status=400)

    today = timezone.localdate()
    month_start = today.replace(day=1)
    month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    all_entries = AccountsExpense.objects.select_related(
        "created_by",
        "branch"
    )
    entries = all_entries
    query = request.GET.get("q", "").strip()[:200]
    if query:
        entries = entries.filter(
            Q(category__icontains=query)
            | Q(description__icontains=query)
            | Q(reference__icontains=query)
            | Q(paid_to__icontains=query)
        )

    category_filter = request.GET.get("category", "").strip()[:100]
    payment_filter = request.GET.get("status", "").strip()
    if category_filter:
        entries = entries.filter(category__iexact=category_filter)
    if payment_filter == "paid":
        entries = entries.filter(Q(paid_amount__isnull=True) | Q(paid_amount=F("amount")))
    elif payment_filter == "pending":
        entries = entries.filter(paid_amount=0)
    elif payment_filter == "partial":
        entries = entries.filter(paid_amount__gt=0, paid_amount__lt=F("amount"))
    else:
        payment_filter = ""

    period = request.GET.get("period", "all").strip()
    selected_date = request.GET.get("date", "").strip() or today.isoformat()
    selected_month = request.GET.get("month", "").strip() or today.strftime("%Y-%m")
    from_date = request.GET.get("start", "").strip()
    to_date = request.GET.get("end", "").strip()
    range_start = range_end = None
    filter_error = ""

    def read_date(value):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Invalid date format.")
        return date.fromisoformat(value)

    try:
        if period == "weekly":
            anchor = read_date(selected_date)
            monday_ordinal = max(date.min.toordinal(), anchor.toordinal() - anchor.weekday())
            range_start = date.fromordinal(monday_ordinal)
            range_end = date.fromordinal(min(date.max.toordinal(), monday_ordinal + 6))
        elif period == "monthly":
            if not re.fullmatch(r"\d{4}-\d{2}", selected_month):
                raise ValueError("Invalid month format.")
            year, month = map(int, selected_month.split("-"))
            range_start = date(year, month, 1)
            range_end = date(year, month, calendar.monthrange(year, month)[1])
        elif period == "custom":
            if not from_date or not to_date:
                raise ValueError("Choose both From Date and To Date.")
            range_start, range_end = read_date(from_date), read_date(to_date)
            if range_start > range_end:
                raise ValueError("From Date must be on or before To Date.")
        elif period != "all":
            raise ValueError("Choose a valid period.")
    except (ValueError, OverflowError) as error:
        filter_error = (
            str(error) if period == "custom"
            else "Choose a valid date, month or period."
        )
        range_start = range_end = None
        entries = entries.none()

    if range_start is not None and not filter_error:
        entries = entries.filter(date__range=(range_start, range_end))
    entries = entries.order_by("-date", "-id")

    def expense_total(queryset):
        return queryset.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

    # Export the entire filtered queryset before applying pagination.
    if request.method == "GET" and request.GET.get("export") == "xlsx" and not filter_error:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Expenses"
        headers = ["Date", "Category", "Description", "Paid To", "Payment Method", "Reference", "Recorded By", "Total Amount (INR)", "Paid Amount (INR)", "Balance (INR)", "Status"]
        sheet.append(headers)
        total = paid_total = balance_total = Decimal("0.00")
        for entry in entries.iterator():
            creator = getattr(entry.created_by, "name", "") or "—"
            sheet.append([
                entry.date, entry.category, entry.description, entry.paid_to or "—",
                entry.get_payment_method_display(), entry.reference or "—",
                creator, entry.amount, entry.effective_paid_amount, entry.balance_amount, entry.payment_status_label,
            ])
            row = sheet.max_row
            # User-entered strings must remain text, including values starting with '='.
            for column in range(2, 8):
                cell = sheet.cell(row, column)
                cell.value = str(cell.value or "")
                cell.data_type = "s"
                cell.alignment = Alignment(vertical="top", wrap_text=True)
            sheet.cell(row, 1).number_format = "dd mmm yyyy"
            for column in (8, 9, 10):
                sheet.cell(row, column).number_format = "#,##0.00"
            sheet.cell(row, 11).data_type = "s"
            paid_total += entry.effective_paid_amount
            balance_total += entry.balance_amount
            total += entry.amount

        last_data_row = sheet.max_row
        sheet.append(["Total", None, None, None, None, None, None, total, paid_total, balance_total, None])
        total_row = sheet.max_row
        sheet.merge_cells(start_row=total_row, start_column=1, end_row=total_row, end_column=7)
        for column in (8, 9, 10):
            sheet.cell(total_row, column).number_format = "#,##0.00"
        for cell in sheet[1]:
            cell.fill = PatternFill("solid", fgColor="5B32A7")
            cell.font = Font(color="FFFFFF", bold=True)
            cell.alignment = Alignment(vertical="center")
        for cell in sheet[total_row]:
            cell.fill = PatternFill("solid", fgColor="EDE9FE")
            cell.font = Font(bold=True)
        for column, width in enumerate([18, 25, 50, 25, 22, 25, 25, 20, 20, 20, 20], start=1):
            sheet.column_dimensions[get_column_letter(column)].width = width
        sheet.row_dimensions[1].height = 26
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = f"A1:K{last_data_row}"
        sheet.sheet_view.showGridLines = False
        output = BytesIO()
        workbook.save(output)
        workbook.close()
        response = HttpResponse(
            output.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="expense_{today.isoformat()}.xlsx"'
        response["Cache-Control"] = "no-store"
        return response

    page_obj = Paginator(entries, 20).get_page(request.GET.get("page"))
    return render(request, "accounts/accounts_expenses.html", {
        "current_user": current_user,
        "accounts_active": "expenses",
        "form": form,
        "query": query,
        "period": period,
        "selected_date": selected_date,
        "selected_month": selected_month,
        "from_date": from_date,
        "to_date": to_date,
        "range_start": range_start,
        "range_end": range_end,
        "filter_error": filter_error,
        "has_filters": bool(query or period != "all" or category_filter or payment_filter),
        "category_filter": category_filter,
        "payment_filter": payment_filter,
        "categories": all_entries.order_by("category").values_list("category", flat=True).distinct(),
        "page_obj": page_obj,
        "total_entries": entries.count(),
        "total_expense": expense_total(entries),
        "today_expense": expense_total(all_entries.filter(date=today)),
        "month_expense": expense_total(all_entries.filter(date__range=(month_start, month_end))),
        "month_label": month_start.strftime("%B %Y"),
    }, status=400 if request.method == "POST" or filter_error else 200)


@never_cache
@require_http_methods(["DELETE"])
def accounts_expense_delete(request, pk):
    if not request.session.get("user_id"):
        return JsonResponse({
            "ok": False,
            "message": "Please log in again."
        }, status=401)

    actor = _accounts_user(request)

    if actor is None:
        return JsonResponse({
            "ok": False,
            "message": "You do not have access to Accounts."
        }, status=403)

    with transaction.atomic():
        entry = (
            AccountsExpense.objects
            .select_for_update()
            .filter(pk=pk)
            .first()
        )

        if entry is None:
            return JsonResponse({
                "ok": False,
                "message": "This expense no longer exists."
            }, status=404)

        _expense_audit(
            entry, actor, "deleted",
            _expense_snapshot(entry)
        )

        _create_accounts_notification(
            kind="expense",
            title="Expense deleted",
            message=(
                f"{actor.name} deleted expense "
                f"#{entry.pk}: {entry.category}, "
                f"₹{entry.amount:,.2f} "
                f"on {entry.date:%d %b %Y}."
            ),
            actor=actor,
        )

        deleted_id = entry.pk
        entry.delete()

    return JsonResponse({
        "ok": True,
        "message": "Expense deleted successfully.",
        "id": deleted_id
    }, status=200)

@never_cache
@require_http_methods(["GET"])
def accounts_expense_receipt(request, pk):
    if _accounts_user(request) is None:
        return JsonResponse({"ok": False, "message": "Accounts access required."}, status=403)
    entry = AccountsExpense.objects.filter(pk=pk).first()
    if entry is None or not entry.receipt:
        return JsonResponse({"ok": False, "message": "Receipt not available."}, status=404)
    try:
        handle = entry.receipt.open("rb")
    except (FileNotFoundError, OSError):
        return JsonResponse({"ok": False, "message": "Receipt file not available."}, status=404)
    suffix = Path(entry.receipt.name).suffix.lower()
    mime = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(suffix, "application/octet-stream")
    response = FileResponse(handle, as_attachment=request.GET.get("download") == "1",
        filename=f"expense_{pk}_receipt{suffix}", content_type=mime)
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@require_http_methods(["GET"])
def accounts_expense_history(request, pk):
    if _accounts_user(request) is None:
        return JsonResponse({"ok": False, "message": "Accounts access required."}, status=403)
    if not AccountsExpense.objects.filter(pk=pk).exists():
        return JsonResponse({"ok": False, "message": "This expense no longer exists."}, status=404)
    items = AccountsExpenseHistory.objects.filter(expense_id=pk)[:50]
    return JsonResponse({"ok": True, "items": [{"action": item.get_action_display(),
        "actor": item.actor_name or "—", "time": timezone.localtime(item.created_at).strftime("%d %b %Y, %I:%M %p"),
        "changes": item.changes} for item in items]})


from decimal import Decimal
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Q, Sum
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from .models import AccountsSale
from .forms import AccountsSaleForm


def _sale_duplicate(form, exclude_pk=None):
    values = form.cleaned_data
    matches = AccountsSale.objects.all()
    if exclude_pk is not None:
        matches = matches.exclude(pk=exclude_pk)
    invoice = values.get("invoice_number", "").strip()
    if invoice:
        matches = matches.filter(invoice_number__iexact=invoice)
    else:
        matches = matches.filter(date=values["date"], amount=values["amount"],
            customer_name__iexact=values["customer_name"])
    return matches.exists()


def _sale_duplicate_response():
    return JsonResponse({"ok": False, "duplicate": True,
        "message": "A similar sale or the same invoice already exists. Review it before saving again."}, status=409)

from decimal import Decimal
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Q, Sum
from django.http import FileResponse, HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from django.urls import reverse
from pathlib import Path
from .models import AccountsSale, AccountsSalePayment
from .forms import AccountsSaleForm, AccountsSalePaymentForm


def _sale_duplicate(form, exclude_pk=None):
    values = form.cleaned_data
    matches = AccountsSale.objects.all()
    if exclude_pk is not None:
        matches = matches.exclude(pk=exclude_pk)
    invoice = values.get("invoice_number", "").strip()
    if invoice:
        matches = matches.filter(invoice_number__iexact=invoice)
    else:
        matches = matches.filter(date=values["date"], amount=values["amount"],
            customer_name__iexact=values["customer_name"])
    return matches.exists()


def _sale_duplicate_response():
    return JsonResponse({"ok": False, "duplicate": True,
        "message": "A similar sale or the same invoice already exists. Review it before saving again."}, status=409)


@never_cache
@require_http_methods(["GET", "POST"])
def accounts_sales(request):
    import calendar
    import re
    from datetime import date
    from io import BytesIO

    if not request.session.get("user_id"):
        return redirect("login_view")
    current_user = _accounts_user(request)
    if current_user is None:
        return HttpResponseForbidden("You do not have access to Accounts sales.")
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    form = AccountsSaleForm(request.POST if request.method == "POST" else None, request.FILES if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        if _sale_duplicate(form) and request.POST.get("confirm_duplicate") != "1":
            if is_ajax:
                return _sale_duplicate_response()
            form.add_error(None, "A similar sale already exists. Review it and use Save Anyway to confirm.")
        else:
            with transaction.atomic():
                sale = form.save(commit=False)
                sale.created_by = current_user
                sale.branch_id = current_user.branch_id
                sale.save()
                if sale.received_amount > 0:
                    AccountsSalePayment.objects.create(
                        sale=sale,
                        date=sale.date,
                        amount=sale.received_amount,
                        created_by=current_user,
                        payment_method="other",
                        note="Initial received amount at sale creation.",
                    )

                _create_accounts_notification(
                    kind="sale",
                    title="Sale added",
                    message=(
                        f"{current_user.name} added sale "
                        f"#{sale.pk} for {sale.customer_name}: "
                        f"₹{sale.amount:,.2f}. "
                        f"Received: ₹{sale.received_amount:,.2f}."
                    ),
                    actor=current_user,
                )
            if is_ajax:
                return JsonResponse({"ok": True, "message": "Sale added successfully.", "id": sale.pk}, status=201)
            messages.success(request, "Sale added successfully.")
            return redirect("accounts_sales")
    if request.method == "POST" and is_ajax:
        return JsonResponse({"ok": False, "message": "Please correct the highlighted fields.",
            "errors": form.errors.get_json_data()}, status=400)

    today = timezone.localdate()
    month_start = today.replace(day=1)
    month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    all_entries = AccountsSale.objects.select_related(
        "created_by",
        "branch"
    )
    entries = all_entries
    query = request.GET.get("q", "").strip()[:200]
    status_filter = request.GET.get("status", "").strip()
    if status_filter not in {"", "paid", "partial", "unpaid", "overdue"}:
        status_filter = ""
    if query:
        entries = entries.filter(Q(customer_name__icontains=query) |
            Q(invoice_number__icontains=query) | Q(description__icontains=query))
    if status_filter == "paid":
        entries = entries.filter(received_amount=F("amount"))
    elif status_filter == "partial":
        entries = entries.filter(received_amount__gt=0, received_amount__lt=F("amount"))
    elif status_filter == "unpaid":
        entries = entries.filter(received_amount=0)

    if status_filter == "overdue":
        entries = entries.filter(due_date__lt=today, received_amount__lt=F("amount"))

    period = request.GET.get("period", "all").strip()
    selected_date = request.GET.get("date", "").strip() or today.isoformat()
    selected_month = request.GET.get("month", "").strip() or today.strftime("%Y-%m")
    from_date = request.GET.get("start", "").strip()
    to_date = request.GET.get("end", "").strip()
    range_start = range_end = None
    filter_error = ""

    def read_date(value):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Invalid date format.")
        return date.fromisoformat(value)

    try:
        if period == "weekly":
            anchor = read_date(selected_date)
            monday_ordinal = max(date.min.toordinal(), anchor.toordinal() - anchor.weekday())
            range_start = date.fromordinal(monday_ordinal)
            range_end = date.fromordinal(min(date.max.toordinal(), monday_ordinal + 6))
        elif period == "monthly":
            if not re.fullmatch(r"\d{4}-\d{2}", selected_month):
                raise ValueError("Invalid month format.")
            year, month = map(int, selected_month.split("-"))
            range_start = date(year, month, 1)
            range_end = date(year, month, calendar.monthrange(year, month)[1])
        elif period == "custom":
            if not from_date or not to_date:
                raise ValueError("Choose both From Date and To Date.")
            range_start, range_end = read_date(from_date), read_date(to_date)
            if range_start > range_end:
                raise ValueError("From Date must be on or before To Date.")
        elif period != "all":
            raise ValueError("Choose a valid period.")
    except (ValueError, OverflowError) as error:
        filter_error = (
            str(error) if period == "custom"
            else "Choose a valid date, month or period."
        )
        range_start = range_end = None
        entries = entries.none()

    if range_start is not None and not filter_error:
        entries = entries.filter(date__range=(range_start, range_end))
    entries = entries.order_by("-date", "-id")

    totals = entries.aggregate(sales=Sum("amount"), received=Sum("received_amount"))
    total_sales = totals["sales"] or Decimal("0.00")
    total_received = totals["received"] or Decimal("0.00")
    total_balance = total_sales - total_received

    # Export all matching rows, before pagination.
    if request.method == "GET" and request.GET.get("export") == "xlsx" and not filter_error:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Sales"
        sheet.append(["Date", "Customer", "Invoice", "Description", "Sale Amount (INR)",
            "Received (INR)", "Balance (INR)", "Status", "Recorded By", "Due Date", "Overdue"])
        for entry in entries.iterator():
            sheet.append([entry.date, entry.customer_name, entry.invoice_number or "—",
                entry.description, entry.amount, entry.received_amount, entry.balance_amount,
                entry.payment_status_label, getattr(entry.created_by, "name", "") or "—", entry.due_date, "Yes" if entry.is_overdue else "No"])
            row = sheet.max_row
            for column in (2, 3, 4, 8, 9, 11):
                cell = sheet.cell(row, column)
                cell.value = str(cell.value or "")
                cell.data_type = "s"
                cell.alignment = Alignment(vertical="top", wrap_text=True)
            sheet.cell(row, 10).number_format = "dd mmm yyyy"
            sheet.cell(row, 1).number_format = "dd mmm yyyy"
            for column in (5, 6, 7):
                sheet.cell(row, column).number_format = "#,##0.00"
        last_data_row = sheet.max_row
        sheet.append(["Total", None, None, None, total_sales, total_received, total_balance, None, None, None, None])
        sheet.merge_cells(start_row=sheet.max_row, start_column=1, end_row=sheet.max_row, end_column=4)
        for cell in sheet[1]:
            cell.fill = PatternFill("solid", fgColor="5B32A7")
            cell.font = Font(color="FFFFFF", bold=True)
        for cell in sheet[sheet.max_row]:
            cell.fill = PatternFill("solid", fgColor="EDE9FE")
            cell.font = Font(bold=True)
        for column in (5, 6, 7):
            sheet.cell(sheet.max_row, column).number_format = "#,##0.00"
        for column, width in enumerate([18, 30, 25, 50, 22, 22, 22, 22, 28, 18, 14], start=1):
            sheet.column_dimensions[get_column_letter(column)].width = width
        sheet.row_dimensions[1].height = 26
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = f"A1:K{last_data_row}"
        sheet.sheet_view.showGridLines = False
        output = BytesIO()
        workbook.save(output)
        workbook.close()
        response = HttpResponse(output.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        response["Content-Disposition"] = f'attachment; filename="sales_{today.isoformat()}.xlsx"'
        response["Cache-Control"] = "no-store"
        return response

    page_obj = Paginator(entries, 20).get_page(request.GET.get("page"))
    def sales_total(queryset):
        return queryset.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    return render(request, "accounts/accounts_sales.html", {
        "current_user": current_user, "accounts_active": "sales", "form": form,
        "query": query, "status_filter": status_filter,
        "has_filters": bool(query or status_filter or period != "all"),
        "period": period, "selected_date": selected_date, "selected_month": selected_month,
        "from_date": from_date, "to_date": to_date, "range_start": range_start,
        "range_end": range_end, "filter_error": filter_error,
        "page_obj": page_obj, "total_entries": entries.count(), "total_sales": total_sales,
        "total_received": total_received, "total_balance": total_balance,
        "month_sales": sales_total(all_entries.filter(date__range=(month_start, month_end))),
        "today_sales": sales_total(all_entries.filter(date=today)),
        "month_label": month_start.strftime("%B %Y"),
    }, status=400 if request.method == "POST" or filter_error else 200)



@never_cache
@require_http_methods(["DELETE"]) 
def accounts_sale_delete(request, pk):
    actor = _accounts_user(request)
    if actor is None:
        return JsonResponse({
            "ok": False,
            "message": "Please log in with an Accounts account.",
        }, status=403 if request.session.get("user_id") else 401)

    with transaction.atomic():
        sale = (
            AccountsSale.objects
            .select_for_update()
            .filter(pk=pk)
            .first()
        )
        if sale is None:
            return JsonResponse({
                "ok": False,
                "message": "This sale no longer exists.",
            }, status=404)

        _create_accounts_notification(
            kind="sale",
            title="Sale deleted",
            message=(
                f"{actor.name} deleted sale "
                f"#{sale.pk} for {sale.customer_name}: "
                f"₹{sale.amount:,.2f}."
            ),
            actor=actor,
        )
        sale.delete()

    return JsonResponse({
        "ok": True,
        "message": "Sale deleted successfully.",
        "id": pk,
    })

@never_cache
@require_http_methods(["GET"])
def accounts_sale_invoice(request, pk):
    if _accounts_user(request) is None:
        return JsonResponse({"ok": False, "message": "Accounts access required."}, status=403)
    sale = AccountsSale.objects.filter(pk=pk).first()
    if sale is None or not sale.invoice_file:
        return JsonResponse({"ok": False, "message": "Invoice not available."}, status=404)
    try:
        handle = sale.invoice_file.open("rb")
    except (OSError, FileNotFoundError):
        return JsonResponse({"ok": False, "message": "Invoice file not available."}, status=404)
    suffix = Path(sale.invoice_file.name).suffix.lower()
    mime = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(suffix, "application/octet-stream")
    response = FileResponse(handle, as_attachment=request.GET.get("download") == "1",
        filename=f"sale_{pk}_invoice{suffix}", content_type=mime)
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@require_http_methods(["GET", "POST"])
def accounts_sale_payments(request, pk):
    actor = _accounts_user(request)
    if actor is None:
        return JsonResponse({"ok": False, "message": "Accounts access required."}, status=403)
    with transaction.atomic():
        sale = AccountsSale.objects.select_for_update().filter(pk=pk).first()
        if sale is None:
            return JsonResponse({"ok": False, "message": "This sale no longer exists."}, status=404)
        if request.method == "POST":
            form = AccountsSalePaymentForm(request.POST)
            if not form.is_valid():
                return JsonResponse({"ok": False, "message": "Please correct the highlighted fields.",
                    "errors": form.errors.get_json_data()}, status=400)
            token = form.cleaned_data["request_token"]
            existing = AccountsSalePayment.objects.filter(request_token=token).first()
            if existing:
                if existing.sale_id != pk or any(getattr(existing, key) != form.cleaned_data[key]
                        for key in ("date", "amount", "payment_method", "reference", "note")):
                    return JsonResponse({"ok": False, "message": "This payment request changed. Close and reopen Payments."}, status=409)
                return JsonResponse({"ok": True, "message": "Payment already recorded.", "id": existing.pk})
            if form.cleaned_data["date"] < sale.date:
                form.add_error("date", "Payment date cannot be before the sale date.")
            if form.cleaned_data["date"] > timezone.localdate():
                form.add_error("date", "Use the date the payment was received; future payments cannot be recorded.")
            if form.cleaned_data["amount"] > sale.balance_amount:
                form.add_error("amount", "Payment cannot exceed the outstanding balance.")
            if form.errors:
                return JsonResponse({"ok": False, "message": "Please correct the highlighted fields.",
                    "errors": form.errors.get_json_data()}, status=400)
            payment = form.save(commit=False)
            payment.sale, payment.created_by, payment.request_token = sale, actor, token
            changed = AccountsSale.objects.filter(pk=pk,
                received_amount__lte=F("amount") - payment.amount).update(
                    received_amount=F("received_amount") + payment.amount, updated_at=timezone.now())
            if not changed:
                return JsonResponse({"ok": False, "message": "Balance changed. Close and reopen Payments."}, status=409)
            payment.save()
            _create_accounts_notification(
                kind="payment",
                title="Sales payment received",
                message=(
                    f"{actor.name} recorded a payment of "
                    f"₹{payment.amount:,.2f} for "
                    f"{sale.customer_name}, sale #{sale.pk}, "
                    f"on {payment.date:%d %b %Y}."
                ),
                actor=actor,
            )
            return JsonResponse({
                "ok": True,
                "message": "Payment recorded successfully.",
                "id": payment.pk,
            })
        items = list(sale.payments.select_related("created_by").all())
        recorded = sum((item.amount for item in items), Decimal("0.00"))
        return JsonResponse({"ok": True, "customer": sale.customer_name,
            "received": str(sale.received_amount), "balance": str(sale.balance_amount),
            "opening_received": str(sale.received_amount - recorded),
            "today": timezone.localdate().isoformat(), "sale_date": sale.date.isoformat(),
            "items": [{"date": item.date.isoformat(), "amount": str(item.amount),
                "method": item.get_payment_method_display(), "reference": item.reference,
                "note": item.note, "actor": getattr(item.created_by, "name", "") or "—"} for item in items]})


from datetime import date as accounts_date, timedelta as accounts_timedelta
from decimal import Decimal
from django.db.models import Sum
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from .models import AccountsIncome, AccountsExpense, AccountsSale

def _accounts_report_range(params, today):
    period = params.get("period", "monthly")
    if period not in {"weekly", "monthly", "custom"}:
        period = "monthly"
    anchor = today
    start = today.replace(day=1)
    end = today
    error = ""
    try:
        raw_anchor = params.get("date", "")
        anchor = accounts_date.fromisoformat(raw_anchor) if raw_anchor else today
        if period == "weekly":
            start = anchor - accounts_timedelta(days=anchor.weekday())
            end = start + accounts_timedelta(days=6)
        elif period == "monthly":
            start = anchor.replace(day=1)
            next_month = (
                start.replace(year=start.year + 1, month=1)
                if start.month == 12
                else start.replace(month=start.month + 1)
            )
            end = next_month - accounts_timedelta(days=1)
        else:
            start = accounts_date.fromisoformat(params.get("start", ""))
            end = accounts_date.fromisoformat(params.get("end", ""))
        if end < start:
            error = "End date must be on or after the start date."
        elif (end - start).days > 365:
            error = "Select a date range of 366 days or fewer."
    except (ValueError, TypeError, OverflowError):
        error = "Enter valid dates for the selected report period."
    return period, anchor, start, end, error


def _accounts_report_data(start, end):
    income = AccountsIncome.objects.filter(date__range=(start, end))
    expenses = AccountsExpense.objects.filter(date__range=(start, end))
    sales = AccountsSale.objects.filter(date__range=(start, end))
    zero = Decimal("0.00")
    income_total = income.aggregate(total=Sum("amount"))["total"] or zero
    expense_total = expenses.aggregate(total=Sum("amount"))["total"] or zero
    sale_totals = sales.aggregate(total=Sum("amount"), received=Sum("received_amount"))
    sales_total = sale_totals["total"] or zero
    received_total = sale_totals["received"] or zero

    income_days = {
        item["date"]: item["total"]
        for item in income.order_by().values("date").annotate(total=Sum("amount"))
    }
    expense_days = {
        item["date"]: item["total"]
        for item in expenses.order_by().values("date").annotate(total=Sum("amount"))
    }
    sale_days = {
        item["date"]: item
        for item in sales.order_by().values("date").annotate(
            total=Sum("amount"), received=Sum("received_amount")
        )
    }
    daily_rows = []
    for offset in range((end - start).days + 1):
        day = start + accounts_timedelta(days=offset)
        day_income = income_days.get(day, zero)
        day_expense = expense_days.get(day, zero)
        day_sale = sale_days.get(day, {})
        day_total = day_sale.get("total", zero)
        day_received = day_sale.get("received", zero)
        daily_rows.append({
            "date": day,
            "income": day_income,
            "expenses": day_expense,
            "net_movement": day_income - day_expense,
            "sales": day_total,
            "received": day_received,
            "outstanding": day_total - day_received,
        })
    return {
        "income_total": income_total,
        "expense_total": expense_total,
        "net_movement": income_total - expense_total,
        "sales_total": sales_total,
        "received_total": received_total,
        "outstanding_total": sales_total - received_total,
        "income_count": income.count(),
        "expense_count": expenses.count(),
        "sales_count": sales.count(),
        "daily_rows": daily_rows,
    }


def _accounts_report_excel(data, start, end):
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Summary"
    summary.append(["Accounts Report", "Value"])
    summary.append(["Start Date", start])
    summary.append(["End Date", end])
    summary.append(["Income (INR)", data["income_total"]])
    summary.append(["Expenses (INR)", data["expense_total"]])
    summary.append(["Net Movement (INR)", data["net_movement"]])
    summary.append(["Sales (INR)", data["sales_total"]])
    summary.append(["Received Against Sales (INR)", data["received_total"]])
    summary.append(["Outstanding Against Sales (INR)", data["outstanding_total"]])
    summary.append(["Income Entries", data["income_count"]])
    summary.append(["Expense Entries", data["expense_count"]])
    summary.append(["Sales Entries", data["sales_count"]])
    summary.append(["Calculation", "Net Movement = Income - Expenses. Sales are shown separately."])
    summary.append(["Sales Payments", "Received/outstanding reflect current values of sales dated within this range."])
    summary["B2"].number_format = summary["B3"].number_format = "dd mmm yyyy"
    for row in range(4, 10):
        summary.cell(row, 2).number_format = '#,##0.00'

    daily = workbook.create_sheet("Daily Breakdown")
    daily.append(["Date", "Income (INR)", "Expenses (INR)", "Net Movement (INR)",
                  "Sales (INR)", "Received (INR)", "Outstanding (INR)"])
    for item in data["daily_rows"]:
        daily.append([item["date"], item["income"], item["expenses"], item["net_movement"],
                      item["sales"], item["received"], item["outstanding"]])
        daily.cell(daily.max_row, 1).number_format = "dd mmm yyyy"
        for column in range(2, 8):
            daily.cell(daily.max_row, column).number_format = '#,##0.00'

    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="5B3B87")
            cell.alignment = Alignment(vertical="center")
        sheet.row_dimensions[1].height = 25
        for column in range(1, sheet.max_column + 1):
            sheet.column_dimensions[get_column_letter(column)].width = (
                36 if sheet.title == "Summary" else 24
            )
    summary.column_dimensions["B"].width = 75
    summary["B13"].alignment = Alignment(wrap_text=True)
    summary["B14"].alignment = Alignment(wrap_text=True)
    summary.row_dimensions[13].height = summary.row_dimensions[14].height = 34
    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = (
        f'attachment; filename="accounts_report_{start.isoformat()}_{end.isoformat()}.xlsx"'
    )
    workbook.save(response)
    return response


@never_cache
@require_GET
def accounts_reports(request):
    if not request.session.get("user_id"):
        return redirect("login_view")
    current_user = _accounts_user(request)
    if current_user is None:
        return HttpResponseForbidden("You do not have access to Accounts reports.")
    period, anchor, start, end, error = _accounts_report_range(
        request.GET, timezone.localdate()
    )
    data = None if error else _accounts_report_data(start, end)
    if request.GET.get("export") == "xlsx" and not error:
        return _accounts_report_excel(data, start, end)
    return render(request, "accounts/reports.html", {
        "current_user": current_user,
        "accounts_active": "reports",
        "period": period,
        "anchor_date": anchor,
        "start_date": start,
        "end_date": end,
        "report_error": error,
        "report": data,
    }, status=400 if error else 200)

# Replace the two existing views below and add the new URL helper.
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST


def _accounts_notification_target(item):
    """Resolve existing Accounts destinations; never send users to another role's page."""

    import re
    from urllib.parse import urlsplit
    from django.urls import reverse

    routes = {
        "income": "accounts_income",
        "expense": "accounts_expenses",
        "sale": "accounts_sales",
        "payment": "accounts_sales",
        "reminder": "accounts_reminders",
        "note": "accounts_notepad",
    }

    # Department Requests
    if item.kind == "department_request":

        target = reverse("accounts_department_requests")

        if item.url and item.url.split("?", 1)[0] == target:
            return item.url

        return target

    # Existing Accounts notifications
    if item.kind in routes:
        return reverse(routes[item.kind])

    # Announcement notifications
    if item.kind == "announcement":

        match = re.fullmatch(
            r"/portal/announcements/(\d+)/",
            item.url or ""
        )

        if match:
            return reverse(
                "portal_announcement_detail",
                args=[int(match.group(1))]
            )

    # Meeting notifications
    if item.kind == "meeting":

        try:
            parsed = urlsplit(item.url or "")

            if (
                parsed.scheme == "https"
                and parsed.netloc == "meet.google.com"
                and parsed.path not in {"", "/"}
            ):
                return item.url

        except ValueError:
            pass

    return ""


@never_cache
@require_GET
def accounts_notifications(request):
    from django.core.paginator import Paginator
    from django.http import JsonResponse, HttpResponseForbidden
    from django.shortcuts import redirect, render
    from .models import AccountsNotification

    current_user = _accounts_user(request)
    if current_user is None:
        if not request.session.get("user_id"):
            return redirect("login_view")
        return HttpResponseForbidden("Accounts access required.")

    _process_accounts_reminders(current_user)

    inbox = AccountsNotification.objects.filter(
        recipient=current_user,
        is_archived=False,
    )
    unread_count = inbox.filter(is_read=False).count()

    selected_filter = request.GET.get("filter", "all")
    if selected_filter not in {"all", "unread", "read", "archived"}:
        selected_filter = "all"

    query = request.GET.get("q", "").strip()[:200]
    selected_kind = request.GET.get("kind", "").strip()
    if selected_kind not in {"", "income", "expense", "sale", "payment", "reminder", "note", "announcement", "meeting","department_request",}:
        selected_kind = ""
    archived = AccountsNotification.objects.filter(recipient=current_user, is_archived=True)
    items = archived if selected_filter == "archived" else inbox
    if query:
        from django.db.models import Q
        items = items.filter(Q(title__icontains=query) | Q(message__icontains=query))
    if selected_kind:
        items = items.filter(kind=selected_kind)
    if selected_filter == "unread":
        items = items.filter(is_read=False)
    elif selected_filter == "read":
        items = items.filter(is_read=True)

    page_obj = Paginator(items.order_by("-created_at", "-pk"), 20).get_page(request.GET.get("page"))

    for item in page_obj:
        item.target_url = _accounts_notification_target(item)

    # Used for live sidebar badge and notification list updates.
    if request.GET.get("format") == "json":
        return JsonResponse({
            "ok": True,
            "unread_count": unread_count,
            "total_count": inbox.count(),
            "archived_count": archived.count(),
            "result_count": page_obj.paginator.count,
            "page": page_obj.number,
            "num_pages": page_obj.paginator.num_pages,
            "items": [
                {
                    "id": item.pk,
                    "kind": item.kind,
                    "url": item.target_url,
                    "is_archived": item.is_archived,
                    "title": item.title,
                    "message": item.message,
                    "is_read": item.is_read,
                    "created_at": item.created_at.isoformat(),
                }
                for item in page_obj
            ],
        })

    from urllib.parse import urlencode
    return render(request, "accounts/accounts_notifications.html", {
        "current_user": current_user,
        "accounts_active": "notifications",
        "page_obj": page_obj,
        "selected_filter": selected_filter,
        "query": query,
        "notification_query": urlencode({"filter": selected_filter, "q": query, "kind": selected_kind}),
        "selected_kind": selected_kind,
        "archived_count": archived.count(),
        "result_count": page_obj.paginator.count,
        "unread_count": unread_count,
        "total_count": inbox.count(),
    })


@never_cache
@require_POST
def accounts_notification_action(request, pk):
    from django.http import JsonResponse
    from django.urls import reverse
    from .models import AccountsNotification

    current_user = _accounts_user(request)
    if current_user is None:
        return JsonResponse({
            "ok": False,
            "message": "Accounts access required.",
        }, status=403 if request.session.get("user_id") else 401)

    item = AccountsNotification.objects.filter(
        pk=pk,
        recipient=current_user,
    ).first()

    if item is None:
        return JsonResponse({
            "ok": False,
            "message": "Notification not found.",
        }, status=404)

    action = request.POST.get("action", "")
    target_url = ""

    if action in {"read", "open"}:
        item.is_read = True
        item.save(update_fields=["is_read"])

        if action == "open":
            target_url = _accounts_notification_target(item)

    elif action == "unread":
        item.is_read = False
        item.save(update_fields=["is_read"])

    elif action == "archive":
        item.is_archived = True
        item.save(update_fields=["is_archived"])

    elif action == "restore":
        item.is_archived = False
        item.save(update_fields=["is_archived"])

    else:
        return JsonResponse({
            "ok": False,
            "message": "Invalid notification action.",
        }, status=400)

    unread_count = AccountsNotification.objects.filter(
        recipient=current_user,
        is_archived=False,
        is_read=False,
    ).count()

    return JsonResponse({
        "ok": True,
        "message": {
            "read": "Marked as read.",
            "open": "Notification opened.",
            "unread": "Marked as unread.",
            "archive": "Notification archived.",
            "restore": "Notification restored to inbox.",
        }[action],
        "unread_count": unread_count,
        "url": target_url,
    })





@never_cache
@require_POST
def accounts_notifications_read_all(request):
    from django.http import JsonResponse
    from .models import AccountsNotification

    current_user = _accounts_user(request)
    if current_user is None:
        return JsonResponse({
            "ok": False,
            "message": "Accounts access required.",
        }, status=403 if request.session.get("user_id") else 401)

    AccountsNotification.objects.filter(
        recipient=current_user,
        is_archived=False,
        is_read=False,
    ).update(is_read=True)

    return JsonResponse({
        "ok": True,
        "message": "All notifications marked as read.",
        "unread_count": 0,
    })


def _process_accounts_reminders(owner):
    from uuid import uuid4

    from django.db import transaction
    from django.urls import reverse
    from django.utils import timezone

    from .models import AccountsNotification, AccountsReminder
    import logging

    logger = logging.getLogger(__name__)

    now = timezone.now()

    due_ids = list(
        AccountsReminder.objects.filter(
            owner=owner,
            is_completed=False,
            notified_at__isnull=True,
            remind_at__lte=now,
        )
        .order_by("remind_at", "id")
        .values_list("pk", flat=True)[:200]
    )

    created_count = 0

    for reminder_id in due_ids:
        with transaction.atomic():
            reminder = (
                AccountsReminder.objects
                .select_for_update()
                .filter(
                    pk=reminder_id,
                    owner=owner,
                    is_completed=False,
                    notified_at__isnull=True,
                    remind_at__lte=now,
                )
                .first()
            )

            if reminder is None:
                continue

            claimed = AccountsReminder.objects.filter(
                pk=reminder.pk,
                is_completed=False,
                notified_at__isnull=True,
            ).update(notified_at=now)

            if not claimed:
                continue

            event_time = timezone.localtime(
                reminder.event_at
            ).strftime("%d %b %Y, %I:%M %p")

            notification = AccountsNotification.objects.create(
                recipient=owner,
                kind="reminder",
                title=reminder.title,
                message=(
                    f"Reminder: {reminder.title}\n"
                    f"Event: {event_time}"
                    + (
                        f"\n{reminder.description}"
                        if reminder.description else ""
                    )
                ),
                url=reverse("accounts_notifications"),
                event_key=(
                    f"accounts-reminder:"
                    f"{reminder.pk}:{uuid4().hex}"
                ),
            )

            AccountsReminder.objects.filter(
                pk=reminder.pk
            ).update(notification=notification)

            # Windows Push: Accounts Reminders only.
            push_portal = str(
                owner.job_Position or ""
            ).strip().lower().replace(" ", "_")

            if push_portal in {"accounts", "accounts_team"}:

                def deliver_accounts_reminder_push(
                    recipient=owner,
                    portal=push_portal,
                    push_title=f"Reminder: {reminder.title}",
                    push_message=(
                        f"Event: {event_time}"
                        + (
                            f"\n{reminder.description[:180]}"
                            if reminder.description else ""
                        )
                    ),
                    push_url=reverse("accounts_reminders"),
                    push_tag=f"accounts-due-reminder-{reminder.pk}",
                ):
                    try:
                        from .components.windows_push.delivery import (
                            send_windows_push,
                        )

                        result = send_windows_push(
                            recipient=recipient,
                            portal=portal,
                            title=push_title,
                            message=push_message,
                            url=push_url,
                            tag=push_tag,
                        )

                        logger.info(
                            "Accounts reminder Windows Push %s: %s",
                            push_tag,
                            result,
                        )

                    except Exception:
                        logger.exception(
                            "Accounts reminder Windows Push failed for %s",
                            push_tag,
                        )

                transaction.on_commit(
                    deliver_accounts_reminder_push
                )

            created_count += 1

    return created_count


@never_cache
@require_http_methods(["GET", "POST"])
def accounts_reminders(request):
    import calendar
    import re
    from datetime import date

    from django.contrib import messages
    from django.db import transaction
    from django.http import JsonResponse, HttpResponseForbidden
    from django.shortcuts import redirect, render
    from django.utils import timezone
    from django.utils.dateparse import parse_datetime

    from .models import AccountsNotification, AccountsReminder

    current_user = _accounts_user(request)

    if current_user is None:
        if not request.session.get("user_id"):
            return redirect("login_view")
        return HttpResponseForbidden("Accounts access required.")

    is_ajax = (
        request.headers.get("X-Requested-With")
        == "XMLHttpRequest"
    )

    def serialize(reminder):
        local_event = timezone.localtime(reminder.event_at)
        local_remind = timezone.localtime(reminder.remind_at)

        return {
            "id": reminder.pk,
            "title": reminder.title,
            "description": reminder.description,
            "date": local_event.strftime("%Y-%m-%d"),
            "event_at": local_event.strftime("%Y-%m-%dT%H:%M"),
            "remind_at": local_remind.strftime("%Y-%m-%dT%H:%M"),
            "is_completed": reminder.is_completed,
        }

    def parse_local_datetime(value):
        try:
            parsed = parse_datetime(value or "")
            if parsed and timezone.is_naive(parsed):
                parsed = timezone.make_aware(
                    parsed,
                    timezone.get_current_timezone(),
                )
            return parsed
        except (ValueError, TypeError, OverflowError):
            return None

    def failure(message, status=400):
        if is_ajax:
            return JsonResponse({
                "ok": False,
                "message": message,
            }, status=status)

        messages.error(request, message)
        return redirect("accounts_reminders")

    def success(message, reminder=None, deleted_id=None):
        if is_ajax:
            unread_count = AccountsNotification.objects.filter(
                recipient=current_user,
                is_archived=False,
                is_read=False,
            ).count()

            return JsonResponse({
                "ok": True,
                "message": message,
                "id": reminder.pk if reminder else deleted_id,
                "is_completed": (
                    reminder.is_completed if reminder else None
                ),
                "item": serialize(reminder) if reminder else None,
                "unread_count": unread_count,
            })

        messages.success(request, message)
        return redirect("accounts_reminders")

    reminders = AccountsReminder.objects.filter(
        owner=current_user
    )

    if request.method == "POST":
        action = request.POST.get("action", "")

        if action not in {
            "create", "update", "complete", "reopen"
        }:
            return failure("Invalid reminder action.")

        with transaction.atomic():
            reminder = None

            if action != "create":
                try:
                    reminder_id = int(
                        request.POST.get("reminder_id", "")
                    )
                except (ValueError, TypeError):
                    return failure("Invalid reminder ID.")

                reminder = (
                    reminders.select_for_update()
                    .filter(pk=reminder_id)
                    .first()
                )

                if reminder is None:
                    return failure(
                        "Reminder not found.",
                        status=404,
                    )

            if action == "delete":
                deleted_id = reminder.pk

                if reminder.notification_id:
                    AccountsNotification.objects.filter(
                        pk=reminder.notification_id,
                        recipient=current_user,
                    ).update(is_archived=True)

                reminder.delete()
                return success(
                    "Reminder deleted.",
                    deleted_id=deleted_id,
                )

            if action in {"complete", "reopen"}:
                reminder.is_completed = action == "complete"
                reminder.save(
                    update_fields=["is_completed", "updated_at"]
                )

                if (
                    reminder.is_completed
                    and reminder.notification_id
                ):
                    AccountsNotification.objects.filter(
                        pk=reminder.notification_id,
                        recipient=current_user,
                    ).update(is_read=True)

                return success(
                    "Reminder completed."
                    if reminder.is_completed
                    else "Reminder reopened.",
                    reminder,
                )

            title = request.POST.get("title", "").strip()
            description = request.POST.get(
                "description", ""
            ).strip()

            event_at = parse_local_datetime(
                request.POST.get("event_at")
            )
            remind_at = parse_local_datetime(
                request.POST.get("remind_at")
            )

            if not title or len(title) > 180:
                return failure(
                    "Enter a title with a maximum of 180 characters."
                )

            if event_at is None or remind_at is None:
                return failure(
                    "Enter valid event and reminder dates and times."
                )

            if remind_at > event_at:
                return failure(
                    "Reminder time must be on or before the event."
                )

            schedule_changed = (
                reminder is None
                or reminder.event_at != event_at
                or reminder.remind_at != remind_at
            )

            if schedule_changed and remind_at <= timezone.now():
                return failure("Choose a future reminder time.")

            if reminder is None:
                reminder = AccountsReminder(owner=current_user)

            if schedule_changed:
                if reminder.notification_id:
                    AccountsNotification.objects.filter(
                        pk=reminder.notification_id,
                        recipient=current_user,
                    ).update(is_archived=True)

                reminder.notified_at = None
                reminder.notification = None
                reminder.is_completed = False

            reminder.title = title
            reminder.description = description
            reminder.event_at = event_at
            reminder.remind_at = remind_at
            reminder.save()

            return success(
                "Reminder created."
                if action == "create"
                else "Reminder updated.",
                reminder,
            )

    _process_accounts_reminders(current_user)

    today = timezone.localdate()
    month_value = request.GET.get(
        "month", today.strftime("%Y-%m")
    )

    try:
        if not re.fullmatch(r"\d{4}-\d{2}", month_value):
            raise ValueError
        selected_month = date.fromisoformat(
            month_value + "-01"
        )
    except (ValueError, TypeError):
        selected_month = today.replace(day=1)

    month_reminders = reminders.filter(
        event_at__year=selected_month.year,
        event_at__month=selected_month.month,
    ).order_by("event_at", "id")

    calendar_items = [
        serialize(reminder)
        for reminder in month_reminders
    ]

    context = {
        "current_user": current_user,
        "accounts_active": "reminders",
        "selected_month": selected_month.strftime("%Y-%m"),
        "month_label": selected_month.strftime("%B %Y"),
        "calendar_weeks": calendar.Calendar(
            firstweekday=0
        ).monthdayscalendar(
            selected_month.year,
            selected_month.month,
        ),
        "calendar_items": calendar_items,
        "today": today.isoformat(),
        "reminders": month_reminders,
    }

    if request.GET.get("format") == "json":
        return JsonResponse({
            "ok": True,
            "selected_month": context["selected_month"],
            "month_label": context["month_label"],
            "calendar_weeks": context["calendar_weeks"],
            "items": calendar_items,
            "today": context["today"],
        })

    return render(
        request,
        "accounts/accounts_reminders.html",
        context,
    )



@never_cache
@require_http_methods(["DELETE"])
def accounts_reminder_delete(request, pk):
    from django.db import transaction
    from django.http import JsonResponse

    from .models import AccountsNotification, AccountsReminder

    current_user = _accounts_user(request)
    import logging

    logger = logging.getLogger(__name__)

    logger.warning(
        "ACCOUNTS DELETE AUTH: user_id=%s, session_position=%s, "
        "authenticated=%s, resolved_user=%s",
        request.session.get("user_id"),
        request.session.get("position"),
        request.user.is_authenticated,
        current_user.pk if current_user else None,
    )

    if current_user is None:
        return JsonResponse({
            "ok": False,
            "message": "Accounts access required.",
        }, status=403)

    with transaction.atomic():
        reminder = (
            AccountsReminder.objects
            .select_for_update()
            .filter(
                pk=pk,
                owner=current_user,
            )
            .first()
        )

        if reminder is None:
            return JsonResponse({
                "ok": False,
                "message": "Reminder not found.",
            }, status=404)

        deleted_id = reminder.pk

        if reminder.notification_id:
            AccountsNotification.objects.filter(
                pk=reminder.notification_id,
                recipient=current_user,
            ).update(is_archived=True)

        reminder.delete()

    unread_count = AccountsNotification.objects.filter(
        recipient=current_user,
        is_archived=False,
        is_read=False,
    ).count()

    return JsonResponse({
        "ok": True,
        "message": "Reminder deleted.",
        "id": deleted_id,
        "unread_count": unread_count,
    })

from urllib.parse import urlencode
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_http_methods
from .models import Notepad


@never_cache
@require_http_methods(["GET", "POST"])
def accounts_notepad(request):
    if not request.session.get("user_id"):
        return redirect("login_view")
    user = _accounts_user(request)
    if user is None:
        return HttpResponseForbidden("Accounts access required.")
    owned = Notepad.objects.filter(user=user)
    params = request.POST if request.method == "POST" else request.GET
    query = params.get("q", "").strip()[:200]
    sort = params.get("sort", "updated")
    orderings = {"updated": ("-updated_at", "-id"), "created": ("-created_at", "-id"), "title": ("title", "id")}
    if sort not in orderings:
        sort = "updated"
    notes = owned
    if query:
        notes = notes.filter(Q(title__icontains=query) | Q(content__icontains=query))
    page_obj = Paginator(notes.order_by(*orderings[sort]), 4).get_page(params.get("page"))
    selected_id = request.POST.get("note_id") if request.method == "POST" else None
    note = None
    if selected_id:
        try:
            selected_id = int(selected_id)
        except (ValueError, TypeError):
            return HttpResponseBadRequest("Invalid note ID.")
        note = get_object_or_404(owned, pk=selected_id)
    error = ""
    title = note.title if note else ""
    content = (note.content or "") if note else ""
    if request.method == "POST":
        title = request.POST.get("title", "").strip() or "Untitled"
        content = request.POST.get("content", "")
        if len(title) > 255:
            error = "Title must be 255 characters or fewer."
        elif not content.strip():
            error = "Write some content before saving the note."
        else:
            if note:
                note.title, note.content = title, content
                note.save()
                _accounts_notepad_notification(user, note.title, "updated")               
                if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse({
                        "ok": True, "id": note.pk, "title": note.title,
                        "content": note.content or "",
                        "updated_at": timezone.localtime(note.updated_at).strftime("%d %b %Y, %I:%M %p"),
                    })
                messages.success(request, "Note updated successfully.")
            else:
                note = Notepad.objects.create(
                    user=user,
                    title=title,
                    content=content,
                )
                _accounts_notepad_notification(user, note.title, "created")
                messages.success(request, "Note created successfully.")
            return redirect(reverse("accounts_notepad") + "?" + urlencode({
                "q": query if selected_id else "", "sort": sort if selected_id else "updated", "page": page_obj.number if selected_id else 1,
            }))
    if error and selected_id and request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": False, "message": error}, status=400)
    response = render(request, "accounts/accounts_notepad.html", {
        "current_user": user, "accounts_active": "notepad",
        "note": None, "page_obj": page_obj, "query": query, "sort": sort,
        "form_title": title if not selected_id else "", "form_content": content if not selected_id else "", "note_error": error,
        "total_notes": owned.count(),
    })
    if error:
        response.status_code = 400
    return response


# @never_cache
# @require_POST
# def accounts_notepad_delete(request, pk):
#     if not request.session.get("user_id"):
#         return redirect("login_view")
#     user = _accounts_user(request)
#     if user is None:
#         return HttpResponseForbidden("Accounts access required.")
#     note = get_object_or_404(Notepad, pk=pk, user=user)
#     note_title = note.title
#     note.delete()
#     _accounts_notepad_notification(user, note_title, "deleted")
#     messages.success(request, "Note deleted successfully.")
#     sort = request.POST.get("sort", "updated")
#     if sort not in {"updated", "created", "title"}:
#         sort = "updated"
#     return redirect(reverse("accounts_notepad") + "?" + urlencode({
#         "q": request.POST.get("q", "").strip()[:200],
#         "sort": sort, "page": request.POST.get("page", "1"),
#     }))


@never_cache
@require_http_methods(["DELETE"])
def accounts_notepad_delete(request, pk):
    user = _accounts_user(request)
    if user is None:
        return JsonResponse({"ok": False, "message": "Accounts access required."},
                            status=403 if request.session.get("user_id") else 401)
    note = get_object_or_404(Notepad, pk=pk, user=user)
    note_title = note.title
    note.delete()
    _accounts_notepad_notification(user, note_title, "deleted")
    return JsonResponse({"ok": True, "message": "Note deleted successfully."})


def _accounts_notepad_notification(user, note_title, action):
    from uuid import uuid4
    from django.urls import reverse
    from .models import AccountsNotification

    labels = {
        "created": "Note created",
        "updated": "Note updated",
        "deleted": "Note deleted",
    }

    AccountsNotification.objects.create(
        recipient=user,
        kind="note",
        title=labels[action],
        message=f'{labels[action]}: "{note_title}"',
        url=reverse("accounts_notepad"),
        event_key=f"accounts-note:{uuid4().hex}",
    )

from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

@never_cache
@require_http_methods(["GET", "POST"])
def accounts_profile(request):
    from django import forms
    from django.contrib import messages
    from django.db import IntegrityError, transaction
    from django.http import HttpResponseForbidden, JsonResponse
    from django.shortcuts import redirect, render
    from .models import User

    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    user = _accounts_user(request)
    if user is None:
        if is_ajax:
            return JsonResponse({"success": False, "message": "Please sign in with an Accounts account."}, status=403 if request.session.get("user_id") else 401)
        if not request.session.get("user_id"):
            return redirect("login_view")
        return HttpResponseForbidden("Accounts access required.")

    class ProfileForm(forms.ModelForm):
        class Meta:
            model = User
            fields = ["name", "email", "phone"]

        def clean_name(self):
            name = self.cleaned_data["name"].strip()
            if not name:
                raise forms.ValidationError("Enter your full name.")
            return name

    form = ProfileForm(instance=user)
    error = ""

    def fail(message, errors=None):
        if is_ajax:
            return JsonResponse({"success": False, "message": message, "errors": errors or {}}, status=400)
        messages.error(request, message)
        return redirect("accounts_profile")

    def result(message):
        if is_ajax:
            return JsonResponse({
                "success": True,
                "message": message,
                "name": user.name,
                "email": user.email,
                "phone": user.phone or "",
                "image_url": user.profile_image.url if user.profile_image else "",
                "initial": (user.name or user.username or "A")[:1].upper(),
            })
        messages.success(request, message)
        return redirect("accounts_profile")

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "upload_photo":
            upload = request.FILES.get("profile_image")
            if not upload:
                return fail("Choose a profile photo.")
            if upload.size > 5 * 1024 * 1024:
                return fail("Choose an image smaller than 5 MB.")
            try:
                image = forms.ImageField().clean(upload)
                if getattr(image, "image", None).format not in {"JPEG", "PNG", "WEBP"}:
                    return fail("Use a JPG, PNG or WebP image.")
            except forms.ValidationError:
                return fail("Choose a valid JPG, PNG or WebP image.")
            user.profile_image = image
            user.save(update_fields=["profile_image"])
            return result("Profile photo updated successfully.")

        if action != "edit_profile":
            return fail("Invalid profile action.")

        form = ProfileForm(request.POST, instance=user)
        if form.is_valid():
            try:
                with transaction.atomic():
                    user = form.save(commit=False)
                    # Save only editable personal fields; retain employment fields.
                    user.save(update_fields=["name", "email", "phone"])
            except IntegrityError:
                return fail("This email is already in use. Choose another email.")
            return result("Profile updated successfully.")
        error = "Please correct the highlighted fields."
        if is_ajax:
            return fail(error, form.errors.get_json_data())

    return render(request, "accounts/accounts_profile.html", {
        "current_user": user,
        "profile_user": user,
        "accounts_active": "profile",
        "profile_form": form,
        "profile_error": error,
    }, status=400 if error else 200)


@never_cache
@require_http_methods(["GET", "POST"])
def accounts_income_edit(request, pk):
    actor = _accounts_user(request)
    if actor is None:
        return JsonResponse({"ok": False, "message": "Please log in with an Accounts account."},
            status=403 if request.session.get("user_id") else 401)
    with transaction.atomic():
        entry = AccountsIncome.objects.select_for_update().filter(pk=pk).first()
        if entry is None:
            return JsonResponse({"ok": False, "message": "This income no longer exists."}, status=404)
        if request.method == "GET":
            return JsonResponse({"ok": True, "item": {
                "date": entry.date.isoformat(), "category": entry.category,
                "amount": str(entry.amount),
                "payment_method": entry.payment_method,
                "description": entry.description, "reference": entry.reference,
            }, "receipt_url": reverse("accounts_income_receipt", args=[entry.pk]) if entry.receipt else ""})
        before = _income_snapshot(entry)
        form = AccountsIncomeForm(request.POST, request.FILES, instance=entry)
        if not form.is_valid():
            return JsonResponse({"ok": False, "message": "Please correct the highlighted fields.",
                "errors": form.errors.get_json_data()}, status=400)
        # Recheck duplicates when identifying fields change.
        identifying = {"date", "category", "amount", "reference"}
        if any(str(form.cleaned_data.get(key) or "") != before.get(key, "") for key in identifying) and _income_duplicate(form, entry.pk) and request.POST.get("confirm_duplicate") != "1":
            return _income_duplicate_response()
        entry = form.save(commit=False)
        if request.POST.get("remove_receipt") == "1" and not request.FILES.get("receipt"):
            entry.receipt = ""
        entry.save()
        _income_audit(entry, actor, "updated", before)
        _create_accounts_notification(
            kind="income",
            title="Income updated",
            message=(
                f"{actor.name} updated income "
                f"#{entry.pk}: {entry.category}, "
                f"₹{entry.amount:,.2f} "
                f"on {entry.date:%d %b %Y}."
            ),
            actor=actor,
        )
    return JsonResponse({"ok": True, "message": "Income updated successfully.", "id": entry.pk})


@never_cache
@require_http_methods(["GET", "POST"])
def accounts_expense_edit(request, pk):
    actor = _accounts_user(request)
    if actor is None:
        return JsonResponse({"ok": False, "message": "Please log in with an Accounts account."},
            status=403 if request.session.get("user_id") else 401)
    with transaction.atomic():
        entry = AccountsExpense.objects.select_for_update().filter(pk=pk).first()
        if entry is None:
            return JsonResponse({"ok": False, "message": "This expense no longer exists."}, status=404)
        if request.method == "GET":
            return JsonResponse({"ok": True, "item": {
                "date": entry.date.isoformat(), "category": entry.category,
                "amount": str(entry.amount), "paid_amount": str(entry.effective_paid_amount),
                "payment_method": entry.payment_method, "paid_to": entry.paid_to,
                "description": entry.description, "reference": entry.reference,
            }, "receipt_url": reverse("accounts_expense_receipt", args=[entry.pk]) if entry.receipt else ""})
        before = _expense_snapshot(entry)
        form = AccountsExpenseForm(request.POST, request.FILES, instance=entry)
        if not form.is_valid():
            return JsonResponse({"ok": False, "message": "Please correct the highlighted fields.",
                "errors": form.errors.get_json_data()}, status=400)
        # Recheck duplicates when identifying fields change; editing only paid amount is safe.
        identifying = {"date", "category", "amount", "paid_to", "reference"}
        if any(str(form.cleaned_data.get(key) or "") != before.get(key, "") for key in identifying) and _expense_duplicate(form, entry.pk) and request.POST.get("confirm_duplicate") != "1":
            return _expense_duplicate_response()
        entry = form.save(commit=False)
        if request.POST.get("remove_receipt") == "1" and not request.FILES.get("receipt"):
            entry.receipt = ""
        entry.save()
        _expense_audit(entry, actor, "updated", before)
        _create_accounts_notification(
            kind="expense",
            title="Expense updated",
            message=(
                f"{actor.name} updated expense "
                f"#{entry.pk}: {entry.category}, "
                f"₹{entry.amount:,.2f} "
                f"on {entry.date:%d %b %Y}."
            ),
            actor=actor,
        )
    return JsonResponse({"ok": True, "message": "Expense updated successfully.", "id": entry.pk})


@never_cache
@require_http_methods(["GET", "POST"])
def accounts_sale_edit(request, pk):
    actor = _accounts_user(request)
    if actor is None:
        return JsonResponse({"ok": False, "message": "Please log in with an Accounts account."},
            status=403 if request.session.get("user_id") else 401)
    with transaction.atomic():
        sale = AccountsSale.objects.select_for_update().filter(pk=pk).first()
        if sale is None:
            return JsonResponse({"ok": False, "message": "This sale no longer exists."}, status=404)
        if request.method == "GET":
            return JsonResponse({"ok": True, "item": {
                "date": sale.date.isoformat(), "customer_name": sale.customer_name,
                "invoice_number": sale.invoice_number, "description": sale.description,
                "amount": str(sale.amount), "due_date": sale.due_date.isoformat() if sale.due_date else ""},
                "invoice_url": reverse("accounts_sale_invoice", args=[sale.pk]) if sale.invoice_file else "",
                "received_amount": str(sale.received_amount)})
        before = {"date": sale.date.isoformat(), "customer_name": sale.customer_name,
            "invoice_number": sale.invoice_number, "amount": str(sale.amount)}
        form = AccountsSaleForm(request.POST, request.FILES, instance=sale)
        if not form.is_valid():
            return JsonResponse({"ok": False, "message": "Please correct the highlighted fields.",
                "errors": form.errors.get_json_data()}, status=400)
        if (any(str(form.cleaned_data.get(key) or "") != value for key, value in before.items())
                and _sale_duplicate(form, sale.pk) and request.POST.get("confirm_duplicate") != "1"):
            return _sale_duplicate_response()
        sale = form.save(commit=False)
        if request.POST.get("remove_invoice") == "1" and not request.FILES.get("invoice_file"):
            sale.invoice_file = ""
        sale.save()
        _create_accounts_notification(
            kind="sale",
            title="Sale updated",
            message=(
                f"{actor.name} updated sale "
                f"#{sale.pk} for {sale.customer_name}: "
                f"₹{sale.amount:,.2f}."
            ),
            actor=actor,
        )
    return JsonResponse({
        "ok": True,
        "message": "Sale updated successfully.",
        "id": sale.pk,
    })
from .quotation_service_views import (
    prepare_quotation_pricing,
    persist_quotation_pricing,
    record_quotation_creation,
    ensure_quotation_revision,
    record_quotation_revision,
)


@never_cache
@require_GET
def accounts_quotations(request):
    if not request.session.get("user_id"):
        return redirect("login_view")

    current_user = _accounts_user(request)

    if current_user is None:
        return HttpResponseForbidden(
            "You do not have access to Accounts quotations."
        )

    from datetime import date

    entries = AccountsQuotation.objects.select_related(
        "template",
        "created_by",
    )

    query = request.GET.get("q", "").strip()[:200]
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()

    date_error = ""

    if query:
        entries = entries.filter(
            Q(quotation_number__icontains=query)
            | Q(customer_name__icontains=query)
            | Q(company_name__icontains=query)
            | Q(project_title__icontains=query)
        )

    parsed_from = None
    parsed_to = None

    try:
        if date_from:
            parsed_from = date.fromisoformat(date_from)

        if date_to:
            parsed_to = date.fromisoformat(date_to)

    except ValueError:
        date_error = "Please select valid dates."
        date_from = ""
        date_to = ""

    if not date_error and parsed_from and parsed_to:
        if parsed_from > parsed_to:
            date_error = "From date cannot be later than To date."

    if not date_error:
        if parsed_from:
            entries = entries.filter(
                quotation_date__gte=parsed_from
            )

        if parsed_to:
            entries = entries.filter(
                quotation_date__lte=parsed_to
            )

    total_entries = entries.count()

    paginator = Paginator(entries, 20)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "accounts/accounts_quotations.html",
        {
            "current_user": current_user,
            "accounts_active": "quotations",
            "page_obj": page_obj,
            "query": query,
            "date_from": date_from,
            "date_to": date_to,
            "date_error": date_error,
            "total_entries": total_entries,
            "has_filters": bool(query or date_from or date_to),
        },
    )


def _clean_quotation_pages(pages):
    import bleach
    from bleach.css_sanitizer import CSSSanitizer
    from django.templatetags.static import static

    logo = static("images/cybexel_logo.webp")

    def allowed(tag, name, value):
        if name == "src":
            return tag == "img" and value == logo

        return name in {
            "class", "style", "contenteditable",
            "colspan", "rowspan", "width", "height",
            "align", "color", "face", "size",
            "data-field", "data-meta", "data-pricing"
        }

    cleaner = bleach.Cleaner(
        tags=(
            "div span p br h1 h2 h3 h4 h5 h6 "
            "ul ol li table thead tbody tfoot tr td th "
            "img strong b em i u s strike font "
            "blockquote hr sub sup"
        ).split(),
        attributes=allowed,
        css_sanitizer=CSSSanitizer(
            allowed_css_properties=(
                "color background-color font font-family "
                "font-size font-weight font-style "
                "text-decoration text-align line-height "
                "letter-spacing white-space width height "
                "max-width min-width margin margin-top "
                "margin-bottom margin-left margin-right "
                "padding padding-top padding-bottom "
                "padding-left padding-right display "
                "object-fit border border-bottom border-top "
                "border-left border-right vertical-align "
                "list-style-type"
            ).split()
        ),
        strip=True
    )

    return [cleaner.clean(page) for page in pages]


@never_cache
@require_POST
def accounts_quotation_save(request):
    if not request.session.get("user_id"):
        return JsonResponse({
            "success": False,
            "error": "Session expired. Please login again."
        }, status=401)

    current_user = _accounts_user(request)

    if current_user is None:
        return JsonResponse({
            "success": False,
            "error": "You do not have access to Accounts quotations."
        }, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8"))

        if not isinstance(payload, dict):
            raise ValueError("Invalid request.")

        quotation_number = str(
            payload.get("quotation_number", "")
        ).strip()

        pages = payload.get("pages")
        metadata = payload.get("metadata", {})

        if not quotation_number or len(quotation_number) > 100:
            raise ValueError(
                "Enter a quotation number of up to 100 characters."
            )

        if not isinstance(pages, list) or not 1 <= len(pages) <= 50:
            raise ValueError(
                "Quotation must contain 1 to 50 A4 pages."
            )

        if not all(
            isinstance(page, str) and len(page) <= 200000
            for page in pages
        ):
            raise ValueError("Invalid quotation page content.")

        pages = _clean_quotation_pages(pages)

        if not isinstance(metadata, dict):
            raise ValueError("Invalid quotation information.")
        
        if not isinstance(metadata, dict):
            raise ValueError("Invalid quotation information.")

        pricing = prepare_quotation_pricing(metadata)

        if AccountsQuotation.objects.filter(
            quotation_number__iexact=quotation_number
        ).exists():
            raise ValueError(
                "This quotation number already exists."
            )

        raw_date = str(
            metadata.get("quotation_date", "") or ""
        ).strip()

        raw_valid_until = str(
            metadata.get("valid_until", "") or ""
        ).strip()

        quotation_date = parse_date(raw_date) if raw_date else None
        valid_until = parse_date(raw_valid_until) if raw_valid_until else None

        if raw_date and quotation_date is None:
            raise ValueError("Enter a valid quotation date.")

        if raw_valid_until and valid_until is None:
            raise ValueError("Enter a valid expiry date.")

        total_amount = Decimal(
            str(metadata.get("total_amount", "0") or "0")
        )

        if (
            not total_amount.is_finite()
            or total_amount < 0
            or total_amount >= Decimal("1000000000000")
            or total_amount != total_amount.quantize(Decimal("0.01"))
        ):
            raise ValueError("Invalid quotation total amount.")

        with transaction.atomic():
            quotation = AccountsQuotation.objects.create(
                quotation_number=quotation_number,

                customer_name=str(
                    metadata.get("customer_name", "")
                ).strip()[:200],

                company_name=str(
                    metadata.get("company_name", "")
                ).strip()[:200],

                quotation_date=quotation_date or timezone.localdate(),
                valid_until=valid_until,

                customer_email=str(
                    metadata.get("customer_email", "")
                ).strip()[:254],

                customer_phone=str(
                    metadata.get("customer_phone", "")
                ).strip()[:30],

                customer_address=str(
                    metadata.get("customer_address", "")
                ).strip(),

                project_title=str(
                    metadata.get("project_title", "")
                ).strip()[:255],

                total_amount=total_amount,
                status="draft",

                document_data={
                    "pages": pages,
                    "metadata": metadata,
                },

            created_by=current_user,

            )

            persist_quotation_pricing(quotation, pricing)
            record_quotation_creation(quotation, current_user)

        return JsonResponse({
            "success": True,
            "message": "Quotation saved successfully.",
            "quotation_id": quotation.pk,
            "quotation_number": quotation.quotation_number,
        })

    except (ValueError, InvalidOperation, TypeError) as exc:
        return JsonResponse({
            "success": False,
            "error": str(exc),
        }, status=400)

    except IntegrityError:
        return JsonResponse({
            "success": False,
            "error": "This quotation number already exists.",
        }, status=409)



@never_cache
@require_GET
def accounts_quotation_view(request, pk):
    if not request.session.get("user_id"):
        return JsonResponse({
            "success": False,
            "error": "Session expired. Please login again."
        }, status=401)

    current_user = _accounts_user(request)

    if current_user is None:
        return JsonResponse({
            "success": False,
            "error": "Access denied."
        }, status=403)

    quotation = get_object_or_404(
        AccountsQuotation.objects.select_related(
            "template",
            "created_by",
        ),
        pk=pk,
    )

    document_data = quotation.document_data or {}

    if not isinstance(document_data, dict):
        return JsonResponse({
            "success": False,
            "error": "Invalid saved quotation."
        }, status=400)

    pages = document_data.get("pages", [])

    if (
        not isinstance(pages, list)
        or not 1 <= len(pages) <= 50
        or not all(isinstance(page, str) for page in pages)
    ):
        return JsonResponse({
            "success": False,
            "error": "Saved quotation pages are incomplete."
        }, status=400)

    return JsonResponse({
        "success": True,
        "quotation": {
            "id": quotation.pk,
            "quotation_number": quotation.quotation_number,
            "status": quotation.get_status_display(),
            "pages": _clean_quotation_pages(pages),
            "metadata": document_data.get("metadata", {}),
        },
    })



@never_cache
@require_POST
def accounts_quotation_update(request, pk):
    if not request.session.get("user_id"):
        return JsonResponse({
            "success": False,
            "error": "Session expired. Please login again."
        }, status=401)

    current_user = _accounts_user(request)

    if current_user is None:
        return JsonResponse({
            "success": False,
            "error": "Access denied."
        }, status=403)

    quotation = get_object_or_404(
        AccountsQuotation,
        pk=pk
    )

    try:
        payload = json.loads(request.body.decode("utf-8"))

        if not isinstance(payload, dict):
            raise ValueError("Invalid request.")

        quotation_number = str(
            payload.get("quotation_number", "")
        ).strip()

        pages = payload.get("pages")
        metadata = payload.get("metadata", {})

        if not quotation_number or len(quotation_number) > 100:
            raise ValueError(
                "Enter a quotation number of up to 100 characters."
            )

        if not isinstance(pages, list) or not 1 <= len(pages) <= 50:
            raise ValueError(
                "Quotation must contain 1 to 50 A4 pages."
            )

        if not all(
            isinstance(page, str) and len(page) <= 200000
            for page in pages
        ):
            raise ValueError("Invalid quotation page content.")

        if not isinstance(metadata, dict):
            raise ValueError("Invalid quotation information.")

        pricing = prepare_quotation_pricing(metadata)

        pages = _clean_quotation_pages(pages)

        if AccountsQuotation.objects.filter(
            quotation_number__iexact=quotation_number
        ).exclude(pk=quotation.pk).exists():
            raise ValueError(
                "This quotation number already exists."
            )

        raw_date = str(
            metadata.get("quotation_date", "") or ""
        ).strip()

        raw_valid_until = str(
            metadata.get("valid_until", "") or ""
        ).strip()

        quotation_date = parse_date(raw_date) if raw_date else None
        valid_until = parse_date(raw_valid_until) if raw_valid_until else None

        if raw_date and quotation_date is None:
            raise ValueError("Enter a valid quotation date.")

        if raw_valid_until and valid_until is None:
            raise ValueError("Enter a valid expiry date.")

        total_amount = Decimal(
            str(metadata.get("total_amount", "0") or "0")
        )

        if (
            not total_amount.is_finite()
            or total_amount < 0
            or total_amount >= Decimal("1000000000000")
            or total_amount != total_amount.quantize(Decimal("0.01"))
        ):
            raise ValueError("Invalid quotation total amount.")

        with transaction.atomic():
            quotation.quotation_number = quotation_number

            with transaction.atomic():
                quotation = get_object_or_404(
                AccountsQuotation.objects.select_for_update(),
                pk=pk,
            )

            ensure_quotation_revision(quotation)

            quotation.quotation_number = quotation_number

            quotation.customer_name = str(
                metadata.get("customer_name", "")
            ).strip()[:200]

            quotation.company_name = str(
                metadata.get("company_name", "")
            ).strip()[:200]

            quotation.customer_email = str(
                metadata.get("customer_email", "")
            ).strip()[:254]

            quotation.customer_phone = str(
                metadata.get("customer_phone", "")
            ).strip()[:30]

            quotation.customer_address = str(
                metadata.get("customer_address", "")
            ).strip()

            quotation.project_title = str(
                metadata.get("project_title", "")
            ).strip()[:255]

            quotation.quotation_date = (
                quotation_date or quotation.quotation_date
            )

            quotation.valid_until = valid_until
            quotation.total_amount = total_amount

            quotation.document_data = {
                "pages": pages,
                "metadata": metadata,
            }

            quotation.save()

            persist_quotation_pricing(quotation, pricing)

            record_quotation_revision(
                quotation,
                current_user,
                action="updated",
            )

        return JsonResponse({
            "success": True,
            "message": "Quotation updated successfully.",
            "quotation_id": quotation.pk,
            "quotation_number": quotation.quotation_number,
        })

    except (ValueError, InvalidOperation, TypeError) as exc:
        return JsonResponse({
            "success": False,
            "error": str(exc),
        }, status=400)

    except IntegrityError:
        return JsonResponse({
            "success": False,
            "error": "This quotation number already exists.",
        }, status=409)





@never_cache
@require_POST
def accounts_quotation_delete(request, pk):
    if not request.session.get("user_id"):
        return JsonResponse(
            {"success": False, "error": "Session expired. Please login again."},
            status=401,
        )

    current_user = _accounts_user(request)

    if current_user is None:
        return JsonResponse(
            {"success": False, "error": "Access denied."},
            status=403,
        )

    quotation = get_object_or_404(AccountsQuotation, pk=pk)

    quotation.delete()

    return JsonResponse({
        "success": True,
        "message": "Quotation deleted successfully.",
    })

#<------------MASTER-ADMIN------------------>

def _master_admin_allowed(request):
    user = request.user
    return bool(user.is_authenticated and user.is_active and user.is_superuser)


@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_login(request):
    if _master_admin_allowed(request):
        return redirect("master_admin_dashboard")
    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        auth_user = authenticate(request, username=username, password=password)
        if auth_user is not None and auth_user.is_active and auth_user.is_superuser:
            login(request, auth_user)
            # This portal uses Django authentication, not an employee identity.
            for key in ("user_id", "position", "login_time"):
                request.session.pop(key, None)
            return redirect("master_admin_dashboard")
        messages.error(request, "Invalid credentials or Master Admin access unavailable.")
    return render(request, "master_admin/master_admin_login.html")


@never_cache
@require_POST
def master_admin_logout(request):
    from django.http import HttpResponseForbidden
    if not _master_admin_allowed(request):
        return HttpResponseForbidden("Master Admin access required.")
    logout(request)
    return redirect("master_admin_login")


@never_cache
@require_GET
def master_admin_dashboard(request):
    from datetime import timedelta
    from decimal import Decimal
    from django.contrib.auth import get_user_model
    from django.db.models import Count, Q, Sum
    from django.db.models.functions import Lower, Trim
    from django.http import HttpResponseForbidden, JsonResponse
    from django.shortcuts import redirect, render
    from django.utils import timezone
    from .models import User as Employee, Department
    from .models import AccountsIncome, AccountsExpense, AccountsSale

    json_request = request.GET.get("format") == "json"
    if not _master_admin_allowed(request):
        if json_request:
            return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
        if not request.user.is_authenticated:
            return redirect("master_admin_login")
        return HttpResponseForbidden("Master Admin access required.")
    now = timezone.now()
    today = timezone.localdate(now)
    month_start = today.replace(day=1)
    next_month = (month_start.replace(year=month_start.year + 1, month=1)
                  if month_start.month == 12 else month_start.replace(month=month_start.month + 1))
    # Master Admin's linked chat identity is not another employee registration.
    employees = Employee.objects.annotate(portal_role=Lower(Trim("job_Position"))).exclude(
        portal_role__in=["master admin", "master_admin"])
    counts = employees.aggregate(
        users=Count("pk"),
        admins=Count("pk", filter=Q(portal_role__in=["management", "admin"])),
        leads=Count("pk", filter=Q(portal_role__in=["team lead", "team_lead", "team leader", "teamlead"])),
        members=Count("pk", filter=Q(portal_role__in=["team member", "team_member", "team members", "teammember"])),
        accounts=Count("pk", filter=Q(portal_role__in=["accounts", "accounts team", "accounts_team"])),
        active=Count("pk", filter=Q(status="active", last_activity__gte=now-timedelta(minutes=20))),
    )
    counts["inactive"] = counts["users"] - counts["active"]
    counts["master_admins"] = get_user_model().objects.filter(is_superuser=True, is_active=True).count()
    counts["departments"] = Department.objects.count()

    def month_total(model):
        total = model.objects.filter(date__gte=month_start, date__lt=next_month).aggregate(total=Sum("amount"))["total"]
        return format(total if total is not None else Decimal("0.00"), ".2f")

    financial = {"income": month_total(AccountsIncome), "expenses": month_total(AccountsExpense), "sales": month_total(AccountsSale)}
    recent_users = [
        {
            "id": item.pk,
            "name": item.name,
            "employee_id": item.employee_id,
            "role": item.job_Position,
            "department": (
                item.department.name if item.department else "Not assigned"
            ),
        }
        for item in employees.select_related("department").order_by("-id")[:10]
    ]
    payload = {"ok": True, "counts": counts, "financial": financial, "recent_users": recent_users,
        "month_label": month_start.strftime("%B %Y"),
        "updated_at": timezone.localtime(now).strftime("%d %b %Y, %I:%M:%S %p")}
    if json_request:
        return JsonResponse(payload)
    return render(request, "master_admin/master_admin_dashboard.html", {
        "master_user": request.user, "dashboard_data": payload, **payload,
    })





def _generate_department_employee_id(department_id):
    import re
    from django.db import transaction
    from django.utils import timezone
    from .models import User as Employee, Department

    # Must run inside transaction.atomic()
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("Employee ID generation requires an active transaction.")

    try:
        # PostgreSQL: lock this department until employee creation completes.
        department = Department.objects.select_for_update().get(pk=department_id)
    except (Department.DoesNotExist, ValueError, TypeError):
        raise ValueError("Please select a valid department.")

    department_code = (department.employee_id_code or "").strip().upper()

    if not department_code:
        raise ValueError(
            f"Employee ID code is not configured for department: {department.name}"
        )

    # Match IDs belonging to this department code, irrespective of year.
    pattern = re.compile(
        rf"^C\d{{2}}{re.escape(department_code)}(\d{{3}})$",
        re.IGNORECASE
    )

    max_sequence = 0

    # Check all existing IDs so previous years' sequences are preserved.
    for existing_id in Employee.objects.values_list("employee_id", flat=True).iterator():
        match = pattern.fullmatch((existing_id or "").strip())

        if match:
            max_sequence = max(max_sequence, int(match.group(1)))

    if max_sequence >= 999:
        raise ValueError(
            f"Employee ID sequence limit reached for {department.name}."
        )

    year_code = timezone.localdate().year % 100
    next_sequence = max_sequence + 1

    return f"C{year_code:02d}{department_code}{next_sequence:03d}"



def _master_employee_form(data=None, files=None, instance=None):
    from django import forms
    from django.contrib.auth.hashers import make_password
    from django.contrib.auth.password_validation import validate_password
    from .models import User as Employee, Designation , Branch 
    from django.db.models import Q
    class EmployeeForm(forms.ModelForm):
        password_input = forms.CharField(required=False, strip=False)
        joining_date_input = forms.DateField(required=False)
        job_Position = forms.ChoiceField(choices=[
            ("Management", "Admin (Management)"), ("Team Lead", "Team Lead"),
            ("Team Member", "Team Member"), ("Accounts", "Accounts"),("HR", "HR"),
        ])

        class Meta:
            model = Employee
            fields = ["employee_id", "name", "email", "phone", "department",
                      "job_Position", "designation", "work_location","branch", "username", "profile_image", "status"]

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.fields["department"].required = False
            self.fields["designation"].required = False
                    # Active branches only; an employee's current branch stays valid even if it was deactivated later.
            allowed = Q(is_active=True)
            if self.instance.pk and self.instance.branch_id:
                allowed |= Q(pk=self.instance.branch_id)
            self.fields["branch"].queryset = Branch.objects.filter(allowed)
            self.fields["branch"].required = False

        def clean(self):
            cleaned = super().clean()
            department, designation = cleaned.get("department"), cleaned.get("designation", "")
            if department and not Designation.objects.filter(department=department, name=designation).exists():
                self.add_error("designation", "Choose a designation belonging to the selected department.")
            elif not department:
                cleaned["designation"] = ""
            password = cleaned.get("password_input", "")
            if not self.instance.pk and not password:
                self.add_error("password_input", "Enter a password for the new user.")
            elif password:
                try:
                    validate_password(password, self.instance)
                except forms.ValidationError as error:
                    self.add_error("password_input", error)
            return cleaned

        def save(self, commit=True):
            employee = super().save(commit=False)
            password = self.cleaned_data.get("password_input")
            if password:
                employee.password = make_password(password)
            if commit:
                employee.save()
                # joining_date is auto_now_add: explicitly persist a chosen date after creation.
                chosen_date = self.cleaned_data.get("joining_date_input")
                if chosen_date:
                    Employee.objects.filter(pk=employee.pk).update(joining_date=chosen_date)
                    employee.joining_date = chosen_date
            return employee

    return EmployeeForm(data, files, instance=instance)



# def _master_employee_save(request, instance=None):
#     from django.db import IntegrityError, transaction
#     from django.http import JsonResponse

#     editing = instance is not None
#     keys = {
#         "employee_id": "edit_emp_id", "name": "edit_name", "email": "edit_email",
#         "phone": "edit_phone", "department": "edit_department",
#         "job_Position": "edit_job_position", "designation": "edit_designation",
#         "work_location": "edit_work_location", "username": "edit_username",
#         "status": "edit_status",
#     }
#     data = {key: request.POST.get(source if editing else key, "") for key, source in keys.items()}
#     if editing:
#         data["employee_id"] = instance.employee_id
#     if editing:
#         data["work_location"] = _retain_work_location(instance.work_location or "", data["work_location"])
#     data["password_input"] = request.POST.get("edit_password" if editing else "password", "")
#     data["joining_date_input"] = request.POST.get("edit_joining_date" if editing else "joining_date", "")
#     image = request.FILES.get("edit_profile_upload" if editing else "profile_image")
#     files = {"profile_image": image} if image else None

#     try:
#         with transaction.atomic():

#             if not editing:
#                 if not data.get("department"):
#                     return result(False, "Please select a department.")

#                 # Generate ID before form validation.
#                 data["employee_id"] = _generate_department_employee_id(
#                     data["department"]
#                 )

#             form = _master_employee_form(data, files, instance)

#             if not form.is_valid():
#                 details = " ".join(
#                     f"{form.fields[field].label or field.replace('_', ' ').title()}: {error}"
#                     for field, errors in form.errors.items()
#                     for error in errors
#                     if field in form.fields
#                 )
#                 return result(
#                     False,
#                     details or "Please correct the form fields.",
#                     errors=form.errors.get_json_data()
#                 )

#             employee = form.save()

#     except ValueError as error:
#         return result(False, str(error))

#     except IntegrityError:
#         return result(
#             False,
#             "Employee ID, username or email is already in use."
#         )

#     return result(
#         True,
#         "User updated successfully." if editing else "User created successfully.",
#         employee=employee
#     )



def _master_employee_save(request, instance=None):
    from django.db import IntegrityError, transaction
    from django.http import JsonResponse

    editing = instance is not None
    keys = {
        "employee_id": "edit_emp_id", "name": "edit_name", "email": "edit_email",
        "phone": "edit_phone", "department": "edit_department",
        "job_Position": "edit_job_position", "designation": "edit_designation",
        "work_location": "edit_work_location", "branch": "edit_branch", "username": "edit_username",
        "status": "edit_status",
    }

    data = {
        key: request.POST.get(source if editing else key, "")
        for key, source in keys.items()
    }

    if editing:
        data["employee_id"] = instance.employee_id
        data["work_location"] = _retain_work_location(
            instance.work_location or "", data["work_location"]
        )
        # Stale page / old client without the branch field must not wipe the saved branch.
        if "edit_branch" not in request.POST:
            data["branch"] = str(instance.branch_id or "")    

    data["password_input"] = request.POST.get(
        "edit_password" if editing else "password", ""
    )
    data["joining_date_input"] = request.POST.get(
        "edit_joining_date" if editing else "joining_date", ""
    )

    image = request.FILES.get(
        "edit_profile_upload" if editing else "profile_image"
    )
    files = {"profile_image": image} if image else None

    ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    def result(ok, message, status=400, errors=None, employee=None):
        if ajax:
            return JsonResponse(
                {
                    "ok": ok,
                    "message": message,
                    "errors": errors or {},
                    "id": employee.pk if employee else None,
                },
                status=(200 if editing else 201) if ok else status
            )

        (messages.success if ok else messages.error)(request, message)
        return redirect("master_admin_usermanagement")

    try:
        with transaction.atomic():

            if not editing:
                if not data.get("department"):
                    return result(False, "Please select a department.")
                if not data.get("branch"):
                    return result(False, "Please select a branch.")

                # Generate Employee ID only for new employees.
                data["employee_id"] = _generate_department_employee_id(
                    data["department"]
                )

            form = _master_employee_form(data, files, instance)

            if not form.is_valid():
                details = " ".join(
                    f"{form.fields[field].label or field.replace('_', ' ').title()}: {error}"
                    for field, errors in form.errors.items()
                    for error in errors
                    if field in form.fields
                )

                return result(
                    False,
                    details or "Please correct the form fields.",
                    errors=form.errors.get_json_data()
                )

            employee = form.save()

    except ValueError as error:
        return result(False, str(error))

    except IntegrityError:
        return result(
            False,
            "Employee ID, username or email is already in use."
        )

    return result(
        True,
        "User updated successfully." if editing else "User created successfully.",
        employee=employee
    )



@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_usermanagement(request):
    from django.core.paginator import Paginator
    from django.db.models import Q
    from django.http import HttpResponseForbidden, JsonResponse
    from django.utils import timezone
    from .models import User as Employee, Department, Designation

    if not _master_admin_allowed(request):
        if request.method == "POST" or request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
        if not request.user.is_authenticated:
            return redirect("master_admin_login")
        return HttpResponseForbidden("Master Admin access required.")
    if request.method == "POST":
        return _master_employee_save(request)
    if "designation_department" in request.GET:
        try:
            department_id = int(request.GET.get("designation_department", ""))
        except (ValueError, TypeError):
            return JsonResponse({"ok": False, "message": "Invalid department."}, status=400)
        if not Department.objects.filter(pk=department_id).exists():
            return JsonResponse({"ok": False, "message": "Department not found."}, status=404)
        return JsonResponse({"ok": True, "items": list(Designation.objects.filter(
            department_id=department_id).order_by("name").values_list("name", flat=True))})

    # users = Employee.objects.select_related("department").order_by("-id")
    users = Employee.objects.select_related("department", "branch").order_by("-id")
    query = request.GET.get("search", "").strip()[:200]
    if query:
        users = users.filter(Q(name__icontains=query) | Q(email__icontains=query)
                             | Q(employee_id__icontains=query) | Q(username__icontains=query))
    department = request.GET.get("department", "")
    position = request.GET.get("position", "")
    if department:
        users = users.filter(department__name=department)
    
    branch_filter = request.GET.get("branch", "")
    if branch_filter.isdigit():
        users = users.filter(branch_id=int(branch_filter))
    elif branch_filter == "none":
        users = users.filter(branch__isnull=True)

    if position:
        users = users.filter(job_Position=position)
    total = users.count()
    page = Paginator(users, 25).get_page(request.GET.get("page", 1))
    # Display the stored status selected in Add/Edit.
    catalog = {}
    for department_id, name in Designation.objects.order_by("name").values_list("department_id", "name"):
        catalog.setdefault(str(department_id), []).append(name)
    roles = sorted(set(Employee.objects.exclude(job_Position="").values_list("job_Position", flat=True))
       | {"Management", "Team Lead", "Team Member", "Accounts", "HR"})
    return render(request, "master_admin/master_admin_usermanagement.html", {
        "users": page.object_list, "page_obj": page, "total_filtered": total,
        "departments": Department.objects.order_by("name"),
        "job_positions": roles, "designation_options": catalog,
        "branches": Branch.objects.order_by("-is_head_office", "name"),
    })


@never_cache
@require_POST
def master_admin_edit_user(request):
    from django.http import JsonResponse
    from .models import User as Employee
    if not _master_admin_allowed(request):
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
    try:
        employee_id = int(request.POST.get("id", ""))
    except (ValueError, TypeError):
        return JsonResponse({"ok": False, "message": "Invalid user ID."}, status=400)
    employee = Employee.objects.filter(pk=employee_id).first()
    if employee is None:
        return JsonResponse({"ok": False, "message": "User not found."}, status=404)
    return _master_employee_save(request, employee)



@never_cache
@require_http_methods(["DELETE"])
def master_admin_delete_user(request, pk):
    from django.db import IntegrityError, transaction
    from django.db.models.deletion import ProtectedError, RestrictedError
    from django.http import JsonResponse
    from .models import User as Employee, TeamLeadNotification
    if not _master_admin_allowed(request):
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
    employee = Employee.objects.filter(pk=pk).first()
    if employee is None:
        return JsonResponse({"ok": False, "message": "User not found."}, status=404)
    try:
        with transaction.atomic():
            employee.delete()
            TeamLeadNotification.objects.filter(recipient_id=pk).delete()
    except (ProtectedError, RestrictedError):
        return JsonResponse({"ok": False, "message": "This user has protected records and cannot be deleted."}, status=409)
    except IntegrityError:
        return JsonResponse({"ok": False, "message": "Linked records prevent deletion. No records were deleted."}, status=409)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": True, "message": "User deleted successfully.", "id": pk})
    messages.success(request, "User deleted successfully.")
    return redirect("master_admin_usermanagement")

@never_cache
@require_http_methods(["GET", "POST", "DELETE"])
def master_admin_departments(request):
    from django.contrib import messages
    from django.db import IntegrityError, transaction
    from django.db.models.deletion import ProtectedError, RestrictedError
    from django.http import JsonResponse, HttpResponseForbidden
    from django.shortcuts import redirect, render
    from .models import Department, Designation, User

    ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    if not _master_admin_allowed(request):
        if request.method in {"POST", "DELETE"} or ajax or request.GET.get("format") == "json":
            return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
        if not request.user.is_authenticated:
            return redirect("master_admin_login")
        return HttpResponseForbidden("Master Admin access required.")

    def finish(message, ok=True):
        if ajax:
            return JsonResponse({"ok": ok, "message": message}, status=200 if ok else 400)
        (messages.success if ok else messages.error)(request, message)
        return redirect("master_admin_departments")
    if request.method == "DELETE":
            try:
                department_id = int(request.GET.get("department_id", ""))
            except (ValueError, TypeError):
                return finish("Choose a valid department.", False)
            try:
                with transaction.atomic():
                    department = Department.objects.select_for_update().filter(
                        pk=department_id
                    ).first()

                    if department is None:
                        return finish("Department not found.", False)

                    if User.objects.filter(department=department).exists():
                        return finish(
                            "This department is assigned to employees. Reassign them before deleting it.",
                            False
                        )

                for relation in Department._meta.related_objects:
                    if relation.related_model is Designation:
                        continue

                    if relation.related_model._default_manager.filter(
                        **{relation.field.name: department}
                    ).exists():
                        return finish(
                            "This department is used by other records and cannot be deleted.",
                            False
                        )

                department.delete()

                return finish("Department deleted successfully.")
            except (ProtectedError, RestrictedError):
                    return finish(
                "This department has protected records and cannot be deleted.",
                False
            )

            except IntegrityError:
                return finish(
                    "This department or designation already exists.",
                    False
                )

    if request.method == "POST":
        names = [value.strip() for value in request.POST.getlist("designation_names") if value.strip()]
        # Discard duplicate names within this form, ignoring case.
        names = list({name.casefold(): name for name in names}.values())
        if any(len(name) > 100 for name in names):
            return finish("Designation names must be 100 characters or fewer.", False)
        try:
            with transaction.atomic():
                if "edit_department" in request.POST:
                    try:
                        department_id = int(request.POST.get("department_id", ""))
                    except (ValueError, TypeError):
                        return finish("Choose a valid department.", False)
                    department = Department.objects.select_for_update().filter(pk=department_id).first()
                    if department is None:
                        return finish("Department not found.", False)
                    department_name = request.POST.get("department_name", "").strip()
                    if not department_name or len(department_name) > 100:
                        return finish("Enter a department name with up to 100 characters.", False)
                    if Department.objects.exclude(pk=department.pk).filter(name__iexact=department_name).exists():
                        return finish("This department name already exists.", False)
                    raw_names = request.POST.getlist("designation_names")
                    raw_ids = request.POST.getlist("designation_ids")
                    if len(raw_names) != len(raw_ids) or not raw_names:
                        return finish("Add at least one designation.", False)
                    existing = {str(item.pk): item for item in department.designations.select_for_update()}
                    changes = []; seen_names = set(); seen_ids = set()
                    for item_id, raw_name in zip(raw_ids, raw_names):
                        name = raw_name.strip()
                        if not name or len(name) > 100 or name.casefold() in seen_names:
                            return finish("Use unique designation names, each up to 100 characters.", False)
                        if item_id and (item_id not in existing or item_id in seen_ids):
                            return finish("Invalid designation selection.", False)
                        seen_names.add(name.casefold()); seen_ids.add(item_id)
                        changes.append((item_id, name))
                    removed = [item for key, item in existing.items() if key not in seen_ids]
                    for item in removed:
                        if User.objects.filter(department=department, designation__iexact=item.name).exists():
                            return finish(f"{item.name} is assigned to employees. Reassign them before removing it.", False)
                    # Temporarily rename retained rows to permit swapping two designation names.
                    from uuid import uuid4
                    for item_id, name in changes:
                        if item_id:
                            Designation.objects.filter(pk=existing[item_id].pk).update(name="tmp-" + uuid4().hex)
                    for item in removed:
                        item.delete()
                    # Match employees against original values before renaming to avoid swap collisions.
                    employee_changes = []
                    for item_id, name in changes:
                        if item_id:
                            item = existing[item_id]
                            employee_ids = list(User.objects.filter(department=department, designation=item.name).values_list("pk", flat=True))
                            employee_changes.append((employee_ids, name))
                            item.name = name; item.save(update_fields=["name"])
                        else:
                            Designation.objects.create(department=department, name=name)
                    for employee_ids, name in employee_changes:
                        User.objects.filter(pk__in=employee_ids).update(designation=name)
                        employee_id_code = request.POST.get("employee_id_code", "").strip().upper()

                        if not employee_id_code:
                            return finish("Enter an Employee ID Code.", False)

                        if len(employee_id_code) > 10:
                            return finish("Employee ID Code must be 10 characters or fewer.", False)

                        if Department.objects.exclude(pk=department.pk).filter(
                            employee_id_code__iexact=employee_id_code
                        ).exists():
                            return finish("This Employee ID Code already exists.", False)

                        department.name = department_name
                        department.employee_id_code = employee_id_code
                        department.save(update_fields=["name", "employee_id_code"])

                    for employee_ids, name in employee_changes:
                        User.objects.filter(pk__in=employee_ids).update(designation=name)

                    # Update Department Name only.
                    # Employee ID Code must remain unchanged during Edit.
                    department.name = department_name
                    department.save(update_fields=["name"])

                    return finish("Department updated successfully.")

                if "add_department" in request.POST:
                    name = request.POST.get("department_name", "").strip()
                    if not name or len(name) > 100:
                        return finish("Enter a department name with up to 100 characters.", False)
                    if not names:
                        return finish("Add at least one designation.", False)
                    if Department.objects.filter(name__iexact=name).exists():
                        return finish("This department already exists. Add designations to its existing row.", False)
                    employee_id_code = request.POST.get("employee_id_code", "").strip().upper()

                    if not employee_id_code:
                        return finish("Enter an Employee ID Code.", False)

                    if len(employee_id_code) > 10:
                        return finish("Employee ID Code must be 10 characters or fewer.", False)

                    if Department.objects.filter(
                        employee_id_code__iexact=employee_id_code
                    ).exists():
                        return finish("This Employee ID Code already exists.", False)

                    department = Department.objects.create(
                        name=name,
                        employee_id_code=employee_id_code
                    )

                    for designation in names:
                        Designation.objects.create(department=department, name=designation)

                    return finish("Department and designations added successfully.")
                if "add_designation" in request.POST:
                    try:
                        department_id = int(request.POST.get("department_id", ""))
                    except (ValueError, TypeError):
                        return finish("Choose a valid department.", False)
                    department = Department.objects.filter(pk=department_id).first()
                    if department is None or not names:
                        return finish("Choose a department and enter a designation.", False)
                    for name in names:
                        if not Designation.objects.filter(department=department, name__iexact=name).exists():
                            Designation.objects.create(department=department, name=name)
                    return finish("Designations saved successfully.")
                return finish("Invalid department action.", False)
        except (ProtectedError, RestrictedError):
            return finish("This department has protected records and cannot be deleted.", False)
        except IntegrityError:
            return finish("This department or designation already exists.", False)

    from django.db.models import Count
    counts = dict(User.objects.exclude(department_id=None).values_list("department_id").annotate(total=Count("pk")))
    items = [{
        "id": item.pk,
        "name": item.name,
        "employee_id_code": item.employee_id_code,
        "employees": counts.get(item.pk, 0),
        "designations": [
            {"id": value.pk, "name": value.name}
            for value in item.designations.all()
        ]
    } for item in Department.objects.prefetch_related("designations").order_by("name", "id")]
    if request.GET.get("format") == "json":
        return JsonResponse({"ok": True, "items": items})
    return render(request, "master_admin/master_admin_departments.html", {"department_items": items})

@never_cache
@require_http_methods(["GET", "POST", "DELETE"])
def master_admin_branches(request):
    from django.http import JsonResponse
    from django.db import IntegrityError
    from django.db.models import Count

    if not _master_admin_allowed(request):
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)

    def items():
        rows = Branch.objects.annotate(n=Count("employees")).order_by("-is_head_office", "name")
        return [{"id": b.pk, "name": b.name, "employees": b.n, "is_head_office": b.is_head_office} for b in rows]

    if request.method == "POST":
        name = " ".join((request.POST.get("branch_name") or "").split())
        if not name:
            return JsonResponse({"ok": False, "message": "Enter a branch name."}, status=400)
        if len(name) > 100:
            return JsonResponse({"ok": False, "message": "Branch name is too long."}, status=400)
        if Branch.objects.filter(name__iexact=name).exists():
            return JsonResponse({"ok": False, "message": "This branch already exists."}, status=400)
        try:
            Branch.objects.create(name=name, is_active=True)
        except IntegrityError:
            return JsonResponse({"ok": False, "message": "This branch already exists."}, status=400)
        return JsonResponse({"ok": True, "message": "Branch added successfully.", "items": items()}, status=201)

    if request.method == "DELETE":
        raw = request.GET.get("branch_id", "")
        branch = Branch.objects.filter(pk=raw).first() if raw.isdigit() else None
        if branch is None:
            return JsonResponse({"ok": False, "message": "Branch not found."}, status=404)
        if branch.is_head_office:
            return JsonResponse({"ok": False, "message": "The head office branch cannot be deleted."}, status=400)
        count = branch.employees.count()
        if count:
            return JsonResponse({"ok": False, "message": f"This branch has {count} employee(s). Move them to another branch first."}, status=400)
        branch.delete()
        return JsonResponse({"ok": True, "message": "Branch deleted successfully.", "items": items()})

    return JsonResponse({"ok": True, "items": items()})

@never_cache
@require_GET
def master_admin_reports(request):
    from datetime import datetime, time, timedelta
    from django.conf import settings
    from django.contrib import messages
    from django.db.models import Q
    from django.db.models.functions import Lower, Trim
    from django.http import HttpResponse, HttpResponseForbidden
    from django.shortcuts import redirect, render
    from django.utils import timezone
    from django.utils.dateparse import parse_date
    from .models import MorningReport, EveningReport, Branch

    if not _master_admin_allowed(request):
        if not request.user.is_authenticated:
            return redirect("master_admin_login")
        return HttpResponseForbidden("Master Admin access required.")
    report_tab = request.GET.get("tab", "leads")
    if report_tab not in {"leads", "members", "hr"}:
        report_tab = "leads"
    role = "Team Lead" if report_tab == "leads" else "Team Member"
    show_all = request.GET.get("all") == "1"
    query = request.GET.get("q", "").strip()[:200]
    filter_date = None
    raw_date = request.GET.get("date", "").strip()
    if raw_date and raw_date != "None":
        try:
            selected_date = parse_date(raw_date)
        except ValueError:
            selected_date = None
        if selected_date:
            filter_date = selected_date.isoformat()
        else:
            messages.error(request, "Choose a valid report date.")

    # Reports based on employee role
    if report_tab == "hr":
        morning = MorningReport.objects.annotate(
            hr_role=Lower(Trim("user__job_Position"))
        ).filter(
            hr_role__in=["hr", "hr_team", "hr team"]
        )

        evening = EveningReport.objects.annotate(
            hr_role=Lower(Trim("user__job_Position"))
        ).filter(
            hr_role__in=["hr", "hr_team", "hr team"]
        )

    else:
        morning = MorningReport.objects.filter(
            user__job_Position__iexact=role
        )

        evening = EveningReport.objects.filter(
            user__job_Position__iexact=role
        )

    morning = morning.select_related(
        "user", "user__branch"
    ).order_by("-created_at", "-id")

    evening = evening.select_related(
        "user", "user__branch"
    ).order_by("-created_at", "-id")

    # Branch filtration - All tabs
    branches = Branch.objects.order_by(
        "-is_head_office", "name"
    )

    branch = request.GET.get("branch", "").strip()

    if branch == "none":

        morning = morning.filter(
            user__branch__isnull=True
        )

        evening = evening.filter(
            user__branch__isnull=True
        )

    elif branch:

        if (
            not branch.isascii()
            or not branch.isdigit()
            or len(branch) > 18
            or not branches.filter(pk=int(branch)).exists()
        ):
            return HttpResponse(
                "Choose a valid branch.", status=400
            )

        branch = str(int(branch))

        morning = morning.filter(
            user__branch_id=int(branch)
        )

        evening = evening.filter(
            user__branch_id=int(branch)
        )

    # Employee search
    if query:
        match = Q(user__name__icontains=query)
        morning = morning.filter(match)
        evening = evening.filter(match)

    # Export mode
    export_mode = request.GET.get("export", "").strip()
    raw_month = request.GET.get("month", "").strip()

    # Date range
    if export_mode == "daily":
        day = parse_date(filter_date) if filter_date else timezone.localdate()

        start = datetime.combine(day, time.min)
        end = datetime.combine(day + timedelta(days=1), time.min)

    elif export_mode == "monthly":
        try:
            month_start = datetime.strptime(raw_month, "%Y-%m").date()
        except ValueError:
            return HttpResponse("Choose a valid report month.", status=400)

        next_month = (
            month_start.replace(year=month_start.year + 1, month=1)
            if month_start.month == 12
            else month_start.replace(month=month_start.month + 1)
        )

        start = datetime.combine(month_start, time.min)
        end = datetime.combine(next_month, time.min)

    else:
        day = parse_date(filter_date) if filter_date else (
            None if show_all else timezone.localdate()
        )

        if day is not None:
            start = datetime.combine(day, time.min)
            end = datetime.combine(day + timedelta(days=1), time.min)
        else:
            start = end = None

    # Apply timezone-aware date range
    if start is not None:
        if settings.USE_TZ:
            tz = timezone.get_current_timezone()
            start = timezone.make_aware(start, tz)
            end = timezone.make_aware(end, tz)

        morning = morning.filter(created_at__gte=start, created_at__lt=end)
        evening = evening.filter(created_at__gte=start, created_at__lt=end)

    # Excel export only
    if export_mode in {"daily", "monthly", "1"}:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
        from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

        wb = Workbook()
        ws = wb.active
        ws.title = "Team Reports"

        headers = ["Report Type", "Date", "Time", "Name", "Department", "Report", "Status"]
        headers.insert(4, "Branch")
        ws.append(headers)

        for rows, label in (
            (morning, "Morning"),
            (evening, "Evening")
        ):
            for report in rows.iterator(chunk_size=500):
                stamp = report.created_at

                if timezone.is_aware(stamp):
                    stamp = timezone.localtime(stamp)

                values = [
                    label,
                    stamp.strftime("%Y-%m-%d"),
                    stamp.strftime("%I:%M %p"),
                    report.user.name or report.user.username,
                    report.department,
                    report.report_text,
                    report.status
                ]

                values.insert(
    4,
    report.user.branch.name if report.user.branch_id else "-"
)

                ws.append([
                    ILLEGAL_CHARACTERS_RE.sub("", str(value or ""))
                    for value in values
                ])

                for cell in ws[ws.max_row]:
                    cell.data_type = "s"
                    cell.alignment = Alignment(
                        wrap_text=True,
                        vertical="top"
                    )

        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="7351A4")

        for index, width in enumerate(
            [15, 15, 12, 24, 24, 24, 65, 18], 1
        ):
            ws.column_dimensions[
                get_column_letter(index)
            ].width = width

        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

        response = HttpResponse(
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

        filename_prefix = (
            "daily" if export_mode == "daily"
            else "monthly" if export_mode == "monthly"
            else "all"
        )

        response["Content-Disposition"] = (
            f'attachment; filename="master_admin_{report_tab}_{filename_prefix}_reports.xlsx"'
        )

        wb.save(response)
        return response


    # Return the complete filtered lists; the template scrolls within each table.
    return render(request, "master_admin/master_admin_reports.html", {
        "report_tab": report_tab,
        "show_all": show_all,
        "filter_date": filter_date,
        "query": query,
        "branches": branches,
        "branch": branch,
        "morning_reports": morning,
        "evening_reports": evening,
        "morning_count": morning.count(),
        "evening_count": evening.count(),
        "today_date": timezone.localdate().isoformat(),
        "current_month": timezone.localdate().strftime("%Y-%m"),
    })


from pathlib import Path
from decimal import Decimal
from django.contrib import messages
from django.db import transaction
from django.db.models import F, Q
from django.http import FileResponse, JsonResponse
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_GET
from .models import AccountsIncome, AccountsIncomeHistory, AccountsExpense, AccountsExpenseHistory, AccountsSale, AccountsSalePayment, MasterAdminAccountsAudit
from .forms import AccountsIncomeForm, AccountsExpenseForm, AccountsSaleForm, AccountsSalePaymentForm

from django import forms


def _add_finance_branch_field(form):
    form.fields["entry_branch"] = forms.ModelChoiceField(
        queryset=Branch.objects.order_by("name"),
        required=True,
        label="Branch",
        empty_label="Select Branch",
        initial=form.instance.branch_id,
        widget=forms.Select(
            attrs={"class": "accounts-input"}
        ),
    )

    return form

def _filter_finance_branch(request, queryset):
    branches = Branch.objects.order_by("name")

    branch_filter = request.GET.get(
        "branch", ""
    ).strip()

    if branch_filter == "unassigned":
        queryset = queryset.filter(
            branch__isnull=True
        )

    elif branch_filter:
        if (
            not branch_filter.isascii()
            or not branch_filter.isdigit()
            or len(branch_filter) > 18
        ):
            queryset = queryset.none()

        elif branches.filter(
            pk=int(branch_filter)
        ).exists():
            queryset = queryset.filter(
                branch_id=int(branch_filter)
            )

        else:
            queryset = queryset.none()

    return queryset, branches, branch_filter

def _master_accounts_actor(request):
    return request.user if _master_admin_allowed(request) else None


def _master_accounts_actor_name(actor):
    return f"Master Admin: {actor.get_full_name() or actor.username} (#{actor.pk})"[:255]


def _master_accounts_audit(entry, actor, kind, action, before=None):
    snapshot = {}
    for field in entry._meta.concrete_fields:
        if field.name in {"created_by", "created_at", "updated_at"}:
            continue
        value = getattr(entry, field.attname)
        snapshot[field.name] = str(value) if value is not None else ""
    MasterAdminAccountsAudit.objects.create(actor=actor, actor_name=_master_accounts_actor_name(actor),
        kind=kind, entry_number=entry.pk, action=action,
        snapshot={"before": before or {}, "after": {} if action == "deleted" else snapshot, "deleted": snapshot if action == "deleted" else {}})
    if kind in {"income", "expense"}:
        before = before or {}
        after = {} if action == "deleted" else (_income_snapshot(entry) if kind == "income" else _expense_snapshot(entry))
        changes = {key: {"before": before.get(key, ""), "after": after.get(key, "")}
                   for key in before.keys() | after.keys() if before.get(key, "") != after.get(key, "")}
        model = AccountsIncomeHistory if kind == "income" else AccountsExpenseHistory
        model.objects.create(**{kind: entry, kind + "_number": entry.pk}, actor=None,
            actor_name=_master_accounts_actor_name(actor), action=action, changes=changes)


def _master_accounts_creators(page, kind):
    entries = list(page.object_list)
    names = {}
    for audit in MasterAdminAccountsAudit.objects.filter(kind=kind, action="created", entry_number__in=[item.pk for item in entries]).order_by("created_at", "pk"):
        names.setdefault(audit.entry_number, audit.actor_name)
    for item in entries:
        item.recorded_by_name = getattr(item.created_by, "name", "") or names.get(item.pk, "—")
    page.object_list = entries


def _master_accounts_notification(kind, title, message):
    # Existing Accounts notification model accepts actor=None for Django superusers.
    return _create_accounts_notification(kind=kind, title=title, message=message, actor=None)

@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_accounts_income(request):
    import calendar
    import re
    from datetime import date
    from decimal import Decimal
    from io import BytesIO

    from django.core.paginator import Paginator
    from django.db.models import Q, Sum
    from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
    from django.shortcuts import redirect, render
    from django.utils import timezone

    current_user = _master_accounts_actor(request)
    if current_user is None:
        return HttpResponseForbidden("You do not have access to Accounts income.")

    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    form = AccountsIncomeForm(request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None)
    form = _add_finance_branch_field(form)  # NEW
    if request.method == "POST" and form.is_valid():
        if _income_duplicate(form) and request.POST.get("confirm_duplicate") != "1":
            if is_ajax:
                return _income_duplicate_response()
            form.add_error(None, "A similar income already exists. Review the entry and use Save Anyway to confirm.")
        else:
            with transaction.atomic():
                income = form.save(commit=False)
                income.created_by = None
                income.branch = form.cleaned_data["entry_branch"]
                income.save()
                _master_accounts_audit(income, current_user, "income", "created")
                _master_accounts_notification(
                    kind="income",
                    title="Income added",
                    message=(
                        f"{_master_accounts_actor_name(current_user)} added income "
                        f"#{income.pk}: {income.category}, "
                        f"₹{income.amount:,.2f} "
                        f"on {income.date:%d %b %Y}."
                    ),

                )
            if is_ajax:
                return JsonResponse({"ok": True, "message": "Income added successfully.", "id": income.pk}, status=201)
            messages.success(request, "Income added successfully.")
            return redirect("master_admin_accounts_income")

    if request.method == "POST" and is_ajax:
        return JsonResponse({
            "ok": False,
            "message": "Please correct the highlighted fields.",
            "errors": form.errors.get_json_data(),
        }, status=400)

    today = timezone.localdate()
    month_start = today.replace(day=1)
    month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    all_entries = AccountsIncome.objects.select_related(
        "created_by", "branch"
    )

    all_entries, branches, branch_filter = (
        _filter_finance_branch(request, all_entries)
    )

    entries = all_entries
    query = request.GET.get("q", "").strip()[:200]
    if query:
        entries = entries.filter(
            Q(category__icontains=query)
            | Q(description__icontains=query)
            | Q(reference__icontains=query)
        )

    category_filter = request.GET.get("category", "").strip()[:100]
    if category_filter:
        entries = entries.filter(category__iexact=category_filter)

    period = request.GET.get("period", "all").strip()
    selected_date = request.GET.get("date", "").strip() or today.isoformat()
    selected_month = request.GET.get("month", "").strip() or today.strftime("%Y-%m")
    from_date = request.GET.get("start", "").strip()
    to_date = request.GET.get("end", "").strip()
    range_start = range_end = None
    filter_error = ""

    def read_date(value):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Invalid date format.")
        return date.fromisoformat(value)

    try:
        if period == "weekly":
            anchor = read_date(selected_date)
            monday_ordinal = max(date.min.toordinal(), anchor.toordinal() - anchor.weekday())
            range_start = date.fromordinal(monday_ordinal)
            range_end = date.fromordinal(min(date.max.toordinal(), monday_ordinal + 6))
        elif period == "monthly":
            if not re.fullmatch(r"\d{4}-\d{2}", selected_month):
                raise ValueError("Invalid month format.")
            year, month = map(int, selected_month.split("-"))
            range_start = date(year, month, 1)
            range_end = date(year, month, calendar.monthrange(year, month)[1])
        elif period == "custom":
            if not from_date or not to_date:
                raise ValueError("Choose both From Date and To Date.")
            range_start, range_end = read_date(from_date), read_date(to_date)
            if range_start > range_end:
                raise ValueError("From Date must be on or before To Date.")
        elif period != "all":
            raise ValueError("Choose a valid period.")
    except (ValueError, OverflowError) as error:
        filter_error = (
            str(error) if period == "custom"
            else "Choose a valid date, month or period."
        )
        range_start = range_end = None
        entries = entries.none()

    if range_start is not None and not filter_error:
        entries = entries.filter(date__range=(range_start, range_end))
    entries = entries.order_by("-date", "-id")

    def income_total(queryset):
        return queryset.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

    # Export the entire filtered queryset before applying pagination.
    if request.method == "GET" and request.GET.get("export") == "xlsx" and not filter_error:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Income"
        headers = ["Date", "Category", "Description", "Payment Method", "Reference", "Recorded By", "Amount (INR)"]
        sheet.append(headers)
        total = Decimal("0.00")
        export_creators = dict(MasterAdminAccountsAudit.objects.filter(kind="income", action="created", entry_number__in=entries.values("pk")).values_list("entry_number", "actor_name"))
        for entry in entries.iterator():
            creator = getattr(entry.created_by, "name", "") or export_creators.get(entry.pk, "—")
            sheet.append([
                entry.date, entry.category, entry.description,
                entry.get_payment_method_display(), entry.reference or "—",
                creator, entry.amount,
            ])
            row = sheet.max_row
            # User-entered strings must remain text, including values starting with '='.
            for column in range(2, 7):
                cell = sheet.cell(row, column)
                cell.value = str(cell.value or "")
                cell.data_type = "s"
                cell.alignment = Alignment(vertical="top", wrap_text=True)
            sheet.cell(row, 1).number_format = "dd mmm yyyy"
            for column in (7,):
                sheet.cell(row, column).number_format = "#,##0.00"
            total += entry.amount

        last_data_row = sheet.max_row
        sheet.append(["Total", None, None, None, None, None, total])
        total_row = sheet.max_row
        sheet.merge_cells(start_row=total_row, start_column=1, end_row=total_row, end_column=6)
        for column in (7,):
            sheet.cell(total_row, column).number_format = "#,##0.00"
        for cell in sheet[1]:
            cell.fill = PatternFill("solid", fgColor="5B32A7")
            cell.font = Font(color="FFFFFF", bold=True)
            cell.alignment = Alignment(vertical="center")
        for cell in sheet[total_row]:
            cell.fill = PatternFill("solid", fgColor="EDE9FE")
            cell.font = Font(bold=True)
        for column, width in enumerate([18, 25, 50, 22, 25, 25, 20], start=1):
            sheet.column_dimensions[get_column_letter(column)].width = width
        sheet.row_dimensions[1].height = 26
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = f"A1:G{last_data_row}"
        sheet.sheet_view.showGridLines = False
        output = BytesIO()
        workbook.save(output)
        workbook.close()
        response = HttpResponse(
            output.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="income_{today.isoformat()}.xlsx"'
        response["Cache-Control"] = "no-store"
        return response

    page_obj = Paginator(entries, 20).get_page(request.GET.get("page"))
    _master_accounts_creators(page_obj, "income")
    return render(request, "master_admin/master_admin_accounts_income.html", {
        "current_user": current_user,
        "accounts_active": "income",
        "form": form,
        "query": query,
        "period": period,
        "selected_date": selected_date,
        "selected_month": selected_month,
        "from_date": from_date,
        "to_date": to_date,
        "range_start": range_start,
        "range_end": range_end,
        "filter_error": filter_error,
"has_filters": bool(
    query or period != "all"
    or category_filter or branch_filter
),        "category_filter": category_filter,
        "categories": all_entries.order_by("category").values_list("category", flat=True).distinct(),
        "page_obj": page_obj,
        "total_entries": entries.count(),
        "total_income": income_total(entries),
        "today_income": income_total(all_entries.filter(date=today)),
        "month_income": income_total(all_entries.filter(date__range=(month_start, month_end))),
        "month_label": month_start.strftime("%B %Y"),
        "branches": branches,
        "branch_filter": branch_filter,
    }, status=400 if request.method == "POST" or filter_error else 200)


@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_accounts_income_edit(request, pk):
    actor = _master_accounts_actor(request)
    if actor is None:
        return JsonResponse({"ok": False, "message": "Master Admin access required."},
            status=403 if request.session.get("user_id") else 401)
    with transaction.atomic():
        entry = AccountsIncome.objects.select_for_update().filter(pk=pk).first()
        if entry is None:
            return JsonResponse({"ok": False, "message": "This income no longer exists."}, status=404)
        if request.method == "GET":
            return JsonResponse({"ok": True, "item": {
                "date": entry.date.isoformat(), "category": entry.category,
                "amount": str(entry.amount),
                "payment_method": entry.payment_method,
                "description": entry.description, "reference": entry.reference,
                "entry_branch": entry.branch_id or "",
            }, "receipt_url": reverse("master_admin_accounts_income_receipt", args=[entry.pk]) if entry.receipt else ""})
        before = _income_snapshot(entry)
        form = AccountsIncomeForm(request.POST, request.FILES, instance=entry)
        form = _add_finance_branch_field(form)
        if not form.is_valid():
            return JsonResponse({"ok": False, "message": "Please correct the highlighted fields.",
                "errors": form.errors.get_json_data()}, status=400)
        # Recheck duplicates when identifying fields change.
        identifying = {"date", "category", "amount", "reference"}
        if any(str(form.cleaned_data.get(key) or "") != before.get(key, "") for key in identifying) and _income_duplicate(form, entry.pk) and request.POST.get("confirm_duplicate") != "1":
            return _income_duplicate_response()
        entry = form.save(commit=False)
        entry.branch = form.cleaned_data["entry_branch"]
        if request.POST.get("remove_receipt") == "1" and not request.FILES.get("receipt"):
            entry.receipt = ""
        entry.save()
        _master_accounts_audit(entry, actor, "income", "updated", before)
        _master_accounts_notification(
            kind="income",
            title="Income updated",
            message=(
                f"{_master_accounts_actor_name(actor)} updated income "
                f"#{entry.pk}: {entry.category}, "
                f"₹{entry.amount:,.2f} "
                f"on {entry.date:%d %b %Y}."
            ),

        )
    return JsonResponse({"ok": True, "message": "Income updated successfully.", "id": entry.pk})


@never_cache
@require_http_methods(["DELETE"])
def master_admin_accounts_income_delete(request, pk):
    actor = _master_accounts_actor(request)
    if actor is None:
        return JsonResponse({"ok": False, "message": "Master Admin access required."},
            status=403 if request.session.get("user_id") else 401)
    with transaction.atomic():
        entry = AccountsIncome.objects.select_for_update().filter(pk=pk).first()
        if entry is None:
            return JsonResponse({"ok": False, "message": "This income no longer exists."}, status=404)
        _master_accounts_audit(entry, actor, "income", "deleted", _income_snapshot(entry))
        _master_accounts_notification(
            kind="income",
            title="Income deleted",
            message=(
                f"{_master_accounts_actor_name(actor)} deleted income "
                f"#{entry.pk}: {entry.category}, "
                f"₹{entry.amount:,.2f} "
                f"on {entry.date:%d %b %Y}."
            ),

        )
        entry.delete()
    return JsonResponse({"ok": True, "message": "Income deleted successfully.", "id": pk})


@never_cache
@require_http_methods(["GET"])
def master_admin_accounts_income_receipt(request, pk):
    if _master_accounts_actor(request) is None:
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
    entry = AccountsIncome.objects.filter(pk=pk).first()
    if entry is None or not entry.receipt:
        return JsonResponse({"ok": False, "message": "Receipt not available."}, status=404)
    try:
        handle = entry.receipt.open("rb")
    except (FileNotFoundError, OSError):
        return JsonResponse({"ok": False, "message": "Receipt file not available."}, status=404)
    suffix = Path(entry.receipt.name).suffix.lower()
    mime = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(suffix, "application/octet-stream")
    response = FileResponse(handle, as_attachment=request.GET.get("download") == "1",
        filename=f"income_{pk}_receipt{suffix}", content_type=mime)
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@require_http_methods(["GET"])
def master_admin_accounts_income_history(request, pk):
    if _master_accounts_actor(request) is None:
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
    if not AccountsIncome.objects.filter(pk=pk).exists():
        return JsonResponse({"ok": False, "message": "This income no longer exists."}, status=404)
    items = AccountsIncomeHistory.objects.filter(income_id=pk)[:50]
    return JsonResponse({"ok": True, "items": [{"action": item.get_action_display(),
        "actor": item.actor_name or "—", "time": timezone.localtime(item.created_at).strftime("%d %b %Y, %I:%M %p"),
        "changes": item.changes} for item in items]})


@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_accounts_expenses(request):
    import calendar
    import re
    from datetime import date
    from decimal import Decimal
    from io import BytesIO

    from django.core.paginator import Paginator
    from django.db.models import Q, Sum
    from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
    from django.shortcuts import redirect, render
    from django.utils import timezone

    current_user = _master_accounts_actor(request)
    if current_user is None:
        return HttpResponseForbidden("You do not have access to Accounts expense.")

    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    form = AccountsExpenseForm(request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None)
    form = _add_finance_branch_field(form)
    if request.method == "POST" and form.is_valid():
        if _expense_duplicate(form) and request.POST.get("confirm_duplicate") != "1":
            if is_ajax:
                return _expense_duplicate_response()
            form.add_error(None, "A similar expense already exists. Review the entry and use Save Anyway to confirm.")
        else:
            with transaction.atomic():
                expense = form.save(commit=False)
                expense.created_by = None
                expense.branch = form.cleaned_data["entry_branch"]
                expense.save()
                _master_accounts_audit(expense, current_user, "expense", "created")
                _master_accounts_notification(
                    kind="expense",
                    title="Expense added",
                    message=(
                        f"{_master_accounts_actor_name(current_user)} added expense "
                        f"#{expense.pk}: {expense.category}, "
                        f"₹{expense.amount:,.2f} "
                        f"on {expense.date:%d %b %Y}."
                    ),

                )
            if is_ajax:
                return JsonResponse({"ok": True, "message": "Expense added successfully.", "id": expense.pk}, status=201)
            messages.success(request, "Expense added successfully.")
            return redirect("master_admin_accounts_expenses")

    if request.method == "POST" and is_ajax:
        return JsonResponse({
            "ok": False,
            "message": "Please correct the highlighted fields.",
            "errors": form.errors.get_json_data(),
        }, status=400)

    today = timezone.localdate()
    month_start = today.replace(day=1)
    month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    all_entries = AccountsExpense.objects.select_related(
        "created_by", "branch"
    )

    all_entries, branches, branch_filter = (
        _filter_finance_branch(request, all_entries)
    )

    entries = all_entries
    query = request.GET.get("q", "").strip()[:200]
    if query:
        entries = entries.filter(
            Q(category__icontains=query)
            | Q(description__icontains=query)
            | Q(reference__icontains=query)
            | Q(paid_to__icontains=query)
        )

    category_filter = request.GET.get("category", "").strip()[:100]
    payment_filter = request.GET.get("status", "").strip()
    if category_filter:
        entries = entries.filter(category__iexact=category_filter)
    if payment_filter == "paid":
        entries = entries.filter(Q(paid_amount__isnull=True) | Q(paid_amount=F("amount")))
    elif payment_filter == "pending":
        entries = entries.filter(paid_amount=0)
    elif payment_filter == "partial":
        entries = entries.filter(paid_amount__gt=0, paid_amount__lt=F("amount"))
    else:
        payment_filter = ""

    period = request.GET.get("period", "all").strip()
    selected_date = request.GET.get("date", "").strip() or today.isoformat()
    selected_month = request.GET.get("month", "").strip() or today.strftime("%Y-%m")
    from_date = request.GET.get("start", "").strip()
    to_date = request.GET.get("end", "").strip()
    range_start = range_end = None
    filter_error = ""

    def read_date(value):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Invalid date format.")
        return date.fromisoformat(value)

    try:
        if period == "weekly":
            anchor = read_date(selected_date)
            monday_ordinal = max(date.min.toordinal(), anchor.toordinal() - anchor.weekday())
            range_start = date.fromordinal(monday_ordinal)
            range_end = date.fromordinal(min(date.max.toordinal(), monday_ordinal + 6))
        elif period == "monthly":
            if not re.fullmatch(r"\d{4}-\d{2}", selected_month):
                raise ValueError("Invalid month format.")
            year, month = map(int, selected_month.split("-"))
            range_start = date(year, month, 1)
            range_end = date(year, month, calendar.monthrange(year, month)[1])
        elif period == "custom":
            if not from_date or not to_date:
                raise ValueError("Choose both From Date and To Date.")
            range_start, range_end = read_date(from_date), read_date(to_date)
            if range_start > range_end:
                raise ValueError("From Date must be on or before To Date.")
        elif period != "all":
            raise ValueError("Choose a valid period.")
    except (ValueError, OverflowError) as error:
        filter_error = (
            str(error) if period == "custom"
            else "Choose a valid date, month or period."
        )
        range_start = range_end = None
        entries = entries.none()

    if range_start is not None and not filter_error:
        entries = entries.filter(date__range=(range_start, range_end))
    entries = entries.order_by("-date", "-id")

    def expense_total(queryset):
        return queryset.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

    # Export the entire filtered queryset before applying pagination.
    if request.method == "GET" and request.GET.get("export") == "xlsx" and not filter_error:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Expenses"
        headers = ["Date", "Category", "Description", "Paid To", "Payment Method", "Reference", "Recorded By", "Total Amount (INR)", "Paid Amount (INR)", "Balance (INR)", "Status"]
        sheet.append(headers)
        total = paid_total = balance_total = Decimal("0.00")
        export_creators = dict(MasterAdminAccountsAudit.objects.filter(kind="expense", action="created", entry_number__in=entries.values("pk")).values_list("entry_number", "actor_name"))
        for entry in entries.iterator():
            creator = getattr(entry.created_by, "name", "") or export_creators.get(entry.pk, "—")
            sheet.append([
                entry.date, entry.category, entry.description, entry.paid_to or "—",
                entry.get_payment_method_display(), entry.reference or "—",
                creator, entry.amount, entry.effective_paid_amount, entry.balance_amount, entry.payment_status_label,
            ])
            row = sheet.max_row
            # User-entered strings must remain text, including values starting with '='.
            for column in range(2, 8):
                cell = sheet.cell(row, column)
                cell.value = str(cell.value or "")
                cell.data_type = "s"
                cell.alignment = Alignment(vertical="top", wrap_text=True)
            sheet.cell(row, 1).number_format = "dd mmm yyyy"
            for column in (8, 9, 10):
                sheet.cell(row, column).number_format = "#,##0.00"
            sheet.cell(row, 11).data_type = "s"
            paid_total += entry.effective_paid_amount
            balance_total += entry.balance_amount
            total += entry.amount

        last_data_row = sheet.max_row
        sheet.append(["Total", None, None, None, None, None, None, total, paid_total, balance_total, None])
        total_row = sheet.max_row
        sheet.merge_cells(start_row=total_row, start_column=1, end_row=total_row, end_column=7)
        for column in (8, 9, 10):
            sheet.cell(total_row, column).number_format = "#,##0.00"
        for cell in sheet[1]:
            cell.fill = PatternFill("solid", fgColor="5B32A7")
            cell.font = Font(color="FFFFFF", bold=True)
            cell.alignment = Alignment(vertical="center")
        for cell in sheet[total_row]:
            cell.fill = PatternFill("solid", fgColor="EDE9FE")
            cell.font = Font(bold=True)
        for column, width in enumerate([18, 25, 50, 25, 22, 25, 25, 20, 20, 20, 20], start=1):
            sheet.column_dimensions[get_column_letter(column)].width = width
        sheet.row_dimensions[1].height = 26
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = f"A1:K{last_data_row}"
        sheet.sheet_view.showGridLines = False
        output = BytesIO()
        workbook.save(output)
        workbook.close()
        response = HttpResponse(
            output.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="expense_{today.isoformat()}.xlsx"'
        response["Cache-Control"] = "no-store"
        return response

    page_obj = Paginator(entries, 20).get_page(request.GET.get("page"))
    _master_accounts_creators(page_obj, "expense")
    return render(request, "master_admin/master_admin_accounts_expenses.html", {
        "current_user": current_user,
        "accounts_active": "expenses",
        "form": form,
        "query": query,
        "period": period,
        "selected_date": selected_date,
        "selected_month": selected_month,
        "from_date": from_date,
        "to_date": to_date,
        "range_start": range_start,
        "range_end": range_end,
        "filter_error": filter_error,
"has_filters": bool(
    query or period != "all"
    or category_filter or payment_filter
    or branch_filter
),        "category_filter": category_filter,
        "payment_filter": payment_filter,
        "categories": all_entries.order_by("category").values_list("category", flat=True).distinct(),
        "page_obj": page_obj,
        "total_entries": entries.count(),
        "total_expense": expense_total(entries),
        "today_expense": expense_total(all_entries.filter(date=today)),
        "month_expense": expense_total(all_entries.filter(date__range=(month_start, month_end))),
        "month_label": month_start.strftime("%B %Y"),
        "branches": branches,
        "branch_filter": branch_filter,
    }, status=400 if request.method == "POST" or filter_error else 200)


@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_accounts_expense_edit(request, pk):
    actor = _master_accounts_actor(request)
    if actor is None:
        return JsonResponse({"ok": False, "message": "Master Admin access required."},
            status=403 if request.session.get("user_id") else 401)
    with transaction.atomic():
        entry = AccountsExpense.objects.select_for_update().filter(pk=pk).first()
        if entry is None:
            return JsonResponse({"ok": False, "message": "This expense no longer exists."}, status=404)
        if request.method == "GET":
            return JsonResponse({"ok": True, "item": {
                "date": entry.date.isoformat(), "category": entry.category,
                "amount": str(entry.amount), "paid_amount": str(entry.effective_paid_amount),
                "payment_method": entry.payment_method, "paid_to": entry.paid_to,
                "description": entry.description, "reference": entry.reference,
                "entry_branch": entry.branch_id or "",
            }, "receipt_url": reverse("master_admin_accounts_expense_receipt", args=[entry.pk]) if entry.receipt else ""})
        before = _expense_snapshot(entry)
        form = AccountsExpenseForm(request.POST, request.FILES, instance=entry)
        form = _add_finance_branch_field(form)
        if not form.is_valid():
            return JsonResponse({"ok": False, "message": "Please correct the highlighted fields.",
                "errors": form.errors.get_json_data()}, status=400)
        # Recheck duplicates when identifying fields change; editing only paid amount is safe.
        identifying = {"date", "category", "amount", "paid_to", "reference"}
        if any(str(form.cleaned_data.get(key) or "") != before.get(key, "") for key in identifying) and _expense_duplicate(form, entry.pk) and request.POST.get("confirm_duplicate") != "1":
            return _expense_duplicate_response()
        entry = form.save(commit=False)
        entry.branch = form.cleaned_data["entry_branch"]
        if request.POST.get("remove_receipt") == "1" and not request.FILES.get("receipt"):
            entry.receipt = ""
        entry.save()
        _master_accounts_audit(entry, actor, "expense", "updated", before)
        _master_accounts_notification(
            kind="expense",
            title="Expense updated",
            message=(
                f"{_master_accounts_actor_name(actor)} updated expense "
                f"#{entry.pk}: {entry.category}, "
                f"₹{entry.amount:,.2f} "
                f"on {entry.date:%d %b %Y}."
            ),

        )
    return JsonResponse({"ok": True, "message": "Expense updated successfully.", "id": entry.pk})


@never_cache
@require_http_methods(["DELETE"])
def master_admin_accounts_expense_delete(request, pk):
    actor = _master_accounts_actor(request)
    if actor is None:
        return JsonResponse({"ok": False, "message": "Master Admin access required."},
            status=403 if request.session.get("user_id") else 401)
    with transaction.atomic():
        entry = AccountsExpense.objects.select_for_update().filter(pk=pk).first()
        if entry is None:
            return JsonResponse({"ok": False, "message": "This expense no longer exists."}, status=404)
        _master_accounts_audit(entry, actor, "expense", "deleted", _expense_snapshot(entry))
        _master_accounts_notification(
            kind="expense",
            title="Expense deleted",
            message=(
                f"{_master_accounts_actor_name(actor)} deleted expense "
                f"#{entry.pk}: {entry.category}, "
                f"₹{entry.amount:,.2f} "
                f"on {entry.date:%d %b %Y}."
            ),

        )
        entry.delete()
    return JsonResponse({"ok": True, "message": "Expense deleted successfully.", "id": pk})


@never_cache
@require_http_methods(["GET"])
def master_admin_accounts_expense_receipt(request, pk):
    if _master_accounts_actor(request) is None:
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
    entry = AccountsExpense.objects.filter(pk=pk).first()
    if entry is None or not entry.receipt:
        return JsonResponse({"ok": False, "message": "Receipt not available."}, status=404)
    try:
        handle = entry.receipt.open("rb")
    except (FileNotFoundError, OSError):
        return JsonResponse({"ok": False, "message": "Receipt file not available."}, status=404)
    suffix = Path(entry.receipt.name).suffix.lower()
    mime = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(suffix, "application/octet-stream")
    response = FileResponse(handle, as_attachment=request.GET.get("download") == "1",
        filename=f"expense_{pk}_receipt{suffix}", content_type=mime)
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@require_http_methods(["GET"])
def master_admin_accounts_expense_history(request, pk):
    if _master_accounts_actor(request) is None:
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
    if not AccountsExpense.objects.filter(pk=pk).exists():
        return JsonResponse({"ok": False, "message": "This expense no longer exists."}, status=404)
    items = AccountsExpenseHistory.objects.filter(expense_id=pk)[:50]
    return JsonResponse({"ok": True, "items": [{"action": item.get_action_display(),
        "actor": item.actor_name or "—", "time": timezone.localtime(item.created_at).strftime("%d %b %Y, %I:%M %p"),
        "changes": item.changes} for item in items]})


@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_accounts_sales(request):
    import calendar
    import re
    from datetime import date
    from io import BytesIO

    current_user = _master_accounts_actor(request)
    if current_user is None:
        return HttpResponseForbidden("You do not have access to Accounts sales.")
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    form = AccountsSaleForm(request.POST if request.method == "POST" else None, request.FILES if request.method == "POST" else None)
    form = _add_finance_branch_field(form)
    if request.method == "POST" and form.is_valid():
        if _sale_duplicate(form) and request.POST.get("confirm_duplicate") != "1":
            if is_ajax:
                return _sale_duplicate_response()
            form.add_error(None, "A similar sale already exists. Review it and use Save Anyway to confirm.")
        else:
            with transaction.atomic():
                sale = form.save(commit=False)
                sale.created_by = None
                sale.branch = form.cleaned_data["entry_branch"]
                sale.save()
                _master_accounts_audit(sale, current_user, "sale", "created")
                if sale.received_amount > 0:
                    initial_payment = AccountsSalePayment.objects.create(
                        sale=sale,
                        date=sale.date,
                        amount=sale.received_amount,
                        created_by=None,
                        payment_method="other",
                        note="Initial received amount at sale creation.",
                    )
                    _master_accounts_audit(initial_payment, current_user, "payment", "created")

                _master_accounts_notification(
                    kind="sale",
                    title="Sale added",
                    message=(
                        f"{_master_accounts_actor_name(current_user)} added sale "
                        f"#{sale.pk} for {sale.customer_name}: "
                        f"₹{sale.amount:,.2f}. "
                        f"Received: ₹{sale.received_amount:,.2f}."
                    ),

                )
            if is_ajax:
                return JsonResponse({"ok": True, "message": "Sale added successfully.", "id": sale.pk}, status=201)
            messages.success(request, "Sale added successfully.")
            return redirect("master_admin_accounts_sales")
    if request.method == "POST" and is_ajax:
        return JsonResponse({"ok": False, "message": "Please correct the highlighted fields.",
            "errors": form.errors.get_json_data()}, status=400)

    today = timezone.localdate()
    month_start = today.replace(day=1)
    month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    all_entries = AccountsSale.objects.select_related(
        "created_by", "branch"
    )

    all_entries, branches, branch_filter = (
        _filter_finance_branch(request, all_entries)
    )

    entries = all_entries
    query = request.GET.get("q", "").strip()[:200]
    status_filter = request.GET.get("status", "").strip()
    if status_filter not in {"", "paid", "partial", "unpaid", "overdue"}:
        status_filter = ""
    if query:
        entries = entries.filter(Q(customer_name__icontains=query) |
            Q(invoice_number__icontains=query) | Q(description__icontains=query))
    if status_filter == "paid":
        entries = entries.filter(received_amount=F("amount"))
    elif status_filter == "partial":
        entries = entries.filter(received_amount__gt=0, received_amount__lt=F("amount"))
    elif status_filter == "unpaid":
        entries = entries.filter(received_amount=0)

    if status_filter == "overdue":
        entries = entries.filter(due_date__lt=today, received_amount__lt=F("amount"))

    period = request.GET.get("period", "all").strip()
    selected_date = request.GET.get("date", "").strip() or today.isoformat()
    selected_month = request.GET.get("month", "").strip() or today.strftime("%Y-%m")
    from_date = request.GET.get("start", "").strip()
    to_date = request.GET.get("end", "").strip()
    range_start = range_end = None
    filter_error = ""

    def read_date(value):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Invalid date format.")
        return date.fromisoformat(value)

    try:
        if period == "weekly":
            anchor = read_date(selected_date)
            monday_ordinal = max(date.min.toordinal(), anchor.toordinal() - anchor.weekday())
            range_start = date.fromordinal(monday_ordinal)
            range_end = date.fromordinal(min(date.max.toordinal(), monday_ordinal + 6))
        elif period == "monthly":
            if not re.fullmatch(r"\d{4}-\d{2}", selected_month):
                raise ValueError("Invalid month format.")
            year, month = map(int, selected_month.split("-"))
            range_start = date(year, month, 1)
            range_end = date(year, month, calendar.monthrange(year, month)[1])
        elif period == "custom":
            if not from_date or not to_date:
                raise ValueError("Choose both From Date and To Date.")
            range_start, range_end = read_date(from_date), read_date(to_date)
            if range_start > range_end:
                raise ValueError("From Date must be on or before To Date.")
        elif period != "all":
            raise ValueError("Choose a valid period.")
    except (ValueError, OverflowError) as error:
        filter_error = (
            str(error) if period == "custom"
            else "Choose a valid date, month or period."
        )
        range_start = range_end = None
        entries = entries.none()

    if range_start is not None and not filter_error:
        entries = entries.filter(date__range=(range_start, range_end))
    entries = entries.order_by("-date", "-id")

    totals = entries.aggregate(sales=Sum("amount"), received=Sum("received_amount"))
    total_sales = totals["sales"] or Decimal("0.00")
    total_received = totals["received"] or Decimal("0.00")
    total_balance = total_sales - total_received

    # Export all matching rows, before pagination.
    if request.method == "GET" and request.GET.get("export") == "xlsx" and not filter_error:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Sales"
        sheet.append(["Date", "Customer", "Invoice", "Description", "Sale Amount (INR)",
            "Received (INR)", "Balance (INR)", "Status", "Recorded By", "Due Date", "Overdue"])
        export_creators = dict(MasterAdminAccountsAudit.objects.filter(kind="sale", action="created", entry_number__in=entries.values("pk")).values_list("entry_number", "actor_name"))
        for entry in entries.iterator():
            sheet.append([entry.date, entry.customer_name, entry.invoice_number or "—",
                entry.description, entry.amount, entry.received_amount, entry.balance_amount,
                entry.payment_status_label, getattr(entry.created_by, "name", "") or export_creators.get(entry.pk, "—"), entry.due_date, "Yes" if entry.is_overdue else "No"])
            row = sheet.max_row
            for column in (2, 3, 4, 8, 9, 11):
                cell = sheet.cell(row, column)
                cell.value = str(cell.value or "")
                cell.data_type = "s"
                cell.alignment = Alignment(vertical="top", wrap_text=True)
            sheet.cell(row, 10).number_format = "dd mmm yyyy"
            sheet.cell(row, 1).number_format = "dd mmm yyyy"
            for column in (5, 6, 7):
                sheet.cell(row, column).number_format = "#,##0.00"
        last_data_row = sheet.max_row
        sheet.append(["Total", None, None, None, total_sales, total_received, total_balance, None, None, None, None])
        sheet.merge_cells(start_row=sheet.max_row, start_column=1, end_row=sheet.max_row, end_column=4)
        for cell in sheet[1]:
            cell.fill = PatternFill("solid", fgColor="5B32A7")
            cell.font = Font(color="FFFFFF", bold=True)
        for cell in sheet[sheet.max_row]:
            cell.fill = PatternFill("solid", fgColor="EDE9FE")
            cell.font = Font(bold=True)
        for column in (5, 6, 7):
            sheet.cell(sheet.max_row, column).number_format = "#,##0.00"
        for column, width in enumerate([18, 30, 25, 50, 22, 22, 22, 22, 28, 18, 14], start=1):
            sheet.column_dimensions[get_column_letter(column)].width = width
        sheet.row_dimensions[1].height = 26
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = f"A1:K{last_data_row}"
        sheet.sheet_view.showGridLines = False
        output = BytesIO()
        workbook.save(output)
        workbook.close()
        response = HttpResponse(output.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        response["Content-Disposition"] = f'attachment; filename="sales_{today.isoformat()}.xlsx"'
        response["Cache-Control"] = "no-store"
        return response

    page_obj = Paginator(entries, 20).get_page(request.GET.get("page"))
    def sales_total(queryset):
        return queryset.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    _master_accounts_creators(page_obj, "sale")
    return render(request, "master_admin/master_admin_accounts_sales.html", {
        "current_user": current_user, "accounts_active": "sales", "form": form,
        "query": query, "status_filter": status_filter,
"has_filters": bool(
    query or status_filter
    or period != "all" or branch_filter
),        "period": period, "selected_date": selected_date, "selected_month": selected_month,
        "from_date": from_date, "to_date": to_date, "range_start": range_start,
        "range_end": range_end, "filter_error": filter_error,
        "page_obj": page_obj, "total_entries": entries.count(), "total_sales": total_sales,
        "total_received": total_received, "total_balance": total_balance,
        "month_sales": sales_total(all_entries.filter(date__range=(month_start, month_end))),
        "today_sales": sales_total(all_entries.filter(date=today)),
        "month_label": month_start.strftime("%B %Y"),
        "branches": branches,
        "branch_filter": branch_filter,
    }, status=400 if request.method == "POST" or filter_error else 200)


@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_accounts_sale_edit(request, pk):
    actor = _master_accounts_actor(request)
    if actor is None:
        return JsonResponse({"ok": False, "message": "Master Admin access required."},
            status=403 if request.session.get("user_id") else 401)
    with transaction.atomic():
        sale = AccountsSale.objects.select_for_update().filter(pk=pk).first()
        if sale is None:
            return JsonResponse({"ok": False, "message": "This sale no longer exists."}, status=404)
        if request.method == "GET":
            return JsonResponse({"ok": True, "item": {
                "date": sale.date.isoformat(), "customer_name": sale.customer_name,
                "invoice_number": sale.invoice_number, "description": sale.description,
"amount": str(sale.amount),
"due_date": sale.due_date.isoformat() if sale.due_date else "",
"entry_branch": sale.branch_id or "",
},
                "invoice_url": reverse("master_admin_accounts_sale_invoice", args=[sale.pk]) if sale.invoice_file else "",
                "received_amount": str(sale.received_amount)})
        before = {"date": sale.date.isoformat(), "customer_name": sale.customer_name,
            "invoice_number": sale.invoice_number, "amount": str(sale.amount)}
        form = AccountsSaleForm(request.POST, request.FILES, instance=sale)
        form = _add_finance_branch_field(form)
        if not form.is_valid():
            return JsonResponse({"ok": False, "message": "Please correct the highlighted fields.",
                "errors": form.errors.get_json_data()}, status=400)
        if (any(str(form.cleaned_data.get(key) or "") != value for key, value in before.items())
                and _sale_duplicate(form, sale.pk) and request.POST.get("confirm_duplicate") != "1"):
            return _sale_duplicate_response()
        before["branch"] = str(sale.branch_id or "")
        sale = form.save(commit=False)
        sale.branch = form.cleaned_data["entry_branch"]
        if request.POST.get("remove_invoice") == "1" and not request.FILES.get("invoice_file"):
            sale.invoice_file = ""
        sale.save()
        _master_accounts_audit(sale, actor, "sale", "updated", before)
        _master_accounts_notification(
            kind="sale",
            title="Sale updated",
            message=(
                f"{_master_accounts_actor_name(actor)} updated sale "
                f"#{sale.pk} for {sale.customer_name}: "
                f"₹{sale.amount:,.2f}."
            ),

        )
    return JsonResponse({
        "ok": True,
        "message": "Sale updated successfully.",
        "id": sale.pk,
    })


@never_cache
@require_http_methods(["DELETE"])
def master_admin_accounts_sale_delete(request, pk):
    actor = _master_accounts_actor(request)
    if actor is None:
        return JsonResponse({
            "ok": False,
            "message": "Master Admin access required.",
        }, status=403 if request.session.get("user_id") else 401)

    with transaction.atomic():
        sale = (
            AccountsSale.objects
            .select_for_update()
            .filter(pk=pk)
            .first()
        )
        if sale is None:
            return JsonResponse({
                "ok": False,
                "message": "This sale no longer exists.",
            }, status=404)

        _master_accounts_notification(
            kind="sale",
            title="Sale deleted",
            message=(
                f"{_master_accounts_actor_name(actor)} deleted sale "
                f"#{sale.pk} for {sale.customer_name}: "
                f"₹{sale.amount:,.2f}."
            ),

        )
        _master_accounts_audit(sale, actor, "sale", "deleted")
        sale.delete()

    return JsonResponse({
        "ok": True,
        "message": "Sale deleted successfully.",
        "id": pk,
    })


@never_cache
@require_http_methods(["GET"])
def master_admin_accounts_sale_invoice(request, pk):
    if _master_accounts_actor(request) is None:
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
    sale = AccountsSale.objects.filter(pk=pk).first()
    if sale is None or not sale.invoice_file:
        return JsonResponse({"ok": False, "message": "Invoice not available."}, status=404)
    try:
        handle = sale.invoice_file.open("rb")
    except (OSError, FileNotFoundError):
        return JsonResponse({"ok": False, "message": "Invoice file not available."}, status=404)
    suffix = Path(sale.invoice_file.name).suffix.lower()
    mime = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(suffix, "application/octet-stream")
    response = FileResponse(handle, as_attachment=request.GET.get("download") == "1",
        filename=f"sale_{pk}_invoice{suffix}", content_type=mime)
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_accounts_sale_payments(request, pk):
    actor = _master_accounts_actor(request)
    if actor is None:
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
    with transaction.atomic():
        sale = AccountsSale.objects.select_for_update().filter(pk=pk).first()
        if sale is None:
            return JsonResponse({"ok": False, "message": "This sale no longer exists."}, status=404)
        if request.method == "POST":
            form = AccountsSalePaymentForm(request.POST)
            if not form.is_valid():
                return JsonResponse({"ok": False, "message": "Please correct the highlighted fields.",
                    "errors": form.errors.get_json_data()}, status=400)
            token = form.cleaned_data["request_token"]
            existing = AccountsSalePayment.objects.filter(request_token=token).first()
            if existing:
                if existing.sale_id != pk or any(getattr(existing, key) != form.cleaned_data[key]
                        for key in ("date", "amount", "payment_method", "reference", "note")):
                    return JsonResponse({"ok": False, "message": "This payment request changed. Close and reopen Payments."}, status=409)
                return JsonResponse({"ok": True, "message": "Payment already recorded.", "id": existing.pk})
            if form.cleaned_data["date"] < sale.date:
                form.add_error("date", "Payment date cannot be before the sale date.")
            if form.cleaned_data["date"] > timezone.localdate():
                form.add_error("date", "Use the date the payment was received; future payments cannot be recorded.")
            if form.cleaned_data["amount"] > sale.balance_amount:
                form.add_error("amount", "Payment cannot exceed the outstanding balance.")
            if form.errors:
                return JsonResponse({"ok": False, "message": "Please correct the highlighted fields.",
                    "errors": form.errors.get_json_data()}, status=400)
            payment = form.save(commit=False)
            payment.sale, payment.created_by, payment.request_token = sale, None, token
            changed = AccountsSale.objects.filter(pk=pk,
                received_amount__lte=F("amount") - payment.amount).update(
                    received_amount=F("received_amount") + payment.amount, updated_at=timezone.now())
            if not changed:
                return JsonResponse({"ok": False, "message": "Balance changed. Close and reopen Payments."}, status=409)
            payment.save()
            _master_accounts_audit(payment, actor, "payment", "created")
            _master_accounts_notification(
                kind="payment",
                title="Sales payment received",
                message=(
                    f"{_master_accounts_actor_name(actor)} recorded a payment of "
                    f"₹{payment.amount:,.2f} for "
                    f"{sale.customer_name}, sale #{sale.pk}, "
                    f"on {payment.date:%d %b %Y}."
                ),

            )
            return JsonResponse({
                "ok": True,
                "message": "Payment recorded successfully.",
                "id": payment.pk,
            })
        items = list(sale.payments.select_related("created_by").all())
        master_payment_names = {item.entry_number: item.actor_name for item in MasterAdminAccountsAudit.objects.filter(
            kind="payment", action="created", entry_number__in=[item.pk for item in items])}
        recorded = sum((item.amount for item in items), Decimal("0.00"))
        return JsonResponse({"ok": True, "customer": sale.customer_name,
            "received": str(sale.received_amount), "balance": str(sale.balance_amount),
            "opening_received": str(sale.received_amount - recorded),
            "today": timezone.localdate().isoformat(), "sale_date": sale.date.isoformat(),
            "items": [{"date": item.date.isoformat(), "amount": str(item.amount),
                "method": item.get_payment_method_display(), "reference": item.reference,
                "note": item.note, "actor": getattr(item.created_by, "name", "") or master_payment_names.get(item.pk, "—")} for item in items]})



@never_cache
@require_GET
def master_admin_accounts_overview(request):
    from django.db.models import Sum
    from django.http import HttpResponseForbidden, JsonResponse
    if not _master_admin_allowed(request):
        if request.GET.get("format") == "json":
            return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
        if not request.user.is_authenticated:
            return redirect("master_admin_login")
        return HttpResponseForbidden("Master Admin access required.")
    period, anchor, start, end, error = _accounts_report_range(request.GET, timezone.localdate())
    income = AccountsIncome.objects.filter(date__range=(start, end))
    expense = AccountsExpense.objects.filter(date__range=(start, end))
    sales = AccountsSale.objects.filter(date__range=(start, end))
    if error:
        income, expense, sales = income.none(), expense.none(), sales.none()
    zero = Decimal("0.00")
    income_total = income.aggregate(total=Sum("amount"))["total"] or zero
    expense_total = expense.aggregate(total=Sum("amount"))["total"] or zero
    totals = sales.aggregate(amount=Sum("amount"), received=Sum("received_amount"))
    sale_total, received = totals["amount"] or zero, totals["received"] or zero
    audit = [{"actor": item.actor_name, "kind": item.get_kind_display(),
              "action": item.get_action_display(), "entry": item.entry_number,
              "time": timezone.localtime(item.created_at).strftime("%d %b %Y, %I:%M %p")}
             for item in MasterAdminAccountsAudit.objects.all()[:30]]
    data = {"ok": not bool(error), "message": error,
        "income": str(income_total), "expense": str(expense_total),
        "net": str(income_total - expense_total), "sales": str(sale_total),
        "received": str(received), "balance": str(sale_total - received), "audit": audit}
    if request.GET.get("format") == "json":
        return JsonResponse(data, status=400 if error else 200)
    return render(request, "master_admin/master_admin_accounts_overview.html", {
        "accounts_active": "overview", "period": period, "anchor": anchor,
        "range_start": start, "range_end": end, "filter_error": error, "data": data,
        "from_date": request.GET.get("start", ""), "to_date": request.GET.get("end", ""),
    })


from django import forms
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, Count
from django.db.models.functions import Lower, Trim
from django.http import JsonResponse, HttpResponseForbidden
from django.shortcuts import render, redirect
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from .models import Task, User, Team, TeamLeadNotification, MasterAdminTaskAudit


def _master_task_people():
    return User.objects.annotate(
        task_role=Lower(Trim("job_Position"))
    ).filter(
        task_role__in=["team lead", "team_lead", "team member", "team_member"]
    ).select_related("department").order_by("name", "pk")

class MasterAdminTaskForm(forms.ModelForm):
    class Meta:
        model = Task
        fields = ["title", "description", "assigned_to", "status", "progress"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assigned_to"].queryset = _master_task_people()
        self.fields["progress"].min_value = 0
        self.fields["progress"].max_value = 100

    def clean_title(self):
        title = self.cleaned_data["title"].strip()
        if not title:
            raise forms.ValidationError("Enter a task title.")
        return title

    def clean_progress(self):
        progress = self.cleaned_data["progress"]
        if not 0 <= progress <= 100:
            raise forms.ValidationError("Progress must be between 0 and 100.")
        return progress

    def clean(self):
        data = super().clean()
        if data.get("status") == "pending":
            data["progress"] = 0
        elif data.get("status") == "completed":
            data["progress"] = 100
        elif data.get("status") == "in_progress" and data.get("progress") == 100:
            self.add_error("progress", "Use Completed for 100% progress.")
        return data


def _master_task_snapshot(task):
    return {"title": task.title, "description": task.description or "",
        "assigned_to": task.assigned_to_id, "status": task.status, "progress": task.progress}


def _master_task_record(request, task, action, before=None):
    audit = MasterAdminTaskAudit.objects.create(
        actor=request.user,
        actor_name=(
            request.user.get_full_name() or request.user.username
        )[:255],
        task_number=task.pk,
        action=action,
        before=before or {},
        after={} if action == "deleted" else _master_task_snapshot(task),
    )

    recipients = {task.assigned_to_id}

    if before and before.get("assigned_to"):
        recipients.add(before["assigned_to"])

    # Notify the related Team Lead when Master Admin
    # assigns a new task to a Team Member.
    if action == "created":
        assignee = _master_task_people().filter(
            pk=task.assigned_to_id
        ).first()

        if (
            assignee
            and assignee.task_role in {"team member", "team_member"}
            and assignee.department_id
        ):
            team_lead_ids = _master_task_people().filter(
                department_id=assignee.department_id,
                task_role__in=["team lead", "team_lead"],
            ).values_list("pk", flat=True)

            recipients.update(team_lead_ids)

    for person in _master_task_people().filter(pk__in=recipients):
        role = person.task_role

        TeamLeadNotification.objects.create(
            recipient=person,
            kind="task",
            title=f"Task {action}",
            message=(
                f"Master Admin {audit.actor_name} {action} "
                f"task #{task.pk}: {task.title}"
            ),
            url=reverse(
                "teamlead_task"
                if role in {"team lead", "team_lead"}
                else "teammember_task"
            ),
        )


def _master_task_denied(request):
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
    if not request.user.is_authenticated:
        return redirect("master_admin_login")
    return HttpResponseForbidden("Master Admin access required.")


@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_tasks(request):
    if not _master_admin_allowed(request):
        return _master_task_denied(request)
    if request.method == "POST":
        form = MasterAdminTaskForm(request.POST)
        if not form.is_valid():
            return JsonResponse({"ok": False, "message": "Please correct the highlighted fields.",
                "errors": form.errors.get_json_data()}, status=400)
        with transaction.atomic():
            task = form.save(commit=False)
            task.created_by = None
            task.save()
            _master_task_record(request, task, "created")
        return JsonResponse({"ok": True, "message": "Task assigned successfully.", "id": task.pk}, status=201)
    tasks = Task.objects.select_related(
        "assigned_to__department",
        "assigned_to__branch",
        "created_by"
    ).annotate(
        task_role=Lower(Trim("assigned_to__job_Position")),
        creator_role=Lower(Trim("created_by__job_Position"))
    )

    # Task tabs
    tab = request.GET.get("tab", "all")

    if tab not in {"all", "leads", "members", "hr"}:
        tab = "all"

    if tab == "leads":
        tasks = tasks.filter(
            task_role__in=["team lead", "team_lead"]
        )

    elif tab == "members":
        tasks = tasks.filter(
            task_role__in=["team member", "team_member"]
        )

    elif tab == "hr":
        tasks = tasks.filter(
            creator_role__in=["hr", "hr_team", "hr team"]
        )

    # Branch filtration
    branches = Branch.objects.order_by(
        "-is_head_office", "name"
    )

    branch = request.GET.get("branch", "").strip()

    if branch == "none":

        tasks = tasks.filter(
            assigned_to__branch__isnull=True
        )

    elif branch:

        if (
            not branch.isascii()
            or not branch.isdigit()
            or len(branch) > 18
            or not branches.filter(pk=int(branch)).exists()
        ):
            return HttpResponseBadRequest(
                "Choose a valid branch."
            )

        branch = str(int(branch))

        tasks = tasks.filter(
            assigned_to__branch_id=int(branch)
        )  
    query = request.GET.get("q", "").strip()[:200]
    if query:
        tasks = tasks.filter(Q(title__icontains=query) | Q(description__icontains=query)
            | Q(assigned_to__name__icontains=query) | Q(created_by__name__icontains=query))
    state = request.GET.get("status", "")
    if state in dict(Task.STATUS_CHOICES):
        tasks = tasks.filter(status=state)
    else:
        state = ""
    counts = dict(
        tasks.order_by()
        .values_list("status")
        .annotate(total=Count("pk"))
    )    
    page = Paginator(tasks.order_by("-created_at", "-pk"), 20).get_page(request.GET.get("page"))

    items = list(page.object_list)

    creators = {}

    for audit in MasterAdminTaskAudit.objects.filter(
        action="created",
        task_number__in=[item.pk for item in items]
    ).order_by("pk"):
        creators.setdefault(
            audit.task_number,
            audit.actor_name
        )

    data = []

    for item in items:

        item.creator_label = (
            item.created_by.name if item.created_by else
            "Master Admin: " + creators[item.pk]
            if item.pk in creators else "Not recorded"
        )

        if item.creator_role in ["hr", "hr_team", "hr team"]:
            item.creator_label = "HR: " + item.creator_label

        item.branch_name = (
            item.assigned_to.branch.name
            if item.assigned_to.branch_id
            else "Not assigned"
        )

        data.append({
            "id": item.pk,
            **_master_task_snapshot(item),
            "assignee": item.assigned_to.name,
            "creator": item.creator_label,
            "branch_name": item.branch_name,
        })

    page.object_list = items    
  
    params = request.GET.copy()
    params.pop("page", None)
    params.pop("fragment", None)
    params.pop("tab", None)
    params.pop("team", None)
    return render(request, "master_admin/master_admin_tasks.html", {
        "master_tasks_active": True, "task_tab": tab, "query": query,
        "selected_status": state, "people": _master_task_people(),
        "branches": branches,
        "selected_branch": branch,
        "page_obj": page, "task_items": data, "filter_params": params.urlencode(),
        "total_tasks": sum(counts.values()), "pending_tasks": counts.get("pending", 0),
        "in_progress_tasks": counts.get("in_progress", 0), "completed_tasks": counts.get("completed", 0),
    })


@never_cache
@require_POST
def master_admin_task_update(request, pk):
    if not _master_admin_allowed(request):
        return _master_task_denied(request)
    with transaction.atomic():
        task = Task.objects.select_for_update().filter(pk=pk).first()
        if task is None:
            return JsonResponse({"ok": False, "message": "Task no longer exists."}, status=404)
        before = _master_task_snapshot(task)
        data = request.POST.copy()
        # A row status change is supported without overwriting other fields.
        if data.get("mode") == "status":
            status = data.get("status")
            data = {**before, "status": status,
                "progress": {"pending": 0, "in_progress": 50, "completed": 100}.get(status, task.progress)}
        form = MasterAdminTaskForm(data, instance=task)
        if not form.is_valid():
            return JsonResponse({"ok": False, "message": "Please correct the highlighted fields.",
                "errors": form.errors.get_json_data()}, status=400)
        task = form.save()
        if before != _master_task_snapshot(task):
            _master_task_record(request, task, "updated", before)
    return JsonResponse({"ok": True, "message": "Task updated successfully."})


@never_cache
@require_http_methods(["DELETE"])
def master_admin_task_delete(request, pk):
    import logging
    import uuid
    from django.db import transaction
    from django.db.models.deletion import ProtectedError, RestrictedError
    from django.http import JsonResponse
    from .models import Task

    if not _master_admin_allowed(request):
        return JsonResponse({"ok": False, "message": "Master Admin access required. Sign in again."}, status=403)

    try:
        with transaction.atomic():
            task = Task.objects.select_for_update().filter(pk=pk).first()
            if task is None:
                return JsonResponse({"ok": False, "message": "Task no longer exists. Refresh the task list."}, status=404)
            _master_task_record(request, task, "deleted", _master_task_snapshot(task))
            task.delete()
    except (ProtectedError, RestrictedError):
        return JsonResponse({"ok": False, "message": "This task is linked to protected records and cannot be deleted."}, status=409)
    except Exception:
        reference = uuid.uuid4().hex[:8]
        logging.getLogger(__name__).exception("Master Admin task delete failed: task=%s reference=%s", pk, reference)
        return JsonResponse({"ok": False, "message": f"Task deletion failed. Check the Django terminal traceback (reference {reference})."}, status=500)

    return JsonResponse({"ok": True, "message": "Task deleted successfully.", "id": pk})


# ADD once at END of monitoringapp/views.py. Existing TL/TM functions stay unchanged.
from django import forms
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, Count
from django.db.models.functions import Lower, Trim
from django.http import JsonResponse, HttpResponseForbidden
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from .models import ProjectAssign, ProjectFile, ProjectImage, User, Team, Department, TeamLeadNotification, MasterAdminProjectAudit


def _master_project_people():
    return User.objects.annotate(project_role=Lower(Trim("job_Position"))).filter(
        project_role__in=["team lead", "team_lead", "team member", "team_member"]
    ).select_related( "department").order_by("name", "pk")


class MasterAdminProjectForm(forms.ModelForm):
    class Meta:
        model = ProjectAssign
        fields = ["department", "assign_to", "assigned_by", "work_name", "work_type",
            "category", "description", "deadline", "additional_notes", "color_preference",
            "content_example", "priority", "status"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assign_to"].queryset = _master_project_people()
        owner_filter = Q(project_role__in=["team lead", "team_lead"])
        if self.instance.pk:
            owner_filter |= Q(pk=self.instance.assigned_by_id)
        self.fields["assigned_by"].queryset = User.objects.annotate(
            project_role=Lower(Trim("job_Position"))).filter(owner_filter)

    def clean_work_name(self):
        value = self.cleaned_data["work_name"].strip()
        if not value:
            raise forms.ValidationError("Enter a project name.")
        return value

    def clean(self):
        data = super().clean()
        department = data.get("department")
        assignee = data.get("assign_to")
        owner = data.get("assigned_by")

        if department and assignee and assignee.department_id != department.pk:
            self.add_error(
                "assign_to",
                "Choose someone from the selected department.",
            )

        if department and owner and owner.department_id != department.pk:
            self.add_error(
                "assigned_by",
                "Choose a responsible lead from the selected department.",
            )

        return data


def _master_project_denied(request):
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
    return redirect("master_admin_login") if not request.user.is_authenticated else HttpResponseForbidden("Master Admin access required.")


def _master_project_snapshot(project):
    data = {}
    for name in MasterAdminProjectForm.Meta.fields:
        field = project._meta.get_field(name)
        value = getattr(project, field.attname)
        data[name] = value.isoformat() if hasattr(value, "isoformat") else value
    return data


def _master_project_audit(request, project, action, before=None):
    project._master_admin_action = action
    before = before or {}
    record = MasterAdminProjectAudit.objects.create(actor=request.user,
        actor_name=(request.user.get_full_name() or request.user.username)[:255],
        project_number=project.pk, action=action, before=before,
        after={} if action == "deleted" else _master_project_snapshot(project))
    recipients = {project.assign_to_id, project.assigned_by_id,
        before.get("assign_to"), before.get("assigned_by")} - {None}

    for person in _master_project_people().filter(pk__in=recipients):
        role = (
            str(person.project_role or "")
            .strip()
            .lower()
            .replace("_", " ")
        )


        if person.pk == project.assign_to_id and role == "team member":
            continue

        TeamLeadNotification.objects.create(
            recipient=person,
            kind="project",
            title=f"Project {action}",
            message=(
                f"Master Admin {record.actor_name} {action} "
                f"project #{project.pk}: {project.work_name}"
            ),
            url=reverse(
                "teamlead_project_assigning"
                if person.project_role in {"team lead", "team_lead"}
                else "teammember_project"
            ),
        )



def _master_project_uploads(request):
    files = request.FILES.getlist("upload_file[]")
    images = request.FILES.getlist("upload_image[]")
    if len(files) + len(images) > 10:
        return None, None, "Upload a maximum of 10 attachments at a time."
    if any(item.size > 10 * 1024 * 1024 for item in files + images):
        return None, None, "Each attachment must be 10 MB or smaller."
    try:
        for item in images:
            forms.ImageField().clean(item)
            item.seek(0)
    except forms.ValidationError:
        return None, None, "Choose valid image files."
    return files, images, ""


def _master_project_save_files(project, files, images):
    for item in files:
        ProjectFile.objects.create(project=project, file=item)
    for item in images:
        ProjectImage.objects.create(project=project, image=item)


@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_projects(request):
    if not _master_admin_allowed(request):
        return _master_project_denied(request)
    if request.method == "POST":
        form = MasterAdminProjectForm(request.POST)
        files, images, error = _master_project_uploads(request)
        if not form.is_valid() or error:
            return JsonResponse({"ok": False, "message": error or "Please correct the highlighted fields.",
                "errors": form.errors.get_json_data()}, status=400)
        with transaction.atomic():
            project = form.save()
            _master_project_save_files(project, files, images)
            _master_project_audit(request, project, "created")
        return JsonResponse({"ok": True, "message": "Project assigned successfully.", "id": project.pk}, status=201)
    projects = ProjectAssign.objects.select_related(
        "team",
        "department",
        "assign_to",
        "assign_to__branch",
        "assigned_by"
    ).prefetch_related("files", "images")

    query = request.GET.get("q", "").strip()[:200]
    if query:
        projects = projects.filter(Q(work_name__icontains=query) | Q(description__icontains=query)
            | Q(assign_to__name__icontains=query) | Q(assigned_by__name__icontains=query))
    department = request.GET.get("department", "")
    if department.isdigit():
        projects = projects.filter(department_id=int(department))
    else:
        department = ""
    state = request.GET.get("status", "")
    if state in dict(ProjectAssign.STATUS_CHOICES):
        projects = projects.filter(status=state)
    else:
        state = ""
    priority = request.GET.get("priority", "")
    if priority in dict(ProjectAssign.PRIORITY_CHOICES):
        projects = projects.filter(priority=priority)
    else:
        priority = ""
            # Branch filtration
    branches = Branch.objects.order_by(
        "-is_head_office", "name"
    )

    branch = request.GET.get("branch", "").strip()

    if branch == "none":

        projects = projects.filter(
            assign_to__branch__isnull=True
        )

    elif branch:

        if (
            not branch.isascii()
            or not branch.isdigit()
            or len(branch) > 18
            or not branches.filter(pk=int(branch)).exists()
        ):
            return HttpResponseBadRequest(
                "Choose a valid branch."
            )

        branch = str(int(branch))

        projects = projects.filter(
            assign_to__branch_id=int(branch)
        )
    counts = dict(projects.order_by().values_list("status").annotate(total=Count("pk")))
    today = timezone.localdate()
    overdue = projects.filter(deadline__lt=today).exclude(status="Completed").count()
    page = Paginator(projects.order_by("-assigned_date", "-pk"), 20).get_page(request.GET.get("page"))
    items = list(page.object_list)
    authors = {}
    for audit in MasterAdminProjectAudit.objects.filter(action="created", project_number__in=[p.pk for p in items]).order_by("pk"):
        authors.setdefault(audit.project_number, audit.actor_name)
    data = []
    for item in items:
        item.is_overdue = bool(item.deadline and item.deadline < today and item.status != "Completed")
        item.recorded_by_name = "Master Admin: " + authors[item.pk] if item.pk in authors else item.assigned_by.name
        attachments = [{"name": f.file.name.split("/")[-1], "url": f.file.url} for f in item.files.all() if f.file]
        attachments += [{"name": f.image.name.split("/")[-1], "url": f.image.url} for f in item.images.all() if f.image]
        for field in [item.upload_file, item.upload_image]:
            if field:
                attachments.append({"name": field.name.split("/")[-1], "url": field.url})
        data.append({"id": item.pk, **_master_project_snapshot(item), "assignee_name": item.assign_to.name,
            "owner_name": item.assigned_by.name,
            "department_name": item.department.name,
            "branch_name": (
    item.assign_to.branch.name
    if item.assign_to.branch_id
    else "Not assigned"
),
            "recorded_by": item.recorded_by_name, "attachments": attachments})
    page.object_list = items
    params = request.GET.copy()
    params.pop("page", None)
    people = list(_master_project_people())
    return render(request, "master_admin/master_admin_projects.html", {
        "master_projects_active": True, "page_obj": page, "project_items": data,
        "query": query, "selected_department": department,
        "selected_status": state, "selected_priority": priority, "filter_params": params.urlencode(),
        "departments": Department.objects.order_by("name"),
        "branches": branches,
"selected_branch": branch,
        "people": people, "people_data": [{"id": p.pk, "name": p.name,
            "department": p.department_id, "role": p.project_role} for p in people],
        "statuses": ProjectAssign.STATUS_CHOICES, "priorities": ProjectAssign.PRIORITY_CHOICES,
        "total_projects": sum(counts.values()), "ongoing_projects": counts.get("In Progress", 0),
        "completed_projects": counts.get("Completed", 0), "overdue_projects": overdue,
    })


@never_cache
@require_POST
def master_admin_project_update(request, pk):
    if not _master_admin_allowed(request):
        return _master_project_denied(request)
    with transaction.atomic():
        project = ProjectAssign.objects.select_for_update().filter(pk=pk).first()
        if project is None:
            return JsonResponse({"ok": False, "message": "Project no longer exists."}, status=404)
        before = _master_project_snapshot(project)
        data = request.POST
        if data.get("mode") == "status":
            status = data.get("status", "")
            if status not in dict(ProjectAssign.STATUS_CHOICES):
                return JsonResponse({"ok": False, "message": "Invalid project status."}, status=400)
            project.status = status
            project.save(update_fields=["status"])
            _master_project_audit(request, project, "updated", before)
            return JsonResponse({"ok": True, "message": "Project status updated successfully."})
        form = MasterAdminProjectForm(data, instance=project)
        files, images, error = _master_project_uploads(request)
        if not form.is_valid() or error:
            return JsonResponse({"ok": False, "message": error or "Please correct the highlighted fields.",
                "errors": form.errors.get_json_data()}, status=400)
        project = form.save()
        _master_project_save_files(project, files, images)
        _master_project_audit(request, project, "updated", before)
    return JsonResponse({"ok": True, "message": "Project updated successfully."})


@never_cache
@require_http_methods(["DELETE"])
def master_admin_project_delete(request, pk):
    if not _master_admin_allowed(request):
        return _master_project_denied(request)
    with transaction.atomic():
        project = ProjectAssign.objects.select_for_update().filter(pk=pk).first()
        if project is None:
            return JsonResponse({"ok": False, "message": "Project no longer exists."}, status=404)
        _master_project_audit(request, project, "deleted", _master_project_snapshot(project))
        project.delete()
    return JsonResponse({"ok": True, "message": "Project deleted successfully."})


# ADD once at END of monitoringapp/views.py. Existing TL/TM views stay unchanged.
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, Prefetch
from django.http import JsonResponse, HttpResponseForbidden, Http404
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from .models import Announcement, AnnouncementRecipient, AnnouncementAuthRecipient, User, AccountsNotification, AdminNotification, TeamLeadNotification


# def _master_announcement_employees():
#     return User.objects.select_related("team", "department").order_by("name", "pk")

# def _master_announcement_admins():
#     return User.objects.filter(
#         job_Position__iexact="Admin"
#     ).order_by("username", "pk")


def _master_announcement_employees():
    return User.objects.exclude(
        job_Position__iexact="Admin"
    ).select_related(
        "team", "department"
    ).order_by("name", "pk")


def _master_announcement_admins():
    return User.objects.filter(
        job_Position__iexact="Admin",
        status__iexact="active",
    ).order_by("name", "pk")

def _master_announcement_notify(announcement, *, edited=False):
    title = ("Announcement updated: " if edited else "New announcement: ") + announcement.title
    for row in announcement.recipients.select_related("recipient"):
        user = row.recipient
        role = (user.job_Position or "").strip().lower().replace("_", " ")
        key = f"master-announcement:{announcement.pk}:employee:{user.pk}"
        url = reverse("portal_announcement_detail", args=[announcement.pk])
        defaults = {"title": title[:180], "message": announcement.message, "url": url,
            "kind": "announcement", "is_archived": False, "is_read": False}
        if role in {"team lead", "team member"}:
            # Inbox pages already receive these shared AnnouncementRecipient rows.
            url = reverse("teamlead_announcements" if role == "team lead" else "teammember_announcements")
            if role == "team member":
                url += "?source=admin" if announcement.is_admin_announcement else "?source=lead"
            defaults["url"] = url
            TeamLeadNotification.objects.update_or_create(event_key=key, defaults={"recipient": user, **defaults})
        elif role in {"accounts", "account", "accounts team"}:
            AccountsNotification.objects.update_or_create(event_key=key, defaults={"recipient": user, "actor": None, **defaults})
        else:
            AdminNotification.objects.update_or_create(event_key=key, defaults={"management_owner": user, "auth_owner": None, **defaults})
    for row in announcement.auth_recipients.select_related("recipient"):
        AdminNotification.objects.update_or_create(
            event_key=f"master-announcement:{announcement.pk}:auth:{row.recipient_id}",
            defaults={"auth_owner": row.recipient, "management_owner": None, "kind": "announcement",
                "title": title[:180], "message": announcement.message,
                "url": reverse("portal_announcement_detail", args=[announcement.pk]), "is_read": False, "is_archived": False})

def _master_announcement_denied(request):
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
    return redirect("master_admin_login") if not request.user.is_authenticated else HttpResponseForbidden("Master Admin access required.")

import json

@never_cache
@require_http_methods(["GET", "POST", "DELETE"])
def master_admin_announcements(request):
    if not _master_admin_allowed(request):
        return _master_announcement_denied(request)
    employees = _master_announcement_employees()
    admins = _master_announcement_admins()
       
        # DELETE: Deactivate an announcement
    if request.method == "DELETE":
        try:
            payload = json.loads(request.body.decode("utf-8") or "{}")
            if not isinstance(payload, dict):
                raise ValueError

            pk = int(payload.get("announcement_id", ""))

        except (json.JSONDecodeError, UnicodeDecodeError,
                TypeError, ValueError, AttributeError):
            return JsonResponse({
                "ok": False,
                "message": "Invalid announcement ID."
            }, status=400)

        with transaction.atomic():
            announcement = Announcement.objects.select_for_update().filter(
                pk=pk,
                is_active=True
            ).first()

            if announcement is None:
                return JsonResponse({
                    "ok": False,
                    "message": "Announcement no longer exists."
                }, status=404)

            announcement.is_active = False
            announcement.save(update_fields=["is_active", "updated_at"])

            prefix = f"master-announcement:{pk}:"

            for model in [
                TeamLeadNotification,
                AccountsNotification,
                AdminNotification
            ]:
                model.objects.filter(
                    event_key__startswith=prefix
                ).update(is_archived=True)

        return JsonResponse({
            "ok": True,
            "message": "Announcement deleted successfully."
        })
    if request.method == "POST":
        action = request.POST.get("action", "")
        if action not in {"create", "update"}:
            return JsonResponse({"ok": False, "message": "Invalid action."}, status=400)
        title = request.POST.get("title", "").strip()
        message = request.POST.get("message", "").strip()
        # if action != "delete" and (not title or len(title) > 200 or not message):
        if not title or len(title) > 200 or not message:
            return JsonResponse({"ok": False, "message": "Enter a title (maximum 200 characters) and message."}, status=400)
        
        if action == "create":

            audience = request.POST.get("audience", "all")

            if audience == "all":
                # All employee roles + active Admin employees.
                pass

            elif audience == "team_lead":
                employees = employees.filter(
                    job_Position__iexact="Team Lead"
                )
                admins = admins.none()

            elif audience == "admin":
                employees = employees.none()
                    # HR ONLY
            elif audience == "hr":
                employees = employees.annotate(
                    announcement_role=Lower(
                        Trim("job_Position")
                    )
                ).filter(
                    announcement_role__in=[
                        "hr", "hr_team", "hr team"
                    ]
                )

                admins = admins.none()

            # BY DEPARTMENT
            elif audience == "department":

                try:
                    department_id = int(
                        request.POST.get("department_id", "")
                    )

                except (ValueError, TypeError):
                    return JsonResponse({
                        "ok": False,
                        "message": "Select a valid department."
                    }, status=400)

                if not Department.objects.filter(
                    pk=department_id
                ).exists():
                    return JsonResponse({
                        "ok": False,
                        "message": "Department not found."
                    }, status=400)

                employees = employees.annotate(
                    announcement_role=Lower(
                        Trim("job_Position")
                    )
                ).filter(
                    department_id=department_id,
                    announcement_role__in=[
                        "team lead",
                        "team member",
                        "hr",
                        "hr_team",
                        "hr team"
                    ]
                )

                admins = admins.none()

            elif audience == "selected":
                try:
                    employee_ids = set(
                        map(int, request.POST.getlist("employee_ids"))
                    )
                    auth_ids = set(
                        map(int, request.POST.getlist("auth_ids"))
                    )
                except (TypeError, ValueError):
                    return JsonResponse(
                        {"ok": False, "message": "Select valid recipients."},
                        status=400,
                    )

                employees = employees.filter(pk__in=employee_ids)
                admins = admins.filter(pk__in=auth_ids)

                if (
                    employees.count() != len(employee_ids)
                    or admins.count() != len(auth_ids)
                ):
                    return JsonResponse(
                        {
                            "ok": False,
                            "message": "A selected recipient is no longer available."
                        },
                        status=400,
                    )

            else:
                return JsonResponse(
                    {"ok": False, "message": "Invalid audience."},
                    status=400,
                )

            employees = list(employees)
            admins = list(admins)

            all_recipients = {
                user.pk: user
                for user in employees + admins
            }

            recipients = list(all_recipients.values())

            if not recipients:
                return JsonResponse(
                    {"ok": False, "message": "Choose at least one recipient."},
                    status=400,
                )

            with transaction.atomic():
                announcement = Announcement.objects.create(
                    title=title,
                    message=message,
                    admin_created_by=request.user,
                    is_admin_announcement=True,
                    is_master_admin_announcement=True
                )

                AnnouncementRecipient.objects.bulk_create([
                    AnnouncementRecipient(
                        announcement=announcement,
                        recipient=user
                    )
                    for user in recipients
                ])

                _master_announcement_notify(announcement)

            return JsonResponse({
                "ok": True,
                "message": "Announcement sent successfully."
            }, status=201)


        try:
            pk = int(request.POST.get("announcement_id", ""))
        except (ValueError, TypeError):
            return JsonResponse({"ok": False, "message": "Invalid announcement ID."}, status=400)
        with transaction.atomic():
            announcement = Announcement.objects.select_for_update().filter(pk=pk, is_active=True).first()
            if announcement is None:
                return JsonResponse({"ok": False, "message": "Announcement no longer exists."}, status=404)
            announcement.title, announcement.message = title, message
            announcement.save(update_fields=["title", "message", "updated_at"])
            _master_announcement_notify(announcement, edited=True)
        return JsonResponse({"ok": True, "message": "Announcement updated successfully."})
    branches = Branch.objects.order_by(
        "-is_head_office", "name"
    )

    branch = request.GET.get("branch", "").strip()

    all_items = Announcement.objects.filter(
        is_active=True
    )

    # Filter by sender's branch

    if branch == "global":

        all_items = all_items.filter(
            is_master_admin_announcement=True
        )

    elif branch == "none":

        all_items = all_items.filter(
            is_master_admin_announcement=False,
            created_by__branch__isnull=True
        )

    elif branch:

        if (
            not branch.isascii()
            or not branch.isdigit()
            or len(branch) > 18
            or not branches.filter(pk=int(branch)).exists()
        ):
            return HttpResponse(
                "Choose a valid branch.",
                status=400
            )

        branch = str(int(branch))

        all_items = all_items.filter(
            is_master_admin_announcement=False,
            created_by__branch_id=int(branch)
        )

    # Announcement source

    source = request.GET.get("source", "master")

    if source not in {"master", "admin", "lead", "hr"}:
        source = "master"

    employee_announcements = all_items.filter(
        is_admin_announcement=False,
        is_master_admin_announcement=False,
    )

    hr_items = employee_announcements.annotate(
        sender_role=Lower(Trim("created_by__job_Position"))
    ).filter(
        sender_role__in=["hr", "hr_team", "hr team"]
    )

    groups = {
        "master": all_items.filter(
            is_master_admin_announcement=True
        ),

        "admin": all_items.filter(
            is_admin_announcement=True,
            is_master_admin_announcement=False
        ),

        "lead": employee_announcements.exclude(
            pk__in=hr_items.values("pk")
        ),

        "hr": hr_items,
    }
    employee_id = request.session.get("user_id")

    def get_unread_count(announcement_group):
        employee_unread = AnnouncementRecipient.objects.filter(
            announcement__in=announcement_group,
            announcement__is_active=True,
            read_at__isnull=True,
            recipient_id=employee_id,
        ).values_list("announcement_id", flat=True) if employee_id else []

        admin_unread = AnnouncementAuthRecipient.objects.filter(
            announcement__in=announcement_group,
            announcement__is_active=True,
            read_at__isnull=True,
            recipient=request.user,
        ).values_list("announcement_id", flat=True) if request.user.is_authenticated else []

        return len(set(employee_unread) | set(admin_unread))


    admin_unread_count = get_unread_count(groups["admin"])
    lead_unread_count = get_unread_count(groups["lead"])
    hr_unread_count = get_unread_count(groups["hr"])
    query = request.GET.get("q", "").strip()[:200]
    items = groups[source]
    if query:
        items = items.filter(Q(title__icontains=query) | Q(message__icontains=query) | Q(created_by__name__icontains=query))
    items = items.select_related(
    "created_by",
    "created_by__branch",
    "admin_created_by"
).prefetch_related(
        Prefetch("recipients", queryset=AnnouncementRecipient.objects.select_related(
    "recipient", "recipient__branch"
).order_by("recipient__name", "pk")),
        Prefetch("auth_recipients", queryset=AnnouncementAuthRecipient.objects.select_related("recipient").order_by("recipient__username", "pk")))
    page = Paginator(items.order_by("-created_at", "-pk"), 15).get_page(request.GET.get("page"))
    data = []
    for item in page:
        auth = item.admin_created_by

        my_receipt = _portal_announcement_receipt(request, item.pk)

        item.current_user_can_mark_seen = my_receipt is not None
        item.current_user_seen = bool(
            my_receipt and my_receipt.read_at is not None
        )

        author = (
            (auth.get_full_name() or auth.username)
            if auth
            else (
                item.created_by.name
                if item.created_by
                else "Not recorded"
            )
        )

        item.sender_label = (
            "Master Admin: "
            if item.is_master_admin_announcement
            else "Admin: "
            if item.is_admin_announcement
            else "HR: "
            if source == "hr"
            else (
                item.created_by.job_Position or "Employee"
                if item.created_by
                else "Unknown sender"
            ) + ": "
        ) + author
        branch_names = {
            row.recipient.branch.name
            if row.recipient.branch_id
            else "Not assigned"
            for row in item.recipients.all()
        }

        if item.auth_recipients.all() or not branch_names:
            branch_names.add("Not assigned")

        if item.is_master_admin_announcement:
            item.branch_label = "Global"

        elif item.created_by and item.created_by.branch_id:
            item.branch_label = item.created_by.branch.name

        else:
            item.branch_label = "Not assigned"

        my_is_seen = item.current_user_seen
        recipients = [{"name": row.recipient.name, "role": row.recipient.job_Position,
            "read_at": timezone.localtime(row.read_at).strftime("%d %b %Y, %I:%M %p") if row.read_at else None} for row in item.recipients.all()]
        recipients += [{"name": row.recipient.get_full_name() or row.recipient.username, "role": "Admin",
            "read_at": timezone.localtime(row.read_at).strftime("%d %b %Y, %I:%M %p") if row.read_at else None} for row in item.auth_recipients.all()]
        item.recipient_total = len(recipients)
        item.seen_total = sum(bool(row["read_at"]) for row in recipients)
        data.append({"id": item.pk, "title": item.title, "message": item.message,
            "sender": item.sender_label,"branch": item.branch_label, "created": timezone.localtime(item.created_at).strftime("%d %b %Y, %I:%M %p"),
            "recipients": recipients, "seen": item.seen_total, "total": item.recipient_total ,"my_is_seen": my_is_seen,"seen_url": reverse("portal_announcement_seen",args=[item.pk]),})
    params = request.GET.copy()
    params.pop("page", None)
    params.pop("source", None)
    return render(request, "master_admin/master_admin_announcements.html", {
        "master_announcements_active": True, "source": source, "query": query,
        "master_count": None,
        "admin_count": admin_unread_count,
        "lead_count": lead_unread_count,
        "page_obj": page,
        "announcement_items": data,
        "employees": employees,
        "departments": Department.objects.order_by("name"),
        "auth_admins": admins,
        "filter_params": params.urlencode(),
        "hr_count": hr_unread_count,
        "branches": branches,
        "branch": branch,
    })




def _portal_announcement_receipt(request, pk):
    employee_id = request.session.get("user_id")

    if employee_id:
        receipt = AnnouncementRecipient.objects.filter(
            announcement_id=pk,
            recipient_id=employee_id,
            announcement__is_active=True,
        ).select_related("announcement").first()

        if receipt:
            return receipt

    if request.user.is_authenticated and request.user.is_active:
        receipt = AnnouncementAuthRecipient.objects.filter(
            announcement_id=pk,
            recipient=request.user,
            announcement__is_active=True,
        ).select_related("announcement").first()

        if receipt:
            return receipt

        # Allow Master Admin to maintain their own NEW / SEEN status
        # for announcements created by Admins and Team Leads too.
        if _master_admin_allowed(request):
            announcement = Announcement.objects.filter(
                pk=pk,
                is_active=True,
            ).first()

            if announcement:
                receipt, created = AnnouncementAuthRecipient.objects.get_or_create(
                    announcement=announcement,
                    recipient=request.user,
                )
                return receipt

    return None


@never_cache
@require_http_methods(["GET"])
def portal_announcement_detail(request, pk):
    # The display is now part of master_admin_announcements.html.
    # Keep the existing URL/function name so saved notifications still open.
    from django.template import engines

    receipt = _portal_announcement_receipt(request, pk)
    if receipt:
        announcement = receipt.announcement
    elif _master_admin_allowed(request):
        announcement = Announcement.objects.filter(pk=pk, is_active=True).first()
    else:
        return HttpResponseForbidden("This announcement is not addressed to you.")
    if announcement is None:
        raise Http404("Announcement no longer available.")

    detail_base = engines["django"].from_string(
        '<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>{% block title %}Announcement{% endblock %}</title>'
        '{% block extra_css %}{% endblock %}</head><body>'
        '{% block content %}{% endblock %}'
        '{% block extra_js %}{% endblock %}</body></html>'
    )
    return render(request, "master_admin/master_admin_announcements.html", {
        "announcement": announcement,
        "can_mark_seen": bool(receipt and receipt.read_at is None),
        "announcement_detail_mode": True,
        "announcement_base_template": detail_base,
    })


def _master_admin_announcement_unread_ids(request):
    announcement_scope = (
        Q(
            announcement__is_admin_announcement=True,
            announcement__is_master_admin_announcement=False,
        )
        | Q(
            announcement__is_admin_announcement=False,
            announcement__is_master_admin_announcement=False,
            announcement__created_by__job_Position__iexact="Team Lead",
        )
    )

    unread_ids = set()
    employee_id = request.session.get("user_id")

    if employee_id:
        unread_ids.update(
            AnnouncementRecipient.objects.filter(
                recipient_id=employee_id,
                announcement__is_active=True,
                read_at__isnull=True,
            ).filter(
                announcement_scope
            ).values_list("announcement_id", flat=True)
        )

    if request.user.is_authenticated and request.user.is_active:
        unread_ids.update(
            AnnouncementAuthRecipient.objects.filter(
                recipient=request.user,
                announcement__is_active=True,
                read_at__isnull=True,
            ).filter(
                announcement_scope
            ).values_list("announcement_id", flat=True)
        )

    return unread_ids

@never_cache
@require_http_methods(["GET"])
def master_admin_announcement_unread_count(request):
    if not _master_admin_allowed(request):
        return JsonResponse(
            {"ok": False, "message": "Master Admin access required."},
            status=403,
        )

    unread_count = len(
        _master_admin_announcement_unread_ids(request)
    )

    return JsonResponse({
        "ok": True,
        "unread_count": unread_count,
    })


@never_cache
@require_POST
def portal_announcement_seen(request, pk):

    # Master Admin: update both possible receipt types.
    if _master_admin_allowed(request):

        employee_id = request.session.get("user_id")

        employee_receipts = AnnouncementRecipient.objects.none()
        if employee_id:
            employee_receipts = AnnouncementRecipient.objects.filter(
                announcement_id=pk,
                recipient_id=employee_id,
                announcement__is_active=True,
            )

        auth_receipts = AnnouncementAuthRecipient.objects.none()
        if request.user.is_authenticated and request.user.is_active:
            auth_receipts = AnnouncementAuthRecipient.objects.filter(
                announcement_id=pk,
                recipient=request.user,
                announcement__is_active=True,
            )

        if not employee_receipts.exists() and not auth_receipts.exists():
            return JsonResponse({
                "ok": False,
                "message": "This announcement is not addressed to you."
            }, status=403)

        now = timezone.now()

        employee_receipts.filter(
            read_at__isnull=True
        ).update(read_at=now)

        auth_receipts.filter(
            read_at__isnull=True
        ).update(read_at=now)

        unread_count = len(
            _master_admin_announcement_unread_ids(request)
        )

        return JsonResponse({
            "ok": True,
            "unread_count": unread_count,
        })

    # Other portals: preserve existing behavior.
    receipt = _portal_announcement_receipt(request, pk)

    if receipt is None:
        return JsonResponse({
            "ok": False,
            "message": "This announcement is not addressed to you."
        }, status=403)

    type(receipt).objects.filter(
        pk=receipt.pk,
        read_at__isnull=True
    ).update(read_at=timezone.now())

    return JsonResponse({"ok": True})

from django.urls import reverse

@never_cache
@require_http_methods(["GET", "POST"])
def admin_announcements(request):
    owner = _admin_notepad_owner(request)
    def source_announcements(source):

        qs = Announcement.objects.filter(
            is_admin_announcement=False,
            is_master_admin_announcement=False,
            is_active=True,
        )

        if source == "hr":
            return qs.annotate(
                sender_role=Lower(
                    Trim("created_by__job_Position")
                )
            ).filter(
                sender_role__in=["hr", "hr_team", "hr team"]
            )

        return qs.filter(
            created_by__job_Position__iexact="Team Lead"
        )

    is_seen_action = (
        request.method == "POST"
        and request.POST.get("action") == "mark_source_announcement_seen"
    )

    # AJAX Seen request should receive JSON, not a login HTML redirect.
    if owner is None:
        if is_seen_action:
            return JsonResponse({
                "ok": False,
                "message": "Your session has expired. Please log in again."
            }, status=401)

        return redirect("login_view")

    if "management_owner" in owner:
        owner_filter = Q(
            management_owner=owner["management_owner"],
            auth_owner__isnull=True
        )
        owner_key = f"management_owner_id:{owner['management_owner'].pk}"
        own_filter = Q(created_by=owner["management_owner"])
        master_key = f"employee:{owner['management_owner'].pk}"
    else:
        owner_filter = Q(
            auth_owner=owner["auth_owner"],
            management_owner__isnull=True
        )
        owner_key = f"auth_owner_id:{owner['auth_owner'].pk}"
        own_filter = Q(admin_created_by=owner["auth_owner"])
        master_key = f"auth:{owner['auth_owner'].pk}"

    if is_seen_action:
        try:
            announcement_id = int(request.POST.get("announcement_id", ""))
        except (TypeError, ValueError):
            return JsonResponse({
                "ok": False,
                "message": "Invalid announcement ID."
            }, status=400)

        source = request.POST.get("source", "")

        if source in {"team_lead", "hr"}:

            announcement = source_announcements(
                source
            ).filter(
                pk=announcement_id
            ).first()
        
            if announcement is None:
                return JsonResponse({
                    "ok": False,
                    "message": "Announcement not found."
                }, status=404)

            owner_field = (
                "management_owner"
                if "management_owner" in owner
                else "auth_owner"
            )
            owner_obj = owner[owner_field]

            event_key = (
                f"feed:announcement:{announcement.pk}:published:"
                f"{owner_field}_id:{owner_obj.pk}"
            )

            notification, created_notification = (
                AdminNotification.objects.get_or_create(
                    event_key=event_key,
                    defaults={
                        f"{owner_field}_id": owner_obj.pk,
                        "kind": "announcement",
                        "title": (
                            "HR announcement"
                            if source == "hr"
                            else "Team Lead announcement"
                        ),
                        "message": announcement.title or "Team Announcement",
                        "url": reverse("admin_announcements"),
                        "is_read": True,
                    },
                )
            )

        elif source == "master_admin":
            announcement = Announcement.objects.filter(
                pk=announcement_id,
                is_master_admin_announcement=True,
                is_active=True,
            ).first()

            if announcement is None:
                return JsonResponse({
                    "ok": False,
                    "message": "Master Admin announcement not found."
                }, status=404)

            key = f"master-announcement:{announcement.pk}:{master_key}"

            notification = AdminNotification.objects.filter(
                owner_filter,
                event_key=key,
                kind="announcement",
            ).first()

            if notification is None:
                return JsonResponse({
                    "ok": False,
                    "message": "Announcement notification not found for this Admin."
                }, status=404)

        else:
            return JsonResponse({
                "ok": False,
                "message": "Invalid announcement source."
            }, status=400)

        changed = not notification.is_read

        if changed:
            notification.is_read = True
            notification.save(update_fields=["is_read"])
        if source in {"team_lead", "hr"}:

            active_lead_ids = source_announcements(
                source
            ).values_list("pk", flat=True)

            active_lead_keys = [
                (
                    f"feed:announcement:{announcement_id}:published:"
                    f"{owner_field}_id:{owner_obj.pk}"
                )
                for announcement_id in active_lead_ids
            ]

            unread = AdminNotification.objects.filter(
                owner_filter,
                kind="announcement",
                is_read=False,
                is_archived=False,
                event_key__in=active_lead_keys,
            ).count()

        else:
            unread = AdminNotification.objects.filter(
                owner_filter,
                kind="announcement",
                is_read=False,
                is_archived=False,
                event_key__startswith="master-announcement:",
            ).count()

        return JsonResponse({
            "ok": True,
            "seen": True,
            "changed": changed,
            "unread_count": unread,
        })

    recipients = MonitoringUser.objects.annotate(
            announcement_role=Lower(Trim("job_Position"))
        ).filter(
            announcement_role__in=[
                "team lead",
                "team member",
                "hr",
                "hr_team",
                "hr team"
            ]
        ).select_related(
            "branch",
            "department"
        ).order_by("name", "pk")

    if request.method == "POST":

        def finish(message, ok=True):

            if request.headers.get(
                "X-Requested-With"
            ) == "XMLHttpRequest":

                return JsonResponse({
                    "ok": ok,
                    "message": message
                }, status=200 if ok else 400)

            if ok:
                messages.success(request, message)
            else:
                messages.error(request, message)

            return redirect("admin_announcements")

        action = request.POST.get("action", "")
        if action == "edit_announcement":
            try:
                pk = int(request.POST.get("announcement_id", ""))
            except (ValueError, TypeError): 
                messages.error(request, "Invalid announcement ID.")
                return redirect("admin_announcements")
            announcement = get_object_or_404(
                Announcement.objects.filter(own_filter, is_admin_announcement=True,
                    is_master_admin_announcement=False, is_active=True), pk=pk
            )
            message = request.POST.get("message", "").strip()

            if not message:
                messages.error(
                    request,
                    "Please enter an announcement message."
                )
                return redirect("admin_announcements")

            announcement.message = message
            announcement.save(update_fields=["message", "updated_at"])
            return finish(
                "Announcement updated successfully."
            )
        if action != "create_announcement":
            messages.error(request, "Invalid announcement action.")
            return redirect("admin_announcements")
        message = request.POST.get("message", "").strip()
        if not message:
            messages.error(request, "Please enter an announcement message.")
            return redirect("admin_announcements")
        send_to = request.POST.get("send_to", "")

        # ALL USERS
        if send_to in {"team", "all"}:
            pass

        # TEAM LEADS ONLY
        elif send_to == "leads":
            recipients = recipients.filter(
                announcement_role="team lead"
            )

        # HR ONLY
        elif send_to == "hr":
            recipients = recipients.filter(
                announcement_role__in=[
                    "hr", "hr_team", "hr team"
                ]
            )

        # DEPARTMENT
        elif send_to == "department":

            try:
                department_id = int(
                    request.POST.get("department_id", "")
                )
            except (ValueError, TypeError):
                messages.error(
                    request, "Select a valid department."
                )
                return redirect("admin_announcements")

            if not Department.objects.filter(
                pk=department_id
            ).exists():
                messages.error(
                    request, "Department not found."
                )
                return redirect("admin_announcements")

            recipients = recipients.filter(
                department_id=department_id
            )

        # SPECIFIC RECIPIENTS
        elif send_to == "selected":

            try:
                ids = {
                    int(value)
                    for value in request.POST.getlist(
                        "recipient_ids"
                    )
                }

            except (ValueError, TypeError):
                messages.error(
                    request, "Select valid recipients."
                )
                return redirect("admin_announcements")

            recipients = recipients.filter(pk__in=ids)

            if not ids or recipients.count() != len(ids):
                messages.error(
                    request, "Select valid recipients."
                )
                return redirect("admin_announcements")

        else:
            messages.error(
                request, "Invalid recipient option."
            )
            return redirect("admin_announcements")

        recipients = list(recipients)
        if not recipients:
            return finish(
                "No eligible recipients found.",
                ok=False
            )

        sender = {"admin_created_by": owner["auth_owner"]} if "auth_owner" in owner else {"created_by": owner["management_owner"]}
        with transaction.atomic():
            announcement = Announcement.objects.create(title="Admin Announcement", message=message,
                is_admin_announcement=True, **sender)
            AnnouncementRecipient.objects.bulk_create([
                AnnouncementRecipient(announcement=announcement, recipient=user) for user in recipients
            ])
        from .notification_signals import queue_announcement_recipient_notifications
        queue_announcement_recipient_notifications(announcement.pk)
        return finish(
            f"Announcement sent successfully to {len(recipients)} recipient(s)."
        )
    branches = Branch.objects.order_by(
        "-is_head_office", "name"
    )

    branch = request.GET.get("branch", "").strip()

    if branch not in {"", "none", "global"}:

        if (
            not branch.isascii()
            or not branch.isdigit()
            or len(branch) > 18
            or not branches.filter(pk=int(branch)).exists()
        ):
            return HttpResponse(
                "Choose a valid branch.",
                status=400
            )

        branch = str(int(branch))


    def filter_branch(qs):

        if branch == "global":
            return qs.none()

        if branch == "none":
            return qs.filter(
                created_by__branch__isnull=True
            )

        if branch:
            return qs.filter(
                created_by__branch_id=int(branch)
            )

        return qs


    own_announcements = filter_branch(
        Announcement.objects.filter(
            own_filter,
            is_admin_announcement=True,
            is_master_admin_announcement=False,
            is_active=True
        )
    ).select_related(
        "created_by",
        "created_by__branch",
        "admin_created_by"
    ).prefetch_related(
        "recipients__recipient"
    ).order_by("-created_at", "-pk")[:50]


    owner_field = (
        "management_owner"
        if "management_owner" in owner
        else "auth_owner"
    )

    owner_obj = owner[owner_field]


    def build_source_feed(source, title):

        qs = source_announcements(source).select_related(
            "created_by",
            "created_by__department",
            "created_by__branch"
        ).order_by("-created_at", "-pk")

        event_keys = []

        for item in qs:

            event_key = (
                f"feed:announcement:{item.pk}:published:"
                f"{owner_field}_id:{owner_obj.pk}"
            )

            event_keys.append(event_key)

            AdminNotification.objects.get_or_create(
                event_key=event_key,
                defaults={
                    f"{owner_field}_id": owner_obj.pk,
                    "kind": "announcement",
                    "title": title,
                    "message": item.title or title,
                    "url": reverse("admin_announcements"),
                    "is_read": False,
                    "is_archived": False,
                },
            )

        notifications = AdminNotification.objects.filter(
            owner_filter,
            kind="announcement",
            is_archived=False,
            event_key__in=event_keys,
        )

        read_keys = set(
            notifications.filter(is_read=True)
            .values_list("event_key", flat=True)
        )

        unread_count = notifications.filter(
            is_read=False
        ).count()

        items = list(filter_branch(qs))

        for item in items:

            key = (
                f"feed:announcement:{item.pk}:published:"
                f"{owner_field}_id:{owner_obj.pk}"
            )

            item.admin_seen = key in read_keys

        return items, unread_count


    lead_announcements, lead_unread_count = build_source_feed(
        "team_lead", "Team Lead announcement"
    )

    hr_announcements, hr_unread_count = build_source_feed(
        "hr", "HR announcement"
    )
    
    master_announcements = list(Announcement.objects.filter(
        is_master_admin_announcement=True, is_active=True,
        recipients__recipient=owner["management_owner"],
    ).distinct().order_by("-created_at", "-pk")[:100]) if "management_owner" in owner else []
    # Auth superadmins are recipients through AnnouncementAuthRecipient rather than custom User rows.
    if "auth_owner" in owner:
        master_announcements = list(Announcement.objects.filter(
            is_master_admin_announcement=True, is_active=True,
            auth_recipients__recipient=owner["auth_owner"],
        ).distinct().order_by("-created_at", "-pk")[:100])
    master_notifications = AdminNotification.objects.filter(owner_filter, kind="announcement", is_archived=False,
        event_key__startswith="master-announcement:")
    master_read = set(master_notifications.filter(is_read=True).values_list("event_key", flat=True))
    master_unread_count = master_notifications.filter(is_read=False).count()
    for item in master_announcements:
        item.admin_seen = f"master-announcement:{item.pk}:{master_key}" in master_read
    if branch not in {"", "global"}:
        master_announcements = []
    response = render(request, "admin_panel/admin_announcements.html", {
        "announcements": own_announcements,
        "team_members": recipients,
        "departments": Department.objects.order_by("name"),
        "lead_announcements": lead_announcements,
        "master_announcements": master_announcements,
        "lead_unread_count": lead_unread_count,
        "master_unread_count": master_unread_count,
        "hr_announcements": hr_announcements,
        "hr_unread_count": hr_unread_count,
        "branches": branches,
        "branch": branch,
    })
    if request.method == "GET" and request.GET.get("format") == "json":
        return JsonResponse({"ok": True, "html": response.content.decode(response.charset)})
    return response


@never_cache
@require_http_methods(["DELETE"])
def admin_announcement_delete(request, pk):
    owner = _admin_notepad_owner(request)

    if owner is None:
        return JsonResponse({
            "ok": False,
            "message": "Please sign in again."
        }, status=403)

    if "management_owner" in owner:
        own_filter = Q(created_by=owner["management_owner"])
    else:
        own_filter = Q(admin_created_by=owner["auth_owner"])

    announcement = Announcement.objects.filter(
        own_filter,
        pk=pk,
        is_admin_announcement=True,
        is_master_admin_announcement=False,
        is_active=True
    ).first()

    if announcement is None:
        return JsonResponse({
            "ok": False,
            "message": "Announcement not found."
        }, status=404)

    announcement.is_active = False
    announcement.save(update_fields=["is_active", "updated_at"])

    return JsonResponse({
        "ok": True,
        "message": "Announcement deleted successfully."
    })



from pathlib import Path
from types import SimpleNamespace
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import transaction
from django.http import JsonResponse, HttpResponseForbidden, Http404, FileResponse
from django.shortcuts import render, redirect
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from .models import AdminKnowledge, Knowledge


def _master_repository_denied(request):
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
    return redirect("master_admin_login") if not request.user.is_authenticated else HttpResponseForbidden("Master Admin access required.")


def _master_repository_model(source):
    if source == "admin":
        return AdminKnowledge
    if source == "team":
        return Knowledge
    raise Http404("Unknown resource type.")


def _master_repository_values(request):
    title = request.POST.get("title", "").strip()
    description = request.POST.get("description", "").strip()
    link = request.POST.get("link", "").strip()
    file = request.FILES.get("file")
    error = ""
    if not title or len(title) > 255:
        error = "Enter a title with a maximum of 255 characters."
    elif link:
        try:
            URLValidator(schemes=["http", "https"])(link)
            if len(link) > 200:
                raise ValidationError("Link is too long.")
        except ValidationError:
            error = "Enter a valid HTTP/HTTPS link with a maximum of 200 characters."
    if file and file.size > 10 * 1024 * 1024:
        error = "The file must be 10 MB or smaller."
    return {"title": title, "description": description, "link": link}, file, error


def _master_repository_card(request, resource, source):
    admin = source == "admin"
    uploader = (resource.auth_owner or resource.management_owner) if admin else resource.user
    own = bool(admin and resource.auth_owner_id == request.user.pk)
    category = "mine" if own else "admin" if admin else "lead" if (resource.user.job_Position or "").strip().lower().replace("_", " ") == "team lead" else "member"
    link = resource.link or ""
    if link:
        try:
            URLValidator(schemes=["http", "https"])(link)
        except ValidationError:
            link = ""
    file = SimpleNamespace(name=resource.file.name,
        url=reverse("master_admin_repository_file", args=[source, resource.pk])) if resource.file else None
    return SimpleNamespace(id=resource.pk, card_key=f"{source}-{resource.pk}",
        title=resource.title, description=resource.description or "", link=link,
        file=file, created_at=resource.created_at, user=uploader,
        owner_username=uploader.username if uploader else "Not recorded",
        source_label="Master Admin" if own else "Admin" if admin else resource.user.job_Position,
        is_admin_resource=admin, can_manage=True, category=category, resource_source=source,
        update_url=reverse("master_admin_repository_update", args=[source, resource.pk]))


@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_repository(request):
    if not _master_admin_allowed(request):
        return _master_repository_denied(request)
    if request.method == "POST":
        values, file, error = _master_repository_values(request)
        if error:
            return JsonResponse({"ok": False, "message": error}, status=400)
        with transaction.atomic():
            resource = AdminKnowledge.objects.create(auth_owner=request.user, file=file, **values)
        return JsonResponse({"ok": True, "message": "Resource published to Team Leads.", "id": resource.pk}, status=201)
    admin_items = AdminKnowledge.objects.select_related("auth_owner", "management_owner")
    team_items = Knowledge.objects.select_related("user", "department")
    cards = [_master_repository_card(request, item, "admin") for item in admin_items]
    cards += [_master_repository_card(request, item, "team") for item in team_items]
    cards.sort(key=lambda item: (item.created_at, item.card_key), reverse=True)
    return render(request, "master_admin/master_admin_repository.html", {
        "master_repository_active": True, "knowledge_items": cards,
        "resource_edit_items": [{"key": item.card_key, "title": item.title,
            "description": item.description, "link": item.link, "url": item.update_url,
            "file_name": Path(item.file.name).name if item.file else ""} for item in cards],
    })


@never_cache
@require_POST
def master_admin_repository_update(request, source, pk):
    if not _master_admin_allowed(request):
        return _master_repository_denied(request)
    model = _master_repository_model(source)
    values, file, error = _master_repository_values(request)
    if error:
        return JsonResponse({"ok": False, "message": error}, status=400)
    remove_file = request.POST.get("remove_file") == "1"
    if remove_file and file:
        return JsonResponse({"ok": False, "message": "Choose either replacement upload or Remove file."}, status=400)
    with transaction.atomic():
        resource = model.objects.select_for_update().filter(pk=pk).first()
        if resource is None:
            return JsonResponse({"ok": False, "message": "Resource no longer exists."}, status=404)
        for name, value in values.items():
            setattr(resource, name, value)
        if file:
            resource.file = file
        elif remove_file:
            resource.file = ""
        # Original owner/department and sharing scope remain unchanged.
        resource.save()
    return JsonResponse({"ok": True, "message": "Resource updated successfully."})


@never_cache
@require_http_methods(["DELETE"])
def master_admin_repository_delete(request, source, pk):
    if not _master_admin_allowed(request):
        return _master_repository_denied(request)
    model = _master_repository_model(source)
    with transaction.atomic():
        resource = model.objects.select_for_update().filter(pk=pk).first()
        if resource is None:
            return JsonResponse({"ok": False, "message": "Resource no longer exists."}, status=404)
        resource.delete()
    return JsonResponse({"ok": True, "message": "Resource deleted successfully."})


@never_cache
@require_http_methods(["GET"])
def master_admin_repository_file(request, source, pk):
    if not _master_admin_allowed(request):
        raise Http404("Resource not found.")
    resource = _master_repository_model(source).objects.filter(pk=pk).first()
    if resource is None or not resource.file:
        raise Http404("File not found.")
    try:
        stream = resource.file.open("rb")
    except (FileNotFoundError, OSError):
        raise Http404("File not found.")
    return FileResponse(stream, as_attachment=True, filename=Path(resource.file.name).name)

# ADD once at END of monitoringapp/views.py. Requires _master_admin_allowed.
from datetime import datetime, timedelta
from urllib.parse import urlsplit
from types import SimpleNamespace
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_time
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from .models import GoogleMeeting, User, Department, TeamLeadNotification, AccountsNotification, AdminNotification


def _master_meet_link(link):
    try:
        parsed = urlsplit(link)
        return bool(len(link) <= 200 and parsed.scheme == "https"
            and parsed.netloc == "meet.google.com" and parsed.path not in {"", "/"})
    except (ValueError, TypeError):
        return False


def _master_meet_denied(request):
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
    return redirect("master_admin_login") if not request.user.is_authenticated else HttpResponseForbidden("Master Admin access required.")


def _master_meet_notify(meeting, edited=False):
    title = ("Meeting updated: " if edited else "Meeting scheduled: ") + meeting.purpose
    message = f"{meeting.purpose}\n{meeting.date:%d %b %Y} at {meeting.time:%I:%M %p}\n{meeting.meeting_link}"
    for user in meeting.participants.all():
        role = (user.job_Position or "").strip().lower().replace("_", " ")
        defaults = {"title": title[:180], "message": message, "kind": "meeting", "is_read": False, "is_archived": False}
        key = f"master-meeting:{meeting.pk}:employee:{user.pk}"
        if role in {"team lead", "team member"}:
            defaults["url"] = reverse("teamlead_google_meet" if role == "team lead" else "teammember_google_meet")
            TeamLeadNotification.objects.update_or_create(event_key=key, defaults={"recipient": user, **defaults})
        elif role in {"hr", "hr team"}:

            _create_hr_notification(
                recipient=user,
                kind="meeting",
                title=title,
                message=message,
                url=reverse("hr_google_meet")
            )
        elif role in {"accounts", "account", "accounts team"}:
            AccountsNotification.objects.update_or_create(event_key=key, defaults={"recipient": user, "actor": None, "url": meeting.meeting_link, **defaults})
        else:
            AdminNotification.objects.update_or_create(event_key=key, defaults={"management_owner": user, "auth_owner": None, "url": meeting.meeting_link, **defaults})
    for user in meeting.auth_participants.all():
        
        AdminNotification.objects.update_or_create(event_key=f"master-meeting:{meeting.pk}:auth:{user.pk}",
            defaults={"management_owner": None, "auth_owner": user, "title": title[:180], "message": message,
                "kind": "meeting", "url": meeting.meeting_link, "is_read": False, "is_archived": False})



@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_google_meet(request):
    if not _master_admin_allowed(request):
        return _master_meet_denied(request)
    eligible = User.objects.select_related("department").order_by("name", "pk")
    auth_users = get_user_model().objects.filter(is_active=True).filter(Q(is_staff=True) | Q(is_superuser=True)).order_by("username", "pk")
    def fail(message, status=400):
        return JsonResponse({"ok": False, "message": message}, status=status)
    if request.method == "POST":
        action = request.POST.get("action", "create_meeting")
        if action not in {"create_meeting", "edit_meeting"}:
            return fail("Invalid meeting action.")
        purpose = request.POST.get("purpose", "").strip()
        if not purpose or len(purpose) > 255:
            return fail("Enter a meeting purpose with a maximum of 255 characters.")
        try:
            date = parse_date(request.POST.get("date", ""))
            time = parse_time(request.POST.get("time", ""))
        except (ValueError, TypeError):
            return fail("Enter a valid date and time.")
        if date is None or time is None or time.tzinfo:
            return fail("Enter a valid date and time.")
        link = request.POST.get("meeting_link", "").strip()
        if not _master_meet_link(link):
            return fail("Enter a valid https://meet.google.com/... meeting link.")
        mode = request.POST.get("participant_type", "all")
        if mode == "all":
            employees, admins = list(eligible), list(auth_users)
        elif mode == "leads":
            employees, admins = list(eligible.filter(job_Position__iexact="Team Lead")), []
        elif mode == "hr":

            employees = list(
                eligible.annotate(
                    meeting_role=Lower(Trim("job_Position"))
                ).filter(
                    meeting_role__in=[
                        "hr",
                        "hr_team",
                        "hr team"
                    ]
                )
            )

            admins = []
        elif mode == "department":
            try:
                department = int(request.POST.get("department_id", ""))
            except (TypeError, ValueError):
                return fail("Choose a valid department.")
            if not Department.objects.filter(pk=department).exists():
                return fail("Choose a valid department.")
            department_people = eligible.filter(
                department_id=department
                ).filter(
                    Q(job_Position__iexact="Team Lead")
                    | Q(job_Position__iexact="Team Member")
                )

            employees, admins = list(department_people), []
        elif mode == "selected":
            try:
                tokens = set(map(int, request.POST.getlist("participants")))
            except (TypeError, ValueError):
                return fail("Choose valid participants.")
            # Positive IDs refer to employee User; negative tokens refer to Django auth admins.
            employee_ids = {value for value in tokens if value > 0}
            auth_ids = {-value for value in tokens if value < 0}
            employees, admins = list(eligible.filter(pk__in=employee_ids)), list(auth_users.filter(pk__in=auth_ids))
            if 0 in tokens or len(employees) != len(employee_ids) or len(admins) != len(auth_ids):
                return fail("A selected participant is no longer available.")
        else:
            return fail("Invalid participant selection.")
        if not employees and not admins:
            return fail("Choose at least one participant.")
        scheduled = timezone.make_aware(datetime.combine(date, time), timezone.get_current_timezone())
        if action == "create_meeting" and scheduled <= timezone.now():
            return fail("Choose a future meeting date and time.")
        with transaction.atomic():
            if action == "edit_meeting":
                try:
                    pk = int(request.POST.get("meeting_id", ""))
                except (TypeError, ValueError):
                    return fail("Invalid meeting ID.")
                meeting = GoogleMeeting.objects.select_for_update().filter(pk=pk).first()
                if meeting is None:
                    return fail("Meeting no longer exists.", 404)
                if meeting.meeting_status == "ended":
                    return fail("An ended meeting cannot be edited.")
                if (meeting.date != date or meeting.time != time) and scheduled <= timezone.now():
                    return fail("Choose a future time when rescheduling.")
            else:
                meeting = GoogleMeeting(admin_created_by=request.user, is_admin_meeting=True, is_master_admin_meeting=True)
            # Preserve the original meeting's creator when moderating it.
            meeting.purpose, meeting.date, meeting.time, meeting.meeting_link = purpose, date, time, link
            meeting.save()
            meeting.participants.set(employees)
            meeting.auth_participants.set(admins)
            prefix = f"master-meeting:{meeting.pk}:"
            keys = {f"{prefix}employee:{u.pk}" for u in employees} | {f"{prefix}auth:{u.pk}" for u in admins}
            for model in [TeamLeadNotification, AccountsNotification, AdminNotification]:
                model.objects.filter(event_key__startswith=prefix).exclude(event_key__in=keys).update(is_archived=True)
            _master_meet_notify(meeting, edited=action == "edit_meeting")
            _queue_google_meet_windows_push(
                meeting.pk,
                edited=(action == "edit_meeting"),
            )
        return JsonResponse({"ok": True, "message": "Meeting updated successfully." if action == "edit_meeting" else "Meeting scheduled successfully.", "id": meeting.pk}, status=200 if action == "edit_meeting" else 201)
    meetings = list(GoogleMeeting.objects.select_related("created_by", "admin_created_by").prefetch_related("participants", "auth_participants"))
    now = timezone.now()
    def priority(meeting):
        start = meeting.scheduled_datetime
        if start + timedelta(hours=1) <= now:
            return (2, -start.timestamp(), -meeting.pk)
        return (0 if start <= now else 1, start.timestamp(), -meeting.pk)
    meetings.sort(key=priority)
    for meeting in meetings:
        employees, admins = list(meeting.participants.all()), list(meeting.auth_participants.all())
        meeting.participant_ids = ",".join([str(u.pk) for u in employees] + [str(-u.pk) for u in admins])
        meeting.participant_names = ", ".join([u.name for u in employees] + [(u.get_full_name() or u.username) + " (Admin)" for u in admins])
        meeting.participant_total = len(employees) + len(admins)
    people = list(eligible) + [SimpleNamespace(pk=-u.pk, id=-u.pk, name=(u.get_full_name() or u.username) + " (Admin)", department=None, job_Position="Admin", designation="Admin") for u in auth_users]
    return render(request, "master_admin/master_admin_google_meet.html", {
        "master_meet_active": True, "meetings": meetings, "team_members": people,
        "departments": Department.objects.order_by("name"),
    })


@never_cache
@require_http_methods(["DELETE"])
def master_admin_google_meet_delete(request, pk):
    if not _master_admin_allowed(request):
        return _master_meet_denied(request)
    with transaction.atomic():
        meeting = GoogleMeeting.objects.select_for_update().filter(pk=pk).first()
        if meeting is None:
            return JsonResponse({"ok": False, "message": "Meeting no longer exists."}, status=404)
        prefix = f"master-meeting:{meeting.pk}:"
        for model in [TeamLeadNotification, AccountsNotification, AdminNotification]:
            model.objects.filter(event_key__startswith=prefix).update(is_archived=True)
        meeting.delete()
    return JsonResponse({"ok": True, "message": "Meeting removed from the portal."})



@never_cache
@require_http_methods(["GET", "POST"])
def admin_google_meet(request):
    owner = _admin_notepad_owner(request)
    if owner is None:
        return redirect("login_view")

    eligible = User.objects.filter(
        status__iexact="active"
    ).select_related(
        "department",
        "branch"
    ).order_by("name", "pk")

    auth_users = get_user_model().objects.filter(
        is_active=True
    ).filter(
        Q(is_staff=True) | Q(is_superuser=True)
    ).order_by("username", "pk")

    meetings = GoogleMeeting.objects.select_related(
        "created_by",
        "admin_created_by"
    )

    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    def fail(message):
        if is_ajax:
            return JsonResponse({"ok": False, "message": message}, status=400)
        messages.error(request, message)
        return redirect("admin_google_meet")

    if request.method == "POST":
        action = request.POST.get("action", "create_meeting")
        if action not in {"create_meeting", "edit_meeting"}:
            return fail("Invalid meeting action.")
        purpose = request.POST.get("purpose", "").strip()
        if not purpose or len(purpose) > 255:
            return fail("Enter a meeting purpose with a maximum of 255 characters.")
        try:
            meeting_date = parse_date(request.POST.get("date", ""))
            meeting_time = parse_time(request.POST.get("time", ""))
        except (ValueError, TypeError):
            return fail("Enter a valid meeting date and time.")
        if meeting_date is None or meeting_time is None or meeting_time.tzinfo:
            return fail("Enter a valid meeting date and time.")
        link = request.POST.get("meeting_link", "").strip()
        try:
            parsed_link = urlsplit(link)
            valid_link = (
                parsed_link.scheme == "https"
                and parsed_link.netloc == "meet.google.com"
                and parsed_link.path not in {"", "/"}
                and len(link) <= 200
            )
        except ValueError:
            valid_link = False
        if not valid_link:
            return fail("Enter a valid https://meet.google.com/... meeting link.")
        
        mode = request.POST.get("participant_type", "")

        # ALL USERS
        if mode == "all":

            participants = list(eligible)
            admins = list(auth_users)

        # TEAM LEADS ONLY
        elif mode == "leads":

            participants = list(
                eligible.filter(
                    job_Position__iexact="Team Lead"
                )
            )

            admins = []

        # HR ONLY
        elif mode == "hr":

            participants = list(
                eligible.annotate(
                    meeting_role=Lower(Trim("job_Position"))
                ).filter(
                    meeting_role__in=[
                        "hr",
                        "hr_team",
                        "hr team"
                    ]
                )
            )

            admins = []

        # DEPARTMENT WISE
        elif mode == "department":

            try:
                department_id = int(
                    request.POST.get("department_id", "")
                )

            except (ValueError, TypeError):
                return fail("Choose a valid department.")

            if not Department.objects.filter(
                pk=department_id
            ).exists():
                return fail("Choose a valid department.")

            participants = list(
                eligible.filter(
                    department_id=department_id
                ).filter(
                    Q(job_Position__iexact="Team Lead")
                    | Q(job_Position__iexact="Team Member")
                )
            )

            admins = []

        # SELECTED PARTICIPANTS
        elif mode == "selected":

            try:
                tokens = set(
                    map(
                        int,
                        request.POST.getlist("participants")
                    )
                )

            except (ValueError, TypeError):
                return fail("Choose valid participants.")

            employee_ids = {
                value for value in tokens if value > 0
            }

            auth_ids = {
                -value for value in tokens if value < 0
            }

            participants = list(
                eligible.filter(pk__in=employee_ids)
            )

            admins = list(
                auth_users.filter(pk__in=auth_ids)
            )

            if (
                0 in tokens
                or len(participants) != len(employee_ids)
                or len(admins) != len(auth_ids)
            ):
                return fail(
                    "A selected participant is unavailable."
                )

        else:
            return fail("Invalid participant selection.")

        if not participants and not admins:
            return fail("Select at least one participant.")
        scheduled = timezone.make_aware(
            datetime.combine(meeting_date, meeting_time),
            timezone.get_current_timezone(),
        )
        if action == "create_meeting" and scheduled <= timezone.now():
            return fail("Choose a future meeting date and time.")
        with transaction.atomic():
            if action == "edit_meeting":
                try:
                    meeting_id = int(request.POST.get("meeting_id", ""))
                except (ValueError, TypeError):
                    return fail("Invalid meeting ID.")
                meeting = meetings.select_for_update().filter(
                    pk=meeting_id,
                    is_admin_meeting=True,
                    is_master_admin_meeting=False
                ).first()                
                if meeting is None:
                    return fail("Meeting no longer exists.")
                if meeting.is_master_admin_meeting:
                    return fail("This meeting is managed in the Master Admin portal.")
                if meeting.meeting_status == "ended":
                    return fail("An ended meeting cannot be edited.")
                if (meeting.date != meeting_date or meeting.time != meeting_time) and scheduled <= timezone.now():
                    return fail("Choose a future time when rescheduling a meeting.")
            else:
                sender = (
                    {"admin_created_by": owner["auth_owner"]}
                    if "auth_owner" in owner
                    else {"created_by": owner["management_owner"]}
                )
                meeting = GoogleMeeting(is_admin_meeting=True, **sender)
            meeting.purpose = purpose
            meeting.date = meeting_date
            meeting.time = meeting_time
            meeting.meeting_link = link
            meeting.save()

            meeting.participants.set(participants)

            meeting.auth_participants.set(admins)

            prefix = f"master-meeting:{meeting.pk}:"

            keys = {
                f"{prefix}employee:{u.pk}"
                for u in participants
            } | {
                f"{prefix}auth:{u.pk}"
                for u in admins
            }

            for model in [
                TeamLeadNotification,
                AccountsNotification,
                AdminNotification
            ]:
                model.objects.filter(
                    event_key__startswith=prefix
                ).exclude(
                    event_key__in=keys
                ).update(is_archived=True)

            _master_meet_notify(
                meeting,
                edited=(action == "edit_meeting")
            )

            _queue_google_meet_windows_push(
                meeting.pk,
                edited=(action == "edit_meeting")
            )


            
        message = "Meeting updated successfully." if action == "edit_meeting" else "Meeting scheduled successfully."
        if is_ajax:
            return JsonResponse({"ok": True, "message": message, "id": meeting.pk}, status=200 if action == "edit_meeting" else 201)
        messages.success(request, message)
        return redirect("admin_google_meet")

    now = timezone.now()

    meeting_list = list(
        meetings.prefetch_related(
            "participants",
            "auth_participants"
        )
    )

    def priority(meeting):

        start = meeting.scheduled_datetime

        if start + timedelta(hours=1) <= now:
            return (2, -start.timestamp(), -meeting.pk)

        return (
            0 if start <= now else 1,
            start.timestamp(),
            -meeting.pk
        )

    meeting_list.sort(key=priority)

    for meeting in meeting_list:

        employees = list(meeting.participants.all())
        admins = list(meeting.auth_participants.all())

        meeting.participant_ids = ",".join(
            [str(u.pk) for u in employees]
            + [str(-u.pk) for u in admins]
        )

        meeting.participant_names = ", ".join(
            [u.name for u in employees]
            + [
                (u.get_full_name() or u.username) + " (Admin)"
                for u in admins
            ]
        )

        meeting.participant_total = (
            len(employees) + len(admins)
        )

        meeting.admin_can_edit = (
            meeting.is_admin_meeting
            and not meeting.is_master_admin_meeting
        )

    people = list(eligible) + [

        SimpleNamespace(
            pk=-u.pk,
            id=-u.pk,
            name=(u.get_full_name() or u.username) + " (Admin)",
            department=None,
            branch=None,
            job_Position="Admin",
            designation="Admin"
        )

        for u in auth_users

    ]

    response = render(
        request,
        "admin_panel/admin_google_meet.html",
        {
            "meetings": meeting_list,
            "team_members": people,
            "departments": Department.objects.order_by("name"),
        }
    )    

    if request.GET.get("format") == "json":
        return JsonResponse({"ok": True, "html": response.content.decode(response.charset)})
    return response

@never_cache
@require_POST
def accounts_notification_action(request, pk):
    from django.http import JsonResponse
    from django.urls import reverse
    from .models import AccountsNotification

    current_user = _accounts_user(request)
    if current_user is None:
        return JsonResponse({
            "ok": False,
            "message": "Accounts access required.",
        }, status=403 if request.session.get("user_id") else 401)

    item = AccountsNotification.objects.filter(
        pk=pk,
        recipient=current_user,
    ).first()

    if item is None:
        return JsonResponse({
            "ok": False,
            "message": "Notification not found.",
        }, status=404)

    action = request.POST.get("action", "")
    target_url = ""

    if action in {"read", "open"}:
        item.is_read = True
        item.save(update_fields=["is_read"])

        if action == "open":
            routes = {
                "income": "accounts_income",
                "expense": "accounts_expenses",
                "sale": "accounts_sales",
                "payment": "accounts_sales",
                "reminder": "accounts_reminders",
                "note": "accounts_notepad",
            }
            target_url = reverse(routes.get(item.kind, "accounts_notifications"))
            if item.kind == "announcement":
                import re
                match = re.fullmatch(r"/portal/announcements/(\d+)/", item.url or "")
                if match:
                    target_url = reverse("portal_announcement_detail", args=[int(match.group(1))])
            elif item.kind == "meeting":
                from urllib.parse import urlsplit
                try:
                    parsed = urlsplit(item.url or "")
                    if parsed.scheme == "https" and parsed.netloc == "meet.google.com" and parsed.path not in {"", "/"}:
                        target_url = item.url
                except ValueError:
                    pass

    elif action == "unread":
        item.is_read = False
        item.save(update_fields=["is_read"])

    elif action == "archive":
        item.is_archived = True
        item.save(update_fields=["is_archived"])

    elif action == "restore":
        item.is_archived = False
        item.save(update_fields=["is_archived"])

    else:
        return JsonResponse({
            "ok": False,
            "message": "Invalid notification action.",
        }, status=400)

    unread_count = AccountsNotification.objects.filter(
        recipient=current_user,
        is_archived=False,
        is_read=False,
    ).count()

    return JsonResponse({
        "ok": True,
        "message": {
            "read": "Marked as read.",
            "open": "Notification opened.",
            "unread": "Marked as unread.",
            "archive": "Notification archived.",
            "restore": "Notification restored to inbox.",
        }[action],
        "unread_count": unread_count,
        "url": target_url,
    })




@never_cache
@require_GET
def master_admin_notifications(request):
    from django.core.paginator import Paginator
    from django.db.models import Count, Q
    from django.http import JsonResponse
    from django.urls import reverse
    from .models import AdminNotification
    if not _master_admin_allowed(request):
        if request.GET.get("format") == "json":
            return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
        return redirect("master_admin_login")
    _process_admin_reminders({"auth_owner": request.user})
    owned = AdminNotification.objects.filter(auth_owner=request.user).exclude(kind__in=["chat", "message", "group_chat"])
    totals = owned.aggregate(
        inbox=Count("pk", filter=Q(is_archived=False)),
        unread=Count("pk", filter=Q(is_read=False, is_archived=False)),
        archived=Count("pk", filter=Q(is_archived=True)),
    )
    folder_counts = {
        "all": totals["inbox"],
        "unread": totals["unread"],
        "archived": totals["archived"],
    }
    unread = totals["unread"]
    latest_notice = owned.filter(is_archived=False).order_by("-pk").values("pk", "title").first()
    latest_meta = {"latest_id": latest_notice["pk"] if latest_notice else 0, "latest_title": latest_notice["title"] if latest_notice else ""}
    if request.GET.get("counts") == "1":
        return JsonResponse({"ok": True, "unread_count": unread, "folder_counts": folder_counts, **latest_meta})
    tab = request.GET.get("tab", "all")
    if tab not in {"all", "unread", "archived"}:
        tab = "all"
    items = owned.filter(is_archived=tab == "archived")
    if tab == "unread":
        items = items.filter(is_read=False)
    query = request.GET.get("q", "").strip()[:200]
    if query:
        items = items.filter(Q(title__icontains=query) | Q(message__icontains=query))
    kind = request.GET.get("kind", "").strip()[:40]
    if kind:
        items = items.filter(kind=kind)
    page = Paginator(items.order_by("-created_at", "-pk"), 20).get_page(request.GET.get("page"))
    if request.GET.get("format") == "json":
        return JsonResponse({"ok": True, "unread_count": unread, "folder_counts": folder_counts, "page": page.number,
            "pages": page.paginator.num_pages, "total": page.paginator.count,
            **latest_meta, "items": [{"id": n.pk, "title": n.title, "message": n.message, "kind": n.kind,
                "created_at": timezone.localtime(n.created_at).strftime("%d %b %Y, %I:%M %p"),
                "is_read": n.is_read, "is_archived": n.is_archived,
                "url": n.url if n.url.startswith("/") and not n.url.startswith("//") and "\\" not in n.url else "",
                "action_url": reverse("master_admin_notification_action", args=[n.pk])} for n in page]})
    return render(request, "master_admin/master_admin_notifications.html", {"master_notifications_active": True})



def _master_notice_messages(request):
    from django.contrib import messages as message_api
    storage = message_api.get_messages(request)
    was_used = storage.used
    values = list(storage)
    storage.used = was_used
    return values


def _master_operation_notice(view, kind, route, label):
    from functools import wraps
    import json
    import logging

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.method not in {"POST", "DELETE"} or not _master_admin_allowed(request):
            return view(request, *args, **kwargs)
        old_messages = {id(message) for message in _master_notice_messages(request)}
        previous_status = None
        if view.__name__ == "master_admin_edit_user":
            from .models import User as Employee
            previous_status = Employee.objects.filter(pk=request.POST.get("id") or None).values_list("status", flat=True).first() if str(request.POST.get("id", "")).isdigit() else None
        response = view(request, *args, **kwargs)
        data = None
        if "application/json" in response.get("Content-Type", ""):
            try:
                data = json.loads(response.content)
            except (ValueError, TypeError, UnicodeDecodeError):
                return response
            succeeded = response.status_code < 300 and data.get("ok") is True
            message = str(data.get("message") or label + " updated successfully.")
        elif response.status_code in {302, 303}:
            fresh = [m for m in _master_notice_messages(request) if id(m) not in old_messages]
            success = [m for m in fresh if m.level == 25]
            succeeded = bool(success) and not any(m.level >= 40 for m in fresh)
            message = str(success[-1]) if success else ""
        else:
            succeeded = False
            message = ""
        if not succeeded:
            return response
        from django.db import transaction
        from django.urls import reverse
        from .models import AdminNotification
        detail = message
        # Include the account status selected in User Management, rather than presence/idle status.
        status = request.POST.get("edit_status", request.POST.get("status", "")).strip()
        name = request.POST.get("edit_name", request.POST.get("name", "")).strip()
        if kind == "user":
            if name:
                detail += "\nUser: " + name[:150]
            if status:
                detail += "\nAccount status: " + status[:40]
                if previous_status is not None and str(previous_status) != status:
                    detail += " (previously " + str(previous_status)[:40] + ")"
        actor = request.user
        # Existing recipient notifications remain untouched. This is the acting Master's inbox entry.
        try:
            with transaction.atomic():
                AdminNotification.objects.create(auth_owner=actor, kind=kind, title=message[:180], message=detail, url=reverse(route))
            if data is not None:
                data["unread_count"] = AdminNotification.objects.filter(auth_owner=actor, is_read=False, is_archived=False).exclude(kind__in=["chat", "message", "group_chat"]).count()
                data["notification_saved"] = True
        except Exception:
            logging.getLogger(__name__).exception("Master Admin operation succeeded but its notification could not be saved")
            if data is not None:
                data["notification_saved"] = False
        if data is not None:
            response.content = json.dumps(data)
        return response
    wrapped._master_operation_notice = True
    return wrapped


# Only successful mutation views are registered. GETs, validation failures, Chat,
# notification read/archive actions, and passive activity heartbeats never create entries.
_MASTER_NOTICE_VIEWS = {
    "master_admin_usermanagement": ("user", "master_admin_usermanagement", "User"),
    "master_admin_edit_user": ("user", "master_admin_usermanagement", "User"),
    "master_admin_delete_user": ("user", "master_admin_usermanagement", "User"),
    "master_admin_departments": ("department", "master_admin_departments", "Department"),
    "master_admin_accounts_income": ("income", "master_admin_accounts_income", "Income"),
    "master_admin_accounts_income_edit": ("income", "master_admin_accounts_income", "Income"),
    "master_admin_accounts_income_delete": ("income", "master_admin_accounts_income", "Income"),
    "master_admin_accounts_expenses": ("expense", "master_admin_accounts_expenses", "Expense"),
    "master_admin_accounts_expense_edit": ("expense", "master_admin_accounts_expenses", "Expense"),
    "master_admin_accounts_expense_delete": ("expense", "master_admin_accounts_expenses", "Expense"),
    "master_admin_accounts_sales": ("sale", "master_admin_accounts_sales", "Sale"),
    "master_admin_accounts_sale_edit": ("sale", "master_admin_accounts_sales", "Sale"),
    "master_admin_accounts_sale_delete": ("sale", "master_admin_accounts_sales", "Sale"),
    "master_admin_accounts_sale_payments": ("sale", "master_admin_accounts_sales", "Sale payment"),
    "master_admin_tasks": ("task", "master_admin_tasks", "Task"),
    "master_admin_task_update": ("task", "master_admin_tasks", "Task"),
    "master_admin_task_delete": ("task", "master_admin_tasks", "Task"),
    "master_admin_projects": ("project", "master_admin_projects", "Project"),
    "master_admin_project_update": ("project", "master_admin_projects", "Project"),
    "master_admin_project_delete": ("project", "master_admin_projects", "Project"),
    "master_admin_announcements": ("announcement", "master_admin_announcements", "Announcement"),
    "master_admin_repository": ("resource", "master_admin_repository", "Resource"),
    "master_admin_repository_update": ("resource", "master_admin_repository", "Resource"),
    "master_admin_repository_delete": ("resource", "master_admin_repository", "Resource"),
    "master_admin_google_meet": ("meeting", "master_admin_google_meet", "Meeting"),
    "master_admin_google_meet_delete": ("meeting", "master_admin_google_meet", "Meeting"),
    "master_admin_reminders": ("reminder", "master_admin_reminders", "Reminder"),
}


def _master_report_notice(sender, instance, created=None, **kwargs):
    # Report submissions happen on Team Lead/Member pages, so cover them at the model event.
    if kwargs.get("raw"):
        return
    from django.contrib.auth import get_user_model
    from django.db import transaction
    from django.urls import reverse
    from uuid import uuid4
    import logging
    from .models import AdminNotification
    action = "deleted" if created is None else "submitted" if created else "updated"
    try:
        who = getattr(instance.user, "name", "") or "Employee"
    except Exception:
        who = "Employee"
    title = f"{sender._meta.verbose_name.title()} {action}"
    message = f"{who}: report #{instance.pk} {action}."
    key = "master-report:" + uuid4().hex
    def publish():
        try:
            for account_id in get_user_model().objects.filter(is_active=True, is_superuser=True).values_list("pk", flat=True):
                AdminNotification.objects.get_or_create(event_key=f"{key}:{account_id}", defaults={"auth_owner_id": account_id, "kind": "report", "title": title[:180], "message": message, "url": reverse("master_admin_reports")})
        except Exception:
            logging.getLogger(__name__).exception("Unable to deliver Master Admin report notification")
    transaction.on_commit(publish)


from django.db.models.signals import post_save as _master_notice_post_save, post_delete as _master_notice_post_delete
from .models import MorningReport as _MasterMorningReport, EveningReport as _MasterEveningReport
for _notice_report_model in (_MasterMorningReport, _MasterEveningReport):
    _notice_key = _notice_report_model._meta.label_lower
    _master_notice_post_save.connect(_master_report_notice, sender=_notice_report_model, dispatch_uid="master-notice-save:" + _notice_key, weak=False)
    _master_notice_post_delete.connect(_master_report_notice, sender=_notice_report_model, dispatch_uid="master-notice-delete:" + _notice_key, weak=False)


@never_cache
@require_POST
def master_admin_notification_action(request, pk):
    from django.http import JsonResponse
    from .models import AdminNotification
    if not _master_admin_allowed(request):
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
    owned = AdminNotification.objects.filter(auth_owner=request.user)
    actions = {"read": {"is_read": True}, "unread": {"is_read": False},
               "archive": {"is_archived": True}, "restore": {"is_archived": False}}
    action = request.POST.get("action")
    if action == "read_all":
        owned.filter(is_archived=False, is_read=False).update(is_read=True)
    elif action not in actions:
        return JsonResponse({"ok": False, "message": "Invalid action."}, status=400)
    elif not owned.filter(pk=pk).update(**actions[action]):
        return JsonResponse({"ok": False, "message": "Notification not found."}, status=404)
    return JsonResponse({"ok": True, "message": "Notifications updated.",
        "unread_count": owned.filter(is_archived=False, is_read=False).count()})


# Append to monitoringapp/views.py. Keep existing reminder helpers and Admin view.
@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_reminders(request):
    import calendar
    from datetime import date, datetime, time
    from django.db import transaction
    from django.http import JsonResponse
    from django.utils import timezone
    from .models import AdminReminder, AdminNotification
    owner = {"auth_owner": request.user} if _master_admin_allowed(request) else None
    ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    if owner is None:
        if ajax or request.GET.get("format") == "json":
            return JsonResponse({"ok": False, "message": "Admin access required."}, status=403)
        return redirect("master_admin_login")
    reminders = AdminReminder.objects.filter(**owner)

    def failure(message, status=400):
        if ajax:
            return JsonResponse({"ok": False, "message": message}, status=status)
        messages.error(request, message)
        return redirect("master_admin_reminders")

    def success(message, reminder=None, deleted_id=None):
        if ajax:
            return JsonResponse({"ok": True, "message": message, "id": reminder.pk if reminder else deleted_id,
                                 "item": _admin_reminder_item(reminder) if reminder else None,
                                 "is_completed": reminder.is_completed if reminder else None,
                                 "unread_count": AdminNotification.objects.filter(**owner, is_read=False, is_archived=False).count()})
        messages.success(request, message)
        return redirect("master_admin_reminders")

    if request.method == "POST":
        action = request.POST.get("action", "")
        if action not in {"create", "update", "delete", "complete", "reopen"}:
            return failure("Invalid reminder action.")
        with transaction.atomic():
            reminder = None
            if action != "create":
                try:
                    reminder_id = int(request.POST.get("reminder_id", ""))
                except (TypeError, ValueError):
                    return failure("Invalid reminder ID.")
                reminder = reminders.select_for_update().filter(pk=reminder_id).first()
                if reminder is None:
                    return failure("Reminder not found.", 404)
            if action in {"complete", "reopen"}:
                reminder.is_completed = action == "complete"
                reminder.save(update_fields=["is_completed", "updated_at"])
                if reminder.notification_id and reminder.is_completed:
                    AdminNotification.objects.filter(pk=reminder.notification_id, **owner).update(is_read=True)
                # Reopening keeps an already-delivered alert delivered; reschedule to get a new alert.
                return success("Reminder completed." if reminder.is_completed else "Reminder reopened.", reminder)
            title = request.POST.get("title", "").strip()
            description = request.POST.get("description", "").strip()
            event_at = _admin_reminder_time(request.POST.get("event_at"))
            remind_at = _admin_reminder_time(request.POST.get("remind_at"))
            if not title or len(title) > 180:
                return failure("Enter a title with a maximum of 180 characters.")
            if event_at is None or remind_at is None:
                return failure("Enter valid event and reminder dates and times.")
            if remind_at > event_at:
                return failure("Reminder must be on or before the event.")
            changed = reminder is None or reminder.event_at != event_at or reminder.remind_at != remind_at
            if changed and remind_at <= timezone.now():
                return failure("Choose a future reminder time.")
            if reminder is None:
                reminder = AdminReminder(**owner)
            elif changed:
                if reminder.notification_id:
                    AdminNotification.objects.filter(pk=reminder.notification_id, **owner).update(is_archived=True)
                reminder.schedule_version += 1
            if changed:
                reminder.notified_at = None
                reminder.notification = None
                reminder.is_completed = False
            reminder.title, reminder.description = title, description
            reminder.event_at, reminder.remind_at = event_at, remind_at
            reminder.save()
            return success("Reminder created." if action == "create" else "Reminder updated.", reminder)

    _process_admin_reminders(owner)
    today = timezone.localdate()
    try:
        selected = date.fromisoformat(request.GET.get("month", today.strftime("%Y-%m")) + "-01")
        next_month = selected.replace(year=selected.year + 1, month=1) if selected.month == 12 else selected.replace(month=selected.month + 1)
    except (TypeError, ValueError, OverflowError):
        selected = today.replace(day=1)
        next_month = selected.replace(year=selected.year + 1, month=1) if selected.month == 12 else selected.replace(month=selected.month + 1)
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(selected, time.min), tz)
    end = timezone.make_aware(datetime.combine(next_month, time.min), tz)
    monthly = reminders.filter(event_at__gte=start, event_at__lt=end).order_by("event_at", "id")
    context = {"master_reminders_active": True, "selected_month": selected.strftime("%Y-%m"), "month_label": selected.strftime("%B %Y"),
               "calendar_weeks": calendar.Calendar(firstweekday=0).monthdayscalendar(selected.year, selected.month),
               "calendar_items": [_admin_reminder_item(r) for r in monthly], "today": today.isoformat(), "reminders": monthly}
    if request.GET.get("format") == "json":
        return JsonResponse({"ok": True, "items": context["calendar_items"], "selected_month": context["selected_month"],
                             "month_label": context["month_label"], "calendar_weeks": context["calendar_weeks"], "today": context["today"]})
    return render(request, "master_admin/master_admin_reminders.html", context)


@never_cache
@require_http_methods(["DELETE"])
def master_admin_reminder_delete(request, pk):
    from .models import AdminReminder, AdminNotification
    if not _master_admin_allowed(request):
        return JsonResponse({"ok": False, "message": "Admin access required."}, status=403)
    owner = {"auth_owner": request.user}
    with transaction.atomic():
        reminder = AdminReminder.objects.select_for_update().filter(pk=pk, **owner).first()
        if reminder is None:
            return JsonResponse({"ok": False, "message": "Reminder not found."}, status=404)
        if reminder.notification_id:
            AdminNotification.objects.filter(pk=reminder.notification_id, **owner).update(is_archived=True)
        reminder.delete()
    return JsonResponse({
        "ok": True,
        "message": "Reminder deleted.",
        "id": pk,
        "item": None,
        "unread_count": AdminNotification.objects.filter(**owner, is_read=False, is_archived=False).count(),
    })

# Append these NEW functions to monitoringapp/views.py. Keep Admin/Team Lead views.
@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_notepad(request):
    from django.core.paginator import Paginator
    from django.db.models import Q
    from django.http import JsonResponse
    from django.shortcuts import render, redirect
    from django.urls import reverse
    from django.utils import timezone
    from .models import AdminNotepad, AdminNotification
    ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    if not _master_admin_allowed(request):
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403) if ajax else redirect("master_admin_login")
    owned = AdminNotepad.objects.filter(auth_owner=request.user)
    title, content, error = "", "", ""
    if request.method == "POST":
        title = request.POST.get("title", "").strip() or "Untitled"
        content = request.POST.get("content", "")
        selected_id = request.POST.get("note_id")
        note = None
        if selected_id:
            try:
                note = owned.filter(pk=int(selected_id)).first()
            except (TypeError, ValueError, OverflowError):
                return JsonResponse({"ok": False, "message": "Invalid note ID."}, status=400)
            if note is None:
                return JsonResponse({"ok": False, "message": "Note not found."}, status=404)
        if len(title) > 255:
            error = "Title must be 255 characters or fewer."
        elif not content.strip():
            error = "Write some content before saving."
        if error and ajax:
            return JsonResponse({"ok": False, "message": error}, status=400)
        if not error:
            updated = note is not None
            if note is None:
                note = AdminNotepad(auth_owner=request.user)
            note.title, note.content = title, content
            note.save()
            message = "Note updated successfully." if updated else "Note created successfully."
            _create_admin_notification({"auth_owner": request.user}, kind="note", title=message,
                message="Your personal notepad was updated.", url=reverse("master_admin_notepad"))
            if ajax:
                return JsonResponse({"ok": True, "message": message, "id": note.pk,
                    "title": note.title, "content": note.content,
                    "updated_at": timezone.localtime(note.updated_at).strftime("%d %b %Y, %I:%M %p"),
                    "unread_count": AdminNotification.objects.filter(auth_owner=request.user, is_read=False, is_archived=False).count()})
            messages.success(request, message)
            return redirect("master_admin_notepad")
    params = request.GET
    query = params.get("q", "").strip()[:200]
    orderings = {"updated": ("-updated_at", "-pk"), "created": ("-created_at", "-pk"), "title": ("title", "pk")}
    sort = params.get("sort", "updated")
    if sort not in orderings:
        sort = "updated"
    notes = owned.filter(Q(title__icontains=query) | Q(content__icontains=query)) if query else owned
    page_obj = Paginator(notes.order_by(*orderings[sort]), 4).get_page(params.get("page"))
    return render(request, "master_admin/master_admin_notepad.html", {
        "master_notepad_active": True, "note": None, "page_obj": page_obj,
        "query": query, "sort": sort, "form_title": title, "form_content": content,
        "note_error": error, "total_notes": owned.count(),
    }, status=400 if error else 200)


@never_cache
@require_http_methods(["DELETE"])
def master_admin_notepad_delete(request, pk):
    from django.http import JsonResponse
    from django.urls import reverse
    from .models import AdminNotepad, AdminNotification
    if not _master_admin_allowed(request):
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403)
    note = AdminNotepad.objects.filter(auth_owner=request.user, pk=pk).first()
    if note is None:
        return JsonResponse({"ok": False, "message": "Note not found."}, status=404)
    note.delete()
    _create_admin_notification({"auth_owner": request.user}, kind="note", title="Note deleted successfully.",
        message="A personal note was deleted.", url=reverse("master_admin_notepad"))
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": True, "message": "Note deleted successfully.", "id": pk,
            "unread_count": AdminNotification.objects.filter(auth_owner=request.user, is_read=False, is_archived=False).count()})
    messages.success(request, "Note deleted successfully.")
    return redirect("master_admin_notepad")


# Append to monitoringapp/views.py. Keep existing Admin/Team Lead profile functions.
@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_profile(request):
    from io import BytesIO
    from uuid import uuid4
    from types import SimpleNamespace
    from PIL import Image, ImageOps, UnidentifiedImageError
    from django.contrib.auth import update_session_auth_hash
    from django.contrib.auth.forms import PasswordChangeForm
    from django.core.exceptions import ValidationError
    from django.core.files.base import ContentFile
    from django.core.validators import validate_email
    from django.db import transaction
    from django.http import JsonResponse
    from django.urls import reverse
    from .models import MasterAdminProfile, AdminNotification
    ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    if not _master_admin_allowed(request):
        return JsonResponse({"ok": False, "message": "Master Admin access required."}, status=403) if ajax else redirect("master_admin_login")
    account = request.user
    profile, _ = MasterAdminProfile.objects.get_or_create(user=account)

    def fail(message):
        return JsonResponse({"ok": False, "message": message}, status=400)

    if request.method == "POST":
        action = request.POST.get("action", "")
        if action == "change_password":
            password_form = PasswordChangeForm(account, request.POST)
            if not password_form.is_valid():
                errors = [str(error) for values in password_form.errors.values() for error in values]
                return fail(" ".join(errors))
            account = password_form.save()
            update_session_auth_hash(request, account)
            message = "Password changed successfully."
        elif action == "edit_profile" and request.FILES.get("profile_image"):
            upload = request.FILES["profile_image"]
            if upload.size > 5 * 1024 * 1024:
                return fail("Choose an image smaller than 5 MB.")
            try:
                with Image.open(upload) as source:
                    if source.format not in {"JPEG", "PNG", "WEBP"} or source.width * source.height > 20000000:
                        return fail("Choose a JPG, PNG or WebP image up to 20 megapixels.")
                    source.load()
                    image = ImageOps.fit(ImageOps.exif_transpose(source).convert("RGB"), (512, 512))
                    buffer = BytesIO()
                    image.save(buffer, format="JPEG", quality=90)
            except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
                return fail("Choose a valid JPG, PNG or WebP image.")
            profile.profile_image.save(uuid4().hex + ".jpg", ContentFile(buffer.getvalue()), save=True)
            message = "Profile photo updated successfully."
        elif action == "edit_profile":
            name = request.POST.get("name", "").strip()
            email = request.POST.get("email", "").strip()
            phone = request.POST.get("phone", "").strip()
            if not name or len(name) > 150:
                return fail("Enter a name with a maximum of 150 characters.")
            if len(phone) > 30:
                return fail("Phone must be 30 characters or fewer.")
            try:
                validate_email(email)
            except ValidationError:
                return fail("Enter a valid email address.")
            if len(email) > account._meta.get_field("email").max_length:
                return fail("Email address is too long.")
            account.first_name, _, account.last_name = name.partition(" ")
            account.email = email
            profile.phone = phone
            with transaction.atomic():
                account.save(update_fields=["first_name", "last_name", "email"])
                profile.save(update_fields=["phone"])
            message = "Profile updated successfully."
        else:
            return fail("Invalid profile action.")
        _create_admin_notification({"auth_owner": account}, kind="profile", title=message,
            message="Your Master Admin account was updated.", url=reverse("master_admin_profile"))
        if ajax:
            return JsonResponse({"ok": True, "success": True, "message": message,
                "image_url": profile.profile_image.url if profile.profile_image else "",
                "unread_count": AdminNotification.objects.filter(auth_owner=account, is_read=False, is_archived=False).count()})
        messages.success(request, message)
        return redirect("master_admin_profile")
    display_user = SimpleNamespace(name=account.get_full_name() or account.username,
        username=account.username, email=account.email, phone=profile.phone,
        profile_image=profile.profile_image, joined=account.date_joined,
        account_status="Active" if account.is_active else "Inactive")
    return render(request, "master_admin/master_admin_profile.html", {
        "user": display_user, "master_profile_active": True,
    })


# Append these NEW functions to monitoringapp/views.py. Keep all existing chat views.

def _master_chat_user(request):
    from .master_chat_identity import master_chat_user
    return master_chat_user(request.user, create=True, touch=True)


@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_chat(request):
    current_user = _master_chat_user(request)
    if current_user is None:
        return redirect("master_admin_login")

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "create_group":
            return _member_chat_create_group(
                request,
                current_user,
                group_view_name="master_admin_group_chat",
            )

        return _member_chat_error("Invalid action.")

    context = _member_chat_context(current_user)
    context["user_role"] = "master_admin"

    context["master_chat_active"] = True
    return render(
        request,
        "master_admin/master_admin_chat.html",
        context,
    )


@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_chat_room(request, user_id):
    from .member_chat_actions import chat_action

    current_user = _master_chat_user(request)
    if current_user is None:
        return redirect("master_admin_login")

    other_user = get_object_or_404(
        User,
        pk=user_id,
    )

    if current_user.pk == other_user.pk:
        return redirect("master_admin_chat")

    # Preserve existing conversations in either user ordering.
    room = (
        Conversation.objects.filter(
            Q(user1=current_user, user2=other_user)
            | Q(user1=other_user, user2=current_user)
        )
        .order_by("pk")
        .first()
    )

    if room is None:
        first, second = sorted(
            [current_user, other_user],
            key=lambda person: person.pk,
        )

        room, _ = Conversation.objects.get_or_create(
            user1=first,
            user2=second,
        )

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "create_group":
            return _member_chat_create_group(
                request,
                current_user,
                group_view_name="master_admin_group_chat",
            )

        return chat_action(
            request,
            current_user,
            room,
            group=False,
        )

    messages_qs = (
        room.messages
        .exclude(hidden_for=current_user)
        .select_related("sender")
        .order_by("created_at", "pk")
    )

    # Used by the chat UI to reconcile messages without refreshing.
    if request.GET.get("messages") == "1":
        return JsonResponse({
            "ok": True,
            "items": [
                _member_chat_payload(message)
                for message in messages_qs
            ],
        })

    context = _member_chat_context(current_user)

    context.update({
        "user_role": "master_admin",
        "room": room,
        "other_user": other_user,
        "messages": messages_qs,
    })

    context["master_chat_active"] = True
    return render(
        request,
        "master_admin/master_admin_chat_room.html",
        context,
    )


@never_cache
@require_http_methods(["GET", "POST"])
def master_admin_group_chat(request, group_id):
    import logging

    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer

    from .chat_receipts import broadcast_chat_activity    
    from .member_chat_actions import chat_action

    current_user = _master_chat_user(request)
    if current_user is None:
        return redirect("master_admin_login")
    group = get_object_or_404(Group, pk=group_id)

    membership = get_object_or_404(
        GroupMember,
        group=group,
        user=current_user,
    )

    can_manage = (
        group.created_by_id == current_user.pk
        or membership.role == "admin"
    )

    def member_state():
        current_membership = GroupMember.objects.filter(
            group=group,
            user=current_user,
        ).first()

        permitted = bool(
            current_membership
            and (
                group.created_by_id == current_user.pk
                or current_membership.role == "admin"
            )
        )

        entries = list(
            GroupMember.objects.filter(group=group)
            .select_related("user")
            .order_by("user__name", "pk")
        )

        available_users = []

        if permitted:
            available_users = [
                {
                    "id": person.pk,
                    "name": person.name,
                }
                for person in User.objects.exclude(
                    group_memberships__group=group
                ).order_by("name", "pk")
            ]

        return {
            "ok": True,
            "can_manage": permitted,
            "count": len(entries),
            "members": [
                {
                    "id": entry.user_id,
                    "name": entry.user.name,
                    "role": entry.role,
                    "is_creator": (
                        entry.user_id == group.created_by_id
                    ),
                    "is_self": (
                        entry.user_id == current_user.pk
                    ),
                    "profile": (
                        entry.user.profile_image.url
                        if entry.user.profile_image
                        else None
                    ),
                }
                for entry in entries
            ],
            "all_users": available_users,
        }

    def notify_members():
        layer = get_channel_layer()

        if layer:
            try:
                async_to_sync(layer.group_send)(
                    f"group_{group.pk}",
                    {"type": "chat_change"},
                )
            except Exception:
                logging.getLogger(__name__).exception(
                    "Group membership update delivery failed."
                )

        async_to_sync(broadcast_chat_activity)(
            True,
            group.pk,
        )

    if request.method == "POST":
        action = request.POST.get("action", "")

        if action == "create_group":
            return _member_chat_create_group(
                request,
                current_user,
                group_view_name="master_admin_group_chat",
            )

        if action in {
            "edit_message",
            "delete_for_me",
            "delete_for_everyone",
            "clear_chat",
        }:
            return chat_action(
                request,
                current_user,
                group,
                group=True,
            )

        if action not in {
            "add_member",
            "remove_member",
            "make_admin",
            "remove_admin",
        }:
            return _member_chat_error("Invalid action.")

        if not can_manage:
            return _member_chat_error(
                "Only the group creator or an admin "
                "can manage members.",
                403,
            )

        try:
            target_id = int(
                request.POST.get("user_id", "")
            )
        except (ValueError, TypeError):
            return _member_chat_error(
                "Select a valid member."
            )

        with transaction.atomic():
            # Serialize membership changes for this group.
            locked_group = (
                Group.objects.select_for_update()
                .get(pk=group.pk)
            )

            membership = get_object_or_404(
                GroupMember,
                group=group,
                user=current_user,
            )

            if (
                locked_group.created_by_id != current_user.pk
                and membership.role != "admin"
            ):
                return _member_chat_error(
                    "You no longer have permission "
                    "to manage this group.",
                    403,
                )

            if action == "add_member":
                target_user = get_object_or_404(
                    User,
                    pk=target_id,
                )

                _, created = (
                    GroupMember.objects.get_or_create(
                        group=group,
                        user=target_user,
                    )
                )

                notice = (
                    f"{target_user.name} added to the group."
                    if created
                    else f"{target_user.name} is already a member."
                )

            else:
                target = get_object_or_404(
                    GroupMember.objects.select_related("user"),
                    group=group,
                    user_id=target_id,
                )

                if target_id == locked_group.created_by_id:
                    return _member_chat_error(
                        "The group creator cannot be "
                        "removed or demoted."
                    )

                if target_id == current_user.pk:
                    return _member_chat_error(
                        "You cannot remove yourself or "
                        "change your own admin role here."
                    )

                if action == "remove_member":
                    member_count = (
                        GroupMember.objects.filter(
                            group=group
                        ).count()
                    )

                    if member_count <= 2:
                        return _member_chat_error(
                            "Keep at least two people "
                            "in the group."
                        )

                    name = target.user.name
                    target.delete()

                    notice = (
                        f"{name} removed from the group."
                    )

                else:
                    target.role = (
                        "admin"
                        if action == "make_admin"
                        else "member"
                    )

                    target.save(update_fields=["role"])

                    notice = (
                        f"{target.user.name} is now an admin."
                        if action == "make_admin"
                        else (
                            "Admin access removed for "
                            f"{target.user.name}."
                        )
                    )

            transaction.on_commit(notify_members)

        return JsonResponse({
            **member_state(),
            "message": notice,
        })

    if request.GET.get("members") == "1":
        return JsonResponse(member_state())

    messages_qs = (
        GroupMessage.objects.filter(group=group)
        .exclude(hidden_for=current_user)
        .select_related("sender")
        .order_by("timestamp", "pk")
    )

    if request.GET.get("messages") == "1":
        return JsonResponse({
            "ok": True,
            "items": [
                _member_chat_payload(message, True)
                for message in messages_qs
            ],
        })

    context = _member_chat_context(current_user)

    context.update({
        "user_role": "master_admin",
        "group": group,
        "messages": messages_qs,
        "members": (
            GroupMember.objects.filter(group=group)
            .select_related("user")
            .order_by("user__name", "pk")
        ),
        "all_users": (
            User.objects.exclude(
                group_memberships__group=group
            ).order_by("name", "pk")
        ),
        "can_manage_group": can_manage,
    })

    context["master_chat_active"] = True
    return render(
        request,
        "master_admin/master_admin_group_chat.html",
        context,
    )


@never_cache
@require_GET
def master_admin_chat_meta(request):
    from .chat_receipts import chat_meta

    if not _master_admin_allowed(request):
        return JsonResponse({
            "ok": False,
            "message": "Master Admin access required.",
        }, status=403)

    current_user = _master_chat_user(request)
    if current_user is None:
        return JsonResponse({
            "ok": False,
            "message": "Master Admin chat identity is unavailable.",
        }, status=401)

    return chat_meta(request, actor=current_user)


@never_cache
@require_POST
def master_admin_chat_read(request):
    from .chat_receipts import chat_mark_read

    if not _master_admin_allowed(request):
        return JsonResponse({
            "ok": False,
            "message": "Master Admin access required.",
        }, status=403)

    current_user = _master_chat_user(request)
    if current_user is None:
        return JsonResponse({
            "ok": False,
            "message": "Master Admin chat identity is unavailable.",
        }, status=401)

    return chat_mark_read(request, actor=current_user)



for _notice_view_name, _notice_config in _MASTER_NOTICE_VIEWS.items():
    _notice_original = globals()[_notice_view_name]
    if not getattr(_notice_original, "_master_operation_notice", False):
        globals()[_notice_view_name] = _master_operation_notice(_notice_original, *_notice_config)




# #<-------HR ----------------->

def _hr_user(request):
    """Return an HR user only when both DB and session roles match."""
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    user = User.objects.filter(pk=user_id).first()
    if user is None:
        return None
    roles = {"hr", "hr_team"}
    database_role = str(user.job_Position or "").strip().lower().replace(" ", "_")
    session_role = str(request.session.get("position", "")).strip().lower().replace(" ", "_")
    return user if database_role in roles and session_role in roles else None

def _create_hr_notification(
    recipient, kind, title, message="", url=""
):
    return HRNotification.objects.create(
        recipient=recipient,
        kind=kind,
        title=title[:180],
        message=message,
        url=url,
        is_read=False,
        is_archived=False,
    )

def _process_hr_reminders(owner=None):

    now = timezone.now()

    due = HRReminder.objects.filter(
    is_completed=False,
    notified_at__isnull=True,
    remind_at__lte=now,
)

    if owner is not None:
        due = due.filter(owner=owner)

    created = 0

    for reminder_id in list(
        due.values_list("pk", flat=True)
    ):

        with transaction.atomic():

            reminder = (
                HRReminder.objects
                .select_for_update()
                .filter(
                    pk=reminder_id,
                    is_completed=False,
                    notified_at__isnull=True,
                    remind_at__lte=now,
                )
                .first()
            )

            if reminder is None:
                continue

            event = timezone.localtime(
                reminder.event_at
            ).strftime("%d %b %Y, %I:%M %p")

            _create_hr_notification(
                recipient=reminder.owner,
                kind="reminder",
                title=f"Reminder: {reminder.title}",
                message=f"Event: {event}",
                url=reverse("hr_reminders"),
            )

            reminder.notified_at = now

            reminder.save(
                update_fields=[
                    "notified_at",
                    "updated_at",
                ]
            )

            created += 1

    return created
def _notify_hr_leave_received(leave):

    hr_users = User.objects.annotate(
        hr_role=Lower(Trim("job_Position"))
    ).filter(
        hr_role__in=["hr", "hr_team", "hr team"],
        branch_id=leave.branch_id,
    )

    for hr in hr_users:

        _create_hr_notification(
            recipient=hr,
            kind="leave",
            title="New Leave Request",
            message=(
                f"{leave.user.name} requested leave "
                f"from {leave.from_date:%d %b %Y} "
                f"to {leave.to_date:%d %b %Y}."
            ),
            url=reverse("hr_leave_management") + "?tab=pending",
        )

# def _notify_hr_report_received(sender, kind):

#     role = (sender.job_Position or "").strip().lower()
#     role = role.replace("_", " ")

#     if role not in {"team lead", "team member"}:
#         return

#     tab = "leads" if role == "team lead" else "members"

#     hr_users = User.objects.annotate(
#         hr_role=Lower(Trim("job_Position"))
#     ).filter(
#         hr_role__in=["hr", "hr_team", "hr team"]
#     )

#     for hr in hr_users:

#         scope = _hr_scope(hr)

#         if scope is None:
#             continue

#         if not _hr_recipient_base(scope).filter(
#             pk=sender.pk
#         ).exists():
#             continue

#         _create_hr_notification(
#             recipient=hr,
#             kind="report",
#             title=f"New {kind.title()} Report",
#             message=(
#                 f"{sender.name} ({role.title()}) "
#                 f"submitted a {kind} report."
#             ),
#             url=(
#                 reverse("hr_reports")
#                 + f"?tab={tab}&type={kind}"
#             ),
#         )


def _notify_hr_report_received(sender, kind):

    role = (
        str(sender.job_Position or "")
        .strip()
        .lower()
        .replace("_", " ")
    )

    if role not in {"team lead", "team member"}:
        return

    if kind not in {"morning", "evening"}:
        return

    tab = "leads" if role == "team lead" else "members"

    hr_users = User.objects.annotate(
        hr_role=Lower(Trim("job_Position"))
    ).filter(
        hr_role__in=["hr", "hr_team", "hr team"]
    )

    for hr in hr_users:

        scope = _hr_scope(hr)

        if scope is None:
            continue

        if not _hr_recipient_base(scope).filter(
            pk=sender.pk
        ).exists():
            continue

        _create_hr_notification(
            recipient=hr,
            kind="report",
            title=f"New {kind.title()} Report - {role.title()}",
            message=(
                f"{sender.name} ({role.title()}) "
                f"submitted a {kind} report."
            ),
            url=(
                reverse("hr_reports")
                + f"?tab={tab}&type={kind}"
            ),
        )

_HR_DASH_LEAD_ROLES = ["team lead", "team_lead"]
_HR_DASH_MEMBER_ROLES = ["team member", "team_member"]


@never_cache
def hr_dashboard(request):
    hr = _hr_user(request)
    if hr is None:
        return HttpResponseForbidden("You do not have access to the HR dashboard.")
    scope = _hr_scope(hr)                     # None -> HR has no branch
    is_head = bool(scope and scope["head"])
    today = timezone.localdate()

    # ---- people in HR's scope (Kochi HR: all branches, others: own branch) ----
    people = User.objects.annotate(dash_role=Lower(Trim("job_Position"))).filter(
        dash_role__in=_HR_DASH_LEAD_ROLES + _HR_DASH_MEMBER_ROLES
    ).select_related("branch", "department")
    if scope is None:
        people = people.none()
    elif not is_head:
        people = people.filter(branch=scope["branch"])
    people = list(people.order_by("name", "pk"))
    lead_total = sum(1 for p in people if p.dash_role in _HR_DASH_LEAD_ROLES)
    member_total = len(people) - lead_total
    ids = [p.pk for p in people]

    # ---- who has / has not reported today (holiday-aware, like the Team Lead page) ----
    leaves = list(TeamReportLeave.objects.filter(date=today).values(
        "team_lead_id", "morning_leave", "evening_leave"))
    lead_department = dict(User.objects.filter(
        pk__in=[l["team_lead_id"] for l in leaves]).values_list("pk", "department_id"))

    def on_leave(person, kind):
        for leave in leaves:
            if not leave[f"{kind}_leave"]:
                continue
            if person.pk == leave["team_lead_id"]:
                return True
            if (person.dash_role in _HR_DASH_MEMBER_ROLES and person.department_id
                    and person.department_id == lead_department.get(leave["team_lead_id"])):
                return True
        return False

    report_status = {}
    for kind, model in (("morning", MorningReport), ("evening", EveningReport)):
        done = set(model.objects.filter(user_id__in=ids, created_at__date=today)
                   .values_list("user_id", flat=True))
        expected = [p for p in people if not on_leave(p, kind)]
        missing = [p for p in expected if p.pk not in done]
        report_status[kind] = {
            "expected": len(expected), "done": len(expected) - len(missing),
            "missing_total": len(missing), "missing": missing[:8],
        }

    # ---- projects / tasks (same branch rule as the Projects and Tasks pages) ----
    projects = ProjectAssign.objects.all()
    tasks = Task.objects.all()
    if scope is None:
        projects, tasks = projects.none(), tasks.none()
    elif not is_head:
        projects = projects.filter(assign_to__branch=scope["branch"])
        tasks = tasks.filter(assigned_to__branch=scope["branch"])
    overdue_qs = projects.filter(deadline__lt=today).exclude(status="Completed")
    overdue = list(overdue_qs.select_related("assign_to__branch").order_by("deadline", "pk")[:5])
    for project in overdue:
        project.days_late = (today - project.deadline).days
    task_counts = dict(tasks.order_by().values_list("status").annotate(total=Count("pk")))

    # ---- HR's own things ----
    # meeting_status is a property on GoogleMeeting (not a DB field), so filter in Python.
    meetings = [m for m in GoogleMeeting.objects.filter(created_by=hr, date__gte=today)
                .order_by("date", "time")[:20] if m.meeting_status != "ended"][:4]
    announcements = list(Announcement.objects.filter(
        created_by=hr, is_admin_announcement=False,
        is_master_admin_announcement=False, is_active=True,
    ).annotate(recipient_count=Count("recipients")).order_by("-created_at", "-pk")[:3])
    my_done = {
        "morning": MorningReport.objects.filter(user=hr, created_at__date=today).exists(),
        "evening": EveningReport.objects.filter(user=hr, created_at__date=today).exists(),
    }

    return render(request, "hr/hr_dashboard.html", {
        "current_user": hr, "hr_active": "dashboard",
        "no_branch": scope is None, "is_head": is_head,
        "branch_name": scope["branch"].name if scope else "",
        "today": today,
        "lead_total": lead_total, "member_total": member_total,
        "morning": report_status["morning"], "evening": report_status["evening"],
        "ongoing_projects": projects.filter(status="In Progress").count(),
        "overdue_total": overdue_qs.count(), "overdue": overdue,
        "pending_tasks": task_counts.get("pending", 0),
        "in_progress_tasks": task_counts.get("in_progress", 0),
        "meetings": meetings, "announcements": announcements, "my_done": my_done,
    })

@never_cache
def hr_logout(request):

    from .models import ChatPushSubscription

    session_key = request.session.session_key
    user_id = request.session.get("user_id")

    if session_key and user_id:

        ChatPushSubscription.objects.filter(
            user_id=user_id,
            portal="hr",
            session_key=session_key,
        ).update(enabled=False)

    request.session.flush()

    return redirect("login_view")

@never_cache
@require_http_methods(["GET"])
def hr_usermanagement(request):
    hr = _hr_user(request)
    if hr is None:
        return HttpResponseForbidden("You do not have access to this HR page.")

    scope = _hr_scope(hr)  # None when the HR has no branch
    if "designation_department" in request.GET:
        try:
            dept_id = int(request.GET["designation_department"])
        except (TypeError, ValueError):
            return JsonResponse({"ok": False, "message": "Invalid department."}, status=400)
        return JsonResponse({"ok": True, "items": list(
            Designation.objects.filter(department_id=dept_id).order_by("name").values_list("name", flat=True))})
    users = _hr_recipient_base(scope).select_related("department") if scope else User.objects.none()

    search = request.GET.get("search", "").strip()[:200]
    if search:
        users = users.filter(
            Q(name__icontains=search) | Q(email__icontains=search)
            | Q(employee_id__icontains=search) | Q(username__icontains=search)
        )
    department = request.GET.get("department", "")
    if department:
        users = users.filter(department__name=department)
    position = request.GET.get("position", "")
    if position in {"Team Lead", "Team Member"}:
        users = users.filter(job_Position=position)

    is_head = bool(scope and scope["head"])
    branch_filter = request.GET.get("branch", "")
    if is_head:  # only Head Office HR may filter by branch; others are locked server-side
        if branch_filter.isdigit():
            users = users.filter(branch_id=int(branch_filter))
        elif branch_filter == "none":
            users = users.filter(branch__isnull=True)

    return render(request, "hr/hr_usermanagement.html", {
        "current_user": hr,
        "hr_active": "usermanagement",
        "no_branch": scope is None,
        "is_head": is_head,
        "branch_name": scope["branch"].name if scope else "",
        "branches": Branch.objects.order_by("-is_head_office", "name") if is_head else [],
        "departments": Department.objects.order_by("name"),
        "job_positions": ["Team Lead", "Team Member"],
        "users": users,
        "designation_options": _department_designation_options(),
        "add_branches": Branch.objects.filter(is_active=True).order_by("-is_head_office", "name") if is_head else [],
    })

def _hr_save_employee(request, hr, scope, instance=None):
    """Create/edit through the Master Admin form, locked to the HR's branch scope."""
    editing = instance is not None
    post = request.POST.copy()
    prefix = "edit_" if editing else ""

    role = post.get("edit_job_position" if editing else "job_Position", "")
    if role not in {"Team Lead", "Team Member"}:
        return JsonResponse({"ok": False, "message": "Choose Team Lead or Team Member."}, status=400)

    # Non-head HR: branch is forced server-side, whatever the browser sent.
    if not scope["head"]:
        post["edit_branch" if editing else "branch"] = str(scope["branch"].pk)

    request.POST = post
    return _master_employee_save(request, instance)


@never_cache
@require_POST
def hr_add_user(request):
    hr = _hr_user(request)
    if hr is None:
        return JsonResponse({"ok": False, "message": "HR access required."}, status=403)
    scope = _hr_scope(hr)
    if scope is None:
        return JsonResponse({"ok": False, "message": "No branch is assigned to your account."}, status=403)
    return _hr_save_employee(request, hr, scope)


@never_cache
@require_POST
def hr_edit_user(request):
    hr = _hr_user(request)
    if hr is None:
        return JsonResponse({"ok": False, "message": "HR access required."}, status=403)
    scope = _hr_scope(hr)
    if scope is None:
        return JsonResponse({"ok": False, "message": "No branch is assigned to your account."}, status=403)
    raw = request.POST.get("id", "")
    employee = _hr_recipient_base(scope).filter(pk=raw).first() if raw.isdigit() else None
    if employee is None:
        return JsonResponse({"ok": False, "message": "Employee not found."}, status=404)
    return _hr_save_employee(request, hr, scope, employee)


@never_cache
@require_http_methods(["DELETE"])
def hr_delete_user(request, pk):
    hr = _hr_user(request)
    if hr is None:
        return JsonResponse({"ok": False, "message": "HR access required."}, status=403)
    scope = _hr_scope(hr)
    if scope is None:
        return JsonResponse({"ok": False, "message": "No branch is assigned to your account."}, status=403)
    employee = _hr_recipient_base(scope).filter(pk=pk).first()
    if employee is None:
        return JsonResponse({"ok": False, "message": "Employee not found."}, status=404)
    employee.delete()
    return JsonResponse({"ok": True, "message": "Employee deleted successfully."})



def _hr_render(request, template, active):
    current_user = _hr_user(request)
    if current_user is None:
        return HttpResponseForbidden("You do not have access to this HR page.")
    return render(request, template, {"current_user": current_user, "hr_active": active})


def _hr_scope(user):
    """HR's branch decides visibility. Head Office HR sees every branch; others only their own."""
    branch = getattr(user, "branch", None)
    if branch is None:
        return None
    return {"branch": branch, "head": branch.is_head_office}


def _hr_recipient_base(scope):
    qs = User.objects.filter(
        Q(job_Position__iexact="Team Lead") | Q(job_Position__iexact="Team Member")
    ).select_related("branch")
    if not scope["head"]:
        qs = qs.filter(branch=scope["branch"])
    return qs.order_by("name", "pk")

def _hr_received_announcement_rows(hr):

    return AnnouncementRecipient.objects.filter(
        recipient=hr,
        announcement__is_active=True
    ).exclude(
        announcement__created_by=hr
    ).filter(
        Q(announcement__is_master_admin_announcement=True)
        | Q(announcement__is_admin_announcement=True)
        | Q(
            announcement__created_by__job_Position__iexact="Team Lead"
        )
    )

@never_cache
@require_http_methods(["GET", "POST", "DELETE"])
def hr_announcements(request):
    hr = _hr_user(request)
    if hr is None:
        if request.method != "GET":
            return JsonResponse({"ok": False, "message": "HR access required."}, status=403)
        return HttpResponseForbidden("You do not have access to this HR page.")

    scope = _hr_scope(hr)
    own = Announcement.objects.filter(
        created_by=hr, is_admin_announcement=False,
        is_master_admin_announcement=False, is_active=True,
    )

    if request.method == "DELETE":
        raw = request.GET.get("announcement_id", "")
        item = own.filter(pk=raw).first() if raw.isdigit() else None
        if item is None:
            return JsonResponse({"ok": False, "message": "Announcement not found."}, status=404)
        _create_hr_notification(
            recipient=hr,
            kind="announcement",
            title="Announcement deleted",
            message="Announcement deleted successfully.",
            url=reverse("hr_announcements"),
        )    
        item.delete()
        return JsonResponse({"ok": True, "message": "Announcement deleted successfully."})

    if request.method == "POST":
        if scope is None:
            return JsonResponse({"ok": False, "message": "No branch is assigned to your account."}, status=403)
        message = (request.POST.get("message") or "").strip()
        if not message:
            return JsonResponse({"ok": False, "message": "Please enter an announcement message."}, status=400)
        if len(message) > 3000:
            return JsonResponse({"ok": False, "message": "Announcement is too long."}, status=400)

        base = _hr_recipient_base(scope)
        send_to = request.POST.get("send_to", "all")
        if send_to == "all":
            recipients = base
        elif send_to == "leads":
            recipients = base.filter(job_Position__iexact="Team Lead")
        elif send_to.startswith("branch_") and scope["head"] and send_to[7:].isdigit():
            branch = Branch.objects.filter(pk=int(send_to[7:]), is_active=True).first()
            if branch is None:
                return JsonResponse({"ok": False, "message": "Invalid branch."}, status=400)
            recipients = base.filter(branch=branch)
        elif send_to == "selected":
            try:
                ids = {int(v) for v in request.POST.getlist("recipient_ids")}
            except (TypeError, ValueError):
                return JsonResponse({"ok": False, "message": "Select valid recipients."}, status=400)
            recipients = base.filter(pk__in=ids)  # base is already branch-restricted
            if not ids or recipients.count() != len(ids):
                return JsonResponse({"ok": False, "message": "Select valid recipients."}, status=400)
        else:
            return JsonResponse({"ok": False, "message": "Invalid recipient option."}, status=400)

        recipients = list(recipients)
        if not recipients:
            return JsonResponse({"ok": False, "message": "No employees found for this option."}, status=400)

        with transaction.atomic():
            announcement = Announcement.objects.create(
                title="HR Announcement", message=message, created_by=hr,
            )
            AnnouncementRecipient.objects.bulk_create([
                AnnouncementRecipient(announcement=announcement, recipient=u) for u in recipients
            ])
        from .notification_signals import queue_announcement_recipient_notifications
        queue_announcement_recipient_notifications(announcement.pk)
        _create_hr_notification(
            recipient=hr,
            kind="announcement",
            title="Announcement published",
            message=f"Announcement sent to {len(recipients)} employee(s).",
            url=reverse("hr_announcements"),
        )
        return JsonResponse({"ok": True, "message": f"Announcement sent to {len(recipients)} employee(s)."})
    # =====================================================
    # HR RECEIVED ANNOUNCEMENTS
    # =====================================================

    received = _hr_received_announcement_rows(hr).select_related(
        "announcement",
        "announcement__created_by",
        "announcement__admin_created_by"
    ).order_by("-announcement__created_at", "-pk")
    team_lead_received = received.filter(
        announcement__is_admin_announcement=False,
        announcement__is_master_admin_announcement=False,
        announcement__created_by__job_Position__iexact="Team Lead"
    )

    admin_received = received.filter(
        announcement__is_admin_announcement=True,
        announcement__is_master_admin_announcement=False
    )

    master_admin_received = received.filter(
        announcement__is_master_admin_announcement=True
    )

    incoming_tabs = []

    for key, label, icon, queryset in [
        ("lead", "Team Lead", "users", team_lead_received),
        ("admin", "Admin", "shield", admin_received),
        ("master", "Master Admin", "shield-check", master_admin_received),
    ]:
        incoming_tabs.append({
            "key": key,
            "label": label,
            "icon": icon,
            "count": queryset.filter(
                read_at__isnull=True
            ).count(),
            "rows": list(queryset[:100]),
        })
    members = _hr_recipient_base(scope) if scope else User.objects.none()
    branches = Branch.objects.filter(
        is_active=True
    ).order_by("-is_head_office", "name") \
        if scope and scope["head"] else []

    return render(request, "hr/hr_announcements.html", {
        "current_user": hr,
        "hr_active": "announcements",
        "no_branch": scope is None,
        "is_head": bool(scope and scope["head"]),
        "branch_name": scope["branch"].name if scope else "",
        "branches": branches,
        "team_members": members,
        "incoming_tabs": incoming_tabs,
        "announcements": own.annotate(
            recipient_count=Count("recipients")
        ).order_by("-created_at", "-pk")[:50],
    })


def _hr_project_denied(request, message="HR access required."):
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": False, "message": message}, status=403)
    return HttpResponseForbidden(message)


def _hr_project_gate(request):
    """Returns (hr_user, scope, error_response)."""
    hr = _hr_user(request)
    if hr is None:
        return None, None, _hr_project_denied(request)
    scope = _hr_scope(hr)
    if scope is None:
        return hr, None, _hr_project_denied(request, "No branch is assigned to your account.")
    return hr, scope, None


def _hr_project_people(scope):
    """Kochi (head office) HR -> every branch. Other HR -> own branch only."""
    people = _master_project_people().select_related("branch")
    return people if scope["head"] else people.filter(branch=scope["branch"])


def _hr_project_in_scope(project, scope):
    if scope["head"]:
        return True
    return project.assign_to.branch_id == scope["branch"].pk


class HRProjectForm(MasterAdminProjectForm):
    """Same validation as Master Admin, but assignee / lead are limited to HR's scope."""

    def __init__(self, *args, scope=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assign_to"].queryset = _hr_project_people(scope)
        if not scope["head"]:
            self.fields["assigned_by"].queryset = \
                self.fields["assigned_by"].queryset.filter(branch=scope["branch"])


def _hr_project_audit(hr, project, action, before=None):
    project._master_admin_action = action
    before = before or {}
    record = MasterAdminProjectAudit.objects.create(
        actor=hr, actor_name=("HR: " + (hr.name or hr.username))[:255],
        project_number=project.pk, action=action, before=before,
        after={} if action == "deleted" else _master_project_snapshot(project))
    recipients = {project.assign_to_id, project.assigned_by_id,
                  before.get("assign_to"), before.get("assigned_by")} - {None}
    for person in _master_project_people().filter(pk__in=recipients):
        role = str(person.project_role or "").strip().lower().replace("_", " ")
        if person.pk == project.assign_to_id and role == "team member":
            continue
        TeamLeadNotification.objects.create(
            recipient=person, kind="project", title=f"Project {action}",
            message=f"{record.actor_name} {action} project #{project.pk}: {project.work_name}",
            url=reverse("teamlead_project_assigning"
                        if person.project_role in {"team lead", "team_lead"}
                        else "teammember_project"))


@never_cache
@require_http_methods(["GET", "POST"])
def hr_project_assigning(request):
    hr, scope, denied = _hr_project_gate(request)
    if denied:
        return denied

    if request.method == "POST":
        form = HRProjectForm(request.POST, scope=scope)
        files, images, error = _master_project_uploads(request)
        if not form.is_valid() or error:
            return JsonResponse({"ok": False, "message": error or "Please correct the highlighted fields.",
                                 "errors": form.errors.get_json_data()}, status=400)
        with transaction.atomic():
            project = form.save()
            _master_project_save_files(project, files, images)
            _hr_project_audit(hr, project, "created")
        return JsonResponse({"ok": True, "message": "Project assigned successfully.", "id": project.pk}, status=201)

    projects = ProjectAssign.objects.select_related(
        "team", "department", "assign_to", "assigned_by").prefetch_related("files", "images")
    if not scope["head"]:
        projects = projects.filter(assign_to__branch=scope["branch"])
    query = request.GET.get("q", "").strip()[:200]
    if query:
        projects = projects.filter(Q(work_name__icontains=query) | Q(description__icontains=query)
            | Q(assign_to__name__icontains=query) | Q(assigned_by__name__icontains=query))
    department = request.GET.get("department", "")
    if department.isdigit():
        projects = projects.filter(department_id=int(department))
    else:
        department = ""
    state = request.GET.get("status", "")
    if state in dict(ProjectAssign.STATUS_CHOICES):
        projects = projects.filter(status=state)
    else:
        state = ""
    priority = request.GET.get("priority", "")
    if priority in dict(ProjectAssign.PRIORITY_CHOICES):
        projects = projects.filter(priority=priority)
    else:
        priority = ""
    counts = dict(projects.order_by().values_list("status").annotate(total=Count("pk")))
    today = timezone.localdate()
    overdue = projects.filter(deadline__lt=today).exclude(status="Completed").count()
    page = Paginator(projects.order_by("-assigned_date", "-pk"), 20).get_page(request.GET.get("page"))
    items = list(page.object_list)
    authors = {}
    for audit in MasterAdminProjectAudit.objects.filter(
            action="created", project_number__in=[p.pk for p in items]).order_by("pk"):
        authors.setdefault(audit.project_number, audit.actor_name)
    data = []
    for item in items:
        item.is_overdue = bool(item.deadline and item.deadline < today and item.status != "Completed")
        if item.pk in authors:
            who = authors[item.pk]
            item.recorded_by_name = who if who.startswith("HR:") else "Master Admin: " + who
        else:
            item.recorded_by_name = item.assigned_by.name
        attachments = [{"name": f.file.name.split("/")[-1], "url": f.file.url} for f in item.files.all() if f.file]
        attachments += [{"name": f.image.name.split("/")[-1], "url": f.image.url} for f in item.images.all() if f.image]
        for field in [item.upload_file, item.upload_image]:
            if field:
                attachments.append({"name": field.name.split("/")[-1], "url": field.url})
        data.append({"id": item.pk, **_master_project_snapshot(item), "assignee_name": item.assign_to.name,
                     "owner_name": item.assigned_by.name, "department_name": item.department.name,
                     "recorded_by": item.recorded_by_name, "attachments": attachments})
    page.object_list = items
    params = request.GET.copy()
    params.pop("page", None)
    people = list(_hr_project_people(scope))

    def label(p):   # Kochi HR sees which branch each person belongs to
        return f"{p.name} · {p.branch.name}" if scope["head"] and p.branch_id else p.name

    return render(request, "hr/hr_project_assigning.html", {
        "current_user": hr, "hr_active": "project_assigning",
        "is_head": scope["head"], "branch_name": scope["branch"].name,
        "page_obj": page, "project_items": data,
        "query": query, "selected_department": department,
        "selected_status": state, "selected_priority": priority, "filter_params": params.urlencode(),
        "departments": Department.objects.order_by("name"),
        "people": people, "people_data": [{"id": p.pk, "name": label(p),
            "department": p.department_id, "role": p.project_role} for p in people],
        "statuses": ProjectAssign.STATUS_CHOICES, "priorities": ProjectAssign.PRIORITY_CHOICES,
        "total_projects": sum(counts.values()), "ongoing_projects": counts.get("In Progress", 0),
        "completed_projects": counts.get("Completed", 0), "overdue_projects": overdue,
    })


@never_cache
@require_POST
def hr_project_update(request, pk):
    hr, scope, denied = _hr_project_gate(request)
    if denied:
        return denied
    with transaction.atomic():
        project = ProjectAssign.objects.select_for_update().filter(pk=pk).first()
        if project is None or not _hr_project_in_scope(project, scope):
            return JsonResponse({"ok": False, "message": "Project no longer exists."}, status=404)
        before = _master_project_snapshot(project)
        data = request.POST
        if data.get("mode") == "status":
            status = data.get("status", "")
            if status not in dict(ProjectAssign.STATUS_CHOICES):
                return JsonResponse({"ok": False, "message": "Invalid project status."}, status=400)
            project.status = status
            project.save(update_fields=["status"])
            _hr_project_audit(hr, project, "updated", before)
            return JsonResponse({"ok": True, "message": "Project status updated successfully."})
        form = HRProjectForm(data, instance=project, scope=scope)
        files, images, error = _master_project_uploads(request)
        if not form.is_valid() or error:
            return JsonResponse({"ok": False, "message": error or "Please correct the highlighted fields.",
                                 "errors": form.errors.get_json_data()}, status=400)
        project = form.save()
        _master_project_save_files(project, files, images)
        _hr_project_audit(hr, project, "updated", before)
    return JsonResponse({"ok": True, "message": "Project updated successfully."})


@never_cache
@require_http_methods(["DELETE"])
def hr_project_delete(request, pk):
    hr, scope, denied = _hr_project_gate(request)
    if denied:
        return denied
    with transaction.atomic():
        project = ProjectAssign.objects.select_for_update().filter(pk=pk).first()
        if project is None or not _hr_project_in_scope(project, scope):
            return JsonResponse({"ok": False, "message": "Project no longer exists."}, status=404)
        _hr_project_audit(hr, project, "deleted", _master_project_snapshot(project))
        project.delete()
    return JsonResponse({"ok": True, "message": "Project deleted successfully."})


def _hr_project_denied(request, message="HR access required."):
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": False, "message": message}, status=403)
    return HttpResponseForbidden(message)


def _hr_project_gate(request):
    """Returns (hr_user, scope, error_response)."""
    hr = _hr_user(request)
    if hr is None:
        return None, None, _hr_project_denied(request)
    scope = _hr_scope(hr)
    if scope is None:
        return hr, None, _hr_project_denied(request, "No branch is assigned to your account.")
    return hr, scope, None


def _hr_project_people(scope):
    """Kochi (head office) HR -> every branch. Other HR -> own branch only."""
    people = _master_project_people().select_related("branch")
    return people if scope["head"] else people.filter(branch=scope["branch"])


def _hr_project_in_scope(project, scope):
    if scope["head"]:
        return True
    return project.assign_to.branch_id == scope["branch"].pk


class HRProjectForm(MasterAdminProjectForm):
    """Same validation as Master Admin, but assignee / lead are limited to HR's scope."""

    def __init__(self, *args, scope=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assign_to"].queryset = _hr_project_people(scope)
        if not scope["head"]:
            self.fields["assigned_by"].queryset = \
                self.fields["assigned_by"].queryset.filter(branch=scope["branch"])


def _hr_project_audit(hr, project, action, before=None):

    project._master_admin_action = action
    before = before or {}

    record = HRProjectAudit.objects.create(
        actor=hr,
        actor_name=(hr.name or hr.username)[:255],
        project_number=project.pk,
        action=action,
        before=before,
        after=(
            {}
            if action == "deleted"
            else _master_project_snapshot(project)
        ),
    )

    # HR in-app confirmation.
    _create_hr_notification(
        recipient=hr,
        kind="project",
        title=f"Project {action}",
        message=(
            f"{project.work_name} was "
            f"{action} successfully."
        ),
        url=reverse("hr_project_assigning"),
    )

    # Current assigned employee and responsible lead.
    current_ids = {
        project.assign_to_id,
        project.assigned_by_id,
    } - {None}

    # Previous employee and lead during reassignment.
    previous_ids = {
        before.get("assign_to"),
        before.get("assigned_by"),
    } - {None}

    recipients = current_ids | previous_ids
    recipients.discard(hr.pk)

    people = _master_project_people().filter(
        pk__in=recipients
    )

    for person in people:

        role = (
            str(person.project_role or "")
            .strip()
            .lower()
            .replace("_", " ")
        )

        if role == "team lead":
            page = "teamlead_project_assigning"

        elif role == "team member":
            page = "teammember_project"

        else:
            continue

        if person.pk not in current_ids:
            title = "Project Assignment Removed"
            message = (
                f"HR removed your assignment "
                f"for project #{project.pk}."
            )

        else:
            title = {
                "created": "New Project Assigned",
                "updated": "Project Updated",
                "deleted": "Project Deleted",
            }.get(action, "Project Changed")

            message = (
                f"HR {record.actor_name} "
                f"{action} project #{project.pk}: "
                f"{project.work_name}"
            )

        TeamLeadNotification.objects.get_or_create(
            event_key=(
                f"hr-project:{record.pk}:{person.pk}"
            ),
            defaults={
                "recipient": person,
                "kind": "project",
                "title": title,
                "message": message,
                "url": reverse(page),
            },
        )

    # Master Admin Windows Notification.
    _queue_hr_project_master_admin_push(
        hr, project, action
    )
def _queue_hr_project_master_admin_push(
    hr, project, action
):

    import logging

    from uuid import uuid4
    from django.contrib.auth import get_user_model
    from django.db import transaction

    from .master_chat_identity import master_chat_user
    from .components.windows_push.delivery import (
        send_windows_push,
    )

    logger = logging.getLogger(__name__)

    project_id = project.pk
    project_name = project.work_name
    hr_name = hr.name or hr.username

    event_id = uuid4().hex

    def deliver():

        admins = get_user_model().objects.filter(
            is_active=True,
            is_superuser=True,
        )

        for admin in admins.iterator():

            try:

                recipient = master_chat_user(
                    admin,
                    create=False,
                )

                if recipient is None:
                    continue

                result = send_windows_push(
                    recipient=recipient,
                    portal="master_admin",
                    title=f"Project {action.title()} by HR",
                    message=(
                        f"{hr_name} {action} "
                        f"project #{project_id}: "
                        f"{project_name}"
                    ),
                    url=reverse(
                        "master_admin_projects"
                    ),
                    tag=(
                        f"hr-project-{project_id}-"
                        f"{action}-{event_id}-{admin.pk}"
                    ),
                )

                logger.info(
                    "HR Project Master Admin Push: "
                    "project=%s recipient=%s result=%s",
                    project_id,
                    recipient.pk,
                    result,
                )

            except Exception:

                logger.exception(
                    "HR Project Master Admin Push failed: %s",
                    project_id,
                )

    transaction.on_commit(deliver)    


@never_cache
@require_http_methods(["GET", "POST"])
def hr_project_assigning(request):
    hr, scope, denied = _hr_project_gate(request)
    if denied:
        return denied

    if request.method == "POST":
        form = HRProjectForm(request.POST, scope=scope)
        files, images, error = _master_project_uploads(request)
        if not form.is_valid() or error:
            return JsonResponse({"ok": False, "message": error or "Please correct the highlighted fields.",
                                 "errors": form.errors.get_json_data()}, status=400)
        with transaction.atomic():
            project = form.save()
            _master_project_save_files(project, files, images)
            _hr_project_audit(hr, project, "created")
        return JsonResponse({"ok": True, "message": "Project assigned successfully.", "id": project.pk}, status=201)

    projects = ProjectAssign.objects.select_related(
        "team", "department", "assign_to", "assigned_by").prefetch_related("files", "images")
    if not scope["head"]:
        projects = projects.filter(assign_to__branch=scope["branch"])
    query = request.GET.get("q", "").strip()[:200]
    if query:
        projects = projects.filter(Q(work_name__icontains=query) | Q(description__icontains=query)
            | Q(assign_to__name__icontains=query) | Q(assigned_by__name__icontains=query))
    department = request.GET.get("department", "")
    if department.isdigit():
        projects = projects.filter(department_id=int(department))
    else:
        department = ""
    state = request.GET.get("status", "")
    if state in dict(ProjectAssign.STATUS_CHOICES):
        projects = projects.filter(status=state)
    else:
        state = ""
    priority = request.GET.get("priority", "")
    if priority in dict(ProjectAssign.PRIORITY_CHOICES):
        projects = projects.filter(priority=priority)
    else:
        priority = ""
    counts = dict(projects.order_by().values_list("status").annotate(total=Count("pk")))
    today = timezone.localdate()
    overdue = projects.filter(deadline__lt=today).exclude(status="Completed").count()
    page = Paginator(projects.order_by("-assigned_date", "-pk"), 20).get_page(request.GET.get("page"))
    items = list(page.object_list)
    ids = [p.pk for p in items]
    authors = {}
    for audit in MasterAdminProjectAudit.objects.filter(action="created", project_number__in=ids).order_by("pk"):
        authors.setdefault(audit.project_number, "Master Admin: " + audit.actor_name)
    for audit in HRProjectAudit.objects.filter(action="created", project_number__in=ids).order_by("pk"):
        authors[audit.project_number] = "HR: " + audit.actor_name
    data = []
    for item in items:
        item.is_overdue = bool(item.deadline and item.deadline < today and item.status != "Completed")
        item.recorded_by_name = authors.get(item.pk) or item.assigned_by.name
        attachments = [{"name": f.file.name.split("/")[-1], "url": f.file.url} for f in item.files.all() if f.file]
        attachments += [{"name": f.image.name.split("/")[-1], "url": f.image.url} for f in item.images.all() if f.image]
        for field in [item.upload_file, item.upload_image]:
            if field:
                attachments.append({"name": field.name.split("/")[-1], "url": field.url})
        data.append({"id": item.pk, **_master_project_snapshot(item), "assignee_name": item.assign_to.name,
                     "owner_name": item.assigned_by.name, "department_name": item.department.name,
                     "recorded_by": item.recorded_by_name, "attachments": attachments})
    page.object_list = items
    params = request.GET.copy()
    params.pop("page", None)
    people = list(_hr_project_people(scope))

    def label(p):   # Kochi HR sees which branch each person belongs to
        return f"{p.name} · {p.branch.name}" if scope["head"] and p.branch_id else p.name

    return render(request, "hr/hr_project_assigning.html", {
        "current_user": hr, "hr_active": "project_assigning",
        "is_head": scope["head"], "branch_name": scope["branch"].name,
        "page_obj": page, "project_items": data,
        "query": query, "selected_department": department,
        "selected_status": state, "selected_priority": priority, "filter_params": params.urlencode(),
        "departments": Department.objects.order_by("name"),
        "people": people, "people_data": [{"id": p.pk, "name": label(p),
            "department": p.department_id, "role": p.project_role} for p in people],
        "statuses": ProjectAssign.STATUS_CHOICES, "priorities": ProjectAssign.PRIORITY_CHOICES,
        "total_projects": sum(counts.values()), "ongoing_projects": counts.get("In Progress", 0),
        "completed_projects": counts.get("Completed", 0), "overdue_projects": overdue,
    })


@never_cache
@require_POST
def hr_project_update(request, pk):
    hr, scope, denied = _hr_project_gate(request)
    if denied:
        return denied
    with transaction.atomic():
        project = ProjectAssign.objects.select_for_update().filter(pk=pk).first()
        if project is None or not _hr_project_in_scope(project, scope):
            return JsonResponse({"ok": False, "message": "Project no longer exists."}, status=404)
        before = _master_project_snapshot(project)
        data = request.POST
        if data.get("mode") == "status":
            status = data.get("status", "")
            if status not in dict(ProjectAssign.STATUS_CHOICES):
                return JsonResponse({"ok": False, "message": "Invalid project status."}, status=400)
            project.status = status
            project.save(update_fields=["status"])
            _hr_project_audit(hr, project, "updated", before)
            return JsonResponse({"ok": True, "message": "Project status updated successfully."})
        form = HRProjectForm(data, instance=project, scope=scope)
        files, images, error = _master_project_uploads(request)
        if not form.is_valid() or error:
            return JsonResponse({"ok": False, "message": error or "Please correct the highlighted fields.",
                                 "errors": form.errors.get_json_data()}, status=400)
        project = form.save()
        _master_project_save_files(project, files, images)
        _hr_project_audit(hr, project, "updated", before)
    return JsonResponse({"ok": True, "message": "Project updated successfully."})


@never_cache
@require_http_methods(["DELETE"])
def hr_project_delete(request, pk):
    hr, scope, denied = _hr_project_gate(request)
    if denied:
        return denied
    with transaction.atomic():
        project = ProjectAssign.objects.select_for_update().filter(pk=pk).first()
        if project is None or not _hr_project_in_scope(project, scope):
            return JsonResponse({"ok": False, "message": "Project no longer exists."}, status=404)
        _hr_project_audit(hr, project, "deleted", _master_project_snapshot(project))
        project.delete()
    return JsonResponse({"ok": True, "message": "Project deleted successfully."})


@never_cache
def hr_notepad(request):
    user_id = request.session.get("user_id")
    if not user_id or request.session.get("position") != "hr":   # check your HR value
        return redirect("index")
    user = get_object_or_404(User, pk=user_id)
    owned = Notepad.objects.filter(user=user)
    params = request.POST if request.method == "POST" else request.GET
    query = params.get("q", "").strip()[:200]
    sort = params.get("sort", "updated")
    orderings = {"updated": ("-updated_at", "-id"), "created": ("-created_at", "-id"), "title": ("title", "id")}
    if sort not in orderings:
        sort = "updated"
    notes = owned
    if query:
        notes = notes.filter(Q(title__icontains=query) | Q(content__icontains=query))
    page_obj = Paginator(notes.order_by(*orderings[sort]), 4).get_page(params.get("page"))
    selected_id = request.POST.get("note_id") if request.method == "POST" else None
    note = None
    if selected_id:
        try:
            selected_id = int(selected_id)
        except (ValueError, TypeError):
            return HttpResponseBadRequest("Invalid note ID.")
        note = get_object_or_404(owned, pk=selected_id)
    error = ""
    title = note.title if note else ""
    content = (note.content or "") if note else ""
    if request.method == "POST":
        title = request.POST.get("title", "").strip() or "Untitled"
        content = request.POST.get("content", "")
        if len(title) > 255:
            error = "Title must be 255 characters or fewer."
        elif not content.strip():
            error = "Write some content before saving the note."
        else:
            if note:
                note.title, note.content = title, content
                note.save()
                _create_hr_notification(
                    recipient=user,
                    kind="notepad",
                    title="Note Updated",
                    message=f"{note.title} was updated successfully.",
                    url=reverse("hr_notepad"),
                )
                if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse({
                        "ok": True, "id": note.pk, "title": note.title,
                        "content": note.content or "",
                        "updated_at": timezone.localtime(note.updated_at).strftime("%d %b %Y, %I:%M %p"),
                    })
                messages.success(request, "Note updated successfully.")
            else:
                note = Notepad.objects.create(user=user, title=title, content=content)
                _create_hr_notification(
                    recipient=user,
                    kind="notepad",
                    title="Note Created",
                    message=f"{note.title} was created successfully.",
                    url=reverse("hr_notepad"),
                )
                messages.success(request, "Note created successfully.")
            return redirect(reverse("hr_notepad") + "?" + urlencode({
                "q": query if selected_id else "", "sort": sort if selected_id else "updated",
                "page": page_obj.number if selected_id else 1,
            }))
    if error and selected_id and request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": False, "message": error}, status=400)
    response = render(request, "hr/hr_notepad.html", {
        "note": None, "page_obj": page_obj, "query": query, "sort": sort,
        "form_title": title if not selected_id else "",
        "form_content": content if not selected_id else "",
        "note_error": error,
        "total_notes": owned.count(),
    })
    if error:
        response.status_code = 400
    return response

@never_cache
@require_http_methods(["DELETE"])
def hr_notepad_delete(request, pk):
    user_id = request.session.get("user_id")
    if not user_id or request.session.get("position") != "hr":   # check your HR value
        return JsonResponse({"ok": False, "message": "Please sign in again."}, status=403)
    user = get_object_or_404(User, pk=user_id)
    note = get_object_or_404(Notepad, pk=pk, user=user)
    note_title = note.title
    note.delete()

    _create_hr_notification(
        recipient=user,
        kind="notepad",
        title="Note Deleted",
        message=f"{note_title} was deleted successfully.",
        url=reverse("hr_notepad"),
    )
    return JsonResponse({"ok": True, "message": "Note deleted successfully."})

def _hr_meet_denied(request, message="HR access required."):
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": False, "message": message}, status=403)
    return HttpResponseForbidden(message)


def _hr_meet_gate(request):
    """Returns (hr_user, scope, error_response)."""
    hr = _hr_user(request)
    if hr is None:
        return None, None, _hr_meet_denied(request)
    scope = _hr_scope(hr)
    if scope is None:
        return hr, None, _hr_meet_denied(request, "No branch is assigned to your account.")
    return hr, scope, None


def _hr_meet_people(scope):

    roles = (
        Q(job_Position__iexact="Team Lead")
        | Q(job_Position__iexact="Team Member")
    )

    people = User.objects.annotate(
        meeting_role=Lower(Trim("job_Position"))
    )

    # Head Office HR can invite other HR users.
    if scope["head"]:
        roles |= Q(
            meeting_role__in=[
                "hr",
                "hr_team",
                "hr team"
            ]
        )

    people = people.filter(
        roles,
        status__iexact="active"
    ).select_related(
        "department",
        "branch"
    )

    # Other branch HR: own branch only.
    if not scope["head"]:
        people = people.filter(
            branch=scope["branch"]
        )

    return people.order_by(
        "branch__name",
        "name",
        "pk"
    )

def _hr_meet_notify(meeting, hr, edited=False):
    title = ("Meeting updated: " if edited else "Meeting scheduled: ") + meeting.purpose
    message = f"{meeting.purpose}\n{meeting.date:%d %b %Y} at {meeting.time:%I:%M %p}\n{meeting.meeting_link}"
    _create_hr_notification(
        recipient=hr,
        kind="meeting",
        title=title,
        message=message,
        url=reverse("hr_google_meet"),
    )
    for user in meeting.participants.all():
        role = (user.job_Position or "").strip().lower().replace("_", " ")
        if role in {"hr", "hr team"}:

            _create_hr_notification(
                recipient=user,
                kind="meeting",
                title=title,
                message=(
                    f"{meeting.purpose}\n"
                    f"{meeting.date:%d %b %Y} "
                    f"at {meeting.time:%I:%M %p}"
                ),
                url=reverse("hr_google_meet"),
            )

            continue

        if role not in {"team lead", "team member"}:
            continue
        TeamLeadNotification.objects.update_or_create(
            event_key=f"hr-meeting:{meeting.pk}:employee:{user.pk}",
            defaults={"recipient": user, "title": title[:180], "message": message, "kind": "meeting",
                      "is_read": False, "is_archived": False,
                      "url": reverse("teamlead_google_meet" if role == "team lead" else "teammember_google_meet")})


@never_cache
@require_http_methods(["GET", "POST"])
def hr_google_meet(request):
    hr, scope, denied = _hr_meet_gate(request)
    if denied:
        return denied
    eligible = _hr_meet_people(scope).exclude(
        pk=hr.pk
    )

    team_people = eligible.filter(
        Q(job_Position__iexact="Team Lead")
        | Q(job_Position__iexact="Team Member")
    )
    def fail(message, status=400):
        return JsonResponse({"ok": False, "message": message}, status=status)

    if request.method == "POST":
        action = request.POST.get("action", "create_meeting")
        if action not in {"create_meeting", "edit_meeting"}:
            return fail("Invalid meeting action.")
        purpose = request.POST.get("purpose", "").strip()
        if not purpose or len(purpose) > 255:
            return fail("Enter a meeting purpose with a maximum of 255 characters.")
        try:
            date = parse_date(request.POST.get("date", ""))
            time = parse_time(request.POST.get("time", ""))
        except (ValueError, TypeError):
            return fail("Enter a valid date and time.")
        if date is None or time is None or time.tzinfo:
            return fail("Enter a valid date and time.")
        link = request.POST.get("meeting_link", "").strip()
        if not _master_meet_link(link):
            return fail("Enter a valid https://meet.google.com/... meeting link.")

        mode = request.POST.get(
            "participant_type", ""
        )

        # All Team Leads & Team Members
        if mode == "all":

            employees = list(team_people)

        # All HR, Team Leads & Team Members
        elif mode == "all_with_hr":

            if not scope["head"]:
                return fail(
                    "Head Office access required.",
                    403
                )

            employees = list(eligible)

        # Team Leads Only
        elif mode == "leads":

            employees = list(
                team_people.filter(
                    job_Position__iexact="Team Lead"
                )
            )

        # Department Wise
        elif mode == "department":

            try:
                department = int(
                    request.POST.get(
                        "department_id", ""
                    )
                )

            except (TypeError, ValueError):
                return fail(
                    "Choose a valid department."
                )

            employees = list(
                team_people.filter(
                    department_id=department
                )
            )

        # Selected Participants
        elif mode == "selected":

            try:
                ids = set(
                    map(
                        int,
                        request.POST.getlist(
                            "participants"
                        )
                    )
                )

            except (TypeError, ValueError):
                return fail(
                    "Choose valid participants."
                )

            employees = list(
                eligible.filter(pk__in=ids)
            )

            if (
                any(i <= 0 for i in ids)
                or len(employees) != len(ids)
            ):
                return fail(
                    "A selected participant is unavailable or outside your branch."
                )

        else:
            return fail(
                "Invalid participant selection."
            )

        if not employees:
            return fail(
                "Choose at least one participant."
            )

        scheduled = timezone.make_aware(datetime.combine(date, time), timezone.get_current_timezone())
        if action == "create_meeting" and scheduled <= timezone.now():
            return fail("Choose a future meeting date and time.")
        with transaction.atomic():
            if action == "edit_meeting":
                try:
                    pk = int(request.POST.get("meeting_id", ""))
                except (TypeError, ValueError):
                    return fail("Invalid meeting ID.")
                # HR can only change meetings that this HR created.
                meeting = GoogleMeeting.objects.select_for_update().filter(pk=pk, created_by=hr).first()
                if meeting is None:
                    return fail("Meeting no longer exists.", 404)
                if meeting.meeting_status == "ended":
                    return fail("An ended meeting cannot be edited.")
                if (meeting.date != date or meeting.time != time) and scheduled <= timezone.now():
                    return fail("Choose a future time when rescheduling.")
            else:
                meeting = GoogleMeeting(created_by=hr)
            meeting.purpose, meeting.date, meeting.time, meeting.meeting_link = purpose, date, time, link
            meeting.save()
            meeting.participants.set(employees)
            prefix = f"hr-meeting:{meeting.pk}:"
            keys = {f"{prefix}employee:{u.pk}" for u in employees}
            TeamLeadNotification.objects.filter(event_key__startswith=prefix) \
                .exclude(event_key__in=keys).update(is_archived=True)
            _hr_meet_notify(meeting, hr, edited=action == "edit_meeting")
            _queue_google_meet_windows_push(
                meeting.pk,
                edited=(action == "edit_meeting"),
                notify_master_admin=True,
            )
        return JsonResponse({"ok": True,
            "message": "Meeting updated successfully." if action == "edit_meeting" else "Meeting scheduled successfully.",
            "id": meeting.pk}, status=200 if action == "edit_meeting" else 201)

    meetings = list(
        GoogleMeeting.objects.filter(
            Q(created_by=hr) | Q(participants=hr)
        )
        .distinct()
        .prefetch_related("participants")
    )
    now = timezone.now()

    def priority(meeting):
        start = meeting.scheduled_datetime
        if start + timedelta(hours=1) <= now:
            return (2, -start.timestamp(), -meeting.pk)
        return (0 if start <= now else 1, start.timestamp(), -meeting.pk)

    meetings.sort(key=priority)
    for meeting in meetings:
        people = list(meeting.participants.all())
        meeting.participant_ids = ",".join(str(u.pk) for u in people)
        meeting.participant_names = ", ".join(u.name for u in people)
        meeting.participant_total = len(people)
    return render(request, "hr/hr_google_meet.html", {
        "current_user": hr, "hr_active": "google_meet",
        "is_head": scope["head"], "branch_name": scope["branch"].name,
        "meetings": meetings, "team_members": list(eligible),
        "departments": Department.objects.filter(
            pk__in=team_people.values_list(
                "department_id",
                flat=True
            )
        ).order_by("name"),   
          })


@never_cache
@require_http_methods(["DELETE"])
def hr_google_meet_delete(request, pk):
    hr, scope, denied = _hr_meet_gate(request)
    if denied:
        return denied
    with transaction.atomic():
        meeting = GoogleMeeting.objects.select_for_update().filter(pk=pk, created_by=hr).first()
        if meeting is None:
            return JsonResponse({"ok": False, "message": "Meeting no longer exists."}, status=404)
        TeamLeadNotification.objects.filter(event_key__startswith=f"hr-meeting:{meeting.pk}:").update(is_archived=True)
        _create_hr_notification(
            recipient=hr,
            kind="meeting",
            title="Meeting cancelled",
            message=f"{meeting.purpose} was cancelled.",
            url=reverse("hr_google_meet"),
        )
        meeting.delete()
    return JsonResponse({"ok": True, "message": "Meeting removed from the portal."})

@never_cache
def hr_profile(request):
    current_user = _hr_user(request)

    if current_user is None:
        return HttpResponseForbidden(
            "You do not have access to this HR page."
        )

    if request.method == "POST":

        action = request.POST.get("action")

        # PROFILE IMAGE UPLOAD
        if action == "upload_profile_image":

            image = request.FILES.get("profile_image")

            if not image:
                return JsonResponse({
                    "success": False,
                    "error": "Please select a profile image."
                }, status=400)

            if not (image.content_type or "").startswith("image/"):
                return JsonResponse({
                    "success": False,
                    "error": "Please upload a valid image."
                }, status=400)

            if image.size > 5 * 1024 * 1024:
                return JsonResponse({
                    "success": False,
                    "error": "Image size must be below 5 MB."
                }, status=400)

            try:
                current_user.profile_image = image

                current_user.save(
                    update_fields=["profile_image"]
                )

                return JsonResponse({
                    "success": True,
                    "image_url": current_user.profile_image.url
                })

            except Exception:
                import logging

                logging.getLogger(__name__).exception(
                    "HR profile image upload failed"
                )

                return JsonResponse({
                    "success": False,
                    "error": "Unable to save profile image."
                }, status=500)

        # EDIT PROFILE DETAILS
        elif action == "edit_profile":

            name = request.POST.get("name", "").strip()
            email = request.POST.get("email", "").strip()
            phone = request.POST.get("phone", "").strip()

            if not name or not email:
                messages.error(
                    request,
                    "Name and email are required."
                )
                return redirect("hr_profile")

            if User.objects.filter(email=email).exclude(
                pk=current_user.pk
            ).exists():

                messages.error(
                    request,
                    "This email address is already in use."
                )
                return redirect("hr_profile")

            current_user.name = name
            current_user.email = email
            current_user.phone = phone or None

            current_user.save(
                update_fields=["name", "email", "phone"]
            )

            messages.success(
                request,
                "Profile updated successfully."
            )

            return redirect("hr_profile")

    # GET PROFILE PAGE
    response = render(
        request,
        "hr/hr_profile.html",
        {
            "current_user": current_user,
            "hr_active": "profile",
        }
    )

    response["Cache-Control"] = (
        "no-store, no-cache, must-revalidate, max-age=0"
    )
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"

    return response

def _hr_task_denied(request, message="HR access required."):
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": False, "message": message}, status=403)
    return HttpResponseForbidden(message)


def _hr_task_gate(request):
    """Returns (hr_user, scope, error_response)."""
    hr = _hr_user(request)
    if hr is None:
        return None, None, _hr_task_denied(request)
    scope = _hr_scope(hr)
    if scope is None:
        return hr, None, _hr_task_denied(request, "No branch is assigned to your account.")
    return hr, scope, None


def _hr_task_people(scope):
    """Team Leads + Team Members. Kochi (head office) HR -> all branches; others -> own branch."""
    people = User.objects.annotate(task_role=Lower(Trim("job_Position"))).filter(
        task_role__in=["team lead", "team_lead", "team member", "team_member"]
    ).select_related("department", "branch").order_by("name", "pk")
    return people if scope["head"] else people.filter(branch=scope["branch"])


def _hr_task_in_scope(task, scope):
    return scope["head"] or task.assigned_to.branch_id == scope["branch"].pk


class HRTaskForm(MasterAdminTaskForm):
    """Same validation as Master Admin; assignee limited to HR's scope."""

    def __init__(self, *args, scope=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assigned_to"].queryset = _hr_task_people(scope)


def _hr_task_notify(hr, task, action, before=None):

    # HR in-app confirmation.
    _create_hr_notification(
        recipient=hr,
        kind="task",
        title=f"Task {action}",
        message=f"{task.title} was {action} successfully.",
        url=reverse("hr_tasks"),
    )

    # Current and previous assignees.
    recipients = {task.assigned_to_id}

    if before and before.get("assigned_to"):
        recipients.add(before["assigned_to"])

    assignees = User.objects.filter(
        pk__in=recipients
    )

    # Notify related Team Leads for Team Member tasks.
    for assignee in assignees:

        role = (
            str(assignee.job_Position or "")
            .strip()
            .lower()
            .replace("_", " ")
        )

        if role == "team member" and assignee.branch_id:

            leads = User.objects.annotate(
                r=Lower(Trim("job_Position"))
            ).filter(
                branch_id=assignee.branch_id,
                r__in=["team lead", "team_lead"],
            )

            if assignee.team_id:
                leads = leads.filter(
                    team_id=assignee.team_id
                )

            elif assignee.department_id:
                leads = leads.filter(
                    department_id=assignee.department_id
                )

            else:
                continue

            recipients.update(
                leads.values_list("pk", flat=True)
            )

    # Do not notify the HR actor.
    recipients.discard(hr.pk)

    people = User.objects.annotate(
        r=Lower(Trim("job_Position"))
    ).filter(
        pk__in=recipients,
        r__in=[
            "team lead",
            "team_lead",
            "team member",
            "team_member",
        ],
    )

    for person in people:

        page = (
            "teamlead_task"
            if person.r in {"team lead", "team_lead"}
            else "teammember_task"
        )

        TeamLeadNotification.objects.create(
            recipient=person,
            kind="task",
            title=f"Task {action}",
            message=(
                f"HR {hr.name} {action} "
                f"task #{task.pk}: {task.title}"
            ),
            url=reverse(page),
        )

    # Master Admin Windows Notification.
    _queue_hr_task_master_admin_push(
        hr, task, action
    )

def _queue_hr_task_master_admin_push(hr, task, action):

    import logging

    from uuid import uuid4
    from django.contrib.auth import get_user_model
    from django.db import transaction

    from .master_chat_identity import master_chat_user
    from .components.windows_push.delivery import (
        send_windows_push,
    )

    logger = logging.getLogger(__name__)

    task_id = task.pk
    task_title = task.title
    hr_name = hr.name

    event_id = uuid4().hex

    def deliver():

        admins = get_user_model().objects.filter(
            is_active=True,
            is_superuser=True,
        )

        for admin in admins.iterator():

            try:
                recipient = master_chat_user(
                    admin,
                    create=False,
                )

                if recipient is None:
                    continue

                result = send_windows_push(
                    recipient=recipient,
                    portal="master_admin",
                    title=f"Task {action.title()} by HR",
                    message=(
                        f"{hr_name} {action} "
                        f"task #{task_id}: {task_title}"
                    ),
                    url=reverse("master_admin_tasks"),
                    tag=(
                        f"hr-task-{task_id}-"
                        f"{action}-{event_id}-{admin.pk}"
                    ),
                )

                logger.info(
                    "HR Task Master Admin Push %s: %s",
                    task_id,
                    result,
                )

            except Exception:
                logger.exception(
                    "HR Task Master Admin Push failed: %s",
                    task_id,
                )

    transaction.on_commit(deliver)

@never_cache
@require_http_methods(["GET", "POST"])
def hr_tasks(request):
    hr, scope, denied = _hr_task_gate(request)
    if denied:
        return denied
    if request.method == "POST":
        form = HRTaskForm(request.POST, scope=scope)
        if not form.is_valid():
            return JsonResponse({"ok": False, "message": "Please correct the highlighted fields.",
                                 "errors": form.errors.get_json_data()}, status=400)
        with transaction.atomic():
            task = form.save(commit=False)
            task.created_by = hr
            task.save()
            _hr_task_notify(hr, task, "created")
        return JsonResponse({"ok": True, "message": "Task assigned successfully.", "id": task.pk}, status=201)

    tasks = Task.objects.select_related("assigned_to__department", "assigned_to__branch", "created_by").annotate(
        task_role=Lower(Trim("assigned_to__job_Position")))
    if not scope["head"]:
        tasks = tasks.filter(assigned_to__branch=scope["branch"])
    branch = request.GET.get("branch", "") if scope["head"] else ""
    if branch.isdigit():
        tasks = tasks.filter(assigned_to__branch_id=int(branch))
    else:
        branch = ""
    tab = request.GET.get("tab", "all")
    if tab not in {"all", "leads", "members"}:
        tab = "all"
    if tab == "leads":
        tasks = tasks.filter(task_role__in=["team lead", "team_lead"])
    elif tab == "members":
        tasks = tasks.filter(task_role__in=["team member", "team_member"])
    query = request.GET.get("q", "").strip()[:200]
    if query:
        tasks = tasks.filter(Q(title__icontains=query) | Q(description__icontains=query)
            | Q(assigned_to__name__icontains=query) | Q(created_by__name__icontains=query))
    state = request.GET.get("status", "")
    if state in dict(Task.STATUS_CHOICES):
        tasks = tasks.filter(status=state)
    else:
        state = ""
    counts = dict(tasks.order_by().values_list("status").annotate(total=Count("pk")))
    page = Paginator(tasks.order_by("-created_at", "-pk"), 20).get_page(request.GET.get("page"))
    items = list(page.object_list)
    creators = {}
    for audit in MasterAdminTaskAudit.objects.filter(
            action="created", task_number__in=[i.pk for i in items]).order_by("pk"):
        creators.setdefault(audit.task_number, audit.actor_name)
    data = []
    for item in items:
        item.creator_label = (item.created_by.name if item.created_by else
            "Master Admin: " + creators[item.pk] if item.pk in creators else "Not recorded")
        item.assignee_label = item.assigned_to.name + (
            f" · {item.assigned_to.branch.name}" if scope["head"] and item.assigned_to.branch_id else "")
        data.append({"id": item.pk, **_master_task_snapshot(item), "assignee": item.assignee_label,
                     "creator": item.creator_label})
    page.object_list = items
    params = request.GET.copy()
    for key in ("page", "fragment", "tab", "team"):
        params.pop(key, None)
    people = list(_hr_task_people(scope))

    def label(p):
        base = f"{p.name} — {p.job_Position}"
        return base + (f" · {p.branch.name}" if scope["head"] and p.branch_id else "")

    return render(request, "hr/hr_tasks.html", {
        "current_user": hr, "hr_active": "tasks",
        "is_head": scope["head"], "branch_name": scope["branch"].name,
        "branches": Branch.objects.filter(is_active=True).order_by("-is_head_office", "name") if scope["head"] else [],
        "selected_branch": branch,
        "task_tab": tab, "query": query, "selected_status": state, "people": people,
        "people_data": [{"id": p.pk, "label": label(p), "branch": p.branch_id} for p in people],
        "page_obj": page, "task_items": data, "filter_params": params.urlencode(),
        "total_tasks": sum(counts.values()), "pending_tasks": counts.get("pending", 0),
        "in_progress_tasks": counts.get("in_progress", 0), "completed_tasks": counts.get("completed", 0),
    })


@never_cache
@require_POST
def hr_task_update(request, pk):
    hr, scope, denied = _hr_task_gate(request)
    if denied:
        return denied
    with transaction.atomic():
        task = Task.objects.select_for_update().filter(pk=pk).first()
        if task is None or not _hr_task_in_scope(task, scope):
            return JsonResponse({"ok": False, "message": "Task no longer exists."}, status=404)
        before = _master_task_snapshot(task)
        data = request.POST.copy()
        if data.get("mode") == "status":
            status = data.get("status")
            data = {**before, "status": status,
                    "progress": {"pending": 0, "in_progress": 50, "completed": 100}.get(status, task.progress)}
        form = HRTaskForm(data, instance=task, scope=scope)
        if not form.is_valid():
            return JsonResponse({"ok": False, "message": "Please correct the highlighted fields.",
                                 "errors": form.errors.get_json_data()}, status=400)
        task = form.save()
        if before != _master_task_snapshot(task):
            _hr_task_notify(hr, task, "updated", before)
    return JsonResponse({"ok": True, "message": "Task updated successfully."})


@never_cache
@require_http_methods(["DELETE"])
def hr_task_delete(request, pk):
    from django.db.models.deletion import ProtectedError, RestrictedError
    hr, scope, denied = _hr_task_gate(request)
    if denied:
        return denied
    try:
        with transaction.atomic():
            task = Task.objects.select_for_update().filter(pk=pk).first()
            if task is None or not _hr_task_in_scope(task, scope):
                return JsonResponse({"ok": False, "message": "Task no longer exists. Refresh the task list."}, status=404)
            _hr_task_notify(hr, task, "deleted", _master_task_snapshot(task))
            task.delete()
    except (ProtectedError, RestrictedError):
        return JsonResponse({"ok": False, "message": "This task is linked to protected records and cannot be deleted."}, status=409)
    return JsonResponse({"ok": True, "message": "Task deleted successfully.", "id": pk})

HR_REPORT_MODELS = {"morning": MorningReport, "evening": EveningReport}
HR_REPORT_TEXT_LIMIT = 5000
HR_REPORT_ROW_CAP = 500          # max rows loaded per report type per request


def _hr_report_denied(request, message="HR access required."):
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": False, "message": message}, status=403)
    return HttpResponseForbidden(message)


def _hr_report_date(raw, default):
    try:
        return parse_date(raw or "") or default
    except ValueError:          # e.g. 2026-02-30
        return default

def _hr_report_submit(request, hr):
    """HR can submit multiple morning/evening reports."""

    def fail(message, status=400):
        return JsonResponse(
            {"ok": False, "message": message},
            status=status
        )

    kind = request.POST.get("report_type", "")

    if kind not in HR_REPORT_MODELS:
        return fail("Choose Morning or Evening report.")

    model = HR_REPORT_MODELS[kind]

    text = (request.POST.get("report_text") or "").strip()

    if not text:
        return fail("Please write your report.")

    if len(text) > HR_REPORT_TEXT_LIMIT:
        return fail(
            f"Report must be {HR_REPORT_TEXT_LIMIT} characters or fewer."
        )

    status = request.POST.get("status", "Pending")

    if status not in dict(model.STATUS_CHOICES):
        return fail("Invalid status.")

    model.objects.create(
        user=hr,
        department=hr.department.name if hr.department_id else "HR",
        team=hr.team.name if hr.team_id else "-",
        report_text=text,
        status=status,
    )
    _create_hr_notification(
        recipient=hr,
        kind="report",
        title=f"{kind.title()} report submitted",
        message=f"Your {kind} report was submitted successfully.",
        url=reverse("hr_reports"),
    )

    return JsonResponse({
        "ok": True,
        "message": f"{kind.title()} report submitted successfully."
    }, status=201)

@never_cache
@require_http_methods(["GET", "POST"])
def hr_reports(request):
    hr = _hr_user(request)
    if hr is None:
        return _hr_report_denied(request)

    if request.method == "POST":
        return _hr_report_submit(request, hr)

    scope = _hr_scope(hr)                    # None when HR has no branch
    is_head = bool(scope and scope["head"])  # Kochi / head office HR

    tab = request.GET.get("tab", "my")
    if tab not in {"my", "leads", "members"}:
        tab = "my"
    kind = request.GET.get("type", "")
    if kind not in HR_REPORT_MODELS:
        kind = ""

    today = timezone.localdate()
    default_from = today - timedelta(days=30) if tab == "my" else today
    date_from = _hr_report_date(request.GET.get("from"), default_from)
    date_to = _hr_report_date(request.GET.get("to"), today)
    if date_from > date_to:
        date_from, date_to = date_to, date_from

    export = request.GET.get("export", "")
    if export == "daily":
        date_from = date_to = today
    elif export == "monthly":
        from calendar import monthrange
        from datetime import datetime
        try:
            selected = datetime.strptime(request.GET.get("month", ""), "%Y-%m").date()
        except ValueError:
            return JsonResponse({"error": "Select a valid month and year."}, status=400)
        date_from = selected.replace(day=1)
        date_to = selected.replace(day=monthrange(selected.year, selected.month)[1])

    # ---- Who's reports may this HR see?  (enforced here, on the server) ----
    branch = department = query = ""
    if tab == "my":
        people = User.objects.filter(pk=hr.pk)
    elif scope is None:
        people = User.objects.none()
    else:
        # _hr_recipient_base: Kochi HR -> all branches, other HR -> own branch only.
        people = _hr_recipient_base(scope).filter(
            job_Position__iexact="Team Lead" if tab == "leads" else "Team Member")
        branch = request.GET.get("branch", "") if is_head else ""   # only head office may filter by branch
        if branch.isdigit():
            people = people.filter(branch_id=int(branch))
        else:
            branch = ""
        department = request.GET.get("department", "")
        if department.isdigit():
            people = people.filter(department_id=int(department))
        else:
            department = ""
        query = request.GET.get("q", "").strip()[:200]
        if query:
            people = people.filter(Q(name__icontains=query) | Q(employee_id__icontains=query))

    state = request.GET.get("status", "")
    if state not in {"Pending", "In Progress", "Completed"}:
        state = ""

    people_ids = people.order_by().values("pk")
    rows = []
    for key, model in HR_REPORT_MODELS.items():
        if kind and kind != key:
            continue
        reports = model.objects.filter(
            user__in=people_ids,
            created_at__date__range=(date_from, date_to),
        ).select_related("user__branch", "user__department")
        if state:
            reports = reports.filter(status=state)
        reports = reports.order_by("-created_at", "-pk")
        if export not in {"daily", "monthly"}:
            reports = reports[:HR_REPORT_ROW_CAP]
        for r in reports:
            rows.append({
                "id": r.pk,
                "kind": key,
                "kind_label": key.title(),
                "name": r.user.name,
                "role": r.user.job_Position,
                "branch": r.user.branch.name if r.user.branch_id else "-",
                "department": r.department,
                "team": r.team,
                "text": r.report_text,
                "status": r.status,
                "created_at": r.created_at,
            })
    rows.sort(key=lambda row: row["created_at"], reverse=True)

    if export in {"daily", "monthly"}:
        from openpyxl import Workbook
        from django.http import HttpResponse
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Reports"
        sheet.append(["Date", "Name", "Role", "Branch", "Department", "Team", "Type", "Report", "Status"])
        for row in rows:
            sheet.append([timezone.localtime(row["created_at"]).strftime("%Y-%m-%d %H:%M"), row["name"], row["role"], row["branch"], row["department"], row["team"], row["kind_label"], row["text"], row["status"]])
            for cell in sheet[sheet.max_row]:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        label = today.isoformat() if export == "daily" else date_from.strftime("%Y-%m")
        response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        response["Content-Disposition"] = f'attachment; filename="hr_{tab}_{export}_{label}.xlsx"'
        workbook.save(response)
        return response

    counts = Counter(row["status"] for row in rows)
    page = Paginator(rows, 25).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)

    return render(request, "hr/hr_reports.html", {
        "current_user": hr, "hr_active": "reports",
        "tab": tab, "page_obj": page,
        "export_month": request.GET.get("month") or today.strftime("%Y-%m"),
        "no_branch": scope is None,
        "is_head": is_head,
        "branch_name": scope["branch"].name if scope else "",
        "branches": Branch.objects.filter(is_active=True).order_by("-is_head_office", "name") if is_head else [],
        "departments": Department.objects.order_by("name"),
        "selected_branch": branch, "selected_department": department,
        "selected_type": kind, "selected_status": state, "query": query,
        "date_from": date_from.isoformat(), "date_to": date_to.isoformat(),
        "total_reports": len(rows),
        "pending_reports": counts.get("Pending", 0),
        "in_progress_reports": counts.get("In Progress", 0),
        "completed_reports": counts.get("Completed", 0),
        "filter_params": params.urlencode(),
    })




@never_cache
def hr_group_chat_view(request, group_id):
    import logging

    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer

    from .chat_receipts import broadcast_chat_activity
    from .member_chat_actions import chat_action

    user_id = request.session.get("user_id")

    position = (
        str(request.session.get("position", ""))
        .strip()
        .lower()
        .replace(" ", "_")
    )

    if not user_id or position != "hr":
        return redirect("index")

    current_user = get_object_or_404(
        User,
        pk=user_id,
        job_Position__iexact="HR",
    )

    group = get_object_or_404(Group, pk=group_id)

    membership = get_object_or_404(
        GroupMember,
        group=group,
        user=current_user,
    )

    can_manage = (
        group.created_by_id == current_user.pk
        or membership.role == "admin"
    )

    def member_state():
        current_membership = GroupMember.objects.filter(
            group=group,
            user=current_user,
        ).first()

        permitted = bool(
            current_membership
            and (
                group.created_by_id == current_user.pk
                or current_membership.role == "admin"
            )
        )

        entries = list(
            GroupMember.objects.filter(group=group)
            .select_related("user")
            .order_by("user__name", "pk")
        )

        available_users = []

        if permitted:
            available_users = [
                {
                    "id": person.pk,
                    "name": person.name,
                }
                for person in User.objects.exclude(
                    group_memberships__group=group
                ).order_by("name", "pk")
            ]

        return {
            "ok": True,
            "can_manage": permitted,
            "count": len(entries),
            "members": [
                {
                    "id": entry.user_id,
                    "name": entry.user.name,
                    "role": entry.role,
                    "is_creator": (
                        entry.user_id == group.created_by_id
                    ),
                    "is_self": (
                        entry.user_id == current_user.pk
                    ),
                    "profile": (
                        entry.user.profile_image.url
                        if entry.user.profile_image
                        else None
                    ),
                }
                for entry in entries
            ],
            "all_users": available_users,
        }

    def notify_members():
        layer = get_channel_layer()

        if layer:
            try:
                async_to_sync(layer.group_send)(
                    f"group_{group.pk}",
                    {"type": "chat_change"},
                )
            except Exception:
                logging.getLogger(__name__).exception(
                    "Group membership update delivery failed."
                )

        async_to_sync(broadcast_chat_activity)(
            True,
            group.pk,
        )

    if request.method == "POST":
        action = request.POST.get("action", "")

        if action == "create_group":
            return _member_chat_create_group(
                request,
                current_user,
                group_view_name="hr_group_chat_view",
            )

        if action in {
            "edit_message",
            "delete_for_me",
            "delete_for_everyone",
            "clear_chat",
        }:
            return chat_action(
                request,
                current_user,
                group,
                group=True,
            )

        if action not in {
            "add_member",
            "remove_member",
            "make_admin",
            "remove_admin",
        }:
            return _member_chat_error("Invalid action.")

        if not can_manage:
            return _member_chat_error(
                "Only the group creator or an admin "
                "can manage members.",
                403,
            )

        try:
            target_id = int(
                request.POST.get("user_id", "")
            )
        except (ValueError, TypeError):
            return _member_chat_error(
                "Select a valid member."
            )

        with transaction.atomic():
            locked_group = (
                Group.objects.select_for_update()
                .get(pk=group.pk)
            )

            membership = get_object_or_404(
                GroupMember,
                group=group,
                user=current_user,
            )

            if (
                locked_group.created_by_id != current_user.pk
                and membership.role != "admin"
            ):
                return _member_chat_error(
                    "You no longer have permission "
                    "to manage this group.",
                    403,
                )

            if action == "add_member":
                target_user = get_object_or_404(
                    User,
                    pk=target_id,
                )

                _, created = (
                    GroupMember.objects.get_or_create(
                        group=group,
                        user=target_user,
                    )
                )

                notice = (
                    f"{target_user.name} added to the group."
                    if created
                    else f"{target_user.name} is already a member."
                )

            else:
                target = get_object_or_404(
                    GroupMember.objects.select_related("user"),
                    group=group,
                    user_id=target_id,
                )

                if target_id == locked_group.created_by_id:
                    return _member_chat_error(
                        "The group creator cannot be "
                        "removed or demoted."
                    )

                if target_id == current_user.pk:
                    return _member_chat_error(
                        "You cannot remove yourself or "
                        "change your own admin role here."
                    )

                if action == "remove_member":
                    member_count = (
                        GroupMember.objects.filter(
                            group=group
                        ).count()
                    )

                    if member_count <= 2:
                        return _member_chat_error(
                            "Keep at least two people "
                            "in the group."
                        )

                    name = target.user.name
                    target.delete()

                    notice = (
                        f"{name} removed from the group."
                    )

                else:
                    target.role = (
                        "admin"
                        if action == "make_admin"
                        else "member"
                    )

                    target.save(update_fields=["role"])

                    notice = (
                        f"{target.user.name} is now an admin."
                        if action == "make_admin"
                        else (
                            "Admin access removed for "
                            f"{target.user.name}."
                        )
                    )

            transaction.on_commit(notify_members)

        return JsonResponse({
            **member_state(),
            "message": notice,
        })

    if request.GET.get("members") == "1":
        return JsonResponse(member_state())

    messages_qs = (
        GroupMessage.objects.filter(group=group)
        .exclude(hidden_for=current_user)
        .select_related("sender")
        .order_by("timestamp", "pk")
    )

    if request.GET.get("messages") == "1":
        return JsonResponse({
            "ok": True,
            "items": [
                _member_chat_payload(message, True)
                for message in messages_qs
            ],
        })

    context = _member_chat_context(current_user)

    context.update({
        "user_role": "hr",
        "group": group,
        "messages": messages_qs,
        "members": (
            GroupMember.objects.filter(group=group)
            .select_related("user")
            .order_by("user__name", "pk")
        ),
        "all_users": (
            User.objects.exclude(
                group_memberships__group=group
            ).order_by("name", "pk")
        ),
        "can_manage_group": can_manage,
    })

    return render(
        request,
        "hr/hr_group_chat.html",
        context,
    )



@never_cache
def hr_chat_room(request, user_id):
    from .member_chat_actions import chat_action

    session_user_id = request.session.get("user_id")

    position = (
        str(request.session.get("position", ""))
        .strip()
        .lower()
        .replace(" ", "_")
    )

    if not session_user_id or position != "hr":
        return redirect("index")

    current_user = get_object_or_404(
        User,
        pk=session_user_id,
        job_Position__iexact="HR",
    )

    other_user = get_object_or_404(
        User,
        pk=user_id,
    )

    if current_user.pk == other_user.pk:
        return redirect("hr_chat")

    room = (
        Conversation.objects.filter(
            Q(user1=current_user, user2=other_user)
            | Q(user1=other_user, user2=current_user)
        )
        .order_by("pk")
        .first()
    )

    if room is None:
        first, second = sorted(
            [current_user, other_user],
            key=lambda person: person.pk,
        )

        room, _ = Conversation.objects.get_or_create(
            user1=first,
            user2=second,
        )

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "create_group":
            return _member_chat_create_group(
                request,
                current_user,
                group_view_name="hr_group_chat_view",
            )

        return chat_action(
            request,
            current_user,
            room,
            group=False,
        )

    messages_qs = (
        room.messages
        .exclude(hidden_for=current_user)
        .select_related("sender")
        .order_by("created_at", "pk")
    )

    if request.GET.get("messages") == "1":
        return JsonResponse({
            "ok": True,
            "items": [
                _member_chat_payload(message)
                for message in messages_qs
            ],
        })

    context = _member_chat_context(current_user)

    context.update({
        "user_role": "hr",
        "room": room,
        "other_user": other_user,
        "messages": messages_qs,
    })

    return render(
        request,
        "hr/hr_chat_room.html",
        context,
    )

@never_cache
def hr_chat(request):
    from django.db import transaction

    current_user = _hr_user(request)
    if current_user is None:
        return HttpResponseForbidden("You do not have access to this HR page.")

    if request.method == "POST":
        if request.POST.get("action") == "create_group":
            return _member_chat_create_group(
                request,
                current_user,
                group_view_name="hr_group_chat_view",
            )

        return _member_chat_error("Invalid action.")

    context = {
        "current_user": current_user,
        "hr_active": "chat",
        "user": current_user,
        "users": User.objects.exclude(
            pk=current_user.pk
        ).order_by("name", "pk"),
        "groups": Group.objects.filter(
            memberships__user=current_user
        ).distinct().order_by("name"),
        "user_role": "hr",
    }

    return render(request, "hr/hr_chat.html", context)


from datetime import datetime
from urllib.parse import urlencode
 
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
 
# Status tabs. "all" shows every status. The Status dropdown in the filter bar
# and the tabs both use the same ?tab= value.
LEAVE_TABS = {"pending": "Pending", "approved": "Approved", "rejected": "Rejected", "all": None}
HR_FILTER_KEYS = ("q", "from", "to")
HR_LEAVE_PAGE_SIZE = 20
 
 
def _hr_leave_date(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None
 
 
def _hr_leave_filters(params):
    """Read + validate search and dates from a QueryDict. Bad values are dropped."""
    f = {"q": params.get("q", "").strip()[:200], "from": "", "to": ""}
    d_from = _hr_leave_date(params.get("from"))
    d_to = _hr_leave_date(params.get("to"))
    if d_from and d_to and d_from > d_to:
        d_from, d_to = d_to, d_from
    f["from"] = d_from.isoformat() if d_from else ""
    f["to"] = d_to.isoformat() if d_to else ""
    return f
 
 
def _apply_hr_leave_filters(qs, f):
    if f["q"]:
        qs = qs.filter(Q(user__name__icontains=f["q"]) | Q(user__employee_id__icontains=f["q"]))
    if f["from"]:                                   # leave ends on/after "from"
        qs = qs.filter(to_date__gte=f["from"])
    if f["to"]:                                     # leave starts on/before "to"
        qs = qs.filter(from_date__lte=f["to"])
    return qs
 
 
def _leave_back(tab="pending", qs=""):
    """Redirect to the list, keeping the HR's search/dates. Only known keys are kept."""
    params = QueryDict(qs or "")
    keep = {k: params.get(k, "") for k in HR_FILTER_KEYS if params.get(k, "")}
    keep["tab"] = tab if tab in LEAVE_TABS else "pending"
    return redirect(f"{reverse('hr_leave_management')}?{urlencode(keep)}")
 
 
@never_cache
@require_http_methods(["GET"])
def hr_leave_management(request):
    hr = _hr_user(request)
    if hr is None:
        return _hr_report_denied(request)
 
    scope = _hr_scope(hr)                      # None when HR has no branch
    branch = scope["branch"] if scope else None
 
    # Only this HR's own branch is ever queried (enforced on the server).
    if branch is None:
        base = LeaveRequest.objects.none()
    else:
        base = LeaveRequest.objects.filter(branch=branch)
    base = base.select_related("user", "actioned_by")
 
    filters = _hr_leave_filters(request.GET)
    base = _apply_hr_leave_filters(base, filters)
 
    tab = request.GET.get("tab", "pending")
    if tab not in LEAVE_TABS:
        tab = "pending"
 
    listing = base if tab == "all" else base.filter(status=LEAVE_TABS[tab])
    order = "created_at" if tab == "pending" else "-created_at"
    page = Paginator(listing.order_by(order, "-pk"), HR_LEAVE_PAGE_SIZE).get_page(request.GET.get("page"))
    leaves = list(page.object_list)
 
    if branch is not None:                     # clash warning: ALL approved leave in the branch
        approved = LeaveRequest.objects.filter(branch=branch, status="Approved")
        for leave in leaves:
            if leave.status == "Pending":
                leave.others_on_leave = (
                    approved.filter(from_date__lte=leave.to_date, to_date__gte=leave.from_date)
                    .exclude(user=leave.user).count()
                )
 
    raw = {row["status"]: row["n"] for row in base.order_by().values("status").annotate(n=Count("pk"))}
    counts = {key: raw.get(label, 0) for key, label in LEAVE_TABS.items() if label}
    counts["all"] = sum(raw.values())
 
    return render(request, "hr/hr_leave_management.html", {
        "current_user": hr, "hr_active": "leave",
        "no_branch": branch is None,
        "branch_name": branch.name if branch else "",
        "tab": tab, "leaves": leaves, "page_obj": page, "counts": counts,
        "query": filters["q"], "date_from": filters["from"], "date_to": filters["to"],
        "has_filters": any(filters.values()),
        "filter_params": urlencode({k: v for k, v in filters.items() if v}),
    })

def _notify_employee_leave_decision(leave):

    employee = leave.user

    role = (
        str(employee.job_Position or "")
        .strip()
        .lower()
        .replace(" ", "_")
    )

    if role == "team_lead":
        page = "teamlead_leave"

    elif role == "team_member":
        page = "member_leave"

    else:
        return

    if leave.status not in {"Approved", "Rejected"}:
        return

    title = f"Leave {leave.status}"

    message = (
        f"Your leave request from "
        f"{leave.from_date:%d %b %Y} to "
        f"{leave.to_date:%d %b %Y} "
        f"has been {leave.status.lower()} by HR."
    )

    TeamLeadNotification.objects.get_or_create(
        event_key=(
            f"leave-decision:{leave.pk}:"
            f"{employee.pk}:{leave.status.lower()}"
        ),
        defaults={
            "recipient": employee,
            "kind": "leave",
            "title": title,
            "message": message,
            "url": reverse(page) + "?tab=mine",
        },
    )

 
# @never_cache
# @require_POST
# def hr_leave_approve(request, pk):
#     hr = _hr_user(request)
#     if hr is None:
#         return _hr_report_denied(request)
#     scope = _hr_scope(hr)
#     if scope is None:
#         raise Http404
 
#     # 404 if the request is from another branch or already decided.
#     leave = get_object_or_404(LeaveRequest, pk=pk, branch=scope["branch"], status="Pending")
#     leave.status = "Approved"
#     leave.actioned_by = hr
#     leave.actioned_at = timezone.now()
#     leave.save(update_fields=["status", "actioned_by", "actioned_at"])
#     _create_hr_notification(
#         recipient=hr,
#         kind="leave",
#         title="Leave Approved",
#         message=f"Leave approved for {leave.user.name}.",
#         url=reverse("hr_leave_management") + "?tab=approved",
#     )
#     messages.success(request, f"Approved leave for {leave.user.name}.")
#     return _leave_back(request.POST.get("tab", "pending"), request.POST.get("qs", ""))

@never_cache
@require_POST
def hr_leave_approve(request, pk):

    hr = _hr_user(request)

    if hr is None:
        return _hr_report_denied(request)

    scope = _hr_scope(hr)

    if scope is None:
        raise Http404

    with transaction.atomic():

        leave = get_object_or_404(
            LeaveRequest.objects.select_for_update(),
            pk=pk,
            branch=scope["branch"],
            status="Pending",
        )

        leave.status = "Approved"
        leave.actioned_by = hr
        leave.actioned_at = timezone.now()

        leave.save(
            update_fields=[
                "status",
                "actioned_by",
                "actioned_at",
            ]
        )

        _create_hr_notification(
            recipient=hr,
            kind="leave",
            title="Leave Approved",
            message=(
                f"Leave approved for {leave.user.name}."
            ),
            url=(
                reverse("hr_leave_management")
                + "?tab=approved"
            ),
        )

        # Employee Windows Notification.
        _notify_employee_leave_decision(leave)

    messages.success(
        request,
        f"Approved leave for {leave.user.name}."
    )

    return _leave_back(
        request.POST.get("tab", "pending"),
        request.POST.get("qs", ""),
    )

 
# @never_cache
# @require_POST
# def hr_leave_reject(request, pk):
#     hr = _hr_user(request)
#     if hr is None:
#         return _hr_report_denied(request)
#     scope = _hr_scope(hr)
#     if scope is None:
#         raise Http404
 
#     leave = get_object_or_404(LeaveRequest, pk=pk, branch=scope["branch"], status="Pending")
#     back_tab, back_qs = request.POST.get("tab", "pending"), request.POST.get("qs", "")
#     note = request.POST.get("note", "").strip()
#     if not note:
#         messages.error(request, "Write a reason to reject this leave.")
#         return _leave_back(back_tab, back_qs)
 
#     leave.status = "Rejected"
#     leave.hr_note = note[:300]
#     leave.actioned_by = hr
#     leave.actioned_at = timezone.now()
#     leave.save(update_fields=["status", "hr_note", "actioned_by", "actioned_at"])
#     _create_hr_notification(
#         recipient=hr,
#         kind="leave",
#         title="Leave Rejected",
#         message=f"Leave rejected for {leave.user.name}.",
#         url=reverse("hr_leave_management") + "?tab=rejected",
#     )
#     messages.success(request, f"Rejected leave for {leave.user.name}.")
#     return _leave_back(back_tab, back_qs)
 

@never_cache
@require_POST
def hr_leave_reject(request, pk):

    hr = _hr_user(request)

    if hr is None:
        return _hr_report_denied(request)

    scope = _hr_scope(hr)

    if scope is None:
        raise Http404

    back_tab = request.POST.get("tab", "pending")
    back_qs = request.POST.get("qs", "")

    note = request.POST.get("note", "").strip()

    if not note:

        messages.error(
            request,
            "Write a reason to reject this leave."
        )

        return _leave_back(back_tab, back_qs)

    with transaction.atomic():

        leave = get_object_or_404(
            LeaveRequest.objects.select_for_update(),
            pk=pk,
            branch=scope["branch"],
            status="Pending",
        )

        leave.status = "Rejected"
        leave.hr_note = note[:300]
        leave.actioned_by = hr
        leave.actioned_at = timezone.now()

        leave.save(
            update_fields=[
                "status",
                "hr_note",
                "actioned_by",
                "actioned_at",
            ]
        )

        _create_hr_notification(
            recipient=hr,
            kind="leave",
            title="Leave Rejected",
            message=(
                f"Leave rejected for {leave.user.name}."
            ),
            url=(
                reverse("hr_leave_management")
                + "?tab=rejected"
            ),
        )

        # Employee Windows Notification.
        _notify_employee_leave_decision(leave)

    messages.success(
        request,
        f"Rejected leave for {leave.user.name}."
    )

    return _leave_back(back_tab, back_qs)


@never_cache
@require_http_methods(["GET", "POST"])
def hr_reminders(request):
    hr_user = _notification_hr(request)

    if hr_user is None:
        return redirect("login_view")

    # Only this HR user's reminders.
    reminders = HRReminder.objects.filter(owner=hr_user)

    if request.method == "POST":
        action = request.POST.get("action", "")
        reminder = None

        if action in {"update", "complete", "reopen"}:
            reminder = get_object_or_404(
                reminders,
                pk=request.POST.get("reminder_id"),
            )

        if action in {"complete", "reopen"}:
            reminder.is_completed = action == "complete"
            reminder.save(
                update_fields=["is_completed", "updated_at"]
            )

            response_message = (
                "Reminder completed."
                if reminder.is_completed
                else "Reminder reopened."
            )
            _create_hr_notification(
                recipient=hr_user,
                kind="reminder",
                title=(
                    "Reminder Completed"
                    if reminder.is_completed
                    else "Reminder Reopened"
                ),
                message=f"{reminder.title}: {response_message}",
                url=reverse("hr_reminders"),
            )

            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse({
                    "ok": True,
                    "id": reminder.pk,
                    "is_completed": reminder.is_completed,
                    "message": response_message,
                })

            reminder_messages.success(request, response_message)
            return redirect("hr_reminders")

        if action not in {"create", "update"}:
            reminder_messages.error(request, "Invalid reminder action.")
            return redirect("hr_reminders")

        title = request.POST.get("title", "").strip()
        description = request.POST.get("description", "").strip()

        event_at = _parse_reminder_datetime(
            request.POST.get("event_at")
        )
        remind_at = _parse_reminder_datetime(
            request.POST.get("remind_at")
        )

        if not title or len(title) > 180:
            reminder_messages.error(
                request,
                "Enter a title with a maximum of 180 characters.",
            )
            return redirect("hr_reminders")

        if event_at is None or remind_at is None:
            reminder_messages.error(
                request,
                "Enter valid event and reminder dates and times.",
            )
            return redirect("hr_reminders")

        if remind_at > event_at:
            reminder_messages.error(
                request,
                "Reminder time must be on or before the event time.",
            )
            return redirect("hr_reminders")

        if remind_at <= reminder_timezone.now():
            reminder_messages.error(
                request,
                "Choose a future reminder time.",
            )
            return redirect("hr_reminders")

        if reminder is None:
            reminder = HRReminder(owner=hr_user)

        schedule_changed = (
            reminder.pk is None
            or reminder.event_at != event_at
            or reminder.remind_at != remind_at
        )

        reminder.title = title
        reminder.description = description
        reminder.event_at = event_at
        reminder.remind_at = remind_at

        if schedule_changed:
            reminder.notified_at = None
            reminder.is_completed = False

        reminder.save()
        _create_hr_notification(
            recipient=hr_user,
            kind="reminder",
            title=(
                "Reminder Created"
                if action == "create"
                else "Reminder Updated"
            ),
            message=f"{reminder.title} was saved successfully.",
            url=reverse("hr_reminders"),
        )

        reminder_messages.success(
            request,
            "Reminder created."
            if action == "create"
            else "Reminder updated.",
        )
        return redirect("hr_reminders")
    _process_hr_reminders(owner=hr_user)

    today = reminder_timezone.localdate()

    try:
        selected_month = reminder_datetime.strptime(
            request.GET.get("month", today.strftime("%Y-%m")),
            "%Y-%m",
        ).date()
    except (ValueError, TypeError):
        selected_month = today.replace(day=1)

    month_reminders = reminders.filter(
        event_at__year=selected_month.year,
        event_at__month=selected_month.month,
    ).order_by("event_at", "id")

    calendar_items = []

    for reminder in month_reminders:
        local_event = reminder_timezone.localtime(reminder.event_at)
        local_remind = reminder_timezone.localtime(reminder.remind_at)

        calendar_items.append({
            "id": reminder.pk,
            "title": reminder.title,
            "description": reminder.description,
            "date": local_event.strftime("%Y-%m-%d"),
            "event_at": local_event.strftime("%Y-%m-%dT%H:%M"),
            "remind_at": local_remind.strftime("%Y-%m-%dT%H:%M"),
            "is_completed": reminder.is_completed,
        })

    return render(
        request,
        "hr/hr_reminders.html",
        {
            "selected_month": selected_month.strftime("%Y-%m"),
            "month_label": selected_month.strftime("%B %Y"),
            "calendar_weeks": calendar.monthcalendar(
                selected_month.year,
                selected_month.month,
            ),
            "calendar_items": calendar_items,
            "today": today.isoformat(),
            "reminders": month_reminders,
        },
    )


@never_cache
@require_http_methods(["DELETE"])
def hr_reminder_delete(request, pk):
    hr_user = _notification_hr(request)

    if hr_user is None:
        return JsonResponse(
            {"ok": False, "message": "Please sign in again."},
            status=403,
        )

    reminder = HRReminder.objects.filter(
        pk=pk,
        owner=hr_user,
    ).first()

    if reminder is None:
        return JsonResponse(
            {"ok": False, "message": "Reminder not found."},
            status=404,
        )

    reminder.delete()
    reminder_title = reminder.title
    reminder.delete()

    _create_hr_notification(
        recipient=hr_user,
        kind="reminder",
        title="Reminder Deleted",
        message=f"{reminder_title} was deleted successfully.",
        url=reverse("hr_reminders"),
    )


    return JsonResponse({
        "ok": True,
        "message": "Reminder deleted.",
    })

@never_cache
def hr_notifications(request):
    current_user = _hr_user(request)

    if current_user is None:
        return HttpResponseForbidden(
            "You do not have access to this HR page."
        )
    _process_hr_reminders(owner=current_user)

    notifications = HRNotification.objects.filter(
        recipient=current_user
    ).order_by("-created_at", "-id")
    if request.GET.get("format") == "json":

        announcement_count = (
            _hr_received_announcement_rows(current_user)
            .filter(read_at__isnull=True)
            .count()
        )

        notification_count = notifications.filter(
            is_read=False,
            is_archived=False
        ).count()

        return JsonResponse({
            "ok": True,
            "announcement_unread_count": announcement_count,
            "unread_count": notification_count,
        })

    return render(
        request,
        "hr/hr_notifications.html",
        {
            "current_user": current_user,
            "hr_active": "notifications",
            "items": notifications,
            "unread_count": notifications.filter(
                is_read=False,
                is_archived=False,
            ).count(),
        },
    )


@require_POST
def hr_notifications_read_all(request):
    current_user = _hr_user(request)

    if current_user is None:
        return HttpResponseForbidden(
            "You do not have access to this HR page."
        )

    HRNotification.objects.filter(
        recipient=current_user,
        is_read=False,
        is_archived=False,
    ).update(is_read=True)

    return redirect("hr_notifications")


@require_POST
def hr_notification_open(request, notification_id):
    current_user = _hr_user(request)

    if current_user is None:
        return HttpResponseForbidden(
            "You do not have access to this HR page."
        )

    notification = get_object_or_404(
        HRNotification,
        pk=notification_id,
        recipient=current_user,
    )

    action = request.POST.get("action", "open")

    changes = {
        "mark_read": {"is_read": True},
        "mark_unread": {"is_read": False},
        "archive": {"is_archived": True},
        "restore": {"is_archived": False},
    }

    if action in changes:
        HRNotification.objects.filter(
            pk=notification.pk,
            recipient=current_user,
        ).update(**changes[action])

        return redirect("hr_notifications")

    if action != "open":
        return redirect("hr_notifications")

    if not notification.is_read:
        notification.is_read = True
        notification.save(update_fields=["is_read"])

    if notification.url and url_has_allowed_host_and_scheme(
        notification.url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(notification.url)

    return redirect("hr_notifications")



from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

HISTORY_STATUSES = ("Pending", "Approved", "Rejected")

from datetime import datetime


def _parse_date(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None

def _leave_history_page(request, user, *, sidebar, url_name, eyebrow):
    qs = LeaveRequest.objects.select_related("user", "branch", "actioned_by")

    # ---- filters (all optional, all validated) ----
    branch = request.GET.get("branch", "")
    if branch.isdigit():
        qs = qs.filter(branch_id=int(branch))
    else:
        branch = ""

    status = request.GET.get("status", "")
    if status in HISTORY_STATUSES:
        qs = qs.filter(status=status)
    else:
        status = ""

    date_from = _parse_date(request.GET.get("from"))
    date_to = _parse_date(request.GET.get("to"))
    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from
    if date_from:                       # leave that ends on/after "from"
        qs = qs.filter(to_date__gte=date_from)
    if date_to:                         # leave that starts on/before "to"
        qs = qs.filter(from_date__lte=date_to)

    query = request.GET.get("q", "").strip()[:200]
    if query:
        qs = qs.filter(Q(user__name__icontains=query) | Q(user__employee_id__icontains=query))

    # ---- counts follow the filters ----
    counts = {row["status"]: row["n"] for row in qs.order_by().values("status").annotate(n=Count("pk"))}
    total = sum(counts.values())

    page = Paginator(qs.order_by("-created_at", "-pk"), 25).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)

    return render(request, "leave/leave_history.html", {
        "current_user": user, "user": user,
        "sidebar": sidebar, "url_name": url_name, "eyebrow": eyebrow,
        "page_obj": page, "total": total, "counts": counts,
        "branches": Branch.objects.filter(is_active=True).order_by("-is_head_office", "name"),
        "selected_branch": branch, "selected_status": status, "query": query,
        "date_from": date_from.isoformat() if date_from else "",
        "date_to": date_to.isoformat() if date_to else "",
        "filter_params": params.urlencode(),
    })



from datetime import datetime

from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

HISTORY_STATUSES = ("Pending", "Approved", "Rejected")


def _history_date(value):
    """'2026-11-28' -> date, anything else -> None."""
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _leave_history_page(request, user, *, template, sidebar, url_name, eyebrow):
    qs = LeaveRequest.objects.select_related("user", "branch", "actioned_by")

    # ---- filters (all optional, all validated) ----
    branch = request.GET.get("branch", "")
    if branch.isdigit():
        qs = qs.filter(branch_id=int(branch))
    else:
        branch = ""

    status = request.GET.get("status", "")
    if status in HISTORY_STATUSES:
        qs = qs.filter(status=status)
    else:
        status = ""

    date_from = _history_date(request.GET.get("from"))
    date_to = _history_date(request.GET.get("to"))
    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from
    if date_from:                       # leave that ends on/after "from"
        qs = qs.filter(to_date__gte=date_from)
    if date_to:                         # leave that starts on/before "to"
        qs = qs.filter(from_date__lte=date_to)

    query = request.GET.get("q", "").strip()[:200]
    if query:
        qs = qs.filter(Q(user__name__icontains=query) | Q(user__employee_id__icontains=query))

    # ---- counts follow the filters ----
    counts = {row["status"]: row["n"] for row in qs.order_by().values("status").annotate(n=Count("pk"))}
    total = sum(counts.values())

    page = Paginator(qs.order_by("-created_at", "-pk"), 25).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)

    return render(request, template, {
        "current_user": user, "user": user,
        "sidebar": sidebar, "url_name": url_name, "eyebrow": eyebrow,
        "page_obj": page, "total": total, "counts": counts,
        "branches": Branch.objects.filter(is_active=True).order_by("-is_head_office", "name"),
        "selected_branch": branch, "selected_status": status, "query": query,
        "date_from": date_from.isoformat() if date_from else "",
        "date_to": date_to.isoformat() if date_to else "",
        "filter_params": params.urlencode(),
    })

ADMIN_POSITIONS = {"management", "admin"}


def _leave_admin_user(request, level):
    """
    Master Admin -> Django login (request.user), must be a superuser.
    Admin        -> project session login (session["user_id"]) whose
                    job_Position is in ADMIN_POSITIONS.
    Returns the user, or None.
    """
    if level == "master_admin":
        u = request.user
        return u if (u.is_authenticated and u.is_active and u.is_superuser) else None

    if level == "admin":
        uid = request.session.get("user_id")
        user = User.objects.filter(pk=uid).first() if uid else None
        if user and (user.job_Position or "").strip().lower() in ADMIN_POSITIONS:
            return user
    return None


@never_cache
@require_http_methods(["GET"])          # GET only: nothing can be changed from this page
def masteradmin_leave_history(request):
    user = _leave_admin_user(request, "master_admin")
    if user is None:
        return redirect("index")
    return _leave_history_page(
        request, user,
        template="master_admin/master_admin_leave_history.html",   # <- Master Admin folder / file
        sidebar="components/master_admin_sidebar.html",   # <- your real sidebar file
        url_name="masteradmin_leave_history",
        eyebrow="CYBEXEL MASTER ADMIN PANEL",
    )


@never_cache
@require_http_methods(["GET"])
def admin_leave_history(request):
    user = _leave_admin_user(request, "admin")
    if user is None:
        return redirect("index")
    return _leave_history_page(
        request, user,
        template="admin_panel/admin_leave_history.html",         # <- Admin folder / file
        sidebar="components/admin_sidebar.html",         # <- your real sidebar file
        url_name="admin_leave_history",
        eyebrow="CYBEXEL ADMIN PANEL",
    )




# ============================================================
# DEPARTMENT REQUESTS MODULE
# ============================================================

from django.http import JsonResponse
from django.views.decorators.http import require_GET
from django.views.decorators.cache import never_cache
from django.db.models.functions import Lower, Trim, Replace
from django.db.models import Value

from .models import (
    User,
    Department,
    DepartmentRequest,
    DepartmentRequestReply,
    DepartmentRequestHistory,
    DepartmentRequestAttachment,
)


# ============================================================
# DEPARTMENT REQUESTS - ALLOWED ROLES
# ============================================================

DEPARTMENT_REQUEST_ALLOWED_ROLES = {
    "team_member",
    "team_lead",
    "accounts",
    "accounts_team",
    "hr",
    "hr_team",
    "management",
    "admin",
    "master_admin",
}


def _department_request_normalize_role(position):
    return str(position or "").strip().lower().replace(" ", "_")


# ============================================================
# DEPARTMENT REQUESTS - LOGGED IN USER
# ============================================================

def _department_request_current_user(request):

    user_id = request.session.get("user_id")
        # Master Admin identity
    if request.user.is_authenticated and request.user.is_superuser:
        return master_chat_user(
            request.user,
            create=True,
        )
    session_role = _department_request_normalize_role(
        request.session.get("position")
    )

    if not user_id:
        return None

    if session_role not in DEPARTMENT_REQUEST_ALLOWED_ROLES:
        return None

    user = User.objects.select_related(
        "department",
        "branch",
    ).filter(
        pk=user_id
    ).first()

    if user is None:
        return None

    db_role = _department_request_normalize_role(
        user.job_Position
    )

    if db_role not in DEPARTMENT_REQUEST_ALLOWED_ROLES:
        return None

    if db_role != session_role:
        return None

    return user


# ============================================================
# DEPARTMENT REQUESTS - ELIGIBLE EMPLOYEES
# ============================================================

def _department_request_eligible_employees(current_user):

    return User.objects.annotate(
        dr_normalized_role=Replace(
            Lower(Trim("job_Position")),
            Value(" "),
            Value("_"),
        )
    ).filter(
        Q(
            dr_normalized_role__in=DEPARTMENT_REQUEST_ALLOWED_ROLES,
            department__isnull=False,
        )
        |
        Q(
            dr_normalized_role="master_admin",
            master_chat_identity__account__is_active=True,
            master_chat_identity__account__is_superuser=True,
        )
    ).exclude(
        pk=current_user.pk
    ).select_related(
        "department",
        "branch",
    ).order_by(
        "name",
        "pk",
    )

# ============================================================
# DEPARTMENT REQUESTS - ALL DEPARTMENTS API
# ============================================================

@never_cache
@require_GET
def department_request_departments_api(request):

    current_user = _department_request_current_user(request)

    if current_user is None:
        return JsonResponse({
            "success": False,
            "message": "Access denied.",
        }, status=403)

    _dr_sync_master_admin_identities()

    departments = [
        {
            "id": department.id,
            "name": department.name,
        }
        for department in Department.objects.all().order_by("name")
    ]

    master_admins = _department_request_eligible_employees(
        current_user
    ).filter(
        dr_normalized_role="master_admin"
    )

    if master_admins.exists():
        departments.append({
            "id": DR_MASTER_ADMIN_DEPARTMENT_ID,
            "name": "Master Admin",
        })

    return JsonResponse({
        "success": True,
        "departments": departments,
    })

# ============================================================
# DEPARTMENT REQUESTS - DEPARTMENT EMPLOYEES API
# ============================================================

@never_cache
@require_GET
def department_request_employees_api(request):

    current_user = _department_request_current_user(request)

    if current_user is None:
        return JsonResponse({
            "success": False,
            "message": "Access denied.",
        }, status=403)

    try:
        department_id = int(
            request.GET.get("department_id")
        )

        if (
            department_id <= 0
            and department_id != DR_MASTER_ADMIN_DEPARTMENT_ID
        ):
            raise ValueError

    except (TypeError, ValueError):
        return JsonResponse({
            "success": False,
            "message": "Please select a valid department.",
        }, status=400)

    if department_id == DR_MASTER_ADMIN_DEPARTMENT_ID:

        _dr_sync_master_admin_identities()

        employees = _department_request_eligible_employees(
            current_user
        ).filter(
            dr_normalized_role="master_admin"
        )

        department_name = "Master Admin"

    else:

        department = Department.objects.filter(
            pk=department_id
        ).first()

        if department is None:
            return JsonResponse({
                "success": False,
                "message": "Department not found.",
            }, status=404)

        employees = _department_request_eligible_employees(
            current_user
        ).filter(
            department_id=department_id
        ).exclude(
            dr_normalized_role="master_admin"
        )

        department_name = department.name

    employee_list = []

    for employee in employees:

        employee_list.append({
            "id": employee.id,
            "name": employee.name,
            "employee_id": employee.employee_id,
            "job_position": employee.job_Position,
            "designation": str(employee.designation or ""),
            "department": _dr_department_name(
                employee.department,
                employee,
            ),
            "branch": (
                str(employee.branch)
                if employee.branch_id
                else ""
            ),
        })

    return JsonResponse({
        "success": True,
        "department": {
            "id": department_id,
            "name": department_name,
        },
        "employees": employee_list,
    })

# ============================================================
# DEPARTMENT REQUESTS - ATTACHMENT VALIDATION
# ============================================================

DEPARTMENT_REQUEST_MAX_FILE_SIZE = 10 * 1024 * 1024
DEPARTMENT_REQUEST_MAX_ATTACHMENTS = 5

DEPARTMENT_REQUEST_ALLOWED_EXTENSIONS = {
    ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".docx",
    ".xlsx",
    ".csv",
    ".txt",
}


def _department_request_validate_attachments(files):

    if len(files) > DEPARTMENT_REQUEST_MAX_ATTACHMENTS:
        return "Maximum 5 attachments are allowed."

    for file in files:

        extension = Path(file.name).suffix.lower()

        if extension not in DEPARTMENT_REQUEST_ALLOWED_EXTENSIONS:
            return f"Unsupported file type: {file.name}"

        if file.size > DEPARTMENT_REQUEST_MAX_FILE_SIZE:
            return f"{file.name} exceeds the 10 MB file size limit."

        if file.size <= 0:
            return f"{file.name} is empty."

        if len(file.name) > 255:
            return "Attachment filename is too long."

    return None

# ============================================================
# DEPARTMENT REQUESTS - CREATE REQUEST API
# ============================================================

@never_cache
@require_POST
@csrf_protect
def department_request_create_api(request):

    # --------------------------------------------------------
    # LOGIN & ROLE VALIDATION
    # --------------------------------------------------------

    current_user = _department_request_current_user(request)

    if current_user is None:
        return JsonResponse({
            "success": False,
            "message": "Access denied.",
        }, status=403)

    if (
        not current_user.department_id
        and _department_request_normalize_role(
            current_user.job_Position
        ) != "master_admin"
    ):
        return JsonResponse({
            "success": False,
            "message": "Your department is not assigned.",
        }, status=400)

    # --------------------------------------------------------
    # GET FORM DATA
    # --------------------------------------------------------

    department_id = request.POST.get("department_id")
    recipient_id = request.POST.get("recipient_id")

    subject = request.POST.get("subject", "").strip()
    purpose = request.POST.get("purpose", "").strip()
    amount_value = request.POST.get("amount", "").strip()

    attachments = request.FILES.getlist("attachments")

    # --------------------------------------------------------
    # REQUIRED FIELD VALIDATION
    # --------------------------------------------------------

    try:
        department_id = int(department_id)
        recipient_id = int(recipient_id)

        if (
                (
                    department_id <= 0
                    and department_id != DR_MASTER_ADMIN_DEPARTMENT_ID
                )
                or recipient_id <= 0
            ):
                raise ValueError

    except (TypeError, ValueError):
        return JsonResponse({
            "success": False,
            "message": "Select a valid department and employee.",
        }, status=400)

    if not subject:
        return JsonResponse({
            "success": False,
            "message": "Subject is required.",
        }, status=400)

    if len(subject) > 255:
        return JsonResponse({
            "success": False,
            "message": "Subject cannot exceed 255 characters.",
        }, status=400)

    if not purpose:
        return JsonResponse({
            "success": False,
            "message": "Purpose is required.",
        }, status=400)

    # --------------------------------------------------------
    # RECIPIENT VALIDATION
    # --------------------------------------------------------

    if recipient_id == current_user.pk:
        return JsonResponse({
            "success": False,
            "message": "You cannot send a request to yourself.",
        }, status=400)

    eligible_recipients = _department_request_eligible_employees(
        current_user
    ).filter(
        pk=recipient_id
    )

    if department_id == DR_MASTER_ADMIN_DEPARTMENT_ID:

        recipient = eligible_recipients.filter(
            dr_normalized_role="master_admin"
        ).first()

    else:

        recipient = eligible_recipients.filter(
            department_id=department_id
        ).exclude(
            dr_normalized_role="master_admin"
        ).first()

    if recipient is None:
        return JsonResponse({
            "success": False,
            "message": "Selected employee is not eligible.",
        }, status=400)

    # --------------------------------------------------------
    # OPTIONAL AMOUNT VALIDATION
    # --------------------------------------------------------

    amount = None

    if amount_value:

        try:
            amount = Decimal(amount_value)

            if not amount.is_finite():
                raise InvalidOperation

            if amount <= 0:
                raise InvalidOperation

            if amount > Decimal("999999999999.99"):
                raise InvalidOperation

            if amount != amount.quantize(Decimal("0.01")):
                raise InvalidOperation

            amount = amount.quantize(Decimal("0.01"))

        except (InvalidOperation, ValueError):
            return JsonResponse({
                "success": False,
                "message": "Enter a valid positive amount.",
            }, status=400)

    # --------------------------------------------------------
    # ATTACHMENT VALIDATION
    # --------------------------------------------------------

    attachment_error = (
        _department_request_validate_attachments(attachments)
    )

    if attachment_error:
        return JsonResponse({
            "success": False,
            "message": attachment_error,
        }, status=400)

    # --------------------------------------------------------
    # CREATE REQUEST
    # --------------------------------------------------------

    saved_files = []

    try:

        with transaction.atomic():

            department_request = DepartmentRequest.objects.create(
                sender=current_user,
                recipient=recipient,

                sender_department=current_user.department,
                recipient_department=recipient.department,

                subject=subject,
                purpose=purpose,
                amount=amount,

                status="pending",
            )

            # ------------------------------------------------
            # SAVE ATTACHMENTS
            # ------------------------------------------------

            for uploaded_file in attachments:

                attachment = DepartmentRequestAttachment(
                    request=department_request,
                    uploaded_by=current_user,
                    original_name=uploaded_file.name,
                    file_size=uploaded_file.size,
                )

                attachment.file.save(
                    uploaded_file.name,
                    uploaded_file,
                    save=False,
                )

                saved_files.append((
                    attachment.file.storage,
                    attachment.file.name,
                ))

                attachment.save()

            # ------------------------------------------------
            # CREATE REQUEST HISTORY
            # ------------------------------------------------

            DepartmentRequestHistory.objects.create(
                request=department_request,
                actor=current_user,
                action="created",
                previous_status="",
                new_status="pending",
                reason="",
            )
            # Department Request Windows Notification.
            _dr_notify_teamlead(
                department_request,
                recipient,
                "created",
                department_request.pk,
            )

    except Exception:

        # Remove uploaded files if database creation fails.

        import logging

        logger = logging.getLogger(__name__)

        logger.exception(
            "Department request creation failed."
        )

        for storage, filename in saved_files:

            try:
                storage.delete(filename)

            except Exception:
                logger.exception(
                    "Department request attachment cleanup failed."
                )

        return JsonResponse({
            "success": False,
            "message": "Unable to create request. Please try again.",
        }, status=500)

    # --------------------------------------------------------
    # SUCCESS RESPONSE
    # --------------------------------------------------------

    return JsonResponse({
        "success": True,
        "message": "Department request sent successfully.",
        "request_id": department_request.pk,
        "status": department_request.status,
        "recipient": recipient.name,
        "department": _dr_department_name(
    recipient.department,
    recipient,
),
    }, status=201)


from django.http import HttpResponseForbidden
from django.db.models import Q, Count
from django.shortcuts import render


@never_cache
@require_GET
def teamlead_department_requests(request):

    current_user = _department_request_current_user(request)

    if (
        current_user is None
        or _department_request_normalize_role(
            current_user.job_Position
        ) != "team_lead"
    ):
        return HttpResponseForbidden("Access denied.")

    sent_requests = DepartmentRequest.objects.filter(
        sender=current_user
    )

    received_requests = DepartmentRequest.objects.filter(
        recipient=current_user
    )

    all_requests = DepartmentRequest.objects.filter(
        Q(sender=current_user) |
        Q(recipient=current_user)
    )

    stats = all_requests.aggregate(
        total=Count("id"),
        pending=Count("id", filter=Q(status="pending")),
        approved=Count("id", filter=Q(status="approved")),
        rejected=Count("id", filter=Q(status="rejected")),
        delayed=Count("id", filter=Q(status="delayed")),
    )

    context = {
        "logged_in_user": current_user,
        "stats": stats,
        "sent_count": sent_requests.count(),
        "received_count": received_requests.count(),
        "unread_count": received_requests.filter(
            recipient_read_at__isnull=True
        ).count(),
    }

    return render(
        request,
        "team_lead/teamlead_department_requests.html",
        context
    )   

from django.db.models import Q
from django.utils import timezone


@never_cache
@require_GET
def department_request_list_api(request):

    current_user = _department_request_current_user(request)

    if current_user is None:
        return JsonResponse({
            "success": False,
            "message": "Access denied."
        }, status=403)

    section = request.GET.get("section", "inbox")
    search = request.GET.get("search", "").strip()
    status = request.GET.get("status", "").strip()

    branch = request.GET.get("branch", "").strip()

    requests = DepartmentRequest.objects.select_related(
        "sender",
        "recipient",
        "sender_department",
        "recipient_department",
        "sender__branch",
        "recipient__branch",
    )

    incoming = Q(recipient=current_user)
    outgoing = Q(sender=current_user)

    if section == "inbox":
        requests = requests.filter(incoming)

    elif section == "sent":
        requests = requests.filter(outgoing)

    elif section == "history":
        requests = requests.filter(incoming | outgoing)

    else:
        return JsonResponse({
            "success": False,
            "message": "Invalid request section."
        }, status=400)

    # Branch filtration

    if branch:

        if branch == "none":
            sender_branch = Q(sender__branch__isnull=True)
            recipient_branch = Q(recipient__branch__isnull=True)

        else:

            if (
                not branch.isascii()
                or not branch.isdigit()
                or len(branch) > 18
                or not Branch.objects.filter(
                    pk=int(branch)
                ).exists()
            ):
                return JsonResponse({
                    "success": False,
                    "message": "Choose a valid branch."
                }, status=400)

            sender_branch = Q(
                sender__branch_id=int(branch)
            )

            recipient_branch = Q(
                recipient__branch_id=int(branch)
            )

        if section == "inbox":
            requests = requests.filter(sender_branch)

        elif section == "sent":
            requests = requests.filter(recipient_branch)

        else:
            requests = requests.filter(
                (incoming & sender_branch) |
                (outgoing & ~incoming & recipient_branch)
            )

    # Search
    if search:

        requests = requests.filter(
            Q(subject__icontains=search) |
            Q(sender__name__icontains=search) |
            Q(recipient__name__icontains=search) |
            Q(sender_department__name__icontains=search) |
            Q(recipient_department__name__icontains=search)
        )

    # Status filter
    if status:

        if status not in {
            "pending", "approved", "rejected", "delayed"
        }:

            return JsonResponse({
                "success": False,
                "message": "Invalid status."
            }, status=400)

        requests = requests.filter(status=status)

    requests = requests.order_by("-created_at", "-id")

    request_list = []

    for item in requests:

        is_received = item.recipient_id == current_user.id

        employee = (
            item.sender if is_received else item.recipient
        )

        department = (
            item.sender_department
            if is_received
            else item.recipient_department
        )

        request_list.append({

            "id": item.id,

            "subject": item.subject,

            "employee": employee.name,
            "branch": (
    employee.branch.name
    if employee.branch_id
    else "Not assigned"
),

"department": _dr_department_name(
    department,
    employee,
),

            "status": item.status,

            "status_label": item.get_status_display(),

            "amount": (
                str(item.amount)
                if item.amount is not None
                else None
            ),

            "created_at": timezone.localtime(
                item.created_at
            ).strftime("%d %b %Y, %I:%M %p"),

            "is_unread": (
                is_received and
                item.recipient_read_at is None
            )

        })

    return JsonResponse({

        "success": True,

        "section": section,

        "requests": request_list

    })

@never_cache
@require_GET
def department_request_detail_api(request, request_id):

    current_user = _department_request_current_user(request)

    if current_user is None:
        return JsonResponse({
            "success": False,
            "message": "Access denied."
        }, status=403)

    item = DepartmentRequest.objects.select_related(
        "sender",
        "recipient",
        "sender_department",
        "recipient_department"
    ).filter(
        Q(sender=current_user) |
        Q(recipient=current_user),
        pk=request_id
    ).first()

    if item is None:
        return JsonResponse({
            "success": False,
            "message": "Request not found."
        }, status=404)

    is_recipient = item.recipient_id == current_user.id

    # Mark incoming request as read
    if is_recipient and item.recipient_read_at is None:

        DepartmentRequest.objects.filter(
            pk=item.pk,
            recipient=current_user,
            recipient_read_at__isnull=True
        ).update(
            recipient_read_at=timezone.now()
        )

    return JsonResponse({

        "success": True,

        "request": {

            "id": item.id,

            "subject": item.subject,

            "purpose": item.purpose,

            "sender": item.sender.name,

            "recipient": item.recipient.name,

            "sender_department": _dr_department_name(
    item.sender_department,
    item.sender,
),

"recipient_department": _dr_department_name(
    item.recipient_department,
    item.recipient,
),

            "amount": (
                str(item.amount)
                if item.amount is not None
                else None
            ),

            "status": item.status,

            "status_label": item.get_status_display(),

            "status_reason": item.status_reason,

            "created_at": timezone.localtime(
                item.created_at
            ).strftime("%d %b %Y, %I:%M %p"),

            "is_recipient": is_recipient,

            "can_update_status": (
                is_recipient and
                item.status in ["pending", "delayed"]
            ),

            "attachments": [

                {
                    "id": attachment.id,
                    "name": attachment.original_name,
                    "size": attachment.file_size
                }

                for attachment in item.attachments.filter(
                    reply__isnull=True
                )

            ]

        }

    })


@never_cache
@require_POST
@csrf_protect
def department_request_status_api(request, request_id):

    current_user = _department_request_current_user(request)

    if current_user is None:
        return JsonResponse({
            "success": False,
            "message": "Access denied."
        }, status=403)

    new_status = request.POST.get(
        "status", ""
    ).strip().lower()

    reason = request.POST.get(
        "reason", ""
    ).strip()

    if new_status not in {
        "approved", "rejected", "delayed"
    }:

        return JsonResponse({
            "success": False,
            "message": "Invalid request status."
        }, status=400)

    if new_status in {
        "rejected", "delayed"
    } and not reason:

        return JsonResponse({
            "success": False,
            "message": "Please enter a reason."
        }, status=400)

    if len(reason) > 2000:

        return JsonResponse({
            "success": False,
            "message": "Reason cannot exceed 2000 characters."
        }, status=400)

    with transaction.atomic():

        item = DepartmentRequest.objects.select_for_update().filter(
            pk=request_id,
            recipient=current_user
        ).first()

        if item is None:

            return JsonResponse({
                "success": False,
                "message": "Request not found or access denied."
            }, status=404)

        if item.status not in {
            "pending", "delayed"
        }:

            return JsonResponse({
                "success": False,
                "message": "This request is already resolved."
            }, status=409)

        if item.status == new_status:

            return JsonResponse({
                "success": False,
                "message": "Request already has this status."
            }, status=409)

        previous_status = item.status

        item.status = new_status

        item.status_reason = reason

        item.status_updated_at = timezone.now()

        if item.recipient_read_at is None:
            item.recipient_read_at = timezone.now()

        item.save(update_fields=[

            "status",

            "status_reason",

            "status_updated_at",

            "recipient_read_at",

            "updated_at"

        ])

        history = DepartmentRequestHistory.objects.create(
                request=item,
                actor=current_user,
                action=new_status,
                previous_status=previous_status,
                new_status=new_status,
                reason=reason,
            )

        # Notify the original request sender.
        _dr_notify_teamlead(
            item,
            item.sender,
            new_status,
            history.pk,
        )

    return JsonResponse({

        "success": True,

        "message": "Request status updated successfully.",

        "request_id": item.id,

        "status": item.status,

        "status_label": item.get_status_display()

    })

# Append to existing views.py, not a new Django module.
import logging
from django.http import FileResponse, Http404
from django.urls import reverse
from .models import TeamLeadNotification


def _dr_participant(user, request_id):
    return DepartmentRequest.objects.filter(Q(sender=user) | Q(recipient=user), pk=request_id).first()


def _dr_notify_teamlead(item, recipient, action, event_id):

    import logging

    from django.db import transaction
    from django.urls import reverse

    from .models import (
        AccountsNotification,
        HRNotification,
        TeamLeadNotification,
        AdminNotification,
        MasterAdminChatIdentity,
    )

    from .components.windows_push.delivery import (
        send_windows_push,
    )

    logger = logging.getLogger(__name__)

    role = _department_request_normalize_role(
        recipient.job_Position
    )

    routes = {
        "team_lead": "teamlead_department_requests",
        "team_member": "teammember_department_requests",
        "accounts": "accounts_department_requests",
        "accounts_team": "accounts_department_requests",
        "hr": "hr_department_requests",
        "hr_team": "hr_department_requests",
        "admin": "admin_department_requests",
        "management": "admin_department_requests",
        "master_admin": "master_admin_department_requests",
    }

    if role not in routes:
        return

    recipient_id = recipient.pk
    request_id = item.pk

    is_hr = role in {"hr", "hr_team"}
    is_accounts = role in {"accounts", "accounts_team"}

    portal = role

    if is_hr:
        portal = "hr"

    elif role in {"admin", "management"}:
        portal = "management"

    title = {
        "created": "New Department Request",
        "replied": "New Department Request Reply",
        "approved": "Department Request Approved",
        "rejected": "Department Request Rejected",
        "delayed": "Department Request Delayed",
    }.get(action, "Department Request Updated")

    message = {
        "created": "You have received a new department request.",
        "replied": "You have received a reply to your department request.",
        "approved": "Your department request has been approved.",
        "rejected": "Your department request has been rejected.",
        "delayed": "Your department request has been delayed.",
    }.get(action, "Your department request has been updated.")

    event_key = (
        f"dr:{request_id}:{action}:"
        f"{event_id}:{recipient_id}"
    )

    def deliver():

        try:

            url = (
                reverse(routes[role])
                + f"?request_id={request_id}"
            )

            defaults = {
                "kind": "department_request",
                "title": title,
                "message": message,
                "url": url,
            }

            if is_hr:

                notification_model = HRNotification
                defaults["recipient_id"] = recipient_id

            elif is_accounts:

                notification_model = AccountsNotification
                defaults["recipient_id"] = recipient_id

            elif role in {"admin", "management"}:

                notification_model = AdminNotification
                defaults["management_owner_id"] = recipient_id

            elif role == "master_admin":

                identity = (
                    MasterAdminChatIdentity.objects
                    .filter(
                        chat_user_id=recipient_id,
                        account__is_active=True,
                        account__is_superuser=True,
                    )
                    .first()
                )

                if identity is None:
                    return

                notification_model = AdminNotification
                defaults["auth_owner_id"] = identity.account_id

            else:

                notification_model = TeamLeadNotification
                defaults["recipient_id"] = recipient_id

            notification, created = (
                notification_model.objects.get_or_create(
                    event_key=event_key,
                    defaults=defaults,
                )
            )

            if not created:
                return

            # HR uses its existing HRNotification signal.
            # Avoid sending the same Windows popup twice.
            if is_hr:
                return

            result = send_windows_push(
                recipient=recipient,
                portal=portal,
                title=title,
                message=message,
                url=url,
                tag=f"dr-{event_key}",
            )

            logger.info(
                "Department Request Windows Push: "
                "request=%s recipient=%s "
                "portal=%s action=%s result=%s",
                request_id,
                recipient_id,
                portal,
                action,
                result,
            )

        except Exception:

            logger.exception(
                "Department request notification failed: %s",
                request_id,
            )

    transaction.on_commit(deliver)

@never_cache
@require_GET
def department_request_activity_api(request, request_id):
    user = _department_request_current_user(request)
    if user is None:
        return JsonResponse({'success': False, 'message': 'Access denied.'}, status=403)
    item = _dr_participant(user, request_id)
    if item is None:
        return JsonResponse({'success': False, 'message': 'Request not found.'}, status=404)
    def date(value):
        return timezone.localtime(value).strftime('%d %b %Y, %I:%M %p')
    replies = [{'sender': r.sender.name, 'message': r.message, 'date': date(r.created_at)} for r in item.replies.select_related('sender').order_by('created_at', 'pk')]
    history = [{'actor': h.actor.name, 'action': h.action, 'reason': h.reason, 'date': date(h.created_at)} for h in item.history.select_related('actor').order_by('-created_at', '-pk')]
    item.replies.exclude(sender=user).filter(read_at__isnull=True).update(read_at=timezone.now())
    return JsonResponse({'success': True, 'replies': replies, 'history': history})


@never_cache
@require_POST
@csrf_protect
def department_request_reply_api(request, request_id):
    user = _department_request_current_user(request)
    if user is None:
        return JsonResponse({'success': False, 'message': 'Access denied.'}, status=403)
    message = request.POST.get('message', '').strip()
    if not message or len(message) > 4000:
        return JsonResponse({'success': False, 'message': 'Enter a reply of 1 to 4000 characters.'}, status=400)
    with transaction.atomic():
        item = DepartmentRequest.objects.select_for_update().filter(Q(sender=user) | Q(recipient=user), pk=request_id).first()
        if item is None:
            return JsonResponse({'success': False, 'message': 'Request not found.'}, status=404)
        reply = DepartmentRequestReply.objects.create(request=item, sender=user, message=message)
        DepartmentRequestHistory.objects.create(request=item, actor=user, action='replied', previous_status=item.status, new_status=item.status)
        other = item.recipient if item.sender_id == user.pk else item.sender
        _dr_notify_teamlead(item, other, 'replied', reply.pk)
    return JsonResponse({'success': True}, status=201)


@never_cache
@require_GET
def department_request_download_api(request, attachment_id):
    user = _department_request_current_user(request)
    if user is None:
        raise Http404
    attachment = DepartmentRequestAttachment.objects.filter(Q(request__sender=user) | Q(request__recipient=user), pk=attachment_id).first()
    if attachment is None:
        raise Http404
    try:
        stream = attachment.file.open('rb')
    except (OSError, ValueError):
        raise Http404
    response = FileResponse(stream, as_attachment=True, filename=attachment.original_name, content_type='application/octet-stream')
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@never_cache
@require_GET
def teammember_department_requests(request):

    current_user = _department_request_current_user(request)

    if (
        current_user is None
        or _department_request_normalize_role(
            current_user.job_Position
        ) != "team_member"
    ):
        return HttpResponseForbidden("Access denied.")

    return render(
        request,
        "team_member/teammember_department_requests.html",
        {
            "logged_in_user": current_user,
            "user": current_user,
        }
    )


@never_cache
@require_GET
def accounts_department_requests(request):

    if not request.session.get("user_id"):
        return redirect("login_view")

    current_user = _accounts_user(request)

    if current_user is None:
        return HttpResponseForbidden("Access denied.")

    return render(
        request,
        "accounts/accounts_department_requests.html",
        {
            "current_user": current_user,
            "accounts_active": "department_requests",
        }
    )


@never_cache
@require_GET
def hr_department_requests(request):

    current_user = _department_request_current_user(request)

    if (
        current_user is None
        or _department_request_normalize_role(
            current_user.job_Position
        ) not in {"hr", "hr_team"}
    ):
        return HttpResponseForbidden("Access denied.")

    return render(
        request,
        "hr/hr_department_requests.html",
        {
            "current_user": current_user,
            "hr_active": "department_requests",
        }
    )
    

@never_cache
@require_GET
def admin_department_requests(request):

    current_user = _department_request_current_user(request)

    if current_user is None:
        return HttpResponseForbidden("Access denied.")

    role = _department_request_normalize_role(
        current_user.job_Position
    )

    if role not in {"management", "admin"}:
        return HttpResponseForbidden("Access denied.")

    return render(
        request,
        "admin_panel/admin_department_requests.html",
        {
            "current_user": current_user,
            "logged_in_user": current_user,
            "branches": Branch.objects.order_by(
    "-is_head_office", "name"
),
        }
    )    
def _dr_department_name(department, user):

    if department is not None:
        return department.name

    if _department_request_normalize_role(
        user.job_Position
    ) == "master_admin":
        return "Master Admin"

    return "Not Assigned"


from django.contrib.auth import get_user_model

DR_MASTER_ADMIN_DEPARTMENT_ID = -1


def _dr_sync_master_admin_identities():

    accounts = get_user_model().objects.filter(
        is_active=True,
        is_superuser=True,
    )

    for account in accounts:
        master_chat_user(account, create=True)


from django.core.paginator import Paginator
from django.utils.dateparse import parse_date
from django.contrib.auth import get_user_model


def _dr_master_admin_allowed(request):

    if not _master_admin_allowed(request):
        return False

    return get_user_model().objects.filter(
        pk=request.user.pk,
        is_active=True,
        is_superuser=True,
    ).exists()


@never_cache
@require_GET
def master_admin_department_requests_api(request):

    if not _dr_master_admin_allowed(request):
        return JsonResponse({
            "success": False,
            "message": "Access denied.",
        }, status=403)

    # ----------------------------------------------------
    # ALL DEPARTMENT REQUESTS
    # ----------------------------------------------------

    queryset = DepartmentRequest.objects.select_related(
        "sender",
        "recipient",
        "sender_department",
        "recipient_department",
        "sender__branch",
        "recipient__branch",
    )

    # ----------------------------------------------------
    # OVERALL STATUS COUNTS
    # ----------------------------------------------------

    counts = queryset.aggregate(
        total=Count("id"),
        pending=Count(
            "id", filter=Q(status="pending")
        ),
        approved=Count(
            "id", filter=Q(status="approved")
        ),
        rejected=Count(
            "id", filter=Q(status="rejected")
        ),
        delayed=Count(
            "id", filter=Q(status="delayed")
        ),
    )

    # ----------------------------------------------------
    # FILTER PARAMETERS
    # ----------------------------------------------------

    search = request.GET.get("search", "").strip()
    status = request.GET.get("status", "").strip()
    branch_id = request.GET.get("branch_id", "").strip()
    department_id = request.GET.get("department_id", "").strip()
    employee_id = request.GET.get("employee_id", "").strip()
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()

    # ----------------------------------------------------
    # SEARCH
    # ----------------------------------------------------

    if search:

        queryset = queryset.filter(
            Q(subject__icontains=search)
            | Q(purpose__icontains=search)
            | Q(sender__name__icontains=search)
            | Q(recipient__name__icontains=search)
            | Q(sender_department__name__icontains=search)
            | Q(recipient_department__name__icontains=search)
        )

    # ----------------------------------------------------
    # STATUS FILTER
    # ----------------------------------------------------

    if status:

        if status not in {
            "pending",
            "approved",
            "rejected",
            "delayed",
        }:
            return JsonResponse({
                "success": False,
                "message": "Invalid status.",
            }, status=400)

        queryset = queryset.filter(status=status)

    # ----------------------------------------------------
    # BRANCH / DEPARTMENT / EMPLOYEE FILTERS
    # ----------------------------------------------------

    try:

        if branch_id:

            branch_id = int(branch_id)

            if branch_id <= 0:
                raise ValueError

            queryset = queryset.filter(
                Q(sender__branch_id=branch_id)
                | Q(recipient__branch_id=branch_id)
            )

        if department_id:

            department_id = int(department_id)

            if department_id == -1:

                queryset = queryset.filter(
                    Q(
                        sender_department__isnull=True,
                        sender__job_Position__iexact="Master Admin",
                    )
                    | Q(
                        recipient_department__isnull=True,
                        recipient__job_Position__iexact="Master Admin",
                    )
                )

            elif department_id > 0:

                queryset = queryset.filter(
                    Q(sender_department_id=department_id)
                    | Q(recipient_department_id=department_id)
                )

            else:
                raise ValueError

        if employee_id:

            employee_id = int(employee_id)

            if employee_id <= 0:
                raise ValueError

            queryset = queryset.filter(
                Q(sender_id=employee_id)
                | Q(recipient_id=employee_id)
            )

    except (TypeError, ValueError):

        return JsonResponse({
            "success": False,
            "message": "Invalid filter value.",
        }, status=400)

    # ----------------------------------------------------
    # DATE FILTER
    # ----------------------------------------------------

    try:

        start_date = parse_date(date_from) if date_from else None
        end_date = parse_date(date_to) if date_to else None

        if date_from and start_date is None:
            raise ValueError

        if date_to and end_date is None:
            raise ValueError

        if start_date and end_date and start_date > end_date:
            raise ValueError

    except (TypeError, ValueError):

        return JsonResponse({
            "success": False,
            "message": "Invalid date range.",
        }, status=400)

    if start_date:
        queryset = queryset.filter(
            created_at__date__gte=start_date
        )

    if end_date:
        queryset = queryset.filter(
            created_at__date__lte=end_date
        )

    # ----------------------------------------------------
    # PAGINATION
    # ----------------------------------------------------

    queryset = queryset.order_by(
        "-created_at",
        "-pk",
    )

    paginator = Paginator(queryset, 20)

    page = paginator.get_page(
        request.GET.get("page", 1)
    )

    # ----------------------------------------------------
    # RESPONSE DATA
    # ----------------------------------------------------

    request_list = []

    for item in page.object_list:

        request_list.append({

            "id": item.pk,

            "subject": item.subject,

            "sender": item.sender.name,

            "sender_department": _dr_department_name(
                item.sender_department,
                item.sender,
            ),

            "sender_branch": (
                str(item.sender.branch)
                if item.sender.branch_id
                else "—"
            ),

            "recipient": item.recipient.name,

            "recipient_department": _dr_department_name(
                item.recipient_department,
                item.recipient,
            ),

            "recipient_branch": (
                str(item.recipient.branch)
                if item.recipient.branch_id
                else "—"
            ),

            "status": item.status,

            "status_label": item.get_status_display(),

            "amount": (
                str(item.amount)
                if item.amount is not None
                else None
            ),

            "created_at": timezone.localtime(
                item.created_at
            ).strftime("%d %b %Y, %I:%M %p"),

        })

    return JsonResponse({

        "success": True,

        "counts": counts,

        "requests": request_list,

        "pagination": {
            "page": page.number,
            "total_pages": paginator.num_pages,
            "total_results": paginator.count,
            "has_next": page.has_next(),
            "has_previous": page.has_previous(),
        },

    })

from django.core.paginator import Paginator
from django.utils.dateparse import parse_date
from django.contrib.auth import get_user_model


def _dr_master_admin_allowed(request):

    if not _master_admin_allowed(request):
        return False

    return get_user_model().objects.filter(
        pk=request.user.pk,
        is_active=True,
        is_superuser=True,
    ).exists()


@never_cache
@require_GET
def master_admin_department_requests_api(request):

    if not _dr_master_admin_allowed(request):
        return JsonResponse({
            "success": False,
            "message": "Access denied.",
        }, status=403)

    # ----------------------------------------------------
    # ALL DEPARTMENT REQUESTS
    # ----------------------------------------------------

    queryset = DepartmentRequest.objects.select_related(
        "sender",
        "recipient",
        "sender_department",
        "recipient_department",
        "sender__branch",
        "recipient__branch",
    )

    # ----------------------------------------------------
    # OVERALL STATUS COUNTS
    # ----------------------------------------------------

    counts = queryset.aggregate(
        total=Count("id"),
        pending=Count(
            "id", filter=Q(status="pending")
        ),
        approved=Count(
            "id", filter=Q(status="approved")
        ),
        rejected=Count(
            "id", filter=Q(status="rejected")
        ),
        delayed=Count(
            "id", filter=Q(status="delayed")
        ),
    )

    # ----------------------------------------------------
    # FILTER PARAMETERS
    # ----------------------------------------------------

    search = request.GET.get("search", "").strip()
    status = request.GET.get("status", "").strip()
    branch_id = request.GET.get("branch_id", "").strip()
    department_id = request.GET.get("department_id", "").strip()
    employee_id = request.GET.get("employee_id", "").strip()
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()

    # ----------------------------------------------------
    # SEARCH
    # ----------------------------------------------------

    if search:

        queryset = queryset.filter(
            Q(subject__icontains=search)
            | Q(purpose__icontains=search)
            | Q(sender__name__icontains=search)
            | Q(recipient__name__icontains=search)
            | Q(sender_department__name__icontains=search)
            | Q(recipient_department__name__icontains=search)
        )

    # ----------------------------------------------------
    # STATUS FILTER
    # ----------------------------------------------------

    if status:

        if status not in {
            "pending",
            "approved",
            "rejected",
            "delayed",
        }:
            return JsonResponse({
                "success": False,
                "message": "Invalid status.",
            }, status=400)

        queryset = queryset.filter(status=status)

    # ----------------------------------------------------
    # BRANCH / DEPARTMENT / EMPLOYEE FILTERS
    # ----------------------------------------------------

    try:

        if branch_id:

            branch_id = int(branch_id)

            if branch_id <= 0:
                raise ValueError

            queryset = queryset.filter(
                Q(sender__branch_id=branch_id)
                | Q(recipient__branch_id=branch_id)
            )

        if department_id:

            department_id = int(department_id)

            if department_id == -1:

                queryset = queryset.filter(
                    Q(
                        sender_department__isnull=True,
                        sender__job_Position__iexact="Master Admin",
                    )
                    | Q(
                        recipient_department__isnull=True,
                        recipient__job_Position__iexact="Master Admin",
                    )
                )

            elif department_id > 0:

                queryset = queryset.filter(
                    Q(sender_department_id=department_id)
                    | Q(recipient_department_id=department_id)
                )

            else:
                raise ValueError

        if employee_id:

            employee_id = int(employee_id)

            if employee_id <= 0:
                raise ValueError

            queryset = queryset.filter(
                Q(sender_id=employee_id)
                | Q(recipient_id=employee_id)
            )

    except (TypeError, ValueError):

        return JsonResponse({
            "success": False,
            "message": "Invalid filter value.",
        }, status=400)

    # ----------------------------------------------------
    # DATE FILTER
    # ----------------------------------------------------

    try:

        start_date = parse_date(date_from) if date_from else None
        end_date = parse_date(date_to) if date_to else None

        if date_from and start_date is None:
            raise ValueError

        if date_to and end_date is None:
            raise ValueError

        if start_date and end_date and start_date > end_date:
            raise ValueError

    except (TypeError, ValueError):

        return JsonResponse({
            "success": False,
            "message": "Invalid date range.",
        }, status=400)

    if start_date:
        queryset = queryset.filter(
            created_at__date__gte=start_date
        )

    if end_date:
        queryset = queryset.filter(
            created_at__date__lte=end_date
        )

    # ----------------------------------------------------
    # PAGINATION
    # ----------------------------------------------------

    queryset = queryset.order_by(
        "-created_at",
        "-pk",
    )

    paginator = Paginator(queryset, 20)

    page = paginator.get_page(
        request.GET.get("page", 1)
    )

    # ----------------------------------------------------
    # RESPONSE DATA
    # ----------------------------------------------------

    request_list = []

    for item in page.object_list:

        request_list.append({

            "id": item.pk,

            "subject": item.subject,

            "sender": item.sender.name,

            "sender_department": _dr_department_name(
                item.sender_department,
                item.sender,
            ),

            "sender_branch": (
                str(item.sender.branch)
                if item.sender.branch_id
                else "—"
            ),

            "recipient": item.recipient.name,

            "recipient_department": _dr_department_name(
                item.recipient_department,
                item.recipient,
            ),

            "recipient_branch": (
                str(item.recipient.branch)
                if item.recipient.branch_id
                else "—"
            ),

            "status": item.status,

            "status_label": item.get_status_display(),

            "amount": (
                str(item.amount)
                if item.amount is not None
                else None
            ),

            "created_at": timezone.localtime(
                item.created_at
            ).strftime("%d %b %Y, %I:%M %p"),

        })

    return JsonResponse({

        "success": True,

        "counts": counts,

        "requests": request_list,

        "pagination": {
            "page": page.number,
            "total_pages": paginator.num_pages,
            "total_results": paginator.count,
            "has_next": page.has_next(),
            "has_previous": page.has_previous(),
        },

    })

@never_cache
@require_GET
def master_admin_department_request_detail_api(request, request_id):

    if not _dr_master_admin_allowed(request):
        return JsonResponse({
            "success": False,
            "message": "Access denied.",
        }, status=403)

    item = DepartmentRequest.objects.select_related(
        "sender",
        "recipient",
        "sender_department",
        "recipient_department",
        "sender__branch",
        "recipient__branch",
    ).filter(
        pk=request_id
    ).first()

    if item is None:
        return JsonResponse({
            "success": False,
            "message": "Request not found.",
        }, status=404)

    attachments = []

    for attachment in item.attachments.all():

        attachments.append({
            "id": attachment.pk,
            "name": attachment.original_name,
            "size": attachment.file_size,
            "download_url": reverse(
                "master_admin_department_request_download_api",
                args=[attachment.pk],
            ),
        })

    return JsonResponse({

        "success": True,

        "request": {

            "id": item.pk,

            "subject": item.subject,

            "purpose": item.purpose,

            "sender": item.sender.name,

            "sender_department": _dr_department_name(
                item.sender_department,
                item.sender,
            ),

            "sender_branch": (
                str(item.sender.branch)
                if item.sender.branch_id
                else "—"
            ),

            "recipient": item.recipient.name,

            "recipient_department": _dr_department_name(
                item.recipient_department,
                item.recipient,
            ),

            "recipient_branch": (
                str(item.recipient.branch)
                if item.recipient.branch_id
                else "—"
            ),

            "amount": (
                str(item.amount)
                if item.amount is not None
                else None
            ),

            "status": item.status,

            "status_label": item.get_status_display(),

            "status_reason": item.status_reason,

            "created_at": timezone.localtime(
                item.created_at
            ).strftime("%d %b %Y, %I:%M %p"),

            "status_updated_at": (
                timezone.localtime(
                    item.status_updated_at
                ).strftime("%d %b %Y, %I:%M %p")
                if item.status_updated_at
                else None
            ),

            "attachments": attachments,

            "is_recipient": False,

            "can_update_status": False,

            "can_reply": False,

            "read_only": True,

        },

    })

@never_cache
@require_GET
def master_admin_department_request_activity_api(request, request_id):

    if not _dr_master_admin_allowed(request):
        return JsonResponse({
            "success": False,
            "message": "Access denied.",
        }, status=403)

    item = DepartmentRequest.objects.filter(
        pk=request_id
    ).first()

    if item is None:
        return JsonResponse({
            "success": False,
            "message": "Request not found.",
        }, status=404)

    def format_date(value):

        return timezone.localtime(
            value
        ).strftime("%d %b %Y, %I:%M %p")

    replies = []

    for reply in item.replies.select_related(
        "sender"
    ).order_by(
        "created_at",
        "pk",
    ):

        replies.append({
            "id": reply.pk,
            "sender": reply.sender.name,
            "message": reply.message,
            "date": format_date(reply.created_at),
        })

    history = []

    for entry in item.history.select_related(
        "actor"
    ).order_by(
        "-created_at",
        "-pk",
    ):

        history.append({
            "id": entry.pk,
            "actor": entry.actor.name,
            "action": entry.action,
            "previous_status": entry.previous_status,
            "new_status": entry.new_status,
            "reason": entry.reason,
            "date": format_date(entry.created_at),
        })

    return JsonResponse({

        "success": True,

        "read_only": True,

        "replies": replies,

        "history": history,

    })

from django.http import FileResponse, Http404


@never_cache
@require_GET
def master_admin_department_request_download_api(
    request,
    attachment_id,
):

    if not _dr_master_admin_allowed(request):
        raise Http404

    attachment = DepartmentRequestAttachment.objects.filter(
        pk=attachment_id
    ).first()

    if attachment is None:
        raise Http404

    try:

        stream = attachment.file.open("rb")

    except (OSError, ValueError):

        raise Http404

    response = FileResponse(
        stream,
        as_attachment=True,
        filename=attachment.original_name,
        content_type="application/octet-stream",
    )

    response["X-Content-Type-Options"] = "nosniff"

    return response
from .models import Branch


@never_cache
@require_GET
def master_admin_department_requests(request):

    if not _dr_master_admin_allowed(request):
        return HttpResponseForbidden("Access denied.")

    current_user = master_chat_user(
        request.user,
        create=True,
    )

    if current_user is None:
        return HttpResponseForbidden("Access denied.")

    _dr_sync_master_admin_identities()

    employees = _department_request_eligible_employees(
        current_user
    ) | User.objects.filter(pk=current_user.pk)

    context = {

        "current_user": current_user,

        "dr_branches": Branch.objects.all().order_by("pk"),

        "dr_departments": Department.objects.all().order_by("name"),

        "dr_employees": employees.order_by("name", "pk"),

        "dr_metrics": [
            ("total", "Total Requests"),
            ("pending", "Pending"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
            ("delayed", "Delayed"),
        ],

    }

    return render(
        request,
        "master_admin/master_admin_department_requests.html",
        context,
    )   



# MASTER ADMIN - CLIENT DETAILS
# Append this block to the existing views.py (do not replace Team Lead views).
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models.functions import Lower, Trim
from django.db.models.deletion import ProtectedError, RestrictedError
from django.http import JsonResponse, HttpResponseForbidden
from django.shortcuts import render, redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from .models import Client, User as ClientEmployee


def _master_client_leads():
    return ClientEmployee.objects.annotate(
        client_role=Lower(Trim("job_Position"))
    ).filter(
        client_role__in=["team lead", "team_lead"],
        status__iexact="active",
    ).select_related("branch", "department").order_by("name", "pk")


def _master_client_denied():
    return JsonResponse({"success": False, "message": "Master Admin access required."}, status=403)


def _master_client_data(client):
    return {
        "id": client.pk,
        "client_name": client.client_name,
        "company_name": client.company_name,
        "contact_person": client.contact_person,
        "email": client.email,
        "phone_number": client.phone_number,
        "address": client.address,
        "branch": client.branch,
        "branch_display": client.get_branch_display(),
        "project_details": client.project_details,
        "status": client.status,
        "status_display": client.get_status_display(),
        "team_lead_name": getattr(client.team_lead, "name", "") or "Not assigned",
    }


def _master_client_error(message, status=400, errors=None):
    return JsonResponse({"success": False, "message": message, "errors": errors or {}}, status=status)


def _master_client_save(request, client):
    # The existing Client model owns branch/status choices and field constraints.
    fields = ("client_name", "company_name", "contact_person", "email",
              "phone_number", "address", "branch", "project_details", "status")
    errors = {}
    for field in fields:
        value = request.POST.get(field, "").strip()
        if field == "status" and client.pk is None:
            value = value or "active"
        if field != "project_details" and not value:
            errors[field] = "This field is required."
        setattr(client, field, value)
    if errors:
        return _master_client_error("Please fill all required fields.", errors=errors)
    try:
        client.full_clean()
        client.save()
    except ValidationError as exc:
        errors = ({key: values[0] for key, values in exc.message_dict.items()}
                  if hasattr(exc, "message_dict") else {"__all__": exc.messages[0]})
        return _master_client_error("Please check the submitted details.", errors=errors)
    except IntegrityError:
        return _master_client_error("Unable to save this client. Check for duplicate or invalid details.", status=409)
    return None


@never_cache
@require_GET
def master_admin_client_details(request):
    if not _master_admin_allowed(request):
        if not request.user.is_authenticated:
            return redirect("master_admin_login")
        return HttpResponseForbidden("Master Admin access required.")
    clients = Client.objects.select_related("team_lead").order_by("-created_at", "-id")
    return render(request, "master_admin/master_admin_client_details.html", {
        "clients": clients,
        "total_clients": clients.count(),
        "active_clients": clients.filter(status="active").count(),
        "inactive_clients": clients.filter(status="inactive").count(),
        "team_leads": _master_client_leads(),
        "branch_choices": Client._meta.get_field("branch").flatchoices,
    })


@never_cache
@require_POST
def master_admin_add_client(request):
    if not _master_admin_allowed(request):
        return _master_client_denied()
    raw_id = request.POST.get("team_lead_id", "").strip()
    if not raw_id.isascii() or not raw_id.isdigit() or len(raw_id) > 18:
        return _master_client_error("Select a valid Team Lead.")
    lead = _master_client_leads().filter(pk=int(raw_id)).first()
    if lead is None:
        return _master_client_error("Select an active Team Lead.")
    client = Client(team_lead=lead)
    error = _master_client_save(request, client)
    if error is not None:
        return error
    return JsonResponse({"success": True, "message": "Client added successfully!", "client": _master_client_data(client)}, status=201)


@never_cache
@require_GET
def master_admin_view_client(request, pk):
    if not _master_admin_allowed(request):
        return _master_client_denied()
    client = Client.objects.select_related("team_lead").filter(pk=pk).first()
    if client is None:
        return _master_client_error("Client not found.", status=404)
    return JsonResponse({"success": True, "client": _master_client_data(client)})


@never_cache
@require_POST
def master_admin_edit_client(request, pk):
    if not _master_admin_allowed(request):
        return _master_client_denied()
    # Keep the assigned Team Lead unchanged during a normal client edit.
    client = Client.objects.select_related("team_lead").filter(pk=pk).first()
    if client is None:
        return _master_client_error("Client not found.", status=404)
    error = _master_client_save(request, client)
    if error is not None:
        return error
    return JsonResponse({"success": True, "message": "Client updated successfully!", "client": _master_client_data(client)})


@never_cache
@require_http_methods(["DELETE"])
def master_admin_delete_client(request, pk):
    if not _master_admin_allowed(request):
        return _master_client_denied()
    client = Client.objects.filter(pk=pk).first()
    if client is None:
        return _master_client_error("Client not found.", status=404)
    try:
        client.delete()
    except (ProtectedError, RestrictedError, IntegrityError):
        return _master_client_error("This client is linked to other records and cannot be deleted.", status=409)
    return JsonResponse({"success": True, "message": "Client deleted successfully!", "client_id": pk})

# ADMIN - CLIENT DETAILS
# Append this block to the existing views.py (do not replace Team Lead views).
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models.functions import Lower, Trim
from django.db.models.deletion import ProtectedError, RestrictedError
from django.http import JsonResponse, HttpResponseForbidden
from django.shortcuts import render, redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from .models import Client, User as ClientEmployee


def _admin_client_leads():
    return ClientEmployee.objects.annotate(
        client_role=Lower(Trim("job_Position"))
    ).filter(
        client_role__in=["team lead", "team_lead"],
        status__iexact="active",
    ).select_related("branch", "department").order_by("name", "pk")


def _admin_client_denied():
    return JsonResponse({"success": False, "message": "Admin access required."}, status=403)


def _admin_client_data(client):
    return {
        "id": client.pk,
        "client_name": client.client_name,
        "company_name": client.company_name,
        "contact_person": client.contact_person,
        "email": client.email,
        "phone_number": client.phone_number,
        "address": client.address,
        "branch": client.branch,
        "branch_display": client.get_branch_display(),
        "project_details": client.project_details,
        "status": client.status,
        "status_display": client.get_status_display(),
        "team_lead_name": getattr(client.team_lead, "name", "") or "Not assigned",
    }


def _admin_client_error(message, status=400, errors=None):
    return JsonResponse({"success": False, "message": message, "errors": errors or {}}, status=status)


def _admin_client_save(request, client):
    # The existing Client model owns branch/status choices and field constraints.
    fields = ("client_name", "company_name", "contact_person", "email",
              "phone_number", "address", "branch", "project_details", "status")
    errors = {}
    for field in fields:
        value = request.POST.get(field, "").strip()
        if field == "status" and client.pk is None:
            value = value or "active"
        if field != "project_details" and not value:
            errors[field] = "This field is required."
        setattr(client, field, value)
    if errors:
        return _admin_client_error("Please fill all required fields.", errors=errors)
    try:
        client.full_clean()
        client.save()
    except ValidationError as exc:
        errors = ({key: values[0] for key, values in exc.message_dict.items()}
                  if hasattr(exc, "message_dict") else {"__all__": exc.messages[0]})
        return _admin_client_error("Please check the submitted details.", errors=errors)
    except IntegrityError:
        return _admin_client_error("Unable to save this client. Check for duplicate or invalid details.", status=409)
    return None


@never_cache
@require_GET
def admin_client_details(request):
    if _admin_notepad_owner(request) is None:
        return redirect("login_view")
    clients = Client.objects.select_related("team_lead").order_by("-created_at", "-id")
    return render(request, "admin_panel/admin_client_details.html", {
        "clients": clients,
        "total_clients": clients.count(),
        "active_clients": clients.filter(status="active").count(),
        "inactive_clients": clients.filter(status="inactive").count(),
        "team_leads": _admin_client_leads(),
        "branch_choices": Client._meta.get_field("branch").flatchoices,
    })


@never_cache
@require_POST
def admin_add_client(request):
    if _admin_notepad_owner(request) is None:
        return _admin_client_denied()
    raw_id = request.POST.get("team_lead_id", "").strip()
    if not raw_id.isascii() or not raw_id.isdigit() or len(raw_id) > 18:
        return _admin_client_error("Select a valid Team Lead.")
    lead = _admin_client_leads().filter(pk=int(raw_id)).first()
    if lead is None:
        return _admin_client_error("Select an active Team Lead.")
    client = Client(team_lead=lead)
    error = _admin_client_save(request, client)
    if error is not None:
        return error
    return JsonResponse({"success": True, "message": "Client added successfully!", "client": _admin_client_data(client)}, status=201)


@never_cache
@require_GET
def admin_view_client(request, pk):
    if _admin_notepad_owner(request) is None:
        return _admin_client_denied()
    client = Client.objects.select_related("team_lead").filter(pk=pk).first()
    if client is None:
        return _admin_client_error("Client not found.", status=404)
    return JsonResponse({"success": True, "client": _admin_client_data(client)})


@never_cache
@require_POST
def admin_edit_client(request, pk):
    if _admin_notepad_owner(request) is None:
        return _admin_client_denied()
    # Keep the assigned Team Lead unchanged during a normal client edit.
    client = Client.objects.select_related("team_lead").filter(pk=pk).first()
    if client is None:
        return _admin_client_error("Client not found.", status=404)
    error = _admin_client_save(request, client)
    if error is not None:
        return error
    return JsonResponse({"success": True, "message": "Client updated successfully!", "client": _admin_client_data(client)})


@never_cache
@require_http_methods(["DELETE"])
def admin_delete_client(request, pk):
    if _admin_notepad_owner(request) is None:
        return _admin_client_denied()
    client = Client.objects.filter(pk=pk).first()
    if client is None:
        return _admin_client_error("Client not found.", status=404)
    try:
        client.delete()
    except (ProtectedError, RestrictedError, IntegrityError):
        return _admin_client_error("This client is linked to other records and cannot be deleted.", status=409)
    return JsonResponse({"success": True, "message": "Client deleted successfully!", "client_id": pk})


# HR - CLIENT DETAILS
# Append this block to the existing views.py (do not replace Team Lead views).
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models.functions import Lower, Trim
from django.db.models.deletion import ProtectedError, RestrictedError
from django.http import JsonResponse, HttpResponseForbidden
from django.shortcuts import render, redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from .models import Client, Branch, User as ClientEmployee


def _hr_client_leads():
    return ClientEmployee.objects.annotate(
        client_role=Lower(Trim("job_Position"))
    ).filter(
        client_role__in=["team lead", "team_lead"],
        status__iexact="active",
    ).select_related("branch", "department").order_by("name", "pk")


def _hr_client_data(client):
    return {
        "id": client.pk,
        "client_name": client.client_name,
        "company_name": client.company_name,
        "contact_person": client.contact_person,
        "email": client.email,
        "phone_number": client.phone_number,
        "address": client.address,
        "branch": client.branch,
        "branch_display": client.get_branch_display(),
        "project_details": client.project_details,
        "status": client.status,
        "status_display": client.get_status_display(),
        "team_lead_name": getattr(client.team_lead, "name", "") or "Not assigned",
        "team_lead_branch_id": str(getattr(client.team_lead, "branch_id", None) or "none"),
        "team_lead_branch": getattr(getattr(client.team_lead, "branch", None), "name", "") or "Not assigned",
    }


def _hr_client_error(message, status=400, errors=None):
    return JsonResponse({"success": False, "message": message, "errors": errors or {}}, status=status)


def _hr_client_save(request, client):
    # The existing Client model owns branch/status choices and field constraints.
    fields = ("client_name", "company_name", "contact_person", "email",
              "phone_number", "address", "branch", "project_details", "status")
    errors = {}
    for field in fields:
        value = request.POST.get(field, "").strip()
        if field == "status" and client.pk is None:
            value = value or "active"
        if field != "project_details" and not value:
            errors[field] = "This field is required."
        setattr(client, field, value)
    if errors:
        return _hr_client_error("Please fill all required fields.", errors=errors)
    try:
        client.full_clean()
        client.save()
    except ValidationError as exc:
        errors = ({key: values[0] for key, values in exc.message_dict.items()}
                  if hasattr(exc, "message_dict") else {"__all__": exc.messages[0]})
        return _hr_client_error("Please check the submitted details.", errors=errors)
    except IntegrityError:
        return _hr_client_error("Unable to save this client. Check for duplicate or invalid details.", status=409)
    return None


def _hr_client_access(request, write=False):
    hr = _hr_user(request)
    if hr is None or str(hr.status or "").strip().lower() != "active":
        return None, None, _hr_client_error("HR access required.", status=403)
    scope = _hr_scope(hr)
    if scope is None:
        return hr, None, _hr_client_error("No branch is assigned to your account.", status=403)
    if write and not scope["head"]:
        return hr, scope, _hr_client_error("Only Head Office HR can add, edit or delete clients.", status=403)
    return hr, scope, None


def _hr_client_queryset(scope):
    clients = Client.objects.select_related("team_lead", "team_lead__branch")
    if not scope["head"]:
        clients = clients.filter(team_lead__branch_id=scope["branch"].pk)
    return clients.order_by("-created_at", "-id")


@never_cache
@require_GET
def hr_client_details(request):
    hr, scope, denied = _hr_client_access(request)
    if denied is not None:
        return HttpResponseForbidden("HR access and an assigned branch are required.")
    clients = _hr_client_queryset(scope)
    is_head = bool(scope["head"])
    if is_head:
        branch_choices = list(Branch.objects.order_by("-is_head_office", "name").values_list("pk", "name"))
        branch_choices.append(("none", "Not assigned"))
    else:
        branch_choices = [(scope["branch"].pk, scope["branch"].name)]
    return render(request, "hr/hr_client_details.html" if is_head else "hr/hr_client_details_readonly.html", {
        "current_user": hr,
        "hr_active": "client_details",
        "is_head": is_head,
        "branch_name": scope["branch"].name,
        "clients": clients,
        "total_clients": clients.count(),
        "active_clients": clients.filter(status="active").count(),
        "inactive_clients": clients.filter(status="inactive").count(),
        "team_leads": _hr_client_leads() if is_head else [],
        "branch_choices": branch_choices,
        "client_branch_choices": Client._meta.get_field("branch").flatchoices,
    })


@never_cache
@require_GET
def hr_view_client(request, pk):
    hr, scope, denied = _hr_client_access(request)
    if denied is not None:
        return denied
    client = _hr_client_queryset(scope).filter(pk=pk).first()
    if client is None:
        return _hr_client_error("Client not found.", status=404)
    return JsonResponse({"success": True, "client": _hr_client_data(client)})


@never_cache
@require_POST
def hr_add_client(request):
    hr, scope, denied = _hr_client_access(request, write=True)
    if denied is not None:
        return denied
    raw_id = request.POST.get("team_lead_id", "").strip()
    if not raw_id.isascii() or not raw_id.isdigit() or len(raw_id) > 18:
        return _hr_client_error("Select a valid Team Lead.")
    lead = _hr_client_leads().filter(pk=int(raw_id)).first()
    if lead is None:
        return _hr_client_error("Select an active Team Lead.")
    client = Client(team_lead=lead)
    error = _hr_client_save(request, client)
    if error is not None:
        return error
    return JsonResponse({"success": True, "message": "Client added successfully!", "client": _hr_client_data(client)}, status=201)


@never_cache
@require_POST
def hr_edit_client(request, pk):
    hr, scope, denied = _hr_client_access(request, write=True)
    if denied is not None:
        return denied
    client = _hr_client_queryset(scope).filter(pk=pk).first()
    if client is None:
        return _hr_client_error("Client not found.", status=404)
    # Retain the original assigned Team Lead, as in the Admin portal.
    error = _hr_client_save(request, client)
    if error is not None:
        return error
    return JsonResponse({"success": True, "message": "Client updated successfully!", "client": _hr_client_data(client)})


@never_cache
@require_http_methods(["DELETE"])
def hr_delete_client(request, pk):
    hr, scope, denied = _hr_client_access(request, write=True)
    if denied is not None:
        return denied
    client = _hr_client_queryset(scope).filter(pk=pk).first()
    if client is None:
        return _hr_client_error("Client not found.", status=404)
    try:
        client.delete()
    except (ProtectedError, RestrictedError, IntegrityError):
        return _hr_client_error("This client is linked to other records and cannot be deleted.", status=409)
    return JsonResponse({"success": True, "message": "Client deleted successfully!", "client_id": pk})
