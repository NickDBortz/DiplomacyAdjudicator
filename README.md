# Diplomacy Adjudicator

A Python implementation of Diplomacy's map, orders, and turn adjudication, with a browser front end for singleplayer and online multiplayer games. The included map is the classic Europe map.

> **Disclaimer:** *Diplomacy* is a registered trademark of its rights holder (currently Hasbro, Inc., through its Avalon Hill brand). This project is not affiliated with, endorsed by, or sponsored by the trademark holder. The included classic map and the rules implemented here are based on the original board game and are provided **for personal, non-commercial development and testing purposes only**. If you want to play Diplomacy, please support the official game.

## Project layout

| Path | Contents |
| --- | --- |
| `server/game/` | The rules engine: map loading, order parsing, adjudication, and game state. |
| `server/app.py` | FastAPI backend that runs singleplayer games, multiplayer lobbies, and live games over WebSockets. |
| `server/main_cli.py` | Command-line version of the game with an OpenCV map window. |
| `server/data/maps/` | Map JSON files used by the server. |
| `server/tests/` | Pytest suite for orders and adjudication. |
| `docs/` | Static web front end (published to GitHub Pages). |
| `docs/data/` | Map JSON files the browser uses to draw the map. |
| `tools/` | Scripts used to build the map JSON from reference images. |

## Playing in the browser

The front end in `docs/` is published to GitHub Pages and talks to the backend hosted on Render. The main menu offers:

- **Singleplayer**: one browser plays every power. Choose a variant under **Variant for New Game**, then click **New Game** to apply it. For Escalation, also choose the number of players (2-6); the browser controls each numbered player in turn. Choose a power, enter its orders, switch to the next power, and resolve when all orders are in. Neutral powers and pending coin-flip powers cannot be selected.
- **Multiplayer**: host or join a game where each player controls one power.

Use the sidebar's **Help** tab for a rules overview; submit orders from the main view or the **Game** tab.
In the Game tab, filter available orders by unit or build location and order type, then select and submit an order. Available orders refresh as the game changes; an order can still fail when adjudicated because orders resolve simultaneously.
In singleplayer and multiplayer, click or tap one of your units or its territory during Spring or Fall to open its order menu. During adjustments, click a unit or build location; choose an army or fleet and coast in the main view when multiple builds are available. During retreats, click the dislodged unit's territory. Select highlighted destinations or units to complete the order; when a fleet can reach multiple coasts, choose one in the main view. For support, selecting a unit chooses support hold when available; select a highlighted destination instead to support a move. If other orders match (for example, a move via convoy), choose the intended order from the dropdown. Use **Clear selection** to start over, then review and submit the order from the main view or sidebar.
The map outlines the selected unit or location in blue and related units and destinations in gold. Choosing an order narrows the preview; submitting it or using **Clear selection** removes the highlights. A dashed marker indicates a dislodged unit being previewed.

The free Render instance sleeps when idle, so the first request after a break can take around 30 seconds.

### Multiplayer

1. **Host a game.** Pick a player name, a lobby name, and an optional password. The password is hashed with a salt on the server; the connection itself is protected by HTTPS/WSS.
2. **Join a game.** Other players choose the lobby from the list (a lock icon marks password-protected lobbies) and enter a name.
3. **Lobby.** Each player picks a Great Power or chooses to spectate. The host picks the map and can load a save file from an earlier game. The host starts the game once everyone has chosen; powers nobody picked start vacant.
4. **Playing.** Players submit orders for their own power; other players' orders stay hidden. The host clicks **Render Orders** to show everyone's orders, then **Resolve Orders** to adjudicate. After each resolution the host's browser downloads a save file. Games live only in the server's memory, so keep the latest save to restart a game if the server restarts.

During Escalation's initial unit placement, the phase banner above the map names whose turn it is to place an army or fleet. It updates after each placement and is visible to players and spectators.

Every player gets a secret token when they join. The server checks it on every connection, so players can act only for themselves and only the host can use host controls.

The server rejects player and lobby names that contain obscene words ([server/name_filter.py](server/name_filter.py)). It is a basic filter: whole words are checked against the [better-profanity](https://github.com/snguyenthanh/better_profanity) word list, and a few strong words are caught anywhere in a name. Common leetspeak and accents are normalised first. Edit the `ALLOWED` list in that file to stop a harmless word being blocked.

### Chat

The **Chat** button at the bottom-left of the lobby and game pages opens a chat panel that can be collapsed again.

- **Lobby / Everyone** is visible to everyone in the lobby, and it carries over into the game.
- **Private messages** are available during a game between two players who control powers. Pick a player from **Private message…** to start one; only the two of you can see it. Spectators can't send or receive private messages.
- While the panel is collapsed or showing another conversation, new messages show a short pop-up, an unread count on the Chat button and tabs, and a count in the page title.
- Messages are limited to 500 characters, with at most 5 every 5 seconds per player. The server keeps the last 200 messages of each conversation in memory; history is not part of save files. A player's private conversations are deleted when they leave or are kicked.

### Host controls

In a multiplayer game, open or close **Host Controls** using its sidebar header.

- **Kick** removes a player. During a game their power becomes vacant.
- **Make host** hands the host role to another connected player. During a game the new host must control a power.
- **Open Game to New Players** lists a running game on the join page. Anyone who asks to join waits until the host admits them as a spectator, gives them a vacant power, or rejects them. A request expires if it isn't answered within 3 minutes.
- **Fill a Vacant Power** gives a vacant power to a spectator.

### Disconnects and leaving

- If a player's connection drops, the page reconnects automatically and the player keeps their seat. Other players see them marked as disconnected.
- A player who closes the tab can return with **Rejoin** on the main menu. The seat is kept until the player leaves or the host kicks them.
- If the host is disconnected for 60 seconds, the host role passes to a connected player who controls a power. The new host can hand it back with **Make host**.
- Opening the same seat in another tab moves the connection to the new tab.
- A game nobody is connected to is closed after 2 hours.

A power with no player is **vacant**. Its units hold, a dislodged unit is disbanded, and if it must remove units, the ones furthest from home are removed. Vacant powers do not vote on draws.

## How the game works

Diplomacy is a strategy game in which powers compete to control supply centers. Armies move over land, fleets move over water and coastal territories, and fleets can convoy armies across connected seas. A unit can hold, move, support another unit, or take part in a convoy. A successful move into a supply center changes its owner. The first player to control the map's `win_count` supply centers across their assigned powers wins.

The game cycles through Spring and Fall movement, retreat, and adjustment phases; phases with nothing to resolve are skipped. Orders are entered separately but resolve simultaneously.

- In retreat phases, order a move for each dislodged unit that should retreat. A unit without a valid retreat order is disbanded.
- In Adjustment, build or remove units to match the number of supply centers you own. New units can only be built in an empty home supply center that you still control.

Maps define players and territory ownership but not starting units. The classic map begins in Adjustment, so players build their starting units at their home supply centers before the first movement phase.

For variants with `coin_flip` powers, each listed power starts without units and is independently assigned to a random player controlling a power after the first Fall and any retreats, before the next adjustment. This follows the variant's starting year (1914 for the two-player variant), not a fixed calendar year. Spectators and vacant seats are not eligible; disconnected players retain their seats and remain eligible. In singleplayer, assignment extends one of the variant's power groups, and the newly assigned power becomes selectable.

The eight-player variant adds the Ottoman Empire and assigns it Rumania, Bulgaria, Serbia, Albania, and Greece. Its supply centers are home centers where it can build.

**Draws:** any power can vote to draw. The game ends in a draw once every power that still has supply centers and is controlled by a player has voted. In singleplayer that means every power with supply centers. A player who leaves takes their vote with them.

### Order format

Enter one order per unit. Unit tokens are `A` (army) and `F` (fleet); territory abbreviations are shown on the map.

| Order | Example |
| --- | --- |
| Hold | `A PAR H` |
| Move | `A PAR - BUR`, `F MAO - SPA(nc)`, or `F MAO - SPA(sc)` |
| Support a move or hold | `A MAR S A PAR - BUR` or `A MAR S A PAR H` |
| Convoy an army | `F NTH C A LON - BEL` |
| Build an army or fleet | `Build A PAR` or `Build F STP(nc)` |
| Remove a unit | `Remove A PAR` |

When a fleet moves, retreats, or builds in a territory with multiple coasts, specify the destination coast with `(nc)` or `(sc)` where needed. Do not add a coast suffix to the starting territory. Order input is case-insensitive. During a retreat, use the normal move form, such as `A PAR - BUR`.

## Running locally

Use Python 3. All commands below start from the repository root.

### Backend

```bash
cd server
python -m pip install -r requirements.txt
python -m uvicorn app:app --port 8001
```

The `ALLOWED_ORIGINS` environment variable sets the allowed CORS origins (comma-separated); it defaults to `*`.

### Front end

In a second terminal:

```bash
python -m http.server 8000 --directory docs
```

Open http://localhost:8000. When the page is served from `localhost`, it uses the backend at `http://localhost:8001`. To use a different backend, add `?api=<url>` to the page URL or set `localStorage.diplomacyApi`.

On the singleplayer page, the browser console also exposes `diplomacy.order("Build A PAR", "France")`, `diplomacy.resolve()`, `diplomacy.state`, and `diplomacy.help()`.

### Command-line version

The original command-line game draws the map in an OpenCV window, so it needs a desktop session:

```bash
cd server
python -m pip install -r requirements-cli.txt
python main_cli.py
```

1. At the `Name of Great Power` prompt, enter a power name.
2. Enter that power's orders one at a time. Invalid orders are reported.
3. Enter `q` to finish that power's orders. Enter `q` at the power prompt when every power is done, then press Enter to resolve.
4. Enter `draw` instead of an order to vote for a draw for that power.

## Tests

```bash
cd server
python -m pytest
```

Run the frontend tests from the repository root with Node.js:

```bash
node --test
```

The variant regression matrix discovers every shipped variant JSON and exercises both the singleplayer HTTP API and multiplayer lobby/game handlers. It covers starting ownership and builds, neutral powers, grouped victories and exact win thresholds, movement and the first yearly cycle, coin-flip assignment, draw voting, and save/restore. Escalation runs at every supported player count (2-6), including placement turn enforcement and home-center selection. Frontend tests cover selecting every variant and refreshing the playable powers.

The `Run Tests` workflow runs both suites on every push. These automated scenarios complement the detailed adjudication tests; they are not an exhaustive proof of every possible game position or a substitute for browser playtesting.

## Deployment

- **Front end:** the `Deploy Pages` workflow publishes `docs/` to GitHub Pages on every push to `main`. Set the Pages source to "GitHub Actions".
- **Backend:** `render.yaml` deploys `server/` to Render with `uvicorn app:app`. Set `ALLOWED_ORIGINS` to the Pages origin.

## Building a custom map

Open `tools/map_builder.html` in a browser. The editor runs locally; it does not upload the image or map. Select a reference image, add powers (colors are suggested and can be changed), and create and name provinces. Select each province and:

1. Trace its outline by clicking points and choosing **Finish polygon**, or use **Detect light region** to click inside an area bounded by dark lines. Detected regions are added immediately and do not need **Finish polygon**. Adjust the brightness threshold if necessary. Check the detected outline: gaps in borders can join regions, and detection keeps only the outer boundary. Use additional polygons for islands. Choose **Move polygon vertex** to drag an existing vertex; shared vertices move for every polygon that uses them.
2. Set its abbreviation, owner, land/water classification, and supply-center status, then apply the details. The editor displays province names at the center of each largest polygon to help identify neighbors. Use the **Label size** slider to adjust these editor-only labels; it does not change the game or exported map. Search the adjacency list by name or abbreviation, select adjacent provinces and, for a two-coast land province, assign the appropriate neighbors to its north coast, south coast, or both. Adjacencies are reciprocal.
3. Use the click-action menu to place the label, army, fleet/coast, and supply-center markers as applicable. Alternatively, use **Set label position to province center** for the selected province; this explicitly saves the same location used by the editor's name overlay. Preview labels alone do not change saved positions. A two-coast province also needs a south-coast fleet position. These positions are drawing locations, not starting units.

Set the win count and water color, then **Validate and download map**. Save the downloaded JSON as both `server/data/maps/new_map/new_map.json` and `docs/data/maps/new_map/new_map.json` (replace `new_map` consistently with your map ID). Add `server/data/maps/new_map/variants/standard_variant.json` containing `{}` so the lobby can start a standard game on the map. The image is only a tracing reference and is not required by the game. Use **Download draft** to save incomplete work; import that JSON and reselect the same-sized reference image to resume. Existing map JSON can also be imported for editing. The editor replaces the former separate JSON, polygon, and position scripts.

## Custom map format

Maps use matching nested paths: `server/data/maps/<map_id>/<map_id>.json` for rules and `docs/data/maps/<map_id>/<map_id>.json` for drawing. Keep these JSON files identical. Variants live only in `server/data/maps/<map_id>/variants/`; include `standard_variant.json` containing `{}` for the standard rules. The host can then pick the map in the lobby. The default map is `classic_map/classic_map.json` within each maps directory. A map has these top-level fields:

| Field | Meaning |
| --- | --- |
| `players` | Array of powers. Each item requires a `name` and a six-digit hex `color` such as `#A87E9F`. |
| `win_count` | Number of supply centers needed to win. |
| `water_color` | Hex color used for water. |
| `width`, `height` | Map image dimensions in pixels. |
| `vertices` | Array of `[x, y]` coordinate pairs. |
| `territories` | Array of territory definitions described below. |

Each territory requires `name`, `abbr`, `owner`, `land`, `supply_center`, `adjacents`, `north_coast`, and `south_coast`.

- `owner` is a player name from `players`, or `""` if unowned.
- `land` and `supply_center` are booleans.
- `adjacents` lists neighboring territory names. Adjacency is made reciprocal when the map loads.
- For a land territory with two coasts, `north_coast` and `south_coast` list the neighbors reachable from each coast. Use empty lists when a territory has no coast-specific neighbors.

Drawing the map also needs layout data on each territory:

- `polygons`: arrays of polygons, each a list of indices into the top-level `vertices` array.
- `label_pos`: `[x, y]` position for the territory abbreviation.
- `fleet_pos` for water territories.
- `army_pos` and `coast_pos` for land territories; `south_coast_pos` is also used for fleets on a south coast.
- `supply_center_pos` for land supply centers.

All positions are pixel coordinates within `width` by `height`. `var_name` appears in the included JSON but is not used. See `server/data/maps/classic_map/classic_map.json` for a full example.

### Variants

Place variant JSON files in the map's `variants` directory on the server. The browser only needs the map JSON; the server sends variant powers, colors, and current ownership as game state.

`add_power` is an array of power definitions with `name` and `color` (and optional `var_name`). `modify_ownership` is an array of objects with `territory_name` and `new_owner`, where the owner is a map or added power's name, or `""` to make the territory unowned. Ownership changes also set home ownership, so reassigned supply centers become build locations for the new owner. See `server/data/maps/classic_map/variants/8_players_variant.json` for an example.

To run the command-line game with a custom map, from `server/`:

```bash
python -c "from game.game import Game; Game(json_file='data/maps/my_map/my_map.json').do_gameplay_loop()"
```
