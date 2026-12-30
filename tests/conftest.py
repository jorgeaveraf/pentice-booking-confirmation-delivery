import httpx
import pytest_asyncio

from app.main import create_app


@pytest_asyncio.fixture
async def api(tmp_path):
    app = create_app(tmp_path, start_worker=False)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            app.state.dispatcher.client = client
            yield app, client
