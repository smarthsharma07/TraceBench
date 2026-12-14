from fastapi import FastAPI

app = FastAPI(title="TraceBench Test Target")


@app.get("/api/test")
async def test_endpoint():
    return {
        "status": "ok",
        "message": "Hello from TraceBench test target!"
    }