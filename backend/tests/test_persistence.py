
from app.schemas.run import RunConfig

from app.db.run_repository import (
    create_run,
    mark_run_started,
    complete_run,
)

from app.db.database import get_connection

from app.engine.models import RequestSample
from app.engine.metrics import calculate_metrics


def test_complete_run():

    config = RunConfig(
        target_url="http://127.0.0.1:9000/api/test",
        total_requests=4,
        concurrency=2,
        authorized_target=True,
    )

    # Create and start a run.
    run_id = create_run(config)
    mark_run_started(run_id)

    # Synthetic request measurements.
    samples = [
        RequestSample(1, 0, 10, 200, "success"),
        RequestSample(2, 5, 20, 200, "success"),
        RequestSample(3, 10, 30, 500, "http_error"),
        RequestSample(4, 15, 40, None, "timeout"),
    ]

    metrics = calculate_metrics(samples, 2000)

    # Persist final results.
    complete_run(
        run_id,
        metrics,
        samples,
        duration_ms=2000,
    )

    # Verify database contents.
    with get_connection() as conn:

        run = conn.execute(
            "SELECT * FROM runs WHERE id = ?",
            (run_id,),
        ).fetchone()

        stored_samples = conn.execute(
            """
            SELECT *
            FROM request_samples
            WHERE run_id = ?
            """,
            (run_id,),
        ).fetchall()

    assert run["status"] == "completed"
    assert run["completed_count"] == 4
    assert run["success_count"] == 2
    assert run["failure_count"] == 2
    assert run["timeout_count"] == 1
    assert len(stored_samples) == 4

    print("Persistence test passed!")
    print(dict(run))


if __name__ == "__main__":
    test_complete_run()
