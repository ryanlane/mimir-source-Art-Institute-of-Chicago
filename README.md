# mimir-source-Art-Institute-of-Chicago

A Mimir source plugin that serves artwork images from the [Art Institute of Chicago's public collection API](https://api.artic.edu/docs/). No API key required.

## Features

- **No API key** — the AIC API is fully public
- **Multiple gallery types:**
  - **Highlights** — the museum's boosted/featured artworks (`is_boosted`)
  - **Department** — filter by any of the AIC's 16 curatorial departments (Painting and Sculpture of Europe, Arts of Asia, Arts of the Americas, etc.)
  - **Search** — keyword search across the full collection
- **Flexible filters** — public domain, date range, medium
- **Multiple galleries** — create as many sub-channels as you want, each with different settings
- **Image quality** — large IIIF render (1686px) or a smaller web thumbnail (400px)
- **Fit modes** — letterbox, crop, or stretch to display resolution
- **Baked-in details overlay** — optionally draw title/artist/date/etc. directly onto the artwork image (any corner/edge, wrapped to fit — nothing is truncated), with adjustable text size and font family, for setups with no paired details display
- **Metadata response header** — optionally expose the same artwork details as an `X-Artwork-Metadata` header on `/request-image`, forwarded by Mimir's core render pipeline as the `metadata` field on the `display_image` MQTT command so display clients can render their own overlay

## Default Galleries

Three galleries are pre-configured:

| Gallery | Type | Description |
|---------|------|-------------|
| AIC Highlights | Highlights | The museum's boosted/featured artworks |
| Impressionism | Search | Keyword search for impressionism |
| Arts of Greece, Rome, and Byzantium | Department | Ancient Mediterranean department (`PC-4`) |

## Gallery Configuration Options

| Setting | Description |
|---------|-------------|
| Type | `highlights`, `department`, or `search` |
| Department | AIC department ID, e.g. `PC-10` (shown in the manager UI) |
| Keyword | Search term for the `search` type |
| Public domain | Filter to public-domain images (recommended; default on) |
| Date range | Filter by the artwork's creation year range |
| Medium | Filter by material/technique (e.g. "Oil on canvas") |

## Plugin Settings

| Setting | Default | Description |
|---------|---------|-------------|
| Fit Mode | letterbox | How to fit artwork to display: letterbox / crop / stretch |
| Image Quality | primary | `primary` = large IIIF render (1686px), `small` = thumbnail (400px, faster) |
| Max Artworks / Gallery | 200 | How many artwork details to pre-cache per gallery |
| Refresh Interval | 168h (weekly) | How often to rebuild the artwork cache |
| Bake Details onto Image | off | Draws a details panel directly onto the artwork image |
| Overlay Position | bottom_left | `top_left` / `top_right` / `bottom_left` / `bottom_right` / `top_center` / `bottom_center` |
| Overlay Fields | title, artist | Any of: `title`, `artist`, `date`, `medium`, `department`, `origin` — the same fields the paired "details" display uses |
| Overlay Text Size | medium | `small` / `medium` / `large` / `x_large` — relative size of the baked-in overlay text |
| Overlay Font | sans | `sans` / `serif` / `mono` — typeface for the baked-in overlay text |
| Include Metadata in Response Header | off | Attaches title/artist/date/etc. as a base64-encoded JSON `X-Artwork-Metadata` header on `/request-image`, and as the `metadata` object on the display client's MQTT `display_image` command |

The baked-in overlay always wraps text to fit the panel width — every configured
field is shown in full across as many lines as it needs, never truncated or
cut off with an ellipsis.

### Field mapping vs. the AIC API

This plugin's `origin` field maps to AIC's `place_of_origin` — the closest
analogue to "culture" in other museum-collection plugins. `department` maps to
AIC's `department_title` (a real curatorial department name, not a numeric ID
like some other collection APIs).

### About the metadata header

`X-Artwork-Metadata` is set at the plugin's HTTP boundary and read by Mimir's
core render pipeline (`scene_refresh_service` → the MQTT publisher), which
forwards it as the `metadata` field on the `display_image` MQTT command sent
to display clients. Electron and Windows native displays render it as a
client-side overlay in addition to (or instead of) this plugin's baked-in
image overlay.

### About the AIC API

Unlike some museum collection APIs that require a per-object detail fetch after
an initial ID-list search, AIC's `/artworks/search` endpoint returns full
artwork records (title, artist, image ID, etc.) directly when a `fields` list
is supplied — so building a gallery's cached artwork list only takes a handful
of paginated search calls, not one-list-call-plus-N-detail-calls.

Anonymous callers are rate-limited to 60 requests/minute per IP; this plugin's
fetch cadence stays well under that.

## API

- `GET /manifest` — channel manifest and capabilities
- `GET /subchannels` — list configured galleries
- `POST /request-image` — get a random artwork as raw image bytes
- `GET /settings`, `PUT /settings` — channel settings
- `GET /status` — cache and gallery status
- `POST /refresh` — trigger artwork cache refresh
- `POST /galleries`, `PUT /galleries/{id}`, `DELETE /galleries/{id}` — gallery CRUD
- `GET /departments` — list AIC departments
- `POST /count-estimate` — estimate how many artworks match a gallery config before saving it

## Attribution

Artwork data from the [Art Institute of Chicago's public collection API](https://www.artic.edu/collection). Images are used under the museum's [open access / CC0 terms](https://www.artic.edu/image-licensing) where applicable.
