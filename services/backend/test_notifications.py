import base64
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import clock
import database
import notifications as push
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import HTTPException
from requests import Response


def encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class PushTest(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(database, "DATABASE_PATH", Path(root) / "push.sqlite3"))
        database.initialize_database()
        self.now = datetime.fromisoformat("2026-12-14T12:00:00+03:00")
        self.enterContext(patch.object(clock, "real_now", return_value=self.now))
        key = ec.generate_private_key(ec.SECP256R1())
        public = encode(key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))
        private = encode(key.private_numbers().private_value.to_bytes(32, "big"))
        self.enterContext(
            patch.multiple(
                push, VAPID_PUBLIC_KEY=public, VAPID_PRIVATE_KEY=private, VAPID_SUBJECT="mailto:queuebrew@example.test"
            )
        )
        client = ec.generate_private_key(ec.SECP256R1())
        self.payload = push.Subscription(
            endpoint="https://fcm.googleapis.com/fcm/send/synthetic",
            keys=push.SubscriptionKeys(
                p256dh=encode(client.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)),
                auth=encode(bytes(range(16))),
            ),
        )
        with database.connection() as db:
            for session, role in (("desk", "staff"), ("other", "admin"), ("student", "student")):
                db.execute(
                    "INSERT INTO users (email, role, created_at) VALUES (?, ?, ?)", (session, role, clock.iso(self.now))
                )
                db.execute(
                    "INSERT INTO sessions VALUES (?, ?, ?, ?)",
                    (session, session, clock.iso(self.now), clock.iso(self.now + timedelta(days=1))),
                )

    def test_configuration_and_endpoint_validation(self):
        self.assertTrue(push.configured())
        self.assertEqual(set(push.push_config()), {"enabled", "publicKey"})
        with patch.object(push, "VAPID_PRIVATE_KEY", ""), self.assertRaises(RuntimeError):
            push.configured()
        self.assertTrue(push.valid_push_endpoint(self.payload.endpoint))
        for endpoint in (
            "http://fcm.googleapis.com/a",
            "https://fcm.googleapis.com:8080/a",
            "https://example.no/a",
            "https://fcm.googleapis.com.evil.test/a",
            "https://127.0.0.1/a",
        ):
            self.assertFalse(push.valid_push_endpoint(endpoint))
        with self.assertRaises(HTTPException):
            push.subscribe(self.payload.model_copy(update={"endpoint": "https://127.0.0.1/a"}), "desk")

    def test_session_binding_idempotence_and_current_role(self):
        push.subscribe(self.payload, "desk")
        push.subscribe(self.payload, "desk")
        self.assertEqual(push.status(self.payload, "desk"), {"subscribed": True})
        push.unsubscribe(self.payload, "other")
        self.assertEqual(push.status(self.payload, "other"), {"subscribed": False})
        with database.connection() as db:
            self.assertEqual(len(push.eligible_subscriptions(db, self.now)), 1)
            db.execute("UPDATE users SET role='student' WHERE email='desk'")
            self.assertEqual(push.eligible_subscriptions(db, self.now), [])
            db.execute("DELETE FROM sessions WHERE token_hash='desk'")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM web_push_subscriptions").fetchone()[0], 0)

    def test_persistent_alert_claim_cooldown_and_simulation_guard(self):
        push.subscribe(self.payload, "desk")
        opening = self.now - timedelta(minutes=30)
        self.assertEqual(len(push.claim_alert(self.now, True, opening)), 1)
        self.assertEqual(push.claim_alert(self.now + timedelta(minutes=20), True, opening), [])
        push.claim_alert(self.now + timedelta(minutes=2), False, opening)
        self.assertEqual(push.claim_alert(self.now + timedelta(minutes=3), True, opening), [])
        self.assertEqual(len(push.claim_alert(self.now + timedelta(minutes=20), True, opening)), 1)
        with database.connection() as db:
            db.execute(
                "INSERT INTO settings (key, value, updated_at) VALUES ('mode', 'simulation', ?)", (clock.iso(self.now),)
            )
        self.assertEqual(push.claim_alert(self.now + timedelta(days=1), True, opening + timedelta(days=1)), [])

    def test_checks_only_current_live_ready_wait_with_recent_door_entries(self):
        push.subscribe(self.payload, "desk")
        estimate = {"status": "ready", "entriesLast15": 0, "longWait": True}
        with (
            patch.object(push.datamode, "is_simulation", return_value=False),
            patch.object(push, "estimate_now", return_value=(estimate, {"mode": "live"})),
            patch.object(push, "send_to_browser") as send,
        ):
            push.check_wait_alert()
            send.assert_not_called()
            estimate["entriesLast15"] = 5
            push.check_wait_alert()
            push.check_wait_alert()
            send.assert_called_once()
        with (
            patch.object(push.datamode, "is_simulation", return_value=True),
            patch.object(push, "estimate_now") as calculate,
        ):
            push.check_wait_alert()
            calculate.assert_not_called()

    def test_real_sender_builds_request_turns_off_redirects_and_removes_gone_subscription(self):
        push.subscribe(self.payload, "desk")
        with database.connection() as db:
            row = push.eligible_subscriptions(db, self.now)[0]
        response = Response()
        response._content = b""
        response.status_code = 201
        with push.PushSession() as transport, patch("requests.Session.request", return_value=response) as request:
            push.send_to_browser(transport, row)
            self.assertEqual(request.call_args.args, ("POST", self.payload.endpoint))
            outgoing = request.call_args.kwargs
            self.assertFalse(outgoing["allow_redirects"])
            self.assertEqual(outgoing["headers"]["ttl"], "120")
            self.assertIn("Authorization", {name.title() for name in outgoing["headers"]})
            self.assertIsInstance(outgoing["data"], bytes)
            response.status_code = 410
            push.send_to_browser(transport, row)
        self.assertEqual(push.status(self.payload, "desk"), {"subscribed": False})
