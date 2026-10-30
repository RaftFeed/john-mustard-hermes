"""Exercise upstream route matching, including owner identity inside a group."""

import unittest

import upstream  # noqa: F401 - validates and imports the pinned source
from gateway.profile_routing import ProfileRoute, match_profile_route, parse_profile_routes


class NativeRoutingTests(unittest.TestCase):
    def setUp(self):
        self.owner = "15551230001@s.whatsapp.net"
        self.route = ProfileRoute(name="owner-dm", platform="whatsapp",
                                  profile="john-owner", chat_id=self.owner)

    def test_exact_owner_dm_routes_to_owner(self):
        self.assertIs(match_profile_route([self.route], "whatsapp", chat_id=self.owner), self.route)

    def test_owner_speaking_in_group_does_not_route_to_owner(self):
        self.assertIsNone(match_profile_route([self.route], "whatsapp",
                          chat_id="12345@g.us", user_id=self.owner))

    def test_other_user_dm_does_not_route_to_owner(self):
        self.assertIsNone(match_profile_route([self.route], "whatsapp",
                          chat_id="15551230002@s.whatsapp.net"))

    def test_unknown_lid_does_not_route_to_owner(self):
        self.assertIsNone(match_profile_route([self.route], "whatsapp", chat_id="99999@lid"))

    def test_sender_only_owner_route_would_also_match_group(self):
        unsafe = ProfileRoute(name="unsafe", platform="whatsapp",
                              profile="john-owner", user_id=self.owner)
        self.assertTrue(unsafe.matches("whatsapp", chat_id="12345@g.us", user_id=self.owner))

    def test_route_cannot_cross_receiving_bot(self):
        self.assertFalse(self.route.matches("whatsapp", chat_id=self.owner,
                                           adapter_profile="another-bot"))

    def test_most_specific_route_wins(self):
        routes = parse_profile_routes([
            {"platform": "whatsapp", "profile": "restricted"},
            {"platform": "whatsapp", "profile": "john-owner", "chat_id": self.owner},
        ])
        self.assertEqual(match_profile_route(routes, "whatsapp", chat_id=self.owner).profile,
                         "john-owner")
        self.assertEqual(match_profile_route(routes, "whatsapp", chat_id="12345@g.us").profile,
                         "restricted")
