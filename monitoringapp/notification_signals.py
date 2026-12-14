

# Save as monitoringapp/notification_signals.py.
from django.db.models.signals import post_save, post_delete

from django.dispatch import receiver
from django.urls import reverse
from django.db import transaction
import logging
from uuid import uuid4
from .components.windows_push.delivery import send_windows_push

logger = logging.getLogger(__name__)
from .models import (
    Announcement, ProjectAssign, MorningReport, EveningReport,
    Task, Notepad, Knowledge, User, TeamLeadNotification,
)

from django.db import transaction
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver


def notify(recipient, kind, title, message, url='', event_key=None):
    if recipient is None:
        return

    fields = {
        "recipient": recipient,
        "kind": kind,
        "title": title,
        "message": message,
        "url": url,
    }

    if event_key:
        notification, created = TeamLeadNotification.objects.get_or_create(
            event_key=event_key,
            defaults=fields,
        )
        return notification

    return TeamLeadNotification.objects.create(**fields)

def _should_send_task_windows_push(notification):

    if notification.kind != "task":
        return True

    title = str(notification.title or "").strip().lower()
    message = str(notification.message or "").strip()

    # Team Lead assigns a task to Team Member.
    if title == "new task assigned":
        return True

    # Master Admin and HR task notifications.
    return (
        message.startswith(("Master Admin ", "HR "))
        and " task #" in message
    )



@receiver(post_save, sender=ProjectAssign)
def project_changed(sender, instance, created, **kwargs):
    action = "assigned" if created else "updated"

    notify(
        instance.assigned_by,
        "project",
        f"Project {action}",
        instance.work_name,
        reverse("teamlead_project_assigning"),
        event_key=(
            f"project-owner-event:{instance.pk}:"
            f"{instance.assigned_by_id}:{action}:{uuid4().hex}"
        ),
    )


# @receiver(post_delete, sender=ProjectAssign)
# def project_deleted(sender, instance, **kwargs):
#     notify(instance.assigned_by, 'project', 'Project deleted', instance.work_name,
#            reverse('teamlead_project_assigning'))

@receiver(post_delete, sender=ProjectAssign)
def project_deleted(sender, instance, **kwargs):
    notify(
        instance.assigned_by,
        "project",
        "Project deleted",
        instance.work_name,
        reverse("teamlead_project_assigning"),
        event_key=(
            f"project-owner-event:{instance.pk}:"
            f"{instance.assigned_by_id}:deleted:{uuid4().hex}"
        ),
    )
def report_received(instance, label):

    user = instance.user

    role = (
        str(user.job_Position or "")
        .strip()
        .lower()
        .replace(" ", "_")
    )

    # Only Team Member reports should notify Team Leads.
    if role != "team_member":
        return

    # Avoid notifying unrelated Team Leads.
    if not user.team_id:
        return

    leads = User.objects.filter(
        team_id=user.team_id,
        job_Position__iexact="Team Lead",
    )

    for lead in leads:
        notify(
            lead,
            "report",
            f"{label} report received",
            f"{user.name} submitted a {label.lower()} report.",
            reverse("teamlead_reports"),
            f"report:{label}:{instance.pk}:{lead.pk}",
        )
@receiver(post_save, sender=MorningReport)
def morning_report_received(sender, instance, created, **kwargs):
    if created:
        report_received(instance, 'Morning')


@receiver(post_save, sender=EveningReport)
def evening_report_received(sender, instance, created, **kwargs):
    if created:
        report_received(instance, 'Evening')


# @receiver(post_save, sender=Task)
# def task_changed(sender, instance, created, **kwargs):
#     notify(instance.created_by, 'task', 'Task created' if created else 'Task updated',
#            instance.title, reverse('teamlead_task'))


@receiver(post_save, sender=Task)
def task_changed(sender, instance, created, **kwargs):
    # Preserve the existing in-app notification to the creator.
    # The Windows Push receivers will filter this creator-only notice.
    notify(
        instance.created_by,
        "task",
        "Task created" if created else "Task updated",
        instance.title,
        reverse("teamlead_task"),
    )

    # Only a newly assigned Team Lead -> Team Member task
    # needs an additional notification for the Team Member.
    if not created or not instance.created_by_id or not instance.assigned_to_id:
        return

    creator = instance.created_by
    assignee = instance.assigned_to

    creator_role = (
        str(creator.job_Position or "")
        .strip()
        .lower()
        .replace(" ", "_")
    )
    assignee_role = (
        str(assignee.job_Position or "")
        .strip()
        .lower()
        .replace(" ", "_")
    )

    if (
        creator.pk != assignee.pk
        and creator_role == "team_lead"
        and assignee_role == "team_member"
    ):
        notify(
            assignee,
            "task",
            "New Task Assigned",
            f"{creator.name} assigned you a task: {instance.title}",
            reverse("teammember_task"),
            event_key=f"task-assigned:{instance.pk}:{assignee.pk}",
        )


@receiver(post_delete, sender=Task)
def task_deleted(sender, instance, **kwargs):
    notify(instance.created_by, 'task', 'Task deleted', instance.title,
           reverse('teamlead_task'))


@receiver(post_save, sender=Notepad)
def note_changed(sender, instance, created, **kwargs):
    notify(instance.user, 'note', 'Note added' if created else 'Note edited',
           instance.title, reverse('teamlead_notepad'))


@receiver(post_delete, sender=Notepad)
def note_deleted(sender, instance, **kwargs):
    notify(instance.user, 'note', 'Note deleted', instance.title,
           reverse('teamlead_notepad'))


@receiver(post_save, sender=Knowledge)
def resource_changed(sender, instance, created, **kwargs):
    notify(instance.user, 'resource', 'Resource added' if created else 'Resource updated',
           instance.title, reverse('teamlead_repository'))


@receiver(post_delete, sender=Knowledge)
def resource_deleted(sender, instance, **kwargs):
    notify(instance.user, 'resource', 'Resource deleted', instance.title,
           reverse('teamlead_repository'))



@receiver(
    post_save,
    sender=TeamLeadNotification,
    dispatch_uid="cybexel_teamlead_windows_push_v1",
)
def teamlead_windows_push_created(sender, instance, created, **kwargs):
    if not created:
        return
    if not _should_send_task_windows_push(instance):
            return
    WINDOWS_PUSH_KINDS = {
    "announcement",
    "report",
    "project",
    "task",
    "reminder",
    "leave",
    

}
    if (
        instance.kind == "project"
        and str(instance.event_key or "").startswith(
            "project-owner-event:"
        )
    ):
        return

    if instance.kind not in WINDOWS_PUSH_KINDS:
        return

    notification_id = instance.pk

    def deliver():
        import logging
        from .components.windows_push.delivery import send_windows_push

        logger = logging.getLogger(__name__)

        try:
            notification = (
                TeamLeadNotification.objects
                .select_related("recipient")
                .filter(pk=notification_id)
                .first()
            )

            if notification is None:
                return

            recipient = notification.recipient

            role = str(recipient.job_Position or "")
            role = role.strip().lower().replace(" ", "_")

            if role != "team_lead":
                return

            result = send_windows_push(
                recipient=recipient,
                portal="team_lead",
                title=notification.title,
                message=notification.message,
                url=notification.url or "/teamlead/notifications/",
                tag=f"teamlead-notification-{notification.pk}",
            )

            logger.info(
                "Team Lead Windows Push %s: %s",
                notification.pk,
                result,
            )

        except Exception:
            logger.exception(
                "Windows Push failed for notification %s",
                notification_id,
            )

    transaction.on_commit(deliver)

# ================================================================
# TEAM MEMBER WEB PUSH — additive receiver only.
# Leave the existing Team Lead receiver above unchanged.
# Notifications must be created for Team Member recipients elsewhere.
# ================================================================
@receiver(
    post_save,
    sender=TeamLeadNotification,
    dispatch_uid="cybexel_teammember_windows_push_v1",
)
def teammember_windows_push_created(sender, instance, created, **kwargs):
    if not created or instance.kind not in {
    "announcement",
    "project",
    "task",
    "reminder",
    "report",
    "leave",
}:
        return
    if not _should_send_task_windows_push(instance):
        return

    if not instance.recipient_id:
        return

    role = str(instance.recipient.job_Position or "").strip().lower().replace(" ", "_")
    if role != "team_member":
        return

    notification_id = instance.pk

    def deliver_to_member():
        try:
            notification = (
                TeamLeadNotification.objects.select_related("recipient")
                .filter(pk=notification_id).first()
            )
            if notification is None:
                return
            recipient = notification.recipient
            role_now = str(recipient.job_Position or "").strip().lower().replace(" ", "_")
            if role_now != "team_member":
                return

            # Never open Team Lead pages from Team Member push notifications.
            member_route = {
                "announcement": "teammember_announcements",
                "project": "teammember_project",
                "task": "teammember_task",
                "meeting": "teammember_google_meet",
                "reminder": "teammember_reminders",
                "report": "teammember_reports",
                "leave": "member_leave",
            }.get(notification.kind, "teammember_notifications")
            try:
                destination = reverse(member_route)
            except Exception:
                destination = reverse("teammember_notifications")

            result = send_windows_push(
                recipient=recipient,
                portal="team_member",
                title=notification.title,
                message=notification.message,
                url=destination,
                tag=f"teammember-notification-{notification.pk}",
            )
            logger.info("Team Member Windows Push %s: %s", notification.pk, result)
        except Exception:
            logger.exception("Team Member Windows Push failed for notification %s", notification_id)

    transaction.on_commit(deliver_to_member)



# ================================================
# TEAM MEMBER - GOOGLE MEET WINDOWS PUSH
# ================================================

from django.db.models.signals import m2m_changed
from .models import GoogleMeeting
from django.urls import reverse as url_reverse

@receiver(
    m2m_changed,
    sender=GoogleMeeting.participants.through,
    dispatch_uid="teammember_google_meet_push_v1",
)
def teammember_google_meet_push(
    sender, instance, action, reverse, pk_set, **kwargs
):
    if action != "post_add" or reverse or not pk_set:
        return

    # Master Admin already has its own notification flow.
    if instance.is_master_admin_meeting:
        return

    meeting_id = instance.pk
    member_ids = list(
        User.objects.filter(
            pk__in=pk_set,
            job_Position__iexact="Team Member",
        ).values_list("pk", flat=True)
    )

    def deliver():
        try:
            meeting = GoogleMeeting.objects.filter(
                pk=meeting_id
            ).first()

            if meeting is None:
                return

            for member in User.objects.filter(pk__in=member_ids):
                # Check that the user is still invited.
                if not meeting.participants.filter(
                    pk=member.pk
                ).exists():
                    continue

                notify(
                    recipient=member,
                    kind="meeting",
                    title="New Google Meet Scheduled",
                    message=(
                        f"{meeting.purpose} - "
                        f"{meeting.date:%d %b %Y} "
                        f"at {meeting.time:%I:%M %p}"
                    ),
                    url=url_reverse("teammember_google_meet"),
                    event_key=(
                        f"member-meeting-invite:"
                        f"{meeting.pk}:{member.pk}"
                    ),
                )

        except Exception:
            logger.exception(
                "Team Member Google Meet notification failed"
            )

    transaction.on_commit(deliver)


# Admin in-app feed events; does not alter existing Team Lead/Member signals or push.
from . import admin_notification_events  # noqa: F401


@receiver(
    post_save,
    sender=Announcement,
    dispatch_uid="cybexel_management_announcement_windows_push_v1",
)
def management_announcement_windows_push(sender, instance, created, **kwargs):
    # Only newly published announcements; no push on every edit/save.
    if not created or not getattr(instance, "is_active", True):
        return

    # HR announcements: selected recipients only.
    if instance.created_by_id:

        author_role = (
            str(instance.created_by.job_Position or "")
            .strip()
            .lower()
            .replace(" ", "_")
        )

        if author_role in {"hr", "hr_team"}:
            return

    announcement_id = instance.pk

    def deliver_to_management():
        try:
            announcement = Announcement.objects.filter(
                pk=announcement_id, is_active=True
            ).first()
            if announcement is None:
                return

            destination = reverse("admin_announcements")
            recipients = User.objects.filter(job_Position__iexact="Management")

            for admin in recipients.iterator():
                result = send_windows_push(
                    recipient=admin,
                    portal="management",
                    title="New Announcement",
                    message=str(announcement.title),
                    url=destination,
                    tag=f"admin-announcement-{announcement.pk}",
                )
                logger.info(
                    "Admin announcement push: announcement=%s recipient=%s result=%s",
                    announcement.pk, admin.pk, result,
                )
        except Exception:
            logger.exception(
                "Admin announcement Windows Push failed: announcement=%s",
                announcement_id,
            )

    transaction.on_commit(deliver_to_management)



# def queue_announcement_recipient_notifications(announcement_id):
#     from .models import AnnouncementRecipient

#     def deliver():
#         announcement = Announcement.objects.filter(
#             pk=announcement_id,
#             is_active=True,
#         ).first()

#         if not announcement or announcement.is_master_admin_announcement:
#             return

#         author = (
#             "Admin" if announcement.is_admin_announcement
#             else announcement.created_by.name
#             if announcement.created_by else "Team Lead"
#         )

#         recipients = AnnouncementRecipient.objects.filter(
#             announcement_id=announcement_id,
#             recipient__job_Position__in=["Team Lead", "Team Member"],
#         ).select_related("recipient")

#         for item in recipients.iterator():
#             role = item.recipient.job_Position.strip().lower()

#             if role == "team lead":
#                 page = "teamlead_announcements"
#             elif role == "team member":
#                 page = "teammember_announcements"
#             else:
#                 continue

#             TeamLeadNotification.objects.get_or_create(
#                 event_key=f"announcement-invite:{announcement.pk}:{item.recipient_id}",
#                 defaults={
#                     "recipient": item.recipient,
#                     "kind": "announcement",
#                     "title": "New Announcement",
#                     "message": f"From {author}: {announcement.message[:250]}",
#                     "url": reverse(page),
#                 },
#             )

#     transaction.on_commit(deliver)



def queue_announcement_recipient_notifications(
    announcement_id,
    event_type="created",
):
    from .models import AnnouncementRecipient

    if event_type not in {"created", "updated", "deleted"}:
        return

    def deliver():
        announcement = Announcement.objects.filter(
            pk=announcement_id
        ).first()

        if announcement is None:
            return

        if announcement.is_master_admin_announcement:
            return

        if not announcement.is_active and event_type != "deleted":
            return

        author_role = (
            str(announcement.created_by.job_Position or "")
            .strip()
            .lower()
            .replace(" ", "_")
            if announcement.created_by
            else ""
        )

        if announcement.is_admin_announcement:
            author = "Admin"

        elif author_role in {"hr", "hr_team"}:
            author = "HR"

        elif announcement.created_by:
            author = announcement.created_by.name

        else:
            author = "Team Lead"

        titles = {
            "created": "New Announcement",
            "updated": "Announcement Updated",
            "deleted": "Announcement Deleted",
        }

        if author_role in {"hr", "hr_team"}:
            titles = {
                "created": "New Announcement from HR",
                "updated": "HR Announcement Updated",
                "deleted": "HR Announcement Deleted",
            }

        # recipients = AnnouncementRecipient.objects.filter(
        #     announcement_id=announcement_id
        # ).select_related("recipient")
        recipients = AnnouncementRecipient.objects.filter(
            announcement_id=announcement_id
        ).select_related("recipient")

        # Never notify the Team Lead who created the announcement.
        if announcement.created_by_id:
            recipients = recipients.exclude(
                recipient_id=announcement.created_by_id
            )

                # Do not notify the Team Lead who created the announcement.
        if announcement.created_by_id:
                    recipients = recipients.exclude(
                        recipient_id=announcement.created_by_id
                    )

        event_stamp = announcement.updated_at.isoformat()

        for item in recipients.iterator():
            role = (
                item.recipient.job_Position or ""
            ).strip().lower().replace("_", " ")

            if role == "team lead":
                page = "teamlead_announcements"
            elif role == "team member":
                page = "teammember_announcements"
            else:
                continue

            TeamLeadNotification.objects.get_or_create(
                event_key=(
                    f"announcement-invite:{event_type}:"
                    f"{announcement.pk}:{item.recipient_id}:"
                    f"{event_stamp}"
                ),
                defaults={
                    "recipient": item.recipient,
                    "kind": "announcement",
                    "title": titles[event_type],
                    "message": (
                        f"From {author}: "
                        f"{announcement.message[:250]}"
                    ),
                    "url": reverse(page),
                },
            )

    transaction.on_commit(deliver)

# ==========================================================
# HR WINDOWS PUSH NOTIFICATIONS
# ==========================================================

from .models import HRNotification


@receiver(
    post_save,
    sender=HRNotification,
    dispatch_uid="cybexel_hr_windows_push_v1",
)
def hr_windows_push_created(sender, instance, created, **kwargs):

    if not created or kwargs.get("raw"):
        return
    # Prevent HR's own leave approval/rejection popup.
    if instance.kind == "leave":
        if str(instance.title or "").strip().lower() in {
            "leave approved",
            "leave rejected",
        }:
            return
        
    # HR Reminder Windows Push - due events only.
    if instance.kind == "reminder":

        title = str(instance.title or "").strip().lower()

        if not title.startswith("reminder:"):
            return

    # Prevent HR's own announcement notifications.
    if instance.kind == "announcement":
        if str(instance.title or "").strip().lower() in {
            "announcement published",
            "announcement deleted",
            "announcement updated",
        }:
            return

    WINDOWS_PUSH_KINDS = {
        "announcement",
        "project",
        "task",
        "report",
        "reminder",
        "leave",
        "department_request",
        "reminder",
    }

    if instance.kind not in WINDOWS_PUSH_KINDS:
        return

    if not instance.recipient_id:
        return

    notification_id = instance.pk

    def deliver_to_hr():

        try:
            notification = (
                HRNotification.objects
                .select_related("recipient")
                .filter(pk=notification_id)
                .first()
            )

            if notification is None:
                return

            recipient = notification.recipient

            role = (
                str(recipient.job_Position or "")
                .strip()
                .lower()
                .replace(" ", "_")
            )

            if role not in {"hr", "hr_team"}:
                return

            result = send_windows_push(
                recipient=recipient,
                portal="hr",
                title=notification.title,
                message=(
                    notification.message
                    if notification.kind in {"report", "leave","department_request",}
                    else "Reminder"
                ),
                url=(
                    notification.url
                    or reverse("hr_notifications")
                ),
                tag=f"hr-notification-{notification.pk}",
            )

            logger.info(
                "HR Windows Push %s: %s",
                notification.pk,
                result,
            )

        except Exception:
            logger.exception(
                "HR Windows Push failed for notification %s",
                notification_id,
            )

    transaction.on_commit(deliver_to_hr)

# ==========================================================
# HR - PERSONAL AND GROUP CHAT WINDOWS NOTIFICATIONS
# ==========================================================

from chat.models import ChatMessage
from .models import GroupMessage, GroupMember


def _is_hr_chat_user(user):
    role = (
        str(user.job_Position or "")
        .strip()
        .lower()
        .replace(" ", "_")
    )

    return role in {"hr", "hr_team"}


# ==========================================================
# HR PERSONAL CHAT WINDOWS PUSH
# ==========================================================

@receiver(
    post_save,
    sender=ChatMessage,
    dispatch_uid="cybexel_hr_personal_chat_push_v1",
)
def hr_personal_chat_windows_push(
    sender, instance, created, **kwargs
):

    if not created or kwargs.get("raw"):
        return

    if instance.deleted_for_everyone:
        return

    message_id = instance.pk

    def deliver():

        try:
            message = (
                ChatMessage.objects
                .select_related("conversation", "sender")
                .filter(
                    pk=message_id,
                    deleted_for_everyone=False,
                )
                .first()
            )

            if message is None:
                return

            room = message.conversation

            if room.user1_id == message.sender_id:
                recipient = room.user2

            elif room.user2_id == message.sender_id:
                recipient = room.user1

            else:
                return

            if recipient.pk == message.sender_id:
                return

            if not _is_hr_chat_user(recipient):
                return

            if message.hidden_for.filter(pk=recipient.pk).exists():
                return

            result = send_windows_push(
                recipient=recipient,
                portal="hr",
                title=f"New message from {message.sender.name}",
                message="You have a new chat message.",
                url=reverse(
                    "hr_chat_room",
                    args=[message.sender_id],
                ),
                tag=f"hr-personal-chat-{message.pk}",
            )

            logger.info(
                "HR Personal Chat Windows Push %s: %s",
                message.pk,
                result,
            )

        except Exception:
            logger.exception(
                "HR Personal Chat Windows Push failed: %s",
                message_id,
            )

    transaction.on_commit(deliver)


# ==========================================================
# HR GROUP CHAT WINDOWS PUSH
# ==========================================================

@receiver(
    post_save,
    sender=GroupMessage,
    dispatch_uid="cybexel_hr_group_chat_push_v1",
)
def hr_group_chat_windows_push(
    sender, instance, created, **kwargs
):

    if not created or kwargs.get("raw"):
        return

    if instance.deleted_for_everyone:
        return

    message_id = instance.pk

    def deliver():

        try:
            message = (
                GroupMessage.objects
                .select_related("group", "sender")
                .filter(
                    pk=message_id,
                    deleted_for_everyone=False,
                )
                .first()
            )

            if message is None:
                return

            if not GroupMember.objects.filter(
                group_id=message.group_id,
                user_id=message.sender_id,
            ).exists():
                return

            members = (
                GroupMember.objects
                .filter(group_id=message.group_id)
                .exclude(user_id=message.sender_id)
                .select_related("user")
            )

            for membership in members:

                recipient = membership.user

                if not _is_hr_chat_user(recipient):
                    continue

                if message.hidden_for.filter(pk=recipient.pk).exists():
                    continue

                try:
                    result = send_windows_push(
                        recipient=recipient,
                        portal="hr",
                        title=f"New message in {message.group.name}",
                        message=(
                            f"{message.sender.name} "
                            "sent a group message."
                        ),
                        url=reverse(
                            "hr_group_chat_view",
                            args=[message.group_id],
                        ),
                        tag=(
                            f"hr-group-chat-{message.pk}"
                            f"-{recipient.pk}"
                        ),
                    )

                    logger.info(
                        "HR Group Chat Windows Push %s: %s",
                        message.pk,
                        result,
                    )

                except Exception:
                    logger.exception(
                        "HR Group Chat delivery failed: %s",
                        recipient.pk,
                    )

        except Exception:
            logger.exception(
                "HR Group Chat Windows Push failed: %s",
                message_id,
            )

    transaction.on_commit(deliver)

