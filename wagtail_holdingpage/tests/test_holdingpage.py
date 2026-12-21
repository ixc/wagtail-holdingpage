import re
from http import HTTPStatus

import wagtail_factories
from ddt import data, ddt
from django.conf import settings
from django.contrib.auth.models import Group, Permission, User
from django.core.cache import cache
from django.test import TestCase, override_settings
from wagtail.models import Page, Site

from wagtail_holdingpage import holdingpage_registry
from wagtail_holdingpage.factories import (
    HoldingPageAllowedPageFactory,
    HoldingPageSettingsFactory,
    SuperAdminFactory,
    UserFactory,
)
from wagtail_holdingpage.signals import holdingpage_toggled
from wagtail_holdingpage.tests.testapp import hooks as testapp_hooks
from wagtail_holdingpage.tests.testapp.views import another_view


class HoldingPageTestMixin:
    def setUp(self):
        super().setUp()
        self.staff_user = SuperAdminFactory.create()
        self.notstaff_user = UserFactory.create()
        holdingpage_registry.load_settings()

        Site.objects.all().delete()
        Page.objects.all().delete()

        self.root_page = wagtail_factories.PageFactory.create(title="Root")
        self.home_page = wagtail_factories.PageFactory(
            parent=self.root_page, title="Homepage"
        )
        self.site = wagtail_factories.SiteFactory(
            site_name="Example Site",
            root_page=self.home_page,
            is_default_site=True,  # important
            port=8000,
        )
        # Site/page ids are reused across tests, so stale cached root paths
        # from a previous test can resolve URLs against the wrong site.
        Site.clear_site_root_paths_cache()

    def tearDown(self):
        super().tearDown()
        User.objects.all().delete()
        Site.clear_site_root_paths_cache()

    # Util functions --------------------------------------------------------

    def assertHoldingPageRedirect(self, url):
        # Should render the holding page template, for any url.
        response = self.client.get(url, follow=True)
        holdingpage_url = getattr(settings, "HOLDINGPAGE_URL", None)
        self.assertEqual(response.redirect_chain, [(holdingpage_url, 302)])
        self.assertContains(
            response,
            text="This is a holding page",
            count=1,
            status_code=HTTPStatus.SERVICE_UNAVAILABLE,
        )
        return response

    def assertHoldingPageRender(self, url):
        # Should render the holding page template, for any url.
        response = self.client.get(url, follow=True)
        self.assertTemplateUsed(response, "wagtail_holdingpage/holdingpage.html")
        self.assertEqual(response.status_code, HTTPStatus.SERVICE_UNAVAILABLE)
        return response

    def assertHoldingPage(self, url, holdingpage_url):
        if holdingpage_url:
            return self.assertHoldingPageRedirect(url)
        return self.assertHoldingPageRender(url)

    def assertNormalPage(self, url):
        response = self.client.get(url)
        self.assertContains(
            response, text="Normal page", count=1, status_code=HTTPStatus.OK
        )
        return response


@ddt
@override_settings(
    ROOT_URLCONF="wagtail_holdingpage.tests.urls",
    HOLDINGPAGE_ALLOWED_VIEWS=["wagtail_holdingpage.tests.testapp.views.a_view"],
    HOLDINGPAGE_TEMPLATE_NAME="wagtail_holdingpage/holdingpage.html",
)
class HoldingPageMiddlewareTestCase(HoldingPageTestMixin, TestCase):
    def tearDown(self):
        super().tearDown()
        cache.clear()

    # Actual tests --------------------------------------------------------

    def test_disabled_middleware(self):
        "Explicitly disabling the holdingpage_activated setting should work"
        HoldingPageSettingsFactory(site=self.site, holdingpage_active=False)
        holdingpage_registry.load_settings()
        self.assertNormalPage("/")

    @data(
        None,
        "/holding-test/",
    )
    def test_enabled_middleware(self, holdingpage_url):
        HoldingPageSettingsFactory(site=self.site, holdingpage_active=True)
        with override_settings(HOLDINGPAGE_URL=holdingpage_url):
            holdingpage_registry.load_settings()
            self.assertHoldingPage("/", holdingpage_url)

    @data(
        None,
        "/holding-test/",
    )
    def test_holdingpage_not_cached(self, holdingpage_url):
        HoldingPageSettingsFactory(site=self.site, holdingpage_active=True)
        with override_settings(
            HOLDINGPAGE_URL=holdingpage_url,
        ):
            holdingpage_registry.load_settings()
            response = self.assertHoldingPage("/", holdingpage_url)
            self.assertEqual(
                response["Cache-Control"],
                "max-age=0, no-cache, no-store, must-revalidate, private",
            )

    @data(
        None,
        "/holding-test/",
    )
    def test_without_view_hooks(self, holdingpage_url):
        HoldingPageSettingsFactory(site=self.site, holdingpage_active=True)
        with override_settings(
            HOLDINGPAGE_HOOKS=[],
            HOLDINGPAGE_URL=holdingpage_url,
            IS_ADMIN_SITE=True,
        ):
            holdingpage_registry.load_settings()
            self.client.force_login(user=self.notstaff_user)
            self.assertHoldingPage("/", holdingpage_url)
            self.client.force_login(user=self.staff_user)
            self.assertHoldingPage("/", holdingpage_url)

    @data(
        None,
        "/holding-test/",
    )
    def test_with_view_hooks(self, holdingpage_url):
        HoldingPageSettingsFactory(site=self.site, holdingpage_active=True)
        with override_settings(
            HOLDINGPAGE_HOOKS=["wagtail_holdingpage.hooks.allow_staff"],
            HOLDINGPAGE_URL=holdingpage_url,
            IS_ADMIN_SITE=True,
        ):
            holdingpage_registry.load_settings()
            self.client.force_login(user=self.notstaff_user)
            self.assertHoldingPage("/", holdingpage_url)
            self.client.force_login(user=self.staff_user)
            self.assertNormalPage("/")

    @data(
        None,
        "/holding-test/",
    )
    def test_allowed_paths(self, holdingpage_url):
        HoldingPageSettingsFactory(site=self.site, holdingpage_active=True)
        with override_settings(
            HOLDINGPAGE_URL=holdingpage_url,
        ):
            holdingpage_registry.load_settings()
            old_paths = holdingpage_registry.allowed_url_patterns  # Back up old paths
            self.assertNormalPage("/a_path/")  # Explicitly allowed in setUp above
            self.assertHoldingPage("/another_path/", holdingpage_url)

            holdingpage_registry.allowed_url_patterns = old_paths + [
                re.compile("^/another_path/$")
            ]
            self.assertNormalPage("/another_path/")
            self.assertHoldingPage("/another_path/folder/", holdingpage_url)

            holdingpage_registry.allowed_url_patterns = old_paths + [
                re.compile("^/another_path(.*)$")
            ]
            self.assertNormalPage("/another_path/")
            self.assertNormalPage("/another_path/folder/")

            holdingpage_registry.allowed_url_patterns = old_paths  # Restore old paths

    @data(
        None,
        "/holding-test/",
    )
    def test_decorated_views(self, holdingpage_url):
        HoldingPageSettingsFactory(site=self.site, holdingpage_active=True)
        with override_settings(
            HOLDINGPAGE_URL=holdingpage_url,
        ):
            holdingpage_registry.load_settings()
            self.assertNormalPage("/decorated/")
            self.assertHoldingPage("/not_decorated/", holdingpage_url)

    @data(
        None,
        "/holding-test/",
    )
    def test_allowed_views(self, holdingpage_url):
        HoldingPageSettingsFactory(site=self.site, holdingpage_active=True)
        with override_settings(
            HOLDINGPAGE_URL=holdingpage_url,
        ):
            holdingpage_registry.load_settings()
            old_views = holdingpage_registry.allowed_views  # Back up old views
            self.assertNormalPage("/a_view/")  # Explicitly allowed in setUp above
            self.assertHoldingPage("/another_view/", holdingpage_url)

            holdingpage_registry.allowed_views = old_views + [another_view]
            self.assertNormalPage("/a_view/")
            self.assertNormalPage("/another_view/")

            holdingpage_registry.allowed_views = old_views  # Restore old paths

    def test_allowed_view_with_query_string(self):
        HoldingPageSettingsFactory(site=self.site, holdingpage_active=True)
        holdingpage_registry.load_settings()
        self.assertNormalPage("/exact/a_view/?month=1")

    def test_decorated_view_with_query_string(self):
        HoldingPageSettingsFactory(site=self.site, holdingpage_active=True)
        holdingpage_registry.load_settings()
        self.assertNormalPage("/exact/decorated/?month=1")

    @override_settings(
        HOLDINGPAGE_HOOKS=["wagtail_holdingpage.tests.testapp.hooks.recording_hook"]
    )
    def test_hooks_are_not_run_for_allowed_views_or_paths(self):
        HoldingPageSettingsFactory(site=self.site, holdingpage_active=True)
        holdingpage_registry.load_settings()
        testapp_hooks.calls.clear()
        self.addCleanup(testapp_hooks.calls.clear)

        self.assertNormalPage("/a_view/")
        self.assertNormalPage("/decorated/")
        self.assertNormalPage("/a_path/")
        self.assertEqual(testapp_hooks.calls, [])

        self.assertHoldingPage("/not_decorated/", holdingpage_url=None)
        self.assertEqual(testapp_hooks.calls, ["/not_decorated/"])


@ddt
@override_settings(
    ROOT_URLCONF="wagtail_holdingpage.tests.urls",
    HOLDINGPAGE_ALLOWED_VIEWS=["wagtail_holdingpage.tests.testapp.views.a_view"],
    HOLDINGPAGE_TEMPLATE_NAME="wagtail_holdingpage/holdingpage.html",
)
class SettingsTest(HoldingPageTestMixin, TestCase):
    admin_path = "/admin/"

    def setUp(self):
        super().setUp()
        self.model_path = "settings/wagtail_holdingpage/holdingpagesettings/"  # example: "page/" or "pages/basicpage/

    def get_edit_instance_path(self, instance):
        """example: /admin/settings/wagtail_holdingpage/holdingpagesettings/888/"""
        return f"{self.admin_path}{self.model_path}{instance.site_id}/"

    def get_edit_instance_as_admin(self, instance, admin=None):
        """Load the edit page for a settings instance as an admin user."""
        path = self.get_edit_instance_path(instance)
        if admin is not None:
            self.client.force_login(admin)
        return self.client.get(path)

    def assert_page_loading(self, path, status_code=HTTPStatus.OK):
        response = self.client.get(path)
        self.assertEqual(response.status_code, status_code)
        return response

    @data(
        True,
        False,
    )
    def test_holding_page_active(self, holdingpage_active):
        HoldingPageSettingsFactory(
            site=self.site, holdingpage_active=holdingpage_active
        )
        holdingpage_registry.load_settings()
        if holdingpage_active:
            self.assertHoldingPage("/", holdingpage_url=None)
        else:
            self.assertNormalPage("/")

    @data(
        True,
        False,
    )
    def test_allow_staff(self, allow_staff):
        HoldingPageSettingsFactory(
            site=self.site, holdingpage_active=True, allow_staff=allow_staff
        )
        holdingpage_registry.load_settings()
        if allow_staff:
            self.client.force_login(self.notstaff_user)
            self.assertHoldingPage("/", holdingpage_url=None)
            self.client.force_login(self.staff_user)
            self.assertNormalPage("/")
        else:
            self.client.force_login(self.notstaff_user)
            self.assertHoldingPage("/", holdingpage_url=None)
            self.client.force_login(self.staff_user)
            self.assertHoldingPage("/", holdingpage_url=None)

    def test_allow_staff_uses_wagtail_admin_access(self):
        """Wagtail admin access, not Django's is_staff flag, bypasses the page."""
        HoldingPageSettingsFactory(
            site=self.site, holdingpage_active=True, allow_staff=True
        )
        holdingpage_registry.load_settings()

        with self.subTest("Wagtail editor without is_staff"):
            self.client.force_login(self.create_wagtail_editor(is_staff=False))
            self.assertNormalPage("/")

        with self.subTest("is_staff user without Wagtail admin access"):
            self.client.force_login(
                UserFactory.create(username="djangostaff", is_staff=True)
            )
            self.assertHoldingPage("/", holdingpage_url=None)

    def test_unticking_allow_staff_takes_effect_immediately(self):
        settings = HoldingPageSettingsFactory(
            site=self.site, holdingpage_active=True, allow_staff=True
        )
        holdingpage_registry.load_settings()
        self.client.force_login(self.staff_user)
        self.assertNormalPage("/")

        settings.allow_staff = False
        settings.save()

        self.assertHoldingPage("/", holdingpage_url=None)

    def create_wagtail_editor(self, **kwargs):
        editors = Group.objects.create(name="Holding page test editors")
        editors.permissions.add(
            Permission.objects.get(
                content_type__app_label="wagtailadmin", codename="access_admin"
            )
        )
        user = UserFactory.create(username="editor", **kwargs)
        user.groups.add(editors)
        return user

    @data(
        True,
        False,
    )
    def test_cache_cleared_on_settings_change(self, clear_cache):
        settings = HoldingPageSettingsFactory(site=self.site, holdingpage_active=True)
        with override_settings(HOLDINGPAGE_CLEAR_CACHE_ON_SAVE=clear_cache):
            cache.set("test", "test", 100)
            self.assertEqual(cache.get("test"), "test")
            settings.holdingpage_active = False
            settings.save()
            self.assertEqual(bool(cache.get("test")), not clear_cache)

    @override_settings(IS_ADMIN_SITE=True)
    def test_settings__can_edit(self):
        settings = HoldingPageSettingsFactory(site=self.site, holdingpage_active=False)
        response = self.get_edit_instance_as_admin(
            instance=settings, admin=self.staff_user
        )
        self.assertEqual(response.status_code, 200)

    @override_settings(IS_ADMIN_SITE=True)
    def test_settings__can_allow_pages_admin(self):
        settings = HoldingPageSettingsFactory(site=self.site, holdingpage_active=False)
        response = self.get_edit_instance_as_admin(
            instance=settings, admin=self.staff_user
        )
        self.assertContains(response, "allowed_pages-TOTAL_FORMS")

    @data(True, False)
    @override_settings(IS_ADMIN_SITE=True)
    def test_settings__can_allow_pages(self, include_descendants):
        settings = HoldingPageSettingsFactory(site=self.site, holdingpage_active=False)
        HoldingPageAllowedPageFactory(
            settings=settings,
            page=self.home_page,
            include_descendants=include_descendants,
        )
        expected_url = re.compile("^/") if include_descendants else re.compile("^/$")
        self.assertTrue(expected_url in settings.allowed_url_regexes())

    @data(True, False)
    @override_settings(IS_ADMIN_SITE=True)
    def test_settings__allowed_pages_are_accessible(self, include_descendants):
        settings = HoldingPageSettingsFactory(site=self.site, holdingpage_active=True)
        allowed_child = wagtail_factories.PageFactory(parent=self.home_page)
        allowed_grandchild = wagtail_factories.PageFactory(parent=allowed_child)
        HoldingPageAllowedPageFactory(
            settings=settings,
            page=allowed_child,
            include_descendants=include_descendants,
        )
        # Ensure not logged in
        self.client.logout()
        self.assert_page_loading(
            path=allowed_child.url,
            status_code=HTTPStatus.OK,
        )
        grandchild_status = (
            HTTPStatus.OK if include_descendants else HTTPStatus.SERVICE_UNAVAILABLE
        )
        self.assert_page_loading(
            path=allowed_grandchild.url,
            status_code=grandchild_status,
        )
        self.assert_page_loading(
            path="/",
            status_code=HTTPStatus.SERVICE_UNAVAILABLE,
        )


@override_settings(
    ROOT_URLCONF="wagtail_holdingpage.tests.urls",
    HOLDINGPAGE_TEMPLATE_NAME="wagtail_holdingpage/holdingpage.html",
)
class HoldingPageToggledSignalTest(HoldingPageTestMixin, TestCase):
    def capture_toggles(self):
        received = []

        def receiver(**kwargs):
            received.append(kwargs)

        holdingpage_toggled.connect(receiver, weak=False, dispatch_uid="test")
        self.addCleanup(holdingpage_toggled.disconnect, dispatch_uid="test")
        return received

    def test_sent_when_turned_on(self):
        settings = HoldingPageSettingsFactory(site=self.site, holdingpage_active=False)
        received = self.capture_toggles()

        settings.holdingpage_active = True
        with self.captureOnCommitCallbacks(execute=True):
            settings.save()

        self.assertEqual(len(received), 1)
        self.assertIs(received[0]["active"], True)
        self.assertEqual(received[0]["instance"], settings)
        self.assertEqual(received[0]["site"], self.site)

    def test_sent_when_turned_off(self):
        settings = HoldingPageSettingsFactory(site=self.site, holdingpage_active=True)
        received = self.capture_toggles()

        settings.holdingpage_active = False
        with self.captureOnCommitCallbacks(execute=True):
            settings.save()

        self.assertEqual([kwargs["active"] for kwargs in received], [False])

    def test_not_sent_when_active_is_unchanged(self):
        settings = HoldingPageSettingsFactory(site=self.site, holdingpage_active=True)
        received = self.capture_toggles()

        settings.allow_staff = True
        with self.captureOnCommitCallbacks(execute=True):
            settings.save()

        self.assertEqual(received, [])

    def test_not_sent_when_active_is_excluded_from_update_fields(self):
        settings = HoldingPageSettingsFactory(site=self.site, holdingpage_active=False)
        received = self.capture_toggles()

        settings.holdingpage_active = True
        with self.captureOnCommitCallbacks(execute=True):
            settings.save(update_fields=["allow_staff"])

        self.assertEqual(received, [])

    def test_sent_when_active_is_in_update_fields(self):
        settings = HoldingPageSettingsFactory(site=self.site, holdingpage_active=False)
        received = self.capture_toggles()

        settings.holdingpage_active = True
        with self.captureOnCommitCallbacks(execute=True):
            settings.save(update_fields=["holdingpage_active"])

        self.assertEqual([kwargs["active"] for kwargs in received], [True])

    def test_sent_when_created_active(self):
        received = self.capture_toggles()

        with self.captureOnCommitCallbacks(execute=True):
            HoldingPageSettingsFactory(site=self.site, holdingpage_active=True)

        self.assertEqual([kwargs["active"] for kwargs in received], [True])

    def test_not_sent_when_created_inactive(self):
        received = self.capture_toggles()

        with self.captureOnCommitCallbacks(execute=True):
            HoldingPageSettingsFactory(site=self.site, holdingpage_active=False)

        self.assertEqual(received, [])

    def test_not_sent_until_the_transaction_commits(self):
        settings = HoldingPageSettingsFactory(site=self.site, holdingpage_active=False)
        received = self.capture_toggles()

        settings.holdingpage_active = True
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            settings.save()

        self.assertEqual(received, [])
        self.assertEqual(len(callbacks), 1)
