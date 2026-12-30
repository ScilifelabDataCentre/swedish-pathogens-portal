"""Tests for the site header's markup."""

from bs4 import BeautifulSoup
from django.test import TestCase
from django.urls import reverse


class MobileMenuTest(TestCase):
    """The mobile menu must be able to cover the whole screen."""

    def setUp(self) -> None:
        """Render a page that uses the site header."""
        response = self.client.get(reverse("search"))
        self.assertEqual(response.status_code, 200)
        self.soup = BeautifulSoup(response.content, "html.parser")

    def test_page_has_one_mobile_menu_and_its_button(self):
        """The header's menu button controls the only mobile menu on the page."""
        self.assertEqual(len(self.soup.select("nav#mobile-menu")), 1)
        self.assertEqual(len(self.soup.select("header button[aria-controls='mobile-menu']")), 1)

    def test_mobile_menu_is_outside_the_header(self):
        """A transformed header would confine the fixed menu to its own height."""
        menu = self.soup.select_one("#mobile-menu")

        self.assertIsNone(
            menu.find_parent("header"),
            "collapse_header.js transforms the header on scroll, which confines "
            "position: fixed elements inside it. Keep the mobile menu outside <header>.",
        )
