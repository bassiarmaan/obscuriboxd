import asyncio
import hashlib
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
import profile_queue as q


FILM = {"title": "", "slug": "cinéma-test", "year": None, "user_rating": 4.5}


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = FastAPI()
        app.include_router(q.router)
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="https://test",
                                  headers={"Authorization": "Bearer test-credential"})
        self.addAsyncCleanup(self.client.aclose)
        digest = hashlib.sha256(b"test-credential").hexdigest().encode()
        data = patch.object(q, "DIGEST_FILE")
        data.start().read_bytes.return_value = digest
        self.addCleanup(data.stop)
        for key, value in [("JOB_SECONDS", 1), ("CLAIM_SECONDS", 1),
                           ("_last_contact", float("-inf")), ("_reconnecting", None)]:
            timer = patch.object(q, key, value)
            timer.start()
            self.addCleanup(timer.stop)

    async def asyncTearDown(self):
        self.assertFalse(q._jobs)
        self.assertIsNone(q._listener)

    async def listener(self):
        task = asyncio.create_task(self.client.post("/worker/claim"))
        for _ in range(100):
            if q._listener is not None:
                return task
            await asyncio.sleep(.001)
        self.fail("Listener unavailable")

    async def test_offline_and_invalid_token(self):
        self.assertIsNone(await q.request_films("user"))
        for url in ("/worker/claim", "/worker/result", "/worker/ack", "/worker/renew"):
            for value in ("", "Bearer invalid"):
                r = await self.client.post(url, headers={"Authorization": value}, json={})
                self.assertEqual(r.status_code, 401)

    async def test_dedupe_and_replay(self):
        listener = await self.listener()
        for name in ("../", "x/films", "", "x"*41):
            self.assertIsNone(await q.request_films(name))
        a = asyncio.create_task(q.request_films("user_2"))
        b = asyncio.create_task(q.request_films("user_2"))
        claim = await listener
        self.assertEqual(claim.json()["username"], "user_2")
        self.assertEqual(claim.headers["cache-control"], "no-store")
        self.assertEqual((await self.client.post("/worker/claim")).status_code, 409)
        payload = {"id": claim.json()["id"], "films": [FILM]}
        self.assertEqual((await self.client.post("/worker/result", json=payload)).status_code, 200)
        first, second = await asyncio.gather(a, b)
        self.assertEqual(first[0]["title"], "cinéma test")
        first[0]["slug"] = "changed"
        self.assertEqual(second[0]["slug"], FILM["slug"])
        self.assertEqual((await self.client.post("/worker/result", json=payload)).status_code, 409)

    async def test_waiter_cancel_and_bad_input(self):
        listener = await self.listener()
        a = asyncio.create_task(q.request_films("viewer"))
        b = asyncio.create_task(q.request_films("viewer"))
        job_id = (await listener).json()["id"]
        a.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await a
        for invalid in [[FILM, FILM], [dict(FILM, slug="https://bad")],
                        [dict(FILM, user_rating=7)], [dict(FILM, extra="oops")]]:
            reply = await self.client.post("/worker/result", json={"id": job_id, "films": invalid})
            self.assertEqual(reply.status_code, 422)
        await self.client.post("/worker/result", json={"id": job_id, "films": []})
        self.assertIsNone(await b)

    async def test_late_and_idle(self):
        with patch.object(q, "CLAIM_SECONDS", .01):
            self.assertEqual((await self.client.post("/worker/claim")).status_code, 204)
        listener = await self.listener()
        with patch.object(q, "JOB_SECONDS", .05):
            task = asyncio.create_task(q.request_films("late"))
            job = await listener
            self.assertIsNone(await task)
        payload = {"id": job.json()["id"], "films": []}
        self.assertEqual((await self.client.post("/worker/result", json=payload)).status_code, 409)

    async def test_bounded_fifo(self):
        listener = await self.listener()
        tasks = [asyncio.create_task(q.request_films(f"u{i}")) for i in range(q.MAX_JOBS + 1)]
        for i in range(q.MAX_JOBS):
            job = (await listener if i == 0 else await self.client.post("/worker/claim")).json()
            self.assertEqual(job["username"], f"u{i}")
            await self.client.post("/worker/result", json={"id": job["id"], "films": []})
        self.assertEqual(await asyncio.gather(*tasks), [None] * len(tasks))

    async def test_gap_after_idle_and_result(self):
        with patch.object(q, "CLAIM_SECONDS", .01):
            self.assertEqual((await self.client.post("/worker/claim")).status_code, 204)
        for name in ("alice", "bob"):
            request = asyncio.create_task(q.request_films(name))
            await asyncio.sleep(.01)
            self.assertFalse(request.done())
            job = (await self.client.post("/worker/claim")).json()
            self.assertEqual(job["username"], name)
            await self.client.post("/worker/result", json={"id": job["id"], "films": [FILM]})
            self.assertEqual((await request)[0]["slug"], FILM["slug"])
        with patch.object(q, "RECONNECT_SECONDS", .03):
            self.assertIsNone(await q.request_films("gone"))

    async def test_dead_poll_releases_every_caller(self):
        self.client.headers["X-Worker-Ack"] = "1"
        with patch.object(q, "ACK_SECONDS", .04):
            listener = await self.listener()
            a = asyncio.create_task(q.request_films("first"))
            claim = (await listener).json()
            self.assertTrue(claim["ack_required"])
            b = asyncio.create_task(q.request_films("queued"))
            c = asyncio.create_task(q.request_films("first"))
            self.assertEqual(await asyncio.wait_for(asyncio.gather(a, b, c), .3), [None] * 3)
        expired = await self.client.post("/worker/ack", json={"id": claim["id"]})
        self.assertEqual(expired.status_code, 409)
        self.assertIsNone(await q.request_films("offline"))

    async def test_ack_extends_to_job_deadline(self):
        self.client.headers["X-Worker-Ack"] = "1"
        with patch.object(q, "ACK_SECONDS", .05):
            listener = await self.listener()
            waiter = asyncio.create_task(q.request_films("first"))
            job = {"id": (await listener).json()["id"]}
            payload = dict(job, films=[FILM])
            self.assertEqual((await self.client.post("/worker/result", json=payload)).status_code, 409)
            self.assertEqual((await self.client.post("/worker/ack", json=job)).status_code, 204)
            self.assertEqual((await self.client.post("/worker/ack", json=job)).status_code, 409)
            await asyncio.sleep(.08)
            self.assertEqual((await self.client.post("/worker/result", json=payload)).status_code, 200)
            self.assertEqual((await waiter)[0]["slug"], FILM["slug"])

    async def test_lease_expiry_after_ack_releases_queue(self):
        self.client.headers.update({"X-Worker-Ack": "1", "X-Worker-Lease": "1"})
        with patch.object(q, "LEASE_SECONDS", .04):
            listener = await self.listener()
            a = asyncio.create_task(q.request_films("first"))
            claim = (await listener).json()
            self.assertTrue(claim["lease_required"])
            job = {"id": claim["id"]}
            self.assertEqual((await self.client.post("/worker/renew", json=job)).status_code, 409)
            self.assertEqual((await self.client.post("/worker/ack", json=job)).status_code, 204)
            b = asyncio.create_task(q.request_films("second"))
            self.assertEqual(await asyncio.wait_for(asyncio.gather(a, b), .3), [None, None])
            self.assertEqual((await self.client.post("/worker/renew", json=job)).status_code, 409)
            self.assertEqual((await self.client.post("/worker/result", json=dict(job, films=[FILM]))).status_code, 409)
            with patch.object(q, "CLAIM_SECONDS", .01):
                self.assertEqual((await self.client.post("/worker/claim")).status_code, 204)

    async def test_renewal_keeps_acknowledged_job_alive(self):
        self.client.headers.update({"X-Worker-Ack": "1", "X-Worker-Lease": "1"})
        with patch.object(q, "LEASE_SECONDS", .1):
            listener = await self.listener()
            task = asyncio.create_task(q.request_films("first"))
            job = {"id": (await listener).json()["id"]}
            self.assertEqual((await self.client.post("/worker/ack", json=job)).status_code, 204)
            await asyncio.sleep(.06)
            self.assertEqual((await self.client.post("/worker/renew", json=job)).status_code, 204)
            await asyncio.sleep(.06)
            payload = dict(job, films=[FILM])
            self.assertEqual((await self.client.post("/worker/result", json=payload)).status_code, 200)
            self.assertEqual((await task)[0]["slug"], FILM["slug"])
            self.assertEqual((await self.client.post("/worker/renew", json=job)).status_code, 409)

    async def test_profile_status_delivery_with_lease(self):
        self.client.headers.update({"X-Worker-Ack": "1", "X-Worker-Lease": "1"})
        for status, expected in (("private", q.PrivateProfile), ("not_found", q.ProfileNotFound)):
            listener = await self.listener()
            tasks = [asyncio.create_task(q.request_films("first")) for _ in range(2)]
            claim = (await listener).json()
            self.assertTrue(claim["accepts_profile_status"])
            job = {"id": claim["id"]}
            result = dict(job, status=status)
            self.assertEqual((await self.client.post("/worker/result", json=result)).status_code, 409)
            self.assertEqual((await self.client.post("/worker/ack", json=job)).status_code, 204)
            self.assertEqual((await self.client.post("/worker/renew", json=job)).status_code, 204)
            self.assertEqual((await self.client.post("/worker/result", json=result)).status_code, 200)
            errors = await asyncio.gather(*tasks, return_exceptions=True)
            for error in errors:
                self.assertIsInstance(error, expected)
                self.assertEqual(str(error), "")
            self.assertIsNot(errors[0], errors[1])
            self.assertEqual((await self.client.post("/worker/result", json=result)).status_code, 409)

    async def test_status_excludes_films_and_extra_data(self):
        listener = await self.listener()
        task = asyncio.create_task(q.request_films("first"))
        job = {"id": (await listener).json()["id"]}
        for bad in (dict(status="private", films=[FILM]), dict(status="private", films=[]),
                    dict(status="not_found", message="data"), dict(status="unknown")):
            response = await self.client.post("/worker/result", json={**job, **bad})
            self.assertEqual(response.status_code, 422)
        self.assertEqual((await self.client.post("/worker/result", json=dict(job, films=[]))).status_code, 200)
        self.assertIsNone(await task)
