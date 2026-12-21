from django.conf import settings
from django.http import HttpResponseRedirect
from wagtail.models import Site

from wagtail_holdingpage import holdingpage_registry
from wagtail_holdingpage.decorators import AllowedView
from wagtail_holdingpage.hooks import allow_staff
from wagtail_holdingpage.models import HoldingPageSettings
from wagtail_holdingpage.views import UncachedTemplateView


class HoldingPageMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        site = Site.find_for_request(request)
        self.holdingpage_settings = HoldingPageSettings.for_site(site=site)

        return self.get_response(request)

    def _matches_allowed_view(self, view):
        return view in holdingpage_registry.allowed_views

    def _matches_allowed_path(self, path):
        for pattern in holdingpage_registry.allowed_url_patterns:
            if pattern.match(path) is not None:
                return True
        for pattern in self.holdingpage_settings.allowed_url_regexes():
            if pattern.match(path) is not None:
                return True
        return False

    def _is_allowed_request(self, request, view_func):
        return (
            isinstance(view_func, AllowedView)
            or self._matches_allowed_view(view_func)
            or self._matches_allowed_path(request.path)
        )

    def _passes_hooks(self, request):
        # Copy the registered hooks so the per-site allow_staff setting never
        # leaks into the process-wide registry, and so into later requests.
        hooks = list(holdingpage_registry.hooks)
        if self.holdingpage_settings.allow_staff and allow_staff not in hooks:
            hooks.append(allow_staff)
        return any(hook(request) for hook in hooks)

    def _holdingpage_response(self, request):
        holdingpage_redirect_url = holdingpage_registry.holdingpage_url
        if (
            holdingpage_redirect_url
            and holdingpage_redirect_url != request.get_full_path()
        ):
            return HttpResponseRedirect(holdingpage_redirect_url)

        template_name = getattr(
            settings,
            "HOLDINGPAGE_TEMPLATE_NAME",
            "wagtail_holdingpage/holdingpage.html",
        )
        return UncachedTemplateView.as_view(template_name=template_name)(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not self.holdingpage_settings.holdingpage_active:
            return None

        # Use the view Django already resolved. Re-resolving
        # request.get_full_path() would include the query string, so an allowed
        # view requested with one wouldn't resolve.
        # Check allowed views and paths before hooks: hooks such as allow_staff
        # read request.user, which loads the session, and allowed public
        # endpoints shouldn't pay for that.
        if self._is_allowed_request(request, view_func):
            return None

        if self._passes_hooks(request):
            return None

        return self._holdingpage_response(request)
