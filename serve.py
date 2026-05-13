"""Run: python serve.py [-v]"""
import subprocess, sys, os, webbrowser, threading, argparse
from pathlib import Path

ROOT = Path(__file__).parent

parser = argparse.ArgumentParser()
parser.add_argument("-v", "--verbose", action="store_true", help="Log each RAI query")
args = parser.parse_args()
VERBOSE = args.verbose

sys.path.insert(0, str(ROOT))

# Re-generate metamodel.json from the live model before starting the server
subprocess.run([sys.executable, str(ROOT / "extract_metamodel.py")], check=True)

os.chdir(ROOT)

from fastapi import FastAPI, Query  # noqa: E402
from fastapi.responses import StreamingResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
import uvicorn  # noqa: E402
import json  # noqa: E402

PORT = 8765
app = FastAPI()


@app.get("/api/data/stream")
async def api_data_stream(limit: int = Query(default=20, ge=1, le=200)):
    import query_data, asyncio

    async def generate():
        it = query_data.stream(limit, verbose=VERBOSE)
        while True:
            try:
                event = await asyncio.to_thread(next, it)
                yield f"data: {json.dumps(event)}\n\n"
            except StopIteration:
                break

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# Static file handler (must be mounted last — catches all unmatched routes)
app.mount("/", StaticFiles(directory=str(ROOT), html=True), name="static")


def open_browser():
    webbrowser.open(f"http://localhost:{PORT}")


threading.Timer(1.0, open_browser).start()
print(f"Serving ontology at http://localhost:{PORT}  (Ctrl+C to stop)")
uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="warning")
