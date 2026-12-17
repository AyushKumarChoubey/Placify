#!/usr/bin/env python3
"""
Authentication Rate Limiter Performance Benchmark

Measures login/registration endpoint performance with rate limiting.
Uses synthetic users and disposable databases only.
Tests actual API endpoints via HTTP to verify timing-safe behavior.
"""

import argparse
import asyncio
import json
import os
import statistics
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from contextlib import asynccontextmanager

import httpx
import uvicorn
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

# Import after path setup
from backend.config import settings
from backend.database import Base
from backend.main import app
from backend.models import User
from backend.services.security import hash_password


@dataclass
class BenchmarkResult:
    """Results for a single benchmark run."""
    name: str
    total_requests: int
    successful: int
    rate_limited: int
    failed: int
    requests_per_second: float
    avg_latency_ms: float
    median_latency_ms: float
    p95_latency_ms: float
    p99_latency_ms: float
    max_latency_ms: float
    error_rate: float


class SyntheticUserGenerator:
    """Generates synthetic test users for benchmarking."""

    def __init__(self):
        self.counter = 0

    def next_user(self) -> tuple[str, str]:
        """Return (email, password) for a synthetic user."""
        self.counter += 1
        return f"benchuser{self.counter}@example.com", f"Password{self.counter:04d}!"


class BenchmarkRunner:
    """Runs authentication benchmarks with configurable parameters."""

    def __init__(
        self,
        num_requests: int = 100,
        concurrency: int = 10,
        use_redis: bool = False,
        rate_limit_requests: int = 100,
        rate_limit_window: int = 60,
    ):
        self.num_requests = num_requests
        self.concurrency = concurrency
        self.use_redis = use_redis
        self.rate_limit_requests = rate_limit_requests
        self.rate_limit_window = rate_limit_window

        self.user_gen = SyntheticUserGenerator()
        self.temp_dir: tempfile.TemporaryDirectory | None = None
        self.db_url: str | None = None
        self.engine = None
        self.server = None
        self.base_url = "http://127.0.0.1:8999"

    async def setup(self):
        """Initialize database and start test server."""
        # Create temporary database
        self.temp_dir = tempfile.TemporaryDirectory(prefix="placify-bench-")
        db_path = Path(self.temp_dir.name) / "bench.db"
        self.db_url = f"sqlite:///{db_path}"

        # Override settings for benchmark
        os.environ["DATABASE_URL"] = self.db_url
        os.environ["REDIS_ENABLED"] = "true" if self.use_redis else "false"
        os.environ["RATE_LIMIT_REQUESTS"] = str(self.rate_limit_requests)
        os.environ["RATE_LIMIT_WINDOW_SECONDS"] = str(self.rate_limit_window)
        os.environ["SECRET_KEY"] = "benchmark-secret-key-32-chars-minimum"
        os.environ["RATE_LIMIT_CHALLENGE_REQUESTS"] = str(self.rate_limit_requests)
        os.environ["RATE_LIMIT_CHALLENGE_WINDOW_SECONDS"] = str(self.rate_limit_window)

        # Re-import settings with new env
        import importlib
        from backend import config as config_module
        importlib.reload(config_module)
        from backend.config import settings as new_settings

        # Initialize database
        connect_args = {"check_same_thread": False} if self.db_url.startswith("sqlite") else {}
        self.engine = create_engine(self.db_url, connect_args=connect_args, pool_pre_ping=True)
        Base.metadata.create_all(self.engine)

        # Create test users
        SessionLocal = sessionmaker(bind=self.engine, autocommit=False, autoflush=False)
        db = SessionLocal()
        try:
            for i in range(min(self.num_requests * 2, 200)):
                email, password = self.user_gen.next_user()
                user = User(
                    email=email,
                    password_hash=hash_password(password),
                    role="seeker",
                )
                db.add(user)
            db.commit()
        finally:
            db.close()

        # Start the FastAPI test server
        config = uvicorn.Config(app, host="127.0.0.1", port=8999, log_level="error")
        self.server = uvicorn.Server(config)
        self.server_task = asyncio.create_task(self.server.serve())
        # Wait for server to start
        await asyncio.sleep(1.5)

    async def teardown(self):
        """Clean up resources."""
        if self.server:
            self.server.should_exit = True
            await self.server_task
        if self.engine:
            self.engine.dispose()
        if self.temp_dir:
            self.temp_dir.cleanup()

    async def _make_login_request(self, email: str, password: str, ip: str) -> tuple[bool, float, str]:
        """Execute a single login request via HTTP, return (success, latency_ms, status)."""
        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=30.0) as client:
                headers = {"X-Forwarded-For": ip}
                response = await client.post(
                    "/auth/login",
                    data={"username": email, "password": password},
                    headers=headers,
                )
                latency = (time.perf_counter() - start) * 1000
                if response.status_code == 200:
                    return True, latency, "success"
                elif response.status_code == 429:
                    return False, latency, "rate_limited"
                elif response.status_code == 401:
                    return False, latency, "failed"
                else:
                    return False, latency, f"error: {response.status_code}"
        except Exception as e:
            return False, (time.perf_counter() - start) * 1000, f"error: {e}"

    async def _make_register_request(self, email: str, password: str, ip: str) -> tuple[bool, float, str]:
        """Execute a single registration request via HTTP."""
        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=30.0) as client:
                headers = {"X-Forwarded-For": ip}
                response = await client.post(
                    "/auth/register",
                    json={"email": email, "password": password},
                    headers=headers,
                )
                latency = (time.perf_counter() - start) * 1000
                if response.status_code == 201:
                    return True, latency, "success"
                elif response.status_code == 429:
                    return False, latency, "rate_limited"
                else:
                    return False, latency, "failed"
        except Exception as e:
            return False, (time.perf_counter() - start) * 1000, f"error: {e}"

    async def _run_concurrent(
        self,
        request_func,
        ips: list[str],
        credentials: list[tuple[str, str]],
    ) -> list[tuple[bool, float, str]]:
        """Run requests concurrently with semaphore limiting."""
        semaphore = asyncio.Semaphore(self.concurrency)

        async def bounded_request(ip: str, creds: tuple[str, str]):
            async with semaphore:
                return await request_func(creds[0], creds[1], ip)

        tasks = [bounded_request(ip, cred) for ip, cred in zip(ips, credentials)]
        return await asyncio.gather(*tasks)

    def _calculate_stats(self, latencies: list[float]) -> dict[str, float]:
        """Calculate latency statistics."""
        if not latencies:
            return {
                "avg": 0.0,
                "median": 0.0,
                "p95": 0.0,
                "p99": 0.0,
                "max": 0.0,
            }
        sorted_lat = sorted(latencies)
        n = len(sorted_lat)
        return {
            "avg": statistics.mean(sorted_lat),
            "median": sorted_lat[n // 2],
            "p95": sorted_lat[int(n * 0.95)] if n > 1 else sorted_lat[0],
            "p99": sorted_lat[int(n * 0.99)] if n > 1 else sorted_lat[0],
            "max": sorted_lat[-1],
        }

    def _aggregate_results(
        self,
        name: str,
        results: list[tuple[bool, float, str]],
        duration: float,
    ) -> BenchmarkResult:
        """Aggregate raw results into BenchmarkResult."""
        latencies = [r[1] for r in results]
        successful = sum(1 for r in results if r[2] == "success")
        rate_limited = sum(1 for r in results if r[2] == "rate_limited")
        failed = sum(1 for r in results if r[2] not in ("success", "rate_limited"))

        stats = self._calculate_stats(latencies)

        return BenchmarkResult(
            name=name,
            total_requests=len(results),
            successful=successful,
            rate_limited=rate_limited,
            failed=failed,
            requests_per_second=len(results) / duration if duration > 0 else 0,
            avg_latency_ms=stats["avg"],
            median_latency_ms=stats["median"],
            p95_latency_ms=stats["p95"],
            p99_latency_ms=stats["p99"],
            max_latency_ms=stats["max"],
            error_rate=(failed / len(results)) if results else 0,
        )

    async def run_benchmark(self, name: str, request_func, credentials: list[tuple[str, str]], ips: list[str]) -> BenchmarkResult:
        """Run a single benchmark scenario."""
        start = time.perf_counter()
        results = await self._run_concurrent(request_func, ips, credentials)
        duration = time.perf_counter() - start
        return self._aggregate_results(name, results, duration)

    async def run_all(self) -> list[BenchmarkResult]:
        """Run all benchmark scenarios."""
        results = []

        # Scenario 1: Normal successful login
        print("Running: Normal successful login...")
        creds = [self.user_gen.next_user() for _ in range(self.num_requests)]
        # Pre-create users
        SessionLocal = sessionmaker(bind=self.engine, autocommit=False, autoflush=False)
        db = SessionLocal()
        try:
            for email, pw in creds:
                if not db.query(User).filter(User.email == email).first():
                    db.add(User(email=email, password_hash=hash_password(pw), role="seeker"))
            db.commit()
        finally:
            db.close()

        ips = [f"10.0.0.{i % 254 + 1}" for i in range(self.num_requests)]
        res = await self.run_benchmark("successful_login", self._make_login_request, creds, ips)
        results.append(res)

        # Scenario 2: Failed login (wrong password)
        print("Running: Failed login (wrong password)...")
        creds = [(c[0], c[1] + "wrong") for c in creds[:self.num_requests]]
        ips = [f"10.0.1.{i % 254 + 1}" for i in range(self.num_requests)]
        res = await self.run_benchmark("failed_login_wrong_password", self._make_login_request, creds, ips)
        results.append(res)

        # Scenario 3: Nonexistent user login
        print("Running: Nonexistent user login...")
        creds = [("nonexistent" + str(i) + "@example.com", "password123") for i in range(self.num_requests)]
        ips = [f"10.0.2.{i % 254 + 1}" for i in range(self.num_requests)]
        res = await self.run_benchmark("nonexistent_user_login", self._make_login_request, creds, ips)
        results.append(res)

        # Scenario 4: Registration with unique emails
        print("Running: Registration with unique emails...")
        creds = [self.user_gen.next_user() for _ in range(self.num_requests)]
        ips = [f"10.0.3.{i % 254 + 1}" for i in range(self.num_requests)]
        res = await self.run_benchmark("registration_unique", self._make_register_request, creds, ips)
        results.append(res)

        # Scenario 5: Within rate limits
        print("Running: Requests within rate limits...")
        creds = [self.user_gen.next_user() for _ in range(min(self.num_requests, self.rate_limit_requests // 2))]
        ips = [f"10.0.4.{i % 254 + 1}" for i in range(len(creds))]
        res = await self.run_benchmark("within_rate_limits", self._make_login_request, creds, ips)
        results.append(res)

        # Scenario 6: Exceed rate limits
        print("Running: Requests exceeding rate limits...")
        # Use single IP to trigger rate limiting
        single_ip = "192.168.1.100"
        creds = [self.user_gen.next_user() for _ in range(self.rate_limit_requests + 10)]
        ips = [single_ip] * len(creds)
        res = await self.run_benchmark("exceed_rate_limits", self._make_login_request, creds, ips)
        results.append(res)

        # Scenario 7: Concurrent from multiple IPs
        print("Running: Concurrent requests from multiple IPs...")
        num_ips = min(self.concurrency * 2, 50)
        creds = [self.user_gen.next_user() for _ in range(self.num_requests)]
        ips = [f"172.16.{i // 254}.{i % 254 + 1}" for i in range(self.num_requests)]
        res = await self.run_benchmark("concurrent_multi_ip", self._make_login_request, creds, ips)
        results.append(res)

        # Scenario 8: Redis vs in-memory comparison
        if self.use_redis:
            print("Running: Redis-backed operations...")
            # This is implicit in all above when use_redis=True
            pass

        return results


def print_results(results: list[BenchmarkResult]):
    """Print formatted benchmark results."""
    print("\n" + "=" * 100)
    print("BENCHMARK RESULTS")
    print("=" * 100)

    for r in results:
        print(f"\n--- {r.name} ---")
        print(f"  Total Requests:     {r.total_requests}")
        print(f"  Successful:         {r.successful}")
        print(f"  Rate Limited:       {r.rate_limited}")
        print(f"  Failed:             {r.failed}")
        print(f"  Requests/sec:       {r.requests_per_second:.2f}")
        print(f"  Avg Latency:        {r.avg_latency_ms:.2f} ms")
        print(f"  Median (p50):       {r.median_latency_ms:.2f} ms")
        print(f"  p95 Latency:        {r.p95_latency_ms:.2f} ms")
        print(f"  p99 Latency:        {r.p99_latency_ms:.2f} ms")
        print(f"  Max Latency:        {r.max_latency_ms:.2f} ms")
        print(f"  Error Rate:         {r.error_rate:.2%}")


def save_results_json(results: list[BenchmarkResult], output_path: Path):
    """Save results as JSON."""
    data = {
        "timestamp": time.time(),
        "results": [asdict(r) for r in results],
    }
    output_path.write_text(json.dumps(data, indent=2))
    print(f"\nResults saved to: {output_path}")


async def main():
    parser = argparse.ArgumentParser(description="Authentication Rate Limiter Benchmark")
    parser.add_argument("-n", "--num-requests", type=int, default=100, help="Number of requests per scenario")
    parser.add_argument("-c", "--concurrency", type=int, default=10, help="Concurrent requests")
    parser.add_argument("--redis", action="store_true", help="Use Redis backend")
    parser.add_argument("--rate-limit", type=int, default=100, help="Rate limit (requests per window)")
    parser.add_argument("--window", type=int, default=60, help="Rate limit window (seconds)")
    parser.add_argument("-o", "--output", type=Path, help="Output JSON file path")
    args = parser.parse_args()

    print(f"Benchmark Configuration:")
    print(f"  Requests per scenario: {args.num_requests}")
    print(f"  Concurrency:           {args.concurrency}")
    print(f"  Redis backend:         {args.redis}")
    print(f"  Rate limit:            {args.rate_limit} req/{args.window}s")

    runner = BenchmarkRunner(
        num_requests=args.num_requests,
        concurrency=args.concurrency,
        use_redis=args.redis,
        rate_limit_requests=args.rate_limit,
        rate_limit_window=args.window,
    )

    try:
        await runner.setup()
        results = await runner.run_all()
        print_results(results)

        if args.output:
            save_results_json(results, args.output)
        else:
            # Default output
            default_path = PROJECT_ROOT / "benchmark_results.json"
            save_results_json(results, default_path)

        # Verify rate limiting worked
        rate_limited_total = sum(r.rate_limited for r in results)
        if rate_limited_total == 0:
            print("\n⚠ WARNING: No requests were rate limited. Rate limits may not be enforced!")
        else:
            print(f"\n✓ Rate limiting verified: {rate_limited_total} requests rate limited")

    finally:
        await runner.teardown()


if __name__ == "__main__":
    asyncio.run(main())