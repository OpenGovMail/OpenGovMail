# reporting.py - Report one timed request to Locust
import time
from contextlib import contextmanager


@contextmanager
def timed(environment, request_type, name, classify):
    """
    Time the block and report it as one request.

    The block can set result["length"]. Any exception in the block is reported as
    a failure, after classify() maps it to an exception with an error_class, and is
    then raised again so the caller stops what it was doing.
    """
    result = {"length": 0}
    start = time.perf_counter()
    try:
        yield result
    except Exception as exc:
        failure = classify(exc)
        environment.events.request.fire(
            request_type=request_type,
            name=name,
            response_time=(time.perf_counter() - start) * 1000,
            response_length=0,
            exception=failure,
            context={"error_class": failure.error_class},
        )
        if failure is exc:
            raise
        raise failure from exc
    environment.events.request.fire(
        request_type=request_type,
        name=name,
        response_time=(time.perf_counter() - start) * 1000,
        response_length=result["length"],
        exception=None,
        context={},
    )
