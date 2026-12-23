from unittest import IsolatedAsyncioTestCase

from httpx import ASGITransport, AsyncClient

from video_retrieval.main import app


class HealthTests(IsolatedAsyncioTestCase):
    async def test_get_health_returns_ok(self) -> None:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            response = await client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    async def test_post_health_returns_method_not_allowed(self) -> None:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            response = await client.post("/health")

        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.headers["allow"], "GET")
