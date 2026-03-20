# Profiler Dashboard

Profile your API endpoints and visualise the results in a browser dashboard.

---

## What you need

| File | Purpose |
|---|---|
| `prof_to_json.py` | Converts `.prof` files into a JSON file the dashboard can read |
| `profile_viewer_v3.html` | Open this in any browser to explore the data |

---

# Django

## Run the profiling server

Install `django-extensions` if you haven't already:

```bash
pip install django-extensions
```

Add it to `INSTALLED_APPS` in your `settings.py`:

```python
INSTALLED_APPS = [
    ...
    "django_extensions",
]
```

Start the profiling server, pointing it at a folder where it will save `.prof` files:

```bash
mkdir -p prof
python manage.py runprofileserver --prof-path=./prof/
```

Now use your app normally — browse the UI, call your APIs, run your test scenarios.
Every request generates one `.prof` file named after the URL and its response time:

```
prof/
  api.notifications.000136ms.1773751840.prof
  api.users.000042ms.1773751841.prof
  admin.dashboard.000310ms.1773751842.prof
```

Stop the server when you have enough samples (`Ctrl+C`).

---

# Read prof

## Step 1 — Convert to JSON

Run the converter script, pointing it at the folder of `.prof` files:

```bash
python prof_to_json.py ./prof/
```

This produces a single `profile_data.json` file in the current directory:

```
✓  /api/notifications/      136ms  (312 funcs)
✓  /api/users/               42ms  (287 funcs)
✓  /admin/dashboard/         310ms  (401 funcs)

Saved 3 profiles → profile_data.json
```

---

## Step 2 — Open the dashboard

Open `profile_viewer_v3.html` in your browser (no server needed — it runs entirely locally):

```bash
open profile_viewer_v3.html        # macOS
xdg-open profile_viewer_v3.html    # Linux
start profile_viewer_v3.html       # Windows
```

Click **Load JSON** and select `profile_data.json`.

---

## Reading the dashboard

| Tab | What it shows |
|---|---|
| **Requests** | Every HTTP request sorted by duration. Click a row to see its full function breakdown. |
| **All functions** | All functions merged across selected requests. Sort by self time to find what to fix. |
| **Hotspots** | Top 10 slowest functions ranked by self time and cumulative time. Start here. |
| **Flame chart** | Visual bar chart of the 50 slowest functions. Hover for details. |

**Self time (`tottime`)** — time spent inside that function only. This is where CPU is actually burning.  
**Cumulative time (`cumtime`)** — includes all sub-calls. Use this to find where to look, then follow the chain down to find the real cost.

> **Tip:** a function appearing high in cumulative time but low in self time is just a wrapper — the real bottleneck is something it calls.
