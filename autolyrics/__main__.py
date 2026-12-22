"""Run the web service with ``python -m autolyrics``."""

import uvicorn


if __name__ == "__main__":
    uvicorn.run("autolyrics.web.app:app", host="127.0.0.1", port=8000, reload=False)
