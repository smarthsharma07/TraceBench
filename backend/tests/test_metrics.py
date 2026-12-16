import unittest

from app.engine.models import RequestSample
from app.engine.metrics import calculate_metrics

class TestMetrics(unittest.TestCase):

    def setUp(self):

        self.samples = [
            RequestSample(1, 0, 10, 200, "success"),
            RequestSample(2, 5, 20, 200, "success"),
            RequestSample(3, 10, 30, None, "timeout"),
            RequestSample(4, 15, 40, 500, "http_error"),
        ]

    def test_request_counts(self):

        metrics = calculate_metrics(
            self.samples,
            duration_ms=2000
        )

        self.assertEqual(metrics.completed_count, 4)
        self.assertEqual(metrics.success_count, 2)
        self.assertEqual(metrics.failure_count, 2)
        self.assertEqual(metrics.timeout_count, 1)

    def test_latency_metrics(self):

        metrics = calculate_metrics(
            self.samples,
            duration_ms=2000
        )

        self.assertAlmostEqual(metrics.avg_latency_ms, 25)
        self.assertAlmostEqual(metrics.p50_ms, 25)
        self.assertAlmostEqual(metrics.p95_ms, 38.5)
        self.assertAlmostEqual(metrics.p99_ms, 39.7)

    def test_throughput(self):

        metrics = calculate_metrics(
            self.samples,
            duration_ms=2000
        )

        self.assertAlmostEqual(metrics.throughput_rps, 2)

    def test_error_rate(self):

        metrics = calculate_metrics(
            self.samples,
            duration_ms=2000
        )

        self.assertAlmostEqual(metrics.error_rate, 50)

    def test_invalid_duration(self):

        with self.assertRaises(ValueError):
            calculate_metrics(self.samples, duration_ms=0)

    def test_empty_samples(self):

        metrics = calculate_metrics(
            [],
            duration_ms=1000
        )

        self.assertEqual(metrics.completed_count, 0)
        self.assertEqual(metrics.success_count, 0)
        self.assertEqual(metrics.failure_count, 0)
        self.assertEqual(metrics.timeout_count, 0)

        self.assertIsNone(metrics.avg_latency_ms)
        self.assertIsNone(metrics.p50_ms)
        self.assertIsNone(metrics.p95_ms)
        self.assertIsNone(metrics.p99_ms)

        self.assertEqual(metrics.throughput_rps, 0)
        self.assertEqual(metrics.error_rate, 0)

if __name__ == "__main__":
    unittest.main()