# Learning from whole films

A combinatorial film is one experiment with hundreds of points. In maps mode, Brain learns from all of
them and recommends the films expected to teach it most about where the phase regions are.

```text
spectra of all films -> k-means groups -> GP (Matern 5/2): conditions -> group -> next films
```

## 1. Save one results file per film

Your analysis step writes `results.nc` into the experiment's data folder (`data_path` in
`experimental_data.csv`):

```python
from active_learning.maps import write_results_file

write_results_file(
    data_path / "results.nc",
    composition=composition_map,   # (y, x), same quantity as maps.composition, e.g. Cu/(Cu+Zn)
    absorbance=spectra,            # (y, x, energy); bad points as NaN
    energy_eV=energy,              # identical for every film
    bandgap_eV=bandgap_map,        # optional, any number of extra (y, x) maps
)
```

- All layers must be on the same xy grid. About 500 points per film is enough; of larger maps, 500 random
  points are used.
- Use the same processing for every film. A changed baseline or lamp looks like a new phase.
- Brain uses `composition` and `absorbance`. Extra maps are kept in the file but not learned yet.
- A film counts as measured when its file can be read. A damaged file is named in the status message,
  skipped, and picked up when it is replaced. Nothing needs to be written to `experimental_data.csv`.

## 2. Switch it on

In `config.yaml`, set `maps.enabled: true` and check:

- `composition.column` and `ratio_to`. With both, the input is a fraction, e.g. Cu/(Cu+Zn).
- `composition.half_width`: how far composition changes from the centre to the edge of a film.
- `composition.plugin`: better, your own model. `my_module:predict` is called with the film's row as a
  dictionary (all CSV columns, plus the names in `maps`) and returns the expected composition map.
- `settings`: start with temperature only, then add **one variable at a time**. In simulation, 60 films
  mapped two variables well and six variables badly.

Settings inside lists are available with an index, such as
`synthesis.post_processing.setpoints.steps[0].temperature_C`. A wrong name gives an error that lists the
right ones. Settings that never change in a campaign are ignored.

## 3. Look at the result

```text
python phase_diagram.py
python phase_diagram.py --x Cu_fraction --y time_min --fix temperature_C=450
```

Pale areas are where the GP is unsure. The model is saved as `phase_model.npz` in the campaign's Brain folder.

## 4. Close the loop (optional)

With `handoff.enabled: true`, Brain appends its recommendations to `selected_indices` in
`experiment_index.yaml`, and **AUTOMATE-SDL will start those films without asking anyone**. Leave it off
until you have agreed with the recommendations for a while.

- Brain only appends. It never removes or reorders entries and never sets `converged`.
- Brain waits until every recommended film has a result. If a film fails, no new films are recommended
  until someone gives it a result, or sets its `experiment_status` to `FAILED` or `SKIPPED` in the CSV.
- Pausing Brain stops new selections, not films already selected.

## Practise first

No instruments needed; the results are simulated.

```text
python tools/practice_lab.py practice
```

Leave that running. In `config.yaml` set `campaign_path: practice`, `maps.enabled: true` and
`handoff.enabled: true`, then in a second terminal run `python run.py`. (`config.local.yaml`, written by the
dashboard, overrides `campaign_path`.) After about 30 films, stop it and run `python phase_diagram.py`.
Set the config back before real work.

## What to be careful about

- k-means groups are **optical** groups. Name them with Raman or XRD.
- The number of groups is chosen from the data and can change between updates. If it falls, the status
  message says so: two phases may have been merged. Fix the number with `maps.groups`.
- A phase that no film crosses cannot be found, and one that looks like its neighbours is easily missed.
- `points_per_film: 25` is a guess. Repeat films show the real film-to-film variation.
- Keep some films as a hidden test: predict first, measure after.
- The dashboard's uncertainty figure is, in maps mode, the average information still to be gained. It can
  rise when a new group appears, and the plateau flag is only a hint.
- One composition axis is supported.
