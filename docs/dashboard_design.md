# AutoAtlas dashboard design

Owner: Shahad. This file says what the dashboard looks like and why. `docs/dashboard_plan.md`
keeps the data rules, the state and the code layout. Where the two disagree about how
something looks, this file wins, and the plan is updated to match (build step 8).

## Why a redesign

The first version works and its data rules are right, but it shows everything at once:
- a settings bar, a shortlist box and four data dates on every page
- a 15-row table on Compare, with a provenance label on every group
- long notes printed in full

A shopper can't tell what matters. The redesign keeps all the data and puts it in order.

## Principles

1. **One question per section.** A short label names the topic. Under it, the answer is a
   plain sentence in large type. Then one picture, then one quiet line saying where the
   numbers come from. Everything else is one click away (an ⓘ popover or "Show details").
2. **The most important thing is the largest** (Stephen Few). On Compare that is the 5-year
   fuel cost difference.
3. **Only show what differs** (Baymard Institute, comparison tables). Rows that are the same
   for every car are hidden by default.
4. **Fewer choices on screen** (Hick's law). Settings appear only where they change
   something. Each screen has one primary button.
5. **Numbers people can picture.** "3 in 10" with ten dots, not "27%" or "Low" (natural
   frequencies and icon arrays: Galesic, Garcia-Retamero and Gigerenzer, 2009).
6. **Honesty is the feature.**
   - "Not checked" stays visible.
   - The Recall outlook shows its own track record.
   - No car is called a winner.
7. **Calm.**
   - One accent color.
   - No gradients, drop shadows, glowing cards, animated counters or emoji.
   - Motion only for the 3D car on Home and for charts answering a slider.

**What does not change:**
- every data rule in the plan: unknown is never 0, provenance labels, "Recall outlook"
  never "risk", no red or green for cars, no winner
- `queries.py`
- the link state
- the Explore sort fix
- the existing tests

## Brand

- **Name:** AutoAtlas
- **Slogan:** "Compare cars on what happens after you buy."
- **Logo:** the Road A. A road in perspective forms the letter A, and its center dashes
  shorten toward the top like real road markings. The files are in `dashboard/static/`:

  | File | Use |
  |---|---|
  | `autoatlas-logo.svg` | `st.logo(..., size="large")` in the header |
  | `autoatlas-mark.svg` | small places: empty states, About the data |
  | `autoatlas-icon-32.png` | browser tab icon (`page_icon`) |
  | `autoatlas-icon-180.png`, `autoatlas-icon-512.png` | phone home screen, slides |
  | `autoatlas-logo.png` | README and slides |

  - The wordmark is Inter Display SemiBold (SIL Open Font License), converted to outlines
    so it looks the same in every browser.
  - Don't redraw, stretch or recolor the logo.
- **Colors:**
  - The logo's green-teal dashes (#1D9E75) are for the logo only.
  - The app accent stays #0F4C5C (buttons, links, selection), because it passes the
    contrast standard on white and #1D9E75 does not.

### Type scale

| Use | Size / weight |
|---|---|
| Home slogan | 44 / 600, letter-spacing -0.02em |
| Page title, big numbers | 28 / 600 |
| Answer sentence (the visual heading of a section) | 22 / 600 |
| Section label | 12 / 600, secondary color, with a Material icon |
| Body | 14 / 400 |
| Small print, provenance lines | 12 / 400, secondary color |

All numbers use even-width digits (`font-variant-numeric: tabular-nums`).

## Visual identity

Decided after Checkpoint 2, because the first build worked but looked generic. Where this
section disagrees with an earlier one, this section wins.

1. **Canvas:** warm off-white #F6F5F1 instead of #F7F8FA; hairlines #E6E3DC. Cards stay
   white (#FFFFFF).
2. **Home hero:** a full-width deep teal band (#0F4C5C) right under the top navigation,
   with faint map contour lines (white, about 7% opacity, SVG).
   - White slogan and text, a white search box.
   - The Compare button is #5DCAA5 with #04342C text.
   - Popular comparisons are outlined chips.
   - **Never show a disabled button.** If no car is picked, say "Pick at least one car."
3. **The car is an annotated line drawing, not a 3D model.**
   - A generic crossover, side view, no brand features, white 2px lines, drawn in SVG
     with `st.html`.
   - Three notes with thin leader lines and #5DCAA5 dots, computed live for the featured
     car (default the 2021 Toyota RAV4; it changes to the car the user picks in the
     search):
     - Fuel: "$1,802 a year"
     - Recalls: the count, the latest part and its year ("1 · air bags, 2023"), or
       "not checked yet"
     - Recall outlook: "about 3 in 10"
   - The lines draw on once (CSS `stroke-dashoffset`, about 1.2 s) and the notes fade in,
     except with `prefers-reduced-motion`.
   - The 3D car, its component and its files (`dashboard/static/car`,
     `dashboard/static/vendor`) are removed, and so are their credits.
4. **Compare car header as cards:** white, a 4px top bar in the car's color, the name at
   15 / 600, body type and trim in small text. The trim picker moves into a small "Change
   trim" popover; Profile and Remove become icon buttons with tooltips.
5. **Every number a control shows is formatted:** "15,000 mi a year", "+$0.50 a gallon",
   never a raw "15000". (Streamlit's slider can't add thousands separators, so these are
   `st.select_slider`s with formatted labels.)
6. **Car profile opens with the same annotated drawing** in a teal band, with this car's
   numbers (fuel, recalls, the part owners name most, outlook). It replaces the summary
   strip.
7. **No blue `st.info` boxes.** One empty-state style everywhere: the mark, one sentence
   and an action.
8. **Old links** (`/explore`, `/data_methods`) open the new pages instead of "Page not
   found".
9. **One car count:** 560 cars are in the database. The 2021 Audi A3 has no EPA fuel data,
   so the Recall outlook scored 559. Pages say "560 cars", and "560 cars (559 with a
   Recall outlook)" where the outlook matters.

## Shell (every page)

**Navigation**
- Use `st.navigation(pages, position="top")`, with no sidebar.
- Menu, in order: **Home, Compare, Browse cars, Fuel costs, About the data**.
- Car profile stays hidden (url path `car`).

**Logo and tab**
- `st.logo` with `autoatlas-logo.svg`.
- `page_icon` is `autoatlas-icon-32.png`.
- Browser tab titles look like "Compare · AutoAtlas".

**Remove the context bar** and replace it with three pieces:
- **"Your driving" popover:**
  - one `st.popover` whose label shows the current values, e.g.
    "U.S. average · 15,000 mi a year"
  - inside it: Region and Miles per year
  - shown at the top right of Browse cars and Car profile
  - On Compare the same settings sit open above the cost chart instead.
  - Same session keys everywhere, so the link state is unchanged.
- **Shortlist tray:**
  - on Browse cars and Car profile, only when the shortlist isn't empty
  - one slim row: a chip per car with ×, and a primary button "Compare 2 cars →"
- **Footer on every page:** two muted lines.
  - Line 1: "Data: EPA · NHTSA · EIA · Gas prices week of … · Recalls to … · Complaints to …"
    (dates from `queries.data_dates`, never hard-coded).
  - Line 2: "Not a safety rating. Recalls are free repairs. Check a VIN at nhtsa.gov/recalls".

**Layout**
- **Content width:** wrap each page in `st.container(key="page")` and cap it at about
  1180px, centered, with CSS on `.st-key-page`. Keyed-container classes are documented
  by Streamlit. Still don't target its other internal class names.
- **Rhythm:**
  - 48px between sections, with a hairline above each section label
  - no bordered boxes around sections; space and thin lines do the separating

## Home (the new start page)

**Hero:** two columns, about 5 : 6.
- **Left column:**
  - **Eyebrow** (12px, secondary): "559 cars · 7 makes · 2020–2025 models". Computed from
    the data, not typed in.
  - **The slogan** as the page heading.
  - **One line under it:** "Fuel costs where you live, every recall, and an honest recall
    outlook, from EPA, NHTSA and EIA data."
  - **Car search:** a multiselect, up to 4 cars, placeholder "Try: 2021 Toyota RAV4".
  - **Button:** primary "Compare". It opens Compare with those cars.
- **Right column:** the 3D car, about 340px tall.

**Below the hero:**
- **Popular comparisons:** 3–4 buttons. Each one fills the shortlist and opens Compare.
  - Check with the database that every car exists.
  - Include the 2021 Toyota RAV4 vs the 2021 Honda CR-V.
  - Prefer pairs where both cars have fuel data.
  - Make at least one a big cost gap (for example the 2021 RAV4 vs the 2021 BMW X3).
- **Three short value columns** (icon, title, one line, no boxes):
  - Cost to drive: "Your region, your miles, every trim."
  - Recall history: "Every recall since launch, with the fix."
  - Recall outlook: "Shown with its real track record."
- The footer.

### The 3D car

> **Replaced** by the annotated line drawing (see "Visual identity", point 3). Kept
> here for the record.

- **Model:** the SUV from the Kenney Car Kit (CC0, https://kenney.nl/assets/car-kit), or the
  closest crossover in the kit, as a `.glb`. Credit it on About the data.
- **Viewer:** Google's `<model-viewer>` (Apache-2.0), inside `st.components.v1.html`.
- **Look:**
  - one clay color, #D3D1C7, on every material (drop the color textures)
  - neutral environment lighting, a soft shadow (shadow-intensity 1)
  - a three-quarter camera view
  - auto-rotate at about 12° a second
  - no zoom, no pan, no interaction prompt
  - a transparent background, so it sits on the canvas
- **Reduced motion:** if the browser asks for reduced motion, no auto-rotate.
- **Poster:** a still image of the same view shows while it loads. No pop-in, no spinner.
- **Works offline at the demo:** keep `model-viewer.min.js` and the `.glb` in the repo.
  - Streamlit's static serving sends `.js` as `text/plain`, which browsers refuse to run.
    So inline the script into the component's HTML.
  - Load the `.glb` from `/app/static/` (a fetch doesn't care about the type) or as a
    base64 data URI.
  - Check it in the browser. Use a CDN only as a last resort.
- **Quality gate:** screenshot it at 1440px next to a flat clay SVG drawing of a car (the
  fallback). If the 3D car looks toy-like or blurry, use the flat drawing. Shahad picks.
- **Only on Home.** Nowhere else.

## Compare (the main screen)

From top to bottom:

### 1. Car header

- One column per car (2–4), plus an "Add a car" column (a searchable select) while there
  are fewer than 4.
- Each car column has:
  - the color swatch and the car name
  - the body-type icon
  - a trim picker (default "All trims (average)")
  - a "Profile" link
  - a remove ×
- **Sticky while scrolling:**
  - Try `position: sticky` on `.st-key-compare_cars`, with the canvas background and a
    hairline under it.
  - If sticky doesn't work inside Streamlit's layout, repeat the car names as the first row
    of each section instead.
  - Test with 2 and with 4 cars.

### 2. Cost to drive

Everything in this section is one `st.fragment`, so moving a slider redraws only this
section.

**Settings row** (open, not in a popover):
- **Region:** select.
- **Miles per year:** slider from 0 to 40,000, step 1,000. Help text: "15,000 is EPA's
  assumption".
- **If gas prices change:**
  - a slider from −$1.00 to +$2.00 a gallon, step $0.25, default $0
  - under it, today's price and the adjusted price for the fuels involved, e.g.
    "Regular $3.07 → $3.57"
  - saved in the link as `gas`
- Region and miles write the same session keys as the popover. A link with miles above
  40,000 is clamped.

**Answer sentence** (see "Wording").

**Big number per car**, under each car's column:
- the 5-year fuel cost, e.g. "$9,010"
- under it, "$1,802 a year"
- with no trim picked, in small type: "average of 4 trims · $1,366–$1,951 a year across
  trims"

**The cost race chart** (see "Charts").

**Provenance line:** "Estimated · EIA gas price, week of … (U.S. average) · 15,000 miles a
year · average of each car's trims unless you pick one · not a forecast".

**"Show details" expander:**
- rows: yearly fuel cost, gas price used, combined MPG, fuel type, trims, hybrid
- an "Only show differences" toggle, on by default, hides rows where every car has the same
  value
- one line says what's hidden, e.g. "2 rows hidden because they're the same for every car"

### 3. Recall history

- **Answer sentence:** "The 2021 BMW X3 has had 10 recalls and the 2021 Toyota RAV4 has
  had 1. The 2021 Honda CR-V hasn't been checked yet."
  - In shortlist order, from database counts only.
  - A checked car with none: "no recalls found".
- **The recall timeline** (see "Charts").
- **Provenance line:** "Observed · NHTSA recalls to …".

### 4. Owner complaints

- **Per car column:**
  - complaints in the last 12 months (20px)
  - the part named most
  - the trend word from `complaint_trend`
- "Not checked" where complaints weren't downloaded.
- **ⓘ popover:** the complaints caveat (owner reports, not failure rates; popular cars get
  more).

### 5. Recall outlook

- **Per car column, an outlook card:**
  - the ten dots
  - the tier word, e.g. "Lower outlook"
  - one sentence: "About 3 in 10 Toyota model-years with a Lower outlook got a new recall
    within 12 months (2021–2025)."
- **Makes the tiers don't separate** (`make_tier_status == "not_separated"`, e.g. Honda):
  - the dots and tier word are muted grey
  - the card leads with the make note
- **A "Why?" popover per car:**
  - the `top_reasons`
  - the existing caveat that these come from the fuller NHTSA recall list, so they can
    mention recalls the Recall history shows as "Not checked"
- **Section ⓘ:** the all-cars track record sentence and a link to About the data.

### 6. Bottom row

"Export to CSV" (secondary button) and the line about sharing the page address.

### Empty states

- **No cars:** centered, the mark, "Pick 2 to 4 cars to compare", the search and the
  popular comparisons.
- **One car:** show it, and the "Add a car" column says "Add another car to compare".

## Charts

**Rules for every chart:**
- Altair, with the one shared theme.
- Inside a section, the section answers the question, so the chart has no title of its own.
- Labels sit on the data, and every mark has a tooltip.
- Shortlist colors keep their fixed slot order (`SHORTLIST_COLORS`).
- Color is never the only way to tell cars apart.

### Cost race

- **Axes:**
  - x: Today, Year 1 … Year 5
  - y: total fuel cost so far, in $, with 3–4 gridlines and no axis title
- **Lines:** one 2px line per car.
  - Slots 2 and 4 are dashed, because orange and sky blue are under 3:1 on white.
- **End labels at Year 5:** short name and total, e.g. "RAV4 $9,010".
  - Space them in Python so labels are at least 14px apart. Two cars whose totals are a
    few hundred dollars apart would otherwise overlap.
- **Gap bracket at Year 5:**
  - between the highest and the lowest line, labelled "about $8,300"
  - only when at least 2 cars have estimates and the gap is $100 or more
- **Hover:** a vertical rule, and a tooltip listing every car's total at that year.
- **Missing data:** a car with no estimate isn't drawn, and the answer sentence says why.
- **Must agree with the database:** with the gas change at $0, every Year 5 value equals
  5 × the yearly cost the database gives (a test checks this for every car).
  - Gas-change math, per trim: cost = miles ÷ MPG × (price + change).
  - The car's average is the average over its trims, computed the same way the database
    does it.

### Recall timeline

- **Rows and axis:**
  - one row per car, in shortlist order, with the car names as row labels
  - x: recall report date, from 2020 (or the earliest model launch) to the data's end
    date, with yearly ticks
- **Dots:** one dot (8–10px) per recall campaign, in the car's color.
  - Same-month recalls get a small vertical offset and a 1px white ring, so they stay
    countable.
- **Tooltip:**
  - the date
  - the parts in plain words (`part_name`)
  - the summary (first 160 characters)
  - the remedy
  - the NHTSA campaign number
- **Not checked:** a dashed line with "Not checked" centered, and no dots.
- **Checked, none:** a solid line with "No recalls found".
- **Height:** about 48px per car.

### Ten dots (Recall outlook)

- **The dots:**
  - ten circles, 14px each
  - the first `in_ten(share)` filled with ink
  - the rest hollow (1.5px #9CA3AF border)
- **Not separated:** every dot is muted grey.
- **Which share:**
  - `make_tier_recalled` for the car's make and tier
  - for not-separated makes, `make_recalled`
- **Accessibility:** an `aria-label` like "3 out of 10".
- **Code:** a pure HTML function in `components.py`, with tests.

## Browse cars (was Explore)

- **Header:** the title, the car count ("559 cars") and the "Your driving" popover.
- **Filter row:**
  - a search box (matches make and model)
  - Make, Model year, Body type
  - a "More filters" popover (Has a hybrid trim, Fuel)
  - The Sort control stays as it is.
- **Columns:** the ✓ select column, the Profile link, and five data columns:
  1. Car
  2. Fuel per year (the range as text, sorted by the low end)
  3. Best MPG
  4. Recalls
  5. Recall outlook (dots and word)
- Complaints and the separate "high" cost column leave the table. They live on Compare and
  the Car profile.
- The shortlist tray sits above the table.

## Car profile

- **Header:**
  - car name (28px) and body type
  - a primary "Add to compare" button, which becomes "Remove from compare"
  - the "Your driving" popover
- **Summary strip, four numbers:**
  1. 5-year fuel cost (average trim, your driving)
  2. Best MPG
  3. Recalls (count or "Not checked")
  4. Recall outlook (small ten dots and the word)
- **Tabs stay:** Overview, Trims, Recalls, Complaints, Recall outlook.
  - **Overview** becomes the visual summary: this car's recall timeline (one row), and the
    outlook card with the ten dots and "Why?".
  - **Recalls** shows the timeline at the top, then the list.

## Fuel costs

- **Lead chart:** "How have gas prices changed where you live?" Your region against the
  U.S. average, regular and premium.
- **The shortlist part** becomes one sentence and a small table: "If gas goes up $0.50,
  your shortlist costs $X to $Y more a year."
- Link to Compare's cost chart.

## About the data (was Data and methods)

- **Keep:** freshness, coverage, and the model card and stress-test summaries.
- **Add an "About AutoAtlas" part:**
  - the logo and slogan
  - the team (names and roles from the team README)
  - the data sources with links
  - credits: Inter font (SIL OFL)
- Green, amber and red status colors are allowed on this page only.

## Wording

- **Section labels are short topics:** "Cost to drive", "Recall history", "Owner
  complaints", "Recall outlook". The answer sentence under each is the large text.
- **Fuel answer sentence:**

  | Situation | Sentence |
  |---|---|
  | 2 cars | "Over 5 years, the {higher} costs about {gap} more to fuel than the {lower}." |
  | 3–4 cars | "Over 5 years, the {highest} costs about {gap} more to fuel than the {lowest}. The others fall in between." |
  | Gap under $100 | "Over 5 years, these cars cost about the same to fuel (within $100)." |
  | A car without EPA data | add: "The {car} has no EPA fuel data, so it isn't included." |
  | No estimates at all | "None of these cars has EPA fuel data, so there's no cost estimate." |

  - **Rounding:**
    - gaps to the nearest $100, with "about"
    - totals to the nearest $10
  - This states one fact about one thing. Never "best", "winner", "recommended" or
    "the cheaper car".
- **Recall sentence:**
  - counts only
  - "hasn't been checked yet" for not checked
  - "no recalls found" for checked with none
  - never a guess
- **Buttons:** short verbs ("Compare", "Add a car"). No "please", no exclamation marks.

## Build steps (for Claude Code)

### Rules

**Git**
- Work on `feature/dashboard`.
- Don't push and don't open a PR.
- Commit after each step with a clear message.

**What you may change**
- Only these: `dashboard/`, `.streamlit/config.toml`, `tests/test_dashboard.py`,
  `docs/dashboard_plan.md` and this file.
- `requirements.txt` only if a new package is truly needed. Ask Shahad first; none should
  be needed.
- Don't touch any of these:
  - `src/build_db_tables.py`
  - `sql/`
  - the team `README.md`
  - `src/ml/`
  - `data/`

**Checks after every step**
- Run the whole test suite.
- Open the app at 1440px wide and look at every changed page.
- Fix overlapping labels or overflow before going on.
- Add tests for every new pure function.

**Checkpoints:** stop at the two checkpoints below and show Shahad screenshots before going
on.

### Steps

**0. Commit the starting files**
- the brand files in `dashboard/static/`
- this file

**1. Shell**
- top navigation, logo, tab icon and tab titles
- page renames
- a Home placeholder
- remove the context bar
- add the "Your driving" popover, the shortlist tray and the footer
- page width and section rhythm CSS
- Every existing page must still work.

**2. Compare**
- the car header, the sections, the fragment and its settings
- the cost race, the recall timeline, the complaints row
- the outlook cards with ten dots
- "Show details" with only-differences
- the empty states
- **Tests:**
  - at $0 gas change, the cost race equals 5 × the database yearly cost for every car
  - the gas-change math
  - the answer sentences for 2, 3 and 4 cars, a tie, a missing car and all missing
  - the label spacing
  - the ten-dot counts
  - the only-differences filter
- ⏸ **Checkpoint 1.** Screenshots of Compare:
  - with the 2021 Toyota RAV4, 2021 Honda CR-V and 2021 BMW X3 at default settings
  - with 4 cars
  - at phone width (390px)
  - Wait for Shahad.

**3. Home**
- the hero with the flat clay drawing first, the search, the popular comparisons and the
  value columns
- then the 3D car
- ⏸ **Checkpoint 2.** Screenshots of Home with the 3D car and with the flat drawing.
  Shahad picks one.

**4. Browse cars**

**5. Car profile**

**6. Fuel costs and About the data**

**7. Checks**
- **keyboard only:** from Home through Compare
- **contrast:** all text at the WCAG AA standard
- **reduced motion**
- **phone width:** 390px on every page
- **database down:** stop Postgres; every page shows the error and never old numbers

**8. Update `docs/dashboard_plan.md`**
- **Decisions table:**
  - start page: Home
  - photos and 3D: one 3D clay car, on Home only
  - navigation on top
  - the new page names
- **Pages section:** match this file.
- **Code layout:** `views/` (not `pages/`) and `static/`.
- **Demo path:** the one below.
- Then write `dashboard/README.md`: how to run it, with screenshots. Not the team README.

**Later, optional:** "Where are the problems?" on the Car profile.
- Markers on the 3D car at the parts named most in recalls and complaints, each with its
  count (airbags at the dashboard, brakes at the wheels, engine at the hood, and so on).
- Skip parts that don't map to one spot.
- Only after everything above is done. If it doesn't look precise, don't ship it.

## Demo path (about 2 minutes)

1. **Home:** the slogan and the turning car. Click "2021 Toyota RAV4 vs 2021 Honda CR-V".
2. **Compare:** add the 2021 BMW X3.
   - Read the 5-year difference sentence.
   - Drag miles to 20,000 and gas to +$0.50, and the lines move.
3. **Region:** switch to California, and the costs update.
4. **Recall history:** the X3's ten dots against the RAV4's one, and the CR-V honestly
   "Not checked".
5. **Recall outlook:** the RAV4 at about 3 in 10, and the Honda note in grey.
6. **RAV4 profile:** the "Why?" reasons.
7. **About the data:** freshness, coverage and the stress tests.
