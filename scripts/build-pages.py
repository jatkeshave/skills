#!/usr/bin/env python3
"""Build a self-contained static GitHub Pages catalog site.

Generates <output>/index.html and <output>/catalog.json using Python stdlib only.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lib_frontmatter import (
    CATALOG_SCHEMA_VERSION,
    REPO_NAME,
    REPO_OWNER,
    REPO_URL,
    default_repo_root,
    parse_skill_file,
)


def _load_or_build_catalog(root: Path) -> dict[str, Any]:
    catalog_file = root / "catalog.json"
    if catalog_file.is_file():
        data = json.loads(catalog_file.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("skills"), list):
            return data

    skills: list[dict[str, Any]] = []
    skills_dir = root / "skills"
    if skills_dir.is_dir():
        for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
            dir_name = skill_md.parent.name
            fm, _body, _start = parse_skill_file(skill_md)
            raw_meta = fm.get("metadata")
            metadata = (
                {str(k): str(v) for k, v in raw_meta.items()}
                if isinstance(raw_meta, dict)
                else {}
            )
            skills.append(
                {
                    "name": str(fm.get("name") or dir_name).strip(),
                    "description": " ".join(str(fm.get("description") or "").split()),
                    "license": str(fm.get("license") or "").strip(),
                    "compatibility": str(fm.get("compatibility") or "").strip(),
                    "metadata": metadata,
                    "path": f"skills/{dir_name}",
                }
            )
    skills.sort(key=lambda s: s["name"])
    return {
        "schemaVersion": CATALOG_SCHEMA_VERSION,
        "repository": REPO_URL,
        "owner": REPO_OWNER,
        "repo": REPO_NAME,
        "skills": skills,
    }


def _safe_json_for_script(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False)
    return (
        raw.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _render_noscript_cards(skills: list[dict[str, Any]], repo_url: str) -> str:
    if not skills:
        return "<p>No skills published yet.</p>"
    items: list[str] = []
    for s in skills:
        name = html.escape(str(s.get("name", "")))
        desc = html.escape(str(s.get("description", "")))
        path = html.escape(str(s.get("path", "")))
        meta = s.get("metadata") or {}
        cat = html.escape(str(meta.get("category") or "general"))
        ver = html.escape(str(meta.get("version") or "0.1.0"))
        url = html.escape(f"{repo_url}/tree/main/{path}")
        items.append(
            f'<article class="card"><h2><a href="{url}">{name}</a></h2>'
            f'<p>{desc}</p><p><span class="badge">{cat}</span> '
            f'<span class="badge">v{ver}</span></p></article>'
        )
    return "\n".join(items)


def render_html(catalog: dict[str, Any]) -> str:
    owner = str(catalog.get("owner") or REPO_OWNER)
    repo = str(catalog.get("repo") or REPO_NAME)
    repo_url = str(catalog.get("repository") or REPO_URL)
    skills = catalog.get("skills") or []

    title = html.escape(f"{owner}/{repo} — Agent Skills Catalog")
    header_slug = html.escape(f"{owner}/{repo}")
    esc_repo_url = html.escape(repo_url)
    json_blob = _safe_json_for_script(catalog)
    noscript_html = _render_noscript_cards(skills, repo_url)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <meta name="description" content="Portable agentskills.io skills written in Strict ASD-STE100 style for Antigravity, Claude Code, Codex, Cursor, Gemini CLI, and OpenCode.">
  <style>
    :root {{
      --bg: #0d1117;
      --bg-elev: #161b22;
      --bg-code: #0b0f14;
      --text: #e6edf3;
      --muted: #8b949e;
      --border: #30363d;
      --accent: #58a6ff;
      --accent-soft: rgba(88, 166, 255, 0.14);
      --ok: #3fb950;
      --shadow: 0 8px 24px rgba(0, 0, 0, 0.25);
      --radius: 12px;
      --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    }}
    html[data-theme="light"] {{
      --bg: #f6f8fa;
      --bg-elev: #ffffff;
      --bg-code: #f0f3f6;
      --text: #1f2328;
      --muted: #59636e;
      --border: #d0d7de;
      --accent: #0969da;
      --accent-soft: rgba(9, 105, 218, 0.1);
      --ok: #1a7f37;
      --shadow: 0 4px 16px rgba(31, 35, 40, 0.08);
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: var(--sans);
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
      min-height: 100vh;
    }}
    a {{ color: var(--accent); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .container {{
      max-width: 1120px;
      margin: 0 auto;
      padding: 2rem 1.25rem 4rem;
    }}
    header {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 1rem;
      padding-bottom: 1.5rem;
      border-bottom: 1px solid var(--border);
    }}
    .brand h1 {{
      margin: 0;
      font-size: 1.65rem;
      letter-spacing: -0.02em;
    }}
    .brand p {{
      margin: 0.35rem 0 0;
      color: var(--muted);
      font-size: 0.95rem;
    }}
    .header-actions {{
      display: flex;
      align-items: center;
      gap: 0.6rem;
    }}
    .btn {{
      appearance: none;
      border: 1px solid var(--border);
      background: var(--bg-elev);
      color: var(--text);
      border-radius: 8px;
      padding: 0.45rem 0.85rem;
      font-size: 0.85rem;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 0.4rem;
      transition: border-color 0.15s ease, background 0.15s ease;
    }}
    .btn:hover {{ border-color: var(--accent); }}
    .btn:focus-visible, input:focus-visible {{
      outline: 2px solid var(--accent);
      outline-offset: 2px;
    }}
    .btn-primary {{
      background: var(--accent-soft);
      border-color: var(--accent);
      color: var(--accent);
      font-weight: 600;
    }}
    .quick-install {{
      margin-top: 1.5rem;
      background: var(--bg-elev);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 1rem 1.15rem;
      box-shadow: var(--shadow);
    }}
    .quick-install h2 {{
      margin: 0 0 0.75rem;
      font-size: 0.95rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--muted);
    }}
    .install-tabs {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.45rem;
      margin-bottom: 0.75rem;
    }}
    .tab {{
      border: 1px solid var(--border);
      background: transparent;
      color: var(--muted);
      border-radius: 999px;
      padding: 0.25rem 0.75rem;
      font-size: 0.8rem;
      cursor: pointer;
    }}
    .tab.active {{
      background: var(--accent-soft);
      border-color: var(--accent);
      color: var(--accent);
      font-weight: 600;
    }}
    .cmd-row {{
      display: flex;
      align-items: center;
      gap: 0.5rem;
      background: var(--bg-code);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 0.55rem 0.75rem;
    }}
    .cmd-row code {{
      flex: 1;
      font-family: var(--mono);
      font-size: 0.84rem;
      overflow-x: auto;
      white-space: nowrap;
    }}
    .controls {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.75rem;
      margin: 1.5rem 0 1rem;
    }}
    .search-input {{
      flex: 1;
      min-width: 240px;
      background: var(--bg-elev);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 0.55rem 0.85rem;
      font-size: 0.95rem;
    }}
    .filters {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.4rem;
      margin-bottom: 1rem;
    }}
    .status-line {{
      color: var(--muted);
      font-size: 0.85rem;
      margin-bottom: 1rem;
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
      gap: 1rem;
    }}
    .card {{
      background: var(--bg-elev);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 1.15rem;
      display: flex;
      flex-direction: column;
      gap: 0.75rem;
      box-shadow: var(--shadow);
    }}
    .card-head {{
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 0.5rem;
    }}
    .card h2 {{
      margin: 0;
      font-size: 1.1rem;
      font-family: var(--mono);
      word-break: break-word;
    }}
    .card p.desc {{
      margin: 0;
      font-size: 0.9rem;
      color: var(--text);
      flex: 1;
    }}
    .badges {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.35rem;
    }}
    .badge {{
      display: inline-block;
      font-size: 0.72rem;
      padding: 0.15rem 0.5rem;
      border-radius: 999px;
      border: 1px solid var(--border);
      color: var(--muted);
      font-family: var(--mono);
    }}
    .badge-cat {{
      background: var(--accent-soft);
      border-color: transparent;
      color: var(--accent);
    }}
    .card-install {{
      border-top: 1px solid var(--border);
      padding-top: 0.75rem;
      display: flex;
      flex-direction: column;
      gap: 0.45rem;
    }}
    .copy-grid {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.35rem;
    }}
    .copy-chip {{
      border: 1px solid var(--border);
      background: var(--bg-code);
      color: var(--text);
      border-radius: 6px;
      padding: 0.22rem 0.55rem;
      font-size: 0.73rem;
      cursor: pointer;
    }}
    .copy-chip:hover {{ border-color: var(--accent); color: var(--accent); }}
    .copied {{ border-color: var(--ok) !important; color: var(--ok) !important; }}
    .empty {{
      grid-column: 1 / -1;
      text-align: center;
      padding: 2.5rem 1rem;
      color: var(--muted);
      border: 1px dashed var(--border);
      border-radius: var(--radius);
    }}
    footer {{
      margin-top: 3rem;
      padding-top: 1.25rem;
      border-top: 1px solid var(--border);
      color: var(--muted);
      font-size: 0.85rem;
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 0.5rem;
    }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div class="brand">
        <h1>{header_slug}</h1>
        <p>Portable <code>agentskills.io</code> skills written in Strict ASD-STE100 style.</p>
      </div>
      <div class="header-actions">
        <a class="btn" href="./catalog.json">catalog.json</a>
        <a class="btn" href="{esc_repo_url}" target="_blank" rel="noopener noreferrer">GitHub</a>
        <button id="theme-toggle" class="btn" type="button" aria-label="Toggle color theme">Theme</button>
      </div>
    </header>

    <section class="quick-install" aria-label="Repository install commands">
      <h2>Quick Install (All Skills)</h2>
      <div id="global-tabs" class="install-tabs" role="tablist"></div>
      <div class="cmd-row">
        <code id="global-cmd"></code>
        <button id="global-copy" class="btn btn-primary" type="button">Copy</button>
      </div>
    </section>

    <section aria-label="Skill catalog">
      <div class="controls">
        <input id="search" class="search-input" type="search" placeholder="Search skills by name, description, category, or tag (press /)" aria-label="Search skills">
      </div>
      <div id="category-filters" class="filters" role="group" aria-label="Filter by category"></div>
      <div id="status" class="status-line" aria-live="polite"></div>
      <main id="grid" class="grid">
        <noscript>{noscript_html}</noscript>
      </main>
    </section>

    <footer>
      <span>Generated from <code>catalog.json</code></span>
      <span><a href="{esc_repo_url}">{esc_repo_url}</a></span>
    </footer>
  </div>

  <script id="catalog-data" type="application/json">{json_blob}</script>
  <script>
    (function () {{
      "use strict";

      var dataEl = document.getElementById("catalog-data");
      var catalog = JSON.parse(dataEl.textContent || "{{}}");
      var owner = catalog.owner || "jatkeshave";
      var repo = catalog.repo || "skills";
      var slug = owner + "/" + repo;
      var repoUrl = catalog.repository || ("https://github.com/" + slug);
      var skills = Array.isArray(catalog.skills) ? catalog.skills : [];

      var globalTargets = [
        {{ id: "npx", label: "npx skills", cmd: "npx skills add " + slug }},
        {{ id: "claude", label: "Claude Code", cmd: "/plugin marketplace add " + slug }},
        {{ id: "gemini", label: "Gemini CLI", cmd: "gemini extensions install " + repoUrl }},
        {{ id: "gh", label: "gh skill", cmd: "gh skill install " + slug }},
        {{ id: "playbooks", label: "Playbooks", cmd: "npx playbooks add skill " + slug }},
        {{ id: "cursor", label: "Cursor", cmd: "npx skills add " + slug + " -a cursor" }},
        {{ id: "codex", label: "Codex", cmd: "npx skills add " + slug + " -a codex" }},
        {{ id: "antigravity", label: "Antigravity", cmd: "npx skills add " + slug + " -a antigravity" }}
      ];

      function skillInstallTargets(name) {{
        return [
          {{ label: "npx skills", cmd: "npx skills add " + slug + " --skill " + name }},
          {{ label: "Claude Code", cmd: "/plugin marketplace add " + slug }},
          {{ label: "Gemini CLI", cmd: "gemini extensions install " + repoUrl }},
          {{ label: "gh skill", cmd: "gh skill install " + slug + " " + name }},
          {{ label: "Playbooks", cmd: "npx playbooks add skill " + slug }},
          {{ label: "Cursor", cmd: "npx skills add " + slug + " --skill " + name + " -a cursor" }},
          {{ label: "Codex", cmd: "npx skills add " + slug + " --skill " + name + " -a codex" }},
          {{ label: "Antigravity", cmd: "npx skills add " + slug + " --skill " + name + " -a antigravity" }}
        ];
      }}

      function copyText(text, btn) {{
        var orig = btn.textContent;
        function markCopied() {{
          btn.textContent = "Copied!";
          btn.classList.add("copied");
          window.setTimeout(function () {{
            btn.textContent = orig;
            btn.classList.remove("copied");
          }}, 1400);
        }}
        if (navigator.clipboard && navigator.clipboard.writeText) {{
          navigator.clipboard.writeText(text).then(markCopied).catch(function () {{
            fallbackCopy(text, markCopied);
          }});
        }} else {{
          fallbackCopy(text, markCopied);
        }}
      }}

      function fallbackCopy(text, onDone) {{
        var ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        try {{ document.execCommand("copy"); }} catch (e) {{}}
        document.body.removeChild(ta);
        onDone();
      }}

      // Theme toggle
      var htmlEl = document.documentElement;
      var themeBtn = document.getElementById("theme-toggle");
      var savedTheme = null;
      try {{ savedTheme = window.localStorage.getItem("skills-theme"); }} catch (e) {{}}
      var initialTheme = savedTheme || (window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark");
      function applyTheme(theme) {{
        htmlEl.setAttribute("data-theme", theme);
        themeBtn.textContent = theme === "light" ? "Dark Mode" : "Light Mode";
      }}
      applyTheme(initialTheme);
      themeBtn.addEventListener("click", function () {{
        var next = htmlEl.getAttribute("data-theme") === "light" ? "dark" : "light";
        applyTheme(next);
        try {{ window.localStorage.setItem("skills-theme", next); }} catch (e) {{}}
      }});

      // Global install tabs
      var activeTarget = globalTargets[0];
      var tabsEl = document.getElementById("global-tabs");
      var globalCmdEl = document.getElementById("global-cmd");
      var globalCopyBtn = document.getElementById("global-copy");

      function renderGlobalTabs() {{
        tabsEl.textContent = "";
        globalTargets.forEach(function (t) {{
          var btn = document.createElement("button");
          btn.type = "button";
          btn.className = "tab" + (t.id === activeTarget.id ? " active" : "");
          btn.setAttribute("role", "tab");
          btn.setAttribute("aria-selected", t.id === activeTarget.id ? "true" : "false");
          btn.textContent = t.label;
          btn.addEventListener("click", function () {{
            activeTarget = t;
            renderGlobalTabs();
          }});
          tabsEl.appendChild(btn);
        }});
        globalCmdEl.textContent = activeTarget.cmd;
      }}
      globalCopyBtn.addEventListener("click", function () {{
        copyText(activeTarget.cmd, globalCopyBtn);
      }});
      renderGlobalTabs();

      // Categories
      var activeCategory = "all";
      var categoriesSet = {{}};
      skills.forEach(function (s) {{
        var cat = (s.metadata && s.metadata.category) ? s.metadata.category : "general";
        categoriesSet[cat] = true;
      }});
      var categories = ["all"].concat(Object.keys(categoriesSet).sort());
      var filtersEl = document.getElementById("category-filters");
      var searchEl = document.getElementById("search");
      var statusEl = document.getElementById("status");
      var gridEl = document.getElementById("grid");

      function renderFilters() {{
        filtersEl.textContent = "";
        categories.forEach(function (cat) {{
          var btn = document.createElement("button");
          btn.type = "button";
          btn.className = "tab" + (cat === activeCategory ? " active" : "");
          btn.textContent = cat === "all" ? "All" : cat;
          btn.addEventListener("click", function () {{
            activeCategory = cat;
            renderFilters();
            renderSkills();
          }});
          filtersEl.appendChild(btn);
        }});
      }}

      function matchesQuery(skill, q) {{
        var meta = skill.metadata || {{}};
        var cat = meta.category || "general";
        if (activeCategory !== "all" && cat !== activeCategory) return false;
        if (!q) return true;
        var haystack = [
          skill.name || "",
          skill.description || "",
          cat,
          meta.tags || "",
          meta.author || ""
        ].join(" ").toLowerCase();
        return haystack.indexOf(q) !== -1;
      }}

      function renderSkills() {{
        var q = (searchEl.value || "").trim().toLowerCase();
        var filtered = skills.filter(function (s) {{ return matchesQuery(s, q); }});
        statusEl.textContent = "Showing " + filtered.length + " of " + skills.length + " skill(s)";
        gridEl.textContent = "";

        if (filtered.length === 0) {{
          var empty = document.createElement("div");
          empty.className = "empty";
          empty.textContent = "No skills match your search.";
          gridEl.appendChild(empty);
          return;
        }}

        filtered.forEach(function (skill) {{
          var meta = skill.metadata || {{}};
          var cat = meta.category || "general";
          var ver = meta.version || "0.1.0";
          var lic = skill.license || "";
          var tags = (meta.tags || "").split(",").map(function (t) {{ return t.trim(); }}).filter(Boolean);

          var card = document.createElement("article");
          card.className = "card";

          var head = document.createElement("div");
          head.className = "card-head";
          var h2 = document.createElement("h2");
          var link = document.createElement("a");
          link.href = repoUrl + "/tree/main/" + (skill.path || ("skills/" + skill.name));
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.textContent = skill.name || "";
          h2.appendChild(link);
          head.appendChild(h2);

          var verBadge = document.createElement("span");
          verBadge.className = "badge";
          verBadge.textContent = "v" + ver;
          head.appendChild(verBadge);
          card.appendChild(head);

          var badges = document.createElement("div");
          badges.className = "badges";
          var catBadge = document.createElement("span");
          catBadge.className = "badge badge-cat";
          catBadge.textContent = cat;
          badges.appendChild(catBadge);
          if (lic) {{
            var licBadge = document.createElement("span");
            licBadge.className = "badge";
            licBadge.textContent = lic;
            badges.appendChild(licBadge);
          }}
          tags.forEach(function (tag) {{
            var tb = document.createElement("span");
            tb.className = "badge";
            tb.textContent = "#" + tag;
            badges.appendChild(tb);
          }});
          card.appendChild(badges);

          var desc = document.createElement("p");
          desc.className = "desc";
          desc.textContent = skill.description || "";
          card.appendChild(desc);

          var installBox = document.createElement("div");
          installBox.className = "card-install";
          var copyGrid = document.createElement("div");
          copyGrid.className = "copy-grid";
          skillInstallTargets(skill.name || "").forEach(function (target) {{
            var cb = document.createElement("button");
            cb.type = "button";
            cb.className = "copy-chip";
            cb.title = target.cmd;
            cb.textContent = "Copy: " + target.label;
            cb.addEventListener("click", function () {{
              copyText(target.cmd, cb);
            }});
            copyGrid.appendChild(cb);
          }});
          installBox.appendChild(copyGrid);
          card.appendChild(installBox);

          gridEl.appendChild(card);
        }});
      }}

      searchEl.addEventListener("input", renderSkills);
      document.addEventListener("keydown", function (ev) {{
        if (ev.key === "/" && document.activeElement !== searchEl && ev.target.tagName !== "INPUT" && ev.target.tagName !== "TEXTAREA") {{
          ev.preventDefault();
          searchEl.focus();
        }}
      }});

      renderFilters();
      renderSkills();
    }})();
  </script>
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build static GitHub Pages HTML catalog and catalog.json."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("_site"),
        help="Output directory (default: _site).",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Repository root path (defaults to parent of scripts/).",
    )
    args = parser.parse_args(argv)

    root = (args.root or default_repo_root()).resolve()
    out_dir = args.output.resolve()

    catalog = _load_or_build_catalog(root)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "catalog.json").write_text(
        json.dumps(catalog, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (out_dir / "index.html").write_text(render_html(catalog), encoding="utf-8")
    print(
        f"Built Pages site in {out_dir} ({len(catalog.get('skills', []))} skill(s))."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
