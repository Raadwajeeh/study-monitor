# Study Monitor design

Dashboard style derived from the RAOZA admin: warm cream ground, white cards
without borders or shadows, one burgundy surface per screen, pill-shaped
controls. The RAOZA name and logo are not used. The binding values are in
`app/ui/themes/theme.py`; this file explains their roles.

## Colours

| Role | Light | Dark |
|---|---|---|
| Ground | `#F5F1EB` | `#1A0E12` |
| Card, sidebar | `#FFFFFF` | `#26161C` (sidebar `#1F1217`) |
| Quiet surface | `#FAF6F1` | `#301D24` |
| Border of buttons and cards | `#E0D6CC` | `#4A343D` |
| Border of input fields (3:1 against the ground) | `#8F8084` | `#947C84` |
| Track, divider, neutral pill | `#EDE5DE` | `#3D2830` |
| Text / muted text | `#1B1114` / `#665A5E` | `#F8EFE8` / `#C4B0B5` |
| Primary / hover / text on it | `#330313` / `#602032` / `#FFFFFF` | `#D1AF6F` / `#E2C78F` / `#1A0E12` |
| Gold (avatar, hero progress, focus ring on burgundy) | `#D1AF6F` | `#D1AF6F` |
| Bars of other days, tile icons | `#B07287` | `#B07287` |
| Hero gradient, top-left to bottom-right | `#702440` to `#330313` at 85% | `#702440` to `#3D0819` at 85% |
| Hero text / muted hero text | `#FFF9F0` / `#E6CFD2` | same |
| Good: ground / text | `#DCFCE7` / `#14532D` | `#15351F` / `#86EFAC` |
| Info: ground / text | `#E0F2FE` / `#0C4A6E` | `#12323F` / `#7DD3FC` |
| Warning: ground / text | `#FEF3C7` / `#78350F` | `#42300C` / `#FCD34D` |
| Problem: ground / text | `#FEE2E2` / `#7F1D1D` | `#4C1A1D` / `#FCA5A5` |

Activities keep one colour everywhere, in this order: writing, reading,
computer, phone, looking away. Light: `#A33A63 #B8862B #1F7FB0 #D2562C #6A55B8`.
Dark: `#CF6590 #B98A32 #2E93C9 #D9673F #8C78D8`. Both sets pass a check for
colour-blind separation and for 3:1 contrast against the card. Anything else is
drawn in the muted text colour. A colour never stands alone: every bar has a
name and a value, every pill has an icon or a word.

## Type

Plus Jakarta Sans for Latin, IBM Plex Sans Arabic for Arabic (first in Arabic,
also for digits). Weights 400, 500, 600 and 700; files and licences are in
`assets/fonts`. Western digits in every language.

| Use | Size / weight |
|---|---|
| Timer in a session | 60 / 700 |
| Hero figure | 46 / 700 |
| Page title, tile figure | 25 / 700 |
| Session status | 21 / 700 |
| Section title | 16 / 600 |
| Body, buttons | 14 / 400, 600 |
| Muted text, pills | 13 / 400, 600 |
| Chart captions | 12 |

## Layout and components

- Sidebar 248 px on the reading start: brand, three captioned groups (study,
  results, manage), account block with avatar and theme switch at the bottom.
  On a phone: a bottom bar with dashboard, session, calendar and reports, and a
  menu for the rest.
- Page margin 28, gap between cards 16, card padding 22/18, card radius 20,
  hero radius 24, inputs radius 12, preview radius 14. Buttons and pills are
  fully rounded; the smallest button is 36 high, on a phone 48.
- Hero: today's task with status pill, remaining time, progress line and the
  start button (cream with burgundy text). Only one per screen.
- Tile: icon and name, figure, one line that compares or explains.
- Day bars: the track is the goal of that day, the fill the counted time; today
  uses the primary colour. A rest day shows a cup.
- Pill: tinted ground, icon, short text. Status of a day: check, timer, cross,
  clock or cup.
- Segmented control for few exclusive choices, such as a period or sensitivity.
- Session: status card in the tone of the message, camera preview with up to
  three chips (head, activity, phone; otherwise visible or not), burgundy timer card with pause
  and end.
- Icons: Lucide (ISC licence), stroke 2, 18 to 20 px, in the colour of the text
  next to them. No emoji.
- Right-to-left mirrors layout, progress and day bars. Clock time in a session
  timeline runs left to right everywhere.
- Keyboard focus is a 2 px ring in the primary colour. On burgundy it is gold or the
  colour of the text, because gold on a light ground has a contrast below 3:1.
