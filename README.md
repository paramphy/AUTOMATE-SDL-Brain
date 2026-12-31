# AUTOMATE-SDL Brain

A standalone, local Ax/BoTorch active-learning application with a React + TypeScript dashboard. Brain reads campaign files produced by AUTOMATE-SDL, models experimental outcomes, and records candidate recommendations and model-convergence status in its own workspace.

Brain is intentionally separate from AUTOMATE-SDL. **By default it does not write to campaign files.** With `handoff.enabled: true` it appends its recommendations to `selected_indices` in `experiment_index.yaml`, and AUTOMATE-SDL then runs them.

Brain has two modes:

- **Table mode** (default): one number per experiment and outcome, read from `experimental_data.csv`.
- **Maps mode** (`maps.enabled: true`): whole combinatorial films, hundreds of points each, to learn phase regions. See [Learning from whole films](docs/MAPS.md).

## Campaign input contract

Select the **campaign execution data directory** created by AUTOMATE-SDL. It is the directory that contains both:

```text
<campaign-run>/
├── experiment_index.yaml
└── experimental_data.csv
```

Do not select the Campaign Manager source folder (the one containing `campaign_master.yaml` and `experiments/generation_manifest.yaml`). Select the run-data directory containing the two files above.

Brain validates that:

- `experiment_index.yaml` is a schema-version 1 YAML file.
- Its candidate mapping contains every 1-based `index` and corresponding `experiment_id`.
- `experimental_data.csv` contains the same candidate indices and matching experiment IDs.
- The CSV also contains `experiment_name`, `data_path`, and the configured numeric input parameters.

The index file's `selected_indices` and `converged` values are displayed as campaign metadata. Brain appends to `selected_indices` only when `handoff.enabled` is true, and never changes `converged`.

### Experimental data columns

The campaign CSV created by AUTOMATE-SDL includes:

- `candidate_index`: stable 1-based candidate key.
- `experiment_id` and `experiment_name`: identity from the campaign index.
- `data_path`: expected experiment data directory.
- Flattened experiment parameters. Settings inside lists are stored as JSON text; Brain reads the numbers in them as extra columns, such as `synthesis.post_processing.setpoints.steps[0].temperature_C`.

Add the measured outcome columns named in `config.yaml` to `experimental_data.csv` when the result workflow is ready to populate them. They may initially be absent or blank; Brain treats missing values as unmeasured. The source campaign files are read-only from Brain's perspective.

By default, Brain uses `candidate_index` as the candidate ID and automatically detects numeric input parameters. Set `parameter_columns` explicitly in `config.yaml` to restrict the model to selected inputs. Numeric metadata should not be included as an input parameter.

## Installation

### Windows

Install Python 3.12 and Node.js 20 or newer (Node.js LTS is recommended). Open PowerShell in the repository directory and run:

```powershell
.\setup_windows.ps1
```

The setup script creates `.venv`, installs CPU PyTorch and the Python requirements, installs the React dependencies, builds the frontend, and downloads the official Caddy v2.11.9 Windows binary into `tools/caddy/caddy.exe`. The Caddy executable is checksum-verified and ignored by Git; each clone downloads its own local copy. No Chocolatey, Scoop, administrator installation, or PATH configuration is required. The Caddy Apache 2.0 license is included at `third_party_licenses/CADDY-LICENSE.txt`.

### Linux / macOS

Install Python 3.12, Node.js 20 or newer, and npm, then run:

```bash
./setup_unix.sh
```

Install Caddy separately. On macOS, use `brew install caddy`. On Linux, follow the [official Caddy installation guide](https://caddyserver.com/docs/install).

CUDA is not required. The worker uses CPU PyTorch.

## Start the dashboard

### Windows

```powershell
.\start_dashboard.ps1
```

### Linux / macOS

```bash
./start_dashboard.sh
```

The production dashboard opens at `http://127.0.0.1:8765`. FastAPI serves the built React application and local API. Select the campaign data directory using **Browse** (or enter its full path), then choose **Use campaign**. The native folder dialog runs on the same machine as the local API. If it is unavailable, enter the path manually.

To stop the Windows dashboard service, run this from the repository directory:

```powershell
.\stop_dashboard.ps1
```

The script stops only the FastAPI process running this repository's `run_dashboard.py`. It does not stop the separate active-learning worker; stop the worker from the dashboard before stopping the dashboard service.

The worker is a separate process. Start, pause, resume, or stop it from the dashboard. Closing the browser does not stop a running worker.

## Development mode with one URL

Caddy provides one browser origin for the Vite and FastAPI development servers:

| URL path | Routed to |
|---|---|
| `/` and frontend paths | Vite / React at `127.0.0.1:5173` |
| `/api` and `/api/*` | FastAPI at `127.0.0.1:8765` |

The development URL is `http://127.0.0.1:8080`. Caddy binds to loopback and is not exposed to other machines.

### Windows

```powershell
.\start_dev.ps1
```

The launcher opens separate PowerShell windows for the backend, frontend, and Caddy. It checks the direct service ports and the combined URL before opening the browser.

### Linux / macOS

```bash
./start_dev.sh
```

This starts the three processes, opens the browser when the services respond, and stops them together when you press Ctrl+C. Logs are written under `data/logs/`.

For manual debugging, run the services separately:

```bash
./start_backend.sh
./start_frontend.sh
./start_caddy.sh
```

The production launchers remain `start_dashboard.ps1` / `start_dashboard.sh`; they serve the built UI directly through FastAPI at `http://127.0.0.1:8765`.

## Configure the model

Edit `config.yaml` to name the outcome columns in the campaign's `experimental_data.csv`:

```yaml
candidate_id_column: candidate_index
experiment_status_column: experiment_status

# Empty means infer numeric inputs from the campaign CSV.
parameter_columns: []

outcome_columns:
  - bandgap_eV
  - sheet_resistance_ohm_sq

model:
  name: exact_gp
  plugin: null
  options:
    max_fit_iterations: 100
```

The outcome names above are examples; replace them with the measured quantities in your campaign. Outcome columns may be missing or blank before measurements arrive. If `parameter_columns` is empty, numeric campaign columns other than the campaign metadata, status, and configured outcomes are used as model inputs. If any numeric column is metadata rather than a scientific input, configure the parameter list explicitly.

The default `exact_gp` adapter fits independent exact Gaussian Processes and uses `qNegIntegratedPosteriorVariance` to reduce global posterior uncertainty. Model-specific settings belong under `model.options`. See [Adding model adapters](docs/ADDING_MODELS.md) for the adapter contract and plugin mechanism. Changing models does not require UI changes.

## Data ownership and output layout

Brain reads these files from the selected campaign directory:

- `experimental_data.csv`
- `experiment_index.yaml`

It does not copy or rename them, and writes to them only for the optional hand-off (`selected_indices`). Brain-owned output is placed separately under `data/runs/`, with a distinct workspace for each selected campaign path:

```text
data/
└── runs/
    └── <campaign-name>-<path-hash>/
        ├── recommendations.csv
        ├── status.yaml
        ├── control.yaml
        └── logs/
            └── active_learning.log
```

- `recommendations.csv` stores the append-only recommendation history, candidate IDs, batch order, parameter values, acquisition scores, and timestamps.
- `status.yaml` stores worker state, model diagnostics, posterior-uncertainty history, and the advisory convergence/plateau state.
- `control.yaml` stores local START / PAUSE / RESUME / STOP commands.
- `logs/active_learning.log` stores worker logs.

Each campaign path gets its own output workspace so that recommendations and model history do not mix between campaigns. Re-selecting the same campaign directory returns to its existing Brain workspace.

**Orchestration hand-off is off by default.** Set `handoff.enabled: true` to let Brain append its recommendations to `selected_indices`; AUTOMATE-SDL then starts those experiments without a person choosing them. Brain never sets `converged`.

## Dashboard sections

- **Overview:** candidate counts, worker controls, global posterior uncertainty history, latest acquisition batch, parameter-space coverage, and outcome-model state.
- **Candidate pool:** inspect the full candidate table and measured outcomes from the selected campaign's `experimental_data.csv`.
- **Recommendations:** inspect and download the rolling recommendation history.
- **Model & convergence:** inspect per-outcome observations, standardized posterior uncertainty, uncertainty trends, measured-data plots, and the advisory plateau flag.
- **Worker logs:** view worker output and the active Brain workspace files.

The plots use recorded data: uncertainty history comes from `status.yaml`, parameter-space points and measured outcomes come from `experimental_data.csv`, and acquisition bars come from `recommendations.csv`. The dashboard does not fabricate prediction curves or confidence intervals.

## Run the worker from the terminal

The dashboard normally starts the worker. It can also be run directly:

```powershell
.\.venv\Scripts\python.exe .\run.py
```

Run one cycle and exit:

```powershell
.\.venv\Scripts\python.exe .\run.py --once
```

Control commands can be sent from a second terminal:

```powershell
.\.venv\Scripts\python.exe .\run.py --status
.\.venv\Scripts\python.exe .\run.py --pause
.\.venv\Scripts\python.exe .\run.py --resume
.\.venv\Scripts\python.exe .\run.py --stop
```

The worker checks the Brain-local `control.yaml` on each polling cycle. It does not modify the selected campaign directory, apart from the optional hand-off.

## Configuration reference

| Setting | Default | Purpose |
|---|---:|---|
| `candidate_id_column` | `candidate_index` | Stable candidate key in `experimental_data.csv`. |
| `parameter_columns` | `[]` | Explicit model inputs; empty means auto-detect numeric campaign parameters. |
| `outcome_columns` | example values | Measured properties modelled independently. |
| `minimum_observations_per_metric` | 8 | Minimum usable measurements for each outcome GP. |
| `batch_size` | 5 | Candidates proposed per Brain recommendation batch. |
| `poll_interval_seconds` | 10 | Time between campaign CSV/control checks. |
| `score_chunk_size` | 16 | Candidate chunk size during qNIPV scoring. |
| `random_seed` | 20261230 | Ax and NumPy/PyTorch seed. |
| `convergence_window` | 4 | Model updates used for plateau review. |
| `plateau_relative_change` | 0.01 | Relative change below which uncertainty reduction is considered small. |

The model adapter is independent of campaign parsing, rolling-batch scheduling, and status writing. A custom adapter must provide predictive variance and an acquisition object that supports greedy batch conditioning through `set_X_pending`. The engine standardizes each outcome independently before fitting.

## Tests

Test-only dependencies are kept out of the normal installation:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m pytest -q
```

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
PYTHONPATH=src .venv/bin/python -m pytest -q
```
