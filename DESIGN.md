# AutoAtlas design system

The look of the Streamlit dashboard (`dashboard/`), written down from what it already uses:
`.streamlit/config.toml`, the tokens and CSS in `dashboard/components.py` (`CSS`,
`identity_css()`, the Altair theme) and `docs/dashboard_design.md`. When this file and
the code disagree, the code is right and this file should be fixed.

**Keeping this file current:** any new token or component is added to DESIGN.md in the same
commit that introduces it.

## 1. Visual Theme & Atmosphere

- **Calm and factual.** A warm off-white canvas, white cards, ink text and one deep teal
  accent. The page answers questions about cars; nothing decorates.
- **One question per section.** A small section label, then the answer as a sentence in
  large type, then one picture, then one quiet line saying where the numbers come from.
  Everything else is one click away (an (i) popover or "Show details").
- **Honest by design.** "Not checked" stays visible, the Recall outlook shows its own track
  record, and no car is called a winner.
- **Two signature pieces:** the full-width teal band with faint map contour lines (Home,
  Car profile), and the drawing of a small SUV, shaded with contour lines, with live note cards.
- **Light theme only** (`base = "light"`).

## 2. Color Palette & Roles

| Token | Value | Role |
|---|---|---|
| `CANVAS` | `#F6F5F1` | Page background (warm off-white); sticky table headers |
| `SURFACE` | `#FFFFFF` | Cards, inputs, chart background |
| `INK` | `#1C1917` | Body text, numbers, filled outlook dots. Warm (stone) near-black: 16.0:1 on the canvas, 17.5:1 on white |
| `INK_2` | `#57534E` | Secondary text: section labels, small print, axis labels. Warm gray: 7.0:1 on the canvas, 7.6:1 on white |
| `HAIRLINE` | `#E6E3DC` | Borders, dividers, gridlines |
| `ACCENT` | `#0F4C5C` | Primary buttons, links, selection, the teal band |
| `MINT` | `#5DCAA5` | The primary button and note dots on the teal band only |
| `MINT_INK` | `#04342C` | Text on mint |
| Mint hover | `#7BD6B7` | Mint button on hover |
| `MUTED` | `#A8A29E` | Hollow outlook dots, "not separated" tiers, dashed Not-checked lines. 2.3:1 on the canvas: never for text |
| `PREMIUM_LINE` | `#948E89` | Fuel costs: the premium-gas line (3.2:1 on white) |
| `BAND_CARD` | `#165A6B` | Note cards on the teal band (a slightly lighter teal) |
| `BAND_LINE` | `rgba(255,255,255,0.28)` | Hairline borders on the teal band |
| Logo green | `#1D9E75` | The logo's dashes only. Never in the UI (fails contrast on white) |

**Neutrals are warm** (stone), to match the warm canvas: no cool, bluish grays anywhere. The ratios above are WCAG contrast, computed from the hex values.

**On the teal band:** text is `#FFFFFF`; secondary text uses white at 72–82% opacity
(`rgba(255,255,255,0.72)` to `0.82`); chip borders are white at 45%; contour lines are white
at 7%.

**Shortlist colors**, in fixed slot order (`SHORTLIST_COLORS`, also `chartCategoricalColors`):

| Slot | Value | Line style |
|---|---|---|
| 1 | `#0072B2` blue | solid |
| 2 | `#E69F00` orange | dashed |
| 3 | `#CC79A7` reddish purple | solid |
| 4 | `#56B4E9` sky blue | dashed |

Okabe-Ito, no red or green. Checked for color blindness (worst all-pairs CVD ΔE 8.5).
Orange and sky blue are under 3:1 on white, so their lines are dashed, and every car is also
named by a label. Colors follow the car's slot, never its rank.

**Tiers** are never red, amber or green: they are ink dots and a word.

## 3. Typography Rules

- **Font:** Inter 400 / 500 / 600 (Google Fonts), for body, headings and charts.
- **Mono:** JetBrains Mono 500, loaded by the theme's `codeFont` (`MONO` in
  `components.py`). Only for data labels: the drawing's note labels and the road's stops.
- **Base size:** 14px (`baseFontSize = 14`).
- **Every number** uses even-width digits: `font-variant-numeric: tabular-nums`
  (`.aa-num`, and built into the number styles below).

| Use | Size / weight | Class |
|---|---|---|
| Home slogan | 44 / 600, letter-spacing −0.02em, line-height 1.1 | `.aa-slogan` |
| Home statement (key part in `ACCENT`) | 32 / 600, line-height 1.25 (24 on phones) | `.aa-statement`, `.aa-key` |
| Page title, big numbers | 28 / 600, line-height 1.2 | `.aa-band-title`, `.aa-big`, `.aa-headline` |
| Answer sentence (the section's visual heading, `role="heading"`) | 22 / 600, line-height 1.3 | `.aa-answer` |
| Complaint counts on Compare | 20 / 600 | inline |
| Lede, value-column titles, group titles | 16 / 400 (lede) or 600 | `.aa-lede`, `.aa-value-title`, `.aa-group-title` |
| Car card name | 15 / 600 | `.aa-card-name` |
| Body, tables | 14 / 400 | `.aa-table` |
| Section label | 12 / 600, `INK_2`, letter-spacing 0.02em, Material icon 16px | `.aa-section` |
| Small print, provenance, footer | 12 / 400, `INK_2` | `.aa-small`, `.aa-prov`, `.aa-foot-line` |
| Drawing note label | Mono 10.5 / 500, uppercase, letter-spacing 0.08em | `.aa-note-label` |
| Drawing note value | 15 / 600 | `.aa-note-value` |
| Tile title / tile fact | 12 / 600 `INK_2` / 16 / 600 | `.aa-tile-title`, `.aa-tile-fact` |
| Road stops | Mono 11, `INK_2` | the cost race's top axis |

Streamlit heading sizes: 28 / 20 / 16 / 14 / 12 / 12px, all weight 600.

## 4. Component Stylings

**Buttons**
- **Primary** (`type="primary"`): Streamlit's button in `ACCENT` `#0F4C5C` with white text.
  At most one per screen ("Compare", "Compare N cars →", "Add to compare", an empty state's
  action).
- **Primary on the teal band** (keyed `mint_*`): background and border `#5DCAA5`, text
  `#04342C`, weight 600. Hover: `#7BD6B7`.
- **Secondary:** Streamlit's default (white, hairline border).
- **Tertiary:** the "Why?" popover and the (i) info buttons (`type="tertiary"`).
- **Icon buttons** (Profile, Remove on Compare cards) keep a text label for screen readers,
  hidden on screen (`.aa-sr`-style clip), and a tooltip.
- **Never a disabled button.** If an action can't run yet, say why ("Pick at least one car.").
- Button text is a short verb. No "please", no exclamation marks.

**Cards**
- **Compare car cards** (keyed `carcard_*`): `#FFFFFF`, 1px `#E6E3DC` border, a 4px top bar in
  the car's shortlist color, radius 6px, padding 12px 14px 8px.
- **Recall outlook card:** ten dots (14px circles, 4px apart; filled `INK`, hollow 1.5px
  `MUTED` ring; all `MUTED` when the make's tiers don't separate), the tier word at 16 / 600,
  then one sentence at 12px. `role="img"`, `aria-label="3 out of 10"`.
- **Empty state:** the AutoAtlas mark (40px), one sentence at 16px, an optional primary
  action, centered, max width 520px. No blue `st.info` boxes.

**Search bar** (keyed `searchbar_*`): one white row, radius 8px, padding 4px 4px 4px 12px,
gap 8px: a Material `search` icon (20px, `INK_2`), the car field (placeholder "Search a
car, e.g. 2021 RAV4", short enough for a phone) and the Compare button. Streamlit's multiselect has no icon
option, so the icon sits in the row.

**Note cards on the drawing:** `BAND_CARD` fill, 1px `BAND_LINE` border, radius 6px,
padding 6px 10px; a mono uppercase label ("FUEL", "RECALLS", "RECALL OUTLOOK") above the
value; joined to the car by a thin white leader line (60% opacity) ending in a mint dot.

**Tiles** (keyed `tile_*`, Home): white, 1px hairline border, radius 6px, padding 14px 16px.
A tile title, one fact, one real mini visual, one provenance line.

**Trust strip** (`.aa-trust`, Home): a 3-column hairline grid (1 column on phones), one
cell per source with what it provides and how fresh it is, each ending with a link: EPA →
Browse cars, NHTSA → About the data, EIA → Fuel costs. Every value is live. The safety
note stays in the footer only.

**Compare band** (keyed `band_compare`): the teal band, compact (24px top, 28px bottom
padding). "Compare" at 28/600 white on the left; on the right the **setting pills** (keyed
`chips_cmp`): outlined popovers for region, miles and gas ("Gas: no change"), plus a mint
"+ Add a car" popover (keyed `mint_cmpadd`) while there are fewer than 4 cars. Same session
keys (`region`, `miles`, `gas`) and link parameters as before.

**Scoreboard card** (keyed `carcard_*`, on the Compare band): white, 4px top bar in the car's
color, name, body type, trim; three rows under hairlines with mono uppercase labels
(`.aa-mono`, 10.5px): FUEL, 5 YEARS (26/600, trim range or yearly cost, or "No estimate");
RECALLS (18/600, or "Not checked"); RECALL OUTLOOK (ten 10px dots and the tier word; muted
with "· Not separated"). "Change trim", Profile and Remove at the bottom.

**Add-a-car card** (keyed `addcard_*`, Compare band): fills the next empty scoreboard slot
while there are fewer than 4 cars. Same size as the car cards (the container stretches to
the row), 1.5px dashed `BAND_LINE` border, radius 6px, "+ Add a car" in `MINT` 15/600. It
opens the same car search as the "+ Add a car" pill, which stays. On a phone, where the
cards stack, it is 120px tall.

**Section card** (keyed `sectioncard_*`, on Compare, the Car profile Overview, Fuel costs and
About the data; header from `section_card_header`): white, hairline border, radius 6px,
padding 18px 22px 16px, 48px apart; a mono label with icon (`.aa-card-label`, 11px), an (i)
popover where needed, the answer sentence, the visual, the provenance line.

**Answer sentence with its key part** (`answer_html`): key parts in `ACCENT` (`.aa-key`):
the fuel gap, each recall count, each report count, each tier word.

**Chips**
- **On the teal band** (keyed `chips_*`): transparent, white text, 1px white border at 45%,
  radius 999px. Hover: full white border. Popular comparisons show 3 short chips
  ("RAV4 vs CR-V") with the full names in the tooltip.
- **Shortlist tray:** one secondary button per car with a close icon (click removes it),
  then "Compare N cars →" as the screen's primary button.
- **Provenance label** (`.aa-prov`): 12px `INK_2`, 1px hairline border, radius 4px,
  padding 0 6px, white. "Not checked" uses a dashed border (`.aa-prov-none`).

**Inputs**
- Streamlit's text input, selectbox and multiselect on `#FFFFFF` with hairline borders.
  The search box has a search icon and a placeholder like "Try: 2021 Toyota RAV4".
- On the teal band the search box and the "Your driving" popover button stay white with
  dark text (keyed `onwhite_*`).
- Every value a control shows is formatted: "15,000 mi a year", "+$0.50 a gallon",
  "No change", never a raw 15000.

**Popovers**
- "Your driving" (Region, Miles per year) with a `:material/tune:` icon; "Change trim";
  "More filters (n)"; "Why?"; the (i) popover next to a section label.
- Popovers hold explanations and secondary settings, never the answer itself.

**Tables**
- `.aa-table`: 14px, tabular digits, cells padded 8px 12px, 1px hairline under each row.
  The header row is sticky, on `CANVAS`, weight 600, with a 1px `INK` line under it.
- Row labels in `INK_2`; numbers never wrap. Group rows get 32px of space above.
- Wide tables sit in a horizontally scrolling wrapper with a minimum width (the recall list
  700px, Fuel costs 560px), so numbers never break mid-digit.
- Browse cars uses `st.dataframe`: unknown values read "Not checked" / "No estimate" in
  `INK_2`, the Sort control keeps them last, and the car name itself links to its profile
  (`LinkColumn`, the name carried in the link's fragment, `PROFILE_LINK_TEXT`). Above the table,
  one white **filter band** (keyed `filterband_*`): search, make, year, body type and More
  filters on the left, Sort by and Order on the right, the car count under them.

**Charts** (Altair, theme `autoatlas`)
- Background `#FFFFFF`, Inter, no view border. Axis and legend labels 12px `INK_2`;
  gridlines, domain and ticks `HAIRLINE`; text marks 12px `INK`.
- No chart titles inside a section (the answer sentence is the title). Labels sit on the
  data, and every mark has a tooltip.
- **Cost race** (`components.cost_race_chart`, shared by Compare and Home): 2px lines per car
  (slots 2 and 4 dashed), end labels at Year 5 at least 14px apart, a gap bracket (its label
  hidden under 300px wide), a hover rule in `MUTED` with every car's total.
  - **Road variant** (`road=True`, Home, 190px tall): the x axis moves to the top and is drawn
    as a road: a 1px `INK_2` line with a hollow stop per year (white fill, 1.5px `INK`
    ring) labelled Buy, Year 1 … Year 5 in mono. Part of the chart, so the stops always line
    up with the years.
- **Gas sparkline** (Home): regular gas for the user's region, the last 12 months, a 1.5px
  `INK` line with a dot on this week, no axes, 56px tall.
- **Recall timeline:** one row per car (about 48px each), a dot per campaign (`size=80`,
  1px white ring, same-month dots offset), a 1.5px hairline rule; Not checked is a dashed
  `MUTED` line with "Not checked" written on it.
- **Fuel costs:** regular in `INK`, premium in `PREMIUM_LINE`; your region solid, the U.S.
  average dashed. No legend: end labels name every line. On a phone the end labels are
  hidden, so a one-line key (`.aa-phone-only`) under the chart names them instead.
- Hover: only the two band button styles above change color; everything else uses
  Streamlit's own hover.
- Focus: Streamlit's focus ring, drawn in the theme's `primaryColor` `#0F4C5C`. We never
  remove or restyle outlines.

## 5. Layout Principles

**Compare**, top to bottom: the compact band (title, setting pills, scoreboard cards); the
section cards Cost to drive (road race, "Show details"), Recall history, Owner complaints,
Recall outlook; Export. Outlook cards keep one order (dots, tier word, sentence, "Why?", then
the make note in small muted text), so the dots and the "Why?" buttons line up.

**Car profile**, top to bottom: the teal band (name, body type, Add to compare, driving
settings, the SUV drawing with note cards); the tabs, 48px below the band. The Overview tab
uses Compare's section cards and sentences in Compare's order: Cost to drive (5-year cost,
yearly range across trims, provenance), Recall history, Owner complaints (12-month count, the
part named most, the trend), Recall outlook.

**Home**, top to bottom: the teal band (slogan, search bar, chips, the drawing with live
note cards); the statement about two cars and the road race, with "Open this comparison →"
as a secondary button under the chart, aligned left; three tiles (recall timeline for the
two cars, the RAV4's ten-dot outlook, the gas sparkline); the trust strip; the footer.
48px between each of these, the section rhythm (measured on screen: spacers are 14px less, because
Streamlit puts a 14px gap between elements; the footer's 34px margin makes 48px the same way). The page ends 2rem under the footer
(`paddingBottom`). The link to Compare keeps the two cars in Home's order, so each keeps
its color (slot 1 the X3, blue; slot 2 the RAV4, orange).

- Top navigation, no sidebar (`st.navigation(position="top")`), logo at `size="large"`.
- Content column: max width 1180px, centered (keyed `.st-key-page`, `.st-key-footer`).
- 48px between sections, with a hairline above each section label (12px padding under it).
- The teal band runs edge to edge (`100vw`), padding 40px top and 32px bottom, right under
  the navigation (`paddingTop = "1rem"`).
- Compare: one column per car (2–4), in shortlist order, the same slot in every section.
- The most important thing is the largest (on Compare, the 5-year fuel cost difference).
- Rows that are the same for every car are hidden by default ("Show details").
- Every group of numbers ends with one provenance line: Observed (EPA, NHTSA, EIA),
  Estimated (our fuel math) or Model (Recall outlook), with its date.
- Footer on every page: two 12px lines with the data dates and the safety note.

## 6. Depth & Elevation

- **Flat.** No drop shadows, no blur, no elevation levels. Surfaces are separated by
  hairlines (`#E6E3DC`) and by white cards on the warm canvas.
- The only "raised" signals are the 4px color bar on Compare cards and the sticky table
  header (same canvas color, 1px ink line).
- Radii: Streamlit `baseRadius = "small"`; cards 6px; provenance labels 4px; chips 999px;
  table swatches 2px; dots 50%.

## 7. Do's and Don'ts

**Do**
- Use the tokens above; add a token before adding a new color.
- Put one primary button on a screen.
- Write every sentence about AutoAtlas: a number, a fact or an action ("Over 5 years, the
  2021 BMW X3 costs about $8,700 more to fuel than the 2021 Honda CR-V.").
- Compute any number or finding a sentence states from the data. Never type it.
- Show natural frequencies with ten dots ("about 3 in 10"), not percentages or "Low".
- Give every color a second signal: a label, a dash pattern, a word or a dot count.
- Show unknowns as "Not checked" or "No estimate".
- Name every car a sentence is about, in shortlist order ("The 2021 Toyota RAV4 falls in
  between", not "The others fall in between").
- Keep definitions out of the line: "Falling over the last 6 months", defined in the (i) popover.
- Round for reading: gaps to the nearest $100 with "about", totals to the nearest $10.
- Keep the same name for the same thing: always "Recall outlook", never "forecast" or
  "prediction".
- Use sentence case everywhere: titles, labels, buttons.
- Always write units: "$1,802 a year", "15,000 mi a year", "$3.64 a gallon".

**Don't**
- No gradients, glow, glassmorphism, neon or emoji.
- No drop shadows or animated counters.
- No bold in the middle of sentences. Bold is for a lead-in at most.
- No buzzwords: seamless, powerful, unlock, insights, delve.
- No "not X but Y" sentences. Say what is true.
- No groups of three by default. List as many items as there are.
- Don't use color as the only signal.
- Never show "Not checked" as 0.
- No red or green for cars or tiers; never the word "risk" on screen; never "best",
  "winner", "recommended" or "the cheaper car".
- No blue `st.info` boxes, and no disabled buttons.
- Don't redraw, stretch or recolor the logo.

## 8. Responsive Behavior

- Checked at 1440px (desktop) and 390px (phone) on every page.
- Under 640px the annotated drawing switches to a plain drawing with the notes in a
  two-column grid below it (`.aa-car` media query).
- The Fuel costs chart drops its end labels and right margin when the chart is under 600px
  wide (Vega `containerSize()`), so the plot isn't crushed; the legend and tooltips remain.
- Wide tables scroll sideways inside their wrapper; the page itself never scrolls sideways.
- Streamlit columns stack on narrow screens; Compare cards keep their slot order.

## 9. Streamlit constraints

What Streamlit 1.67 allows, learned while building:

- **`st.html` strips SVG.** Its sanitizer removes `<svg>` elements, so drawings are SVG
  images (data URIs) with real HTML text on top (`annotated_car_html`), and the contour
  lines are a CSS background image.
- **The only Streamlit classes we target are keyed containers**, `.st-key-*`
  (`st-key-page`, `band_*`, `mint_*`, `chips_*`, `onwhite_*`, `carcard_*`, `sechead_*`,
  `profile_btn__*`, `remove__*`). Everything else is our own `aa-` classes. Never style
  Streamlit's internal class names; they change between versions.
- **Formatted sliders use `st.select_slider`.** `st.slider` can't add thousands
  separators, so miles and gas changes are select sliders over fixed steps with a
  `format_func` (1,000-mile and $0.25 steps).
- **Anything with JavaScript goes in `components.html`.** `st.html` doesn't run scripts.
  The dashboard currently has no JavaScript components.
- **SVG clip paths and masks work inside the data-URI image**, so the drawing's contour
  shading is clipped to the body and kept off the windows.
- **A config typo drops the whole theme:** a duplicated key makes `.streamlit/config.toml`
  invalid TOML, and Streamlit then silently falls back to its default (dark) look.
- **Animations respect `prefers-reduced-motion`.** The drawing's lines draw on once
  (`stroke-dashoffset`, 1.2s) and the notes fade in (0.5s); with reduced motion both appear
  at once.
- Charts drawn in a hidden tab come out zero-width, so Car profile draws only the open tab.
- Header sorting in `st.dataframe` puts unknowns first, so Browse cars has its own Sort
  control and turns header sorting off.
