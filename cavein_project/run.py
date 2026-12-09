"""Jalankan aplikasi web Cavein:  python run.py

Untuk membuka dari HP di jaringan yang sama:
  PowerShell:  $env:CAVEIN_HOST="0.0.0.0"; python run.py
lalu akses http://<IP-komputer>:5000 dari HP.
"""
import os

from cavein.web import create_web_app

app = create_web_app()

if __name__ == "__main__":
    # threaded=False: satu koneksi SQLite dibagi aman dalam satu proses.
    app.run(host=os.environ.get("CAVEIN_HOST", "127.0.0.1"),
            port=int(os.environ.get("CAVEIN_PORT", "5000")),
            threaded=False)
