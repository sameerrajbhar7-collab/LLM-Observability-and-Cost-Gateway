"""Root entrypoint so `python main.py` launches the NiceGUI gateway on port 8000."""
from app.main import start_server

if __name__ in {"__main__", "__mp_main__"}:
    start_server()
