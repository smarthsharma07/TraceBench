from fastapi import FastAPI
import asyncio


app = FastAPI(title="TraceBench Test Target")


@app.get("/api/test")
async def test_endpoint():
    return {
        "status": "ok",
        "message": "Hello from TraceBench test target!"
    }

@app.get("/api/slow")
async def slow_endpoint():

    await asyncio.sleep(5)

    return {
        "status": "ok",
        "message": "Slow test endpoint"
    }