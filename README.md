# Standalone Active Learning Workbench v1

A local, CSV-driven Ax/BoTorch active-learning worker with a **React + TypeScript dashboard**. The interface uses embedded Recharts visualizations and a visual language aligned with the AUTOMATE-SDL Control Center and Campaign Manager.

This is a separate application. It does not import from, write to, or communicate with the AUTOMATE-SDL repository, backend, database, or station agents. Only the dashboard presentation layer was replaced; the active-learning engine and its CSV/YAML workflow remain the same.

## What is included

- **Frontend:** React 18, TypeScript, Vite, Recharts, and Lucide icons.
- **Dashboard API:** FastAPI, serving the built React application and exposing local endpoints for status, CSV-path selection, worker controls, tables, downloads, and logs.
- **Active-learning worker:** Python engine with a pluggable outcome-model interface. The default adapter uses independent exact Gaussian Processes and `qNegIntegratedPosteriorVariance` for global uncertainty reduction.
- **Data exchange:** Human-readable `candidate_pool.csv`, append-only `recommendations.csv`, `status.yaml`, and `control.yaml`.

## 1. Installation

### Windows

Install Python 3.12 and Node.js 20 or newer (Node.js LTS is recommended). Open PowerShell in this directory and run:

```powershell
.\setup_windows.ps1
```

The setup script creates `.venv`, installs CPU PyTorch and the Python requirements, installs the React dependencies, builds the frontend, and downloads the official Caddy v2.11.9 Windows binary. The executable is stored locally at `tools/caddy/caddy.exe`; no Chocolatey, Scoop, administrator installation, or PATH configuration is required.

The Caddy archive is checksum-verified before extraction. Windows x64 and ARM64 are supported. The executable is ignored by Git to avoid putting a large platform-specific binary into the repository's history; each clone downloads its own local copy during setup (or on first Caddy launch). The Caddy Apache 2.0 license is included at `third_party_licenses/CADDY-LICENSE.txt`.

### Linux / macOS

Install Python 3.12, Node.js 20 or newer, and npm, then run:

```bash
./setup_unix.sh
```

Install Caddy as well. On macOS, Homebrew provides `brew install caddy`. On Linux, use the package instructions for your distribution in the [official Caddy installation guide](https://caddyserver.com/docs/install).

CUDA is not required. The worker uses CPU PyTorch.

## 2. Start the dashboard

### Windows

```powershell
.\start_dashboard.ps1
```

### Linux / macOS

```bash
./start_dashboard.sh
```

The dashboard opens at:

```text
http://127.0.0.1:8765
```

The local FastAPI server serves the built React application. It starts the Ax/BoTorch worker as a separate process when you select **Start worker** in the dashboard. Closing the browser does not stop the worker. Use the dashboard's **Stop** control to request a clean stop.

## 3. Development mode with one URL (Caddy)

Caddy provides one browser origin for the separate Vite and FastAPI development servers:

| URL path | Routed to |
|---|---|
| `/` and frontend paths | Vite / React on `127.0.0.1:5173` |
| `/api` and `/api/*` | FastAPI on `127.0.0.1:8765` |

The combined development URL is:

```text
http://127.0.0.1:8080
```

The Caddy listener is deliberately bound to loopback, so this development setup is not exposed to other machines on the network. Caddy also proxies Vite's hot-module-reload WebSocket, so normal frontend hot reload remains available.

### Windows PowerShell

Run:

```powershell
.\start_dev.ps1
```

This opens three PowerShell windows (backend, frontend, and Caddy), waits for the combined URL, and opens it in your browser. The Caddy executable is installed automatically during setup, or downloaded and verified on demand if it is missing. Close the windows or press Ctrl+C in each one to stop the servers.

### Linux / macOS

Run:

```bash
./start_dev.sh
```

This starts all three processes, opens the browser when both the UI and API respond, and stops the processes together when you press Ctrl+C. Development logs are written under `data/logs/dev_*.log`.

You can also run the three services separately when debugging:

```bash
./start_backend.sh
./start_frontend.sh
./start_caddy.sh
```

Open `http://127.0.0.1:8080`. The direct service ports remain available for troubleshooting: Vite at `5173` and FastAPI at `8765`.

The production launcher remains `start_dashboard.ps1` / `start_dashboard.sh`; it builds React and serves the built UI through FastAPI at `http://127.0.0.1:8765`. On Windows, the locally managed Caddy runtime is used only for the unified development URL. Linux/macOS users continue to provide Caddy through their system package manager.

## 4. Configure the candidate CSV

Edit `config.yaml` so its column names match your Sobol-generated candidate pool and measurement-export CSV.

```yaml
candidate_id_column: candidate_id
experiment_status_column: experiment_status

parameter_columns:
  - temperature_C
  - composition_fraction

outcome_columns:
  - bandgap_eV
  - sheet_resistance_ohm_sq
```

The parameter and outcome names above are examples. Replace them with the actual column names used in your study. All parameter columns must be numeric and populated for every candidate. Outcome columns can be blank until measured.

Select the outcome model in the same file:

```yaml
model:
  name: exact_gp
  plugin: null
  options:
    max_fit_iterations: 100
```

The default `exact_gp` setting preserves the existing model and acquisition behavior. Model-specific settings belong under `model.options`. To add a model, implement the small adapter interface and register it or point `model.plugin` to a Python module/class. See [Adding model adapters](docs/ADDING_MODELS.md). No UI changes are required to switch models.

A three-row schema template is included at `data/candidate_pool_template.csv`. Fill it with your Sobol candidates and enough completed measurements, or select your own experiment CSV in the dashboard. The default model requires at least 8 completed observations per outcome.

## 5. Select the candidate CSV

Open **Candidate Pool** (or **Overview**) and enter the full path to the CSV for the current experiment, for example:

```text
C:\\Experiments\\CuS-ZnS\\candidate_pool.csv
```

Click **Use this CSV**. The dashboard validates the file against the configured candidate ID, parameter, and outcome columns, then saves only its path in `config.local.yaml`. This machine-specific file is ignored by Git. The selected CSV is read directly; it is not copied or modified by the worker.

Each selected CSV gets its own output folder under `data/runs/`, keyed to its full path. When you switch experiments, the recommendation history, status, controls, and logs stay separate. Select the previous path again to return to its workspace.

The legacy default remains `data/candidate_pool.csv` if no local path has been selected.

## 6. Candidate CSV contract

Required columns:

- One unique, stable candidate ID (`candidate_id` by default).
- Every configured numeric input parameter.
- Every configured numeric outcome column. Leave cells blank until measured.
- An `experiment_status` column is recommended.

Use these status values:

| Value | Meaning |
|---|---|
| `NOT_STARTED` | Candidate is available but has not been selected/executed. |
| `RUNNING` | The experiment is being executed. |
| `COMPLETED` | Measurement results are ready. |
| `FAILED` | The candidate experiment failed and should not be selected again. |
| `SKIPPED` | The candidate was deliberately skipped. |

When the status column is present, mark a measured experiment as `COMPLETED` even when one outcome is missing. The corresponding GP uses that experiment for outcomes that are present. If the status column is omitted, a row is considered completed only when every outcome is populated.

**File ownership:** the worker reads the selected CSV only. It never changes candidate parameters or measurement cells. Update the same CSV in your preferred spreadsheet editor and save the complete candidate pool; the worker detects the new measured outcomes on its next polling cycle.

## 7. Dashboard sections

- **Overview:** candidate counts, worker controls, global posterior uncertainty history, latest acquisition batch, parameter-space coverage, and outcome model state.
- **Candidate pool:** set the local CSV path, download the selected CSV, filter by experiment status, and inspect candidate parameters/results.
- **Recommendations:** inspect the rolling recommendation history and acquisition scores, or download the recommendation CSV.
- **Model & convergence:** inspect per-outcome observations, standardized posterior uncertainty, global uncertainty trend, measured-data plots, and the advisory plateau flag.
- **Worker logs:** view the worker log and the file-based workspace contract.

The embedded plots are based on recorded information: the uncertainty curve comes from `status.yaml`, parameter-space points come from the candidate CSV, observed-value scatter plots use measured outcomes, and acquisition bars come from `recommendations.csv`. The dashboard does not fabricate GP prediction curves or confidence intervals; the current worker does not persist those predictions.

## 8. Run the worker from the terminal (optional)

The dashboard normally starts the worker for you. You can also run it directly:

```powershell
.\.venv\Scripts\python.exe .\run.py
```

To run a single cycle and exit:

```powershell
.\.venv\Scripts\python.exe .\run.py --once
```

Control commands can also be sent from a second terminal:

```powershell
.\.venv\Scripts\python.exe .\run.py --status
.\.venv\Scripts\python.exe .\run.py --pause
.\.venv\Scripts\python.exe .\run.py --resume
.\.venv\Scripts\python.exe .\run.py --stop
```

Pause/stop are file-based commands. The worker reads `data/control.yaml` on each polling cycle. A stopped worker can be started again from the dashboard or terminal; the command is reset to `START` when a new process is launched.

## 9. Output files

```text
data/
├── candidate_pool_template.csv
└── runs/
    └── <experiment>-<path-hash>/
        ├── recommendations.csv  # Append-only recommendation history
        ├── status.yaml           # Worker, model, uncertainty and convergence status
        ├── control.yaml          # START / PAUSE / RESUME / STOP commands
        └── logs/
            ├── active_learning.log
            └── dashboard_api.log
```

Each recommendation row includes candidate ID, iteration, batch order, parameter values, per-outcome acquisition scores, combined acquisition score, recommendation status, and timestamp. The default exact-GP adapter names its per-outcome scores with the `qNIPV_` prefix.

## 10. Model and stopping interpretation

- The selected adapter fits one independent model per outcome. The default `exact_gp` adapter uses exact Gaussian Processes.
- Inputs that are constant across the candidate pool are excluded from model dimensions and retained in each recommendation row.
- Outcomes are standardized independently before fitting, so the global acquisition score does not directly mix incompatible physical units.
- The selected adapter supplies an acquisition function. The default `exact_gp` adapter uses `qNegIntegratedPosteriorVariance` to score expected reduction of integrated posterior variance over the complete candidate pool.
- A batch is selected greedily. Each selected candidate is passed as `X_pending` when scoring the next candidate in that batch.
- `status.yaml` records mean posterior standard deviation over the candidate pool for each outcome, relative to its initial fitted baseline.
- `PLATEAU_CANDIDATE` is advisory. It does not automatically stop the worker. Review model uncertainty, measurement quality, and scientific coverage before ending a study.

The model adapter is deliberately separate from CSV handling, rolling-batch scheduling, and status writing. This lets a developer add a different probabilistic model or acquisition without changing the dashboard or orchestration loop. A custom adapter must provide predictive variance and an acquisition object that supports greedy batch conditioning through `set_X_pending`. The engine still standardizes each outcome before fitting.

## 11. Configuration options

| Setting | Default | Purpose |
|---|---:|---|
| `model.name` | `exact_gp` | Registered outcome-model adapter to use. |
| `model.plugin` | `null` | Optional Python module or `module:ClassName` used to load a custom adapter. |
| `model.options.max_fit_iterations` | 100 | Maximum optimizer iterations for the default exact GP adapter. |
| `minimum_observations_per_metric` | 8 | Minimum usable measurements for each outcome GP. |
| `batch_size` | 5 | Candidates proposed per rolling batch. |
| `poll_interval_seconds` | 10 | Time between candidate/control file checks. |
| `score_chunk_size` | 16 | Candidate chunk size during qNIPV scoring. |
| `random_seed` | 20261230 | Ax and NumPy/PyTorch seed. |
| `convergence_window` | 4 | Model updates used for plateau review. |
| `plateau_relative_change` | 0.01 | Relative change below which uncertainty reduction is considered small. |

Each selected CSV gets its own output workspace under `data/runs/`, preventing results from different experiments from mixing.

## 12. Add or replace a model

See [docs/ADDING_MODELS.md](docs/ADDING_MODELS.md) for the adapter contract, registration pattern, external plugin loading, and an example. Model selection is configured under `model:` in `config.yaml`; the UI remains unchanged.

## 13. Run the tests

For development checks, install the optional test dependencies and run the test suite:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m pytest -q
```

The test requirements are separate from the normal dashboard installation.
