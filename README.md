# Velo Trend Charts

Fastball / sinker velocity trend charts built from Trackman data, designed to drop into the pitcher report graphics. Set a team name and a sheet type, pick your Trackman CSV(s), and the script makes a chart for every pitcher on that team.

![Hero Postgame](examples/postgame_example.png)
![Hero Image](examples/hero_image.png)
![Hero Bullpen](examples/bullpen_example.png)

---

## Sheet types

Set `SHEET_TYPE` at the top of `velo_trend_chart.py` to one of three layouts.

### Postgame

One game. Velocity by pitch number for Fastball and Sinker.

- X-axis is the pitcher's running pitch count. **All** pitch types count toward it, so spacing reflects real workload even though only FB/SK are plotted.
- A dotted vertical line and a large inning number mark each time the pitcher goes out for a new inning.
- A bold 5-pitch rolling-average trendline, a dashed linear fit, and a slope label (e.g. `-0.6 mph / 25 pitches`).
- A dotted game-average reference line.

![Postgame example](examples/postgame_example.png)

### Scouting

Whole season. One chart per pitcher covering every outing.

- A faint line runs through **every** FB/SK pitch, outing after outing, so each outing flows into the next.
- A bold line with white markers shows each **outing's average velo**, labeled with the number.
- Outings sit in equal-width lanes with alternating shading, with the date across the top.

![Scouting example](examples/scouting_example.png)

### Bullpen

One session. Velocity by pitch number with a rolling-average trendline. No inning lines, no averages, no extras.

![Bullpen example](examples/bullpen_example.png)

### Y-axis zoom

On every sheet type the y-axis zooms to that pitcher's data: the bottom is the integer below his minimum velo and the top is the integer above his maximum. A min of 94.8 and a max of 100.3 gives a 94 to 101 axis. A value that is already a whole number gets one extra mph so it isn't pinned to the edge.

---

## Requirements

- Python 3.8+
- `pandas`
- `numpy`
- `matplotlib`
- `tkinter` (ships with most Python installs; only needed for the file picker when running the script directly)

```bash
pip install pandas numpy matplotlib
```

---

## Quick start

1. Open `velo_trend_chart.py` and set the two variables at the top:

   ```python
   TEAM_NAME = 'ORE_BEA'     # matches the PitcherTeam column; '' = it asks you at runtime
   SHEET_TYPE = 'Postgame'   # 'Postgame', 'Scouting', or 'Bullpen'
   ```

2. Run it:

   ```bash
   python velo_trend_chart.py
   ```

3. Select one or more Trackman CSV files in the window that opens.

4. Charts are saved to `Velo Trends/<pitcher>/`.

If the team name isn't found in the data, the script stops and prints the team names that are available.

---

## Using it inside the report script

Put `velo_trend_chart.py` next to `PostgamePitcherReport.py` and call it once per pitcher, alongside the other charts:

```python
import velo_trend_chart

velo_trend_chart.create_velo_trend_chart(
    player_df,
    os.path.join(date, names[name_counter], 'velo_trend.png'),
    sheet_type=sheet_type,
)
```

- **Postgame / Bullpen:** pass one game or session for that pitcher.
- **Scouting:** pass **every game** for that pitcher.
- The function returns the output path, or `None` if the pitcher has no Fastball/Sinker velocity to plot.

To run a whole team from your own code:

```python
velo_trend_chart.run_for_team(df, 'ORE_BEA', 'Scouting', output_dir='Velo Trends')
```

---

## Output files

```
Velo Trends/
└── LastName, FirstName/
    ├── velo_trend_postgame.png                 # one game
    ├── velo_trend_postgame_<GameID>.png        # when a pitcher has several games
    ├── velo_trend_bullpen.png
    └── velo_trend_scouting.png                 # one per pitcher for the season
```

Postgame and Bullpen make one image per game or session (the game ID is added to the filename when a pitcher has more than one). Scouting makes one image per pitcher.

---

## Data requirements

**Required columns**

| Column | Used for |
|---|---|
| `Pitcher` | Grouping charts by pitcher |
| `PitcherTeam` | Filtering by `TEAM_NAME` |
| `TaggedPitchType` | Picking out Fastball / Sinker |
| `RelSpeed` | Velocity |

**Recommended columns**

| Column | Used for |
|---|---|
| `PitchNo` | Pitch order (used when present and complete) |
| `Inning`, `PAofInning`, `PitchofPA` | Pitch order fallback, and inning lines/labels (Postgame) |
| `GameID` / `GameUID` / `Date` | Separating games (checked in that order); `Date` also orders and labels Scouting outings |

Notes:

- Pitch type names are normalized the same way as the report script (`FourSeamFastBall` / `Four-Seam` become `Fastball`; `TwoSeamFastBall` / `OneSeamFastBall` become `Sinker`).
- Pitches are ordered by `PitchNo` when it is present for every row; otherwise by `Inning`, `PAofInning`, `PitchofPA`.
- If the CSV has no game column at all, all of a pitcher's pitches are treated as one game.
- In Scouting, outings are sorted by `Date`. Without a `Date` column they keep file order and are labeled `G1`, `G2`, and so on.

---

## Settings

All settings are constants near the top of `velo_trend_chart.py`.

| Setting | Default | What it does |
|---|---|---|
| `TEAM_NAME` | `'ORE_BEA'` | Team to run. Leave `''` to be prompted. |
| `SHEET_TYPE` | `'Postgame'` | `'Postgame'`, `'Scouting'`, or `'Bullpen'`. |
| `VELO_PITCH_TYPES` | `('Fastball', 'Sinker')` | Pitch types plotted. |
| `PITCH_COLORS` | Savant-style red / orange | Dot color per pitch type. |
| `ROLLING_WINDOW` | `5` | Rolling-average window (FB/SK pitches) for Postgame and Bullpen. |
| `INNING_LABEL_MODE` | `'game'` | `'game'` labels the actual game inning (6, 7, 8). `'pitcher'` counts the pitcher's own innings (1, 2, 3). |
| `SCOUTING_EQUAL_WIDTH` | `True` | `True` gives every outing an equal-width lane. `False` sizes lanes by pitch count. |
| `FIG_SIZES` | per sheet type | Figure size in inches. Wide and short so it sits horizontally on the sheet. |
| `DPI` | `200` | Output resolution. |
| `BG_COLOR` | `'white'` | Set to `'none'` for a transparent background. |
| `FONT_FAMILY` | Bahnschrift, then DejaVu Sans | First installed font is used. |
| `OUTPUT_DIR` | `'Velo Trends'` | Folder charts are saved to. |

---

## Troubleshooting

**`No pitchers found for team ...`**
The value in `TEAM_NAME` doesn't match the `PitcherTeam` column. The error message lists the team names that are in your data. Copy one exactly.

**Postgame has no inning lines**
The CSV is missing the `Inning` column (or it's empty).

**Scouting shows one giant outing**
The CSV has no `GameID`, `GameUID`, or `Date` column, so every pitch is treated as one game.

**Font looks different than the report**
Bahnschrift isn't installed on that machine, so it fell back to DejaVu Sans.

---

## Project layout

```
.
├── velo_trend_chart.py        # the script
├── README.md
├── examples/                  # your example PNGs (see above)
└── Velo Trends/               # generated charts (created on first run)
```

## Credit

- Author: Kellen Swanson