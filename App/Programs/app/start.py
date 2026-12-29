"""Starts everything with one double-click on "Start assistant", and opens the question box."""
import os
import threading
import urllib.request
import webbrowser
from pathlib import Path

ADDRESS = "http://127.0.0.1:8000/ask"
OLLAMA = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama app.exe"


def app_is_running():
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(ADDRESS, timeout=2) as page:
            return b"Fernhaven Wealth" in page.read()
    except OSError:
        return False


def start_ollama():
    if OLLAMA.exists():
        os.startfile(OLLAMA)
    else:
        print("Ollama was not found. Please start it from the Windows Start menu.")


def start(is_running, ollama_runs, start_ollama, serve, open_page, wait=0.5, say=print):
    if is_running():
        say("The assistant is already running. Its page opens in your browser.")
        open_page(ADDRESS)
        return
    say("The assistant is starting. This can take a minute.")
    if not ollama_runs():
        say("Starting Ollama, the program that runs the AI model.")
        start_ollama()
    ended = threading.Event()

    def open_when_ready():
        while not is_running():
            if ended.wait(wait) and not is_running():
                return  # the app could not start
        say("The assistant is running. Keep this window open. Close it to stop the assistant.")
        open_page(ADDRESS)

    opener = threading.Thread(target=open_when_ready, daemon=True)
    opener.start()
    try:
        serve()
    finally:
        ended.set()
        opener.join(10)


if __name__ == "__main__":
    from app import library, main
    start(app_is_running, library.ollama_is_running, start_ollama, main.serve, webbrowser.open)
