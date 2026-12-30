"""A wire failure is reconciled by identity, not hidden by retrying new bookings."""

import argparse
import json

import httpx
import pytest

from app.main import create_app
from scripts import scaled_load


@pytest.mark.parametrize("after_commit", [False, True])
async def test_harness_reconciles_lost_post_without_duplicate_effect(
    tmp_path, monkeypatch, after_commit
):
    actual_client = httpx.AsyncClient
    app = create_app(tmp_path, start_worker=False, retry_base=0.01, retry_cap=0.02)
    target = "SCALE-000003"
    counts = {"faulted": False, "target_posts": 0}
    asgi = httpx.ASGITransport(app=app)

    async def intercept(request):
        targeted = (
            request.method == "POST"
            and request.url.path == "/bookings"
            and json.loads(request.content)["reservationId"] == target
        )
        if targeted:
            counts["target_posts"] += 1
            if not counts["faulted"]:
                counts["faulted"] = True
                if after_commit:
                    response = await asgi.handle_async_request(request)
                    await response.aclose()
                raise httpx.ReadError("Injected response uncertainty", request=request)
        return await asgi.handle_async_request(request)

    def client_factory(**kwargs):
        kwargs["transport"] = httpx.MockTransport(intercept)
        return actual_client(**kwargs)

    async with app.router.lifespan_context(app):
        async with actual_client(transport=asgi, base_url="http://guest") as delivery:
            app.state.dispatcher.client = delivery
            await app.state.dispatcher.start()
            monkeypatch.setattr(scaled_load.httpx, "AsyncClient", client_factory)
            result = await scaled_load.run(
                argparse.Namespace(
                    base_url="http://booking",
                    count=20,
                    concurrency=4,
                    deadline=30,
                    drain_deadline=10,
                    output=None,
                )
            )
            assert result["posts"]["raw_ambiguous_post_errors"] == 1
            assert result["posts"]["logical_accepted"] == 20
            assert result["posts"]["unreconciled"] == 0
            key = "reconciled_existing" if after_commit else "reconciled_created201"
            assert result["posts"][key] == 1
            assert counts["target_posts"] == (1 if after_commit else 2)
            assert result["delivery"]["drained"]
            assert result["delivery"]["unique_confirmation_codes"] == 20
            assert result["delivery"]["unique_delivery_ids"] == 20
            assert len(app.state.bookings.records) == len(app.state.guest.inbox) == 20
