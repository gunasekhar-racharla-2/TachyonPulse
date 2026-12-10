# TachyonPulse Backend Setup & Capabilities

## 1. Environment Compatibility Matrix

Validated on **Windows 11 (`10.0.26300.0`)** with **Python 3.14.2 (64-bit)** and **SQLite 3.50.4**.

| Capability | Python 3.12–3.13 | Python 3.14 (Verified) | Python 3.15+ | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **FastAPI / asyncio / threading** | Supported | Supported | Supported | Core backend runtime |
| **`psutil` process & system metrics** | Supported | Supported | Supported | CPU, RSS/VMS memory, threads, uptime |
| **`sys._current_frames()` stack sampling** | Supported | Supported | Supported | In-process thread stack inspection (`pid == os.getpid()`) |
| **`sys.monitoring` (PEP 669)** | Supported | Supported | Supported | Low-overhead in-process monitoring hooks |
| **`cProfile` bounded sessions** | Supported | Supported | Supported | Gated on-demand in-process CPU profiling |
| **`sys.remote_exec` (PEP 768)** | Unavailable | Available | Available | Code-injection hook (not a non-invasive external sampler; unused by default) |
| **Tachyon `profiling.sampling` (PEP 799)** | Unavailable | Unavailable | Supported | Out-of-process C-level sampler; detected dynamically at runtime |
| **`py-spy` external sampling** | Optional | Optional | Optional | Supported only if `py-spy` CLI is installed and OS permissions permit |

> **Honest Capability Note:** On Python 3.14.2 without `py-spy` installed, out-of-process stack attachment to arbitrary external PIDs is **not supported**. TachyonPulse still performs external PID discovery, validation, permission checks, and `psutil` metadata collection, and returns an explicit `501 Not Implemented` / capability error if external stack sampling is requested without an available external sampler.

---

## 2. Local Setup (Windows PowerShell)

From the repository root (`Tachyonpulse/`):

```powershell
python -m venv backend\.venv
.\backend\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
```

---

## 3. Running the Backend Server

From the repository root:

```powershell
$env:PYTHONPATH = "backend"
.\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Or from `backend/`:

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Interactive API docs will be available at `http://127.0.0.1:8000/docs`.

---

## 4. Running Tests

From `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
