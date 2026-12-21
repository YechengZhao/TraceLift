import sys
import webbrowser
from threading import Thread
from time import sleep
from urllib.request import urlopen

import uvicorn


def open_page():
    for _ in range(40):
        sleep(0.25)
        try:
            with urlopen("http://127.0.0.1:8018/api/v1/config", timeout=1):
                webbrowser.open("http://127.0.0.1:8018")
                return
        except OSError:
            pass


if __name__ == "__main__":
    if "--open" in sys.argv:
        Thread(target=open_page, daemon=True).start()
    uvicorn.run("app.main:app", host="127.0.0.1", port=8018)
