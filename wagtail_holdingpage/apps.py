from django.apps import AppConfig
from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models.signals import post_save, pre_save

from wagtail_holdingpage.signals import holdingpage_toggled


def clear_cache(sender, **kwargs):
    # Keep the check here, so we can override the setting during tests
    if getattr(settings, "HOLDINGPAGE_CLEAR_CACHE_ON_SAVE", False):
        cache.clear()


def remember_previous_active(sender, instance, raw=False, **kwargs):
    """Store the saved holdingpage_active value (None for a new row)."""
    instance._holdingpage_was_active = (
        sender.objects.filter(pk=instance.pk)
        .values_list("holdingpage_active", flat=True)
        .first()
        if instance.pk is not None and not raw
        else None
    )


def send_toggled_signal(sender, instance, raw=False, using=None, **kwargs):
    """Send holdingpage_toggled after commit if holdingpage_active changed."""
    was_active = bool(getattr(instance, "_holdingpage_was_active", None))
    active = instance.holdingpage_active
    if raw or was_active == active:
        return

    transaction.on_commit(
        lambda: holdingpage_toggled.send(
            sender=sender, instance=instance, site=instance.site, active=active
        ),
        using=using,
    )


class WagtailHoldingpageAppConfig(AppConfig):
    name = "wagtail_holdingpage"

    def ready(self):
        model = self.get_model("HoldingPageSettings")
        post_save.connect(clear_cache, sender=model)
        pre_save.connect(remember_previous_active, sender=model)
        post_save.connect(send_toggled_signal, sender=model)
