"""Start CabinetSight locally: python run.py  ->  http://127.0.0.1:8000"""
import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run("backend.main:app", host=os.getenv("CABINETSIGHT_HOST", "127.0.0.1"),
                port=int(os.getenv("CABINETSIGHT_PORT", "8000")), reload=os.getenv("CABINETSIGHT_RELOAD") == "1")
