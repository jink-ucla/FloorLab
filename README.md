<p align="center">
  <img src="docs/assets/hero.gif" alt="A miniature warehouse and its simulated copy, with twenty test days turning green" width="100%">
</p>

<h1 align="center">FloorLab</h1>

<p align="center">
  <b>Try a better way to run your warehouse floor before you change anything.</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/runs_on-Meta's_Muse_API-ff7a59?style=flat-square" alt="Runs on Meta's Muse API">
  <img src="https://img.shields.io/badge/every_idea-tested_on_20_simulated_days-2fbf86?style=flat-square" alt="Every idea tested on 20 simulated days">
  <img src="https://img.shields.io/badge/python-3.11+-26233a?style=flat-square" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/no_packages-to_run-26233a?style=flat-square" alt="No packages needed to run">
</p>

<p align="center">
  <a href="#run-it"><b>Run it</b></a> &nbsp;·&nbsp;
  <a href="#see-it-work"><b>See it work</b></a> &nbsp;·&nbsp;
  <a href="#how-an-idea-is-judged"><b>How ideas are judged</b></a> &nbsp;·&nbsp;
  <a href="#results-on-the-nine-example-floors"><b>Results</b></a>
</p>

---

Moving shelves or changing how a crew picks is expensive to get wrong. FloorLab lets a warehouse owner describe their floor, watch a
simulated day on it, and have **Meta's Muse** propose changes. Every change is tested on 20 simulated days it never saw, then shown side by
side with the owner's current way.

Everything FloorLab shows is simulated. No real operation is touched.

## See it work

<table>
  <tr>
    <td width="50%"><img src="docs/assets/live.gif" alt="Green dots appearing on a chart as ideas pass, climbing past a dashed aim line"></td>
    <td width="50%"><img src="docs/assets/compare.gif" alt="The current way and the new way playing side by side on the same day"></td>
  </tr>
  <tr>
    <td><b>Watch Muse work.</b> A dot for each idea that passes all 20 test days, an × for each that doesn't, and a dashed line for your aim.</td>
    <td><b>Compare on the same day.</b> Your way and the new way run side by side, down to every item, cart and truck.</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/check.png" alt="A chart of picking speeds with a dashed line at the owner's number"></td>
    <td width="50%"><img src="docs/assets/plan.png" alt="A plan with the recommended change, the one-off work and the payback"></td>
  </tr>
  <tr>
    <td><b>Know how far to trust it.</b> FloorLab tries 13 picking speeds against numbers you already know, and says what it could and couldn't check.</td>
    <td><b>Get a plan.</b> What changes, the one-off work, the payback, a move list, and a check to run two weeks later.</td>
  </tr>
</table>

## What it does

1. **Describe the floor.** Answer questions, send a photo or sketch, draw it in the layout editor, load an order file, or describe it in your
   own words. There is no warehouse system to connect.
2. **Check the model.** Give a number or two you already know, such as orders a day or when picking usually finishes. If FloorLab can't
   match them, it shows the closest it got and lets you carry on, and the results say they were not checked against your numbers.
3. **Pick what to improve.** The whole process, shorter walks, fewer labour hours, faster turnaround, lower cost per order, or the same
   work with fewer people. Each goal opens a fixed set of levers, and Muse may only change those.
4. **Ask Meta's Muse.** Over a few rounds Muse proposes ideas, sees how they did, and tries again. Each idea is tried on 8 trial days, and
   the ones that do well go on to 20 test days held back from Muse.
5. **Compare and plan.** Play your way and the new way side by side, then get the plan.

An idea only counts if it passes every check. When nothing passes, FloorLab says so, and shows what the best try really did and why it failed.

## Run it

You need Python 3.11 or newer and a Meta API key. The studio runs on the standard library, so there is nothing to install.

```bash
git clone https://github.com/jink-ucla/FloorLab.git
cd FloorLab
export MODEL_API_KEY=<your Meta API key>      # PowerShell: $env:MODEL_API_KEY="<your Meta API key>"
python -m opsr.studio --port 8800
```

Then open http://127.0.0.1:8800/, press **Your warehouse**, and set up your floor.

With a key set, every model call goes to Meta's Muse (`muse-spark-1.3`, `https://api.meta.ai/v1/chat/completions`): reading a photo of a
floor, reading a floor described in your own words, matching the columns of an order file, reading a goal in your own words, and proposing
ideas. The older Lab screen, hidden from the menu and kept for developers at `#lab`, also asks Muse when you press **Suggest fixes**. The
key is only read from the environment, and is never stored or logged.

The call limit and the spending limit cover the whole running studio, not one Ask: 20 calls and $0.50 in all, shared by every screen and
every Ask, until the studio restarts. The owner screens share one session, which also stops at 16 calls. Replies from the cache
(`data/muse_cache`) and in test mode (`FLOORLAB_MUSE=mock`) cost nothing and are not counted. Test mode covers the owner screens only:
with a key set, the older Lab screen's **Suggest fixes** still asks Muse. The limits are set at the top of `opsr/lab/muse.py`; the older
Lab screen keeps its own copy of the call and spending limits in `opsr/lab/suggest.py`.

| Without a key | What happens |
|---|---|
| Nothing set | The nine example floors work. Ask on a new floor tries only the textbook way. |
| `FLOORLAB_MUSE=mock` | Ask uses a fixed list of built-in test ideas, with no network and no cost. They are for trying the process, and on most new floors none of them pass. |

## How an idea is judged

- Muse sees only the 8 trial days. The 20 test days are kept back from it.
- An idea must win on each kind of day: normal, busy, someone off sick and Monday backlog.
- Late orders and turnaround must stay within their limits, and the idea has to pay back its one-off work.
- A textbook way of running the same floor goes through the same test.
- A picking speed that was not checked against your numbers is labelled as assumed on every result it touches.

## Results on the nine example floors

These come from a run of Meta's Muse on made-up floors. Each result is the median of the 20 simulated test days, and by FloorLab's own win
rule each recommended change beat the current way on all 20. The stories in `results/v4/stories/` hold every test day, so the numbers can be
recomputed.

| Floor | Goal | Result | Recommended change |
|---|---|---|---|
| A | Whole process | Picker-hours a day 16.5 → 10.6 h (−36%) | Fast movers near packing, 8 orders per cart, best route |
| B | Whole process | Picker-hours a day 34.0 → 20.7 h (−39%) | Fast movers near packing, 12 orders per cart, skip far aisle ends |
| C | Whole process | Picker-hours a day 46.2 → 28.9 h (−37%) | Fast movers near packing, 2 orders per cart, best route |
| D | Whole process | Picker-hours a day 30.3 → 22.8 h (−25%) | 4 orders per cart, S-shape route |
| A-walking | Shorter walks | Walked a day 30.0 → 7.4 km (−75%) | As A |
| C-labour | Fewer labour hours | Picker-hours per 100 orders 38.8 → 20.9 h (−46%) | As C |
| C-turnaround | Faster turnaround | 90% of orders ready within 266 → 177 min (−33%) | 2 orders per cart, best route |
| B-crew | Fewer people | People on shift 6 → 5 (−17%) | Fast movers near packing, 8 orders per cart, skip far aisle ends, 3 pickers instead of 4 |
| D-cost | Lower cost per order | Cost per order $14.95 → $10.90 (−27%) | Top 50 items near packing, best route, 2 zones, 3 pickers instead of 4 |

## Layout

| Folder | What is in it |
|---|---|
| `opsr/dc/` | The warehouse simulator: floor, demand, engine, scoring |
| `opsr/lab/` | Model check, Muse, the improvement loop, tests of ideas, story assembly |
| `opsr/search/llm.py` | The Meta API client |
| `opsr/studio/` | The web app: server, routes and the owner screens |
| `tests/`, `scripts/` | The test suite and the browser checks |
| `results/v4/stories/` | The nine example floors, with the ideas Muse proposed and every test day |
| `data/` | Example floors and the prepared order data |

The Python package is called `opsr` after the project's earlier name.

To run the tests:

```bash
pip install pytest playwright
python -m pytest
```

The browser tests run through Playwright with Microsoft Edge, or with Playwright's own Chromium (`python -m playwright install chromium`)
when Edge is missing, and are skipped when neither is installed; the replay page check needs Edge itself. Tests that need Node.js are
skipped without it. A few older tests need result files that aren't in this repository, and those are skipped too. The tests never call
Meta, even with a key set: before they start, they clear `MODEL_API_KEY`, `FLOORLAB_MUSE`, `FLOORLAB_PHOTO_READER` and the `META_*`
settings.

## Data

- Sample orders are derived from Chen, D. (2012). [Online Retail II](https://doi.org/10.24432/C5CG6D). UCI Machine Learning Repository.
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See `data/processed/NOTICE.md` for what was changed.
- The people, floors, crews and answers in the examples are fictional.
