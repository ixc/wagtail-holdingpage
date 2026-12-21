from django.dispatch import Signal

# Sent after the transaction that turns a site's holding page on or off
# commits. Receivers get: sender (HoldingPageSettings), instance, site, and
# active (the new value of holdingpage_active). Use it to purge page caches,
# which would otherwise keep serving pages while the holding page is on.
holdingpage_toggled = Signal()
