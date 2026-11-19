# The plant data

`plant-telemetry.csv` and `plant-episodes.json` are derived from the
Skoltech Anomaly Benchmark (SKAB), recordings of a laboratory
water-circulation rig instrumented with flow, pressure, temperature, current,
voltage and vibration sensors, published by Iurii D. Katser and Vyacheslav
O. Kozitsin at https://github.com/waico/SKAB under the GNU General Public
License v3.

## Licence

These two files are distributed under the same licence as their source, the
GNU General Public License v3; its text is in [COPYING](COPYING). The
licence covers the data files only. The scripts in the parent folder are
under the MIT licence and the DriftMind packages under their own licence;
see [LICENSE.md](../../LICENSE.md) at the root of the repository.

If the data helps your research, the SKAB authors ask to be cited:

```bibtex
@misc{skab,
  author = {Katser, Iurii D. and Kozitsin, Vyacheslav O.},
  title = {Skoltech Anomaly Benchmark (SKAB)},
  year = {2020},
  publisher = {Kaggle},
  howpublished = {\url{https://www.kaggle.com/dsv/1693952}},
  DOI = {10.34740/KAGGLE/DSV/1693952}
}
```

## How the plant was assembled

The plant is 14,400 frames long, one frame per second of plant life, built
from three SKAB recordings with a fixed random seed (7). The sensor values
are SKAB's, unchanged; only the columns are renamed:

| SKAB column | Plant variable |
|---|---|
| Volume Flow RateRMS | flow_rate |
| Current | current |
| Pressure | pressure |
| Temperature | temperature |
| Thermocouple | thermocouple |
| Voltage | voltage |
| Accelerometer1RMS | accel1 |
| Accelerometer2RMS | accel2 |

Pumps keep `flow_rate` and `current`; boosters keep all eight.

- **DP-43, DP-44, DP-45, DP-46, BP-21 and BP-22** replay SKAB's anomaly-free
  recording (`anomaly-free/anomaly-free.csv`) in a loop, each starting at a
  different row (0, 2000, 4000, 6000, 1000 and 3000).
- **DP-47** is stitched from the recording `valve2/3.csv` and **BP-23** from
  `valve2/1.csv`, two of SKAB's experiments with closing the valve at the
  outlet of the flow from the pump. Each device alternates
  stretches of the recording's healthy rows, of random length and started at
  random points, with the fault episode SKAB labels in that recording (rows
  564 to 958 of `valve2/3.csv`, rows 560 to 892 of `valve2/1.csv`), trimmed
  by a random few rows at its start (up to 20) and at its end (up to 60) so
  that no two episodes are identical. The first episode begins 1500 to 1800
  frames in; the following ones after 2400 to 4000 healthy frames.
- `plant-episodes.json` records the result: for each of the two devices, the
  first and last frame of every episode, counted from zero.
