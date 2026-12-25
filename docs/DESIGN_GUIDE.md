Wealth Tracker · Design guide · Version 1.0

# A household ledger, set carefully

Wealth Tracker shows a family's money the way a careful accounts book does. Figures are set in serif numerals, lined up in columns, and separated by rules. Colour is ink, not decoration.

## Principles

### Figures first

Money is set in Newsreader with tabular numerals and aligned right, so columns can be read down.

### Rules, not boxes

Structure comes from hairlines and double rules under totals. No cards, no shadows.

### Colour means something

Credit green for gains. Debit vermilion for money owed or lost. Indigo for action and focus.

### Plain words

Sentence case. Actions say what they do. No all-caps labels and no decorative punctuation.

## Colour

Seven tokens. Text pairs are checked against the paper background, #F8F5EE. Contrast values are approximate.

| Swatch | Token | Hex | Use | Contrast |
| --- | --- | --- | --- | --- |
|  | Paper | #F8F5EE | Page background | - |
|  | Paper deep | #EEE8DA | Tag fill, current row | - |
|  | Rule | #D9D2C2 | Hairlines and track lines only. Never text. | decorative |
|  | Ink | #1C2236 | Body text, neutral figures, primary rules | 14.4:1 |
|  | Muted | #626878 | Labels, meta text, dates | 5.1:1 |
|  | Indigo | #2E3F7C | Buttons, focus ring, active tab, progress fill | 10.3:1 |
|  | Credit | #2F6B4F | Gains and positive change | 5.8:1 |
|  | Debit | #B5402F | Liabilities, losses, amounts owed | 5.1:1 |
|  | Gold | #B38A3A | Agent marker dot only. Never carries text. | 2.9:1, not for text |

Rules for colour: no more than one meaning per colour. Never place credit and debit side by side in one figure. Never use indigo for a figure that is not an action or a state.

## Type

**Newsreader** (400, 500) sets figures, headings and the net worth. **IBM Plex Sans** (400, 500, 600) sets text, labels, controls and dates. Two families, clearly different in character.

| Role | Face | Size / line | Example |
| --- | --- | --- | --- |
| Hero figure | Newsreader 400 | 120 / 1.0 | ₹1,01,88,573 |
| Large figure | Newsreader 400 | 44 / 1.1 | 78.9% |
| Heading | Newsreader 400 | 32 / 1.2 | Balance sheet |
| Medium figure | Newsreader 400 | 28 / 1.2 | ₹1,99,97,922 |
| Lede | Plex Sans 400 | 17 / 1.5 | Up ₹4,29,919 since last month |
| Body and rows | Plex Sans 400 and 500 | 15 / 1.5 | Business, valued at ₹1,14,40,000 |
| Meta and dates | Plex Sans 400 | 13 to 14 / 1.4 | 25/12/2026, Asia/Kolkata |

Every figure uses tabular numerals and is right-aligned in its column. Body text runs no wider than 68 characters.

## Space, grid and lines

Spacing follows a 4 px base: 4, 8, 12, 16, 24, 32, 48, 64, 88. Sections are separated by 88 px. A row has 14 to 16 px of padding.

Desktop uses a 12-column grid at 1280 px, with 24 px gutters and 56 px margins. Tablet uses 8 columns and mobile uses 4, with 20 px margins.

Hairline row, 1 px rule ₹1,14,40,000

Total, 3 px double rule ₹1,99,97,922

Corners are square in ledgers. Buttons and tags use a 6 px radius. Shadows are not used.

## Components

### Tabs

Text tabs. The active tab is ink with an indigo underline. Used for status, range and owner.

### Ledger row

Name on the left, figures right-aligned, optional meter. The row is the basic unit of every list.

Business

₹1,14,40,000

Loans, 8 active ₹98,09,349

### Figures and change

A figure in ink. Change beside it is credit or debit, always with its sign or a word.

78.9%

of take-home pay goes to EMI

Up ₹4,29,919, or 4.4%, since last month

### Tags and agent marker

Tags state a condition. The agent marker is a gold dot beside plain ink text.

Collateral 302.3 g Due in 9 days Claude, agent

### Buttons and links

One primary button per screen. Other actions are quiet buttons or underlined links.

[See loans](#)

### Progress

A 2 px line in rule colour, filled in indigo. It shows share or progress only, never a gain or loss.

### Chart

A single ink line on hairline gridlines, with an indigo end point. No fill, no legend box.

### Focus

Every control shows a 2 px indigo ring, offset by 3 px. Focus is never removed.

## Words

- Sentence case throughout: "Update value", "Net worth on 25/12/2026".
- Actions name what happens: "Record payment", not "Submit". The same name carries through to the confirmation.
- Dates are DD/MM/YYYY, with Asia/Kolkata shown once per screen. Amounts use Indian grouping, ₹1,01,88,573, and compact forms on dense screens, ₹1.14 Cr.
- Separate facts with a line break or a column, not with a middle dot. No arrows in labels.
- Placeholders in brackets, such as \[AMOUNT\], mark data that is not yet known. They are never filled with invented figures.

## Motion

The screen does not animate on load. Motion appears only in response to a person's action, such as a tab changing or a row expanding, and lasts 120 ms or less. Reduced motion turns it off.

## Do and do not

- Do set every money figure with tabular numerals, right-aligned.
- Do not wrap content in cards, add shadows, or use gradients.
- Do not use gold, rule or muted grey for text that must be read.
- Do not use more than one primary button on a screen.
- Do not number sections or add eyebrow labels above headings.