"""SatyaLedger - Campus Carbon Ledger.

    pip install -r requirements.txt
    python run.py                 -> http://localhost:8000   (first start builds the demo year, ~30 s)
    python run.py --reset         -> wipe the store and rebuild the demo
"""
import os
import shutil
import sys
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)


def main():
    try:
        sys.stdout.reconfigure(line_buffering=True, encoding="utf-8")
    except Exception:
        pass
    if "--reset" in sys.argv:
        shutil.rmtree(os.path.join(ROOT, "store"), ignore_errors=True)
    from satya.api import APP, api
    if not APP.is_seeded():
        print("SatyaLedger: building the demo ledger (one financial year, two sites) ...")
        APP.seed()
    import socket

    import uvicorn
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", 8000))
    for p in range(port, port + 20):                      # first free port from PORT upward
        with socket.socket() as sk:
            if sk.connect_ex(("127.0.0.1", p)) != 0:
                port = p
                break
    url = f"http://localhost:{port}"
    print(f"\nSatyaLedger running at {url}\n  admin / admin123 · auditor / audit123 · viewer / view123\n")
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    uvicorn.run(api, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
