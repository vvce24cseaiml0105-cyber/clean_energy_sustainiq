# SatyaLedger · ECOLITH Command Centre (3D campus digital twin)

Interactive 3D view of the VVCE campus: live solar, grid and diesel flows per building,
hourly carbon, a day-replay timeline, and the sealed ledger. Built with React + react-three-fiber.

This folder is the production build (static files, no install needed).

## Run locally

It is served by the main app: run `python run.py` in the repo root and open
http://localhost:8000/3d/ (or use the **3D Campus** button in the app header).

To serve this folder on its own instead (browsers block ES modules on `file://`):

```bash
cd command-centre
python -m http.server 5173
# open http://localhost:5173
```

## Files

- `index.html`, `assets/`: the compiled app
- `data/base2022.json`: hourly demo dataset (solar per kWp, load, grid factors)
- `templates/`: CSV templates for solar meter, grid meter and diesel generator logs
