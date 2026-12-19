import os, tempfile, unittest
from unittest.mock import patch
from urllib.parse import urlparse, parse_qs
import admin, shield


class ShieldTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.origin = "https://staff.example"
        env = patch.dict(
            os.environ,
            SHIELD_DB=temp.name + "/test.db",
            SHIELD_ORIGIN=self.origin,
            DISCORD_CLIENT_ID="42",
            DISCORD_CLIENT_SECRET="test",
            DISCORD_GUILD_ID="123",
            DISCORD_ROLE_IDS="1,2",
            SHIELD_POSTING_ENABLED="false",
        )
        env.start()
        self.addCleanup(env.stop)
        network = patch("admin.requests")
        self.http = network.start()
        self.http.RequestException = ConnectionError
        self.addCleanup(network.stop)
        self.http.post.return_value.json.return_value = {"access_token": "test"}
        self.http.get.return_value.json.return_value = {
            "roles": ["2"],
            "user": {"username": "Staff"},
        }
        self.client = admin.app.test_client()

    def login(self):
        response = self.client.get("/shield/login")
        state = parse_qs(urlparse(response.location).query)["state"][0]
        self.assertEqual(
            self.client.get("/shield/callback?code=x&state=" + state).status_code, 302
        )

    def save(self, body):
        return self.client.post(
            "/shield/data", json=body, headers={"Origin": self.origin}
        )

    def test_auth(self):
        self.assertEqual(self.client.get("/shield/data").status_code, 401)
        self.assertEqual(
            self.client.get("/shield/callback?code=x&state=no").status_code, 403
        )
        self.http.post.assert_not_called()
        self.login()
        self.assertEqual(self.client.post("/shield/data", json={}).status_code, 403)
        body = self.client.get("/shield/data").json
        self.http.get.return_value.json.return_value["roles"] = ["3"]
        self.assertEqual(self.save(body).status_code, 403)
        self.assertEqual(self.client.get("/shield/data").status_code, 403)
        self.client.post("/shield/logout", json={}, headers={"Origin": self.origin})
        self.assertEqual(self.client.get("/shield/data").status_code, 401)

    def test_edit(self):
        self.login()
        body = self.client.get("/shield/data").json
        body["data"]["games"][0]["cancel"] = "2026-12-06"
        body["data"]["community"][0]["council_description"] = "Updated staff"
        self.assertEqual(self.save(body).status_code, 200)
        self.assertEqual(self.save(body).status_code, 409)
        data = self.client.get("/shield/data").json["data"]
        for rule, text in zip(data["rules"], ["Cancelled", "Updated staff"]):
            self.assertIn(
                text,
                shield.payload(data, rule, shield.date(2026, 12, 6))["embeds"][0][
                    "description"
                ],
            )
        data["games"][0]["time"] = "25:15"
        self.assertEqual(self.save(dict(data=data, version=1)).status_code, 400)

    @patch("shield.posts.send", return_value="123")
    def test_delivery(self, send):
        self.login()
        body = self.client.get("/shield/data").json
        body["data"]["events"].append(
            dict(
                id="event",
                title="Quest",
                message="Join",
                start="2026-11-02T12:00",
                announce="2026-11-01T10:00",
                reminder_minutes=30,
                channel="events",
                enabled=True,
            )
        )
        body["data"]["rules"][0]["enabled"] = True
        body["data"]["rules"].append(
            dict(
                id="news",
                kind="custom",
                title="News",
                message="hello",
                start="2026-11-01T10:00",
                weekly=False,
                enabled=True,
                channel="games",
            )
        )
        self.assertEqual(self.save(body).status_code, 200)
        now = shield.stamp("2026-11-01T10:00")
        shield.tick(now)
        send.assert_not_called()
        os.environ["SHIELD_POSTING_ENABLED"] = "true"
        shield.tick(now)
        shield.tick(now + 60)
        self.assertEqual(send.call_count, 2)
        shield.tick(shield.stamp("2026-11-02T11:30"))
        self.assertIn("Reminder", send.call_args.args[0]["embeds"][0]["title"])
        send.side_effect = ValueError("private")
        for _ in range(2):
            shield.tick(shield.stamp("2026-11-08T03:00"))
        self.assertEqual(send.call_count, 4)
        history = self.client.get("/shield/data").json["history"]
        self.assertEqual(len(history), 4)
        self.assertIn("Failed", history[0]["result"])
        self.assertNotIn("private", str(history))
