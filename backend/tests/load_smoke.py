"""Opt-in small concurrent API exercise. Never point this at a deployed environment."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import perf_counter

from django.db import connections
from django.test import TransactionTestCase

from .test_tasks import Scenario
from .test_workspaces import client_for


class ReadBurst(Scenario, TransactionTestCase):
    def test_concurrent_reads(self):
        # Four independent sessions, each using the same two authenticated endpoints.
        ready = Barrier(4, timeout=15)

        def read():
            try:
                client = client_for(self.alice)
                durations = []
                ready.wait()
                for _ in range(5):
                    for path in (self.tasks, self.root + "dashboard/"):
                        start = perf_counter()
                        response = client.get(path)
                        durations.append((perf_counter() - start) * 1000)
                        self.assertEqual(response.status_code, 200, response.content)
                        data = response.json()
                        self.assertEqual(data["count"] if path == self.tasks else data["summary"]["total"], 1)
                return durations
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=4) as pool:
            workers = [pool.submit(read) for _ in range(4)]
            times = sorted(t for worker in workers for t in worker.result(timeout=60))
        print(f"Local API: {len(times)} reads, p50={times[19]:.1f} ms, p95={times[37]:.1f} ms")
