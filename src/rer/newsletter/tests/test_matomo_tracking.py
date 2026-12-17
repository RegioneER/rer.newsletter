# -*- coding: utf-8 -*-
"""Tests for Matomo link tracking in sent messages."""

from plone import api
from plone.app.testing import setRoles
from plone.app.testing import TEST_USER_ID
from rer.newsletter.behaviors.ships import Shippable
from rer.newsletter.browser.settings import ISettingsSchema
from rer.newsletter.testing import RER_NEWSLETTER_INTEGRATION_TESTING
from rer.newsletter.transforms.link_transform import get_content_short_name
from unittest import mock
from urllib.parse import parse_qs
from urllib.parse import urlsplit

import html
import os
import re
import unittest


class TestMatomoTracking(unittest.TestCase):
    layer = RER_NEWSLETTER_INTEGRATION_TESTING

    def setUp(self):
        self.portal = self.layer["portal"]
        self.request = self.layer["request"]
        setRoles(self.portal, TEST_USER_ID, ["Manager"])
        self.channel = api.content.create(
            container=self.portal, type="Channel", title="My channel"
        )
        self.channel.matomo_tracking = True
        self.message = api.content.create(
            container=self.channel, type="Message", title="My message"
        )
        self.document = api.content.create(
            container=self.portal, type="Document", title="My document"
        )
        self.portal_url = self.portal.absolute_url()

    def convert(self, text, context=None, site_id="32"):
        with mock.patch.dict("os.environ", {"MATOMO_SITE_ID": site_id}):
            pt = api.portal.get_tool("portal_transforms")
            kwargs = {"context": context} if context is not None else {}
            return pt.convertTo("text/mail", text, **kwargs).getData()

    def get_hrefs(self, text):
        return [html.unescape(x) for x in re.findall(r'href="([^"]*)"', text)]

    def get_params(self, url):
        return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}

    def test_internal_link_has_tracking_params(self):
        text = self.convert(
            '<a href="{}">link</a>'.format(self.document.absolute_url()),
            context=self.message,
        )
        url = self.get_hrefs(text)[0]
        self.assertTrue(url.startswith(self.document.absolute_url() + "?"))
        self.assertEqual(
            self.get_params(url),
            {
                "mtm_campaign": "my-message",
                "mtm_source": "my-channel",
                "mtm_medium": "newsletter",
                "mtm_content": "my-document",
            },
        )

    def test_no_tracking_without_env(self):
        text = self.convert(
            '<a href="{}">link</a>'.format(self.document.absolute_url()),
            context=self.message,
            site_id='""',
        )
        self.assertEqual(self.get_hrefs(text), [self.document.absolute_url()])

    def test_no_tracking_if_env_is_unset(self):
        # the variable is not defined at all: links are left untouched
        # and nothing breaks
        pt = api.portal.get_tool("portal_transforms")
        with mock.patch.dict("os.environ", clear=False):
            os.environ.pop("MATOMO_SITE_ID", None)
            text = pt.convertTo(
                "text/mail",
                '<a href="{}">link</a>'.format(self.document.absolute_url()),
                context=self.message,
            ).getData()
        self.assertEqual(self.get_hrefs(text), [self.document.absolute_url()])

    def test_unsubscribe_links_untouched(self):
        urls = [
            self.channel.absolute_url(),
            self.channel.absolute_url() + "/@@unsubscribe",
        ]
        text = self.convert(
            "".join('<a href="{}">x</a>'.format(u) for u in urls),
            context=self.message,
        )
        self.assertEqual(self.get_hrefs(text), urls)

    def test_no_tracking_if_channel_flag_is_off(self):
        self.channel.matomo_tracking = False
        text = self.convert(
            '<a href="{}">link</a>'.format(self.document.absolute_url()),
            context=self.message,
        )
        self.assertEqual(self.get_hrefs(text), [self.document.absolute_url()])

    def test_destination_link_domain_is_tracked(self):
        api.portal.set_registry_record(
            "source_link", self.portal_url, interface=ISettingsSchema
        )
        api.portal.set_registry_record(
            "destination_link",
            "https://www.example.it",
            interface=ISettingsSchema,
        )
        text = self.convert(
            '<a href="{}">link</a>'
            '<a href="https://www.example.it/news/foo/">news</a>'.format(
                self.document.absolute_url()
            ),
            context=self.message,
        )
        urls = self.get_hrefs(text)
        self.assertTrue(
            urls[0].startswith("https://www.example.it/my-document?")
        )
        self.assertEqual(
            self.get_params(urls[0])["mtm_content"], "my-document"
        )
        self.assertEqual(self.get_params(urls[1])["mtm_content"], "foo")

    def test_no_tracking_without_message_context(self):
        text = self.convert(
            '<a href="{}">link</a>'.format(self.document.absolute_url())
        )
        self.assertEqual(self.get_hrefs(text), [self.document.absolute_url()])

    def test_external_and_mailto_links_untouched(self):
        text = self.convert(
            '<a href="https://www.example.com/foo">ext</a>'
            '<a href="mailto:foo@example.com">mail</a>'
            '<a href="#top">anchor</a>',
            context=self.message,
        )
        self.assertEqual(
            self.get_hrefs(text),
            ["https://www.example.com/foo", "mailto:foo@example.com", "#top"],
        )

    def test_existing_params_are_kept(self):
        text = self.convert(
            '<a href="{}?a=1&amp;b=2#section">link</a>'.format(
                self.document.absolute_url()
            ),
            context=self.message,
        )
        self.assertIn("a=1&amp;b=2&amp;mtm_campaign=my-message", text)
        url = self.get_hrefs(text)[0]
        self.assertTrue(url.endswith("#section"))
        params = self.get_params(url)
        self.assertEqual(params["a"], "1")
        self.assertEqual(params["mtm_content"], "my-document")

    def test_view_suffix_resolves_to_content(self):
        text = self.convert(
            '<a href="{}/@@download/file">link</a>'.format(
                self.document.absolute_url()
            ),
            context=self.message,
        )
        url = self.get_hrefs(text)[0]
        self.assertEqual(self.get_params(url)["mtm_content"], "my-document")

    def test_content_short_name(self):
        self.assertEqual(get_content_short_name("/news/foo"), "foo")
        self.assertEqual(get_content_short_name("/news/foo/"), "foo")
        self.assertEqual(
            get_content_short_name("/foo/image.png/@@images/image/preview"),
            "image.png",
        )
        self.assertEqual(get_content_short_name("/foo/++api++/bar"), "foo")
        self.assertEqual(get_content_short_name("/a%20b"), "a b")
        self.assertEqual(get_content_short_name("/"), "home")
        self.assertEqual(get_content_short_name(""), "home")

    def test_homepage_link(self):
        api.portal.set_registry_record(
            "destination_link",
            "https://www.example.it",
            interface=ISettingsSchema,
        )
        text = self.convert(
            '<a href="{}">link</a>'.format(self.portal_url),
            context=self.message,
        )
        url = self.get_hrefs(text)[0]
        self.assertTrue(url.startswith("https://www.example.it?"))
        self.assertEqual(self.get_params(url)["mtm_content"], "home")

    def test_shippable_collection_is_tracked(self):
        collection = api.content.create(
            container=self.channel,
            type="Shippable Collection",
            title="My collection",
        )
        text = self.convert(
            '<a href="{}">link</a>'.format(self.document.absolute_url()),
            context=collection,
        )
        params = self.get_params(self.get_hrefs(text)[0])
        self.assertEqual(params["mtm_campaign"], "my-collection")
        self.assertEqual(params["mtm_source"], "my-channel")
        self.assertEqual(params["mtm_medium"], "newsletter")

    def test_compose_message_preview_is_tracked(self):
        content = '<p><a href="{}">link</a></p>'.format(
            self.document.absolute_url()
        )
        with mock.patch.dict(
            "os.environ", {"MATOMO_SITE_ID": "32"}
        ), mock.patch.object(
            Shippable,
            "message_content",
            new_callable=mock.PropertyMock,
            return_value=content,
        ):
            body = self.message.compose_message(channel=self.channel)
        urls = [
            u
            for u in self.get_hrefs(body.getData())
            if u.startswith(self.document.absolute_url())
        ]
        self.assertTrue(urls)
        self.assertEqual(
            self.get_params(urls[0])["mtm_campaign"], "my-message"
        )
