"""Run the web service with ``python -m lyric_batcher``."""

import uvicorn


if __name__ == "__main__":
    uvicorn.run("lyric_batcher.web.app:app", host="127.0.0.1", port=8000, reload=False)
