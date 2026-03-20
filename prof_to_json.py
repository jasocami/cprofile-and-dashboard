#!/usr/bin/env python3
"""
prof_to_json.py
───────────────
Converts Django cProfile .prof files into a single JSON file that the
profile_viewer.html dashboard can load.

HOW IT WORKS
  cProfile (Python's built-in profiler) saves data in a binary format using
  Python's "marshal" serialisation. The standard library's `pstats` module
  knows how to read that format. We use pstats to parse each .prof file,
  then convert the data into plain JSON that a browser can consume.

USAGE
  python prof_to_json.py ./prof/        # convert all .prof files in a folder
  python prof_to_json.py a.prof b.prof  # convert specific files

OUTPUT
  profile_data.json — load this in profile_viewer.html
"""

import sys
import os
import glob
import json
import pstats   # standard library: reads cProfile .prof binary files
import io       # standard library: in-memory text stream (avoids writing to disk)
import re       # standard library: regular expressions for filename parsing


# ─────────────────────────────────────────────────────────────────────────────
# FILENAME PARSING
# ─────────────────────────────────────────────────────────────────────────────

def parse_filename(basename: str) -> dict:
    """
    Extract the URL path, response duration, and Unix timestamp from the
    filename that django_extensions' runprofileserver generates.

    The filename format is:
        {url_path}.{duration:06d}ms.{unix_timestamp}.prof

    Examples:
        api.notifications.000136ms.1773751840.prof
            → url=/api/notifications/, duration_ms=136, timestamp=1773751840

        admin.users.42.000250ms.1773751900.prof
            → url=/admin/users/42/, duration_ms=250, timestamp=1773751900

    The URL part uses dots as path separators (since slashes are not allowed
    in filenames on most operating systems), so we reverse that: dots → slashes.

    If the filename does not match the expected pattern (e.g. it was renamed
    manually), we return None for duration and timestamp, and use the full
    filename as a fallback URL label.
    """

    # Remove the .prof extension to work with just the base name
    name = basename.replace(".prof", "")

    # Look for the duration + timestamp suffix at the end of the name.
    # Pattern breakdown:
    #   \.       — a literal dot separator before the duration
    #   (\d{4,}) — 4 or more digits (the duration in ms, zero-padded to 6)
    #   ms       — literal "ms"
    #   \.       — another dot separator
    #   (\d+)    — one or more digits (the Unix timestamp)
    #   $        — end of string (anchor so we match only the suffix)
    match = re.search(r'\.(\d{4,})ms\.(\d+)$', name)

    if match:
        duration_ms = int(match.group(1))   # e.g. "000136" → 136
        timestamp   = int(match.group(2))   # e.g. "1773751840"
        # Everything before the duration suffix is the dot-encoded URL path
        url_part    = name[:match.start()]  # e.g. "api.notifications"
    else:
        # Filename does not match the expected pattern — use safe defaults
        duration_ms = None
        timestamp   = None
        url_part    = name

    # Convert dot-separated path back into a proper URL path.
    # "api.notifications" → "/api/notifications/"
    url = "/" + url_part.replace(".", "/") + "/"

    # Clean up any accidental double slashes that arise when a URL segment
    # was itself numeric and already dot-separated (e.g. "users.42" could
    # produce "//42//" after the replace above, though in practice this is rare)
    url = re.sub(r'/+', '/', url)

    return {
        "url":         url,
        "duration_ms": duration_ms,
        "timestamp":   timestamp,
    }


# ─────────────────────────────────────────────────────────────────────────────
# PROFILE PARSING
# ─────────────────────────────────────────────────────────────────────────────

def parse_prof(path: str) -> dict | None:
    """
    Parse a single .prof file and return a dictionary of profile data,
    or None if the file cannot be read.

    HOW pstats WORKS
    ────────────────
    pstats.Stats() reads the binary .prof file and builds an internal
    dictionary called `stats`. Each entry represents one profiled function.

    Key:   (filename, line_number, function_name)
    Value: (primitive_calls, total_calls, total_time, cumulative_time, callers)

    The four numeric values are the core of profiling:

    • primitive_calls (cc)
        Calls that were NOT recursive. If a function calls itself, the
        recursive calls are counted separately from the outer call.

    • total_calls (nc)
        All calls including recursive ones. This is what the dashboard
        shows in the "Calls" column.

    • total_time / tottime (tt)
        Time spent INSIDE this function only, NOT counting time spent in
        functions it called. This is where CPU is "actually burning".
        → Use this to find what to fix.

    • cumulative_time / cumtime (ct)
        Total elapsed time including all sub-calls. A function with high
        cumtime but low tottime is just a "pass-through" — the real cost
        is somewhere deeper in its call chain.
        → Use this to find where to look first.

    • callers
        A dict mapping caller functions to call counts. We don't use this
        in the dashboard, but it's useful for manual investigation.
    """

    try:
        # pstats normally prints a report to stdout when initialised.
        # We redirect that output to a throwaway in-memory buffer so our
        # terminal stays clean and only shows our own progress messages.
        dummy_stream = io.StringIO()
        stats = pstats.Stats(path, stream=dummy_stream)

        # Pre-sort by cumulative time — this doesn't affect our JSON output
        # (the dashboard re-sorts on demand) but is good pstats practice.
        stats.sort_stats("cumulative")

        rows = []
        total_self_time = 0.0

        # Iterate over every function that was called during this request.
        # We unpack the value tuple into named variables for readability.
        for func_key, (primitive_calls, total_calls, total_time, cumtime, _callers) in stats.stats.items():

            filename, line_number, func_name = func_key

            # Running sum of all self time — used to compute percentages later
            total_self_time += total_time

            rows.append({
                # Where this function lives on disk
                "file":   filename,
                "lineno": line_number,
                "func":   func_name,

                # Call counts
                "ncalls": total_calls,      # total calls (shown in dashboard)
                "pcalls": primitive_calls,  # non-recursive calls only

                # Timing — rounded to avoid floating-point noise in JSON
                "tottime": round(total_time, 6),  # self time only
                "cumtime": round(cumtime, 6),     # self + all sub-calls

                # Per-call averages — useful for spotting expensive single operations
                # Guard against zero division: some C extensions report 0 calls
                "percall_tt": round(total_time / total_calls, 8) if total_calls else 0,
                "percall_ct": round(cumtime    / total_calls, 8) if total_calls else 0,
            })

        # Sort by cumulative time descending so the slowest call chains come first.
        # The dashboard lets users re-sort interactively.
        rows.sort(key=lambda row: row["cumtime"], reverse=True)

        # Extract URL and duration from the filename
        meta = parse_filename(os.path.basename(path))

        return {
            # The original filename — shown in the sidebar and per-request cards
            "filename": os.path.basename(path),

            # Decoded URL path, e.g. "/api/notifications/"
            "url": meta["url"],

            # Response time in milliseconds as recorded in the filename
            "duration_ms": meta["duration_ms"],

            # Unix timestamp of when the request was profiled
            "timestamp": meta["timestamp"],

            # Sum of all self times — roughly equal to total CPU time for the request.
            # Note: this is NOT the same as duration_ms, which is wall-clock time
            # and includes time waiting for the database, network, etc.
            "total_tt": round(total_self_time, 6),

            # Total number of function invocations during this request
            "total_calls": sum(row["ncalls"] for row in rows),

            # Number of distinct (file, line, function) entries profiled
            "unique_funcs": len(rows),

            # Full per-function data for the drill-down view in the dashboard
            "rows": rows,
        }

    except Exception as e:
        # pstats raises various errors for corrupted or non-cProfile files.
        # We catch everything and return None so one bad file doesn't abort
        # the entire batch.
        print(f"  ✗  {os.path.basename(path)}: {e}", file=sys.stderr)
        return None


# ─────────────────────────────────────────────────────────────────────────────
# ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

def main():
    """
    CLI entry point. Collects .prof file paths from arguments, parses each
    one, and writes the combined results to profile_data.json.
    """

    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    # Collect all .prof file paths from command-line arguments.
    # Each argument can be either an individual .prof file or a directory
    # (in which case we find all *.prof files inside it).
    paths = []
    for arg in sys.argv[1:]:
        if os.path.isdir(arg):
            # glob.glob returns a list of matching paths; we sort for consistency
            found = sorted(glob.glob(os.path.join(arg, "*.prof")))
            paths.extend(found)
        elif os.path.isfile(arg):
            paths.append(arg)
        else:
            print(f"Warning: '{arg}' not found, skipping.", file=sys.stderr)

    if not paths:
        print("No .prof files found.")
        sys.exit(1)

    print(f"Parsing {len(paths)} file(s)...\n")

    results = []  # successfully parsed profiles (will be written to JSON)
    failed  = []  # paths that couldn't be parsed (for the summary at the end)

    for path in paths:
        data = parse_prof(path)

        if data:
            results.append(data)
            # Format duration for display; use "?ms" if it wasn't in the filename
            duration_label = f"{data['duration_ms']}ms" if data['duration_ms'] is not None else "?ms"
            print(f"  ✓  {data['url']:40s}  {duration_label:>8}  ({data['unique_funcs']} funcs)")
        else:
            failed.append(path)

    # Write all results to a single JSON file.
    # json.dump serialises the Python list of dicts to JSON text.
    # The dashboard reads this file when you click "Load JSON".
    output_path = "profile_data.json"
    with open(output_path, "w") as f:
        json.dump(results, f)

    print(f"\nSaved {len(results)} profiles → {output_path}")
    print("Open profile_viewer.html in your browser and load this file.\n")

    if failed:
        print(f"⚠  {len(failed)} file(s) could not be parsed:")
        for p in failed:
            print(f"   {os.path.basename(p)}")
        print("\nTip: make sure these are cProfile .prof files generated by:")
        print("     python manage.py runprofileserver --prof-path=./prof/")


# Standard Python idiom: only call main() when this script is run directly.
# If another script ever imports this file as a module, main() won't auto-run.
if __name__ == "__main__":
    main()
