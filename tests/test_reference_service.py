import unittest

from app import create_app, db


class ReferenceServiceTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            }
        )
        self.client = self.app.test_client()
        with self.app.app_context():
            db.create_all()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def test_health_endpoint(self):
        response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok"})

    def test_ready_endpoint(self):
        response = self.client.get("/readyz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ready"})

    def test_architecture_endpoint(self):
        response = self.client.get("/architecture")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertIn("application", payload)
        self.assertIn("principles", payload)


if __name__ == "__main__":
    unittest.main()
