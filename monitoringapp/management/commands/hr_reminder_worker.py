import time
import logging

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from monitoringapp.views import _process_hr_reminders


logger = logging.getLogger(__name__)


class Command(BaseCommand):

    help = "Process HR reminder notifications in background."

    def handle(self, *args, **options):

        self.stdout.write(
            self.style.SUCCESS(
                "HR Reminder Worker Started"
            )
        )

        try:

            while True:

                close_old_connections()

                try:

                    created = _process_hr_reminders()

                    if created:

                        self.stdout.write(
                            self.style.SUCCESS(
                                f"HR Reminders processed: {created}"
                            )
                        )

                except Exception:

                    logger.exception(
                        "HR Reminder Worker Error"
                    )

                finally:

                    close_old_connections()

                # Check reminder time every 5 seconds.
                time.sleep(5)

        except KeyboardInterrupt:

            self.stdout.write(
                "HR Reminder Worker Stopped"
            )