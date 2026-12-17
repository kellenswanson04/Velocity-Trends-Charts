"""
velo_trend_chart.py

Fastball / sinker velocity trend charts for the pitcher reports.

Set TEAM_NAME and SHEET_TYPE below, run the file, pick your Trackman CSV(s),
and it makes a chart for every pitcher on that team.

SHEET_TYPE
----------
'Postgame' : one game. Velo by pitch number, rolling-average trendline, linear
             fit, and a dotted vertical line + large inning number each time
             the pitcher goes out for a new inning.
'Scouting' : whole season. One continuous line through every pitch of every
             outing (outing after outing) plus a second, bolder line showing
             each outing's average velo as the season goes on.
'Bullpen'  : one session. Purely velo by pitch number, nothing else.

Using it inside PostgamePitcherReport.py
----------------------------------------
    import velo_trend_chart
    velo_trend_chart.create_velo_trend_chart(
        player_df,
        os.path.join(date, names[name_counter], 'velo_trend.png'),
        sheet_type=sheet_type,
    )
(For Scouting, player_df should hold every game for that pitcher.)
"""

import math
import os
import re
import warnings

import numpy as np
import pandas as pd
import matplotlib
import matplotlib.ticker
import matplotlib.pyplot as plt
import matplotlib.patheffects as path_effects
from matplotlib import font_manager
from matplotlib.lines import Line2D

warnings.filterwarnings("ignore")

# ----------------------------------------------------------------------------
# SETTINGS
# ----------------------------------------------------------------------------

# Team to run (matches the PitcherTeam column, e.g. 'ORE_BEA').
# Leave as '' (or None) to be asked when the script starts.
TEAM_NAME = 'ORE_BEA'

# 'Postgame', 'Scouting', or 'Bullpen'
SHEET_TYPE = 'Postgame'

# Pitch types plotted (after name normalization below)
VELO_PITCH_TYPES = ('Fastball', 'Sinker')

# Same Savant-style colors as PostgamePitcherReport.py
PITCH_COLORS = {
    'Fastball': '#D22D49',
    'Sinker': '#FE9D00',
}

# Postgame rolling-average window (in FB/SK pitches)
ROLLING_WINDOW = 5

# Postgame inning labels:
# 'game'    -> actual game inning from the Inning column (e.g. 6, 7)
# 'pitcher' -> the pitcher's own inning count (1, 2, 3 ...)
INNING_LABEL_MODE = 'game'

# Scouting layout: True  -> every outing gets an equal-width lane (cleanest)
#                  False -> lane width follows each outing's pitch count
SCOUTING_EQUAL_WIDTH = True

# Figure size (inches) per sheet type. Wide + short so it sits horizontally.
FIG_SIZES = {
    'Postgame': (9.0, 2.7),
    'Scouting': (11.0, 3.0),
    'Bullpen': (9.0, 2.5),
}
DPI = 200

# Look
BG_COLOR = 'white'          # use 'none' for a transparent background
TEXT_COLOR = '#141414'
GRID_COLOR = '#D9D9D9'
AXIS_GRAY = '#8c8c8c'
TREND_COLOR = '#141414'
FONT_FAMILY = ['Bahnschrift', 'DejaVu Sans']  # same font as the report tables

# Folder used when this file is run directly
OUTPUT_DIR = 'Velo Trends'

# ----------------------------------------------------------------------------
# DATA HELPERS
# ----------------------------------------------------------------------------

_PITCH_NAME_MAP = {
    'FourSeamFastBall': 'Fastball',
    'Four-Seam': 'Fastball',
    'TwoSeamFastBall': 'Sinker',
    'OneSeamFastBall': 'Sinker',
    'Changeup': 'ChangeUp',
}


def _pick_font():
    """First installed font from FONT_FAMILY (avoids missing-font warnings)."""
    installed = {f.name for f in font_manager.fontManager.ttflist}
    for name in FONT_FAMILY:
        if name in installed:
            return name
    return 'sans-serif'


def _normalize_pitch_types(df):
    out = df.copy()
    out['TaggedPitchType'] = out['TaggedPitchType'].replace(_PITCH_NAME_MAP)
    return out


def _order_pitches(df):
    """Return one game's pitches in the order they were thrown."""
    work = df.copy()
    for col in ('PitchNo', 'Inning', 'PAofInning', 'PitchofPA'):
        if col in work.columns:
            work[col] = pd.to_numeric(work[col], errors='coerce')

    if 'PitchNo' in work.columns and work['PitchNo'].notna().all():
        sort_cols = ['PitchNo']
    else:
        sort_cols = [c for c in ('Inning', 'PAofInning', 'PitchofPA') if c in work.columns]

    if sort_cols:
        work = work.sort_values(sort_cols, kind='mergesort')
    return work.reset_index(drop=True)


def build_velo_trend_df(player_df, pitch_types=VELO_PITCH_TYPES):
    """
    Add pitch count + inning labels to one pitcher's SINGLE-game data.

    Returns (all_pitches_df, velo_df):
      all_pitches_df : every pitch, with PitchCount and InningLabel columns
      velo_df        : only the FB/SK pitches that have a RelSpeed
    """
    work = _normalize_pitch_types(player_df)
    work['RelSpeed'] = pd.to_numeric(work['RelSpeed'], errors='coerce')
    work = _order_pitches(work)
    work['PitchCount'] = np.arange(1, len(work) + 1)

    if 'Inning' in work.columns and work['Inning'].notna().any():
        game_inning = pd.to_numeric(work['Inning'], errors='coerce').ffill().bfill()
        if INNING_LABEL_MODE == 'pitcher':
            changed = game_inning.ne(game_inning.shift()).cumsum()
            work['InningLabel'] = changed.astype(int)
        else:
            work['InningLabel'] = game_inning.astype(int)
    else:
        work['InningLabel'] = np.nan

    velo = work[work['TaggedPitchType'].isin(pitch_types) & work['RelSpeed'].notna()].copy()
    return work, velo


def _game_key_column(df):
    for col in ('GameID', 'GameUID', 'Date'):
        if col in df.columns and df[col].notna().any():
            return col
    return None


def build_season_df(player_df, pitch_types=VELO_PITCH_TYPES):
    """
    Stack every outing for one pitcher, oldest first. Each outing's pitch count
    continues from the previous outing so the pitch-by-pitch line connects.

    Returns (velo_df, outings) where outings is a list of dicts:
      label, start, end, center, avg
    """
    df = _normalize_pitch_types(player_df)
    game_col = _game_key_column(df)
    if game_col is None:
        games = [(None, df)]
    else:
        games = list(df.groupby(game_col, sort=False))

    # Sort outings by date when we have one, otherwise keep file order.
    def _game_date(g_df):
        if 'Date' in g_df.columns:
            d = pd.to_datetime(g_df['Date'], errors='coerce').dropna()
            if not d.empty:
                return d.min()
        return pd.NaT

    dated = [(g, g_df, _game_date(g_df)) for g, g_df in games]
    if all(pd.notna(d) for _, _, d in dated):
        dated.sort(key=lambda t: t[2])

    velo_frames, outings, offset = [], [], 0
    for i, (_, g_df, g_date) in enumerate(dated, start=1):
        all_p, velo = build_velo_trend_df(g_df, pitch_types)
        if velo.empty:
            offset += len(all_p)
            continue
        velo['SeasonPitch'] = velo['PitchCount'] + offset
        n_all = len(all_p)
        if SCOUTING_EQUAL_WIDTH:
            slot = len(outings)
            velo['SeasonX'] = slot + (velo['PitchCount'] - 0.5) / n_all
            start, end = float(slot), float(slot + 1)
        else:
            velo['SeasonX'] = velo['SeasonPitch'].astype(float)
            start, end = offset + 0.5, offset + n_all + 0.5
        velo_frames.append(velo)
        label = f'{g_date.month}/{g_date.day}' if pd.notna(g_date) else f'G{i}'
        outings.append({
            'label': label,
            'start': start,
            'end': end,
            'center': (start + end) / 2.0,
            'avg': float(velo['RelSpeed'].mean()),
        })
        offset += n_all

    if not velo_frames:
        return pd.DataFrame(), []
    return pd.concat(velo_frames, ignore_index=True), outings


# ----------------------------------------------------------------------------
# SHARED DRAWING HELPERS
# ----------------------------------------------------------------------------

def _new_axes(figsize, dpi):
    plt.rcParams['font.family'] = _pick_font()
    fig, ax = plt.subplots(figsize=figsize, dpi=dpi)
    fig.patch.set_facecolor(BG_COLOR)
    ax.set_facecolor(BG_COLOR)
    return fig, ax


def _set_ylim(ax, y):
    """Zoom to the data: bottom = integer below the min, top = integer above the max
    (e.g. min 94.8 / max 100.3 -> 94 to 101). A value that is already a whole
    number gets one extra mph so it doesn't sit on the edge."""
    y_min, y_max = float(np.nanmin(y)), float(np.nanmax(y))
    lo, hi = math.floor(y_min), math.ceil(y_max)
    if lo == y_min:
        lo -= 1
    if hi == y_max:
        hi += 1
    ax.set_ylim(lo, hi)
    span = hi - lo
    step = 1 if span <= 6 else 2 if span <= 12 else 5
    ax.set_yticks(np.arange(lo, hi + 0.01, step))


def _style_axes(ax, xlabel):
    ax.set_xlabel(xlabel, fontsize=9, color=TEXT_COLOR, labelpad=3)
    ax.set_ylabel('Velo (mph)', fontsize=9, color=TEXT_COLOR)
    ax.tick_params(axis='both', labelsize=8, colors=AXIS_GRAY, length=3)
    ax.grid(axis='y', color=GRID_COLOR, linewidth=0.6, zorder=0)
    ax.set_axisbelow(True)
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)
    for side in ('left', 'bottom'):
        ax.spines[side].set_color(AXIS_GRAY)


def _pitch_type_handles(velo, pitch_types):
    return [
        Line2D([0], [0], marker='o', linestyle='', markersize=6,
               markerfacecolor=PITCH_COLORS.get(p, '#7f7f7f'),
               markeredgecolor='black', markeredgewidth=0.6, label=p)
        for p in pitch_types if (velo['TaggedPitchType'] == p).any()
    ]


def _scatter_by_type(ax, velo, xcol, pitch_types, size=34, z=4, alpha=1.0, edge='black', lw=0.6):
    for pitch_type in pitch_types:
        sub = velo[velo['TaggedPitchType'] == pitch_type]
        if sub.empty:
            continue
        ax.scatter(
            sub[xcol], sub['RelSpeed'], s=size,
            color=PITCH_COLORS.get(pitch_type, '#7f7f7f'),
            edgecolor=edge, linewidth=lw, alpha=alpha, zorder=z,
        )


def _save(fig, ax, output_path, handles, top, dpi, bottom=None, legend_y=-0.30):
    if handles:
        ax.legend(
            handles=handles, loc='upper center', bbox_to_anchor=(0.5, legend_y),
            ncol=len(handles), frameon=False, fontsize=8, handletextpad=0.4,
            columnspacing=1.6,
        )
    fig.subplots_adjust(left=0.07, right=0.94, top=top, bottom=bottom if bottom is not None else (0.30 if handles else 0.20))

    out_dir = os.path.dirname(output_path)
    if out_dir and not os.path.exists(out_dir):
        os.makedirs(out_dir)
    fig.savefig(
        output_path, dpi=dpi, bbox_inches='tight', pad_inches=0.08,
        facecolor=fig.get_facecolor(), transparent=(BG_COLOR == 'none'),
    )
    plt.close(fig)
    return output_path


# ----------------------------------------------------------------------------
# POSTGAME: velo by pitch number + inning lines
# ----------------------------------------------------------------------------

def _postgame_chart(player_df, output_path, pitch_types, figsize, dpi,
                    rolling_window=ROLLING_WINDOW, show_linear_fit=True):
    all_pitches, velo = build_velo_trend_df(player_df, pitch_types)
    if velo.empty:
        return None

    fig, ax = _new_axes(figsize, dpi)
    total = int(all_pitches['PitchCount'].max())
    x = velo['PitchCount'].to_numpy(dtype=float)
    y = velo['RelSpeed'].to_numpy(dtype=float)

    _set_ylim(ax, y)
    ax.set_xlim(0.5, total + 0.5)

    # inning dividers + big inning numbers
    if all_pitches['InningLabel'].notna().any():
        labels = all_pitches['InningLabel']
        starts = all_pitches.loc[labels.ne(labels.shift()), ['PitchCount', 'InningLabel']]
        blend = ax.get_xaxis_transform()  # x = data, y = axes fraction
        for i, (_, row) in enumerate(starts.iterrows()):
            start_x = row['PitchCount'] - 0.5
            if i > 0:
                ax.plot(
                    [start_x, start_x], [0, 1.14], transform=blend,
                    color=AXIS_GRAY, linestyle=(0, (2, 3)), linewidth=1.0,
                    clip_on=False, zorder=1,
                )
            ax.text(
                start_x + total * 0.008, 1.04, str(int(row['InningLabel'])),
                transform=blend, ha='left', va='bottom',
                fontsize=22, fontweight='bold', color=TEXT_COLOR, clip_on=False,
            )

    # game average reference
    mean_v = float(np.mean(y))
    ax.axhline(mean_v, color=AXIS_GRAY, linewidth=0.8, linestyle=(0, (1, 2)), zorder=1)
    ax.text(total + 0.5, mean_v, f' avg {mean_v:.1f}', ha='left', va='center',
            fontsize=6.5, color=AXIS_GRAY, clip_on=False)

    _scatter_by_type(ax, velo, 'PitchCount', pitch_types)

    # rolling-average trendline (FB + SK combined)
    if len(velo) >= 3:
        rolling = velo['RelSpeed'].rolling(window=rolling_window, min_periods=2, center=True).mean()
        ax.plot(velo['PitchCount'], rolling, color=TREND_COLOR, linewidth=2.2,
                solid_capstyle='round', zorder=3)

    # linear fit + slope
    if show_linear_fit and len(velo) >= 4 and np.unique(x).size >= 2:
        slope, intercept = np.polyfit(x, y, 1)
        xs = np.array([x.min(), x.max()])
        ax.plot(xs, slope * xs + intercept, color=TREND_COLOR, linewidth=1.2,
                linestyle='--', alpha=0.7, zorder=2)
        ax.text(0.995, 0.03, f'{slope * 25:+.1f} mph / 25 pitches', transform=ax.transAxes,
                ha='right', va='bottom', fontsize=7.5, color=TEXT_COLOR, style='italic')

    _style_axes(ax, 'Pitch Count')
    ax.xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(nbins=12, integer=True))

    handles = _pitch_type_handles(velo, pitch_types)
    handles.append(Line2D([0], [0], color=TREND_COLOR, linewidth=2.2,
                          label=f'{rolling_window}-pitch avg'))
    return _save(fig, ax, output_path, handles, top=0.80, dpi=dpi)


# ----------------------------------------------------------------------------
# BULLPEN: purely velo by pitch number
# ----------------------------------------------------------------------------

def _bullpen_chart(player_df, output_path, pitch_types, figsize, dpi, rolling_window=ROLLING_WINDOW):
    all_pitches, velo = build_velo_trend_df(player_df, pitch_types)
    if velo.empty:
        return None

    fig, ax = _new_axes(figsize, dpi)
    total = int(all_pitches['PitchCount'].max())
    _set_ylim(ax, velo['RelSpeed'].to_numpy(dtype=float))
    ax.set_xlim(0.5, total + 0.5)

    _scatter_by_type(ax, velo, 'PitchCount', pitch_types)

    # rolling-average trendline (FB + SK combined)
    if len(velo) >= 3:
        rolling = velo['RelSpeed'].rolling(window=rolling_window, min_periods=2, center=True).mean()
        ax.plot(velo['PitchCount'], rolling, color=TREND_COLOR, linewidth=2.2,
                solid_capstyle='round', zorder=3)

    _style_axes(ax, 'Pitch Number')
    ax.xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(nbins=12, integer=True))
    handles = _pitch_type_handles(velo, pitch_types)
    if len(velo) >= 3:
        handles.append(Line2D([0], [0], color=TREND_COLOR, linewidth=2.2,
                              label=f'{rolling_window}-pitch avg'))
    return _save(fig, ax, output_path, handles, top=0.94, dpi=dpi)


# ----------------------------------------------------------------------------
# SCOUTING: whole season, pitch-by-pitch line + per-outing average line
# ----------------------------------------------------------------------------

def _scouting_chart(player_df, output_path, pitch_types, figsize, dpi):
    velo, outings = build_season_df(player_df, pitch_types)
    if velo.empty:
        return None

    fig, ax = _new_axes(figsize, dpi)
    _set_ylim(ax, velo['RelSpeed'].to_numpy(dtype=float))
    ax.set_xlim(outings[0]['start'], outings[-1]['end'])

    blend = ax.get_xaxis_transform()
    n = len(outings)
    label_size = max(6.5, 11.0 - 0.25 * n)
    halo = [path_effects.withStroke(linewidth=2.5, foreground=BG_COLOR if BG_COLOR != 'none' else 'white')]

    # alternating outing lanes + date labels across the top
    for i, o in enumerate(outings):
        if i % 2 == 1:
            ax.axvspan(o['start'], o['end'], color='#F3F3F3', zorder=0, linewidth=0)
        ax.text(o['center'], 1.03, o['label'], transform=blend, ha='center', va='bottom',
                fontsize=label_size, fontweight='bold', color=TEXT_COLOR, clip_on=False)

    # layer 1 (quiet): every pitch, connected straight through into the next outing
    ax.plot(velo['SeasonX'], velo['RelSpeed'], color='#BDBDBD', linewidth=0.6,
            alpha=0.8, zorder=2)
    _scatter_by_type(ax, velo, 'SeasonX', pitch_types, size=9, z=3, alpha=0.5,
                     edge='none', lw=0)

    # layer 2 (bold): outing average, labeled with the actual number
    ax.plot([o['center'] for o in outings], [o['avg'] for o in outings],
            color=TREND_COLOR, linewidth=2.6, marker='o', markersize=7,
            markerfacecolor='white', markeredgecolor=TREND_COLOR, markeredgewidth=1.8,
            solid_capstyle='round', zorder=5)
    for o in outings:
        ax.annotate(f"{o['avg']:.1f}", (o['center'], o['avg']), textcoords='offset points',
                    xytext=(0, 9), ha='center', va='bottom', fontsize=max(6.5, label_size - 1),
                    fontweight='bold', color=TEXT_COLOR, path_effects=halo, zorder=6)

    _style_axes(ax, '')
    ax.set_xticks([])
    ax.spines['bottom'].set_visible(False)

    handles = _pitch_type_handles(velo, pitch_types)
    handles.append(Line2D([0], [0], color='#BDBDBD', linewidth=1.2, label='Pitch by pitch'))
    handles.append(Line2D([0], [0], color=TREND_COLOR, linewidth=2.6, marker='o', markersize=7,
                          markerfacecolor='white', markeredgecolor=TREND_COLOR,
                          markeredgewidth=1.8, label='Outing avg'))
    return _save(fig, ax, output_path, handles, top=0.88, dpi=dpi, bottom=0.14, legend_y=-0.04)


# ----------------------------------------------------------------------------
# PUBLIC ENTRY POINT
# ----------------------------------------------------------------------------

def create_velo_trend_chart(
    player_df,
    output_path,
    sheet_type=None,
    pitch_types=VELO_PITCH_TYPES,
    figsize=None,
    dpi=DPI,
    **kwargs,
):
    """
    Draw the chart for ONE pitcher and save it to output_path.

    sheet_type : 'Postgame' | 'Scouting' | 'Bullpen' (defaults to SHEET_TYPE).
                 Postgame / Bullpen expect one game or session; Scouting expects
                 every game for the season.
    Returns output_path, or None if there is no FB/SK velocity to plot.
    """
    sheet_type = (sheet_type or SHEET_TYPE).strip().title()
    if sheet_type not in FIG_SIZES:
        raise ValueError(f"sheet_type must be 'Postgame', 'Scouting' or 'Bullpen', got {sheet_type!r}")
    figsize = figsize or FIG_SIZES[sheet_type]

    if sheet_type == 'Postgame':
        return _postgame_chart(player_df, output_path, pitch_types, figsize, dpi, **kwargs)
    if sheet_type == 'Bullpen':
        return _bullpen_chart(player_df, output_path, pitch_types, figsize, dpi)
    return _scouting_chart(player_df, output_path, pitch_types, figsize, dpi)


# ----------------------------------------------------------------------------
# RUN FOR A WHOLE TEAM
# ----------------------------------------------------------------------------

def _safe_name(text):
    return re.sub(r'[<>:"/\\|?*]', '_', str(text)).strip()


def filter_to_team(df, team_name):
    """Keep only rows where the pitcher plays for team_name."""
    if 'PitcherTeam' not in df.columns:
        raise KeyError("CSV has no 'PitcherTeam' column, so it can't be filtered by team.")
    team_df = df[df['PitcherTeam'] == team_name]
    if team_df.empty:
        teams = sorted(df['PitcherTeam'].dropna().unique())
        raise ValueError(f"No pitchers found for team {team_name!r}. Teams in this data: {teams}")
    return team_df


def run_for_team(df, team_name, sheet_type=None, output_dir=OUTPUT_DIR):
    """Make a chart for every pitcher on team_name."""
    sheet_type = (sheet_type or SHEET_TYPE).strip().title()
    df = filter_to_team(_normalize_pitch_types(df), team_name)

    game_col = _game_key_column(df)
    made = []
    for pitcher, p_df in df.groupby('Pitcher', sort=True):
        folder = os.path.join(output_dir, _safe_name(pitcher))

        # Scouting = one season chart per pitcher.
        if sheet_type == 'Scouting' or game_col is None:
            games = [(None, p_df)]
        else:
            games = list(p_df.groupby(game_col, sort=True))

        for game, g_df in games:
            suffix = '' if (game is None or len(games) == 1) else f'_{_safe_name(game)}'
            name = f'velo_trend_{sheet_type.lower()}{suffix}.png'
            result = create_velo_trend_chart(g_df, os.path.join(folder, name), sheet_type)
            if result:
                made.append(result)
                print(f'Saved {result}')
            else:
                print(f'Skipped {pitcher}: no Fastball/Sinker velocity')
    return made


if __name__ == '__main__':
    from tkinter import filedialog

    csv_files = filedialog.askopenfilenames(
        title='Select Trackman CSV files',
        filetypes=(('CSV files', '*.csv'), ('all files', '*.*')),
    )
    if csv_files:
        data = pd.concat([pd.read_csv(f) for f in csv_files], ignore_index=True)
        team = TEAM_NAME or input('Team name (PitcherTeam value): ').strip()
        run_for_team(data, team, SHEET_TYPE)
    else:
        print('No files selected.')