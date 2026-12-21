# wagtail-holdingpage

Proudly supported by the [Australian Museum](https://australian.museum/).

A widget for Wagtail's admin that gives you an admin interface to
control turning 'holding page mode' on and off for your website
while you deploy and test updates.

When 'holding page mode' is on, visitors will see the holding page template instead of the normal site content, and the response code will be `503 Service Unavailable`. Holding page responses are decorated with Django's `never_cache` decorator.

## Use

When holding page mode is on, it will display a nice-looking
maintenance page, but optionally allow some Wagtail pages to behave as
normal, or allow the site to behave as normal for admins. In your
settings file you can exclude certain URLs (eg `/admin`) or certain requests
from being affected.

![Holding Page Settings Screenshot](./docs/images/holding_page_settings.png)

## Installation

```
python3 -m pip install wagtail-holdingpage
```

Add `"wagtail_holdingpage.apps.WagtailHoldingpageAppConfig"` to `INSTALLED_APPS`.

Add `"wagtail_holdingpage.middleware.HoldingPageMiddleware"` to `MIDDLEWARE`, normally _below_ any session and authentication middleware.

Set `HOLDINGPAGE_TEMPLATE_NAME` in your Django settings to the path of the template you want to use for the holding page. Alternatively, override the default template "wagtail_holdingpage/holding_page.html".

Optionally, add the following settings to your settings file, for example:

```python
HOLDINGPAGE_ALLOWED_URL_PATTERNS = [
    "^/admin/*",
    "^/robots.txt",
    "/favicon.ico",
]
```

Optionally, create additional hooks to allow certain requests to bypass the holding page. See `hooks.py` for an example. `HoldingpageSettings` allows you to control whether the `allow_staff` hook is enabled via the Wagtail admin. The `allow_staff` hook lets through any user with Wagtail's "Can access Wagtail admin" permission (`wagtailadmin.access_admin`), which includes superusers. Django's `is_staff` flag is not used. Alternatively, you can configure it to be always enabled via `HOLDINGPAGE_HOOKS` (overrides the admin setting).

```python
HOLDINGPAGE_HOOKS = [
    "myapp.hooks.my_hook",
]
```

Optionally, set `HOLDINGPAGE_REDIRECT_URL` in your Django settings to specify a URL to which visitors should be 302 redirected when the holding page is active. This _can_ be useful if the holding page is external, but note that visitors may remain on that redirect destination and simply refresh it and so they'll never know when holding page mode is turned off. You might need a way to redirect them back to the main site once the holding page mode is turned off.

```python
HOLDINGPAGE_REDIRECT_URL = "https://otherdomain.com/maintenance/"
```

## Order of checks

When holding page mode is on, a request is let through if, in order:

1. its view is decorated with `wagtail_holdingpage.decorators.allowed_view`, or
   listed in `HOLDINGPAGE_ALLOWED_VIEWS` (the query string doesn't matter);
2. its path matches `HOLDINGPAGE_ALLOWED_URL_PATTERNS` or an allowed page; or
3. a hook returns `True` (`HOLDINGPAGE_HOOKS`, plus `allow_staff` if enabled).

Hooks only run when nothing earlier matched, so allowed public endpoints don't
load the session.

## Signals

`wagtail_holdingpage.signals.holdingpage_toggled` is sent when a site's holding
page is turned on or off, after the change commits. Receivers get `sender`
(`HoldingPageSettings`), `instance`, `site` and `active` (the new value). It
isn't sent for saves that don't change `holdingpage_active` (including
`save(update_fields=...)` without it), for `loaddata`, or for
`QuerySet.update()`.

Use it to purge page caches. Without that, a cache in front of the middleware
keeps serving pages after the holding page is turned on:

```python
from django.dispatch import receiver
from wagtail_holdingpage.signals import holdingpage_toggled


@receiver(holdingpage_toggled)
def purge_page_cache(sender, site, active, **kwargs): ...
```

`HOLDINGPAGE_CLEAR_CACHE_ON_SAVE = True` still clears Django's `default` cache
on every settings save.
